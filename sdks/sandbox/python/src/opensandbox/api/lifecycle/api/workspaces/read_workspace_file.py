#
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
#

from http import HTTPStatus
from typing import Any
from urllib.parse import quote

import httpx

from ...client import AuthenticatedClient, Client
from ...models.error_response import ErrorResponse
from ...models.workspace_file import WorkspaceFile
from ...types import UNSET, Response, Unset


def _get_kwargs(
    workspace_id: str,
    *,
    path: str,
    revision_id: str | Unset = UNSET,
) -> dict[str, Any]:
    params: dict[str, Any] = {}

    params["path"] = path

    params["revisionId"] = revision_id

    params = {k: v for k, v in params.items() if v is not UNSET and v is not None}

    _kwargs: dict[str, Any] = {
        "method": "get",
        "url": "/workspaces/{workspace_id}/files".format(
            workspace_id=quote(str(workspace_id), safe=""),
        ),
        "params": params,
    }

    return _kwargs


def _parse_response(*, client: AuthenticatedClient | Client, response: httpx.Response) -> ErrorResponse | WorkspaceFile:
    if response.status_code == 200:
        response_200 = WorkspaceFile.from_dict(response.json())

        return response_200

    response_default = ErrorResponse.from_dict(response.json())

    return response_default


def _build_response(
    *, client: AuthenticatedClient | Client, response: httpx.Response
) -> Response[ErrorResponse | WorkspaceFile]:
    return Response(
        status_code=HTTPStatus(response.status_code),
        content=response.content,
        headers=response.headers,
        parsed=_parse_response(client=client, response=response),
    )


def sync_detailed(
    workspace_id: str,
    *,
    client: AuthenticatedClient | Client,
    path: str,
    revision_id: str | Unset = UNSET,
) -> Response[ErrorResponse | WorkspaceFile]:
    """Read a sealed file at HEAD or a selected revision

    Args:
        workspace_id (str):
        path (str):
        revision_id (str | Unset):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[ErrorResponse | WorkspaceFile]
    """

    kwargs = _get_kwargs(
        workspace_id=workspace_id,
        path=path,
        revision_id=revision_id,
    )

    response = client.get_httpx_client().request(
        **kwargs,
    )

    return _build_response(client=client, response=response)


def sync(
    workspace_id: str,
    *,
    client: AuthenticatedClient | Client,
    path: str,
    revision_id: str | Unset = UNSET,
) -> ErrorResponse | WorkspaceFile | None:
    """Read a sealed file at HEAD or a selected revision

    Args:
        workspace_id (str):
        path (str):
        revision_id (str | Unset):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        ErrorResponse | WorkspaceFile
    """

    return sync_detailed(
        workspace_id=workspace_id,
        client=client,
        path=path,
        revision_id=revision_id,
    ).parsed


async def asyncio_detailed(
    workspace_id: str,
    *,
    client: AuthenticatedClient | Client,
    path: str,
    revision_id: str | Unset = UNSET,
) -> Response[ErrorResponse | WorkspaceFile]:
    """Read a sealed file at HEAD or a selected revision

    Args:
        workspace_id (str):
        path (str):
        revision_id (str | Unset):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[ErrorResponse | WorkspaceFile]
    """

    kwargs = _get_kwargs(
        workspace_id=workspace_id,
        path=path,
        revision_id=revision_id,
    )

    response = await client.get_async_httpx_client().request(**kwargs)

    return _build_response(client=client, response=response)


async def asyncio(
    workspace_id: str,
    *,
    client: AuthenticatedClient | Client,
    path: str,
    revision_id: str | Unset = UNSET,
) -> ErrorResponse | WorkspaceFile | None:
    """Read a sealed file at HEAD or a selected revision

    Args:
        workspace_id (str):
        path (str):
        revision_id (str | Unset):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        ErrorResponse | WorkspaceFile
    """

    return (
        await asyncio_detailed(
            workspace_id=workspace_id,
            client=client,
            path=path,
            revision_id=revision_id,
        )
    ).parsed
