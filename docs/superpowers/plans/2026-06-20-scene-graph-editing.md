# Scene Graph Editing Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add an Edit mode to the 3D scene-graph viewer so a user can resize a room's 3D bbox by dragging face handles, add/remove room↔object relationships, delete rooms (objects fall back to `unassigned`), see all edits live, and persist them back to `scene_graph.json` via a new backend endpoint.

**Architecture:** Backend gains one `PUT /scene_graph` endpoint (in `mcp_service/app.py`) backed by a pure, unit-tested write helper (`mcp_service/scene_graph_io.py`) that atomically rewrites `room_102344193/output/scene_graph.json`. The frontend (`viewer_template.html`) gets an Edit toggle, an edit sub-area, in-memory graph-mutation ops over the loaded `g` object, bbox face-handle dragging, and a "save to server" button — all updating the Three.js scene in real time. Furniture GLBs are never moved or removed; only the graph layer (markers/edges/bbox) changes.

**Tech Stack:** Python 3.11 + FastAPI (`scenegraph` conda env, no pytest — dependency-free assert runner), Three.js r160 (single self-contained HTML file).

---

## Background the engineer needs

- **Two copies of the viewer:** the source of truth is `viewer_template.html` at the repo root. `build_scene_graph.py` copies it to `room_102344193/output/scene_graph_viewer.html`, which is what the backend serves. Because we are not regenerating the graph (that needs the habitat env), **after editing `viewer_template.html` we copy it to the output path manually** so the running server picks it up.
- **The backend** (`mcp_service/app.py`) runs in the `scenegraph` env and serves the viewer statically from `room_102344193/` (so `/output/scene_graph_viewer.html` and `./scene_graph.json` resolve). Routes registered before the `app.mount("/", ...)` line take precedence over static files.
- **Tests** in this repo use a dependency-free assert runner (no pytest): a module with `test_*` functions and an `if __name__ == "__main__"` runner, executed via `conda run -n scenegraph python -m mcp_service.<module>`. See `mcp_service/test_query.py` for the pattern.
- **The graph JSON shape** (loaded into the frontend as `g`):
  - `g.nodes.scene` = `{ id:"scene", bbox, bbox_3d, rooms:[room_id,...] }`
  - `g.nodes.rooms` = list of `{ id, type, bbox_xz, bbox_3d:{min,max}, centroid, object_ids:[...] }`, **including a logical `unassigned` room node**.
  - `g.nodes.objects` = list of `{ id, category, translation, ..., bbox_3d, render_asset, room }`.
  - `g.edges` = flat list of `[parent, child]`: one `["scene", room_id]` per room, one `[room_id, obj_id]` per object.
- **Invariant the editor must preserve:** every object has exactly one parent-room edge whose parent matches the object's `.room` field.
- **Existing JSON indentation** is 2 spaces (`build_scene_graph.py` uses `json.dump(..., indent=2)`); the write helper must match (`indent=2`) to minimize diff churn.

---

## Task 1: Pure atomic write helper for the scene graph

**Files:**
- Create: `mcp_service/scene_graph_io.py`
- Test: `mcp_service/test_scene_graph_io.py`

- [ ] **Step 1: Write the failing test**

Create `mcp_service/test_scene_graph_io.py`:

```python
"""Dependency-free assert tests for scene_graph_io (run via python -m)."""
import json
import os
import tempfile

from mcp_service.scene_graph_io import save_scene_graph, validate_scene_graph


def test_roundtrip_through_disk():
    data = {"nodes": {"scene": {}, "rooms": [], "objects": []},
            "edges": [["scene", "room_0"], ["room_0", "obj_1"]]}
    d = tempfile.mkdtemp()
    p = os.path.join(d, "sg.json")
    save_scene_graph(data, p)
    with open(p) as f:
        back = json.load(f)
    assert back == data, back


def test_rejects_non_dict():
    try:
        validate_scene_graph([1, 2, 3])
        assert False, "expected ValueError"
    except ValueError:
        pass


def test_rejects_missing_keys():
    try:
        validate_scene_graph({"nodes": {}})
        assert False, "expected ValueError"
    except ValueError:
        pass


def test_bad_body_leaves_existing_file_unchanged():
    d = tempfile.mkdtemp()
    p = os.path.join(d, "sg.json")
    orig = {"nodes": {}, "edges": []}
    with open(p, "w") as f:
        json.dump(orig, f)
    try:
        save_scene_graph({"bad": 1}, p)
        assert False, "expected ValueError"
    except ValueError:
        pass
    with open(p) as f:
        assert json.load(f) == orig, "file was modified on invalid input"


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items())
           if k.startswith("test_") and callable(v)]
    for fn in fns:
        fn()
        print("ok", fn.__name__)
    print("all passed")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `conda run -n scenegraph python -m mcp_service.test_scene_graph_io`
Expected: FAIL — `ModuleNotFoundError: No module named 'mcp_service.scene_graph_io'`.

- [ ] **Step 3: Write minimal implementation**

Create `mcp_service/scene_graph_io.py`:

```python
"""Atomic validate + write helpers for scene_graph.json (no third-party deps)."""
import json
import os
import tempfile


