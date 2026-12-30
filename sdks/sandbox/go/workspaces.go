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

package opensandbox

import (
	"context"
	"net/url"
)

type Workspace struct {
	ID             string `json:"id"`
	HeadRevisionID string `json:"headRevisionId"`
}

type WorkspaceRevision struct {
	WorkspaceID string `json:"workspaceId"`
	RevisionID  string `json:"revisionId"`
	Published   bool   `json:"published"`
}

type WorkspaceMount struct {
	WorkspaceID string `json:"workspaceId"`
	RevisionID  string `json:"revisionId"`
}

type WorkspaceAttachment struct {
	ID           string             `json:"id"`
	WorkspaceID  string             `json:"workspaceId"`
	RevisionID   string             `json:"revisionId"`
	State        string             `json:"state"`
	CheckpointID string             `json:"checkpointId"`
	Result       *WorkspaceRevision `json:"result"`
}

type WorkspaceFile struct {
	Path          string `json:"path"`
	ContentBase64 []byte `json:"contentBase64"`
}

func (c *LifecycleClient) CreateWorkspace(ctx context.Context, file WorkspaceFile) (*Workspace, error) {
	var result Workspace
	if err := c.doRequest(ctx, "POST", "/workspaces", file, &result); err != nil {
		return nil, err
	}
	return &result, nil
}

func (m *SandboxManager) CreateWorkspace(ctx context.Context, file WorkspaceFile) (*Workspace, error) {
	return m.lifecycle.CreateWorkspace(ctx, file)
}

func (c *LifecycleClient) GetWorkspace(ctx context.Context, workspaceID string) (*Workspace, error) {
	base := "/workspaces/" + url.PathEscape(workspaceID)
	var result Workspace
	if err := c.doRequest(ctx, "GET", base, nil, &result); err != nil {
		return nil, err
	}
	return &result, nil
}

func (m *SandboxManager) GetWorkspace(ctx context.Context, workspaceID string) (*Workspace, error) {
	return m.lifecycle.GetWorkspace(ctx, workspaceID)
}

func (c *LifecycleClient) ReadWorkspaceFile(ctx context.Context, workspaceID string, path string, revisionID string) (*WorkspaceFile, error) {
	base := "/workspaces/" + url.PathEscape(workspaceID)
	var result WorkspaceFile
	if err := c.doRequest(ctx, "GET", base+"/files?path="+url.QueryEscape(path)+revisionQuery(revisionID, "&"), nil, &result); err != nil {
		return nil, err
	}
	return &result, nil
}

func (m *SandboxManager) ReadWorkspaceFile(ctx context.Context, workspaceID string, path string, revisionID string) (*WorkspaceFile, error) {
	return m.lifecycle.ReadWorkspaceFile(ctx, workspaceID, path, revisionID)
}

func (c *LifecycleClient) WriteWorkspaceFile(ctx context.Context, workspaceID string, baseRevisionID string, file WorkspaceFile) (*WorkspaceRevision, error) {
	base := "/workspaces/" + url.PathEscape(workspaceID)
	var result WorkspaceRevision
	if err := c.doRequest(ctx, "PUT", base+"/files?baseRevisionId="+url.QueryEscape(baseRevisionID), file, &result); err != nil {
		return nil, err
	}
	return &result, nil
}

func (m *SandboxManager) WriteWorkspaceFile(ctx context.Context, workspaceID string, baseRevisionID string, file WorkspaceFile) (*WorkspaceRevision, error) {
	return m.lifecycle.WriteWorkspaceFile(ctx, workspaceID, baseRevisionID, file)
}

func (c *LifecycleClient) PinWorkspaceRevision(ctx context.Context, workspaceID string, revisionID string) (*WorkspaceRevision, error) {
	base := "/workspaces/" + url.PathEscape(workspaceID)
	var result WorkspaceRevision
	if err := c.doRequest(ctx, "GET", base+"/pin"+revisionQuery(revisionID, "?"), nil, &result); err != nil {
		return nil, err
	}
	return &result, nil
}

func (m *SandboxManager) PinWorkspaceRevision(ctx context.Context, workspaceID string, revisionID string) (*WorkspaceRevision, error) {
	return m.lifecycle.PinWorkspaceRevision(ctx, workspaceID, revisionID)
}

func (c *LifecycleClient) ForkWorkspace(ctx context.Context, workspaceID string, revisionID string) (*Workspace, error) {
	base := "/workspaces/" + url.PathEscape(workspaceID)
	var result Workspace
	if err := c.doRequest(ctx, "POST", base+"/fork?revisionId="+url.QueryEscape(revisionID), nil, &result); err != nil {
		return nil, err
	}
	return &result, nil
}

func (m *SandboxManager) ForkWorkspace(ctx context.Context, workspaceID string, revisionID string) (*Workspace, error) {
	return m.lifecycle.ForkWorkspace(ctx, workspaceID, revisionID)
}

func (c *LifecycleClient) FinishWorkspace(ctx context.Context, sandboxID string) (*WorkspaceRevision, error) {
	var result WorkspaceRevision
	if err := c.doRequest(ctx, "POST", "/sandboxes/"+url.PathEscape(sandboxID)+"/finish", nil, &result); err != nil {
		return nil, err
	}
	return &result, nil
}

func (m *SandboxManager) FinishWorkspace(ctx context.Context, sandboxID string) (*WorkspaceRevision, error) {
	return m.lifecycle.FinishWorkspace(ctx, sandboxID)
}

func revisionQuery(id, sep string) string {
	if id == "" {
		return ""
	}
	return sep + "revisionId=" + url.QueryEscape(id)
}

func (s *Sandbox) Finish(ctx context.Context) (*WorkspaceRevision, error) {
	if s.lifecycle.cache != nil {
		s.lifecycle.cache.Invalidate(s.id)
	}
	return s.lifecycle.FinishWorkspace(ctx, s.id)
}
