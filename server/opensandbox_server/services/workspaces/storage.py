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

"""Only the node helper can open images or mount a private writer."""

import httpx
from fastapi import HTTPException


class WorkspaceStorage:
    def __init__(self, socket, namespace):
        self.socket = socket
        self.namespace = namespace

    def call(self, operation, **params):
        try:
            with httpx.Client(
                transport=httpx.HTTPTransport(uds=self.socket), timeout=180
            ) as client:
                response = client.post(
                    f"http://localhost/{operation}", json=dict(namespace=self.namespace, **params)
                )
                if response.status_code == 400:
                    raise HTTPException(
                        400,
                        detail={
                            "code": "WORKSPACE::INVALID_PARAMETER",
                            "message": "Invalid workspace file or storage parameter.",
                        },
                    )
                if response.status_code == 404:
                    raise HTTPException(
                        404, detail={"code": "WORKSPACE::NOT_FOUND", "message": "File not found."}
                    )
                response.raise_for_status()
                return response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(
                503,
                detail={
                    "code": "WORKSPACE::STORAGE_ERROR",
                    "message": f"Workspace {operation} failed.",
                },
            ) from exc
