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


@test
def test_parse_metadata_csv(tmpdir=None):
    import tempfile
    csv = "id,wnsynsetkey,main_category\nAAA,foo.n.01,sofa\nBBB,bar.n.01,lamp\n"
    p = os.path.join(tempfile.gettempdir(), "objects_test.csv")
    open(p, "w").write(csv)
    m = sg.parse_metadata_csv(p)
    assert m == {"AAA": "sofa", "BBB": "lamp"}, m


@test
def test_parse_metadata_csv_fallback_chain():
    """main_category wins; else wnsynsetkey head; else first tag; normalized."""
    import tempfile
    csv = (
        "id,wnsynsetkey,floorplanner-category-tags,main_category\n"
        "A,showerhead.n.01,Shower heads,\n"            # wnsynsetkey head
        "B,,\"Coffee Tables,Tables,Furniture\",\n"      # first tag, normalized
        "C,toilet.n.02,Toilets,Toilet Seat\n"           # main_category wins, normalized
        "D,,,\n"                                          # nothing -> skipped
    )
    p = os.path.join(tempfile.gettempdir(), "objects_test_fallback.csv")
    open(p, "w").write(csv)
    m = sg.parse_metadata_csv(p)
    assert m == {"A": "showerhead", "B": "coffee_tables", "C": "toilet_seat"}, m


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
    # render_asset key is always present on object nodes (None when unresolved)
    assert all("render_asset" in o for o in g["nodes"]["objects"])
    # bbox_3d present on every node; degenerate point box when aabb is missing
    o0 = next(o for o in g["nodes"]["objects"] if o["id"] == "obj_0")
    assert o0["bbox_3d"] == {"min": [0, 0, 0], "max": [0, 0, 0]}, o0["bbox_3d"]
    # room bbox_3d encloses its members (obj_0 @ origin, obj_1 @ [1,0,1])
    assert r5["bbox_3d"] == {"min": [0, 0, 0], "max": [1, 0, 1]}, r5["bbox_3d"]
    # scene bbox_3d encloses everything incl. obj_2 @ [50,0,50]
    assert g["nodes"]["scene"]["bbox_3d"] == {"min": [0, 0, 0], "max": [50, 0, 50]}


@test
def test_resolve_render_asset_real_object():
    """Resolves a real instance's render GLB to a path relative to OUTPUT_DIR."""
    import json
    inst = json.load(open(sg.SCENE_JSON))["object_instances"]
    h = inst[0]["template_name"]
    rel = sg.resolve_render_asset(h, sg.OBJECTS_DIR, sg.OUTPUT_DIR)
    assert rel is not None
    assert rel.endswith(h + ".glb") and not rel.endswith(".collider.glb")
    assert rel.startswith("..")                    # output/ -> ../hssd-hab/...
    # missing template resolves to None, not a crash
    assert sg.resolve_render_asset("nope_no_such_hash", sg.OBJECTS_DIR, sg.OUTPUT_DIR) is None


def main():
    for fn in TESTS:
        fn(); print("PASS", fn.__name__)
    print("ALL PASS")

if __name__ == "__main__":
    main()
