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

"""Both backends use the same publication and attachment transactions."""

from abc import ABC, abstractmethod
from contextlib import AbstractContextManager
from typing import Any
from uuid import uuid4

from fastapi import HTTPException

from opensandbox_server.services.workspaces.models import (
    Workspace,
    WorkspaceRevision,
    WorkspaceAttachment,
)


def conflict():
    return HTTPException(
        409,
        detail={
            "code": "WORKSPACE::CONFLICT",
            "message": "Attachment state changed or operation is invalid.",
        },
    )


class WorkspaceRepository(ABC):
    @abstractmethod
    def connection(self) -> AbstractContextManager[Any]: ...

    @abstractmethod
    def close(self) -> None: ...

    def initialize(self):
        with self.connection() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS workspaces (
                id TEXT PRIMARY KEY, namespace TEXT NOT NULL, head_revision_id TEXT NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS workspace_revisions (
                workspace_id TEXT NOT NULL REFERENCES workspaces(id),
                revision_id TEXT NOT NULL, published INTEGER NOT NULL,
                PRIMARY KEY (workspace_id, revision_id))""")
            db.execute("""CREATE TABLE IF NOT EXISTS workspace_attachments (
                id TEXT PRIMARY KEY, sandbox_id TEXT NOT NULL, workspace_id TEXT NOT NULL,
                revision_id TEXT NOT NULL, layer TEXT NOT NULL, backend TEXT NOT NULL,
                state TEXT NOT NULL, checkpoint_id TEXT, disk_identity TEXT, result_id TEXT,
                current_binding INTEGER NOT NULL DEFAULT 1,
                FOREIGN KEY (workspace_id, revision_id) REFERENCES workspace_revisions(workspace_id, revision_id),
                FOREIGN KEY (workspace_id, result_id) REFERENCES workspace_revisions(workspace_id, revision_id))""")
            db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS workspace_current_binding
                ON workspace_attachments(sandbox_id) WHERE current_binding=1""")

    def _create(self, db, ns, revision):
        workspace = Workspace(id=uuid4().hex, head_revision_id=revision)
        db.execute("INSERT INTO workspaces VALUES (?, ?, ?)", (workspace.id, ns, revision))
        db.execute("INSERT INTO workspace_revisions VALUES (?, ?, 1)", (workspace.id, revision))
        return workspace

    def create(self, ns, revision):
        with self.connection() as db:
            return self._create(db, ns, revision)

    def pin(self, ns, workspace, revision=None):
        with self.connection() as db:
            row = db.execute(
                """SELECT r.revision_id, r.published FROM workspaces w
                JOIN workspace_revisions r ON w.id=r.workspace_id
                WHERE w.namespace=? AND w.id=? AND r.revision_id=COALESCE(?,w.head_revision_id)""",
                (ns, workspace, revision),
            ).fetchone()
            if not row:
                raise HTTPException(
                    404,
                    detail={
                        "code": "WORKSPACE::NOT_FOUND",
                        "message": "Workspace or revision not found.",
                    },
                )
            return WorkspaceRevision(
                workspace_id=workspace, revision_id=row[0], published=bool(row[1])
            )

    def _bind(self, db, sandbox, mount, layer, backend, state):
        a = WorkspaceAttachment(
            id=uuid4().hex,
            workspace_id=mount.workspace_id,
            revision_id=mount.revision_id,
            state=state,
        )
        db.execute(
            """INSERT INTO workspace_attachments
            (id,sandbox_id,workspace_id,revision_id,layer,backend,state) VALUES (?,?,?,?,?,?,?)""",
            (a.id, sandbox, a.workspace_id, a.revision_id, layer, backend, state),
        )
        return a

    def bind(self, sandbox, mount, layer, backend):
        with self.connection() as db:
            return self._bind(db, sandbox, mount, layer, backend, "attaching")

    def lookup(self, ns, sandbox):
        with self.connection() as db:
            row = db.execute(
                """SELECT a.id,a.workspace_id,a.revision_id,a.state,a.checkpoint_id,
                a.result_id,r.published,a.layer,a.backend,a.disk_identity,w.namespace
                FROM workspace_attachments a JOIN workspaces w ON a.workspace_id=w.id
                LEFT JOIN workspace_revisions r ON r.workspace_id=w.id AND r.revision_id=a.result_id
                WHERE a.sandbox_id=? AND a.current_binding=1""",
                (sandbox,),
            ).fetchone()
            if not row:
                return None
            if row[10] != ns:
                raise HTTPException(
                    404, detail={"code": "SANDBOX::NOT_FOUND", "message": "Sandbox not found."}
                )
            result = (
                WorkspaceRevision(workspace_id=row[1], revision_id=row[5], published=bool(row[6]))
                if row[5]
                else None
            )
            return (
                WorkspaceAttachment(
                    id=row[0],
                    workspace_id=row[1],
                    revision_id=row[2],
                    state=row[3],
                    checkpoint_id=row[4],
                    result=result,
                ),
                row[7],
                row[8],
                row[9],
            )

    def transition(self, a, state):
        with self.connection() as db:
            if (
                db.execute(
                    """UPDATE workspace_attachments SET state=?
                WHERE id=? AND state=? AND current_binding=1""",
                    (state, a.id, a.state),
                ).rowcount
                != 1
            ):
                raise conflict()
            return a.model_copy(update={"state": state})

    def resume(self, ns, a, layer):
        with self.connection() as db:
            if (
                db.execute(
                    """UPDATE workspace_attachments SET current_binding=0,state='closed'
                WHERE id=? AND state='paused' AND checkpoint_id=? AND result_id=? AND current_binding=1""",
                    (a.id, a.checkpoint_id, a.result.revision_id),
                ).rowcount
                != 1
            ):
                raise conflict()
            fork = self._create(db, ns, a.result.revision_id)
            sandbox = db.execute(
                "SELECT sandbox_id FROM workspace_attachments WHERE id=?", (a.id,)
            ).fetchone()[0]
            return self._bind(
                db,
                sandbox,
                WorkspaceRevision(
                    workspace_id=fork.id, revision_id=fork.head_revision_id, published=True
                ),
                layer,
                "fsb",
                "resuming",
            )

    def cancel_resume(self, previous, pending):
        """Reinstate the paired binding only when the backend rejected resume."""
        with self.connection() as db:
            if (
                db.execute(
                    """UPDATE workspace_attachments SET current_binding=0,state='aborted'
                WHERE id=? AND state='resuming' AND current_binding=1""",
                    (pending.id,),
                ).rowcount
                != 1
            ):
                raise conflict()
            # GET may have exposed the fork while the resume RPC was outstanding.
            # Its files and any concurrent edits remain independent of the binding.
            if (
                db.execute(
                    "UPDATE workspace_attachments SET current_binding=1, state='paused' WHERE id=? AND current_binding=0",
                    (previous.id,),
                ).rowcount
                != 1
            ):
                raise conflict()

    def publish(self, ns, base, revision, *, attachment=None, checkpoint=None, identity=None):
        with self.connection() as db:
            if (
                db.execute(
                    """INSERT INTO workspace_revisions (workspace_id,revision_id,published)
                SELECT w.id,?,0 FROM workspaces w JOIN workspace_revisions r ON w.id=r.workspace_id
                WHERE w.id=? AND w.namespace=? AND r.revision_id=?""",
                    (revision, base.workspace_id, ns, base.revision_id),
                ).rowcount
                != 1
            ):
                raise conflict()
            if attachment:
                state = "paused" if checkpoint else "closed"
                if (
                    db.execute(
                        """UPDATE workspace_attachments SET result_id=?,checkpoint_id=?,disk_identity=?,state=?
                    WHERE id=? AND workspace_id=? AND revision_id=? AND state=? AND current_binding=1""",
                        (
                            revision,
                            checkpoint,
                            identity,
                            state,
                            attachment.id,
                            base.workspace_id,
                            base.revision_id,
                            "pausing" if checkpoint else "finishing",
                        ),
                    ).rowcount
                    != 1
                ):
                    raise conflict()
            won = (
                db.execute(
                    """UPDATE workspaces SET head_revision_id=?
                WHERE id=? AND namespace=? AND head_revision_id=?""",
                    (revision, base.workspace_id, ns, base.revision_id),
                ).rowcount
                == 1
            )
            if won:
                db.execute(
                    "UPDATE workspace_revisions SET published=1 WHERE workspace_id=? AND revision_id=?",
                    (base.workspace_id, revision),
                )
            return WorkspaceRevision(
                workspace_id=base.workspace_id, revision_id=revision, published=won
            )
