# 代码精读 ③ —— MCP 接入与真实联调

> **对应版本**：`05-multi-agent-router` v0.6.0
> **覆盖批次**：第 6 批（MCP 层）、第 10 批（真实 LLM 联调）、封装泄漏修复
> **精读范围**：`mcp.py`（243 行）· `mcp_demo/kb_server.py`（208 行）· `llm.py` 的出站转换 · `__init__.py` 门面
> **精读稿 ① 覆盖**：`tools.py` + `tool_loop.py`（第 1 批）
> **精读稿 ② 覆盖**：`retrieval.py` + `biz_tools.py` + `knowledge_gen.py`（第 2/3/4 批）

---

# 第一站：`mcp.py` —— 手写一个 MCP 客户端

## L1：三个方法

```
initialize → tools/list → tools/call
```

**就这三步。** 文件 243 行，去掉注释和统计字段，核心不到 100 行。

| 方法 | 作用 |
| --- | --- |
| `start()` | 起子进程 + 握手（`initialize` → `notifications/initialized`） |
| `list_tools()` | 问 server 有哪些工具（`tools/list`） |
| `call_tool(name, args)` | 调工具（`tools/call`），返回 `(ok, text)` |

## L2：三个设计决定

### ① 传输是「每行一条 JSON-RPC」，不是 Content-Length 头

```python
def _write(self, obj):
    self._proc.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
    self._proc.stdin.flush()
```

**★ 这一点容易搞错**：LSP（语言服务器协议）用 `Content-Length` 头，**MCP 的 stdio 传输用**换行分隔**。**

**★ 为什么这个区别重要**：如果照 LSP 的方式实现，客户端会在读第一行时直接挂掉 —— **而且报错很难定位**（看起来像"server 没响应"）。

### ② `stderr` 单独收，不混进协议

```python
self._proc = subprocess.Popen(
    ...,
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE,     # ★ 单独收
    ...
)
```

**★ 为什么**：MCP server 的任何日志（包括 `print`）如果打到 stdout，会**污染协议流** —— 客户端解析 JSON 会失败。

**★ 这条是**双向的**：server 侧也必须把日志写 stderr。`kb_server.py` 里所有 `print(..., file=sys.stderr)` 就是这个原因。

### ③ 跳过「通知」，只认带 id 的响应

```python
while True:
    msg = self._read()
    if msg.get("id") != rid:
        continue          # ★ 跳过 notification（没有 id）
    if "error" in msg:
        raise MCPError(...)
    return msg.get("result") or {}
```

**★ 原因**：JSON-RPC 里**通知（notification）没有 `id`，不需要响应**。

**★ 如果客户端假设"发一个请求就能读到一个响应"** —— 遇到 server 先发一条通知时会**错位**（把通知当成响应，然后一直等）。

> **★ 一句话：协议层最简单的错误，是**假设消息顺序**。**

## L3：扩展点

| 想加什么 | 改哪里 |
| --- | --- |
| 换传输（HTTP/SSE） | 替换 `_write` / `_read` 两个方法，其余不动 |
| 加 Resources / Prompts | 加 `read_resource()` / `get_prompt()`，和 `call_tool()` 同构 |
| 加超时控制 | 已有 `timeout` 参数，但**只对 `urlopen` 生效**；stdio 的读要自己加 `select` |
| 加并发 | 现在是一条一条发（`_next_id` 递增但不并发）；要并发得加线程 + 响应分发 |

## L4：反方案对比

### 反方案 1：直接用官方 `mcp` SDK

| | 官方 SDK | ★ 手写（本项目选的） |
| --- | --- | --- |
| 代码量 | 少 | 多 ~200 行 |
| ★ **依赖** | ★ **引入一个包**（及其依赖树） | ★ **零依赖**（只用 `subprocess` + `json`） |
| 可调试性 | 黑盒 | ★ **每一步都能打日志** |
| 协议边界 | 抽象掉了 | ★ **必须自己搞清楚** |

**★ 为什么选手写**：这个项目的目的是**讲清 MCP 是什么**，不是"用上 MCP"。**引入 SDK 会让读者看不到协议。**

**★ 但如果目标是快速接生产** —— **用 SDK 更合理**，因为手写要考虑并发、重连、超时。

### 反方案 2：不用 stdio，直接用 HTTP 调 server

