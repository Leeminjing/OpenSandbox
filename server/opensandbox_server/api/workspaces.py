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

from fastapi import APIRouter, Query

from opensandbox_server.api import lifecycle
from opensandbox_server.services.workspaces.models import (
    Workspace,
    WorkspaceFile,
    WorkspaceRevision,
)
from opensandbox_server.services.workspaces.service import get_service

router = APIRouter(tags=["Workspaces"])


@router.post("/workspaces")
def create_workspace(file: WorkspaceFile) -> Workspace:
    return get_service().write(file)


@router.get("/workspaces/{workspace_id}")
def get_workspace(workspace_id: str) -> Workspace:
    return get_service().get(workspace_id)


@router.get("/workspaces/{workspace_id}/files")
def read_workspace_file(
    workspace_id: str,
    path: str,
    revision_id: str | None = Query(None, alias="revisionId", min_length=1),
) -> WorkspaceFile:
    return get_service().read(workspace_id, path, revision_id)


@router.put("/workspaces/{workspace_id}/files")
def write_workspace_file(
    workspace_id: str,
    file: WorkspaceFile,
    base_revision_id: str = Query(alias="baseRevisionId", min_length=1),
) -> WorkspaceRevision:
    return get_service().write(file, workspace_id, base_revision_id)


@router.get("/workspaces/{workspace_id}/pin")
def pin_workspace_revision(
    workspace_id: str, revision_id: str | None = Query(None, alias="revisionId", min_length=1)
) -> WorkspaceRevision:
    return get_service().pin(workspace_id, revision_id)


@router.post("/workspaces/{workspace_id}/fork")
def fork_workspace(
    workspace_id: str, revision_id: str = Query(alias="revisionId", min_length=1)
) -> Workspace:
    return get_service().fork(workspace_id, revision_id)


@router.post("/sandboxes/{sandbox_id}/finish")
def finish_workspace(sandbox_id: str) -> WorkspaceRevision:
    return get_service().finish(lifecycle.sandbox_service, sandbox_id)
