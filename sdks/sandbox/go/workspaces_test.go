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
	"encoding/json"
	"io"
	"net/http"
	"testing"
)

func TestWorkspaceConflictRemainsReadable(t *testing.T) {
	_, client := newLifecycleServer(t, func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		switch r.Method {
		case "PUT":
			var file WorkspaceFile
			if json.NewDecoder(r.Body).Decode(&file) != nil || string(file.ContentBase64) != "edited" || r.URL.Query().Get("baseRevisionId") != "v2" {
				t.Error("invalid edit")
			}
			io.WriteString(w, `{"workspaceId":"w","revisionId":"vx","published":false}`)
		case "GET":
			if r.URL.Query().Get("revisionId") != "vx" || r.URL.Query().Get("path") != "a+b" {
				t.Error("lost revision or filename")
			}
			io.WriteString(w, `{"path":"a+b","contentBase64":"ZWRpdGVk"}`)
		}
	})
	m := SandboxManager{lifecycle: client}
	result, err := m.WriteWorkspaceFile(context.Background(), "w", "v2", WorkspaceFile{Path: "a+b", ContentBase64: []byte("edited")})
	if err != nil || result.Published {
		t.Fatalf("unexpected result %v %v", result, err)
	}
	file, err := m.ReadWorkspaceFile(context.Background(), "w", "a+b", result.RevisionID)
	if err != nil || string(file.ContentBase64) != "edited" {
		t.Fatalf("missing result %v %v", file, err)
	}
}
