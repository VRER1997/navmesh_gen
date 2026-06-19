# HOV-SG-style Scene Graph Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a GT-driven, HOV-SG-style hierarchical scene graph (Scene → Room → Object) for Habitat scene `102344193`, emitted as `scene_graph.json` plus an interactive synchronized two-panel Three.js viewer.

**Architecture:** A pure-logic module `scene_graph_lib.py` (no Habitat, no GUI) does all parsing/assignment/labeling/graph-building and is unit-tested by a dependency-free assert runner. A thin CLI `build_scene_graph.py` orchestrates it, writes the JSON, copies the viewer, and prints a report. A static `viewer_template.html` (Three.js) renders the graph nodes (top) and the stage GLB shell (bottom) under one synchronized camera.

**Tech Stack:** Python 3 (numpy; trimesh optional for AABBs), Three.js r160 (CDN ES modules: GLTFLoader, OrbitControls), run inside the `habitat` conda env.

---

## File Structure

- Create `scene_graph_lib.py` — pure functions: lexicon/instance loading, category recovery, room assignment, room labeling, AABB transform, graph build. No Habitat import; importable standalone.
- Create `build_scene_graph.py` — CLI entry: calls the lib, writes `room_102344193/output/scene_graph.json`, copies the viewer into `output/`, prints stats. Run via `conda run -n habitat python build_scene_graph.py`.
- Create `viewer_template.html` — self-contained Three.js page authored for the **output/** location (fetches `./scene_graph.json`, loads `../hssd-hab/stages/102344193.glb`).
- Create `tests/test_scene_graph_lib.py` — assert-based test runner (no pytest); `conda run -n habitat python tests/test_scene_graph_lib.py` prints `ALL PASS` or raises.
- Modify `CLAUDE.md` — document the new command and viewer-serving step.

**Key constants (authored in `scene_graph_lib.py`):**

```python
import os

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
```

---

## Task 1: Object loader

**Files:**
- Create: `scene_graph_lib.py`
- Test: `tests/test_scene_graph_lib.py`

- [ ] **Step 1: Write the failing test**

Create `tests/test_scene_graph_lib.py`:

```python
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scene_graph_lib as sg

TESTS = []
def test(fn): TESTS.append(fn); return fn


@test
def test_load_objects_count_and_fields():
    lexicon = sg.load_lexicon(sg.LEXICON_PATH)
    sem_ids = sg.load_semantic_ids(sg.OBJECTS_DIR)
    objs = sg.load_objects(sg.SCENE_JSON, sem_ids, lexicon)
    assert len(objs) == 95, len(objs)
    o = objs[0]
    assert set(o) >= {"id", "template", "category", "semantic_id",
                      "translation", "rotation", "scale"}, set(o)
    assert o["id"] == "obj_0"
    assert len(o["translation"]) == 3 and len(o["rotation"]) == 4
    # 72 of 95 resolve to a real category before recovery.
    named = [x for x in objs if x["category"] != "unknown"]
    assert len(named) == 72, len(named)


def main():
    for fn in TESTS:
        fn(); print("PASS", fn.__name__)
    print("ALL PASS")

if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `conda run -n habitat python tests/test_scene_graph_lib.py`
Expected: FAIL — `ModuleNotFoundError: No module named 'scene_graph_lib'`.

- [ ] **Step 3: Write minimal implementation**

Create `scene_graph_lib.py` starting with the **Key constants** block above (copy it verbatim), then append:

```python
import json
import glob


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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `conda run -n habitat python tests/test_scene_graph_lib.py`
Expected: `PASS test_load_objects_count_and_fields` then `ALL PASS`.

- [ ] **Step 5: Commit**

```bash
git add scene_graph_lib.py tests/test_scene_graph_lib.py
git commit -m "feat: object loader for scene graph (instances -> categories)"
```

---

## Task 2: Category recovery (best-effort)

Recover categories for the 23 `null` objects from an optional HSSD metadata CSV. Pure parsing is tested; network/file absence degrades silently.

**Files:**
- Modify: `scene_graph_lib.py`
- Test: `tests/test_scene_graph_lib.py`

- [ ] **Step 1: Write the failing test**

Add to `tests/test_scene_graph_lib.py` (above `def main`):

```python
@test
def test_parse_metadata_csv(tmpdir=None):
    import tempfile
    csv = "id,wnsynsetkey,main_category\nAAA,foo.n.01,sofa\nBBB,bar.n.01,lamp\n"
    p = os.path.join(tempfile.gettempdir(), "objects_test.csv")
    open(p, "w").write(csv)
    m = sg.parse_metadata_csv(p)
    assert m == {"AAA": "sofa", "BBB": "lamp"}, m


@test
def test_recover_categories_fills_unknown():
    objs = [
        {"id": "obj_0", "template": "AAA", "category": "unknown", "semantic_id": None},
        {"id": "obj_1", "template": "CCC", "category": "seat", "semantic_id": 243},
    ]
    n = sg.recover_categories(objs, mapping={"AAA": "sofa", "CCC": "wrong"})
    assert n == 1, n
    assert objs[0]["category"] == "sofa"
    assert objs[1]["category"] == "seat"   # already known, untouched
```

- [ ] **Step 2: Run test to verify it fails**

Run: `conda run -n habitat python tests/test_scene_graph_lib.py`
Expected: FAIL — `AttributeError: module 'scene_graph_lib' has no attribute 'parse_metadata_csv'`.

- [ ] **Step 3: Write minimal implementation**

Append to `scene_graph_lib.py`:

```python
import csv as _csv
import urllib.request

HSSD_METADATA_URL = (
    "https://huggingface.co/datasets/hssd/hssd-hab/resolve/main/semantics/objects.csv"
)


def parse_metadata_csv(path):
    """Parse an HSSD object metadata CSV into {object_hash: category}.

    Auto-detects an id-like column and a category-like column.
    """
    rows = list(_csv.DictReader(open(path, newline="")))
    if not rows:
        return {}
    cols = rows[0].keys()
    id_col = next((c for c in cols if c.lower() in ("id", "object_id", "hash", "name")), None)
    cat_col = next((c for c in cols if "categor" in c.lower()), None)
    if id_col is None or cat_col is None:
        return {}
    out = {}
    for r in rows:
        k, v = r.get(id_col), r.get(cat_col)
        if k and v:
            out[k] = v
    return out


def _try_download_metadata(dest, url=HSSD_METADATA_URL, timeout=10):
    """Best-effort download of HSSD metadata; returns True on success."""
    try:
        urllib.request.urlretrieve(url, dest)  # noqa: S310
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `conda run -n habitat python tests/test_scene_graph_lib.py`
Expected: `ALL PASS` (incl. the two new tests).

- [ ] **Step 5: Commit**

```bash
git add scene_graph_lib.py tests/test_scene_graph_lib.py
git commit -m "feat: best-effort category recovery from HSSD metadata"
```

---

## Task 3: Room assignment

**Files:**
- Modify: `scene_graph_lib.py`
- Test: `tests/test_scene_graph_lib.py`

- [ ] **Step 1: Write the failing test**

Add to the test file:

```python
@test
def test_point_in_box_and_area():
    box = (-1.0, 1.0, -2.0, 2.0)   # xmin,xmax,zmin,zmax
    assert sg.point_in_box(0.0, 0.0, box)
    assert not sg.point_in_box(5.0, 0.0, box)
    assert abs(sg.box_area(box) - 8.0) < 1e-9


@test
def test_assign_rooms_point_smallest_box_and_unassigned():
    rooms = [
        {"id": "big", "box": (-10.0, 10.0, -10.0, 10.0)},
        {"id": "small", "box": (-1.0, 1.0, -1.0, 1.0)},
    ]
    objs = [
        {"id": "a", "translation": [0.0, 0.5, 0.0]},   # inside both -> smallest
        {"id": "b", "translation": [5.0, 0.5, 5.0]},   # only big
        {"id": "c", "translation": [99.0, 0.5, 99.0]}, # none
    ]
    sg.assign_rooms(objs, rooms)
    assert objs[0]["room"] == "small"
    assert objs[1]["room"] == "big"
    assert objs[2]["room"] == "unassigned"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `conda run -n habitat python tests/test_scene_graph_lib.py`
Expected: FAIL — `AttributeError: ... 'point_in_box'`.

- [ ] **Step 3: Write minimal implementation**

Append to `scene_graph_lib.py`:

```python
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `conda run -n habitat python tests/test_scene_graph_lib.py`
Expected: `ALL PASS`.

- [ ] **Step 5: Commit**

```bash
git add scene_graph_lib.py tests/test_scene_graph_lib.py
git commit -m "feat: assign objects to manual room boxes"
```

---

## Task 4: Room labeling

**Files:**
- Modify: `scene_graph_lib.py`
- Test: `tests/test_scene_graph_lib.py`

- [ ] **Step 1: Write the failing test**

Add to the test file:

```python
@test
def test_label_room_inference():
    assert sg.label_room(["toilet", "basin", "mirror"]) == "bathroom"
    assert sg.label_room(["bed", "seat", "seat"]) == "bedroom"
    assert sg.label_room(["arcade_game", "arcade_game", "unknown"]) == "game_room"
    assert sg.label_room(
        ["baby_changing_station", "baby_changing_station", "baby_changing_station",
         "baby_changing_station", "couch", "tv", "seat", "seat", "table"]) == "nursery"
    assert sg.label_room(["seat", "seat", "seat", "table", "bar"]) == "living_room"
    assert sg.label_room(["kitchen_appliance", "kitchen_utensil", "stool"]) == "kitchen"
    assert sg.label_room(["carpet", "unknown"]) == "unknown_room"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `conda run -n habitat python tests/test_scene_graph_lib.py`
Expected: FAIL — `AttributeError: ... 'label_room'`.

- [ ] **Step 3: Write minimal implementation**

Append to `scene_graph_lib.py`:

```python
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `conda run -n habitat python tests/test_scene_graph_lib.py`
Expected: `ALL PASS`.

- [ ] **Step 5: Commit**

```bash
git add scene_graph_lib.py tests/test_scene_graph_lib.py
git commit -m "feat: infer room type from member object categories"
```

---

## Task 5: AABB transform + best-effort loader

**Files:**
- Modify: `scene_graph_lib.py`
- Test: `tests/test_scene_graph_lib.py`

- [ ] **Step 1: Write the failing test**

Add to the test file:

```python
@test
def test_transform_aabb_translate_scale():
    lo, hi = sg.transform_aabb(
        [-1, -1, -1], [1, 1, 1],
        translation=[10, 0, 0], quat_wxyz=[1, 0, 0, 0], scale=[2, 2, 2])
    assert all(abs(a - b) < 1e-6 for a, b in zip(lo, [8, -2, -2])), lo
    assert all(abs(a - b) < 1e-6 for a, b in zip(hi, [12, 2, 2])), hi


@test
def test_transform_aabb_rotation_y90():
    # 90deg about +Y: (x,y,z) -> (z, y, -x)
    import math
    q = [math.cos(math.pi / 4), 0, math.sin(math.pi / 4), 0]  # w,x,y,z
    lo, hi = sg.transform_aabb([0, 0, 0], [2, 1, 1],
                               translation=[0, 0, 0], quat_wxyz=q, scale=[1, 1, 1])
    assert abs(lo[0] - 0) < 1e-6 and abs(hi[0] - 1) < 1e-6, (lo, hi)   # x from z[0,1]
    assert abs(lo[2] + 2) < 1e-6 and abs(hi[2] - 0) < 1e-6, (lo, hi)   # z from -x[0,2]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `conda run -n habitat python tests/test_scene_graph_lib.py`
Expected: FAIL — `AttributeError: ... 'transform_aabb'`.

- [ ] **Step 3: Write minimal implementation**

Append to `scene_graph_lib.py`:

```python
import numpy as np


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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `conda run -n habitat python tests/test_scene_graph_lib.py`
Expected: `ALL PASS`.

- [ ] **Step 5: Commit**

```bash
git add scene_graph_lib.py tests/test_scene_graph_lib.py
git commit -m "feat: world-space AABB transform + best-effort GLB loader"
```

---

## Task 6: Graph builder + serialization

**Files:**
- Modify: `scene_graph_lib.py`
- Test: `tests/test_scene_graph_lib.py`

- [ ] **Step 1: Write the failing test**

Add to the test file:

```python
@test
def test_build_graph_structure():
    objs = [
        {"id": "obj_0", "category": "toilet", "semantic_id": 1, "template": "A",
         "translation": [0, 0, 0], "rotation": [1, 0, 0, 0], "scale": [1, 1, 1],
         "aabb": None, "room": "room_5"},
        {"id": "obj_1", "category": "basin", "semantic_id": 2, "template": "B",
         "translation": [1, 0, 1], "rotation": [1, 0, 0, 0], "scale": [1, 1, 1],
         "aabb": None, "room": "room_5"},
        {"id": "obj_2", "category": "unknown", "semantic_id": None, "template": "C",
         "translation": [50, 0, 50], "rotation": [1, 0, 0, 0], "scale": [1, 1, 1],
         "aabb": None, "room": "unassigned"},
    ]
    rooms = [{"id": "room_5", "box": (-1, 2, -1, 2)}]
    g = sg.build_graph(objs, rooms)
    assert g["scene_id"] == "102344193"
    # rooms node list has the used room + a synthetic unassigned room
    rids = {r["id"] for r in g["nodes"]["rooms"]}
    assert rids == {"room_5", "unassigned"}, rids
    r5 = next(r for r in g["nodes"]["rooms"] if r["id"] == "room_5")
    assert r5["type"] == "bathroom"
    assert set(r5["object_ids"]) == {"obj_0", "obj_1"}
    # every edge endpoint must reference an existing node
    ids = {"scene"} | rids | {o["id"] for o in g["nodes"]["objects"]}
    for a, b in g["edges"]:
        assert a in ids and b in ids, (a, b)
    assert ["scene", "room_5"] in g["edges"]
    assert ["room_5", "obj_0"] in g["edges"]
    assert g["stats"]["num_objects"] == 3
    assert g["stats"]["unassigned_objects"] == 1
    assert g["stats"]["unknown_categories"] == 1
```

- [ ] **Step 2: Run test to verify it fails**

Run: `conda run -n habitat python tests/test_scene_graph_lib.py`
Expected: FAIL — `AttributeError: ... 'build_graph'`.

- [ ] **Step 3: Write minimal implementation**

Append to `scene_graph_lib.py`:

```python
SCENE_ID = "102344193"


def _centroid(objs):
    if not objs:
        return [0.0, 0.0, 0.0]
    arr = np.array([o["translation"] for o in objs], float)
    return arr.mean(axis=0).tolist()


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
        "aabb": o.get("aabb"), "room": o["room"],
    } for o in objs]

    trans = np.array([o["translation"] for o in objs], float)
    scene_bbox = {"min": trans.min(axis=0).tolist(), "max": trans.max(axis=0).tolist()}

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
            "scene": {"id": "scene", "bbox": scene_bbox,
                      "rooms": [r["id"] for r in room_nodes]},
            "rooms": room_nodes,
            "objects": obj_nodes,
        },
        "edges": edges,
    }
```

- [ ] **Step 4: Run test to verify it passes**

Run: `conda run -n habitat python tests/test_scene_graph_lib.py`
Expected: `ALL PASS`.

- [ ] **Step 5: Commit**

```bash
git add scene_graph_lib.py tests/test_scene_graph_lib.py
git commit -m "feat: build Scene->Room->Object graph + JSON structure"
```

---

## Task 7: CLI orchestration (`build_scene_graph.py`)

**Files:**
- Create: `build_scene_graph.py`

- [ ] **Step 1: Write the script**

Create `build_scene_graph.py`:

```python
#!/usr/bin/env python3
"""Build a GT-driven HOV-SG-style scene graph for Habitat scene 102344193.

Usage:
    conda run -n habitat python build_scene_graph.py
Outputs (in room_102344193/output/):
    scene_graph.json, scene_graph_viewer.html
View:
    python -m http.server 8000   # from repo root, then open
    http://localhost:8000/room_102344193/output/scene_graph_viewer.html
"""
import json
import os
import shutil

import scene_graph_lib as sg


def main():
    lexicon = sg.load_lexicon(sg.LEXICON_PATH)
    sem_ids = sg.load_semantic_ids(sg.OBJECTS_DIR)
    objs = sg.load_objects(sg.SCENE_JSON, sem_ids, lexicon)

    mapping = sg.load_recovery_mapping()
    recovered = sg.recover_categories(objs, mapping)

    sg.assign_rooms(objs, sg.ROOMS)

    for o in objs:
        o["aabb"] = sg.compute_object_aabb(o, sg.OBJECTS_DIR)

    graph = sg.build_graph(objs, sg.ROOMS)
    graph["stats"]["recovered_categories"] = recovered

    os.makedirs(sg.OUTPUT_DIR, exist_ok=True)
    out_json = os.path.join(sg.OUTPUT_DIR, "scene_graph.json")
    with open(out_json, "w") as f:
        json.dump(graph, f, indent=2)

    viewer_src = os.path.join(sg.BASE, "viewer_template.html")
    viewer_dst = os.path.join(sg.OUTPUT_DIR, "scene_graph_viewer.html")
    shutil.copyfile(viewer_src, viewer_dst)

    s = graph["stats"]
    print("=== scene graph built ===")
    print(f"  objects:        {s['num_objects']}")
    print(f"  rooms:          {s['num_rooms']}")
    print(f"  recovered cats: {s['recovered_categories']}")
    print(f"  unknown cats:   {s['unknown_categories']}")
    print(f"  unassigned:     {s['unassigned_objects']}")
    print(f"  aabb success:   {s['aabb_success']}/{s['num_objects']}")
    for r in graph["nodes"]["rooms"]:
        print(f"    {r['id']:11s} {r['type']:13s} {len(r['object_ids'])} objects")
    print(f"  wrote {out_json}")
    print(f"  wrote {viewer_dst}")


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Run it (viewer copy will fail until Task 8)**

Run: `conda run -n habitat python build_scene_graph.py`
Expected: prints stats and writes `scene_graph.json`, then FAILS at `shutil.copyfile` with `FileNotFoundError: viewer_template.html`. This confirms the JSON path works; the viewer is created next.

- [ ] **Step 3: Verify JSON sanity**

Run:
```bash
conda run -n habitat python -c "import json; g=json.load(open('room_102344193/output/scene_graph.json')); print(len(g['nodes']['objects']),'objects', len(g['nodes']['rooms']),'rooms'); assert all(a in {'scene'}|{r['id'] for r in g['nodes']['rooms']}|{o['id'] for o in g['nodes']['objects']} and b in {'scene'}|{r['id'] for r in g['nodes']['rooms']}|{o['id'] for o in g['nodes']['objects']} for a,b in g['edges']); print('edges OK')"
```
Expected: `95 objects 7 rooms` (or 8 incl. unassigned) and `edges OK`.

- [ ] **Step 4: Commit**

```bash
git add build_scene_graph.py
git commit -m "feat: CLI to build and serialize the scene graph"
```

---

## Task 8: Interactive 3D viewer (`viewer_template.html`)

Two stacked WebGL canvases sharing one camera + one OrbitControls. Top: graph nodes/edges/labels from `scene_graph.json`. Bottom: stage shell GLB.

**Files:**
- Create: `viewer_template.html`

- [ ] **Step 1: Write the viewer**

Create `viewer_template.html`:

```html
<!doctype html>
<html>
<head>
<meta charset="utf-8" />
<title>Scene Graph 102344193</title>
<style>
  body { margin: 0; font-family: sans-serif; background: #111; color: #eee; overflow: hidden; }
  canvas { display: block; }
  /* Label overlays must not intercept drags: pointer-events none. */
  .label { position: fixed; left: 8px; padding: 2px 8px; pointer-events: none;
           background: rgba(0,0,0,.5); border-radius: 4px; font-size: 13px; z-index: 2; }
  #topLabel { top: 6px; }
  #botLabel { top: calc(50% + 6px); }
  #divider { position: fixed; left: 0; right: 0; top: 50%; height: 2px;
             background: #444; pointer-events: none; z-index: 2; }
