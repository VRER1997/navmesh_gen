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
```

## Architecture

### Pipeline: Scene → Navmesh → Path → Visualization

```
download.py          → fetches HSSD-Hab assets (GLB stages, objects, configs)
build.sh / build_habitat_navmesh_best.py → generates .navmesh via Recast
navmesh_path_planning.py → loads navmesh, plans path, renders PNG
```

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
