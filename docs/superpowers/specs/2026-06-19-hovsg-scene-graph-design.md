# GT-driven HOV-SG-style Scene Graph for Habitat Room 102344193

**Date:** 2026-06-19
**Status:** Design approved (pending spec review)

## Goal

Generate a HOV-SG-style **hierarchical scene graph** for the Habitat scene
`102344193`, built directly from the ground-truth scene data already present in
this repo (no perception pipeline, no CLIP/SAM, no GPU). Deliver the graph as
JSON plus an interactive 3D web page.

HOV-SG (Hierarchical Open-Vocabulary 3D Scene Graphs) normally builds the graph
from posed RGB-D + open-vocabulary features. Here we reproduce its **structure**
(Scene → Room → Object containment hierarchy) from GT data. The
navigation/Voronoi layer of HOV-SG is **explicitly out of scope**, and the
Floor layer is omitted (single-floor scene).

## Input data (already in repo)

- `room_102344193/hssd-hab/scenes/102344193.scene_instance.json` — 95 object
  instances, each with a hashed `template_name`, `translation` [x,y,z],
  `rotation` (quaternion, `[w,x,y,z]` order), `non_uniform_scale`.
- `room_102344193/hssd-hab/objects/**/<hash>.object_config.json` — maps each
  hash → `semantic_id`.
- `room_102344193/hssd-hab/semantics/hssd-hab_semantic_lexicon.json` — 406
  classes mapping `semantic_id` → category `name`.
- `room_102344193/hssd-hab/stages/102344193.glb` — stage shell mesh (Y-up).
- `room_102344193/output/102344193.best.navmesh` — used only to render the
  calibrated top-down overlay during box calibration (not part of the graph).

**Known data facts (verified):**
- Single floor (object y-range ≈ 0.0–2.8 m).
- Footprint ≈ 14.5 m (x) × 9.0 m (z).
- 72/95 objects resolve to a category; **23 have `semantic_id: null`**.
- Category mix implies ~7 rooms (bathroom/laundry, bedroom+balcony, living/dining,
  kitchen, nursery, game area, closet/basins).

## Hierarchy

```
Scene (root)
├── Room: <type>                  (manual axis-aligned x,z box; inferred label)
│   ├── Object: <category>        (real 3D pose + best-effort AABB)
│   └── ...
└── ...
```

Edges are **containment only**: `scene→room`, `room→object`.
Objects not inside any room box are attached to a synthetic `unassigned` room.

## Components

New self-contained script `build_scene_graph.py` (does not import or modify
`navmesh_path_planning.py`). Internal units:

1. **Object loader** — parse `scene_instance.json`; for each instance resolve
   `template_name → semantic_id → category name`. Carry translation, rotation,
   scale, template hash.

2. **Category recovery** — for the 23 `null`-category objects, best-effort
   lookup against HSSD object metadata (online CSV mapping object hash →
   category). On any failure (offline / not found) the object keeps category
   `"unknown"`. Report how many were recovered vs. left unknown. Must not crash
   if offline.

3. **Room assignment** — a hardcoded `ROOMS` table of axis-aligned (x,z) boxes,
   calibrated from the navmesh+object overlay. Each object assigned to the box
   containing its (x,z). If a point falls in multiple boxes, pick the
   smallest-area box (boxes are authored to minimize overlap). Points in no box
   → `unassigned`.

   Initial room set (coords finalized against the overlay during implementation):

   | Room | Type (expected) | x range | z range | Diagnostic objects |
   |------|-----------------|---------|---------|--------------------|
   | R1 | game/play area | [-9.8, -6.0] | [-9.7, -7.0] | arcade_game ×2, bathrobe |
   | R2 | living/dining | [-5.0, -1.3] | [-9.7, -5.5] | seat ×5, table, bar |
   | R3 | bathroom/laundry | [0.3, 5.2] | [-9.7, -6.8] | toilet, shower, washer_dryer, machine |
   | R4 | closet/wash | [1.5, 3.6] | [-5.0, -3.8] | basin ×2, hanging_clothes, mirror |
   | R5 | bedroom/balcony | [2.2, 5.2] | [-3.5, -0.5] | bed, balcony, computer |
   | R6 | kitchen | [-4.6, -1.3] | [-3.6, -1.3] | kitchen_appliance, kitchen_utensil, stool ×4 |
   | R7 | nursery/living | [-9.8, -6.5] | [-5.0, -1.5] | baby_changing_station ×3, couch, tv, shelf |

