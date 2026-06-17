#!/usr/bin/env python3
"""
Load a Habitat navmesh → grid map → A* path planning (0.4×0.4m robot base).
Usage:
    conda run -n habitat python navmesh_path_planning.py
    conda run -n habitat python navmesh_path_planning.py --voronoi
"""

import argparse
import heapq
import numpy as np
import habitat_sim
from scipy import ndimage
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

NAVMESH_PATH = "room_102344193/output/102344193.best.navmesh"
MPP = 0.05                  # meters per pixel
ROBOT_HALF = 0.2            # half of 0.4m base → inscribed circle radius

NEIGHBORS = [(-1, -1), (-1, 0), (-1, 1), (0, -1),
             (0, 1), (1, -1), (1, 0), (1, 1)]


def load_grid(path: str) -> tuple:
    sim_cfg = habitat_sim.SimulatorConfiguration()
    sim_cfg.enable_physics = False
    sim_cfg.scene_id = "NONE"
    sim = habitat_sim.Simulator(
        habitat_sim.Configuration(sim_cfg, [habitat_sim.AgentConfiguration()]))
    sim.pathfinder.load_nav_mesh(path)
    grid = np.asarray(sim.pathfinder.get_topdown_view(meters_per_pixel=MPP, height=0.2))
    return grid, sim


def erode_for_robot(grid: np.ndarray, half_m: float) -> np.ndarray:
    r_px = int(half_m / MPP)
    y, x = np.ogrid[-r_px:r_px+1, -r_px:r_px+1]
    se = (x*x + y*y) <= r_px*r_px
    return ndimage.binary_erosion(grid, structure=se)


def compute_gvd(cspace: np.ndarray) -> np.ndarray:
    """Generalized Voronoi Diagram via Laplacian ridge detection."""
    edt = ndimage.distance_transform_edt(cspace)
    lap = ndimage.laplace(edt)
    # Lower threshold → more connected skeleton for routing
    return (lap < -0.10) & cspace & (edt >= 1.5)


def astar(cspace: np.ndarray, start_rc: tuple, goal_rc: tuple,
          cost_map: np.ndarray = None):
    """A* on binary grid. If cost_map given, base_cost * cost_map[cell]."""
    h, w = cspace.shape
    start, goal = tuple(start_rc), tuple(goal_rc)

    def heuristic(rc):
        return max(abs(rc[0] - goal[0]), abs(rc[1] - goal[1]))

    open_set = [(heuristic(start), 0.0, start)]
    came_from = {start: None}
    g_score = {start: 0.0}

    while open_set:
        _, g, cur = heapq.heappop(open_set)
        if cur == goal:
            path = []
            while cur is not None:
                path.append(cur)
                cur = came_from[cur]
            return path[::-1]

        for dr, dc in NEIGHBORS:
            nr, nc = cur[0] + dr, cur[1] + dc
            if not (0 <= nr < h and 0 <= nc < w and cspace[nr, nc]):
                continue
            base = 1.414 if dr != 0 and dc != 0 else 1.0
            if cost_map is not None:
                base *= 1.0 + cost_map[nr, nc]
            new_g = g + base
            if new_g < g_score.get((nr, nc), float('inf')):
                g_score[(nr, nc)] = new_g
                came_from[(nr, nc)] = cur
                heapq.heappush(open_set, (new_g + heuristic((nr, nc)), new_g, (nr, nc)))
    return None


def nearest_gvd_point(gvd: np.ndarray, pt: tuple) -> tuple:
    """Return the GVD pixel closest to pt."""
    pts = np.argwhere(gvd)
    dists = np.linalg.norm(pts - np.array(pt), axis=1)
    return tuple(pts[np.argmin(dists)])


def plan_skeleton_route(cspace: np.ndarray, gvd: np.ndarray,
                        start_rc: tuple, goal_rc: tuple):
    """Route: start → enter skeleton → walk along skeleton → exit → goal.

    Dilates the GVD slightly to bridge gaps, then runs A* constrained
    to the dilated skeleton for the middle segment.  Approach/exit segments
    use full cspace A* (skeleton-biased).
    """
    # Dilate to bridge small gaps in the GVD
    gvd_walkable = ndimage.binary_dilation(gvd, iterations=2) & cspace

    # Entry / exit points on the dilated skeleton
    entry = nearest_gvd_point(gvd_walkable, start_rc)
    exit_pt = nearest_gvd_point(gvd_walkable, goal_rc)

    # Approach segment (start → entry, on full cspace)
    seg1 = astar(cspace, start_rc, entry) or [start_rc, entry]

    # Skeleton segment (entry → exit, restricted to gvd_walkable)
    seg2 = astar(gvd_walkable, entry, exit_pt)
    if seg2 is None:
        # Fallback: full cspace between entry and exit
        seg2 = astar(cspace, entry, exit_pt) or [entry, exit_pt]

    # Exit segment (exit → goal, on full cspace)
    seg3 = astar(cspace, exit_pt, goal_rc) or [exit_pt, goal_rc]

    # Concatenate, deduplicate transitions
    full = seg1[:-1] + seg2 + seg3[1:]
    return full


