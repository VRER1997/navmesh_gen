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


def main():
    for fn in TESTS:
        fn(); print("PASS", fn.__name__)
    print("ALL PASS")

if __name__ == "__main__":
    main()