def validate_scene_graph(data):
    """Raise ValueError unless data looks like a scene graph (nodes + edges)."""
    if not isinstance(data, dict):
        raise ValueError("scene graph must be a JSON object")
    if "nodes" not in data or "edges" not in data:
        raise ValueError("scene graph must have 'nodes' and 'edges'")
    if not isinstance(data["nodes"], dict):
        raise ValueError("'nodes' must be an object")
    if not isinstance(data["edges"], list):
        raise ValueError("'edges' must be a list")


def save_scene_graph(data, path):
    """Validate, then atomically write data to path (temp file + os.replace)."""
    validate_scene_graph(data)
    target = os.path.abspath(path)
    d = os.path.dirname(target)
    fd, tmp = tempfile.mkstemp(dir=d, suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, target)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise
```

- [ ] **Step 4: Run test to verify it passes**

Run: `conda run -n scenegraph python -m mcp_service.test_scene_graph_io`
Expected: PASS — prints `ok test_...` for each test then `all passed`.

- [ ] **Step 5: Commit**

```bash
git add mcp_service/scene_graph_io.py mcp_service/test_scene_graph_io.py
git commit -m "feat: atomic scene_graph.json write helper with validation"
```

---

## Task 2: PUT /scene_graph endpoint

**Files:**
- Modify: `mcp_service/app.py` (imports near line 10-21; new route before `app.mount` at line 126)

- [ ] **Step 1: Add the import for the write helper and JSONResponse**

In `mcp_service/app.py`, change the response import (currently line 16):

```python
from fastapi.responses import StreamingResponse
```

to:

```python
from fastapi.responses import JSONResponse, StreamingResponse
```

Then, after the existing `from mcp_service.agent import run_agent, stream_agent` line (line 21), add:

```python
from mcp_service.scene_graph_io import save_scene_graph
```

- [ ] **Step 2: Add the endpoint before the static mount**

In `mcp_service/app.py`, immediately **before** the line `app.mount("/", StaticFiles(...))` (line 126), insert:

```python
@app.put("/scene_graph")
async def put_scene_graph(req: Request):
    """Overwrite room_102344193/output/scene_graph.json with the posted graph."""
    try:
        body = await req.json()
    except Exception:
        return JSONResponse({"ok": False, "error": "invalid JSON body"},
                            status_code=400)
    path = os.path.join(ROOM_DIR, "output", "scene_graph.json")
    try:
        save_scene_graph(body, path)
    except ValueError as e:
        return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
    return {"ok": True}
```

- [ ] **Step 3: Verify the app imports cleanly**

Run: `conda run -n scenegraph python -c "import mcp_service.app; print('import ok')"`
Expected: prints `import ok` with no traceback.

- [ ] **Step 4: Smoke-test the endpoint round-trip**

This test starts the server, PUTs the current graph back unchanged, and checks the file still parses. Run:

```bash
cp room_102344193/output/scene_graph.json /tmp/sg_backup.json
conda run -n scenegraph uvicorn mcp_service.app:app --port 8011 &
sleep 4
curl -s -X PUT http://localhost:8011/scene_graph \
  -H 'Content-Type: application/json' \
  --data-binary @/tmp/sg_backup.json
echo
curl -s -X PUT http://localhost:8011/scene_graph \
  -H 'Content-Type: application/json' --data '{"bad":1}' -w ' [%{http_code}]'
