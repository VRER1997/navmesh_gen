"""FastAPI backend: serves the 3D viewer and a /chat endpoint backed by MCP.

Run:  conda run -n scenegraph uvicorn mcp_service.app:app --port 8000
Open: http://localhost:8000/output/scene_graph_viewer.html

On startup it launches the MCP server (mcp_service.server) over stdio and keeps
one client session open for the app's lifetime. /chat runs the agent, which
calls MCP tools through that session.
"""
import json
import os
import sys
from contextlib import AsyncExitStack, asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from mcp_service.agent import run_agent, stream_agent
from mcp_service.scene_graph_io import save_scene_graph

# Best-effort load mcp_service/.env so SG_OPENAI_* can be set without exporting.
try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))
except Exception:
    pass

ROOM_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "room_102344193")


def _mcp_tool_to_openai(t):
    return {"type": "function", "function": {
        "name": t.name, "description": t.description or "",
        "parameters": t.inputSchema or {"type": "object", "properties": {}}}}


def _extract(call_result):
    """Turn an MCP CallToolResult into plain JSON-able data.

    Tools return a single dict envelope, so the normal path is one JSON block.
    """
    sc = getattr(call_result, "structuredContent", None)
    if sc is not None:
        return sc
    out = []
    for c in call_result.content:
        txt = getattr(c, "text", None)
        if txt is None:
            continue
        try:
            out.append(json.loads(txt))
        except json.JSONDecodeError:
            out.append(txt)
    if not out:
        return None
    return out[0] if len(out) == 1 else out


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with AsyncExitStack() as stack:
        params = StdioServerParameters(
            command=sys.executable, args=["-m", "mcp_service.server"])
        read, write = await stack.enter_async_context(stdio_client(params))
        session = await stack.enter_async_context(ClientSession(read, write))
        await session.initialize()
        tools = (await session.list_tools()).tools
        app.state.session = session
        app.state.tools_openai = [_mcp_tool_to_openai(t) for t in tools]
        yield


app = FastAPI(lifespan=lifespan)


@app.post("/chat")
async def chat(req: Request):
    body = await req.json()
    prompt = (body.get("prompt") or "").strip()
    lang = body.get("lang") or "zh"
    think = body.get("think")
    if think is None:
        think = True
    if not prompt:
        return {"answer": "（空提问）" if lang == "zh" else "(empty prompt)",
                "tool_calls": [], "mode": "none"}

    async def call_tool(name, args):
        return _extract(await app.state.session.call_tool(name, args))

    return await run_agent(prompt, app.state.tools_openai, call_tool, lang, think)


@app.post("/chat/stream")
async def chat_stream(req: Request):
    body = await req.json()
    prompt = (body.get("prompt") or "").strip()
    lang = body.get("lang") or "zh"
    think = body.get("think")
    if think is None:
        think = True

    async def call_tool(name, args):
        return _extract(await app.state.session.call_tool(name, args))

    async def gen():
        if not prompt:
            yield "data: " + json.dumps({"type": "done"}) + "\n\n"
            return
        try:
            async for ev in stream_agent(prompt, app.state.tools_openai, call_tool, lang, think):
                yield "data: " + json.dumps(ev, ensure_ascii=False) + "\n\n"
        except Exception as e:  # surface backend errors to the client stream
            yield "data: " + json.dumps({"type": "error", "message": str(e)}) + "\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache",
                                      "X-Accel-Buffering": "no"})


@app.put("/scene_graph")
async def put_scene_graph(req: Request):
    """Overwrite room_102344193/output/scene_graph.json with the posted graph."""
    try:
        body = await req.json()
    except Exception:
        return JSONResponse({"ok": False, "error": "invalid JSON body"},
                            status_code=400)
    path = os.path.join(ROOM_DIR, "output", "scene_graph.json")
    try:
        save_scene_graph(body, path)
    except ValueError as e:
        return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
    except OSError as e:
        return JSONResponse({"ok": False, "error": str(e)}, status_code=500)
    return {"ok": True}


# Static viewer last, so /chat takes precedence. Root = room dir so the viewer's
# ./scene_graph.json and ../hssd-hab/... relative paths resolve.
app.mount("/", StaticFiles(directory=ROOM_DIR, html=True), name="static")
