# Copyright 2026 The OpenSandbox Authors
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Node-local XFS store. Run on the volume-store host, outside the API server."""

import argparse
import base64
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
import fcntl
from http.server import BaseHTTPRequestHandler
import json
import logging
import os
from pathlib import Path
import re
import shutil
from socketserver import UnixStreamServer
import subprocess
import time
import tempfile
from uuid import uuid4

SIZE = 1 << 30
FICLONE = 0x40049409


def run(*args):
    return subprocess.run(
        args, check=True, stdout=subprocess.PIPE, text=True
    ).stdout.strip()


def clone(source, target):
    with source.open("rb") as src, target.open("xb") as dst:
        fcntl.ioctl(dst, FICLONE, src.fileno())
        os.fsync(dst.fileno())


def sync(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def segment(value):
    if not re.fullmatch("[a-z0-9][a-z0-9-]{0,62}", value):
        raise ValueError("Invalid identifier")
    return value


@contextmanager
def filesystem(disk, readonly):
    # A sandbox may have changed the ext4 metadata. Parse it in the libguestfs appliance.
    import guestfs

    guest = guestfs.GuestFS(python_return_dict=True)
    try:
        guest.add_drive_opts(str(disk), format="raw", readonly=readonly)
        guest.launch()
        if readonly:
            guest.mount_ro("/dev/sda", "/")
        else:
            guest.mount("/dev/sda", "/")
        yield guest
        guest.umount_all()
        guest.shutdown()
    finally:
        guest.close()


def check_path(path):
    if any(p in ("", ".", "..") for p in path.split("/")) or "\0" in path:
        raise ValueError("Invalid file path")
    return "/" + path


class Store:
    def __init__(self, root, namespace):
        if run("stat", "-f", "-c", "%T", root) != "xfs":
            raise RuntimeError("Workspace storage requires XFS")
        ns = segment(namespace)
        self.revisions = root / ".workspaces" / ns
        # Only Fast Sandbox claims belong in the driver's lease reconciliation tree.
        self.native = self.revisions / ".layers"
        self.claims = root / "claims" / ns
        self.mounts = Path("/run/opensandbox-workspaces") / ns
        for folder in (self.revisions, self.native, self.claims, self.mounts):
            folder.mkdir(parents=True, exist_ok=True)

    def publish(self, disk):
        revision = uuid4().hex
        disk.chmod(0o400)
        sync(disk)
        os.link(disk, self.revisions / revision)
        sync(self.revisions)
        return revision

    def write(self, revision, path, content):
        path = check_path(path)
        disk = self.revisions / ("." + uuid4().hex)
        try:
            if revision:
                clone(self.revisions / segment(revision), disk)
            else:
                with disk.open("xb") as f:
                    f.truncate(SIZE)
                run("mkfs.ext4", "-q", disk)
            with filesystem(disk, False) as fs:
                fs.mkdir_p(os.path.dirname(path))
                if fs.exists(path) and not fs.is_file(path):
                    raise ValueError("Not a file")
                # upload/download stream through the appliance without the
                # guestfs RPC payload limit on write/read_file.
                with tempfile.NamedTemporaryFile() as source:
                    source.write(base64.b64decode(content, validate=True))
                    source.flush()
                    fs.upload(source.name, path)
            return self.publish(disk)
        finally:
            disk.unlink(missing_ok=True)

    def read(self, revision, path):
        path = check_path(path)
        with filesystem(self.revisions / segment(revision), True) as fs:
            if not fs.is_file(path):
                raise FileNotFoundError(path)
            with tempfile.NamedTemporaryFile() as target:
                fs.download(path, target.name)
                return base64.b64encode(target.read()).decode()

    def prepare(self, revision, layer, fs_uuid=None):
        parent = self.claims if fs_uuid else self.native
        target = parent / segment(layer)
        if (self.claims / layer).exists() or (self.native / layer).exists():
            raise FileExistsError(layer)
        # Expose a complete claim to the driver only after the disk and locks exist.
        with tempfile.TemporaryDirectory(dir=self.revisions) as staging:
            claim = Path(staging)
            disk = claim / "disk.ext4"
            clone(self.revisions / segment(revision), disk)
            if fs_uuid:
                run("tune2fs", "-U", fs_uuid, disk)
                meta = dict(
                    schemaVersion=1,
                    fsUuid=fs_uuid,
                    sizeBytes=SIZE,
                    volumeEpoch=1,
                    createdAt=datetime.now(timezone.utc).isoformat(),
                    autoDelete=False,
                    needsRecovery=False,
                )
                (claim / "meta.json").write_text(json.dumps(meta))
                (claim / "leases").mkdir()
                (claim / "leases" / ".ctl.lock").touch()
                (claim / "lock").touch()
                sync(claim / "meta.json")
                sync(disk)
                sync(claim / "leases")
            sync(claim)
            claim.rename(target)
            sync(parent)
        if fs_uuid:
            return layer
        disk = target / "disk.ext4"
        mount = self.mounts / layer
        mount.mkdir()
        run("mount", "-t", "ext4", "-o", "loop,nodev,nosuid", disk, mount)
        if not mount.is_mount():
            raise RuntimeError("Missing workspace mount")
        return str(mount)

    @contextmanager
    def locked(self, claim):
        # POSIX byte-range locks conflict with the POSIX driver's OFD locks.
        with (
            (claim / "lock").open("r+") as lock,
            (claim / "leases" / ".ctl.lock").open("r+") as ctl,
        ):
            for f in (lock, ctl):
                fcntl.lockf(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield

    @contextmanager
    def frozen(self, layer, uid):
        claim = self.claims / segment(layer)
        disk = claim / "disk.ext4"
        with self.locked(claim):
            lease = json.loads((claim / "leases" / "rw.json").read_text())
            meta = json.loads((claim / "meta.json").read_text())
            if (
                not uid
                or lease["sandboxUID"] != uid
                or lease["state"] != "Paused"
                or lease["epoch"] != meta["volumeEpoch"]
                or meta["needsRecovery"]
            ):
                raise RuntimeError("Incompatible paused lease")
            if run("blkid", "-p", "-s", "UUID", "-o", "value", disk) != meta["fsUuid"]:
                raise RuntimeError("Incompatible disk")
            yield (
                disk,
                json.dumps(
                    [uid, layer, meta["fsUuid"], lease["epoch"], disk.stat().st_ino]
                ),
            )

    @contextmanager
    def released(self, claim):
        # A successful delete only acknowledges intent. The driver releases
        # both the claim lock and the running lease after quiescing the guest.
        deadline = time.monotonic() + 120
        while True:
            with ExitStack() as stack:
                try:
                    stack.enter_context(self.locked(claim))
                except BlockingIOError:
                    pass
                else:
                    if not list((claim / "leases").glob("*.json")):
                        yield
                        return
            if time.monotonic() >= deadline:
                raise TimeoutError("Claim still in use")
            time.sleep(0.2)

    def unmount(self, layer):
        mount = self.mounts / segment(layer)
        if mount.is_mount():
            run("umount", mount)
        if mount.exists():
            mount.rmdir()
        disk = self.native / layer / "disk.ext4"
        if disk.exists() and run("losetup", "-j", disk):
            raise RuntimeError("A native mount is still using this disk")

    def seal(self, layer, uid):
        temp = self.revisions / ("." + uuid4().hex)
        try:
            if uid:
                with self.frozen(layer, uid) as (disk, identity):
                    clone(disk, temp)
                    return self.publish(temp), identity
            claim = self.claims / segment(layer)
            if claim.exists():
                with self.released(claim):
                    if json.loads((claim / "meta.json").read_text())["needsRecovery"]:
                        raise RuntimeError("Guest did not quiesce")
                    clone(claim / "disk.ext4", temp)
                    return self.publish(temp), None
            self.unmount(layer)
            clone(self.native / layer / "disk.ext4", temp)
            return self.publish(temp), None
        finally:
            temp.unlink(missing_ok=True)

    def verify(self, layer, uid, identity, revision):
        with self.frozen(layer, uid) as (disk, actual):
            if identity != actual:
                raise RuntimeError("Physical disk changed")
            run("cmp", "--silent", disk, self.revisions / segment(revision))

    def discard(self, layer):
        claim = self.claims / segment(layer)
        if claim.exists():
            with self.released(claim):
                shutil.rmtree(claim)
        elif (self.native / layer).exists():
            self.unmount(layer)
            shutil.rmtree(self.native / layer)


class Handler(BaseHTTPRequestHandler):
    def address_string(self):
        return "local"

    def do_POST(self):
        try:
            operation = self.path.removeprefix("/")
            if operation not in {
                "read",
                "write",
                "prepare",
                "verify",
                "seal",
                "discard",
            }:
                raise ValueError("Unknown operation")
            params = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if "layer" in params and not re.fullmatch(
                "osb-ws-[a-f0-9]{32}", params["layer"]
            ):
                raise ValueError("Invalid layer")
            store = Store(self.server.root, params.pop("namespace"))
            data = json.dumps(getattr(store, operation)(**params)).encode()
        except ValueError:
            self.send_error(400)
            return
        except FileNotFoundError:
            self.send_error(404)
            return
        except Exception:
            logging.exception("Workspace operation failed")
            self.send_error(503)
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--socket", required=True, type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    args.socket.parent.mkdir(parents=True, exist_ok=True)
    with UnixStreamServer(str(args.socket), Handler) as server:
        server.root = args.root.resolve(strict=True)
        try:
            server.serve_forever()
        finally:
            args.socket.unlink(missing_ok=True)