echo
kill %1
conda run -n scenegraph python -c "import json; json.load(open('room_102344193/output/scene_graph.json')); print('file still valid')"
```

Expected: first curl prints `{"ok":true}`; second prints an error JSON with `[400]`; final line prints `file still valid`.

- [ ] **Step 5: Commit**

```bash
git add mcp_service/app.py
git commit -m "feat: PUT /scene_graph endpoint to persist viewer edits"
```

---

## Task 3: Frontend enabling refactor — node registries + rebuildEdges()

No JS test harness exists; frontend tasks are verified manually in the browser (Task 8). Keep edits minimal and exact.

**Files:**
- Modify: `viewer_template.html`

- [ ] **Step 1: Add node registries next to the existing lookup maps**

In `viewer_template.html`, find (around line 222-223):

```js
  const objById = {}; for (const o of g.nodes.objects) objById[o.id] = o;
  const roomById = {}; for (const r of g.nodes.rooms) roomById[r.id] = r;
```

Add two registry maps right after them:

```js
  const markerById = {};   // node id -> marker Mesh (objects, rooms, scene)
  const labelById = {};    // node id -> label Sprite (objects, rooms)
```

- [ ] **Step 2: Record object markers/labels in the registries**

Find the object loop body (around line 235-239):

```js
    m.position.copy(p); m.userData.nodeId = o.id; pickable.push(m); scene.add(m);
    const lab = textSprite(o.category, 0.16);
    lab.position.copy(p).add(new THREE.Vector3(0, 0.16, 0));
    lab.visible = objLabelToggle.checked;
    scene.add(lab); objLabels.push(lab);
```

Replace with (adds the two registry assignments):

```js
    m.position.copy(p); m.userData.nodeId = o.id; pickable.push(m); scene.add(m);
    markerById[o.id] = m;
    const lab = textSprite(o.category, 0.16);
    lab.position.copy(p).add(new THREE.Vector3(0, 0.16, 0));
    lab.visible = objLabelToggle.checked;
    scene.add(lab); objLabels.push(lab); labelById[o.id] = lab;
```

- [ ] **Step 3: Record room markers/labels in the registries**

Find the room loop body (around line 254-257):

```js
    m.position.copy(p); m.userData.nodeId = r.id; pickable.push(m); scene.add(m);
    const lab = textSprite(r.type, 0.34);
    lab.position.copy(p).add(new THREE.Vector3(0, 0.4, 0));
    scene.add(lab); roomLabels.push(lab);
```

Replace with:

```js
    m.position.copy(p); m.userData.nodeId = r.id; pickable.push(m); scene.add(m);
    markerById[r.id] = m;
    const lab = textSprite(r.type, 0.34);
    lab.position.copy(p).add(new THREE.Vector3(0, 0.4, 0));
    scene.add(lab); roomLabels.push(lab); labelById[r.id] = lab;
```

- [ ] **Step 4: Record the scene marker in the registry**

Find (around line 266):

```js
  sm.position.copy(center); sm.userData.nodeId = 'scene'; pickable.push(sm); scene.add(sm);
```

Replace with:

```js
  sm.position.copy(center); sm.userData.nodeId = 'scene'; pickable.push(sm); scene.add(sm);
  markerById['scene'] = sm;
```

- [ ] **Step 5: Replace the one-shot edge creation with a reusable rebuildEdges()**

Find the hierarchy-edges block (around line 268-275):

```js
  // hierarchy edges (drawn on top so the tree stays readable through furniture)
  const pts = [];
  for (const [a, b] of g.edges) {
    if (pos[a] && pos[b]) { pts.push(pos[a].clone(), pos[b].clone()); }
  }
  const eg = new THREE.BufferGeometry().setFromPoints(pts);
  scene.add(new THREE.LineSegments(eg, new THREE.LineBasicMaterial({
    color: 0xbbbbbb, transparent: true, opacity: 0.45, depthTest: false })));
```

Replace with:

```js
  // hierarchy edges (drawn on top so the tree stays readable through furniture).
  // Kept in a single LineSegments rebuilt from the live g.edges after edits.
  let edgeLines = null;
  function rebuildEdges() {
    if (edgeLines) { scene.remove(edgeLines); edgeLines.geometry.dispose(); }
    const pts = [];
    for (const [a, b] of g.edges) {
      if (pos[a] && pos[b]) { pts.push(pos[a].clone(), pos[b].clone()); }
    }
    const eg = new THREE.BufferGeometry().setFromPoints(pts);
    edgeLines = new THREE.LineSegments(eg, new THREE.LineBasicMaterial({
      color: 0xbbbbbb, transparent: true, opacity: 0.45, depthTest: false }));
    scene.add(edgeLines);
  }
  rebuildEdges();
