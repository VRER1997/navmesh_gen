import csv as _csv
import glob
import json
import os
import urllib.request

import numpy as np

BASE = os.path.dirname(os.path.abspath(__file__))
ROOM = os.path.join(BASE, "room_102344193")
SCENE_JSON = os.path.join(ROOM, "hssd-hab/scenes/102344193.scene_instance.json")
OBJECTS_DIR = os.path.join(ROOM, "hssd-hab/objects")
LEXICON_PATH = os.path.join(ROOM, "hssd-hab/semantics/hssd-hab_semantic_lexicon.json")
METADATA_CSV = os.path.join(ROOM, "hssd-hab/semantics/objects.csv")  # optional, best-effort
OUTPUT_DIR = os.path.join(ROOM, "output")

# Manual room boxes: (xmin, xmax, zmin, zmax) in habitat world coords (y is up).
# Calibrated from the navmesh+object overlay. Boxes are authored non-overlapping.
ROOMS = [
    {"id": "room_0", "box": (-4.7, -1.4, -9.7, -5.8)},  # living / dining
    {"id": "room_1", "box": (-9.7, -5.9, -9.0, -6.7)},  # game area
    {"id": "room_2", "box": (-9.8, -6.7, -5.4, -0.8)},  # nursery / living
    {"id": "room_3", "box": (-4.7, -1.3, -3.8, -0.8)},  # kitchen
    {"id": "room_4", "box": (-0.1,  5.2, -9.7, -6.4)},  # bathroom / laundry
    {"id": "room_5", "box": ( 1.0,  3.6, -5.9, -3.7)},  # closet / wash
    {"id": "room_6", "box": (-0.2,  5.2, -3.6, -0.5)},  # bedroom / balcony
]

# Room-type inference (weighted marker voting).
ROOM_MARKERS = {
    "bathroom":    {"toilet", "shower", "basin", "towel_rack", "bathrobe", "bidet", "bathtub"},
    "bedroom":     {"bed", "crib", "nightstand", "wardrobe"},
    "nursery":     {"baby_changing_station"},
    "kitchen":     {"kitchen_appliance", "kitchen_utensil", "bar", "refrigerator",
                    "oven", "stove", "dishwasher", "sink"},
    "living_room": {"couch", "sofa", "tv", "seat", "table", "armchair"},
    "laundry":     {"washer_dryer", "laundry_basket", "machine"},
    "game_room":   {"arcade_game"},
    "balcony":     {"balcony"},
    "closet":      {"hanging_clothes", "hanger", "wardrobe"},
}
# Higher weight => more diagnostic. Default weight is 1.
MARKER_WEIGHT = {
    "bed": 5,
    "toilet": 3, "shower": 3, "basin": 3, "towel_rack": 3, "bathrobe": 3,
    "bidet": 3, "bathtub": 3, "crib": 3, "nightstand": 3, "wardrobe": 3,
    "baby_changing_station": 3, "kitchen_appliance": 3, "kitchen_utensil": 3,
    "bar": 3, "refrigerator": 3, "oven": 3, "stove": 3, "dishwasher": 3,
    "washer_dryer": 3, "laundry_basket": 3, "machine": 3, "arcade_game": 3,
    "balcony": 3, "hanging_clothes": 3, "hanger": 3,
}
# Tie-break order when two room types score equally.
PRIORITY = ["bathroom", "kitchen", "bedroom", "nursery", "laundry",
            "game_room", "closet", "living_room", "balcony"]


def load_lexicon(path):
    data = json.load(open(path))
    return {c["id"]: c["name"] for c in data["classes"]}


def load_semantic_ids(objects_dir):
    out = {}
    pattern = os.path.join(objects_dir, "**", "*.object_config.json")
    for f in glob.glob(pattern, recursive=True):
        h = os.path.basename(f).split(".")[0]
        out[h] = json.load(open(f)).get("semantic_id")
    return out


def load_objects(scene_json, sem_ids, lexicon):
    inst = json.load(open(scene_json))["object_instances"]
    objs = []
    for i, o in enumerate(inst):
        h = o["template_name"]
        sid = sem_ids.get(h)
        cat = lexicon.get(sid, "unknown") if sid is not None else "unknown"
        objs.append({
            "id": f"obj_{i}",
            "template": h,
            "category": cat,
            "semantic_id": sid,
            "translation": list(o["translation"]),
            "rotation": list(o["rotation"]),      # [w, x, y, z]
            "scale": list(o.get("non_uniform_scale", [1.0, 1.0, 1.0])),
        })
    return objs


HSSD_METADATA_URL = (
    "https://huggingface.co/datasets/hssd/hssd-hab/resolve/main/semantics/objects.csv"
)


def _clean_label(s):
    """Normalize a raw category string to a lexicon-style token."""
    return s.strip().lower().replace(" ", "_")


