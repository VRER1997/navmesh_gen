"""Atomic validate + write helpers for scene_graph.json (no third-party deps)."""
import json
import os
import tempfile


def validate_scene_graph(data):
    """Raise ValueError unless data looks like a scene graph (nodes + edges)."""
    if not isinstance(data, dict):
        raise ValueError("scene graph must be a JSON object")
    if "nodes" not in data or "edges" not in data:
        raise ValueError("scene graph must have 'nodes' and 'edges'")
    if not isinstance(data["nodes"], dict):
        raise ValueError("'nodes' must be an object")
    if not isinstance(data["edges"], list):
        raise ValueError("'edges' must be a list")
    nodes = data["nodes"]
    if not isinstance(nodes.get("scene"), dict):
        raise ValueError("'nodes.scene' must be an object")
    if not isinstance(nodes.get("rooms"), list):
        raise ValueError("'nodes.rooms' must be a list")
    if not isinstance(nodes.get("objects"), list):
        raise ValueError("'nodes.objects' must be a list")


def save_scene_graph(data, path):
    """Validate, then atomically write data to path (temp file + os.replace)."""
    validate_scene_graph(data)
    target = os.path.abspath(path)
    d = os.path.dirname(target)
    fd, tmp = tempfile.mkstemp(dir=d, suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.chmod(tmp, 0o644)
        os.replace(tmp, target)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise
