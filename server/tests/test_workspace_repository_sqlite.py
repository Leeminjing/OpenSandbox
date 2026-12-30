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

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi import HTTPException

from opensandbox_server.repositories.workspaces.sqlite import SQLiteWorkspaceRepository


def check_publication(repo):
    w = repo.create("a", "base")
    base = repo.pin("a", w.id)
    a = repo.bind(uuid4().hex, base, "layer", "k8s")
    finishing = repo.transition(a, "finishing")
    barrier = Barrier(2)

    def publish(name):
        barrier.wait(timeout=10)
        return repo.publish("a", base, name, attachment=finishing if name == "compute" else None)

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(publish, ["edit", "compute"]))
    assert sum(r.published for r in results) == 1
    assert repo.pin("a", w.id) == next(r for r in results if r.published)
    for result in results:
        assert repo.pin("a", w.id, result.revision_id) == result
    with pytest.raises(HTTPException):
        repo.publish("a", base, "duplicate", attachment=finishing)
    with pytest.raises(HTTPException):
        repo.pin("a", w.id, "duplicate")
    with pytest.raises(HTTPException):
        repo.pin("b", w.id, "compute")


def test_atomic_publication(tmp_path):
    check_publication(SQLiteWorkspaceRepository(tmp_path / "ws.db"))
