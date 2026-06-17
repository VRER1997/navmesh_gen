#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Build high-quality Habitat-Sim navmesh from:
1) a raw .glb stage mesh, or
2) a Habitat/HSSD .scene_instance.json with a scene_dataset_config.json.

Recommended for HSSD:
    --dataset /path/to/hssd-hab/hssd-hab.scene_dataset_config.json
    --scene /path/to/hssd-hab/scenes/102344193.scene_instance.json
    --include-static-objects

Output:
    *.navmesh
    *.report.json
    optional topdown preview png

Notes:
- "Best" means: prefer the requested robot radius/height, then maximize connectivity,
  useful main-island size, navigable area, and clearance.
- If the requested robot size produces broken navmesh, the script tries fallback presets.
"""

import argparse
import json
import math
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

try:
    import habitat_sim
except ImportError as e:
    raise RuntimeError(
        "Cannot import habitat_sim. Install habitat-sim first, e.g. conda/pip installation from AI Habitat."
    ) from e

try:
    from PIL import Image
    HAS_PIL = True
except Exception:
    HAS_PIL = False


def log(msg: str):
    print(msg, flush=True)


def set_if_exists(obj: Any, name: str, value: Any):
    if hasattr(obj, name):
        try:
            setattr(obj, name, value)
        except Exception:
            pass


def is_scene_instance(path: str) -> bool:
    return path.endswith(".scene_instance.json")


def is_glb(path: str) -> bool:
    return path.endswith(".glb")


def infer_scene_id_from_glb(glb_path: str) -> Optional[str]:
    """
    Example:
        102344193_hssd_hab_assembled_no_ceiling.glb -> 102344193
    """
    m = re.match(r"^(\d+)_", Path(glb_path).name)
    if m:
        return m.group(1)
    return None


def find_hssd_scene_instance(hssd_root: Path, scene_token: str) -> Optional[Path]:
    """
    Tries common HSSD locations.
    """
    candidates = [
        hssd_root / "scenes" / f"{scene_token}.scene_instance.json",
        hssd_root / "scenes_uncluttered" / f"{scene_token}.scene_instance.json",
        hssd_root / "scenes_articulated" / f"{scene_token}.scene_instance.json",
    ]

    for p in candidates:
        if p.exists():
            return p

    # Fallback recursive search.
    hits = list(hssd_root.glob(f"**/{scene_token}.scene_instance.json"))
    if hits:
        return hits[0]

    return None


def make_sim_config(
    scene: str,
    dataset: Optional[str],
    agent_height: float,
    agent_radius: float,
    enable_physics: bool,
    gpu_device_id: int,
) -> habitat_sim.Configuration:
    sim_cfg = habitat_sim.SimulatorConfiguration()
    sim_cfg.scene_id = scene

    if dataset:
        sim_cfg.scene_dataset_config_file = dataset

    # Loading textures is unnecessary for navmesh generation and slows things down.
    sim_cfg.requires_textures = False
    sim_cfg.load_semantic_mesh = False
    sim_cfg.enable_physics = enable_physics
    sim_cfg.gpu_device_id = gpu_device_id

    agent_cfg = habitat_sim.AgentConfiguration()

    # These fields exist in common Habitat-Sim versions, but keep it version-tolerant.
    set_if_exists(agent_cfg, "height", agent_height)
    set_if_exists(agent_cfg, "radius", agent_radius)

    return habitat_sim.Configuration(sim_cfg, [agent_cfg])


def make_nav_settings(p: Dict[str, Any], include_static_objects: bool):
    s = habitat_sim.NavMeshSettings()
    s.set_defaults()

    # Agent geometry.
    s.agent_height = float(p["agent_height"])
    s.agent_radius = float(p["agent_radius"])
    s.agent_max_climb = float(p["agent_max_climb"])
    s.agent_max_slope = float(p["agent_max_slope"])

    # Recast voxelization.
    s.cell_size = float(p["cell_size"])
    s.cell_height = float(p["cell_height"])

    # Region filtering / merging.
    set_if_exists(s, "region_min_size", float(p["region_min_size"]))
    set_if_exists(s, "region_merge_size", float(p["region_merge_size"]))

    # Edge/detail controls.
    set_if_exists(s, "edge_max_len", float(p["edge_max_len"]))
    set_if_exists(s, "edge_max_error", float(p["edge_max_error"]))
    set_if_exists(s, "detail_sample_dist", float(p["detail_sample_dist"]))
    set_if_exists(s, "detail_sample_max_error", float(p["detail_sample_max_error"]))

    # Conservative filters.
    set_if_exists(s, "filter_ledge_spans", True)
    set_if_exists(s, "filter_low_hanging_obstacles", True)
    set_if_exists(s, "filter_walkable_low_height_spans", True)

    # Important for scene_instance with STATIC rigid objects.
    s.include_static_objects = bool(include_static_objects)

    return s


def candidate_presets(args) -> List[Dict[str, Any]]:
    """
    Presets are ordered from most faithful to requested robot size to more permissive fallbacks.
    Smaller cell_size = higher quality but slower.
    Smaller agent_radius = more permissive but less faithful to robot footprint.
    """

    r = args.agent_radius
    h = args.agent_height

    base = dict(
        agent_height=h,
        agent_radius=r,
        agent_max_climb=args.agent_max_climb,
        agent_max_slope=args.agent_max_slope,
        region_min_size=args.region_min_size,
        region_merge_size=args.region_merge_size,
        edge_max_error=1.3,
        detail_sample_dist=6.0,
        detail_sample_max_error=1.0,
    )

    presets = []

    def add(label, radius, cell_size, cell_height, region_min, region_merge, climb=None, slope=None):
        p = dict(base)
        p.update(
            label=label,
            agent_radius=radius,
            cell_size=cell_size,
            cell_height=cell_height,
            region_min_size=region_min,
            region_merge_size=region_merge,
            agent_max_climb=args.agent_max_climb if climb is None else climb,
            agent_max_slope=args.agent_max_slope if slope is None else slope,
            edge_max_len=max(radius * 8.0, 0.8),
        )
        presets.append(p)

    # 1. Recommended accurate indoor robot mode.
    add(
        "target_fine",
        r,
        args.cell_size,
        args.cell_height,
        args.region_min_size,
        args.region_merge_size,
    )

    # 2. Slightly coarser but often more stable.
    add(
        "target_stable",
        r,
        max(args.cell_size, 0.05),
        max(args.cell_height, 0.05),
        max(args.region_min_size, 20.0),
        max(args.region_merge_size, 20.0),
    )

    # 3. Allow slightly smaller robot footprint.
    add(
        "radius_0.85_fine",
        max(r * 0.85, 0.05),
        args.cell_size,
        args.cell_height,
        args.region_min_size,
        args.region_merge_size,
    )

    # 4. Narrow robot fallback, useful for tight doors / fragmented mesh.
    add(
        "radius_0.70_stable",
        max(r * 0.70, 0.05),
        max(args.cell_size, 0.05),
        max(args.cell_height, 0.05),
        max(args.region_min_size, 15.0),
        max(args.region_merge_size, 20.0),
    )

    # 5. Last-resort permissive mode.
    add(
        "last_resort_small_radius",
        max(r * 0.55, 0.04),
        0.05,
        0.05,
        10.0,
        15.0,
        climb=max(args.agent_max_climb, 0.25),
        slope=max(args.agent_max_slope, 45.0),
    )

    return presets


def to_np3(v) -> np.ndarray:
    return np.array([float(v[0]), float(v[1]), float(v[2])], dtype=np.float64)


def valid_vec3(v) -> bool:
    try:
        a = to_np3(v)
        return bool(np.all(np.isfinite(a)))
    except Exception:
        return False


def sample_points(pathfinder, n: int, seed: int) -> List[Any]:
    pts = []
    try:
        pathfinder.seed(seed)
    except Exception:
        pass

    for _ in range(n):
        try:
            p = pathfinder.get_random_navigable_point(max_tries=100)
        except TypeError:
            p = pathfinder.get_random_navigable_point()
        except Exception:
            continue

        if valid_vec3(p):
            try:
                if pathfinder.is_navigable(p):
                    pts.append(p)
            except Exception:
                pts.append(p)

    return pts


def estimate_path_success(pathfinder, pts: List[Any], max_pairs: int = 40) -> Tuple[float, float]:
    if len(pts) < 2:
        return 0.0, 0.0

    rng = np.random.default_rng(0)
    success = 0
    distances = []
    trials = min(max_pairs, len(pts) * 2)

    for _ in range(trials):
        i, j = rng.integers(0, len(pts), size=2)
        if i == j:
            continue

        try:
            path = habitat_sim.ShortestPath()
            path.requested_start = pts[int(i)]
            path.requested_end = pts[int(j)]
            found = pathfinder.find_path(path)
            if found and math.isfinite(float(path.geodesic_distance)):
                success += 1
                distances.append(float(path.geodesic_distance))
        except Exception:
            continue

    denom = max(trials, 1)
    return success / denom, float(np.mean(distances)) if distances else 0.0


def estimate_clearance(pathfinder, pts: List[Any], max_pts: int = 50) -> float:
    vals = []
    for p in pts[:max_pts]:
        try:
            d = pathfinder.distance_to_closest_obstacle(p, 2.0)
            if math.isfinite(float(d)):
                vals.append(float(d))
        except Exception:
            pass

    return float(np.median(vals)) if vals else 0.0


def estimate_main_island(pathfinder, pts: List[Any]) -> Tuple[float, Optional[int]]:
    best_radius = 0.0
    best_island = None

    for p in pts:
        try:
            island = pathfinder.get_island(p)
        except Exception:
            island = None

        try:
            rad = float(pathfinder.island_radius(p))
        except Exception:
            try:
                rad = float(pathfinder.island_radius(island)) if island is not None else 0.0
            except Exception:
                rad = 0.0

        if math.isfinite(rad) and rad > best_radius:
            best_radius = rad
            best_island = island

    return best_radius, best_island


def evaluate_navmesh(pathfinder, preset: Dict[str, Any], target_radius: float, seed: int, n_samples: int):
    if not getattr(pathfinder, "is_loaded", False):
        return None

    area = float(getattr(pathfinder, "navigable_area", 0.0))
    if not math.isfinite(area) or area <= 0.0:
        return None

    pts = sample_points(pathfinder, n_samples, seed)
    if len(pts) < max(5, n_samples // 20):
        return None

    main_island_radius, main_island = estimate_main_island(pathfinder, pts)
    path_success, mean_path_dist = estimate_path_success(pathfinder, pts)
    clearance = estimate_clearance(pathfinder, pts)

    radius_ratio = min(float(preset["agent_radius"]) / max(target_radius, 1e-6), 1.0)

    # Prioritize fidelity to the requested robot footprint first.
    # Then prefer connected, large, useful navmesh rather than tiny tabletop islands.
    score = (
        1000.0 * radius_ratio
        + 200.0 * path_success
        + 20.0 * math.log1p(area)
        + 10.0 * math.log1p(max(main_island_radius, 0.0))
        + 5.0 * clearance
    )

    return {
        "label": preset["label"],
        "score": score,
        "navigable_area": area,
        "num_sampled_points": len(pts),
        "main_island_radius": main_island_radius,
        "main_island": int(main_island) if main_island is not None else None,
        "path_success_rate": path_success,
        "mean_geodesic_distance": mean_path_dist,
        "median_clearance_to_obstacle": clearance,
        "settings": preset,
        "sampled_points": [[float(x) for x in to_np3(p)] for p in pts[:200]],
    }


def save_topdown_previews(pathfinder, out_prefix: Path, points: List[List[float]], meters_per_pixel: float, max_heights: int):
    if not points:
        return []

    if not HAS_PIL:
        log("[WARN] Pillow not installed, skip PNG preview. Install with: pip install pillow")
        return []

    ys = sorted([p[1] for p in points if len(p) == 3 and math.isfinite(p[1])])
    if not ys:
        return []

    # Cluster floor heights.
    clusters = []
    for y in ys:
        if not clusters or abs(y - clusters[-1][-1]) > 0.75:
            clusters.append([y])
        else:
            clusters[-1].append(y)

    # Prefer clusters with more sampled points.
    clusters = sorted(clusters, key=lambda c: len(c), reverse=True)
    heights = [float(np.median(c)) for c in clusters[:max_heights]]

    saved = []
    for idx, h in enumerate(heights):
        try:
            view = pathfinder.get_topdown_view(meters_per_pixel=meters_per_pixel, height=h)
            arr = (np.asarray(view).astype(np.uint8) * 255)
            img = Image.fromarray(arr)
            p = out_prefix.with_name(f"{out_prefix.stem}.topdown_y{h:.2f}.png")
            img.save(p)
            saved.append(str(p))
        except Exception as e:
            log(f"[WARN] Failed to save topdown preview at height={h:.2f}: {e}")

    return saved


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument("--scene", type=str, default=None,
                        help="Path to .glb or .scene_instance.json. For HSSD, prefer scenes/<id>.scene_instance.json.")
    parser.add_argument("--dataset", type=str, default=None,
                        help="Path to hssd-hab.scene_dataset_config.json or other *.scene_dataset_config.json.")
    parser.add_argument("--hssd-root", type=str, default=None,
                        help="Optional HSSD root. Used to auto-find scene_instance.json from a GLB id.")
    parser.add_argument("--scene-id", type=str, default=None,
                        help="Optional scene id, e.g. 102344193. Used with --hssd-root to find scene_instance.json.")

    parser.add_argument("--out", type=str, required=True, help="Output .navmesh path.")

    # Robot size. Tune these to your robot.
    parser.add_argument("--agent-height", type=float, default=1.2,
                        help="Robot/agent height in meters.")
    parser.add_argument("--agent-radius", type=float, default=0.18,
                        help="Robot/agent radius in meters. Use real base radius. Smaller radius gives more reachable area but less realism.")
    parser.add_argument("--agent-max-climb", type=float, default=0.20,
                        help="Max traversable ledge/stair height.")
    parser.add_argument("--agent-max-slope", type=float, default=40.0,
                        help="Max walkable slope in degrees.")

    # Fine but not insane defaults.
    parser.add_argument("--cell-size", type=float, default=0.03,
                        help="XZ voxel size. 0.03 gives fine navmesh; 0.05 is faster.")
    parser.add_argument("--cell-height", type=float, default=0.03,
                        help="Y voxel size. 0.03 gives fine vertical detail; 0.05 is faster.")
    parser.add_argument("--region-min-size", type=float, default=15.0)
    parser.add_argument("--region-merge-size", type=float, default=20.0)

    parser.add_argument("--include-static-objects", action="store_true",
                        help="Include STATIC rigid objects as navmesh constraints. Recommended for scene_instance.json.")
    parser.add_argument("--no-physics", action="store_true",
                        help="Disable physics when loading scene_instance. Use if your habitat-sim build has Bullet issues.")
    parser.add_argument("--gpu-device-id", type=int, default=0)

    parser.add_argument("--samples", type=int, default=250)
    parser.add_argument("--seed", type=int, default=7)

    parser.add_argument("--save-all-candidates", action="store_true",
                        help="Keep candidate navmesh files for debugging.")
    parser.add_argument("--preview", action="store_true",
                        help="Save topdown preview PNGs.")
    parser.add_argument("--preview-mpp", type=float, default=0.05,
                        help="Meters per pixel for topdown preview.")
    parser.add_argument("--max-preview-heights", type=int, default=3)

    args = parser.parse_args()

    out_path = Path(args.out).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    scene = args.scene

    # Auto-find HSSD scene_instance.json if possible.
    if scene is None and args.hssd_root and args.scene_id:
        found = find_hssd_scene_instance(Path(args.hssd_root), args.scene_id)
        if found:
            scene = str(found)

    if scene is not None and is_glb(scene) and args.hssd_root:
        token = args.scene_id or infer_scene_id_from_glb(scene)
        if token:
            found = find_hssd_scene_instance(Path(args.hssd_root), token)
            if found:
                log(f"[INFO] Found HSSD scene_instance: {found}")
                log("[INFO] Using scene_instance instead of raw GLB for better object-aware navmesh.")
                scene = str(found)

    if scene is None:
        raise ValueError("Need --scene, or --hssd-root + --scene-id.")

    scene_path = Path(scene)
    if not scene_path.exists() and not args.dataset:
        # Habitat may allow scene handles with dataset configs, but if no dataset is given,
        # a missing path is almost certainly an error.
        raise FileNotFoundError(f"Scene not found: {scene}")

    if args.dataset and not Path(args.dataset).exists():
        raise FileNotFoundError(f"Dataset config not found: {args.dataset}")

    if is_scene_instance(scene) and not args.include_static_objects:
        log("[WARN] You are using scene_instance.json but did not pass --include-static-objects.")
        log("[WARN] The navmesh may ignore STATIC rigid object constraints.")

    enable_physics = False if args.no_physics else bool(is_scene_instance(scene) or args.include_static_objects)

    log(f"[INFO] scene   = {scene}")
    log(f"[INFO] dataset = {args.dataset}")
    log(f"[INFO] out     = {out_path}")
    log(f"[INFO] physics = {enable_physics}")
    log(f"[INFO] include_static_objects = {args.include_static_objects}")

    cfg = make_sim_config(
        scene=scene,
        dataset=args.dataset,
        agent_height=args.agent_height,
        agent_radius=args.agent_radius,
        enable_physics=enable_physics,
        gpu_device_id=args.gpu_device_id,
    )

    sim = habitat_sim.Simulator(cfg)

    reports = []
    temp_navmeshes = []

    presets = candidate_presets(args)
    log(f"[INFO] Trying {len(presets)} navmesh presets...")

    for preset in presets:
        label = preset["label"]
        log(f"\n[BUILD] {label}: radius={preset['agent_radius']:.3f}, "
            f"height={preset['agent_height']:.3f}, "
            f"cell={preset['cell_size']:.3f}/{preset['cell_height']:.3f}")

        settings = make_nav_settings(preset, args.include_static_objects)

        try:
            ok = sim.recompute_navmesh(sim.pathfinder, settings)
        except Exception as e:
            log(f"[FAIL] recompute_navmesh exception: {e}")
            continue

        if not ok or not sim.pathfinder.is_loaded:
            log("[FAIL] recompute_navmesh returned false or pathfinder not loaded.")
            continue

        result = evaluate_navmesh(
            sim.pathfinder,
            preset=preset,
            target_radius=args.agent_radius,
            seed=args.seed,
            n_samples=args.samples,
        )

        if result is None:
            log("[FAIL] generated navmesh is empty or unusable.")
            continue

        tmp_path = out_path.with_name(f"{out_path.stem}.{label}.navmesh")
        saved = sim.pathfinder.save_nav_mesh(str(tmp_path))
        if not saved:
            log("[FAIL] save_nav_mesh failed.")
            continue

        result["candidate_navmesh"] = str(tmp_path)
        reports.append(result)
        temp_navmeshes.append(tmp_path)

        log(f"[OK] score={result['score']:.2f}, "
            f"area={result['navigable_area']:.2f}, "
            f"main_island_radius={result['main_island_radius']:.2f}, "
            f"path_success={result['path_success_rate']:.2f}, "
            f"clearance={result['median_clearance_to_obstacle']:.2f}")

    if not reports:
        sim.close()
        raise RuntimeError(
            "All navmesh generation attempts failed. Try: smaller --agent-radius, "
            "larger --cell-size 0.05, or use the full HSSD scene_instance.json."
        )

    reports = sorted(reports, key=lambda x: x["score"], reverse=True)
    best = reports[0]

    best_tmp = Path(best["candidate_navmesh"])
    shutil.copyfile(best_tmp, out_path)

    # Reload best navmesh before preview.
    try:
        sim.pathfinder.load_nav_mesh(str(out_path))
    except Exception:
        pass

    preview_files = []
    if args.preview:
        preview_files = save_topdown_previews(
            sim.pathfinder,
            out_prefix=out_path,
            points=best["sampled_points"],
            meters_per_pixel=args.preview_mpp,
            max_heights=args.max_preview_heights,
        )

    report = {
        "best": best,
        "all_candidates": reports,
        "output_navmesh": str(out_path),
        "preview_files": preview_files,
        "input": {
            "scene": scene,
            "dataset": args.dataset,
            "include_static_objects": args.include_static_objects,
            "enable_physics": enable_physics,
        },
        "note": (
            "Best score prioritizes the requested robot radius/height, then path connectivity, "
            "main island size, area, and obstacle clearance."
        ),
    }

    report_path = out_path.with_suffix(".report.json")
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)

    if not args.save_all_candidates:
        for p in temp_navmeshes:
            if p != out_path and p.exists():
                try:
                    p.unlink()
                except Exception:
                    pass

    sim.close()

    log("\n[DONE]")
    log(f"Best preset: {best['label']}")
    log(f"Saved navmesh: {out_path}")
    log(f"Saved report : {report_path}")
    if preview_files:
        for p in preview_files:
            log(f"Saved preview: {p}")


if __name__ == "__main__":
    main()