4. **Room labeling** — heuristic from each room's member categories. A
   `DIAGNOSTIC` map scores room types by presence of marker categories
   (e.g. `toilet|shower|basin|towel_rack→bathroom`, `bed→bedroom`,
   `kitchen_appliance|kitchen_utensil|bar→kitchen`, `seat+table→living_room`,
   `baby_changing_station→nursery`, `arcade_game→game_room`). Highest-scoring
   type wins; ties or no markers → `unknown_room`.

5. **Object AABB (best-effort)** — for each instance, load its collider GLB
   (`<hash>.collider.glb`, fall back to render `.glb`) with `trimesh`, take the
   mesh AABB, apply the instance scale + rotation + translation, and store the
   resulting world-space AABB `{min,max}`. If `trimesh` is unavailable or a load
   fails, store `aabb: null`. Failures are per-object and non-fatal.

6. **Graph builder + serializer** — assemble nodes and edges and write
   `scene_graph.json`.

## Output: `scene_graph.json`

```json
{
  "scene_id": "102344193",
  "stats": {
    "num_objects": 95, "num_rooms": 7,
    "recovered_categories": 0, "unknown_categories": 23, "unassigned_objects": 0
  },
  "nodes": {
    "scene": { "id": "scene", "bbox": {"min":[..],"max":[..]}, "rooms":["room_0",...] },
    "rooms": [ {
      "id":"room_0", "type":"bathroom",
      "bbox_xz":[[xmin,zmin],[xmax,zmax]],
      "centroid":[x,y,z], "object_ids":["obj_5", ...]
    } ],
    "objects": [ {
      "id":"obj_0", "category":"toilet", "semantic_id":336,
      "template":"<hash>", "translation":[x,y,z],
      "rotation":[w,x,y,z], "scale":[sx,sy,sz],
      "aabb": {"min":[..],"max":[..]} ,
      "room":"room_0"
    } ]
  },
  "edges": [ ["scene","room_0"], ["room_0","obj_0"], ... ]
}
```

Written to `room_102344193/output/scene_graph.json`.

## Output: interactive 3D web page

A single self-contained `scene_graph_viewer.html` (Three.js via CDN + ES module
`GLTFLoader`/`OrbitControls`). Two stacked 3D viewports sharing **one
synchronized camera** (drag either panel → both move together, so nodes line up
spatially with the shell below):

- **Top viewport — scene-graph nodes.** Object nodes are spheres at their real
  world `translation`, colored by room. Room nodes are larger spheres at each
  room's centroid (raised in y), scene root highest.
  Hierarchy edges drawn as lines (`scene→room→object`). Room-type text
  labels as sprites. Leaf objects stay at real positions; only the
  room/scene nodes are lifted to make the tree readable.
- **Bottom viewport — GLB scene.** Loads `stages/102344193.glb` only (stage
  shell). No furniture meshes.

Both panels use the same world frame (HSSD GLBs and instance translations are
Y-up in the same coordinate system), so the top nodes register against the
bottom shell. The page reads `scene_graph.json` (fetched) for node data; the
HTML is generated/copied by the script next to the JSON.

**Camera sync:** one `THREE.PerspectiveCamera` + one `OrbitControls`; each frame
both renderers render their own scene with the shared camera.

**Serving note:** GLB/JSON fetch requires HTTP, so the page is opened via a
local server, e.g. `python -m http.server` from the repo root, then browse to
the HTML. This is documented in output and CLAUDE.md.

## Run

```bash
conda run -n habitat python build_scene_graph.py
# then, to view:
python -m http.server 8000   # from repo root
# open http://localhost:8000/room_102344193/output/scene_graph_viewer.html
```

`trimesh` is the only possibly-missing dependency (for AABBs); script degrades
to `aabb: null` if absent.

## Out of scope

- Voronoi / navigation layer.
- CLIP / SAM / any learned open-vocabulary features.
- Rendering RGB-D or any perception.
- Multi-floor logic (scene is single-floor).
- Furniture GLBs in the 3D viewer (stage shell only).

## Testing / verification

- Sanity asserts in-script: all 95 instances loaded; every object has a room
  (incl. `unassigned`); edge endpoints all reference existing nodes; JSON
  round-trips.
- Manual: open the viewer, confirm nodes spatially overlap the shell and room
  coloring matches the expected room layout from the overlay.
- Report printed: object/room counts, recovered vs unknown categories,
  unassigned count, AABB success count.
```
