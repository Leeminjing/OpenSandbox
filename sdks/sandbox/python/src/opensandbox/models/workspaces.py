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

"""Durable workspace references, independent of the running sandbox files API."""

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel


class _Model(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, frozen=True
    )


class Workspace(_Model):
    id: str
    head_revision_id: str

    def mount(self) -> "WorkspaceMount":
        return WorkspaceMount(workspace_id=self.id, revision_id=self.head_revision_id)


class WorkspaceMount(_Model):
    workspace_id: str
    revision_id: str


class WorkspaceRevision(WorkspaceMount):
    published: bool


class WorkspaceAttachment(WorkspaceMount):
    id: str
    state: str
    checkpoint_id: str | None = None
    result: WorkspaceRevision | None = None
