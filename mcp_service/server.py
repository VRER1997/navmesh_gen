"""Real MCP server exposing scene-graph query tools over stdio.

Run standalone:  python -m mcp_service.server
Reusable by any MCP client (Claude Desktop, langgraph via langchain-mcp-adapters).
"""
from mcp.server.fastmcp import FastMCP

from mcp_service.scene_graph_query import load_scene_graph

mcp = FastMCP("scene-graph")


# Tools return a single dict envelope (never a bare list): FastMCP emits one
# content block per list element, which makes a 1-element list ambiguous with a
# dict on the client. A dict envelope is always exactly one unambiguous block.
@mcp.tool()
def list_rooms() -> dict:
    """List every room in the scene. Returns {"rooms": [{id, type}, ...]}."""
    return {"rooms": load_scene_graph().list_rooms()}


@mcp.tool()
def get_room_location(room: str) -> dict:
    """Get a room's location (centroid + 3D bbox) by id or type, e.g. 'kitchen'.

    Returns {"room": {id, type, centroid, bbox_3d}} or {"error": ...}.
    """
    r = load_scene_graph().get_room_location(room)
    return {"room": r} if r else {"error": f"room not found: {room}"}


@mcp.tool()
def get_object_location(query: str) -> dict:
    """Get object positions by object id or category, e.g. 'toilet' or 'obj_3'.

    Returns {"objects": [{id, category, translation, bbox_3d, room}, ...]}.
    """
    return {"objects": load_scene_graph().get_object_location(query)}


@mcp.tool()
def find_objects(category: str) -> dict:
    """Find all objects of a category and their positions, e.g. 'plant'.

    Returns {"objects": [...]}.
    """
    return {"objects": load_scene_graph().find_objects(category)}


if __name__ == "__main__":
    mcp.run()  # stdio transport
