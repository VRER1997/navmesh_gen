"""Minimal LLM agent that turns a free-text prompt into MCP tool calls.

Two modes:
- openai:   uses an OpenAI-protocol endpoint (configurable base_url/api_key/model)
            with tool-calling. Handles arbitrary prompts.
- fallback: rule-based router used when the endpoint is not configured. It still
            invokes the *real* MCP tools (via the same `call_tool`), so MCP
            invocation is demonstrable without any API key.

`call_tool(name, args) -> awaitable(result)` is provided by the caller (app.py)
and routes to the live MCP client session.

A future langgraph implementation can replace this module while reusing the MCP
server and `call_tool` executor unchanged.
"""
import json
import os

SYSTEM_PROMPT = (
    "You answer questions about a 3D indoor scene graph. Use the provided tools "
    "to look up rooms and objects and their locations. Prefer calling a tool over "
    "guessing. Keep answers short."
)


def _config():
    return (os.environ.get("SG_OPENAI_BASE_URL"),
            os.environ.get("SG_OPENAI_API_KEY"),
            os.environ.get("SG_OPENAI_MODEL"))


def is_configured():
    base, key, model = _config()
    return bool(base and key and model)


async def run_agent(prompt, tools_openai, call_tool):
    """Return {answer, tool_calls:[{name,arguments,result}], mode}."""
    if is_configured():
        return await _run_openai(prompt, tools_openai, call_tool)
    return await _run_fallback(prompt, call_tool)


# --------------------------------------------------------------------------- #
# OpenAI-protocol tool-calling loop
# --------------------------------------------------------------------------- #
async def _run_openai(prompt, tools_openai, call_tool, max_steps=5):
    from openai import AsyncOpenAI
    base, key, model = _config()
    client = AsyncOpenAI(base_url=base, api_key=key)
    messages = [{"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt}]
    trace = []
    for _ in range(max_steps):
        resp = await client.chat.completions.create(
            model=model, messages=messages, tools=tools_openai, tool_choice="auto")
        msg = resp.choices[0].message
        if not msg.tool_calls:
            return {"answer": msg.content or "", "tool_calls": trace, "mode": "openai"}
        messages.append({"role": "assistant", "content": msg.content,
                         "tool_calls": [tc.model_dump() for tc in msg.tool_calls]})
        for tc in msg.tool_calls:
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}
            result = await call_tool(tc.function.name, args)
            trace.append({"name": tc.function.name, "arguments": args, "result": result})
            messages.append({"role": "tool", "tool_call_id": tc.id,
                             "content": json.dumps(result, ensure_ascii=False)})
    return {"answer": "(stopped after max tool steps)", "tool_calls": trace, "mode": "openai"}


# --------------------------------------------------------------------------- #
# Rule-based fallback (no API key needed) — still calls the real MCP tools
# --------------------------------------------------------------------------- #
LIST_HINTS = ["list room", "all rooms", "what rooms", "which rooms", "how many rooms",
              "rooms?", "房间列表", "有哪些房间", "所有房间", "几个房间", "房间有哪些"]


async def _run_fallback(prompt, call_tool):
    from mcp_service.scene_graph_query import SceneGraph
    sg = SceneGraph()
    p = prompt.lower()
    trace = []

    async def do(name, args):
        result = await call_tool(name, args)
        trace.append({"name": name, "arguments": args, "result": result})
        return result

    def _norm(s):
        return s.replace("_", " ")

    # 1) list rooms
    if any(h in p for h in LIST_HINTS):
        rooms = (await do("list_rooms", {})).get("rooms", [])
        names = ", ".join(f"{r['type']} ({r['id']})" for r in rooms)
        return {"answer": f"There are {len(rooms)} rooms: {names}.",
                "tool_calls": trace, "mode": "fallback"}

    # 2) object/category lookup takes priority when a category is named
    cat = next((c for c in sg.categories() if c.lower() in p or _norm(c.lower()) in p), None)
    room = next((t for t in sg.room_types() if t.lower() in p or _norm(t.lower()) in p), None)

    if cat:
        objs = (await do("find_objects", {"category": cat})).get("objects", [])
        if objs:
            locs = "; ".join(
                f"{o['id']} at ({o['translation'][0]:.1f}, {o['translation'][1]:.1f}, "
                f"{o['translation'][2]:.1f}) in {o['room']}" for o in objs[:8])
            more = "" if len(objs) <= 8 else f" (+{len(objs) - 8} more)"
            return {"answer": f"Found {len(objs)} '{cat}': {locs}{more}.",
                    "tool_calls": trace, "mode": "fallback"}
        return {"answer": f"No objects matched '{cat}'.", "tool_calls": trace, "mode": "fallback"}

    # 3) room location
    if room:
        res = await do("get_room_location", {"room": room})
        r = res.get("room")
        if r:
            c = r["centroid"]
            return {"answer": f"Room '{r['type']}' ({r['id']}) is centered at "
                              f"({c[0]:.1f}, {c[1]:.1f}, {c[2]:.1f}).",
                    "tool_calls": trace, "mode": "fallback"}

    # 4) nothing matched
    return {"answer": "I can list rooms, locate a room, or find objects by category. "
                      "Try: 'list rooms', 'where is the kitchen', or 'where are the plants'.",
            "tool_calls": trace, "mode": "fallback"}
