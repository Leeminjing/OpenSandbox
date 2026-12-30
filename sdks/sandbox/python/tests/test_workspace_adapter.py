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

import json
from datetime import timedelta

import httpx
import pytest

from opensandbox.adapters.sandboxes_adapter import SandboxesAdapter
from opensandbox.config import ConnectionConfig
from opensandbox.config.connection_sync import ConnectionConfigSync
from opensandbox.manager import SandboxManager
from opensandbox.sync.adapters.sandboxes_adapter import SandboxesAdapterSync
from opensandbox.sync.manager import SandboxManagerSync


def dispatch(request):
    if request.url.path.endswith("/workspaces"):
        assert json.loads(request.content) == {"path": "a", "contentBase64": "AP8="}
        return httpx.Response(200, json={"id": "w", "headRevisionId": "base"})
    if request.url.path.endswith("/workspaces/w/files"):
        if request.method == "GET":
            assert request.url.params["revisionId"] == "lost"
            return httpx.Response(200, json={"path": "a", "contentBase64": "AP8="})
        assert request.url.params["baseRevisionId"] == "base"
        return httpx.Response(
            200, json={"workspaceId": "w", "revisionId": "lost", "published": False}
        )
    assert request.url.path.endswith("/sandboxes")
    assert json.loads(request.content)["workspace"] == {
        "workspaceId": "w",
        "revisionId": "base",
    }
    return httpx.Response(
        202,
        json={
            "id": "fsb-ws-a",
            "createdAt": "2026-01-01T00:00:00Z",
            "entrypoint": ["sleep"],
            "status": {"state": "Running"},
            "workspaceAttachment": {
                "id": "l",
                "state": "active",
                "workspaceId": "w",
                "revisionId": "base",
            },
        },
    )


def test_workspace_sync():
    config = ConnectionConfigSync(
        domain="example.org", transport=httpx.MockTransport(dispatch)
    )
    adapter = SandboxesAdapterSync(config)
    manager = SandboxManagerSync(adapter, config)
    try:
        w = manager.create_workspace("a", b"\0\xff")
        v = manager.write_workspace_file(w.id, w.head_revision_id, "a", b"test")
        assert not v.published
        assert manager.read_workspace_file(w.id, "a", v.revision_id) == b"\0\xff"
        a = adapter.create_sandbox_from_template(
            "tpl", timedelta(seconds=60), {}, None, {}, workspace=w.mount()
        )
        assert a.workspace_attachment.id == "l"
    finally:
        manager.close()


@pytest.mark.asyncio
async def test_workspace_async():
    config = ConnectionConfig(
        domain="example.org", transport=httpx.MockTransport(dispatch)
    )
    adapter = SandboxesAdapter(config)
    manager = SandboxManager(adapter, config)
    try:
        w = await manager.create_workspace("a", b"\0\xff")
        v = await manager.write_workspace_file(w.id, w.head_revision_id, "a", b"test")
        assert not v.published
        assert await manager.read_workspace_file(w.id, "a", v.revision_id) == b"\0\xff"
        a = await adapter.create_sandbox_from_template(
            "tpl", timedelta(seconds=60), {}, None, {}, workspace=w.mount()
        )
        assert a.workspace_attachment.id == "l"
    finally:
        await manager.close()
