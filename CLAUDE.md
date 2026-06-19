# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Environment

All commands run inside the `habitat` conda environment:

```bash
conda run -n habitat python <script>.py
```

Key dependencies: `habitat_sim` (0.3.3), `numpy`, `scipy` (ndimage), `matplotlib` (Agg backend for headless).

## Common commands

```bash
# Build navmesh from scene data
conda run -n habitat bash build.sh

# Path planning (default: A* on grid)
conda run -n habitat python navmesh_path_planning.py

# Path planning with Voronoi skeleton topology routing
conda run -n habitat python navmesh_path_planning.py --voronoi

# Download scene assets
conda run -n habitat python download.py --out ./room_102344193

# Build the HOV-SG-style scene graph (Scene -> Room -> Object)
conda run -n habitat python build_scene_graph.py

# Run the scene-graph unit tests (assert runner, no pytest needed)
conda run -n habitat python tests/test_scene_graph_lib.py

# View the interactive 3D scene graph (serve over HTTP, then open in browser)
python -m http.server 8000
# http://localhost:8000/room_102344193/output/scene_graph_viewer.html
```

### Scene-graph MCP service + chat (separate `scenegraph` env)

Detailed Chinese guide: [`docs/mcp_service_guide.md`](docs/mcp_service_guide.md).

The MCP service and chat backend live in `mcp_service/` and run in a **dedicated
Python 3.11 conda env** (`scenegraph`) — the habitat env is 3.9 but the MCP SDK
needs ≥3.10, and the service only reads `scene_graph.json` (no habitat).

Quick start: `./run_chat.sh --setup` (first time) then `./run_chat.sh`, and open
`http://localhost:8000/output/scene_graph_viewer.html`. Manual equivalents:

```bash
# one-time setup
conda create -n scenegraph python=3.11 -y
conda run -n scenegraph pip install -r mcp_service/requirements.txt

# run the MCP unit tests
conda run -n scenegraph python -m mcp_service.test_query

# run the MCP server standalone (stdio)
conda run -n scenegraph python -m mcp_service.server

# run the chat backend (serves the viewer AND POST /chat)
# optional real LLM (OpenAI protocol): copy the example and fill it in
# (app.py auto-loads mcp_service/.env). Omit to use the rule-based fallback.
cp mcp_service/.env.example mcp_service/.env   # then edit SG_OPENAI_*
conda run -n scenegraph uvicorn mcp_service.app:app --port 8000
# open http://localhost:8000/output/scene_graph_viewer.html  (use the chat panel)
# Chat answers in Chinese by default; POST /chat accepts {"lang":"en"} for English.
```

## Architecture

### Pipeline: Scene → Navmesh → Path → Visualization

```
download.py          → fetches HSSD-Hab assets (GLB stages, objects, configs)
build.sh / build_habitat_navmesh_best.py → generates .navmesh via Recast
navmesh_path_planning.py → loads navmesh, plans path, renders PNG
```

### Scene graph: build_scene_graph.py / scene_graph_lib.py

GT-driven, HOV-SG-style hierarchical scene graph (**Scene → Room → Object**, no
floor or navigation layer) built directly from the ground-truth scene data — no
perception/CLIP.

- **`scene_graph_lib.py`** (pure logic, no `habitat_sim`): loads the 95 object
  instances from `scene_instance.json`, resolves each `template_name` →
  `semantic_id` (object configs) → category name (semantic lexicon). The 23
  `null`-category objects are recovered best-effort from the HSSD `objects.csv`
  metadata (auto-downloaded to `hssd-hab/semantics/`; cleaned to a single label
  from `main_category` / `wnsynsetkey` / first tag). Objects are assigned to
  manual axis-aligned room boxes (`ROOMS`), each room's type inferred by weighted
  marker voting (`ROOM_MARKERS` / `MARKER_WEIGHT` / `PRIORITY` tie-break).
  Per-object world-space AABBs are computed best-effort via `trimesh`
  (`aabb: null` if trimesh is absent). `build_graph()` emits the nested
  Scene→Room→Object node/edge structure.
- **`build_scene_graph.py`** (CLI): orchestrates the above, writes
  `room_102344193/output/scene_graph.json`, copies the viewer to
  `scene_graph_viewer.html`, and prints a stats report.
- **`viewer_template.html`**: self-contained Three.js (r160) viewer. A single
  full-screen 3D scene renders the **roof-clipped furnished room** (stage shell +
  95 object GLBs at their instance poses) together with the graph nodes —
  object markers float 0.5m above their furniture (`NODE_LIFT = 0.5`), room
  and scene nodes float higher, hierarchy edges drawn `depthTest:false` so the
  tree reads through furniture. Roof clipping plane + slider. One
  `OrbitControls` drives the single camera. Right docked panel: Controls (clip
  y slider, object labels toggle, Chinese labels toggle), Selected node JSON
  viewer, Save JSON button, chat panel (SSE-streamed thinking + MCP-call
  timeline + final answer). Assets served over HTTP (fetches JSON and GLBs).
  ~75/95 objects use KTX2/Basis textures; a `KTX2Loader` with the unpack
  basis transcoder is registered so all meshes load.
- **`tests/test_scene_graph_lib.py`**: dependency-free assert runner (no pytest).

### mcp_service/ (MCP server + LLM chat, habitat-free, py3.11)

Runs in a **dedicated `scenegraph` conda env (python 3.11)** — the habitat env
is 3.9 but the `mcp` SDK needs ≥3.10. The service only reads `scene_graph.json`
(no habitat). Quick start: `./run_chat.sh --setup` then `./run_chat.sh`.
LLM config in `mcp_service/.env` (gitignored); see `.env.example`.

| File | Role |
|------|------|
| `scene_graph_query.py` | Pure query layer over `scene_graph.json` — `list_rooms`, `get_room_location`, `get_object_location`, `find_objects`. Match by id/type/category (case-insensitive, exact then substring). Zero third-party deps. |
| `server.py` | Real MCP server (`mcp` SDK / FastMCP, stdio). 4 tools, each returns a **dict envelope** (`{"rooms":[...]}` / `{"room":{...}}` / `{"objects":[...]}`) because FastMCP emits one content block per list element — bare lists are ambiguous on the client side. |
| `agent.py` | `stream_agent` (async generator) + `run_agent` (non-streaming wrapper). Real LLM via OpenAI-protocol when `SG_OPENAI_*` env vars are set, else rule-based fallback (still calls real MCP tools). Returns ordered `events` timeline + `answer` + `tool_calls` + `mode`. |
| `app.py` | FastAPI: lifespan opens one MCP stdio client session; auto-loads `.env` via `python-dotenv`. Two endpoints: `POST /chat` (JSON) and `POST /chat/stream` (SSE). Serves the viewer statically from `room_102344193/`. Same-origin, no CORS. |
| `labels_zh.py` | EN→ZH map for all room types + object categories. Shared by the viewer and the chat backend. |
| `requirements.txt` | `mcp`, `fastapi`, `uvicorn[standard]`, `openai`, `python-dotenv` |
| `.env` (gitignored) | `SG_OPENAI_BASE_URL` / `SG_OPENAI_API_KEY` / `SG_OPENAI_MODEL` for the real LLM. Optional: `SG_OPENAI_MODEL_NOTHINK` for when thinking is toggled off. |

**Agent behavior:**
- `is_configured()` → **openai mode**: streaming OpenAI-protocol tool-calling
  loop (max 6 steps). `stream=True` to the model for token-by-token output.
  System prompt: "你负责回答关于一个三维室内场景图的问题。请使用提供的工具来查询房间、物体及其位置，优先调用工具而不要凭空猜测。回答简洁，并用中文回答。"
- Not configured → **fallback mode**: keyword router (matches English category
  names, Chinese labels, and list-room hints) that still invokes the real MCP
  tools. Answers in Chinese by default.

**SSE event types** (from `/chat/stream`, consumed by the viewer chat):
| Event | When | Payload |
|-------|------|---------|
| `start` | immediately | `{mode}` |
| `think_delta` | per reasoning token (hidden when `think=false`) | `{text}` |
| `tool` | after each tool call completes | `{name, arguments, result}` |
| `answer_delta` | per final-answer token | `{text}` |
| `answer_discard` | preamble text dropped (step ended with tool calls, not the final answer) | `{}` |
| `error` | backend exception surfaced to stream | `{message}` |
| `done` | stream completed | `{}` |

**Request params** (both `/chat` and `/chat/stream`):
```
{"prompt": "...", "lang": "zh" | "en", "think": true | false}
```
`lang` defaults to `"zh"`; `think` defaults to `true`. When `think=false` the
backend also switches to `SG_OPENAI_MODEL_NOTHINK` (if set in `.env`).

**MCP tool list:**
| Tool | Args | Returns |
|------|------|---------|
| `list_rooms` | (none) | `{"rooms": [{id, type}, ...]}` |
| `get_room_location` | `room: str` | `{"room": {id, type, centroid, bbox_3d}}` or `{"error"}` |
| `get_object_location` | `query: str` | `{"objects": [{id, category, translation, bbox_3d, room}]}` |
| `find_objects` | `category: str` | `{"objects": [...]}` |

**Viewer chat panel** (right docked panel, from top to bottom):
- Controls: roof clip y slider, Object labels checkbox, 中文标签 checkbox
- Selected node JSON (click a marker; 450px height, scrollable)
- Save JSON (download button)
- Chat log (`flex:1`, grows to fill; shows thinking blocks + MCP-call lines +
  final answer live via SSE)
- Think toggle (💭/🚫) + text input + Send button (pinned at panel bottom)

**Common issues:**
- Port 8000 may stay bound by a previous uvicorn; `./run_chat.sh` auto-kills it.
- If the chat just shows a generic help text, the fallback is running — set up
  `.env` for the real LLM.
- If furniture doesn't appear: ~75 objects use KTX2/Basis textures and need the
  KTX2Loader + basis transcoder (CDN: `unpkg.com/three@0.160.0/examples/jsm/libs/basis/`).
- If claude.ai's `mcp` module is too old for `server.py`, install from PyPI:
  `pip install mcp`.

### navmesh_path_planning.py (core script)

**Loading:** Creates a minimal `habitat_sim.Simulator` with `scene_id="NONE"`, then loads a pre-built `.navmesh` via `pathfinder.load_nav_mesh()`. The navmesh is rasterized to a bool grid via `pathfinder.get_topdown_view(meters_per_pixel, height)` — row 0 = `zmin`, `True` = navigable.

**Robot footprint (0.4×0.4m):** `erode_for_robot()` uses `scipy.ndimage.binary_erosion` with a disk structuring element (radius = 0.2m = 4px at MPP=0.05). This produces the configuration space — only cells the robot can occupy without collision.

**Path planning — two modes:**

| Flag | Algorithm | Behavior |
|------|-----------|----------|
| (default) | A* on cspace, 8-connected | Shortest path in config space |
| `--voronoi` | Skeleton topology routing | start → enter GVD → walk along skeleton → exit → goal |

The `--voronoi` mode:
1. Computes GVD (Generalized Voronoi Diagram) via `scipy.ndimage.laplace(edt) < -0.10` — ridge pixels equidistant to ≥2 nearest obstacles
2. Dilates GVD by 2px to bridge gaps
3. Three-segment route: approach (full cspace A*) → skeleton walk (A* constrained to dilated GVD) → exit (full cspace A*)
4. Picks point pair closest to 6 simplified waypoints for readable visualization

**Path simplification:** Greedy line-of-sight (Bresenham check) — `simplify_path()` removes intermediate waypoints if a straight line between anchors is collision-free.

**Visualization:** 2-panel (default) or 3-panel (`--voronoi`). Panel 1: grid + cspace + GVD + raw/simplified path. Panel 2: Habitat navmesh reference path. Panel 3 (voronoi only): EDT heatmap + GVD skeleton overlay.

### build_habitat_navmesh_best.py

Generates navmesh from HSSD scene data via Recast. Tries multiple parameter presets (robot radius/height, cell size) and selects the best by scoring connectivity, navigable area, clearance, and main-island size. Outputs `.navmesh` + `.report.json` + optional topdown PNG preview.

## Data layout

```
room_102344193/
├── hssd-hab/          # Scene dataset (GLB, configs, objects, semantics)
│   ├── stages/        # Main stage mesh
│   ├── objects/       # Furniture/object meshes + colliders
│   ├── scenes/        # Scene instance JSON
│   └── hssd-hab.scene_dataset_config.json
└── output/
    ├── 102344193.best.navmesh          # Generated navmesh
    ├── 102344193.best.report.json      # Build quality report
    ├── 102344193.best.topdown_*.png    # Navmesh preview
    ├── scene_graph.json                # Scene-graph output (95 objects, 7 rooms)
    └── scene_graph_viewer.html         # Interactive 3D viewer (built from viewer_template.html)
```

## Key constants in navmesh_path_planning.py

| Constant | Value | Meaning |
|----------|-------|---------|
| `MPP` | 0.05 | Meters per pixel resolution |
| `ROBOT_HALF` | 0.2 | Half of 0.4m base (inscribed circle radius) |
| `NAVMESH_PATH` | `room_102344193/output/102344193.best.navmesh` | Default navmesh |

GVD parameters: Laplacian threshold `-0.10`, EDT minimum `1.5` (pixels), dilation `iterations=2`.

## Key constants in scene_graph_lib.py

**Room boxes** (axis-aligned in habitat world coords, y-up):

| Room ID | Type (inferred) | x range | z range |
|---------|-----------------|---------|---------|
| room_0 | living_room | [-4.7, -1.4] | [-9.7, -5.8] |
| room_1 | game_room | [-9.7, -5.9] | [-9.0, -6.7] |
| room_2 | nursery | [-9.8, -6.7] | [-5.4, -0.8] |
| room_3 | kitchen | [-4.7, -1.3] | [-3.8, -0.8] |
| room_4 | bathroom | [-0.1, 5.2] | [-9.7, -6.4] |
| room_5 | bathroom | [1.0, 3.6] | [-5.9, -3.7] |
| room_6 | bedroom | [-0.2, 5.2] | [-3.6, -0.5] |

Objects not inside any box → `unassigned`. If a point falls in multiple boxes,
the smallest-area box wins.

**Room labeling:** weighted marker voting (`ROOM_MARKERS`→diagnostic categories;
`MARKER_WEIGHT` per category; `PRIORITY` tie-break order). The 7 declared rooms
are inferred as: `living_room / game_room / nursery / kitchen / bathroom /
bathroom / bedroom`.

**Viewer NODE_LIFT:** `0.5` (meters) — object markers, room nodes, scene root
and their edges are uniformly raised by this amount so the graph clears the
furniture geometry.