```

- [ ] **Step 6: Copy to the served output and sanity-check it still renders**

```bash
cp viewer_template.html room_102344193/output/scene_graph_viewer.html
grep -c "rebuildEdges" room_102344193/output/scene_graph_viewer.html
```

Expected: prints `2` (definition + initial call). The viewer should look unchanged when served (verified in Task 8); this task is a pure refactor.

- [ ] **Step 7: Commit**

```bash
git add viewer_template.html room_102344193/output/scene_graph_viewer.html
git commit -m "refactor: viewer node registries + rebuildEdges() for editing"
```

---

## Task 4: Edit-mode UI (toggle, edit sub-area, save-to-server button)

**Files:**
- Modify: `viewer_template.html` (CSS in `<style>`; markup in `#panel`)

- [ ] **Step 1: Add CSS for the edit sub-area**

In `viewer_template.html`, find the `#saveJson:hover` rule (around line 33):

```css
  #saveJson:hover { background: #3b7bf0; }
```

Add right after it:

```css
  #editArea { margin: 4px 0 6px; padding: 8px; border-radius: 4px;
              background: rgba(0,0,0,.25); }
  #editArea .row.ctrl span { width: 34px; color: #9aa; }
  #editArea input[type=text] { flex: 1; min-width: 0; padding: 4px; }
  #editArea .edbtns { display: flex; gap: 6px; margin: 6px 0; }
  #editArea .edbtns button, #saveServer { padding: 6px 8px; border: none;
              border-radius: 4px; background: #2d6cdf; color: #fff;
              font-size: 12px; cursor: pointer; }
  #editArea .edbtns button:hover, #saveServer:hover { background: #3b7bf0; }
  #edDelRoom { background: #b23b3b !important; }
  #edDelRoom:hover { background: #c84a4a !important; }
  #saveServer { width: 100%; margin-top: 4px; }
  #edStatus { font-size: 11px; color: #9bb39b; min-height: 14px; margin-top: 4px;
              white-space: pre-wrap; }
  #edStatus.err { color: #e88; }
```

- [ ] **Step 2: Add the Edit toggle and edit sub-area markup**

In `viewer_template.html`, find the Chinese-labels row and the following info title (around line 75-79):

```html
  <div class="row">
    <label class="check"><input id="langToggle" type="checkbox" /> 中文标签 (Chinese labels)</label>
  </div>
  <div class="panel-title" id="infoTitle">Selected node (JSON)</div>
```

Replace with (inserts the toggle + sub-area between them):

```html
  <div class="row">
    <label class="check"><input id="langToggle" type="checkbox" /> 中文标签 (Chinese labels)</label>
  </div>
  <div class="row">
    <label class="check"><input id="editToggle" type="checkbox" /> 编辑模式 (Edit)</label>
  </div>
  <div id="editArea" style="display:none;">
    <div class="row ctrl"><span>room</span><input id="edRoom" type="text" placeholder="room_0" /></div>
    <div class="row ctrl"><span>obj</span><input id="edObj" type="text" placeholder="obj_12" /></div>
    <div class="edbtns">
      <button id="edAdd" title="把 obj 加入 room">添加关系</button>
      <button id="edDel" title="把 obj 从 room 移到 unassigned">删除关系</button>
      <button id="edDelRoom" title="删除 room，其物体并入 unassigned">删除房间</button>
    </div>
    <div id="edStatus"></div>
    <button id="saveServer">保存到服务器 ⬆</button>
    <div style="font-size:11px;color:#9aa;margin-top:6px;">选中房间后可拖动其包围盒上的红色手柄改大小。</div>
  </div>
  <div class="panel-title" id="infoTitle">Selected node (JSON)</div>
```

- [ ] **Step 3: Copy to output and verify markup presence**

```bash
cp viewer_template.html room_102344193/output/scene_graph_viewer.html
grep -c "editArea\|editToggle\|saveServer" room_102344193/output/scene_graph_viewer.html
```

Expected: prints a count `>= 4` (ids referenced in CSS + markup).

