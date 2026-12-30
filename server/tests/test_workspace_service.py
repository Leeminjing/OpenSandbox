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

from base64 import b64encode, b64decode
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from opensandbox_server.services.workspaces.service import WorkspaceService
from opensandbox_server.services.workspaces.models import WorkspaceFile, WorkspaceMount
from opensandbox_server.repositories.workspaces.sqlite import SQLiteWorkspaceRepository


def file(value):
    return WorkspaceFile(path="scene.json", content_base64=b64encode(value).decode())


class Runtime:
    def __init__(self):
        self.images = {}
        self.layers = {}
        self.created = []
        self.deleted = []
        self.checkpoint = "k1"

    def call(self, operation, **kw):
        if operation == "read":
            return self.images[kw["revision"]]
        if operation == "write":
            revision = uuid4().hex
            self.images[revision] = kw["content"]
            return revision
        layer = kw["layer"]
        if operation == "seal":
            return self.call("write", content=self.layers[layer]), "disk"
        if operation == "verify":
            assert kw["identity"] == "disk" and self.layers[layer] == self.images[kw["revision"]]
        if operation == "discard":
            del self.layers[layer]

    def workspace_backend(self, backend):
        return self

    def prepare_workspace(self, storage, namespace, node, layer, revision):
        self.layers[layer] = self.images[revision]
        return layer

    async def create_sandbox(self, request):
        self.created.append(request._workspace_sandbox_id)
        assert request.volumes[0].mount_path == "/workspace"
        return SimpleNamespace(id=request._workspace_sandbox_id)

    def freeze_workspace(self, sandbox, layer):
        if not self.checkpoint:
            raise RuntimeError("not persisted")
        return "uid", self.checkpoint

    def workspace_checkpoint(self, sandbox, layer):
        return "uid", self.checkpoint

    def resume_workspace(self, sandbox, timeout, key, uid):
        assert (key, uid) == ("k1", "uid")

    def stop_workspace(self, namespace, sandbox, layer):
        self.delete_sandbox(sandbox)

    def delete_sandbox(self, sandbox):
        self.deleted.append(sandbox)


def request(base, template="two-cpu"):
    return SimpleNamespace(
        workspace=WorkspaceMount(workspace_id=base.workspace_id, revision_id=base.revision_id),
        template_id=template,
        resource_limits=SimpleNamespace(root={"gpu": "1"}),
        snapshot_id=None,
        volumes=None,
        extensions=None,
        lifecycle=None,
        model_copy=lambda update: SimpleNamespace(**update),
    )


def setup_service(tmp_path):
    runtime = Runtime()
    return WorkspaceService(
        SQLiteWorkspaceRepository(tmp_path / "ws.db"), runtime, "one", "node"
    ), runtime


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "pause,choice",
    [(p, c) for p in (False, True) for c in ("cancel", "render", "conflict")] + [(True, "resume")],
)
async def test_journey(tmp_path, pause, choice):
    s, r = setup_service(tmp_path)
    w = s.write(file(b"v0"))
    base = s.pin(w.id)
    assert r.created == []
    a = await s.attach(r, request(base))
    binding, layer, *_ = s.lookup(a.id)
    r.layers[layer] = file(b"v1").content_base64
    v1 = s.finish(r, a.id, pause)
    assert v1.published
    assert s.lookup(a.id)[0].state == ("paused" if pause else "closed")
    assert (a.id in r.deleted) == (not pause)
    v2 = s.write(file(b"v2"), w.id, v1.revision_id)
    assert s.read(w.id, "scene.json") == file(b"v2")
    assert s.read(w.id, "scene.json", base.revision_id) == file(b"v0")
    if choice == "cancel":
        assert r.created == [a.id]
    elif choice == "resume":
        r.checkpoint = "wrong"
        with pytest.raises(HTTPException):
            s.resume(r, a.id, None)
        r.checkpoint = "k1"
        restored = s.resume(r, a.id, None)
        assert restored.id != binding.id and restored.workspace_id != w.id
        assert s.lookup(a.id)[1] == layer
        assert s.read(restored.workspace_id, "scene.json") == file(b"v1")
        r.layers[layer] = file(b"v1a").content_base64
        result = s.finish(r, a.id)
        assert result.published and a.id in r.deleted
        assert s.read(restored.workspace_id, "scene.json") == file(b"v1a")
        assert s.pin(w.id) == v2
    else:
        b = await s.attach(r, request(v2, None))
        layer = s.lookup(b.id)[1]
        assert b64decode(r.layers[layer]) == b"v2"
        r.layers[layer] = file(b"render").content_base64
        if choice == "conflict":
            s.write(file(b"external"), w.id, v2.revision_id)
        result = s.finish(r, b.id)
        assert b.id in r.deleted
        assert result.published == (choice != "conflict")
        assert s.read(w.id, "scene.json", result.revision_id) == file(b"render")
        assert s.read(w.id, "scene.json") == file(
            b"external" if choice == "conflict" else b"render"
        )


