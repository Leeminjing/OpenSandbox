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

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, TypeVar

from attrs import define as _attrs_define
from attrs import field as _attrs_field

from ..types import UNSET, Unset

if TYPE_CHECKING:
    from ..models.workspace_revision import WorkspaceRevision


T = TypeVar("T", bound="WorkspaceAttachment")


@_attrs_define
class WorkspaceAttachment:
    """
    Attributes:
        id (str):
        workspace_id (str):
        revision_id (str): Base revision of this binding
        state (str): Current attachment state
        checkpoint_id (str | Unset): Present after durable pause pairing. Resume restores this checkpoint on a fork.
        result (WorkspaceRevision | Unset):
    """

    id: str
    workspace_id: str
    revision_id: str
    state: str
    checkpoint_id: str | Unset = UNSET
    result: WorkspaceRevision | Unset = UNSET
    additional_properties: dict[str, Any] = _attrs_field(init=False, factory=dict)

    def to_dict(self) -> dict[str, Any]:
        id = self.id

        workspace_id = self.workspace_id

        revision_id = self.revision_id

        state = self.state

        checkpoint_id = self.checkpoint_id

        result: dict[str, Any] | Unset = UNSET
        if not isinstance(self.result, Unset):
            result = self.result.to_dict()

        field_dict: dict[str, Any] = {}
        field_dict.update(self.additional_properties)
        field_dict.update(
            {
                "id": id,
                "workspaceId": workspace_id,
                "revisionId": revision_id,
                "state": state,
            }
        )
        if checkpoint_id is not UNSET:
            field_dict["checkpointId"] = checkpoint_id
        if result is not UNSET:
            field_dict["result"] = result

        return field_dict

    @classmethod
    def from_dict(cls: type[T], src_dict: Mapping[str, Any]) -> T:
        from ..models.workspace_revision import WorkspaceRevision

        d = dict(src_dict)
        id = d.pop("id")

        workspace_id = d.pop("workspaceId")

        revision_id = d.pop("revisionId")

        state = d.pop("state")

        checkpoint_id = d.pop("checkpointId", UNSET)

        _result = d.pop("result", UNSET)
        result: WorkspaceRevision | Unset
        if isinstance(_result, Unset):
            result = UNSET
        else:
            result = WorkspaceRevision.from_dict(_result)

        workspace_attachment = cls(
            id=id,
            workspace_id=workspace_id,
            revision_id=revision_id,
            state=state,
            checkpoint_id=checkpoint_id,
            result=result,
        )

        workspace_attachment.additional_properties = d
        return workspace_attachment

    @property
    def additional_keys(self) -> list[str]:
        return list(self.additional_properties.keys())

    def __getitem__(self, key: str) -> Any:
        return self.additional_properties[key]

    def __setitem__(self, key: str, value: Any) -> None:
        self.additional_properties[key] = value

    def __delitem__(self, key: str) -> None:
        del self.additional_properties[key]

    def __contains__(self, key: str) -> bool:
        return key in self.additional_properties
