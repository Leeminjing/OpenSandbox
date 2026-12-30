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

"""Run as root on the storage node with WORKSPACE_XFS pointing to a test directory."""

import base64
import os
from pathlib import Path
import re
from uuid import uuid4

import pytest

pytestmark = pytest.mark.skipif(
    not os.getenv("WORKSPACE_XFS"), reason="Requires real XFS and loop mounts"
)


def test_offline_and_native_ext4_share_physical_extents():
    from storage import Store, run

    store = Store(Path(os.environ["WORKSPACE_XFS"]), "test-" + uuid4().hex)
    data = base64.b64encode(os.urandom(1024 * 1024)).decode()
    v0 = store.write(None, "scene", data)
    v1 = store.write(v0, "note", "YQ==")
    assert store.read(v1, "scene") == data

    layer = "osb-ws-" + uuid4().hex
    try:
        mount = Path(store.prepare(v1, layer))
        disk = store.native / layer / "disk.ext4"
        assert not (store.claims / layer).exists()
        assert (
            len(
                shared(store.revisions / v0)
                & shared(store.revisions / v1)
                & shared(disk)
            )
            >= 256
        )
        assert run("findmnt", "-n", "-o", "FSTYPE", "--mountpoint", mount) == "ext4"
        assert (mount / "scene").read_bytes() == base64.b64decode(data)
        (mount / "scene").write_bytes(b"new")
        v2, _ = store.seal(layer, None)
        assert store.read(v2, "scene") == "bmV3"
        assert store.read(v1, "scene") == data
    finally:
        store.discard(layer)


def shared(disk):
    from storage import run

    lines = run("filefrag", "-v", "-b4096", disk).splitlines()
    extents = set()
    for line in lines:
        if "shared" not in line:
            continue
        fields = line.split(":")
        start, end = map(int, re.findall(r"\d+", fields[2]))
        extents.update(range(start, end + 1))
    return extents


def test_native_reflink_and_paused_disk_fence():
    from storage import Store, run, SIZE
    import json
    import subprocess

    store = Store(Path(os.environ["WORKSPACE_XFS"]), "test-" + uuid4().hex)
    disk = store.revisions / ".initial"
    with disk.open("xb") as f:
        f.truncate(SIZE)
    run("mkfs.ext4", "-q", disk)
    first = store.publish(disk)
    disk.unlink()
    mount = Path(store.prepare(first, "one"))
    try:
        (mount / "scene").write_bytes(os.urandom(1024 * 1024))
        v1, _ = store.seal("one", None)
    finally:
        store.discard("one")
    store.prepare(v1, "two", str(uuid4()))
    claim = store.claims / "two"
    lease = claim / "leases" / "rw.json"
    try:
        assert len(shared(store.revisions / v1) & shared(claim / "disk.ext4")) >= 256
        lease.write_text(
            json.dumps({"epoch": 1, "state": "Running", "sandboxUID": "u"})
        )
        with pytest.raises(RuntimeError):
            store.seal("two", "u")
        lease.write_text(json.dumps({"epoch": 1, "state": "Paused", "sandboxUID": "u"}))
        revision, identity = store.seal("two", "u")
        store.verify("two", "u", identity, revision)
        with (claim / "disk.ext4").open("r+b") as f:
            f.seek(134000000)
            f.write(b"changed")
        with pytest.raises(subprocess.CalledProcessError):
            store.verify("two", "u", identity, revision)
    finally:
        lease.unlink(missing_ok=True)
        store.discard("two")


@pytest.mark.skipif(
    not os.getenv("WORKSPACE_DRIVER"),
    reason="Requires the Fast Sandbox POSIX driver probe",
)
def test_fast_sandbox_posix_handoff():
    import subprocess
    from storage import Store, run, SIZE

    root = Path(os.environ["WORKSPACE_XFS"])
    namespace = "test-" + uuid4().hex
    store = Store(root, namespace)
    disk = store.revisions / ".initial"
    with disk.open("xb") as f:
        f.truncate(SIZE)
    run("mkfs.ext4", "-q", disk)
    base = store.publish(disk)
    disk.unlink()
    layer = "osb-ws-" + uuid4().hex
    fs_uuid = str(uuid4())
    store.prepare(base, layer, fs_uuid)
    with subprocess.Popen(
        [os.environ["WORKSPACE_DRIVER"], root, namespace, layer, fs_uuid],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as driver:
        try:
            for state in ("running", "paused", "resumed"):
                assert driver.stdout.readline().strip() == state
                if state == "paused":
                    revision, identity = store.seal(layer, "uid")
                    store.verify(layer, "uid", identity, revision)
                    assert shared(store.revisions / revision) & shared(
                        store.claims / layer / "disk.ext4"
                    )
                else:
                    with pytest.raises(BlockingIOError):
                        store.seal(layer, "uid")
                print("continue", file=driver.stdin, flush=True)
            assert driver.wait(timeout=10) == 0
        finally:
            if driver.poll() is None:
                driver.kill()
    result, _ = store.seal(layer, None)
    store.discard(layer)
    assert (store.revisions / result).stat().st_size == SIZE


def test_server_socket_only_accepts_private_layers(tmp_path):
    import json
    import socket
    from socketserver import UnixStreamServer
    from threading import Thread
    from storage import Handler

    path = str(tmp_path / "storage.sock")
    with UnixStreamServer(path, Handler) as server:
        server.root = Path(os.environ["WORKSPACE_XFS"])
        for layer, code in [("osb-ws-" + uuid4().hex, 200), ("existing-claim", 400)]:
            payload = json.dumps({"namespace": "test", "layer": layer}).encode()
            thread = Thread(target=server.handle_request, daemon=True)
            thread.start()
            with socket.socket(socket.AF_UNIX) as client:
                client.settimeout(5)
                client.connect(path)
                client.sendall(
                    b"POST /discard HTTP/1.0\r\nContent-Length: "
                    + str(len(payload)).encode()
                    + b"\r\n\r\n"
                    + payload
                )
                with client.makefile("rb") as response:
                    assert int(response.readline().split()[1]) == code
                    response.read()
            thread.join(timeout=5)
            assert not thread.is_alive()
