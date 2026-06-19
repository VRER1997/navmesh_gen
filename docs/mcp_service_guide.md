# Scene-Graph MCP 服务指南

## 概述

`mcp_service/` 是一个独立的 Python 包，将场景图（`scene_graph.json`）通过 **MCP（Model Context Protocol）服务器**暴露为可查询工具，并提供一个带 `POST /chat` 和 `POST /chat/stream`(SSE) 的 **FastAPI 后端**，供 LLM（大语言模型）通过工具调用回答用户关于场景的自由文本提问。

### 为什么需要单独的 Python 环境

场景图数据构建在 `habitat` conda 环境（Python 3.9）中，但 MCP SDK 官方要求 **Python ≥ 3.10**。该服务只读取 `scene_graph.json` 文件，不需要任何 habitat 依赖，因此运行在一个专用的 `scenegraph` conda 环境（Python 3.11）中。

---

## 架构

```
┌─────────────────────────────────────────────────┐
│                   viewer (浏览器)                  │
│  http://localhost:8000/output/scene_graph_viewer. │
│  html                                            │
│                                                  │
│  右侧聊天面板 → POST /chat/stream (SSE)             │
│  实时渲染: 思考过程 + MCP 调用 + 最终回答              │
└──────────────────┬──────────────────────────────┘
                   │ HTTP (FastAPI, port 8000)
┌──────────────────▼──────────────────────────────┐
│              app.py (FastAPI)                     │
│                                                  │
│  - 启动时开启一个 MCP stdio 客户端会话               │
│  - POST /chat       → 完整 JSON 结果              │
│  - POST /chat/stream → SSE 流式事件                │
│  - 静态文件服务: room_102344193/ (root)             │
└──────────┬────────────────┬─────────────────────┘
           │ stdio          │ Python function calls
┌──────────▼────────┐  ┌────▼─────────────────────┐
│  server.py        │  │  agent.py                 │
│  (MCP 服务器)      │  │  (LLM Agent)              │
│                   │  │                           │
│  FastMCP (stdio)  │  │  OpenAI 协议 tool-calling │
│  4 个 MCP 工具:    │  │  (stream=True + 流式输出)   │
│  - list_rooms     │  │                           │
│  - get_room_      │  │  规则 fallback (无需 LLM)  │
│    location       │  │                           │
│  - get_object_    │  │  系统提示词: 中文, 简洁      │
│    location       │  │                           │
│  - find_objects   │  │  思考模式切换 (think=true/   │
│                   │  │  false)                   │
└──────────┬────────┘  └──────────┬───────────────┘
           │                      │
┌──────────▼──────────────────────▼───────────────┐
│          scene_graph_query.py                    │
│          (纯查询层, 无第三方依赖)                    │
│                                                  │
│  读取 scene_graph.json                            │
│  - list_rooms()                                  │
│  - get_room_location(room) ─ 按 id 或类型匹配      │
│  - get_object_location(query) ─ 按 id 或类别匹配    │
│  - find_objects(category) ─ 按类别查找所有物体       │
└─────────────────────────────────────────────────┘
```

---

## 快速开始

### 1. 创建环境并安装依赖

```bash
conda create -n scenegraph python=3.11 -y
conda run -n scenegraph pip install -r mcp_service/requirements.txt
```

或使用一键脚本:

```bash
./run_chat.sh --setup
```

### 2. 配置 LLM(可选,仅真实 LLM 模式需要)

```bash
cp mcp_service/.env.example mcp_service/.env
# 编辑 mcp_service/.env, 填入你的 OpenAI 协议 API:
#   SG_OPENAI_BASE_URL=https://api.deepseek.com
#   SG_OPENAI_API_KEY=sk-xxx
#   SG_OPENAI_MODEL=deepseek-v4-pro
#   (可选) SG_OPENAI_MODEL_NOTHINK=deepseek-chat
```

`.env` 已被 `.gitignore` 忽略,不会提交到仓库。

如果不配 `.env`,聊天会使用**规则 fallback**,仍然调用真实的 MCP 工具,但只能处理简单的中文/英文关键词匹配。

### 3. 启动服务

```bash
./run_chat.sh
# 或手动:
conda run -n scenegraph uvicorn mcp_service.app:app --host 127.0.0.1 --port 8000
```

打开浏览器:

```
http://localhost:8000/output/scene_graph_viewer.html
```

### 4. 运行测试

```bash
conda run -n scenegraph python -m mcp_service.test_query
# 预期输出: ALL PASS
```

---

## MCP 工具列表

所有工具都返回一个 **dict 信封**（如 `{"rooms": [...]}` 而非裸列表），因为 FastMCP 对列表的每个元素发一个独立的 content block,在客户端侧单元素列表与 dict 无法区分。

### list_rooms