**★ 那就不叫 MCP 了** —— MCP 的价值在于**标准接口**（换 server 不用改客户端）。

**★ 自己定一套 HTTP 接口，等于放弃了生态。**

---

# 第二站：`mcp_demo/kb_server.py` —— 最小 MCP Server

## L1：协议三段的服务端视角

| 客户端发 | server 回 |
| --- | --- |
| `initialize` | `{protocolVersion, capabilities: {tools:{}}, serverInfo}` |
| `tools/list` | `{tools: [{name, description, inputSchema}]}` |
| `tools/call` | `{content: [{type:"text", text}], isError: bool}` |

## L2：三个关键取舍

### ① 只实现 `Tools`，不实现 `Resources` / `Prompts`

**★ 而且这个边界要**写进 README**。**

**★ 因为**「支持 MCP」和「支持 MCP 的 Tools 通道」是两件事**。**

> **★ 面试如果被问"你支持 MCP 吗"，正确答法是**「我实现了 Tools 通道」**，不是「我支持 MCP」。**
>
> **★ 前者可验证，后者是夸大。**

**★ 代码里的证据**：`initialize` 返回的 `capabilities` 只有 `{"tools": {}}`（`kb_server.py` L120 附近）。

**★ 这个字段就是**诚实边界**的机器可读版本** —— 客户端一看就知道哪些能力可用。

### ② 错误用 `isError: true` 返回，不是抛异常

```python
required = spec["inputSchema"].get("required", [])
missing = [k for k in required if k not in args]
if missing:
    return _ok(rid, {
        "content": [{"type": "text", "text": f"bad_arguments: {name} 缺少必填参数 {missing}"}],
        "isError": True,
    })
```

**★ 为什么**：如果 server 抛异常 → JSON-RPC 层返回 `error` 对象 → **客户端拿到的是"协议错误"，不是"工具调用失败"**。

**★ 两者对模型的意义完全不同**：

| 返回方式 | 模型看到什么 |
| --- | --- |
| `error` 对象 | 「这个 server 有问题」→ **可能放弃** |
| ★ **`isError: true` + 文本** | ★ **「我的参数错了，补上就行」** |

**★ 所以：**协议级错误**和**业务级错误**必须分开。**

### ③ `tools/list` 的 `description` 要写全四要素

**★ 看 `kb_search` 的描述：**

```
① 回答产品功能/参数/报错前必须先调用；
② 不要用它查客户个人信息；
③ query 用中文自然语言。
```

**★ 这对应**工具描述四要素**：做什么 / 何时用 / **何时不用** / 参数。**

**★ 第三条（"何时不用"）最容易被漏，但它决定了模型**不会滥用工具**。**

## L3：扩展点

| 想加什么 | 改哪里 |
| --- | --- |
| 加工具 | 往 `TOOLS` 字典里加一项（描述 + schema + 函数） |
| 换数据源 | 替换 `_DOCS` / `_ERROR_CODES` |
| 加 Resources | 加 `resources/list` + `resources/read` 两个 handler |
| 换传输 | 现在读 `sys.stdin`；要 HTTP 就把 `main()` 的循环换成 web 框架 |

## L4：反方案

### 反方案：把 server 做成"万能网关"

**★ 有些实现会让一个 MCP server 暴露几十个工具。**

| | 单 server 多工具 | ★ 本项目（2 个工具） |
| --- | --- | --- |
| 覆盖面 | 广 | 窄 |
| ★ **模型选择难度** | ★ **涨（工具越多越容易选错）** | 低 |
| 可测试性 | 差 | ★ 好 |

**★ 关键**：**工具数量增加会让"工具选择"变成新的失败源**（笔记 4.2 讲过）。

---

# 第三站：★ 真实联调抓到的那类 bug

## L1：现象

```
224 个离线测试全过
    ↓
接上真模型（通义千问）
    ↓
第一次跑就 HTTP 500
```

## L2：★★ 核心：两种格式的差异

**★ 内部格式**（`tool_loop` 记录用，方便调试）：

```python
{"role": "assistant", "tool_calls": [
    {"id": "call-1", "name": "kb_search", "arguments": {"query": "E1024"}},   # ← arguments 是 dict
]}
```

**★ wire 格式**（OpenAI 兼容接口要求）：