def simplify_path(path_rc, cspace):
    """Greedy line-of-sight: keep only waypoints where direction changes."""
    if len(path_rc) <= 2:
        return path_rc

    def los_clear(a, b):
        r0, c0 = a; r1, c1 = b
        steps = max(abs(r1 - r0), abs(c1 - c0))
        if steps == 0:
            return True
        for t in range(1, steps):
            r = int(round(r0 + (r1 - r0) * t / steps))
            c = int(round(c0 + (c1 - c0) * t / steps))
            if not cspace[r, c]:
                return False
        return True

    simplified = [path_rc[0]]
    last = 0
    for i in range(1, len(path_rc) - 1):
        if not los_clear(path_rc[last], path_rc[i + 1]):
            simplified.append(path_rc[i])
            last = i
    simplified.append(path_rc[-1])
    return simplified


def sample_free_cells(cspace: np.ndarray, n: int, rng: np.random.Generator) -> np.ndarray:
    free = np.argwhere(cspace)
    idx = rng.choice(len(free), size=min(n, len(free)), replace=False)
    return free[idx]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--voronoi', action='store_true',
                        help='Route along GVD skeleton topology')
    args = parser.parse_args()

    print(f"Loading navmesh: {NAVMESH_PATH}")
    grid, sim = load_grid(NAVMESH_PATH)
    pf = sim.pathfinder
    h, w = grid.shape
    print(f"  Grid: {w}×{h} px, navigable area: {pf.navigable_area:.1f} m²")

    cspace = erode_for_robot(grid, ROBOT_HALF)
    print(f"  Robot half={ROBOT_HALF}m → eroded {ROBOT_HALF/MPP:.0f}px, "
          f"free cells: {np.sum(cspace)} ({(np.sum(cspace)/np.sum(grid)*100):.0f}% of original)")

    gvd = compute_gvd(cspace) if args.voronoi else None
    if args.voronoi:
        print(f"  GVD skeleton: {np.sum(gvd)} px")

    rng = np.random.default_rng()
    min_dist_m = 5.0 if args.voronoi else 2.0

    best_pair = None
    best_path = None
    best_score = float('inf')  # lower = closer to 6 simplified waypoints

    for _ in range(200):
        cells = sample_free_cells(cspace, 2, rng)
        a_rc, b_rc = tuple(cells[0]), tuple(cells[1])
        if np.linalg.norm(np.array(a_rc) - np.array(b_rc)) < min_dist_m / MPP:
            continue

        if args.voronoi:
            path_rc = plan_skeleton_route(cspace, gvd, a_rc, b_rc)
        else:
            path_rc = astar(cspace, a_rc, b_rc)
        if path_rc is None:
            continue

        n_simple = len(simplify_path(path_rc, cspace))
        score = abs(n_simple - 6)  # closer to 6 is better
        if score < best_score:
            best_score = score
            best_pair = (a_rc, b_rc)
            best_path = path_rc
            if score == 0:  # exactly 6
                break

    if best_pair is None:
        raise RuntimeError("Failed to find reachable pair")
    a_rc, b_rc = best_pair
    path_rc = best_path

    simple_rc = simplify_path(path_rc, cspace)
    print(f"  Raw path: {len(path_rc)} pts → simplified: {len(simple_rc)} pts")

    bounds_min, _ = pf.get_bounds()
    xmin, zmin = float(bounds_min[0]), float(bounds_min[2])
    to_world = lambda rc: (rc[1] * MPP + xmin, rc[0] * MPP + zmin)
    a_world = to_world(a_rc)
    b_world = to_world(b_rc)

    path_dist = sum(np.linalg.norm(np.array(to_world(simple_rc[i+1])) -
                                    np.array(to_world(simple_rc[i])))
                    for i in range(len(simple_rc) - 1))
    print(f"  Start: ({a_world[0]:.2f}, {a_world[1]:.2f})")
    print(f"  Goal:  ({b_world[0]:.2f}, {b_world[1]:.2f})")
    print(f"  Path distance: {path_dist:.2f} m")

    # --- Visualization ---
    ncols = 3 if args.voronoi else 2
    fig, axes = plt.subplots(1, ncols, figsize=(8 * ncols, 8))
    if ncols == 2:
        axes = list(axes)

    for ax in axes:
        ax.set_xticks([])
        ax.set_yticks([])

    # Panel 1: skeleton route overlay
    ax = axes[0]
    ax.imshow(grid, cmap='gray', alpha=0.6)
    ax.imshow(~cspace, cmap='Reds', alpha=0.12)
    if gvd is not None:
        ax.imshow(gvd, cmap='Greens', alpha=0.5)
    ax.scatter(a_rc[1], a_rc[0], c='lime', s=60, edgecolors='black', zorder=5, label='Start')
    ax.scatter(b_rc[1], b_rc[0], c='red', s=60, edgecolors='black', zorder=5, label='Goal')
    raw = np.array(path_rc)
    ax.plot(raw[:, 1], raw[:, 0], 'orange', lw=0.8, alpha=0.4,
            label=f'Raw ({len(path_rc)} pts)')
    simp = np.array(simple_rc)
    ax.plot(simp[:, 1], simp[:, 0], 'cyan', lw=2.5,
            label=f'Simplified ({len(simple_rc)} pts, {path_dist:.1f}m)')
    title = "Skeleton Topology Route" if args.voronoi else "A* Path Planning"
    ax.set_title(f"{title} (0.4×0.4m robot)\nEroded {ROBOT_HALF}m")
    ax.legend(framealpha=0.8, fontsize=7)

    # Panel 2: Habitat navmesh reference
    ax = axes[1]
    ax.imshow(grid, cmap='gray', alpha=0.7)
    try:
        sp = habitat_sim.ShortestPath()
        sp.requested_start = np.array([a_world[0], 0.01, a_world[1]], dtype=np.float64)
        sp.requested_end = np.array([b_world[0], 0.01, b_world[1]], dtype=np.float64)
        if pf.find_path(sp):
            hb_pts = np.array(sp.points)
            hb_px = np.array([(int((p[2] - zmin)/MPP), int((p[0] - xmin)/MPP))
                              for p in hb_pts])
            ax.plot(hb_px[:, 1], hb_px[:, 0], 'magenta', lw=2.0, ls='--',
                    label=f'Habitat ({sp.geodesic_distance:.2f}m)')
    except Exception:
        pass
    ax.scatter(a_rc[1], a_rc[0], c='lime', s=60, edgecolors='black', zorder=4)
    ax.scatter(b_rc[1], b_rc[0], c='red', s=60, edgecolors='black', zorder=4)
    ax.set_title("Habitat Navmesh (reference)")
    ax.legend(framealpha=0.8, fontsize=7)

    # Panel 3 (--voronoi only): EDT heatmap + GVD + skeleton route
    if args.voronoi:
        ax = axes[2]
        edt = ndimage.distance_transform_edt(cspace)
        edt_m = ax.imshow(np.where(cspace, edt * MPP, np.nan), cmap='hot', alpha=0.85)
        plt.colorbar(edt_m, ax=ax, shrink=0.78, label='Obstacle distance (m)')
        gvd_overlay = np.ma.masked_where(~ndimage.binary_dilation(gvd, iterations=2), gvd)
        ax.imshow(gvd_overlay, cmap='winter', alpha=0.6)
        ax.scatter(a_rc[1], a_rc[0], c='lime', s=50, edgecolors='black', zorder=5)
        ax.scatter(b_rc[1], b_rc[0], c='red', s=50, edgecolors='black', zorder=5)
        ax.plot(simp[:, 1], simp[:, 0], 'cyan', lw=2.0, label=f'Route ({path_dist:.1f}m)')
        ax.set_title("EDT + GVD + Skeleton Route")
        ax.legend(framealpha=0.8, fontsize=7)

    fig.tight_layout()
    out_name = "path_planning_voronoi.png" if args.voronoi else "path_planning_result.png"
    plt.savefig(out_name, dpi=150)
    print(f"  Saved: {out_name}")

    sim.close()


if __name__ == "__main__":
    main()