列出场景中的所有房间。

```
输入: 无
输出: {"rooms": [{"id": "room_0", "type": "living_room"}, ...]}
```

### get_room_location

查询某个房间的位置信息(质心 + 3D 包围盒)。

```
输入: {"room": "kitchen"}          # 可以是 room id 或类型名
输出: {"room": {
          "id": "room_3",
          "type": "kitchen",
          "centroid": [-3.32, 0.91, -2.33],
          "bbox_3d": {"min": [x,y,z], "max": [x,y,z]}
      }}
      或 {"error": "room not found: ..."}
```

匹配规则:先按 id 精确匹配,再按 room type 精确匹配,再按 type 子串匹配,大小写不敏感。

### get_object_location

查询物体位置(按 id 或类别)。

```
输入: {"query": "toilet"}           # 可以是 obj_77 或 toilet
输出: {"objects": [{
          "id": "obj_77",
          "category": "toilet",
          "translation": [2.85, 0.0, -9.05],
          "bbox_3d": {"min": [x,y,z], "max": [x,y,z]},
          "room": "room_4"
      }]}
```

### find_objects

按类别查找所有匹配物体。

```
输入: {"category": "plant"}
输出: {"objects": [...]}            # 同 get_object_location 的内部结构
```

匹配规则:先精确匹配类别名,然后子串匹配,大小写不敏感。

---

## Agent 行为

### 双模式

`agent.py` 中的 `stream_agent()` 函数根据是否配置了 OpenAI 协议凭据自动选择模式:

| 模式 | 条件 | 行为 |
|------|------|------|
| **openai** | `SG_OPENAI_BASE_URL/API_KEY/MODEL` 都已设置 | 真实的流式 OpenAI 协议工具调用循环(最多 6 步),`stream=True`,逐 token 产出 |
| **fallback** | 任一未设置 | 规则关键词路由器 — 仍然调用真实 MCP 工具,但只支持英文类别名 + 中文标签 + 房间列表提示词 |

### 系统提示词

```
你负责回答关于一个三维室内场景图的问题。请使用提供的工具来查询房间、
物体及其位置，优先调用工具而不要凭空猜测。回答简洁，并用中文回答。
```

### 思考模式 (think)

- **`think=true`(默认)**: 流式推送模型的推理过程(`reasoning_content`)作为 `think_delta` 事件;前端可折叠显示思考内容 + 穿插在思考步骤之后的 MCP 工具调用实际时机。
- **`think=false`**: 不推送思考内容,模型切到 `SG_OPENAI_MODEL_NOTHINK`(如果配置了),回答速度更快但无推理可见。

### 回答顺序保证

某一步如果以"调用工具"结束,期间可能先流出一段开场白(content)。后端对该步骤发出 `answer_discard` 事件;前端丢弃这段提前的回答,只有**最后一步**(无工具调用)的 content 才作为最终回答呈现。

---

## SSE 流式事件规范

`POST /chat/stream` 返回 `text/event-stream`,客户端用 SSE 协议消费。

### 事件类型

| 事件 | 何时发出 | 负载 | 备注 |
|------|---------|------|------|
| `start` | 流开始(立即) | `{"mode": "openai" | "fallback"}` | 第一个事件 |
| `think_delta` | 每个推理 token | `{"text": "..."}` | 仅在 `think=true` 且模型有推理内容时 |
| `tool` | 每次 MCP 工具调用完成后 | `{"name": "...", "arguments": {...}, "result": {...}}` | 在它触发的 think 段之后立即发出 |
| `answer_delta` | 每个最终回答 token | `{"text": "..."}` | 最后一步 run 才产出 |
| `answer_discard` | 某步以工具调用结尾且流出过 content | `{}` | 前端丢弃已积累的过早回答 |
| `error` | 后端异常 | `{"message": "..."}` | 错误被捕获并加入流 |
| `done` | 流结束 | `{}` | 最后一个事件,之后连接关闭 |

### 请求参数

```json
{
  "prompt": "场景里有几个植物,分别在哪些房间？",
  "lang": "zh",          // 可选,"zh" 或 "en",默认 "zh"
  "think": true          // 可选,默认 true
}
```

### 示例事件序列

```
data: {"type":"start","mode":"openai"}

data: {"type":"think_delta","text":"用户想知道场景中有多少植物…"}

data: {"type":"tool","name":"find_objects","arguments":{"category":"plant"},"result":{…}}

data: {"type":"think_delta","text":"找到了7个植物,现在查分别在哪…"}

data: {"type":"tool","name":"get_room_location","arguments":{"room":"room_0"},"result":{…}}
data: {"type":"tool","name":"get_room_location","arguments":{"room":"room_1"},"result":{…}}

data: {"type":"think_delta","text":"现在总结…"}

data: {"type":"answer_delta","text":"场景中共有"}
data: {"type":"answer_delta","text":" 7 个植物…"}

data: {"type":"done"}
```