- [ ] **Step 4: Commit**

```bash
git add viewer_template.html room_102344193/output/scene_graph_viewer.html
git commit -m "feat: edit-mode toggle + edit sub-area UI in viewer"
```

---

## Task 5: Graph mutation ops (addRel / delRel / delRoom) + wiring

**Files:**
- Modify: `viewer_template.html` (inside the `fetch('./scene_graph.json').then(g => { ... })` closure, after `rebuildEdges()` from Task 3)

- [ ] **Step 1: Add the mutation ops and helpers**

In `viewer_template.html`, find the `rebuildEdges();` initial call added in Task 3 (inside the fetch closure). Immediately after it, insert:

```js
  // ----- Edit-mode graph mutations (operate on the in-memory g, then refresh) -----
  const edRoom = document.getElementById('edRoom');
  const edObj = document.getElementById('edObj');
  const edStatus = document.getElementById('edStatus');
  function status(msg, isErr) {
    edStatus.textContent = msg;
    edStatus.className = isErr ? 'err' : '';
  }
  // Recolor an object marker to its current room's color.
  function recolorObj(objId) {
    const m = markerById[objId]; if (!m) return;
    const c = roomColor[objById[objId].room] || 0xffffff;
    m.material.color.set(c); m.material.emissive.set(c);
  }
  // Move an object node from its current room to targetId (both must exist).
  function moveObject(objId, targetId) {
    const obj = objById[objId];
    const old = obj.room;
    if (roomById[old]) {
      const arr = roomById[old].object_ids;
      const i = arr.indexOf(objId); if (i >= 0) arr.splice(i, 1);
    }
    g.edges = g.edges.filter(e => !(e[0] === old && e[1] === objId));
    roomById[targetId].object_ids.push(objId);
    g.edges.push([targetId, objId]);
    obj.room = targetId;
    recolorObj(objId);
  }
  // Remove a node's marker + label from the scene (NOT shared geometry).
  function removeMarker(id) {
    const m = markerById[id];
    if (m) {
      scene.remove(m);
      const pi = pickable.indexOf(m); if (pi >= 0) pickable.splice(pi, 1);
      delete markerById[id];
    }
    const l = labelById[id];
    if (l) { scene.remove(l); delete labelById[id]; }
    delete pos[id];
  }
  function addRel(roomId, objId) {
    if (!roomById[roomId]) return status('未知房间: ' + roomId, true);
    if (!objById[objId]) return status('未知物体: ' + objId, true);
    if (objById[objId].room === roomId) return status(objId + ' 已在 ' + roomId, false);
    moveObject(objId, roomId);
    rebuildEdges();
    status('已将 ' + objId + ' 加入 ' + roomId, false);
  }
  function delRel(roomId, objId) {
    if (!roomById[roomId]) return status('未知房间: ' + roomId, true);
    if (!objById[objId]) return status('未知物体: ' + objId, true);
    if (objById[objId].room !== roomId) return status(objId + ' 不在 ' + roomId, true);
    if (roomId === 'unassigned') return status(objId + ' 已是 unassigned', false);
    moveObject(objId, 'unassigned');
    rebuildEdges();
    status('已解除 ' + objId + ' 与 ' + roomId + ' 的关系（移入 unassigned）', false);
  }
  function delRoom(roomId) {
    if (roomId === 'scene' || roomId === 'unassigned')
      return status('不能删除 ' + roomId, true);
    if (!roomById[roomId]) return status('未知房间: ' + roomId, true);
    for (const oid of roomById[roomId].object_ids.slice()) moveObject(oid, 'unassigned');
    g.edges = g.edges.filter(e => e[0] !== roomId && e[1] !== roomId);
    g.nodes.rooms = g.nodes.rooms.filter(r => r.id !== roomId);
    delete roomById[roomId];
    const si = g.nodes.scene.rooms.indexOf(roomId);
    if (si >= 0) g.nodes.scene.rooms.splice(si, 1);
    removeMarker(roomId);
    if (selected && selected.userData.nodeId === roomId) {
      selected = null; clearHandles(); showBBox(null);
    }
    rebuildEdges();
    status('已删除房间 ' + roomId + '，其物体并入 unassigned', false);
  }
```

Note: `clearHandles()` and `showHandles()` are defined in Task 6. They are only *called* here inside `delRoom`; since both functions live in the same closure and are hoisted/defined before any edit can fire, the reference resolves at call time. Implement Task 6 before manual testing.