</style>
<script type="importmap">
{ "imports": {
  "three": "https://unpkg.com/three@0.160.0/build/three.module.js",
  "three/addons/": "https://unpkg.com/three@0.160.0/examples/jsm/"
} }
</script>
</head>
<body>
<div class="label" id="topLabel">Scene graph nodes (real positions)</div>
<div class="label" id="botLabel">GLB stage shell</div>
<div id="divider"></div>

<script type="module">
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';

const PALETTE = [0xe6194b,0x3cb44b,0xffe119,0x4363d8,0xf58231,
                 0x911eb4,0x46f0f0,0xf032e6,0xbcf60c,0xfabebe];

// Single canvas, single camera, single OrbitControls. The window is split into
// two stacked viewports (scissor regions) that render two scenes from the SAME
// camera, so dragging anywhere orbits both halves in lockstep.
const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(window.devicePixelRatio);
renderer.setSize(window.innerWidth, window.innerHeight);
document.body.appendChild(renderer.domElement);

function halfAspect() { return window.innerWidth / (window.innerHeight / 2); }
const camera = new THREE.PerspectiveCamera(55, halfAspect(), 0.05, 500);
camera.position.set(-3, 12, 6);
const controls = new OrbitControls(camera, renderer.domElement);

const sceneTop = new THREE.Scene();   // scene-graph nodes
const sceneBot = new THREE.Scene();   // GLB stage shell
for (const s of [sceneTop, sceneBot]) {
  s.add(new THREE.AmbientLight(0xffffff, 0.9));
  const d = new THREE.DirectionalLight(0xffffff, 0.7); d.position.set(5, 10, 5);
  s.add(d);
}

