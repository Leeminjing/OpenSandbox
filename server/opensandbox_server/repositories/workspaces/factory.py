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

from functools import cache

from opensandbox_server.config import get_config
from .base import WorkspaceRepository


@cache
def get_workspace_repository() -> WorkspaceRepository:
    store = get_config().store
    if store.type == "sqlite":
        from .sqlite import SQLiteWorkspaceRepository

        return SQLiteWorkspaceRepository(store.path)
    from .postgresql import PostgreSQLWorkspaceRepository

    pg = store.postgresql
    if not pg.dsn:
        raise ValueError("Workspace store requires a PostgreSQL DSN.")
    return PostgreSQLWorkspaceRepository(
        pg.dsn.get_secret_value(),
        min_size=pg.min_pool_size,
        max_size=pg.max_pool_size,
        timeout=pg.pool_timeout_seconds,
        kwargs={"connect_timeout": pg.connect_timeout_seconds},
    )


def close_workspace_repository():
    if get_workspace_repository.cache_info().currsize:
        get_workspace_repository().close()
        get_workspace_repository.cache_clear()