- [ ] **Step 2: Wire the buttons (still inside the fetch closure)**

Right after the ops above, add:

```js
  document.getElementById('edAdd').addEventListener('click',
    () => addRel(edRoom.value.trim(), edObj.value.trim()));
  document.getElementById('edDel').addEventListener('click',
    () => delRel(edRoom.value.trim(), edObj.value.trim()));
  document.getElementById('edDelRoom').addEventListener('click',
    () => delRoom(edRoom.value.trim()));
```

- [ ] **Step 3: Copy to output and verify presence**

```bash
cp viewer_template.html room_102344193/output/scene_graph_viewer.html
grep -c "function addRel\|function delRel\|function delRoom\|function moveObject" room_102344193/output/scene_graph_viewer.html
```

Expected: prints `4`.

- [ ] **Step 4: Commit**

```bash
git add viewer_template.html room_102344193/output/scene_graph_viewer.html
git commit -m "feat: in-memory graph mutation ops (addRel/delRel/delRoom)"
```

---

## Task 6: bbox face handles + drag-to-resize, edit toggle, save-to-server

**Files:**
- Modify: `viewer_template.html` (inside the fetch closure: selection handler + new handle logic; the edit toggle and save button listeners)

- [ ] **Step 1: Add edit-mode state, handles, and helpers (inside fetch closure)**

In `viewer_template.html`, after the button wiring from Task 5 (still inside the fetch closure), insert:

```js
  // ----- Edit toggle + bbox face handles -----
  const editToggle = document.getElementById('editToggle');
  const editArea = document.getElementById('editArea');
  let editOn = false;
  let handleGroup = null, handles = [];
  let dragHandle = null, dragRoom = null, draggingHandle = false;
  const HANDLE_GEO = new THREE.BoxGeometry(0.16, 0.16, 0.16);

  function ndcFrom(e) {
    return new THREE.Vector2(
      e.clientX / window.innerWidth * 2 - 1,
      -(e.clientY / window.innerHeight) * 2 + 1);
  }
  function clearHandles() {
    if (handleGroup) { scene.remove(handleGroup); handleGroup = null; }
    handles = [];
  }
  function positionHandles(roomNode) {
    const b = roomNode.bbox_3d;
    const c = [(b.min[0] + b.max[0]) / 2,
               (b.min[1] + b.max[1]) / 2,
               (b.min[2] + b.max[2]) / 2];
    for (const h of handles) {
      const { axis, sign } = h.userData;
      const p = c.slice();
      p[axis] = sign < 0 ? b.min[axis] : b.max[axis];
      h.position.set(p[0], p[1], p[2]);
    }
  }
  function showHandles(roomNode) {
    clearHandles();
    if (!editOn || !roomNode || !roomNode.bbox_3d) return;
    handleGroup = new THREE.Group();
    for (const [axis, sign] of [[0,-1],[0,1],[1,-1],[1,1],[2,-1],[2,1]]) {
      const h = new THREE.Mesh(HANDLE_GEO, new THREE.MeshBasicMaterial({
        color: 0xff3366, depthTest: false }));
      h.userData = { axis, sign };
      handles.push(h); handleGroup.add(h);
    }
    scene.add(handleGroup);
    positionHandles(roomNode);
  }

  editToggle.addEventListener('change', () => {
    editOn = editToggle.checked;
    editArea.style.display = editOn ? 'block' : 'none';
    if (!editOn) { clearHandles(); }
    else if (selected && roomById[selected.userData.nodeId]) {
      showHandles(roomById[selected.userData.nodeId]);
    }
  });
```

- [ ] **Step 2: Hook handle-dragging into the pointer events (inside fetch closure)**

The existing `pointerdown`/`pointerup` listeners on `renderer.domElement` (around line 345-363) handle camera-vs-click. We add handle detection in `pointerdown` and a `pointermove` drag. Find:

```js
  renderer.domElement.addEventListener('pointerdown', e => { down = [e.clientX, e.clientY]; });
```

Replace with:

