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

from contextlib import contextmanager
from psycopg_pool import ConnectionPool

from .base import WorkspaceRepository


class _Connection:
    def __init__(self, connection):
        self.connection = connection

    def execute(self, sql, params=()):
        return self.connection.execute(sql.replace("?", "%s"), params)


class PostgreSQLWorkspaceRepository(WorkspaceRepository):
    def __init__(self, dsn, **kwargs):
        self.pool = ConnectionPool(dsn, open=False, **kwargs)
        self.pool.open(wait=True)
        try:
            self.initialize()
        except Exception:
            self.close()
            raise

    @contextmanager
    def connection(self):
        with self.pool.connection() as db:
            yield _Connection(db)

    def close(self):
        self.pool.close()