function textSprite(text) {
  const c = document.createElement('canvas'); c.width = 256; c.height = 64;
  const ctx = c.getContext('2d');
  ctx.fillStyle = 'rgba(0,0,0,0.6)'; ctx.fillRect(0, 0, 256, 64);
  ctx.font = '28px sans-serif'; ctx.fillStyle = '#fff';
  ctx.fillText(text, 8, 42);
  const tex = new THREE.CanvasTexture(c);
  const spr = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, depthTest: false }));
  spr.scale.set(1.2, 0.3, 1);
  return spr;
}

fetch('./scene_graph.json').then(r => r.json()).then(g => {
  const roomColor = {}; let ci = 0;
  for (const r of g.nodes.rooms) {
    roomColor[r.id] = r.id === 'unassigned' ? 0x888888 : PALETTE[ci++ % PALETTE.length];
  }
  const pos = {};  // node id -> THREE.Vector3

  // object nodes at real positions
  const objGeo = new THREE.SphereGeometry(0.08, 12, 12);
  for (const o of g.nodes.objects) {
    const p = new THREE.Vector3(o.translation[0], o.translation[1], o.translation[2]);
    pos[o.id] = p;
    const m = new THREE.Mesh(objGeo,
      new THREE.MeshStandardMaterial({ color: roomColor[o.room] || 0xffffff }));
    m.position.copy(p); sceneTop.add(m);
  }
  // room nodes lifted above their objects; scene node highest
  const ys = g.nodes.objects.map(o => o.translation[1]);
  const roomY = (ys.length ? Math.max(...ys) : 0) + 1.0;
  const roomGeo = new THREE.SphereGeometry(0.22, 16, 16);
  for (const r of g.nodes.rooms) {
    const p = new THREE.Vector3(r.centroid[0], roomY, r.centroid[2]);
    pos[r.id] = p;
    const m = new THREE.Mesh(roomGeo,
      new THREE.MeshStandardMaterial({ color: roomColor[r.id] }));
    m.position.copy(p); sceneTop.add(m);
    const lab = textSprite(r.type); lab.position.copy(p).add(new THREE.Vector3(0, 0.4, 0));
    sceneTop.add(lab);
  }
  const sc = g.nodes.scene.bbox;
  const center = new THREE.Vector3(
    (sc.min[0] + sc.max[0]) / 2, roomY + 1.5, (sc.min[2] + sc.max[2]) / 2);
  pos['scene'] = center;
  const sm = new THREE.Mesh(new THREE.SphereGeometry(0.35, 16, 16),
    new THREE.MeshStandardMaterial({ color: 0xffffff }));
  sm.position.copy(center); sceneTop.add(sm);

  // edges
  const pts = [];
  for (const [a, b] of g.edges) {
    if (pos[a] && pos[b]) { pts.push(pos[a].clone(), pos[b].clone()); }
  }
  const eg = new THREE.BufferGeometry().setFromPoints(pts);
  sceneTop.add(new THREE.LineSegments(eg,
    new THREE.LineBasicMaterial({ color: 0x999999, transparent: true, opacity: 0.5 })));

  controls.target.copy(new THREE.Vector3(center.x, 1, center.z));
  controls.update();
}).catch(err => console.error('scene_graph.json load failed', err));