```json
{"role": "assistant", "tool_calls": [
    {"id": "call-1", "type": "function",
     "function": {"name": "kb_search", "arguments": "{\"query\":\"E1024\"}"}}   ← 字符串，且有 type
]}
```

**★ 差两处**：
1. **缺 `type: "function"`**
2. **`arguments` 应该是 JSON **字符串**，不是 dict**

## L3：为什么 MockLLM 测不出来

```python
class MockToolLLM:
    def chat_with_tools(self, messages, tools, temperature=0.0):
        self.calls.append(...)          # ★ 只是存下来
        return self._replies[idx]        # ★ 返回脚本化的下一条
```

**★ 它**不发 HTTP**。**

**★ 所以 `messages` 里的格式错误**永远不会被发现** —— 因为**没有"接口规范"这一层**。

**★★ 这就是离线测试的**边界**：**

| 测试类型 | 能证明 | 不能证明 |
| --- | --- | --- |
| **离线（MockLLM）** | ★ **逻辑对**（流程、条件分支、边界） | ★ **协议对**（wire 格式、超时、错误码） |
| **真实联调** | ★ **协议对**（+ 真模型能接住流程） | ★ **可复现性**（同输入不同输出） |

**★ 两行是对称的：各自证明对方证明不了的那一半。**

> **★ 离线问的是「流程走对了吗？」**
> **★ 真模型问的是「接口吃得下吗？」**
>
> **★ 前者可以反复跑，后者只能跑一次看运气。**

**★ 所以两者不是替代关系，是**互补关系** —— 这也是为什么修完 bug 后，两类测试**都要保留**。**

## L3 续：修法 —— 出站转换（防腐层）

```python
def _to_wire_messages(messages: list[dict]) -> list[dict]:
    out = []
    for msg in messages:
        calls = msg.get("tool_calls")
        if not calls:
            out.append(msg)
            continue
        wire_calls = []
        for c in calls:
            args = c.get("arguments")
            if not isinstance(args, str):
                args = json.dumps(args or {}, ensure_ascii=False)   # ★ dict → 字符串
            wire_calls.append({
                "id": c.get("id") or "",
                "type": "function",                                  # ★ 补 type
                "function": {"name": c.get("name", ""), "arguments": args},
            })
        out.append({**{k: v for k, v in msg.items() if k != "tool_calls"}, "tool_calls": wire_calls})
    return out
```

**★ 为什么放在 `chat_with_tools()` 里，而不是改 `tool_loop`：**

| 改哪 | 影响 |
| --- | --- |
| **改 `tool_loop`** | 内部的 `all_calls` 统计会丢（它是 dict） |
| ★ **改 `chat_with_tools`** | ★ **只影响出站，内部格式不变** |

**★ 这个模式叫**防腐层（anti-corruption layer）**：**

> **★ 内部用它方便的格式，**边界处**转成协议要求的格式。**

## L4：反方案

### 反方案 1：内部就直接存 wire 格式

**★ 好处**：不需要转换。

**★ 坏处**：
- **统计要 `json.loads` 才能读参数**（每次都解析字符串）
- **测试断言要处理 JSON 字符串**
- **★ 而且内部格式就被协议绑死了** —— 换接口要改所有代码

### 反方案 2：不修，让调用方自己保证格式

**★ 那这个 bug 会**在每次接新模型时复发**。**

**★ 而且**不同的 provider 容忍度不同**：**

| provider | 对格式错误的反应 |
| --- | --- |
| 通义千问 | ★ **HTTP 500**（难定位） |
| 某些 provider | 静默忽略 tool_calls（**更难定位**） |

**★ 所以必须在**客户端这侧**保证格式对。**

---

# 第四站：封装门面（internal-leak）

## L1：问题

**★ `archify code-analysis` 扫出来的：**

> **"`router_agent` has an entry point (`router_agent/__init__.py`), but **13 imports from 2 modules reach 9 of its internal files directly**."**

**★ 也就是说**：`__init__.py` 导出了 60 多个符号，但 `examples/` 和 `mcp_demo/` **大量绕过它直接 import 内部模块**。

## L2：为什么门面会被绕过

**★ 三个原因：**

