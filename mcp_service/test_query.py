"""Dependency-free assert tests for the scene-graph query layer.

Run: conda run -n scenegraph python -m mcp_service.test_query
(or with any Python; only needs the stdlib + scene_graph.json)
"""
import json
import os
import tempfile

from mcp_service.scene_graph_query import SceneGraph, load_scene_graph

TESTS = []
def test(fn): TESTS.append(fn); return fn


@test
def test_load_scene_graph_reloads_on_change():
    # load_scene_graph must reflect the latest saved file (viewer "save to server"
    # overwrites it), not a startup snapshot.
    d = tempfile.mkdtemp()
    p = os.path.join(d, "sg.json")
    base = {"nodes": {"scene": {"id": "scene", "rooms": ["room_0"]},
                      "rooms": [{"id": "room_0", "type": "kitchen", "object_ids": []}],
                      "objects": []},
            "edges": [["scene", "room_0"]]}
    with open(p, "w") as f:
        json.dump(base, f)
    sg1 = load_scene_graph(p)
    assert [r["id"] for r in sg1.list_rooms()] == ["room_0"], sg1.list_rooms()

    # overwrite with a second room and bump mtime so the change is detected
    base["nodes"]["rooms"].append({"id": "room_9", "type": "bedroom", "object_ids": []})
    with open(p, "w") as f:
        json.dump(base, f)
    os.utime(p, (os.path.getmtime(p) + 10, os.path.getmtime(p) + 10))
    sg2 = load_scene_graph(p)
    ids = [r["id"] for r in sg2.list_rooms()]
    assert ids == ["room_0", "room_9"], ids


@test
def test_list_rooms():
    sg = SceneGraph()
    rooms = sg.list_rooms()
    assert len(rooms) >= 7, len(rooms)
    assert all("id" in r and "type" in r for r in rooms)
    assert any(r["type"] == "kitchen" for r in rooms)


@test
def test_get_room_location_by_type_and_id():
    sg = SceneGraph()
    by_type = sg.get_room_location("kitchen")
    assert by_type and by_type["type"] == "kitchen"
    assert len(by_type["centroid"]) == 3 and "bbox_3d" in by_type
    by_id = sg.get_room_location(by_type["id"])
    assert by_id["id"] == by_type["id"]
    assert sg.get_room_location("no_such_room") is None


@test
def test_find_objects_by_category():
    sg = SceneGraph()
    plants = sg.find_objects("plant")
    assert len(plants) >= 1
    o = plants[0]
    assert {"id", "category", "translation", "bbox_3d", "room"} <= set(o)
    assert all(p["category"] == "plant" for p in plants)


@test
def test_get_object_location_by_id_and_category():
    sg = SceneGraph()
    toilets = sg.get_object_location("toilet")
    assert toilets and toilets[0]["category"] == "toilet"
    one = sg.get_object_location(toilets[0]["id"])
    assert len(one) == 1 and one[0]["id"] == toilets[0]["id"]


@test
def test_labels_zh_covers_vocab():
    from mcp_service.labels_zh import LABELS_ZH
    sg = SceneGraph()
    vocab = set(sg.room_types()) | set(sg.categories())
    missing = sorted(t for t in vocab if t not in LABELS_ZH)
    assert not missing, f"missing ZH labels: {missing}"


def main():
    for fn in TESTS:
        fn(); print("PASS", fn.__name__)
    print("ALL PASS")


if __name__ == "__main__":
    main()
