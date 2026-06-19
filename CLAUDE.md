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
- **`viewer_template.html`**: self-contained Three.js (r160) viewer. One canvas
  split into two stacked scissor viewports sharing a single camera +
  `OrbitControls` — top renders graph nodes/edges/room-labels at real positions,
  bottom renders the **fully furnished scene** (stage shell + all 95 object GLBs
  placed at their instance poses, loaded from each node's `render_asset` path).
  A world-space horizontal clipping plane removes the roof so you can see inside;
  an on-screen slider adjusts the cut height live (auto-calibrated to the stage
  ceiling on load). Dragging anywhere orbits both panels in lockstep. Must be
  served over HTTP (it `fetch`es the JSON and loads the GLBs).
- **`tests/test_scene_graph_lib.py`**: dependency-free assert runner (no pytest).

### mcp_service/ (MCP server + LLM chat, habitat-free, py3.11)

- **`scene_graph_query.py`**: pure query layer over `scene_graph.json` —
  `list_rooms`, `get_room_location`, `get_object_location`, `find_objects`
  (match rooms by id/type, objects by id/category). Single source of truth.
- **`server.py`**: real MCP server (`mcp` SDK / FastMCP, stdio) exposing those 4
  as tools. Each returns a single **dict envelope** (`{"rooms":...}` /
  `{"room":...}` / `{"objects":...}`) because FastMCP emits one content block per
  list element, which makes bare lists ambiguous on the client.
- **`agent.py`**: minimal agent. `run_agent(prompt, tools_openai, call_tool)`.
  OpenAI-protocol tool-calling when `SG_OPENAI_{BASE_URL,API_KEY,MODEL}` are set;
  otherwise a rule-based fallback that still invokes the real MCP tools. Returns
  `{answer, tool_calls:[{name,arguments,result}], mode}`. A future langgraph
  agent can replace this while reusing `server.py` unchanged.
- **`app.py`**: FastAPI — lifespan opens one MCP stdio client session; serves the
  viewer (root = `room_102344193/`), `POST /chat` (full JSON result) and
  `POST /chat/stream` (SSE: ordered `start`/`think_delta`/`tool`/`answer_delta`/
  `done` events). Same-origin, no CORS. The viewer chat uses the streaming
  endpoint and renders thinking, MCP calls, and the answer live.
- The viewer's right-panel chat box posts to `/chat` and shows the answer plus
  the MCP-call trace (tool name/args/result + agent mode).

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
    ├── 102344193.best.navmesh      # Generated navmesh
    ├── 102344193.best.report.json  # Build quality report
    └── 102344193.best.topdown_*.png
```

## Key constants in navmesh_path_planning.py

| Constant | Value | Meaning |
|----------|-------|---------|
| `MPP` | 0.05 | Meters per pixel resolution |
| `ROBOT_HALF` | 0.2 | Half of 0.4m base (inscribed circle radius) |
| `NAVMESH_PATH` | `room_102344193/output/102344193.best.navmesh` | Default navmesh |

GVD parameters: Laplacian threshold `-0.10`, EDT minimum `1.5` (pixels), dilation `iterations=2`.
