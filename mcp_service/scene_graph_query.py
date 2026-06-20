"""Pure query layer over the generated scene_graph.json (no third-party deps).

The single source of truth for every MCP tool. Matching is case-insensitive
and accepts either an id or a human name (room type / object category).
"""
import json
import os

DEFAULT_GRAPH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "room_102344193", "output", "scene_graph.json")


class SceneGraph:
    def __init__(self, path=None):
        self.path = path or DEFAULT_GRAPH
        with open(self.path) as f:
            self.g = json.load(f)
        self.rooms = self.g["nodes"]["rooms"]
        self.objects = self.g["nodes"]["objects"]
        self._room_by_id = {r["id"]: r for r in self.rooms}
        self._obj_by_id = {o["id"]: o for o in self.objects}

    # -- vocab helpers (used by the fallback router) --------------------------
    def room_types(self):
        return sorted({r["type"] for r in self.rooms})

    def categories(self):
        return sorted({o["category"] for o in self.objects})

    # -- tools ----------------------------------------------------------------
    def list_rooms(self):
        """All rooms as {id, type}."""
        return [{"id": r["id"], "type": r["type"]} for r in self.rooms]

    def _match_room(self, query):
        q = str(query).strip().lower()
        if q in self._room_by_id:
            return self._room_by_id[q]
        for r in self.rooms:                       # exact type
            if r["type"].lower() == q:
                return r
        for r in self.rooms:                       # substring of type
            if q and q in r["type"].lower():
                return r
        return None

    def get_room_location(self, room):
        """A room's centroid + 3D bbox, matched by id or type. None if missing."""
        r = self._match_room(room)
        if not r:
            return None
        return {"id": r["id"], "type": r["type"],
                "centroid": r["centroid"], "bbox_3d": r["bbox_3d"]}

    def _obj_view(self, o):
        return {"id": o["id"], "category": o["category"],
                "translation": o["translation"], "bbox_3d": o["bbox_3d"],
                "room": o["room"]}

    def get_object_location(self, query):
        """Objects matching an id or category (exact id, else category match)."""
        q = str(query).strip().lower()
        if q in self._obj_by_id:
            return [self._obj_view(self._obj_by_id[q])]
        return self.find_objects(q)

    def find_objects(self, category):
        """All objects whose category equals or contains `category`, with positions."""
        q = str(category).strip().lower()
        exact = [self._obj_view(o) for o in self.objects if o["category"].lower() == q]
        if exact:
            return exact
        return [self._obj_view(o) for o in self.objects if q and q in o["category"].lower()]


# --- live reload -----------------------------------------------------------
# The viewer's "save to server" overwrites scene_graph.json while the MCP server
# keeps running, so tools must serve the LATEST file, not a startup snapshot.
# Cache by (path, mtime): re-parse only when the file actually changes.
_cache = {"sg": None, "path": None, "mtime": None}


def load_scene_graph(path=None):
    """Return a SceneGraph for the current file, reloading it if it changed."""
    p = path or DEFAULT_GRAPH
    mtime = os.path.getmtime(p)
    if _cache["sg"] is None or _cache["path"] != p or _cache["mtime"] != mtime:
        _cache["sg"] = SceneGraph(p)
        _cache["path"] = p
        _cache["mtime"] = mtime
    return _cache["sg"]