new GLTFLoader().load('../hssd-hab/stages/102344193.glb',
  gltf => sceneBot.add(gltf.scene),
  undefined,
  err => console.error('GLB load failed', err));

function onResize() {
  renderer.setSize(window.innerWidth, window.innerHeight);
  camera.aspect = halfAspect();
  camera.updateProjectionMatrix();
}
window.addEventListener('resize', onResize);

function renderSplit() {
  const w = window.innerWidth, h = window.innerHeight, half = Math.floor(h / 2);
  renderer.setScissorTest(true);
  // WebGL viewport origin is bottom-left, so the top half is the upper region.
  renderer.setViewport(0, half, w, h - half);
  renderer.setScissor(0, half, w, h - half);
  renderer.render(sceneTop, camera);
  renderer.setViewport(0, 0, w, half);
  renderer.setScissor(0, 0, w, half);
  renderer.render(sceneBot, camera);
}

function animate() {
  requestAnimationFrame(animate);
  controls.update();
  renderSplit();
}
animate();
</script>
</body>
</html>
```

- [ ] **Step 2: Build outputs (now succeeds end-to-end)**

Run: `conda run -n habitat python build_scene_graph.py`
Expected: full stats printed; both `scene_graph.json` and `scene_graph_viewer.html` written with no error.

- [ ] **Step 3: Verify the viewer file copied**

Run: `ls -la room_102344193/output/scene_graph_viewer.html`
Expected: file exists, non-zero size.

- [ ] **Step 4: Commit**

```bash
git add viewer_template.html
git commit -m "feat: synchronized two-panel Three.js scene-graph viewer"
```

---

## Task 9: End-to-end run, manual verification, docs

**Files:**
- Modify: `CLAUDE.md`

- [ ] **Step 1: Optional — enable AABBs**

`trimesh` is not installed; AABBs will be `null` without it. To enable the best-effort AABBs:

Run: `conda run -n habitat pip install trimesh`
(If this fails or is undesirable, skip — the graph still builds with `aabb: null`.)

- [ ] **Step 2: Full run + test suite**

Run:
```bash
conda run -n habitat python tests/test_scene_graph_lib.py
conda run -n habitat python build_scene_graph.py
```
Expected: `ALL PASS`; then stats showing 95 objects across 7 rooms with these inferred types — `room_0 living_room`, `room_1 game_room`, `room_2 nursery`, `room_3 kitchen`, `room_4 bathroom`, `room_5 bathroom`, `room_6 bedroom` (plus an `unassigned` bucket for the handful of corridor/center objects).

- [ ] **Step 3: Manual viewer check**

Run (in a background shell): `python -m http.server 8000`
Open `http://localhost:8000/room_102344193/output/scene_graph_viewer.html` in a browser.
Confirm: top panel shows colored node clusters with room-type labels and hierarchy lines; bottom panel shows the stage shell; dragging either panel rotates both together; node clusters line up spatially over the shell. Stop the server afterward.