---

## 与 LangGraph 集成

`server.py` 是标准的 MCP stdio 服务器(FastMCP),可以被任何 MCP 客户端消费:

```python
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
import sys, asyncio

async def main():
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "mcp_service.server"])
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            result = await session.call_tool("find_objects", {"category": "plant"})
            print(result)

asyncio.run(main())
```

将 `server.py` 接入 LangGraph 的推荐方式:

```python
# 将来用 langchain-mcp-adapters 包裹
from langchain_mcp_adapters.tools import load_mcp_tools

tools = await load_mcp_tools(
    StdioServerParameters(command=sys.executable, args=["-m", "mcp_service.server"])
)
# 然后传给 LangGraph agent 的 create_react_agent 或 tool_node
```

这样未来 LangGraph agent 可以无缝消费当前的 MCP 工具签名,不需要改 `server.py`。

---

## 配置参考

### 必需(除非只用 fallback 模式)

| 环境变量 | 说明 | 示例 |
|---------|------|------|
| `SG_OPENAI_BASE_URL` | OpenAI 协议 API 的基础 URL | `https://api.deepseek.com` |
| `SG_OPENAI_API_KEY` | API 密钥 | `sk-...` |
| `SG_OPENAI_MODEL` | 模型 ID | `deepseek-v4-pro` |

### 可选

| 环境变量 | 说明 | 示例 |
|---------|------|------|
| `SG_OPENAI_MODEL_NOTHINK` | 关闭思考模式时使用的模型 | `deepseek-chat` |

### 兼容的 API 提供商

`SG_OPENAI_BASE_URL` 可以指向任何支持 OpenAI 协议 + 工具调用的端点:

| 提供商 | base_url 示例 | 备注 |
|--------|-------------|------|
| DeepSeek | `https://api.deepseek.com` | 已测试通过,有 reasoning_content |
| OpenAI | `https://api.openai.com/v1` | 标准端点 |
| 通义千问(Qwen) | `https://dashscope.aliyuncs.com/compatible-mode/v1` | 需要支持 tool calling 的模型 |
| Ollama(本地) | `http://localhost:11434/v1` | 需要模型支持 tool calling |

---

## 扩展指南

### 添加新的 MCP 工具

1. 在 `scene_graph_query.py` 的 `SceneGraph` 类中添加新方法。
2. 在 `server.py` 中用 `@mcp.tool()` 装饰器注册。
3. 如需在 fallback 中使用,在 `agent.py` 的 `_run_fallback` 中添加关键词→工具匹配。

### 修改系统提示词

编辑 `agent.py` 顶部的 `SYSTEM_PROMPT` 字典:

```python
SYSTEM_PROMPT = {
    "zh": "你负责回答关于一个三维室内场景图的问题……",
    "en": "You answer questions about a 3D indoor scene graph……",
}
```

### 添加中文标签

在 `labels_zh.py` 的 `LABELS_ZH` 字典中添加新的 EN→ZH 映射。该文件被 chat 后端和 viewer 前端共享。

### 替换 LLM Provider

`agent.py` 的 `_stream_openai()` 使用 `AsyncOpenAI`,任何兼容 OpenAI 协议的端点都能直接使用。如果要接入纯 Anthropic 或其他非 OpenAI 协议的模型,替换该函数即可,不影哃 MCP 服务器和其他组件。

---

## 常见问题

### 端口被占用

`./run_chat.sh` 会自动检查并释放端口。手动时:

```bash
lsof -ti :8000 | xargs kill -9
```

### 聊天只返回通用帮助文字

说明正在走 fallback 模式 — 检查 `.env` 是否正确配置且 `SG_OPENAI_MODEL` 是否支持 tool calling。

### 部分家具不显示

~75/95 个物体的 GLB 使用了 KTX2/Basis 纹理(`KHR_texture_basisu`)。查看器已注册 `KTX2Loader`,但如果 CDN 连不上(<https://unpkg.com/three@0.160.0/examples/jsm/libs/basis/>),纹理会加载失败(物体仍会显示为无纹理的几何体,或被省略)。确保网络可达。

### MCP 服务器单独启动时报错

MCP SDK 需要 Python ≥ 3.10。检查当前环境:

```bash
conda run -n scenegraph python --version
```

### 修改 scene_graph.json 后服务未更新

服务在启动时加载 JSON(通过 `SceneGraph(path)`,默认优先读 `room_102344193/output/scene_graph.json`),修改后需重启:

```bash
# Ctrl+C 停止当前服务,然后
./run_chat.sh --build --setup   # 重建 JSON 再启动
# 或
./run_chat.sh                   # 仅重启服务
```