```js
  renderer.domElement.addEventListener('pointerdown', e => {
    down = [e.clientX, e.clientY];
    if (editOn && handles.length) {
      raycaster.setFromCamera(ndcFrom(e), camera);
      const hh = raycaster.intersectObjects(handles, false)[0];
      if (hh) {
        dragHandle = hh.object;
        dragRoom = rawNode(selected.userData.nodeId);
        draggingHandle = true;
        controls.enabled = false;
        e.preventDefault();
      }
    }
  });
  window.addEventListener('pointermove', e => {
    if (!draggingHandle || !dragHandle) return;
    raycaster.setFromCamera(ndcFrom(e), camera);
    const { axis, sign } = dragHandle.userData;
    const n = camera.getWorldDirection(new THREE.Vector3()).negate();
    const plane = new THREE.Plane().setFromNormalAndCoplanarPoint(n, dragHandle.position);
    const hit = new THREE.Vector3();
    if (!raycaster.ray.intersectPlane(plane, hit)) return;
    const b = dragRoom.bbox_3d, eps = 0.05;
    let v = hit.getComponent(axis);
    if (sign < 0) { v = Math.min(v, b.max[axis] - eps); b.min[axis] = v; }
    else { v = Math.max(v, b.min[axis] + eps); b.max[axis] = v; }
    showBBox(dragRoom);
    positionHandles(dragRoom);
  });
  window.addEventListener('pointerup', () => {
    if (draggingHandle) { draggingHandle = false; dragHandle = null; controls.enabled = true; }
  });
```

- [ ] **Step 3: Make selection show handles + auto-fill inputs in edit mode**

Find the end of the existing `pointerup` selection handler (around line 356-363):

```js
    if (selected) selected.scale.setScalar(1);
    selected = hit.object; selected.scale.setScalar(1.8);
    const id = hit.object.userData.nodeId;
    saveData = subtree(id);
    saveName = id === 'scene' ? 'scene_graph' : 'scene_graph_' + id;
    info.textContent = JSON.stringify(saveData, null, 2);
    showBBox(rawNode(id));
```

Replace with:

```js
    if (selected) selected.scale.setScalar(1);
    selected = hit.object; selected.scale.setScalar(1.8);
    const id = hit.object.userData.nodeId;
    saveData = subtree(id);
    saveName = id === 'scene' ? 'scene_graph' : 'scene_graph_' + id;
    info.textContent = JSON.stringify(saveData, null, 2);
    showBBox(rawNode(id));
    if (editOn) {
      if (roomById[id]) { edRoom.value = id; showHandles(roomById[id]); }
      else { clearHandles(); if (objById[id]) edObj.value = id; }
    }
```

- [ ] **Step 4: Guard against a stale pointerup click after a handle drag**

The selection `pointerup` handler returns early when the pointer moved >5px (treated as orbit drag), which already covers most handle drags. To be safe, also bail when a handle drag just ended. Find, in the selection `pointerup` handler (around line 346-350):

```js
  renderer.domElement.addEventListener('pointerup', e => {
    if (!down) return;
    const moved = Math.hypot(e.clientX - down[0], e.clientY - down[1]);
    down = null;
    if (moved > 5) return;                       // was an orbit drag, not a click
```

Replace with:

```js
  renderer.domElement.addEventListener('pointerup', e => {
    if (!down) return;
    const moved = Math.hypot(e.clientX - down[0], e.clientY - down[1]);
    down = null;
    if (dragHandle) return;                      // a handle drag just ended
    if (moved > 5) return;                       // was an orbit drag, not a click
```

- [ ] **Step 5: Wire the save-to-server button (inside fetch closure)**

After the `editToggle` listener from Step 1, add:

```js
  document.getElementById('saveServer').addEventListener('click', async () => {
    status('保存中…', false);
    try {
      const r = await fetch('/scene_graph', {
        method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(g) });
      const j = await r.json();
      if (r.ok && j.ok) status('已保存到服务器 ✓', false);
      else status('保存失败: ' + (j.error || ('HTTP ' + r.status)), true);
    } catch (err) {
      status('保存失败: ' + err.message + '（后端是否在运行？）', true);
    }
  });
```

- [ ] **Step 6: Copy to output and verify presence**

```bash
cp viewer_template.html room_102344193/output/scene_graph_viewer.html
grep -c "showHandles\|draggingHandle\|saveServer" room_102344193/output/scene_graph_viewer.html
```

Expected: prints a count `>= 8`.

- [ ] **Step 7: Commit**