- [ ] **Step 4: Update CLAUDE.md**

Add to the "Common commands" section of `CLAUDE.md`:

```markdown
# Build the HOV-SG-style scene graph (Scene -> Room -> Object)
conda run -n habitat python build_scene_graph.py

# View the interactive 3D scene graph (serve over HTTP, then open in browser)
python -m http.server 8000
# http://localhost:8000/room_102344193/output/scene_graph_viewer.html
```

Add a short subsection under "Architecture" describing `build_scene_graph.py` / `scene_graph_lib.py`: GT-driven hierarchy from `scene_instance.json` + lexicon, manual room boxes, weighted room-type inference, best-effort AABBs (trimesh), outputs `scene_graph.json` + `scene_graph_viewer.html`.

- [ ] **Step 5: Commit**

```bash
git add CLAUDE.md
git commit -m "docs: document scene graph build + viewer commands"
```

---

## Notes / risks

- **23 unknown categories:** recovery depends on an HSSD metadata CSV that may not be downloadable; the plan degrades to `unknown` and reports the count. This is expected and acceptable per the design.
- **`room_4`/`room_5` both infer `bathroom`:** correct given their objects (toilet/shower/laundry cluster and a basin vanity); room *ids* stay distinct so the graph is unambiguous.
- **Coordinate alignment:** HSSD GLBs and instance translations are Y-up in the same world frame, so top-panel nodes register over the bottom-panel shell with no extra transform. If a future scene shows a mismatch, that's the first place to check.
- **trimesh absent:** AABBs become `null`; everything else works. Install is optional in Task 9.
```
