"""Dependency-free assert tests for scene_graph_io (run via python -m)."""
import json
import os
import tempfile

from mcp_service.scene_graph_io import save_scene_graph, validate_scene_graph


def test_roundtrip_through_disk():
    data = {"nodes": {"scene": {}, "rooms": [], "objects": []},
            "edges": [["scene", "room_0"], ["room_0", "obj_1"]]}
    d = tempfile.mkdtemp()
    p = os.path.join(d, "sg.json")
    save_scene_graph(data, p)
    with open(p) as f:
        back = json.load(f)
    assert back == data, back


def test_rejects_non_dict():
    try:
        validate_scene_graph([1, 2, 3])
        assert False, "expected ValueError"
    except ValueError:
        pass


def test_rejects_missing_keys():
    try:
        validate_scene_graph({"nodes": {}})
        assert False, "expected ValueError"
    except ValueError:
        pass


def test_rejects_bad_nodes_shape():
    # nodes present but rooms is not a list -> reject
    try:
        validate_scene_graph({"nodes": {"scene": {}, "rooms": "oops",
                                        "objects": []}, "edges": []})
        assert False, "expected ValueError"
    except ValueError:
        pass


def test_bad_body_leaves_existing_file_unchanged():
    d = tempfile.mkdtemp()
    p = os.path.join(d, "sg.json")
    orig = {"nodes": {}, "edges": []}
    with open(p, "w") as f:
        json.dump(orig, f)
    try:
        save_scene_graph({"bad": 1}, p)
        assert False, "expected ValueError"
    except ValueError:
        pass
    with open(p) as f:
        assert json.load(f) == orig, "file was modified on invalid input"


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items())
           if k.startswith("test_") and callable(v)]
    for fn in fns:
        fn()
        print("ok", fn.__name__)
    print("all passed")
