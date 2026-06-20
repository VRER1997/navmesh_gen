# Scene Graph Editing in the Viewer — Design

Date: 2026-06-20
Status: Approved (pending spec review)

## Goal

Add an **Edit mode** to the interactive 3D scene-graph viewer so a user can edit
the graph directly in the browser and persist the result. Two capabilities:

1. **Resize a room's 3D bbox** by selecting the room node and dragging face
   handles on its bounding box.
2. **Edit room↔object relationships and delete rooms** via a small text-input
   area: add/remove an object's membership in a room, and delete a whole room
   (its objects fall back to the `unassigned` group).

All edits update the visualization in **real time**. Persistence is explicit
(a button), not automatic.

## Decisions (locked)

| Decision | Choice |
|----------|--------|
| Persistence | Write back to `scene_graph.json` via a new backend endpoint, so MCP/chat queries reflect edits. |
| bbox resize interaction | Six face handles, each resizing one side (single-axis). |
| bbox resize semantics | Only changes the room's `bbox_3d` size — does **not** re-assign object membership. |
| Deleted-room objects | Merge into the existing `unassigned` group. |
| Save trigger | Explicit `保存到服务器` button (no auto-save per edit). |

## Data model (existing, unchanged shape)

`room_102344193/output/scene_graph.json`:
- `nodes.scene` — `{ id:"scene", bbox, bbox_3d, rooms:[room_id,...] }`
- `nodes.rooms` — list of room nodes `{ id, type, bbox_xz, bbox_3d:{min,max},
  centroid, object_ids:[...] }`. Includes a logical `unassigned` room node.
- `nodes.objects` — list of object nodes `{ id, category, translation, rotation,
  scale, bbox_3d, render_asset, room, ... }`.
- `edges` — flat list of `[parent, child]` pairs: one `["scene", room_id]` per
  room, one `[room_id, obj_id]` per object. (103 edges in the current scene.)

Invariant the editor preserves: every object has exactly one parent-room edge
and a matching `.room` field; every room (except `unassigned` logical handling)
has one `scene→room` edge.

## Components

### Backend — `mcp_service/app.py`

Add one endpoint:

- `PUT /scene_graph` — body is the full graph JSON. Validates it is a JSON
  object with `nodes` and `edges`, then writes
  `room_102344193/output/scene_graph.json` **atomically** (write to a temp file
  in the same dir, then `os.replace`). Returns `{"ok": true}`; on bad body
  returns HTTP 400 `{"ok": false, "error": ...}`. Same-origin, no CORS
  (consistent with the existing `/chat` endpoints). The target path is resolved
  the same way the static mount resolves `room_102344193/`.

No changes to the MCP server or query layer — they already read the file fresh.

### Frontend — `viewer_template.html`

This single file holds all viewer logic; `build_scene_graph.py` copies it to
`output/scene_graph_viewer.html`. All frontend changes live here.

**1. Enabling refactor (no behavior change).**
Today markers/labels are created in throwaway loops. Introduce:
- `markerById` / `labelById` maps (node id → THREE object) populated during
  build, so individual nodes can be recolored / moved / removed later.
- `roomColor` already exists; keep it as the single source of node colors.
- `rebuildEdges()` — disposes and rebuilds the single hierarchy `LineSegments`
  geometry from the live `g.edges` + current marker positions. Called after any
  graph mutation.

**2. Edit toggle + Controls.**
- A `编辑 (Edit)` checkbox in the Controls panel, default **off**.
- When off: current behavior only (click selects, shows JSON subtree, bbox
  helper). The edit sub-area is hidden and no handles appear.
- When on: the edit sub-area is shown; selecting a room shows its face handles.
- A `保存到服务器` button is added near the existing `Save JSON` download. The
  download button is kept as-is.

**3. Graph mutation ops** (mutate in-memory `g`, then refresh visuals):
- `addRel(roomId, objId)`: validate both ids exist. Remove `objId` from its
  current room's `object_ids` and the old `[oldRoom, objId]` edge; add to
  `roomId.object_ids` and a new `[roomId, objId]` edge; set object's `.room`;
  recolor the object marker to the new room's color.
- `delRel(roomId, objId)`: validate `objId`'s current room is `roomId`. Move the
  object into `unassigned` (update `object_ids` arrays, rewire edge to
  `["unassigned", objId]`, set `.room="unassigned"`, recolor marker grey).
- `delRoom(roomId)`: reject if `roomId` is `scene` or `unassigned`. Move every
  object in the room into `unassigned` (as in `delRel`); remove the room from
  `g.nodes.rooms` and `g.nodes.scene.rooms`; drop the `["scene", roomId]` edge
  and all its `[roomId, *]` edges; remove the room's marker, label, and any
  active bbox handles; clear selection if it was the deleted room.

After each op: refresh affected markers (color/position), labels, the bbox
helper, and call `rebuildEdges()`.

**4. Edit sub-area UI** (below the Edit toggle):
- Inputs `room_id` and `obj_id`.
- Buttons: `添加关系` (addRel), `删除关系` (delRel), `删除房间` (delRoom, uses
  `room_id` only).
- A status line showing success or validation errors (unknown id, illegal room
  deletion, etc.).
- Clicking a marker while in edit mode auto-fills the matching input
  (`room_id` for a room marker, `obj_id` for an object marker).

**5. bbox face handles.**
When edit mode is on and a **room** node (with a `bbox_3d`) is selected:
- Draw 6 small handle cubes at the centers of the 6 faces of the room's
  `bbox_3d` (kept in a group so they can be shown/hidden/removed together).
- On pointerdown over a handle: disable `OrbitControls`, record which face/axis.
- On pointermove (drag): project the pointer ray onto a plane through the handle
  facing the camera, take the component along the handle's axis, and update the
  corresponding `bbox_3d.min`/`max` component live. Redraw the `Box3Helper` and
  reposition handles each frame. Clamp so `min < max` on every axis.
- On pointerup: re-enable `OrbitControls`. The new `bbox_3d` already lives in
  `g`. The room marker stays at its `centroid` (size edit only).

## Real-time visualization

Every edit mutates `g` first, then immediately updates the THREE scene (markers,
labels, bbox helper, edges). Furniture GLBs are **never** moved or removed — only
the graph layer (markers/edges/bbox) changes. Persistence is explicit via
`保存到服务器`, which PUTs the current `g` to the backend.

## Edge cases

- Add/delete with an unknown `room_id` or `obj_id` → status error, no mutation.
- `addRel` for an object already in another room → moves it (removes old edge).
- `delRoom` on `scene` or `unassigned` → rejected with a status message.
- `unassigned` is a logical group with no meaningful bbox to resize → no face
  handles shown for it.
- Deleting the currently selected room → clear selection, handles, and bbox
  helper.
- bbox drag must keep `min < max` per axis (clamp to a small epsilon).

## Testing

- **Backend:** assert-style test (matching the repo's no-pytest convention) for
  `PUT /scene_graph`: a valid body writes and round-trips through disk; a
  malformed body returns 400 and leaves the file unchanged.
- **Frontend:** keep mutation ops (`addRel`/`delRel`/`delRoom`) as focused
  functions over `g`. Manual verification in the running viewer: toggle edit on,
  add a relationship, delete a relationship, delete a room (objects appear under
  `unassigned`), resize a room bbox via handles, click `保存到服务器`, reload —
  changes persist and chat/MCP queries reflect them.

## Out of scope

- Undo/redo history.
- Editing object physical pose (translation/rotation/scale) or moving GLBs.
- Creating new rooms or objects (only relationship edits + room deletion).
- Recomputing room `type` / `centroid` after edits.