@pytest.mark.asyncio
async def test_missing_revision_and_incomplete_pause(tmp_path):
    s, r = setup_service(tmp_path)
    w = s.write(file(b"zero"))
    base = s.pin(w.id)
    with pytest.raises(HTTPException):
        await s.attach(r, request(base.model_copy(update={"revision_id": "bad"})))
    assert not r.created and not r.layers
    a = await s.attach(r, request(base))
    r.checkpoint = None
    with pytest.raises(RuntimeError):
        s.finish(r, a.id, True)
    with pytest.raises(HTTPException):
        s.resume(r, a.id, None)
    assert s.pin(w.id) == base


@pytest.mark.asyncio
async def test_rejected_resume_retains_original_pair(tmp_path, monkeypatch):
    s, r = setup_service(tmp_path)
    w = s.write(file(b"base"))
    a = await s.attach(r, request(s.pin(w.id)))
    s.finish(r, a.id, True)
    paired = s.lookup(a.id)
    edits = []

    def reject(*args):
        fork = s.lookup(a.id)[0]
        edits.append(s.write(file(b"edit"), fork.workspace_id, fork.revision_id))
        raise HTTPException(409)

    with monkeypatch.context() as patch:
        patch.setattr(r, "resume_workspace", reject)
        with pytest.raises(HTTPException):
            s.resume(r, a.id, None)
    assert s.lookup(a.id) == paired
    assert s.pin(edits[0].workspace_id) == edits[0]
    assert s.resume(r, a.id, None).workspace_id != w.id


@pytest.mark.asyncio
async def test_seal_failure_retains_private_disk_and_never_publishes(tmp_path, monkeypatch):
    s, r = setup_service(tmp_path)
    w = s.write(file(b"base"))
    a = await s.attach(r, request(s.pin(w.id)))

    def fail(*args, **kwargs):
        raise RuntimeError("seal failed")

    with monkeypatch.context() as patch:
        patch.setattr(r, "call", fail)
        with pytest.raises(RuntimeError):
            s.finish(r, a.id)
    assert s.get(w.id) == w
    assert s.lookup(a.id)[0].state == "stopped"
    assert s.finish(r, a.id).published
    assert r.deleted == [a.id]


@pytest.mark.asyncio
@pytest.mark.parametrize("stage", ["gpu", "mount", "schedule"])
async def test_failed_gpu_attach_never_publishes(tmp_path, stage):
    s, r = setup_service(tmp_path)
    w = s.write(file(b"v2"))
    req = request(s.pin(w.id), None)
    discarded = []

    def discard(storage, namespace, sandbox_id, layer):
        discarded.append(sandbox_id)
        r.layers.pop(layer, None)

    def fail_mount(*args):
        raise RuntimeError("mount failed")

    async def fail_create(req):
        raise RuntimeError("GPU unavailable")

    r.discard_workspace = discard
    r.create_sandbox = fail_create
    if stage == "gpu":
        req.resource_limits.root["gpu"] = "0"
    if stage == "mount":
        r.prepare_workspace = fail_mount
    with pytest.raises(HTTPException if stage == "gpu" else RuntimeError):
        await s.attach(r, req)
    assert not r.created and not r.layers and s.get(w.id) == w
    if stage == "gpu":
        assert not discarded
    else:
        assert len(discarded) == 1
        assert s.lookup(discarded[0])[0].state == "aborted"
