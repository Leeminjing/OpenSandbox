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

from opensandbox_server.api import workspaces, lifecycle
from tests.test_workspace_service import setup_service


def test_files_without_compute(client, auth_headers, tmp_path, monkeypatch):
    service, runtime = setup_service(tmp_path)
    monkeypatch.setattr(workspaces, "get_service", lambda: service)
    monkeypatch.setattr(lifecycle, "sandbox_service", None)
    file = {"path": "scene.json", "contentBase64": "AAE="}
    response = client.post("/v1/workspaces", headers=auth_headers, json=file)
    assert response.status_code == 200, response.text
    w = response.json()
    path = "/v1/workspaces/" + w["id"]
    revision = w["headRevisionId"]
    assert client.get(path + "/pin", headers=auth_headers).json()["revisionId"] == revision
    fork = client.post(path + "/fork", headers=auth_headers, params={"revisionId": revision}).json()
    assert fork["id"] != w["id"] and fork["headRevisionId"] == revision
    for value, won in [("YQ==", True), ("Yg==", False)]:
        res = client.put(
            path + "/files",
            params={"baseRevisionId": revision},
            headers=auth_headers,
            json={**file, "contentBase64": value},
        ).json()
        assert res["published"] is won
        assert (
            client.get(
                path + "/files",
                headers=auth_headers,
                params={"path": "scene.json", "revisionId": res["revisionId"]},
            ).json()["contentBase64"]
            == value
        )
    assert (
        client.get(path + "/files", headers=auth_headers, params={"path": "../escape"}).status_code
        == 400
    )
    assert (
        client.get(
            path + "/files",
            headers=auth_headers,
            params={"path": "scene.json", "revisionId": revision},
        ).json()
        == file
    )
    service.ns = "another"
    assert client.get(path, headers=auth_headers).status_code == 404
    assert not runtime.created


def test_workspace_attach_pause_resume_finish(client, auth_headers, tmp_path, monkeypatch):
    from datetime import datetime, timezone
    from opensandbox_server.services.workspaces import service as module
    from opensandbox_server.api.schema import CreateSandboxResponse, SandboxStatus
    from tests.test_workspace_service import file

    service, runtime = setup_service(tmp_path)
    w = service.write(file(b"original"))
    monkeypatch.setattr(lifecycle, "workspace_service", lambda: service)
    monkeypatch.setattr(module, "get_service", lambda: service)
    monkeypatch.setattr(workspaces, "get_service", lambda: service)
    monkeypatch.setattr(lifecycle, "sandbox_service", runtime)

    async def create(req):
        assert req.volumes[0].pvc.create_if_not_exists is False
        assert req.volumes[0].mount_path == "/workspace"
        return CreateSandboxResponse(
            id=req._workspace_sandbox_id,
            status=SandboxStatus(state="Running"),
            created_at=datetime.now(timezone.utc),
            entrypoint=["sleep", "300"],
        )

    runtime.create_sandbox = create
    body = {
        "templateId": "tpl-1",
        "timeout": 300,
        "workspace": {"workspaceId": w.id, "revisionId": w.head_revision_id},
    }
    response = client.post("/v1/sandboxes", headers=auth_headers, json=body)
    assert response.status_code == 202, response.text
    sandbox = response.json()["id"]
    path = "/v1/sandboxes/" + sandbox
    assert response.json()["workspaceAttachment"]["state"] == "active"
    assert client.post(path + "/resume", headers=auth_headers).status_code == 409
    assert client.post(path + "/pause", headers=auth_headers).status_code == 202
    assert service.lookup(sandbox)[0].checkpoint_id == "k1"
    assert client.post(path + "/resume", headers=auth_headers).status_code == 202
    result = client.post(path + "/finish", headers=auth_headers)
    assert result.status_code == 200, result.text
    assert result.json()["workspaceId"] != w.id
    assert result.json()["published"]
    assert client.post(path + "/finish", headers=auth_headers).json() == result.json()
