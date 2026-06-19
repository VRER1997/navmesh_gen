"""Dependency-free assert tests for the scene-graph query layer.

Run: conda run -n scenegraph python -m mcp_service.test_query
(or with any Python; only needs the stdlib + scene_graph.json)
"""
from mcp_service.scene_graph_query import SceneGraph

TESTS = []
def test(fn): TESTS.append(fn); return fn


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
