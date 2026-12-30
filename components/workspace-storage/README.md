# Workspace storage

Run the node helper on the Linux storage host as described in the [workspace guide](../../docs/guides/workspaces.md). The socket grants storage administration access. Expose it only to the lifecycle server.

Run the integration test as root with a disposable directory on reflink-enabled XFS.

```sh
WORKSPACE_XFS=/mnt/workspace-test python3 -m pytest test_storage.py -v
```

To check the real POSIX driver's writer lock and pause lease, set `FAST_SANDBOX_REPO` to a local Fast Sandbox Git repository containing the pinned commit. Build the probe in a disposable copy because it imports Go internal packages. The probe exercises storage independently of Firecracker.

```sh
probe=$(mktemp -d)
git -C "$FAST_SANDBOX_REPO" archive a44f95ba986f14dddc9fa0b7089334b8637c4b5d | tar -x -C "$probe"
cp testdata/driver.go "$probe/driver.go"
(cd "$probe" && go build -o driver driver.go)
WORKSPACE_DRIVER="$probe/driver" WORKSPACE_XFS=/mnt/workspace-test python3 -m pytest test_storage.py -v
```