| 原因 | 说明 |
| --- | --- |
| **① 门面没导出全** | `knowledge_gen` 的 `ALL_CASES` / `ALL_DOCS` / `GEN_CASES` 没导出 |
| **② 开发者知道内部路径** | 自己写的代码，知道 `router_agent.state` 里有什么 |
| **③ 没有检查** | 没有 CI 检查"是否只从包级 import" |

**★ 三个原因里，**第 ① 条是根因** —— 门面不全，大家只能绕。**

## L3：修法

**★ 两步：**

1. **补齐 `__init__.py` 的导出**（`knowledge_gen` 的 4 个符号）
2. **改 `examples/` 和 `mcp_demo/` 的 import**

**★ 结果**：**13 → 0**

**★ 而且 `examples → router_agent` 的耦合权重从 28 降到 5。**

## L4：反方案

### 反方案：不修，因为"examples 用内部模块很正常"

**★ 这是个**有道理的反方观点**：**

| 观点 | 理由 |
| --- | --- |
| **反方** | `examples/` 和 `tests/` 是**内部代码**，用内部模块**天经地义** |
| ★ **正方（我的判断）** | ★ **`examples/` 是**给外部人看的样板** —— 它怎么 import，别人就怎么学** |

**★ 所以我的修法是**分区处理**：**

| 目录 | 修吗 | 理由 |
| --- | :---: | --- |
| **`examples/`** | ✅ **修** | ★ **它是示范，必须示范正确用法** |
| **`tests/`** | ❌ 不修 | 测试要测细节，用内部模块正常 |
| **`mcp_demo/`** | ✅ 修 | 它是独立进程的入口，也该走门面 |

> **★ 一句话：门面只有在**被遵守**的时候才是门面。**

---

# 自测题（按 L1–L4）

## L1 — 能不能读懂

**① MCP 的 stdio 传输用什么分隔消息？和 LSP 有什么不同？**

**② `tools/call` 返回的 `isError: true` 和 JSON-RPC 的 `error` 对象，区别是什么？**

## L2 — 能不能讲清

**③ 为什么 MCP server 的日志必须写 stderr？**

**④ ★★ 为什么 224 个离线测试全过，接真模型第一次就 500？**

## L3 — 能不能改

**⑤ 如果要把 MCP 客户端换成 HTTP 传输，最少改哪里？**

**⑥ ★ 如果要给 MCP server 加 `Resources`，`initialize` 的 `capabilities` 要改什么？然后加哪两个 handler？**

## L4 — 能不能扛追问

**⑦ 有人问：「你为什么不用官方 MCP SDK，要手写？」你怎么答？**

**⑧ ★★ 有人问：「你说支持 MCP，那 Resources 和 Prompts 呢？」你怎么答？**

**⑨ 「防腐层」在这次的修复里具体指什么？如果反过来（内部直接用 wire 格式）会有什么问题？**

---

# 参考答案要点

| 题 | 要点 |
| :---: | --- |
| ① | **每行一条 JSON-RPC**（换行分隔）；LSP 用 `Content-Length` 头。照 LSP 实现会挂，且报错难定位 |
| ② | ★ `isError` 是**业务级失败**（参数错、查不到），模型会尝试修正；`error` 是**协议级失败**，模型会以为 server 坏了 |
| ③ | ★ 因为 stdout 是**协议流**，任何非协议内容都会让客户端 JSON 解析失败 |
| ④ | ★★ **内部格式和 wire 格式差两处**（缺 `type`、`arguments` 该是字符串）。★ **MockLLM 不发 HTTP，所以协议层从未被验证** |
| ⑤ | 替换 `_write` / `_read` 两个方法，上层 `list_tools` / `call_tool` 不动 |
| ⑥ | ★ `capabilities` 加 `resources: {}`；加 `resources/list` 和 `resources/read` 两个 handler |
| ⑦ | ★ 两种答法：**"这个项目目的是讲清协议，引入 SDK 就看不到协议了"**；但**"如果目标是快速上生产，用 SDK 更合理"** |
| ⑧ | ★★ **"我实现的是 Tools 通道，不是完整 MCP"** —— `capabilities` 里只有 `tools`，这是机器可读的边界声明 |
| ⑨ | ★ 内部保持 `arguments` 为 dict（方便统计和断言），**只在出站时**转成字符串；反过来会让内部格式被协议绑死，换接口要改所有地方 |
