---
title: Durable workspaces
description: Edit immutable file revisions without a sandbox and attach a private ext4 filesystem to compute.
---

# Durable workspaces

A workspace keeps files after a sandbox stops. Use its ID to edit files without running compute. An attachment gives a sandbox a private filesystem at /workspace. Other readers see only sealed revisions.

## Prerequisites

This experimental deployment requires one Linux node with a reflink-enabled XFS volume store, the Fast Sandbox POSIX volume driver, Firecracker with KVM and checkpoint publication, a volume-enabled two-vCPU VirtIO-PCI template and a BatchSandbox GPU worker on the same node. Restrict Fastlet placement to that host. Use a trusted cluster where only the server can provision and mount these claims. Do not expose the volume store, helper socket or mount directories as sandbox host paths.

Install Python 3.10 or later with libguestfs Python bindings and a working appliance, e2fsprogs, util-linux and coreutils on the host. Enable loop mounts. Start the helper as root in the host mount namespace with the same XFS root that Fast Sandbox uses. Only the server may access the socket directory.

~~~sh
python3 components/workspace-storage/storage.py --root /mnt/volume-store --socket /run/opensandbox-storage/storage.sock
~~~

Set the server chart's workspaceNode value to that node's kubernetes.io/hostname label. In the umbrella chart set opensandbox-server.workspaceNode. Leave it empty to disable workspaces. The server requires permission to provision cluster-scoped persistent volumes and namespace-scoped claims. Run a single server with a persistent metadata store. Each private image has a logical size of 1 GiB.

## Edit and attach

The following example uses the Python SDK and a configured lifecycle endpoint. Supply the template ID in WORKSPACE_CPU_TEMPLATE.

~~~python
import os
from datetime import timedelta
from opensandbox.manager import SandboxManager
from opensandbox.sandbox import Sandbox

async def preprocess():
    manager = await SandboxManager.create()
    try:
        workspace = await manager.create_workspace("scene.json", b"{}")
        sandbox = await Sandbox.create_from_template(
            os.environ["WORKSPACE_CPU_TEMPLATE"],
            timeout=timedelta(minutes=20),
            workspace=workspace.mount(),
        )
        try:
            await sandbox.files.write_file("/workspace/scene.json", '{"camera": 1}')
            result = await sandbox.finish()
        except Exception:
            await sandbox.destroy()
            raise
        finally:
            await sandbox.close()
        return await manager.read_workspace_file(workspace.id, "scene.json", result.revision_id)
    finally:
        await manager.close()
~~~

Check the published flag on each write or finish. If another writer moved the head, read the result by revision ID or fork it. A pin resolves the selected revision without copying its blocks. Only attach GPU compute after the user confirms. Deleting a sandbox discards private changes.

A workspace pause completes when the sandbox query reports a paired checkpoint and result on the attachment. Resume the same sandbox ID to continue on a fork. Read the new workspace ID from the resumed sandbox's workspace attachment. The original head stays independent. Automatic pause and wake are disabled for workspace bindings.
