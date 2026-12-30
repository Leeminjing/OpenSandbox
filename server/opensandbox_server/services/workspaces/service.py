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

import asyncio
import base64
import logging
from uuid import uuid4

from fastapi import HTTPException

from opensandbox_server.api.schema import PVC, Volume
from opensandbox_server.config import get_config
from opensandbox_server.repositories.workspaces.base import conflict
from opensandbox_server.repositories.workspaces.factory import get_workspace_repository
from opensandbox_server.tenants.context import get_current_tenant
from .models import Workspace, WorkspaceFile
from .storage import WorkspaceStorage

logger = logging.getLogger(__name__)


def invalid(message):
    return HTTPException(400, detail={"code": "WORKSPACE::INVALID_PARAMETER", "message": message})


def for_sandbox(sandbox_id):
    # Sandbox IDs are allocated before dispatch, so missing state can never
    # silently fall through to ordinary pause/resume, even after reconfiguration.
    if not sandbox_id.startswith(("fsb-ws-", "ws-")):
        return None
    service = get_service()
    if not service.lookup(sandbox_id):
        raise conflict()
    return service


def get_service():
    config = get_config()
    if config.workspace is None:
        raise HTTPException(
            503,
            detail={
                "code": "WORKSPACE::DISABLED",
                "message": "Workspace storage is not configured.",
            },
        )
    tenant = get_current_tenant()
    ns = (
        tenant.namespace
        if tenant
        else (config.kubernetes and config.kubernetes.namespace) or "default"
    )
    return WorkspaceService(
        get_workspace_repository(),
        WorkspaceStorage(config.workspace.socket, ns),
        ns,
        config.workspace.node,
    )


def validate_path(path):
    if any(part in ("", ".", "..") for part in path.split("/")) or "\x00" in path:
        raise invalid("A relative workspace file path is required.")


