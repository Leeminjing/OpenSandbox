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

"""Real Firecracker and BatchSandbox acceptance. No emulated compute or filesystem."""

import os
import shlex
from datetime import timedelta

import pytest
from opensandbox.manager import SandboxManager
from opensandbox.sandbox import Sandbox

from .test_fsb_volumes_e2e import _connection_config, _kill_and_wait_gone, _run_ok

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("WORKSPACE_E2E") != "1",
        reason="Requires WORKSPACE_E2E=1, a two-vCPU Firecracker template, XFS and GPU BatchSandbox",
    ),
]

# The nonce exists only in the process and the test client. On resume the same
# descriptor must still point seven bytes into the same open file.
WRITER = """
import os,secrets,time
f=open('/workspace/fd','w+b',buffering=0)
f.write(b'prefix:')
nonce=secrets.token_hex(16)
print(os.getpid(),nonce,flush=True)
while not os.path.exists('/tmp/continue'):
    time.sleep(.1)
assert f.tell()==7
f.write(nonce.encode())
os.fsync(f.fileno())
open('/workspace/scene.json','w').write('v1a')
open('/tmp/done','w').close()
"""


@pytest.mark.parametrize(
    "pause,choice",
    [(p, c) for p in (False, True) for c in ("cancel", "render", "conflict")]
    + [(True, "resume")],
)
async def test_workspace_journey(pause, choice):
    config = _connection_config().with_transport_if_missing()
    manager = await SandboxManager.create(config)
    handles = []
    live = set()
    path = "scene.json"
    try:
        w = await manager.create_workspace(path, b"v0")
        v0 = await manager.pin_workspace_revision(w.id)
        assert await manager.read_workspace_file(w.id, path, v0.revision_id) == b"v0"
        a = await Sandbox.create_from_template(
            os.environ["WORKSPACE_CPU_TEMPLATE"],
            workspace=v0,
            timeout=timedelta(hours=1),
            connection_config=config,
        )
        handles.append(a)
        live.add(a.id)
        l1 = (await a.get_info()).workspace_attachment
        assert l1.revision_id == v0.revision_id
        await _run_ok(
            a,
            "set -e; test $(nproc) = 2; test $(stat -f -c %T /workspace) = ext2/ext3; test $(cat /workspace/scene.json) = v0; printf v1 >/workspace/scene.json",
        )
        if pause:
            marker = await _run_ok(
                a,
                "nohup python3 -c "
                + shlex.quote(WRITER)
                + " </dev/null >/tmp/marker 2>&1 & timeout 30 sh -c 'until test -s /tmp/marker; do sleep .1; done'; cat /tmp/marker; rm /tmp/marker",
            )
            pid, nonce = marker.strip().split()
            assert pid.isdecimal() and len(nonce) == 32
            await a.pause()
            closed = (await manager.get_sandbox_info(a.id)).workspace_attachment
            assert (
                closed.id == l1.id and closed.checkpoint_id and closed.state == "paused"
            )
            v1 = closed.result
        else:
            v1 = await a.finish()
            live.remove(a.id)
        assert v1.published and await manager.read_workspace_file(w.id, path) == b"v1"
        v2 = await manager.write_workspace_file(w.id, v1.revision_id, path, b"v2")
        assert v2.published and await manager.read_workspace_file(w.id, path) == b"v2"
        if pause:
            assert (await manager.get_sandbox_info(a.id)).status.state == "Paused"
        if choice == "resume":
            resumed = await Sandbox.resume(
                a.id, connection_config=config, resume_timeout=timedelta(minutes=3)
            )
            handles.append(resumed)
            l3 = (await resumed.get_info()).workspace_attachment
            assert resumed.id == a.id and l3.id != l1.id and l3.workspace_id != w.id
            assert l3.revision_id == v1.revision_id
            await _run_ok(
                resumed,
                f"set -e; kill -0 {pid}; test $(cat /workspace/scene.json) = v1; touch /tmp/continue; timeout 30 sh -c 'until test -f /tmp/done; do sleep .1; done'",
            )
            result = await resumed.finish()
            live.remove(a.id)
            assert result.published and result.workspace_id == l3.workspace_id
            assert (
                await manager.read_workspace_file(l3.workspace_id, "fd")
                == b"prefix:" + nonce.encode()
            )
            assert await manager.read_workspace_file(l3.workspace_id, path) == b"v1a"
        elif choice != "cancel":
            b = await Sandbox.create(
                os.environ["WORKSPACE_GPU_IMAGE"],
                resource={"cpu": "1", "memory": "2Gi", "gpu": "1"},
                workspace=v2,
                connection_config=config,
                ready_timeout=timedelta(minutes=3),
            )
            handles.append(b)
            live.add(b.id)
            assert (
                await b.get_info()
            ).workspace_attachment.revision_id == v2.revision_id
            await _run_ok(
                b,
                "set -e; nvidia-smi -L | grep '^GPU '; test $(stat -f -c %T /workspace) = ext2/ext3; test $(cat /workspace/scene.json) = v2; printf v3 >/workspace/scene.json",
            )
            if choice == "conflict":
                external = await manager.write_workspace_file(
                    w.id, v2.revision_id, path, b"external"
                )
                assert external.published
                assert (await _run_ok(b, "cat /workspace/scene.json")).strip() == "v3"
            result = await b.finish()
            live.remove(b.id)
            assert result.published == (choice == "render")
            assert (
                await manager.read_workspace_file(w.id, path, result.revision_id)
                == b"v3"
            )
        expected = {
            "cancel": b"v2",
            "resume": b"v2",
            "render": b"v3",
            "conflict": b"external",
        }
        assert await manager.read_workspace_file(w.id, path) == expected[choice]
        assert await manager.read_workspace_file(w.id, path, v1.revision_id) == b"v1"
        assert await manager.read_workspace_file(w.id, path, v2.revision_id) == b"v2"
    finally:
        for sandbox_id in live:
            await _kill_and_wait_gone(manager, sandbox_id)
        for sandbox in handles:
            await sandbox.close()
        await manager.close()
