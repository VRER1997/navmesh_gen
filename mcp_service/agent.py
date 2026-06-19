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

from mcp_service.labels_zh import zh

SYSTEM_PROMPT = {
    "en": ("You answer questions about a 3D indoor scene graph. Use the provided "
           "tools to look up rooms and objects and their locations. Prefer calling "
           "a tool over guessing. Keep answers short. Answer in English."),
    "zh": ("你负责回答关于一个三维室内场景图的问题。请使用提供的工具来查询房间、物体"
           "及其位置，优先调用工具而不要凭空猜测。回答简洁，并用中文回答。"),
}


def _config():
    return (os.environ.get("SG_OPENAI_BASE_URL"),
            os.environ.get("SG_OPENAI_API_KEY"),
            os.environ.get("SG_OPENAI_MODEL"))


def is_configured():
    base, key, model = _config()
    return bool(base and key and model)


async def stream_agent(prompt, tools_openai, call_tool, lang="zh", think=True):
    """Async generator of timeline events:

      {"type":"start","mode":...}
      {"type":"think_delta","text":...}   incremental reasoning
      {"type":"tool","name","arguments","result"}
      {"type":"answer_delta","text":...}  incremental final answer
      {"type":"done"}

    `lang` ('zh' default | 'en') controls the answer language.
    `think` False hides reasoning (and uses SG_OPENAI_MODEL_NOTHINK if set).
    """
    mode = "openai" if is_configured() else "fallback"
    yield {"type": "start", "mode": mode}
    if mode == "openai":
        async for ev in _stream_openai(prompt, tools_openai, call_tool, lang, think):
            yield ev
    else:
        async for ev in _stream_fallback(prompt, call_tool, lang):
            yield ev


async def run_agent(prompt, tools_openai, call_tool, lang="zh", think=True):
    """Non-streaming wrapper: consume stream_agent and assemble the full result."""
    events, tool_calls, reasoning, answer, think_buf = [], [], [], [], []
    mode = "openai" if is_configured() else "fallback"

    def flush_think():
        if think_buf:
            text = "".join(think_buf)
            events.append({"type": "think", "text": text})
            reasoning.append(text)
            think_buf.clear()

    async for ev in stream_agent(prompt, tools_openai, call_tool, lang, think):
        t = ev["type"]
        if t == "start":
            mode = ev["mode"]
        elif t == "think_delta":
            think_buf.append(ev["text"])
        elif t == "tool":
            flush_think()
            events.append(ev)
            tool_calls.append({k: ev[k] for k in ("name", "arguments", "result")})
        elif t == "answer_delta":
            flush_think()
            answer.append(ev["text"])
        elif t == "answer_discard":
            answer.clear()
        elif t == "done":
            flush_think()
    return {"answer": "".join(answer), "tool_calls": tool_calls, "events": events,
            "reasoning": "\n\n".join(reasoning), "mode": mode}


# --------------------------------------------------------------------------- #
# OpenAI-protocol streaming tool-calling loop
# --------------------------------------------------------------------------- #
def _delta_reasoning(delta):
    for attr in ("reasoning_content", "reasoning"):
        v = getattr(delta, attr, None)
        if v:
            return v
    extra = getattr(delta, "model_extra", None) or {}
    return extra.get("reasoning_content") or extra.get("reasoning")


async def _stream_openai(prompt, tools_openai, call_tool, lang="zh", think=True, max_steps=6):
    from openai import AsyncOpenAI
    base, key, model = _config()
    if not think:
        model = os.environ.get("SG_OPENAI_MODEL_NOTHINK") or model
    client = AsyncOpenAI(base_url=base, api_key=key)
    messages = [{"role": "system", "content": SYSTEM_PROMPT.get(lang, SYSTEM_PROMPT["zh"])},
                {"role": "user", "content": prompt}]

    for _ in range(max_steps):
        stream = await client.chat.completions.create(
            model=model, messages=messages, tools=tools_openai,
            tool_choice="auto", stream=True)
        content = ""
        tool_acc = {}    # index -> {id, name, args}
        async for chunk in stream:
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta
            rc = _delta_reasoning(delta)
            if rc and think:                 # hide reasoning when thinking is off
                yield {"type": "think_delta", "text": rc}
            if getattr(delta, "content", None):
                content += delta.content
                yield {"type": "answer_delta", "text": delta.content}
            for tcd in (delta.tool_calls or []):
                slot = tool_acc.setdefault(tcd.index, {"id": None, "name": "", "args": ""})
                if tcd.id:
                    slot["id"] = tcd.id
                if tcd.function:
                    if tcd.function.name:
                        slot["name"] += tcd.function.name
                    if tcd.function.arguments:
                        slot["args"] += tcd.function.arguments

        if not tool_acc:                       # final answer was streamed above
            yield {"type": "done"}
            return

        # This step made tool calls, so any content streamed was preamble, not the
        # final answer — tell the client to drop it (the answer comes in a later step).
        if content.strip():
            yield {"type": "answer_discard"}

        tcs = []
        for idx in sorted(tool_acc):
            s = tool_acc[idx]
            tcs.append({"id": s["id"] or f"call_{idx}", "type": "function",
                        "function": {"name": s["name"], "arguments": s["args"] or "{}"}})
        messages.append({"role": "assistant", "content": content or None, "tool_calls": tcs})
        for idx in sorted(tool_acc):
            s = tool_acc[idx]
            try:
                args = json.loads(s["args"] or "{}")
            except json.JSONDecodeError:
                args = {}
            res = await call_tool(s["name"], args)
            yield {"type": "tool", "name": s["name"], "arguments": args, "result": res}
            messages.append({"role": "tool", "tool_call_id": s["id"] or f"call_{idx}",
                             "content": json.dumps(res, ensure_ascii=False)})

    yield {"type": "answer_delta", "text": "(stopped after max tool steps)"}
    yield {"type": "done"}


