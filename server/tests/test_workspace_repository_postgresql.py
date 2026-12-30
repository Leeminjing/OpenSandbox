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

import os
import pytest

from opensandbox_server.repositories.workspaces.postgresql import PostgreSQLWorkspaceRepository
from tests.test_workspace_repository_sqlite import check_publication


def test_atomic_publication():
    dsn = os.getenv("WORKSPACE_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("Set WORKSPACE_TEST_POSTGRES_DSN to exercise PostgreSQL")
    repo = PostgreSQLWorkspaceRepository(dsn)
    try:
        check_publication(repo)
    finally:
        repo.close()