class WorkspaceService:
    def __init__(self, repo, storage, ns, node):
        self.repo = repo
        self.storage = storage
        self.ns = ns
        self.node = node

    def pin(self, workspace, revision=None):
        return self.repo.pin(self.ns, workspace, revision)

    def get(self, workspace):
        return Workspace(id=workspace, head_revision_id=self.pin(workspace).revision_id)

    def fork(self, workspace, revision):
        return self.repo.create(self.ns, self.pin(workspace, revision).revision_id)

    def read(self, workspace, path, revision=None):
        validate_path(path)
        ref = self.pin(workspace, revision)
        content = self.storage.call("read", revision=ref.revision_id, path=path)
        return WorkspaceFile(path=path, content_base64=content)

    def write(self, file, workspace=None, revision=None):
        validate_path(file.path)
        try:
            base64.b64decode(file.content_base64, validate=True)
        except ValueError as exc:
            raise invalid("Invalid base64 content.") from exc
        base = self.pin(workspace, revision) if workspace else None
        result = self.storage.call(
            "write",
            revision=base.revision_id if base else None,
            path=file.path,
            content=file.content_base64,
        )
        if not base:
            return self.repo.create(self.ns, result)
        return self.repo.publish(self.ns, base, result)

    def lookup(self, sandbox):
        return self.repo.lookup(self.ns, sandbox)

    async def attach(self, runtime, request):
        mount = request.workspace
        if (
            request.snapshot_id
            or request.volumes
            or (request.extensions or {}).get("poolRef")
            or (request.lifecycle and request.lifecycle.idle_policy)
        ):
            raise invalid(
                "Workspace requires an explicit template or image without other mounts, poolRef or idlePolicy."
            )
        backend = "fsb" if (request.template_id or "").strip() else "k8s"
        if backend == "k8s":
            from opensandbox_server.services.helpers import parse_gpu_request

            gpu = request.resource_limits and request.resource_limits.root.get("gpu")
            if (parse_gpu_request(gpu) or 0) <= 0:
                raise invalid("BatchSandbox workspace compute requires a positive gpu limit.")
        if not hasattr(runtime, "workspace_backend"):
            raise invalid("Workspace requires a Kubernetes composite runtime.")
        engine = runtime.workspace_backend(backend)
        await asyncio.to_thread(self.pin, mount.workspace_id, mount.revision_id)
        sandbox = ("fsb-ws-" if backend == "fsb" else "ws-") + str(uuid4())
        layer = "osb-ws-" + uuid4().hex
        a = await asyncio.to_thread(self.repo.bind, sandbox, mount, layer, backend)
        try:
            claim = await asyncio.to_thread(
                engine.prepare_workspace, self.storage, self.ns, self.node, layer, mount.revision_id
            )
            req = request.model_copy(
                update={
                    "volumes": [
                        Volume(
                            name="workspace",
                            mount_path="/workspace",
                            pvc=PVC(claim_name=claim, create_if_not_exists=False, storage="1Gi"),
                        )
                    ]
                }
            )
            req._workspace_sandbox_id = sandbox
            result = await runtime.create_sandbox(req)
            if result.id != sandbox:
                raise conflict()
            result.workspace_attachment = await asyncio.to_thread(self.repo.transition, a, "active")
            return result
        except BaseException:
            await asyncio.to_thread(self.repo.transition, a, "aborted")
            try:
                await asyncio.to_thread(
                    engine.discard_workspace, self.storage, self.ns, sandbox, layer
                )
            except Exception:
                logger.exception("Failed to release workspace attachment %s", a.id)
            raise

    def finish(self, runtime, sandbox, pause=False):
        record = self.lookup(sandbox)
        if not record:
            raise conflict()
        a, layer, backend, _ = record
        if pause and backend != "fsb":
            raise invalid("Only a Fast Sandbox workspace supports checkpoints.")
        if a.state == ("paused" if pause else "closed") and a.result:
            return a.result
        if a.state != "active" and (pause or a.state != "stopped"):
            raise conflict()
        engine = runtime.workspace_backend(backend)
        a = self.repo.transition(a, "pausing" if pause else "finishing")
        stopped = record[0].state == "stopped"
        checkpoint = None
        try:
            if pause:
                uid, checkpoint = engine.freeze_workspace(sandbox, layer)
                if not uid or not checkpoint:
                    raise conflict()
                revision, identity = self.storage.call("seal", layer=layer, uid=uid)
                if not identity:
                    raise conflict()
            else:
                if not stopped:
                    engine.stop_workspace(self.ns, sandbox, layer)
                stopped = True
                revision, identity = self.storage.call("seal", layer=layer, uid=None)
            result = self.repo.publish(
                self.ns,
                a,
                revision,
                attachment=a,
                checkpoint=checkpoint,
                identity=identity if pause else None,
            )
        except Exception:
            self.repo.transition(a, "stopped" if stopped else "active")
            raise
        if not pause:
            try:
                self.storage.call("discard", layer=layer)
            except Exception:
                logger.exception("Workspace cleanup pending for %s", a.id)
        return result

    def resume(self, runtime, sandbox, timeout):
        a, layer, backend, identity = self.lookup(sandbox)
        if a.state != "paused" or not a.checkpoint_id or not a.result or not identity:
            raise conflict()
        engine = runtime.workspace_backend(backend)
        uid, key = engine.workspace_checkpoint(sandbox, layer)
        if key != a.checkpoint_id:
            raise conflict()
        self.storage.call(
            "verify", layer=layer, revision=a.result.revision_id, identity=identity, uid=uid
        )
        next_binding = self.repo.resume(self.ns, a, layer)
        try:
            engine.resume_workspace(sandbox, timeout, key, uid)
        except HTTPException as exc:
            # A lost RPC reply is ambiguous. Never give the writer back to
            # the original binding when the backend may already be running.
            if exc.status_code in (400, 403, 404, 409, 422):
                self.repo.cancel_resume(a, next_binding)
            raise
        return self.repo.transition(next_binding, "active")

    def discard(self, runtime, sandbox, record):
        a, layer, backend, _ = record
        if a.state not in ("active", "paused", "aborted", "stopped", "resuming"):
            raise conflict()
        closing = self.repo.transition(a, "discarding")
        try:
            runtime.workspace_backend(backend).discard_workspace(
                self.storage, self.ns, sandbox, layer
            )
        except Exception:
            self.repo.transition(closing, a.state)
            raise
        self.repo.transition(closing, "aborted")