def parse_metadata_csv(path):
    """Parse an HSSD object metadata CSV into {object_hash: clean_category}.

    Derives ONE clean label per object, preferring the cleanest available
    HSSD column: 'main_category', else the head of 'wnsynsetkey'
    (e.g. 'showerhead.n.01' -> 'showerhead'), else the first tag of
    'floorplanner-category-tags'. The raw tag column is a comma-joined
    taxonomy path, so it is only a last resort and only its first entry is used.
    """
    rows = list(_csv.DictReader(open(path, newline="")))
    if not rows:
        return {}
    cols = rows[0].keys()
    id_col = next((c for c in cols if c.lower() in ("id", "object_id", "hash")), None)
    if id_col is None:
        return {}
    out = {}
    for r in rows:
        k = r.get(id_col)
        if not k:
            continue
        main = (r.get("main_category") or "").strip()
        wn = (r.get("wnsynsetkey") or "").strip()
        tags = (r.get("floorplanner-category-tags") or "").strip()
        if main:
            cat = main
        elif wn:
            cat = wn.split(".")[0]
        elif tags:
            cat = tags.split(",")[0]
        else:
            continue
        out[k] = _clean_label(cat)
    return out


def _try_download_metadata(dest, url=HSSD_METADATA_URL, timeout=10):
    """Best-effort download of HSSD metadata; returns True on success.

    Uses urlopen(timeout=...) so a slow/dead host fails fast instead of
    hanging (urlretrieve ignores any timeout).
    """
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:  # noqa: S310
            data = resp.read()
        with open(dest, "wb") as f:
            f.write(data)
        return os.path.getsize(dest) > 0
    except Exception:
        return False


def load_recovery_mapping(metadata_csv=METADATA_CSV, allow_download=True):
    """Return {hash: category} from a local CSV, downloading once if missing."""
    if not os.path.exists(metadata_csv) and allow_download:
        os.makedirs(os.path.dirname(metadata_csv), exist_ok=True)
        _try_download_metadata(metadata_csv)
    if os.path.exists(metadata_csv):
        try:
            return parse_metadata_csv(metadata_csv)
        except Exception:
            return {}
    return {}


def recover_categories(objs, mapping):
    """Fill 'unknown' categories from mapping. Returns count recovered."""
    n = 0
    for o in objs:
        if o["category"] == "unknown":
            new = mapping.get(o["template"])
            if new:
                o["category"] = new
                n += 1
    return n


def point_in_box(x, z, box):
    xmin, xmax, zmin, zmax = box
    return xmin <= x <= xmax and zmin <= z <= zmax


def box_area(box):
    xmin, xmax, zmin, zmax = box
    return abs((xmax - xmin) * (zmax - zmin))


def assign_rooms(objs, rooms):
    """Set obj['room'] to the smallest containing room, else 'unassigned'."""
    for o in objs:
        x, z = o["translation"][0], o["translation"][2]
        hits = [r for r in rooms if point_in_box(x, z, r["box"])]
        if hits:
            o["room"] = min(hits, key=lambda r: box_area(r["box"]))["id"]
        else:
            o["room"] = "unassigned"


def _marker_weight(cat):
    return MARKER_WEIGHT.get(cat, 1)


def label_room(categories):
    """Infer a room type from member categories via weighted marker voting."""
    scores = {}
    for rtype, markers in ROOM_MARKERS.items():
        scores[rtype] = sum(_marker_weight(c) for c in categories if c in markers)
    best = max(scores.values())
    if best == 0:
        return "unknown_room"
    winners = [rt for rt, s in scores.items() if s == best]
    for rt in PRIORITY:                # deterministic tie-break
        if rt in winners:
            return rt
    return winners[0]


def _quat_to_matrix(q):
    """q = [w, x, y, z] -> 3x3 rotation matrix."""
    w, x, y, z = q
    n = (w * w + x * x + y * y + z * z) ** 0.5
    if n == 0:
        return np.eye(3)
    w, x, y, z = w / n, x / n, y / n, z / n
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w),     2 * (x * z + y * w)],
        [2 * (x * y + z * w),     1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w),     2 * (y * z + x * w),     1 - 2 * (x * x + y * y)],
    ])


def transform_aabb(local_min, local_max, translation, quat_wxyz, scale):
    """World-space AABB of a local AABB under scale, rotation, translation."""
    lo = np.array(local_min, float)
    hi = np.array(local_max, float)
    corners = np.array([[lo[0] if i & 1 else hi[0],
                         lo[1] if i & 2 else hi[1],
                         lo[2] if i & 4 else hi[2]] for i in range(8)])
    corners *= np.array(scale, float)
    corners = corners @ _quat_to_matrix(quat_wxyz).T
    corners += np.array(translation, float)
    return corners.min(axis=0).tolist(), corners.max(axis=0).tolist()