```bash
git add viewer_template.html room_102344193/output/scene_graph_viewer.html
git commit -m "feat: bbox face-handle resize, edit toggle, save-to-server"
```

---

## Task 7: Keep build_scene_graph.py copy in sync (verification only)

`build_scene_graph.py` copies `viewer_template.html` → `output/scene_graph_viewer.html`. We have been copying manually; confirm a fresh build would produce the same served file (no divergence).

**Files:**
- Verify: `viewer_template.html` vs `room_102344193/output/scene_graph_viewer.html`

- [ ] **Step 1: Confirm the two files are identical**

Run: `diff viewer_template.html room_102344193/output/scene_graph_viewer.html && echo IDENTICAL`
Expected: prints `IDENTICAL` (no diff output). If they differ, re-run `cp viewer_template.html room_102344193/output/scene_graph_viewer.html`.

---

## Task 8: Manual end-to-end verification in the browser

No automated UI tests exist; verify the feature against the running stack.

**Files:** none (manual)

- [ ] **Step 1: Start the backend**

Run: `./run_chat.sh` (first time: `./run_chat.sh --setup`). It serves the viewer and auto-kills any stale process on port 8000.

- [ ] **Step 2: Open the viewer**

Open `http://localhost:8000/output/scene_graph_viewer.html` in a browser. Confirm the furnished room + graph render as before (refactor caused no regression).

- [ ] **Step 3: Enable edit mode**

Check **编辑模式 (Edit)**. The edit sub-area appears (room/obj inputs, three buttons, save button, hint text).

- [ ] **Step 4: Resize a room bbox**

Click a room marker (e.g. `room_0`). Its yellow bbox shows with 6 red handles at face centers. Drag a handle outward/inward — the box resizes along that one axis in real time and the handles follow. Release; orbit works again.

- [ ] **Step 5: Add a relationship**

Type a room id in `room` (e.g. `room_6`) and an object id in `obj` (e.g. `obj_12`, currently in `room_0`). Click **添加关系**. The object's marker recolors to `room_6`'s color, its edge re-points to `room_6`, and the status reads "已将 obj_12 加入 room_6".

- [ ] **Step 6: Delete a relationship**

With `room_6` / `obj_12` still in the inputs, click **删除关系**. The object turns grey (`unassigned` color), its edge re-points to the `unassigned` node, status confirms the move.

- [ ] **Step 7: Delete a room**

Type a room id (e.g. `room_1`) in `room`, click **删除房间**. The room marker/label disappear, its objects turn grey and re-point to `unassigned`, status confirms. Invalid cases: typing `scene` or `unassigned` then 删除房间 shows a red error; an unknown id shows "未知房间".

- [ ] **Step 8: Save and reload**

Click **保存到服务器**; status shows "已保存到服务器 ✓". Reload the page — the edits (recolored objects, deleted room, resized bbox) persist. Optionally ask the chat panel "列出所有房间" and confirm the deleted room is gone from the MCP result.

- [ ] **Step 9: Restore the scene if these were throwaway edits**

If the manual edits were only for testing, restore the original graph:
`git checkout room_102344193/output/scene_graph.json` (only if it was committed unchanged earlier) or re-run `conda run -n habitat python build_scene_graph.py`.

---

## Self-Review notes

- **Spec coverage:** Edit toggle default-off (Task 4); room bbox drag-resize via 6 face handles, size-only (Task 6); add/del relationship + delete room with objects → `unassigned` (Task 5); real-time visualization (recolor/edges/handles in Tasks 5-6); persistence via `PUT /scene_graph` + save button (Tasks 1-2, 6); MCP reflects edits (Task 8 step 8). All spec sections map to tasks.
- **Shared-geometry safety:** `removeMarker` deliberately does **not** dispose geometry (objGeo/roomGeo/HANDLE_GEO are shared across markers).
- **Type/name consistency:** `markerById`, `labelById`, `rebuildEdges`, `moveObject`, `recolorObj`, `showHandles`, `clearHandles`, `positionHandles`, `editOn`, `draggingHandle`, `dragHandle`, `dragRoom`, `status` are defined once and reused with the same names across tasks.
- **Ordering caveat:** `delRoom` (Task 5) references `clearHandles`/`showBBox`; both exist before any user edit can fire (`showBBox` is pre-existing; `clearHandles` is added in Task 6). Implement Task 6 before manual testing (Task 8).
