// Copyright 2026 The OpenSandbox Authors
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

// Compile inside the pinned fast-sandbox module to exercise its internal POSIX driver.
package main

import (
	"context"
	"fmt"
	"os"

	"fast-sandbox/internal/protocol/fastlet"
	"fast-sandbox/internal/volume/contract"
	"fast-sandbox/internal/volume/drivers/posix"
)

func check(err error) {
	if err != nil {
		panic(err)
	}
}

func wait(state string) {
	fmt.Println(state)
	var command string
	_, err := fmt.Scanln(&command)
	check(err)
	if command != "continue" {
		panic("unexpected command")
	}
}

func main() {
	ctx := context.Background()
	backend, err := posix.Open(ctx, posix.Config{MountPath: os.Args[1], NodeName: "worker"})
	check(err)
	defer backend.Close()
	d := backend.Driver
	owner := fastlet.SandboxIdentity{Namespace: os.Args[2], Name: "a", SandboxUID: "uid", InstanceGeneration: 1}
	req := contract.VolumeRequest{ClaimName: os.Args[3], SizeBytes: 1 << 30, DefaultFSUUID: os.Args[4]}
	disk, err := d.Prepare(ctx, owner, req)
	check(err)
	check(d.MarkMounted(ctx, owner, req.ClaimName))
	wait("running")
	handle, err := d.SyncPause(ctx, owner, req.ClaimName)
	check(err)
	other := owner
	other.SandboxUID = "other"
	if _, err := d.Prepare(ctx, other, req); err == nil {
		panic("paused writer lost its lease")
	}
	wait("paused")
	owner.InstanceGeneration++
	restored, err := d.PrepareResume(ctx, owner, handle)
	check(err)
	if restored != disk || restored.FSUUID != req.DefaultFSUUID {
		panic("disk changed on resume")
	}
	wait("resumed")
	check(d.Release(ctx, owner, req.ClaimName, contract.ReleaseOptions{}))
}