def load_local_aabb(glb_path):
    """Local-space AABB (min,max) of a GLB via trimesh, or None if unavailable."""
    try:
        import trimesh
        m = trimesh.load(glb_path, force="scene")
        b = m.bounds            # (2,3): [min; max]
        if b is None:
            return None
        return b[0].tolist(), b[1].tolist()
    except Exception:
        return None


def compute_object_aabb(obj, objects_dir):
    """World AABB dict {min,max} for an instance, or None on any failure."""
    h = obj["template"]
    candidates = glob.glob(os.path.join(objects_dir, "**", h + ".collider.glb"),
                           recursive=True) or \
                 glob.glob(os.path.join(objects_dir, "**", h + ".glb"), recursive=True)
    if not candidates:
        return None
    local = load_local_aabb(candidates[0])
    if local is None:
        return None
    lo, hi = transform_aabb(local[0], local[1], obj["translation"],
                            obj["rotation"], obj["scale"])
    return {"min": lo, "max": hi}


def resolve_render_asset(template, objects_dir, rel_to):
    """Path to an instance's render GLB, relative to `rel_to`, or None.

    Excludes collider meshes; used by the viewer to load furniture at pose.
    """
    cands = [p for p in glob.glob(os.path.join(objects_dir, "**", template + ".glb"),
                                  recursive=True) if not p.endswith(".collider.glb")]
    if not cands:
        return None
    return os.path.relpath(cands[0], rel_to)


SCENE_ID = "102344193"


def _centroid(objs):
    if not objs:
        return [0.0, 0.0, 0.0]
    arr = np.array([o["translation"] for o in objs], float)
    return arr.mean(axis=0).tolist()


def _obj_box(o):
    """An object's 3D bbox: its world AABB, else a degenerate point box."""
    if o.get("aabb"):
        return o["aabb"]
    t = o["translation"]
    return {"min": list(t), "max": list(t)}


def _union_bbox(boxes):
    """Union of {min,max} boxes, or None if none are usable."""
    boxes = [b for b in boxes if b]
    if not boxes:
        return None
    mn = np.min([b["min"] for b in boxes], axis=0).tolist()
    mx = np.max([b["max"] for b in boxes], axis=0).tolist()
    return {"min": mn, "max": mx}


def build_graph(objs, rooms):
    """Assemble the Scene -> Room -> Object graph dict."""
    by_room = {}
    for o in objs:
        by_room.setdefault(o["room"], []).append(o)

    room_box = {r["id"]: r["box"] for r in rooms}
    room_nodes, edges = [], []

    # deterministic order: declared rooms first, then 'unassigned' if present
    order = [r["id"] for r in rooms if r["id"] in by_room]
    if "unassigned" in by_room:
        order.append("unassigned")

    for rid in order:
        members = by_room[rid]
        if rid == "unassigned":
            rtype, box_xz = "unassigned", None
        else:
            rtype = label_room([m["category"] for m in members])
            xmin, xmax, zmin, zmax = room_box[rid]
            box_xz = [[xmin, zmin], [xmax, zmax]]
        room_nodes.append({
            "id": rid, "type": rtype, "bbox_xz": box_xz,
            "bbox_3d": _union_bbox([_obj_box(m) for m in members]),
            "centroid": _centroid(members),
            "object_ids": [m["id"] for m in members],
        })
        edges.append(["scene", rid])
        for m in members:
            edges.append([rid, m["id"]])

    obj_nodes = [{
        "id": o["id"], "category": o["category"], "semantic_id": o["semantic_id"],
        "template": o["template"], "translation": o["translation"],
        "rotation": o["rotation"], "scale": o["scale"],
        "aabb": o.get("aabb"), "bbox_3d": _obj_box(o),
        "render_asset": o.get("render_asset"), "room": o["room"],
    } for o in objs]

    trans = np.array([o["translation"] for o in objs], float)
    scene_bbox = {"min": trans.min(axis=0).tolist(), "max": trans.max(axis=0).tolist()}
    scene_bbox_3d = _union_bbox([_obj_box(o) for o in objs])

    stats = {
        "num_objects": len(objs),
        "num_rooms": len([r for r in room_nodes if r["id"] != "unassigned"]),
        "unknown_categories": sum(1 for o in objs if o["category"] == "unknown"),
        "unassigned_objects": len(by_room.get("unassigned", [])),
        "aabb_success": sum(1 for o in objs if o.get("aabb")),
    }
    return {
        "scene_id": SCENE_ID,
        "stats": stats,
        "nodes": {
            "scene": {"id": "scene", "bbox": scene_bbox, "bbox_3d": scene_bbox_3d,
                      "rooms": [r["id"] for r in room_nodes]},
            "rooms": room_nodes,
            "objects": obj_nodes,
        },
        "edges": edges,
    }