async def _stream_fallback(prompt, call_tool, lang="zh"):
    """No token streaming without an LLM: emit tool results in order, then the answer."""
    res = await _run_fallback(prompt, call_tool, lang)
    for e in res["events"]:
        if e.get("type") == "tool":
            yield {"type": "tool", "name": e["name"],
                   "arguments": e["arguments"], "result": e["result"]}
    yield {"type": "answer_delta", "text": res["answer"]}
    yield {"type": "done"}


# --------------------------------------------------------------------------- #
# Rule-based fallback (no API key needed) — still calls the real MCP tools
# --------------------------------------------------------------------------- #
LIST_HINTS = ["list room", "all rooms", "what rooms", "which rooms", "how many rooms",
              "rooms?", "房间列表", "有哪些房间", "所有房间", "几个房间", "房间有哪些"]


async def _run_fallback(prompt, call_tool, lang="zh"):
    from mcp_service.scene_graph_query import SceneGraph
    sg = SceneGraph()
    p = prompt.lower()
    trace = []
    is_zh = lang == "zh"
    room_type_of = {r["id"]: r["type"] for r in sg.rooms}

    async def do(name, args):
        result = await call_tool(name, args)
        trace.append({"name": name, "arguments": args, "result": result})
        return result

    def _norm(s):
        return s.replace("_", " ")

    def name_of(term):
        return zh(term) if is_zh else term

    def room_label(rid):
        return name_of(room_type_of.get(rid, rid))

    def done(answer):
        events = [{"type": "tool", **c} for c in trace]
        return {"answer": answer, "tool_calls": trace, "events": events,
                "mode": "fallback", "reasoning": ""}

    # 1) list rooms
    if any(h in p for h in LIST_HINTS):
        rooms = (await do("list_rooms", {})).get("rooms", [])
        if is_zh:
            names = "、".join(f"{zh(r['type'])}（{r['id']}）" for r in rooms)
            return done(f"场景中共有 {len(rooms)} 个房间：{names}。")
        names = ", ".join(f"{r['type']} ({r['id']})" for r in rooms)
        return done(f"There are {len(rooms)} rooms: {names}.")

    # 2) object/category lookup takes priority when a category is named.
    #    Match the English term, its spaced form, or its Chinese label in the prompt.
    def named(term):
        return term.lower() in p or _norm(term.lower()) in p or zh(term) in p
    cat = next((c for c in sg.categories() if named(c)), None)
    room = next((t for t in sg.room_types() if named(t)), None)

    if cat:
        objs = (await do("find_objects", {"category": cat})).get("objects", [])
        if not objs:
            return done(f"没有找到「{name_of(cat)}」。" if is_zh
                        else f"No objects matched '{cat}'.")
        if is_zh:
            locs = "；".join(
                f"{o['id']} 位于 ({o['translation'][0]:.1f}, {o['translation'][1]:.1f}, "
                f"{o['translation'][2]:.1f})，在{room_label(o['room'])}" for o in objs[:8])
            more = "" if len(objs) <= 8 else f"（另有 {len(objs) - 8} 个）"
            return done(f"找到 {len(objs)} 个「{name_of(cat)}」：{locs}{more}。")
        locs = "; ".join(
            f"{o['id']} at ({o['translation'][0]:.1f}, {o['translation'][1]:.1f}, "
            f"{o['translation'][2]:.1f}) in {o['room']}" for o in objs[:8])
        more = "" if len(objs) <= 8 else f" (+{len(objs) - 8} more)"
        return done(f"Found {len(objs)} '{cat}': {locs}{more}.")

    # 3) room location
    if room:
        r = (await do("get_room_location", {"room": room})).get("room")
        if r:
            c = r["centroid"]
            if is_zh:
                return done(f"「{zh(r['type'])}」（{r['id']}）的中心位于 "
                            f"({c[0]:.1f}, {c[1]:.1f}, {c[2]:.1f})。")
            return done(f"Room '{r['type']}' ({r['id']}) is centered at "
                        f"({c[0]:.1f}, {c[1]:.1f}, {c[2]:.1f}).")

    # 4) nothing matched
    if is_zh:
        return done("我可以列出房间、定位某个房间，或按类别查找物体。"
                    "试试：『有哪些房间』『厨房在哪里』『植物在哪里』。")
    return done("I can list rooms, locate a room, or find objects by category. "
                "Try: 'list rooms', 'where is the kitchen', or 'where are the plants'.")
