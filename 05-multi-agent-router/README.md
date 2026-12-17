# 05 · 智能销售 Agent（Multi-Agent Router · 开源复刻版）

**杭州实习「智能销售 Agent」的开源复刻版**：一个可运行、零依赖的多智能体编排实现 —— 把客户的话判给对阶段的专家 Agent（**售前 / 售中 / 售后**）。

> 这不是又一个「调用 ChatGPT 的 demo」。
> 它想回答一个工程问题：**多智能体系统里，哪些该让模型决策、哪些必须写死？**
>
> 真实项目代码不能开源 → 这里用**虚构的「云客通」销售场景**复刻同一套架构。
> 引擎另带一个虚构的技术支持场景（安装 / 使用 / 故障）作为默认 demo 与测试场景。

```bash
python examples/demo.py          # 离线跑（MockLLM，不需要 API Key）
python tests/test_all.py         # 全套 511 个测试，全部离线
```

---

## ★ 智能销售 Agent 场景（v1.0.0）—— 售前 / 售中 / 售后

**★ 对杭州实习「智能销售 Agent」的公开复刻**：同一套架构（总指挥官路由 → 垂直专家 → RAG → 两级记忆 → 独立校验），
场景换成**虚构的「云客通」智能营销 SaaS**（全部数据虚构，不来自任何真实公司）。

| 路由 | 专家 | 客户的话（例） |
| --- | --- | --- |
| `presale` 售前咨询 | 售前顾问 | 「你们的套餐怎么收费？」「能先试用吗」「和竞品比怎么样」 |
| `insale` 售中推进 | 售中顾问 | 「客户嫌报价太高，能打几折？」「合同签了多久能开通？」「发票怎么开」 |
| `aftersale` 售后支持 | 售后支持 | 「系统登录不上」「怎么导入客户」「到期了怎么续费」 |
| `fallback` 通用兜底 | 通用客服 | 「你好，想了解一下」（信息不足 → 先反问） |

- **知识库：** 24 篇虚构「云客通」销售文档（8 / 8 / 8）—— `router_agent/sales.py`
- **入口：**

```python
from router_agent.sales import SalesOrchestrator, default_sales_kb
orch = SalesOrchestrator(llm, default_sales_kb())
state = orch.handle("你们的套餐怎么收费？", customer="王总")
```

- **前端默认就是销售场景**：`python webapp/server.py --demo` → 「智能销售 Agent」界面（售前=蓝 / 售中=青 / 售后=玫 / 兜底=琥珀）。
- **测试：** `tests/test_sales.py` 32 个（4 类路由 · 24 篇知识库 · 兜底 · 记忆 · 引用变体）。
- **技术支持场景（安装 / 使用 / 故障）仍在**：是引擎默认 demo 与老测试用的场景 —— 两套场景共用同一个引擎
  （`RouterOrchestrator` 新增 `experts / router_system / route_labels` 三个可选参数）。

---

## 架构

![运行时架构](./docs/architecture.png)

> 一次工单从进入到回答：**路由 → 专家（自主调工具/检索）→ 独立校验**。
> 图由 [Archify](https://github.com/tt-a1i/archify) 生成，源文件见 [`docs/architecture.archify.json`](./docs/architecture.archify.json)，
> 每个节点都带**仓库内代码出处**（文件 + 行号），不是手绘示意。

**三个值得注意的地方：**

| 位置 | 为什么这么画 |
| --- | --- |
| **知识库 / MCP Server 在虚线框外** | 一个是持久化存储、一个是独立进程，都不属于「单次请求内的处理链路」 |
| **工具调用循环在专家上方、检索在下方** | 专家有两种能力，走哪条取决于模型自己判断「这次要不要查」 |
| **独立校验节点是红色（security）** | 它和生成分离——生成的人不能给自己打分 |

---

## 它做什么

以引擎默认的**技术支持场景**为例：一张用户工单进来，系统判定它属于哪一类，交给对应的专家 Agent 处理（**前端默认的销售场景**见上一节）：

| 类型 | 专家 | 例子 |
| --- | --- | --- |
| `install` | 安装部署专家 | 「新机器怎么装？要什么环境」 |
| `usage` | 功能使用专家 | 「报表在哪个菜单」 |
| `troubleshoot` | 故障排查专家 | 「报 E1024 进不去」 |
| `fallback` | 通用兜底 | 「你好，有个问题」（信息不足） |

每个专家只拿到**本类**的知识库片段——这是路由相对「单体 Agent 全包」的核心收益。

---

## 编排图

```
load_memory ──► route ──(条件边)──┬─► expert_install ──────┐
                                  ├─► expert_usage ────────┤
                                  ├─► expert_troubleshoot ─┤
                                  └─► expert_fallback ─────┤
                                                           ▼
                                                       verify ──► remember ──► END
```

| 节点 | 职责 | 是否用 LLM |
| --- | --- | --- |
| `load_memory` | 取客户长期档案 + 本会话历史 | ❌ |
| **`route`** | ★ **判定类别 + 置信度** | ✅ **唯一一处模型决策** |
| `expert_*` | 检索 → 生成回答 → 抽引用 | ✅（生成） |
| `verify` | 检查引用/澄清/异常 | ❌（规则校验） |
| `remember` | 写入两级记忆 | ❌ |

---

## ★ 三个核心设计取舍

### ① 只有 `route` 一处让模型做决策

**为什么**：把「判断」交给模型（灵活，能处理没见过的说法），把「流程」写死（可控、可测、可审计）。

纯自主 Agent 不可控，纯规则系统不灵活——**两者之间的这个点才是生产可用的**。

### ② 置信度低于阈值就兜底，不硬分派

```python
CONFIDENCE_THRESHOLD = 0.7
```

**为什么**：分错的代价 > 承认不确定的代价。低置信度时转 `fallback` 并向用户索取补充信息。

### ③ `verify` 是独立节点，不塞进专家里

**为什么**：**生成和检查是两种能力。** 混在一起时，检查会被"我刚才生成的看起来没问题"这种惯性带偏。

`verify` 用**可判定的规则**（不调 LLM，成本为零）拦住三类问题：
- 非兜底场景**没标注引用** → 疑似编造
- 判定信息不足但**没向用户提问** → 等于没处理
- 上游异常 / 空回答

---

## 为什么不用 LangGraph

本项目手写了一个 **约 100 行**的状态图引擎（`router_agent/graph.py`）。

**理由**：LangGraph 的核心就是「节点 = `(state) -> update` 的函数」+「边 = 固定或条件跳转」+「一个带步数上限的循环」。**手写一遍之后，再用任何框架都不会被抽象迷惑。**

对应关系：

| LangGraph | 本项目 |
| --- | --- |
| `StateGraph` | `Graph` |
| `add_node` / `add_edge` | `add_node` / `add_edge` |
| `add_conditional_edges` | `add_conditional` |
| `compile()` | 无需编译 |
| `invoke()` | `run(state, max_steps=20)` |

**步数上限是必需的**：条件边可能成环，没有上限就会挂死（测试里专门覆盖了这条）。

---

## 检索：BM25 为主，混合检索留作扩展

**500 篇知识库（手写 24 + 程序生成 476）上的消融实验，核心 24 条难样本 Recall@3：**

| 策略 | Recall@3 |
| --- | ---: |
| 旧：bigram + IDF | 0.917 |
| **新：BM25（Okapi 实现）** | **0.958** ← 默认 |
| 新：TF-IDF 哈希向量 | 0.750 |
| 新：RRF 融合（BM25 + 向量） | 0.875 |
| ★ 新：默认（BM25 + rerank） | **0.958** |

### ★ 一个诚实的负面结果

**RRF 融合比 BM25 单路更差（0.875 vs 0.958），而且加权也救不回来。**

实测的权重扫描：

| BM25 权 : 向量权 | Recall@3 |
| --- | ---: |
| 1 : 1 | 0.875 |
| 4 : 1 | 0.875 |
| **8 : 1** | **0.875** |
| **1 : 0**（等于纯 BM25） | **0.958** |

**原因**：RRF 的分数是 `w/(rrf_k + rank)`，**只看名次**。只要某篇文档**只被向量召回**，即使把向量权重压到 1/8，它仍然会挤进 top-k。所以问题不是排序权重，是**弱召回路引入了错误候选**。

**★ 结论：混合检索的前提是「两路各自都有独立价值」。**
当一路明显更弱时，用它做**兜底**比做**融合**更合理。本项目默认用 BM25，`hybrid` 模式保留但不开 —— 等换成真正的语义 embedding 再打开。

### 路由先于检索的收益（500 篇库 · 核心 24 条）

| 策略 | n | Recall@3 | ★ 跨类污染率 |
| --- | ---: | ---: | ---: |
| 按类检索（路由已知） | 24 | 0.917 | **0.0%** |
| 全库检索（路由未知） | 24 | 0.917 | **48.4%** |

**库越大，污染越严重**：24 篇时 **43.1%** → 500 篇时 **48.4%**。

### ★ 另一个方法论发现：合成评估集不可靠

| 评估组 | n | Recall@3 |
| --- | ---: | ---: |
| 核心手写（含同义改写） | 24 | **0.958** |
| 程序生成（模板拼装） | 476 | ★ **1.000** |

**程序生成的 query 接近满分 —— 说明这类 query 太容易，不能反映真实难度。**
**评估集的质量决定评估的价值。** 需要人工标注、带同义改写的评估集才可信。

---

## 两级记忆

| 层 | 生命周期 | 用途 |
| --- | --- | --- |
| **会话记忆** | 随会话（`session_id`） | 多轮对话的上下文 |
| **客户档案** | 跨会话（按 `customer`） | 「这个客户上次问过同样的问题」 |

**为什么分开**：塞进同一个容器会导致 —— 要么短期记忆被长期污染，要么长期记忆被会话清空。

持久化留了 `Store` 接口，默认内存实现；接 SQLite/Redis 只需换一个实现。

---

## 怎么跑

```bash
# 基础演示：路由 → 专家 → 校验 → 记忆（离线，无需 API Key）
python examples/demo.py

# ★ 自主性演示：专家决定调 0/1/2 次工具 + 死循环防护
python examples/demo_agent.py

# ★ 工具集演示：读 / 写（幂等）/ 高风险，三种性质的差别
python examples/demo_tools.py

# 检索评估：消融表 + 路由收益
python examples/eval_retrieval.py

# 全部测试（511 个，全离线）
python tests/test_all.py
```

### ★ `demo_tools.py` 演示什么

七段剧本，每段验证一个工程性质：

| 段 | 验证什么 |
| :---: | --- |
| 1 | 读操作随便调，无副作用 |
| 2 | 错误信息必须**模型可读**（给出可用列表，而不是 "failed"） |
| 3 | ★ **同一个 `idempotency_key` 调两次，只创建 1 条工单** |
| 4 | 幂等命中返回**第一次的结果**（同一个工单号） |
| 5 | 缺幂等键 → **注册表在调用前就拦住**（工具根本没执行） |
| 6 | 高风险操作：工单不存在时**直接拒绝**；缺 reason 被拦 |
| 7 | 汇总：7 个工具、工单状态变化 |

实际输出（第 3 段）：
```
第 1 次调用：已创建工单 T1001
第 2 次调用（同 key）：（幂等命中：该请求此前已处理，未重复创建）工单号 T1001
当前工单数 = 1   ← ★ 没有变成 2
第 3 次调用（新 key）：已创建工单 T1002
当前工单数 = 2   ← 这才应该 +1
```

---

## 工具集：读 / 写 / 高风险，三种性质

前两批只有 `kb_search`（读）和 `ask_user`（提问）—— 都是**无副作用**的，试不出工具设计里最要命的问题。
第 3 批把它扩到 **7 个工具**，第一次引入写操作和高风险操作：

| 工具 | 性质 | 关键点 |
| --- | :---: | --- |
| `kb_search` | 读 | 检索知识库 |
| `ask_user` | 读 | 模型主动追问 |
| `get_customer_history` | 读 | 查客户历史工单 |
| `get_error_code` | 读 | 查错误码字典（`enum` 之外用「不在字典中 + 可用列表」兜底） |
| `check_service_status` | 读 | 查服务健康（`service` 用 **enum** 约束 4 个值） |
| **`create_ticket`** | ★ **写** | ★ **必须传 `idempotency_key`，同 key 只创建一条** |
| **`escalate_to_human`** | ★ **高风险** | ★ **不可撤销，必须给具体理由** |

### ★ 幂等是怎么实现的

```python
class IdempotencyStore:
    def run(self, key, fn):
        if key in self._results:
            self.hits += 1
            return self._results[key], True    # 命中：返回第一次的结果，不执行
        self.misses += 1
        result = fn()
        self._results[key] = result
        return result, False
```

**三个必须说清的点**：
1. **键由调用方（Agent）生成**，服务端只负责去重
2. **键必须在重试之间保持不变**，否则去重失效
3. **命中缓存时返回第一次的结果**，不是重新执行

**实测**：同一个 key 调两次 → 只创建 **1** 条工单，第二次返回「幂等命中」并给出**同一个工单号**。

### ★ 高风险操作的三道闸

`escalate_to_human` 做了三层防护：

| 层 | 做法 |
| --- | --- |
| 描述 | 写「★ 高风险操作，不可撤销」+ 「不要一遇到不确定就转人工」 |
| 前置校验 | 工单不存在时**直接拒绝**，并列出当前可用工单号 |
| 返回 | 明确回报「此操作不可撤销」 |

### ★ 工具变多以后的代价

7 个工具意味着**每轮上下文里都有 7 份 description + schema**。
测试里专门断言了 schema 质量：

- 每个工具都有 `description` 与 `parameters`
- ★ **写操作的描述里必须出现「写操作」和「idempotency_key」**
- ★ **高风险工具的「高风险」「不可撤销」两个关键词必须出现**
- ★ **每个工具都写了「不要用它做什么」（反向边界）**
- `enum` 约束（`service` 只有 4 个合法值）

> 工具数一旦超过 20–30 个，就要考虑**分组按需挂载 / 工具检索 / MCP 按需加载**。

---

## 真实 LLM 联调（v0.6.0）

```bash
set DASHSCOPE_API_KEY=sk-...
python examples/demo_real.py
```

离线测试用 `MockLLM` 保证**可复现**；这个 demo 用**真模型**验证「流程能不能接住真实输出」。

### 实测结果（通义千问 `qwen-plus`，2026-12-02）

| 工单 | 期望路由 | 实判 | 工具数 | 校验 | 耗时 |
| --- | --- | --- | ---: | :---: | ---: |
| 报表在哪个菜单下面？ | 功能使用 | 功能使用 ✅ | 1 | ✔ | 6.8s |
| 系统启动报 E1024 进不去，怎么处理？ | 故障排查 | 故障排查 ✅ | 1 | ✔ | 16.8s |
| 新机器要装你们的软件，环境有什么要求？ | 安装部署 | 安装部署 ✅ | 1 | ✔ | 17.2s |

**路由 3/3 ｜ 校验 3/3 ｜ 9 次调用（6 轮带工具）｜ 40.8s ｜ 成本 ≈ ¥0.0006**

### ★★ 接真模型立刻抓到一个离线测试永远抓不到的 bug

**现象**：224 个离线测试全过，接上真模型**第一次跑就 HTTP 500**。

**根因**：`tool_loop` 回填给模型的 `tool_calls` 是**内部格式**，而 OpenAI 兼容接口要求 **wire 格式**：

| | 内部格式 | wire 格式 |
| --- | --- | --- |
| `type` 字段 | 无 | ★ **必须有 `"function"`** |
| `arguments` | ★ **dict** | ★ **JSON 字符串** |

**为什么 MockLLM 测不出**：它**不发 HTTP**，只是把 `messages` 存下来返回脚本回复 —— 格式错了也无人察觉。

**修法**：在 `chat_with_tools()` 出站前做一次转换（`_to_wire_messages`），**内部格式不变**。

> ★ 这就是**防腐层**：内部用它方便的格式（便于调试和统计），边界处转成协议要求的格式。
> ★ 也是「离线测试有边界」的实证 —— 它证明的是**逻辑对**，不是**协议对**。

### 真模型和 Mock 的差别（不只是"更聪明"）

同一条 E1024 工单，真模型的回答里有一句：

> **「该错误不涉及报表功能或导航路径（客户历史中提到的「分析 → 报表中心」与此无关）。」**

**它主动排除了记忆里不相关的历史** —— 这是 MockLLM 演不出来的推理。

---

## 代码分析页（可交互）

**★ 在线查看（点开即可交互）：**

> **[打开代码分析页](https://htmlpreview.github.io/?https://raw.githubusercontent.com/jinhan-hu/ai-agent-projects/main/05-multi-agent-router/docs/analysis/code-analysis.html)**

> （备选：GitHub Pages 版 `https://jinhan-hu.github.io/ai-agent-projects/05-multi-agent-router/docs/analysis/code-analysis.html` —— **需先在仓库 Settings → Pages 开启**）

打开后点顶部的 **「Atlas 3D 模型」** 标签，可以看到按依赖层组织的 3D 星图（拖拽旋转、滚轮缩放、点函数看详情）。

**当前分析结果（v0.8.0 快照 · 37 个 Python 文件 / 7,490 行 — v0.9.0 后为 42 个 / 8,424 行）**：

| 指标 | 值 |
| --- | ---: |
| 参与分析的文件 | 23（排除 6 test + 2 generated） |
| 模块数 | 3（`router_agent` / `examples` / `mcp_demo`） |
| ★ **findings** | ★ **0（error 0 / warning 0 / info 0）** |

**★ 一个真实的过程记录**：这份分析第一次跑出来是 **2 条 finding** ——
`examples/bench.py` 有 5 处绕过包级门面的内部 import、`demo_real.py` 的 `main` 复杂度 33（96 行）。
修完（并入包级 import + 拆成 7 个函数）重跑，才归零。

> ★ 这也是「用工具检查自己」的意义：**修过一次不等于以后不会犯，需要机制持续检查。**

---

## 多用户层：账户隔离 + 知识库共享（v0.8.0）

```bash
python examples/demo_users.py
```

之前 `Memory` 是全局单例 —— 所有"销售"共用一份会话历史。真实场景必须分三层：

| 层 | 内容 | 共享/隔离 |
| --- | --- | :---: |
| **全局层** | 知识库、成功案例库 | **共享** |
| **用户层** | 账户、密码哈希、会话 | **隔离** |
| **会话层** | 对话历史、客户档案 | **隔离** |

### 安全上做的四个选择

| 选择 | 原因 |
| --- | --- |
| **PBKDF2-HMAC-SHA256 + 每人独立随机盐，10 万次迭代** | 绝不明文存；够慢挡离线爆破 |
| **会话 token 用 `secrets.token_hex`** | `uuid4` 不是密码学级 |
| ★ **登录失败不区分「用户不存在」和「密码错」** | ★ 防**用户枚举攻击** |
| ★★ **禁用账户时同步作废其全部会话** | ★★ 否则等于没禁 |

**还有一条细节**：用户不存在时也走一遍哈希计算 —— 避免**响应时间**泄露用户是否存在。

### ⚠ 一个必须说清的边界

`PerUserStore` **本身不验证权限** —— 它只是 key-value。传别人的 `user_id` 是能读到的。

**所以隔离的真正保证是：服务端必须先 `verify(token)` → 拿到 `user_id`，而不是信客户端传来的 `user_id`。**

这个区分在 05 里体现为：`UserStore.verify()` 是唯一的"从凭证到身份"的入口。

### 实测（`demo_users.py`）

| 场景 | 结果 |
| --- | --- |
| 张、李各自注册登录 | ✅ token 不同，`u-0001` / `u-0002` |
| 会话数据隔离 | ✅ 张看到"华东制造"，李看到"连锁零售" |
| 案例入库（共享） | ✅ 两人都进同一个库，**每条带 `user_id` 可追溯** |
| 李能搜到张写的案例 | ✅ 因为库共享 |
| 禁用李 | ★ 他的 token **立即失效**，且无法再登录；张不受影响 |

### 测试

26 个新测试（`tests/test_users.py`），其中最关键的三条是**安全断言**：

```
test_password_never_stored_plaintext     明文密码不出现在任何字段
test_login_unknown_user_same_message     两种失败的错误信息必须一致
test_deactivate_invalidates_sessions     禁用后旧会话必须失效
```

---

## 多用户平台前端（v0.9.0 → v1.0.0：智能销售版）

**★ 把「多用户层」变成一个能用的产品。** 零依赖 Web 服务（标准库 `http.server`）+ 原生 HTML/CSS/JS ——
不装 Flask / FastAPI，clone 下来就能跑：

```bash
python webapp/server.py --demo               # 离线 RuleLLM + 演示账号 demo / demo1234
python webapp/server.py --real --demo         # 真模型：通义千问（需 DASHSCOPE_API_KEY）
# 打开 http://127.0.0.1:8123/   （?autologin=1 直接进 demo 账号；&view=cases 看案例库）
```

**三个页面：**

| 页面 | 内容 |
| --- | --- |
| **登录 / 注册** | 用户名 + 密码 → HttpOnly cookie 会话；密码框 **👁 显示/隐藏**；注册需 **确认密码**（两次一致才提交）；演示账号 `demo` / `demo1234` |
| **销售工作台** | 左：我的对话（按用户隔离）· 中：客户的话 + **路由徽章（售前/售中/售后）+ 置信度 + 回答**（轻量 Markdown + 引用胶囊）· 右：链路解读（校验 / 5 步轨迹 / 引用 / 工具调用） |
| **共享案例库** | 所有用户共用：案例卡片（场景 / 问题 / 解法 / 结果 · 作者 · 权重）；提交触发**四道闸**（首次提交弹「提交前确认」） |

**API（JSON；除 `/api/meta` 外都要登录）：**

| Method | Path | 做什么 |
| --- | --- | --- |
| POST | `/api/auth/register` · `/api/auth/login` · `/api/auth/logout` | 账户（PBKDF2 / HttpOnly cookie） |
| GET | `/api/me` · `/api/tickets` · `/api/tickets/<id>` | 当前用户 / 我的工单 / 工单详情（越权 → 404） |
| POST | `/api/ask` | 跑一轮 路由 → 专家 → 校验 → 记忆 → 返回 route / confidence / answer / citations / verified / trace |
| GET · POST | `/api/cases` | 共享案例库：列表 / 提交（`should_warn` → 带 `confirmed` 再交一次） |
| GET | `/api/stats` · `/api/meta` | 概览 / 路由表 + 示例工单 |

**★ 隔离与安全（测试有断言）：**
- 每个用户一个 `Memory` → 工单 / 会话历史 / 客户档案按 `user_id` 隔离；**B 直接取 A 的工单 → 404**
- 共享：知识库 + `CaseStore`；案例带 `user_id` / author
- 密码 PBKDF2（不回传、不落明文）；cookie `HttpOnly; SameSite=Lax`；静态文件路径穿越被拒
- 未登录 `/api/me` → 401；退出后 cookie 失效

**★ 离线也能看：** `webapp/rule_llm.py` 是关键词路由 + 资料摘录的 RuleLLM —— 没配 API Key 也能跑通全流程。
**★ 真模型：** `--real` → `qwen-plus`（实测 3/3 路由 95% · verified：售前 2 引用 / 售中 1 / 售后 2）。

**★ 界面（v1.1「白昼霓虹」+ Impeccable 精修）：** 亮色赛博朋克 —— 浅色高调底 + 霓虹青 / 电光蓝 / 品红；**Space Grotesk** 自托管 display 字体（`static/fonts/` 41KB）；**Bento 六格结果区**（路由 / 置信度 / 校验 / 轨迹 / 引用 / 工具）；回答反馈 **👍/👎**（`POST /api/feedback`）；`::selection` · `:focus-visible` · 对比度修正。
**★ 设计工具：** 这一轮用 [Impeccable](https://github.com/pbakaus/impeccable)（skill）的 craft-floor + [ui-ux-pro-max](https://github.com/ChenYiming-aaa/dsh-ui-ux-pro-max)（DSH 插件：`design_recommend` / `design_review` / `design_search`）做的精修。
**★ 防呆（v1.1）：** 工具模式下模型**一次 kb_search 都不调**（容易编来源）→ 自动回退固定检索模式（`tool_stats.fallback_reason`）。

![多用户平台前端](docs/webui/home.png)

<sub>登录页 → `docs/webui/login.png` · 注册页 → `docs/webui/register.png` · 案例库 → `docs/webui/cases.png` · 公司档案 → `docs/webui/company.png` · 会话线程 → `docs/webui/thread.png` · Bento 展开 → `docs/webui/bento_detail.png` · 工商补全 → `docs/webui/enrich.png`</sub>

---

## 客户公司查询：多源联网搜索 → 抓页 → LLM 抽取（v1.5.0）

**场景：** 销售在「客户公司」输入框里填**任意公司名**（耐克 / 宁德时代 / …）→ Agent 去**网上搜**公开资料 → 抓公开页面 → LLM 抽成结构化「公司档案」→ **后面的对话围绕这份档案展开**（性质 / 规模 / 地址 / 成立 / 注册资本 / 法定代表人）。

**★ 不是固定名单、不是本地知识库 RAG** —— 数据不在本地库里，是**当场去网上查**的：

```
公司名 → 今日头条搜索（主）→ 不足 3 条再 360 搜索（带 cookie）→ 再 DuckDuckGo HTML
       → 同时查 百度百科开放卡片（结构化：创立时间 / 总部 / 年营业额 / CEO…）+ 中文维基摘要
       → 抓可访问的公开页面（官网 / m.baike.com / MBA智库 / 360百科…；403/419 反爬站自动跳过）
       → 「搜索摘要 + 百科卡片 + 页面摘录」→ LLM 抽成公司档案 JSON（带 sources）
       → ticket.company → 前端「客户公司档案」卡（含参考链接）
```

- `router_agent/company_web.py`：`WebCompanyResearcher`（多源搜索 / 抓页 / 抽取 / 缓存）
- 搜索源：**今日头条搜索**（主，解析 `ala-data` JSON）→ **360 搜索**（备援，带 cookie）→ **DuckDuckGo HTML**（兜底）
- 事实补充：**百度百科开放卡片**（`BaikeLemmaCardApi`，免验证码：总部 / 成立 / 营收 / CEO…）+ **中文维基摘要**
- 页面抓取：跳过 百度百科页面 / 企查查 / 天眼查 / 爱企查 等反爬站（只给摘要）；官网 / m.baike.com / MBA智库 / 360百科 等可抓
- LLM 抽取（qwen-plus）：`found / name / short_name / industry / company_type / city / address / founded / employees_label / reg_capital / legal_rep / status / website / tags / summary / sources`
- 只读公开页、低频、不绕过验证码 / 登录
- ★ **失败不缓存**（v1.5.0）：`None` 不入缓存，下次重查能成功；只缓存查到的档案
- 查不到时如实给 `company_note`：**「已联网搜索，但没找到「xx」的公司信息」**

**★ 为什么不用百度搜索（实测 2026-12-17）：**
- 百度网页搜索：普通 / 带 cookie（先访问百度首页）/ 移动端 UA / 完整浏览器头 → 全部跳 `百度安全验证`（wappass captcha）
- 连 **headless Chrome 真浏览器** 也被拦（返回 11.9KB 验证页，无结果）→ 从这台机器（海外 IP）走不通
- 但 **百度百科开放 API** 不用验证码 → 已接入（`BaikeLemmaCardApi`）：阿迪达斯 → 中文名 / 外文名 / 所属行业 / 创立时间 1949-8-18 / 创始人 / 总部 / 年营业额 236.83 亿欧（2024）/ CEO / 总市值…
- **360 搜索**带 cookie 能过（200，14 条结果）→ 已作为第二搜索源；维基百科 API 合规 UA 能过 → 已接入摘要
- ★ **「阿迪达斯查不到」的根因**：上一次失败被 `_cache` 记住（`None` 永久缓存）→ 之后重试永远 None。v1.5.0：失败不缓存 + 多源备援（360 / 百科 / 维基）

**★ 实测（qwen-plus，2026-12-17）：**

| 输入 | 结果 |
| --- | --- |
| 公司 **「耐克」** + 「我们想了解一下你们的套餐」 | **34.4s** 全链路；搜到 8 条 + 公司卡 246 字 + 抓 2 页 → **耐克公司 · 体育用品 · 外资 · 1962 · 美国俄勒冈州比弗顿市 · 鲍尔曼大道一号 · 4 标签 · 3 条 source**；回答结合耐克「全球化 / 多渠道零售」匹配套餐；verified |
| 公司 **「阿迪达斯」** + 「我们公司想了解一下你们的套餐」 | **36.4s** 全链路 → **阿迪达斯股份公司 · 运动用品 · 1949-08-18 · 59,000多名 · 黑措根奥拉赫 · 法人 阿道夫·阿迪·达斯勒 · 4 标签 · 3 条 source**；回答结合「德国注册 / 超 5.9 万员工 / GDPR」给混合部署方案；verified |

> 页面样子见 `docs/webui/company.png`（阿迪达斯 · 联网查到的档案卡 + 参考链接）。

**★ 另一条路：`company_lookup` 工具** —— 挂给 3 个销售专家（`ExpertBase.extra_tools`）；对话里提到公司名时，模型也可自己调 `company_lookup(query)`（同一个 `WebCompanyResearcher`，走缓存）。

**★ 离线 / 测试用：** `--mock-company` 可切回 v1.3.0 的本地 `MockCompanyProvider`（10 家中国公司档案）—— 仅用于离线测试与兜底，**不是默认路径**。`tests/test_company.py`（27）+ `tests/test_company_web.py`（33，离线合成数据：头条 / 360 解析、prompt、抽取、缓存、失败不缓存、fallback）覆盖。

**API：** `POST /api/ask` 加 `company` → `ticket.company`（档案 dict，含 `sources`）/ `ticket.company_note`；`GET /api/companies` 在联网模式下返回空（没有固定名单）。

---

## 会话线程：多轮对话往上滚都能看到（v1.6.0）

**问题：** 第二轮提问后，第一轮的「公司档案 + Bento + 回答」被整块替换 → 往上滚看不到。

**改法：**
- 后端：`GET /api/sessions/<session_id>` → 同一会话的全部轮次（旧 → 新；`Platform.session_tickets`）
- **数据模型：`ticket_id` 每轮唯一（`t-xxxxxxxx`），`session_id` 多轮共享**
  - 原来 `ticket_id == session_id` → 第二轮会覆盖 `_by_id`、feedback 串味、多轮根本区分不了
  - 记忆/历史 key 改用 `ticket.session_id or ticket_id`；`created_at` 精确到毫秒
- 前端：`state.thread` + `renderHistory()` —— 当前轮之前的轮次渲染成**紧凑历史卡**（第 N 轮 / 时间 / 路由 / 校验 / 引用 / 工具 / 问题 / 回答 / 引用 chips）；**最新一轮保持完整 Bento + 公司档案卡**
- 侧栏按 `session_id` 去重（一个会话一条）；`selectTicket` / `submitAsk` 后拉 `/api/sessions/<sid>`

**实测（qwen-plus · 泡泡玛特 · 王女士）：**
- 第 1 轮「想了解一下你们这边的套餐」→ 售前 95% · 36.8s
- 第 2 轮「报价太高能不能调整」→ 售中 95% · 27.0s
- 同 session、不同 ticket_id；页面同屏 = 第 1 轮历史卡（含公司/路由/校验/引用）+ 第 2 轮完整结果 → 往上滚可见

**测试：** `test_web` +7 → 56（同 session 2 轮、旧→新、ticket_id 不同、B 看不到 A 的会话）→ **423 / 423**（v1.7.0 后总数 432）。

---

## Bento 三格可展开明细（v1.7.0）

**需求：** 「执行轨迹 / 引用来源 / 工具调用」三格现在只有数字（5 步 · 2 条 · 1 次）→ 想点开看明细，再点收起。

**做法：**
- 三格变成按钮（`role=button` · `tabindex=0` · `aria-expanded` · hover / 焦点环）；右上角提示 **「明细 ▾」→「收起 ▴」**
- 点开 → Bento 下方展开 `#t-bento-detail` 面板（`is-open` 蓝框高亮）；**再点同一个格子 → 收起**；点另一格 → 切换；面板里「收起 ✕」也能关；键盘 Enter / Space 也行
- 明细内容：
  - **执行轨迹** → 5 步（① 读取记忆 0 ms · ② 路由决策 1958 ms · ③ 售中专家 16844 ms · ④ 独立校验 0 ms · ⑤ 写入记忆 0 ms）+ 合计 18.8 s
  - **引用来源** → 编号列表（交付手册 §3 · 销售政策 §2.1）+ 校验说明
  - **工具调用** → 每次调用：**工具名** + **参数 JSON** + **✓成功 / ✗失败** + error + 轮数 / stop_reason
- **数据**：`LoopResult.stats()` 新增 `calls: [{name, arguments, ok, error}]`（原来只有计数 → 看不到「调了什么工具、传了什么参数」）；固定模式 `calls: []`
- **顺手修（实测 turn2 时发现）**：模型正文写了「根据销售政策 §2.1」但没用 `[来源: …]` → 引用抽 0 条被判「可能编造」
  → `_extract_citations` 现在支持 `【来源：…】` / `（来源：…）` / 裸「来源：…」/ 命中知识库 `doc.source` 的**章节式引用**（「销售政策 §2.1」）
  → 实测 turn2 citations = `['交付手册 §3', '销售政策 §2.1']` → **verified ✓**（之前同问题一次 True 一次 False，属模型写法漂移）

**CDP 验收（点 → 展开 → 再点 → 收起）：** `before hidden=true` → click `#tile-tools` → `hidden=false` · `aria-expanded=true` · 「收起 ▴」· `is-open` → 再点 → `hidden=true` · `aria=false` · 「明细 ▾」。

**测试：** `test_sales` +7 → 32（引用抽取变体）· `test_company` +2 → 29（tool_stats.calls 明细）→ **432 / 432**。

---

## 工商 API 补全：enrich 适配器（v1.8.0）

**为什么：** 联网抽出的档案里 **注册资本 / 法定代表人 / 统一社会信用代码** 经常空（耐克 → —；阿迪达斯 → 法人有、注册资本空）。
这些字段是**工商登记**的权威数据 → 接持牌工商 API 补。选型报告 → `_work/uk-internship/05-工商API选型-20261217.md`

**选型（2026-12-17 调研，价格为公开页面所见）**

| 渠道 | 价格 | 门槛 | 鉴权 | 结论 |
| --- | --- | --- | --- | --- |
| **阿里云市场 · 企业工商信息查询标准版** | **¥5/100 次 · ¥50/1000 次** | 阿里云实名（个人可购） | `Authorization: APPCODE xxx` | ★ 主选 |
| 天眼查开放平台 baseinfoV2 | ¥0.15–0.20/次 | 注册 + 企业认证 | `Authorization: token` | 备选（字段最全） |
| 企查查 企业工商信息 410 | ¥0.20/次（前 20 次免费试用） | 企业实名 | AppKey 签名 | 备选 |
| 国家企业信用信息公示系统 | 免费 | 无 API（验证码） | — | ❌ 不爬 |

**实现：`router_agent/company_registry.py`**
- `RegistryRecord`：name / credit_code / legal_rep / reg_capital / founded / address / company_type / status / industry / employees / source
- `MockRegistryProvider`：13 家公开工商数据摘录（没 key 时的演示）；**别名只给无歧义的**（「耐克」这个品牌简称不会瞎配到「耐克体育（中国）有限公司」）
- `HttpRegistryProvider`：配置驱动 —— 阿里云市场 APPCODE / 天眼查 token 共用
- `parse_registry_payload()`：天眼查 / 阿里云 / 中文字段别名 + `data` / `result` 信封解包 + 时间戳→日期
- `enrich_company()`：**工商权威字段覆盖**（法人 / 注册资本 / 信用代码 / 成立 / 地址 / 类型 / 状态）；保留 LLM 的 industry / summary / tags；标 `enriched_by`
- `build_registry_from_env()`：`ALIYUN_REGISTRY_APPCODE`(+URL) → aliyun；`TIANYANCHA_TOKEN` → tianyancha；都没 → mock；`REGISTRY_PROVIDER=off` → 关
- 查询顺序：LLM 抽出的**公司全称** → 用户输入；搜索全空时也可用工商数据兜底
- 没有 key / 请求失败 → 静默跳过，不影响主流程（enrich 是加分项）

**界面**：公司卡副标题加「统一社会信用代码 …」；来源行加「工商补全：…」

**实测（mock · 泡泡玛特）**：注册资本 `20000 万元人民币（2 亿元）` · 信用代码 `911101055636846881` · 地址 北京市朝阳区望京东园四区13号楼… · 状态 存续

**测试**：`tests/test_company_registry.py` **51** 个（解析 / Mock / enrich 合并 / 鉴权 / env 选择 / 集成 / 异常不崩）→ **483 / 483**（v1.9.0 后总数 511）

---

## company_lookup 的 MCP 化（v1.9.0）

**为什么：** 一个 demo 级产品，不只要「本地函数工具」，还要展示**工具接入层的工程化** —— 把公司查询做成 **独立 MCP Server**（stdio JSON-RPC），可复用 / 可封装 / 可被别的 Agent 直接挂载。

**架构（两条路都走同一个 MCP server）：**

```
                  ┌───────── mcp_demo/company_server.py（独立进程 · stdio JSON-RPC）─────────┐
  LLM 的 tool_call →│  company_lookup(query)  → 文本「客户公司档案」   ← 给模型读              │
  前端「客户公司」 →│  company_profile(query) → JSON 档案 dict       ← 给平台预填 / 前端公司卡   │
                  │  内部 = WebCompanyResearcher(+registry enrich) → 头条/360 → 百科/维基 → 抓页 → LLM 抽取 │
                  └────────────────────────────────────────────────────────────────────────┘
       MCPClient（router_agent/mcp.py）↔ subprocess stdin/stdout
         ├─ mcp_tool_specs(client, only=["company_lookup"]) → ToolSpec → 3 个销售专家的 extra_tools
         └─ MCPCompanyProvider(client).lookup(name) → call_tool("company_profile") → dict
```

- `mcp_demo/company_server.py`：MCP Server（只实现 Tools 原语：`initialize` / `tools/list` / `tools/call`），暴露 `company_lookup`（文本，给 LLM）+ `company_profile`（JSON，给平台预填）；首次 tools/call 懒加载 researcher
- `router_agent/company_mcp.py`：`MCPCompanyProvider`（Platform 的预查询走 MCP）
- `router_agent/mcp.py`：新增 `mcp_tool_specs()`；`MCPClient` 加线程锁（多线程共享 stdio 客户端 → 请求串行）；子进程 env 强制 UTF-8
- `SalesOrchestrator(company_tools=...)` / `Platform(company_tools=...)`：传入 MCP 来的 ToolSpec 就用它，否则退回本地 `make_company_lookup_tool`
- `server.main`：默认 MCP 模式（起 company_server.py 子进程）；起不来 → 退回本地工具；`--no-mcp` 可强制本地；退出时 close 子进程
- 启动日志：`公司查询: MCP server（stdio JSON-RPC）→ company_lookup（模型工具）/ company_profile（平台预填）`

**实测（qwen-plus · v1.9.0）：**
- ① 公司栏填「泡泡玛特」→ 平台走 **MCP company_profile** → 档案带 注册资本 2 亿 / 信用代码 911101055636846881 / 王宁 / 存续（37.8s · verified）
- ② 公司栏留空、正文说「我们是宁德时代」→ 模型自己经 **MCP 调 `company_lookup`**（`tool_stats.calls[0].name == "company_lookup"`）+ `kb_search` → 回答引用「员工规模超 11.6 万人」（30.3s · verified）

**踩的坑：** Windows 管道默认 GBK → 子进程回 `tools/list`（含中文 description）时 UnicodeEncodeError 崩掉 → 父进程读到 EOF 后卡在 `stderr.read()`。
修法：`MCPClient.start()` 给子进程 env 加 `PYTHONIOENCODING=utf-8` / `PYTHONUTF8=1` + server `reconfigure` stdin/stdout。

**测试**：`tests/test_company_mcp.py` **28** 个（起 fake MCP server：握手 / tools/list / company_lookup 文本 / company_profile JSON / 缺参·未知工具 isError / mcp_tool_specs → SalesOrchestrator 真调 / MCPCompanyProvider / 12 线程并发不串响应）→ **511 / 511**

---

## 并发：15 个员工同时用（v1.2.0）

**★ 改了一处锁：** 原来 `Platform.ask` 把整个 `orch.handle()`（含 2–14s 的 LLM 调用）包在**全局锁**里 → 15 人会被串行排队（按实测 Σ延迟 195s 估算，最后一人要等 ≈ 3 分钟）。
**现在改成「每用户一把锁」**（同一用户的请求串行 — 保护他的 Memory；不同用户并行）+ HTTP server `request_queue_size` **5 → 64**。

**★ 实测（15 个员工同时：注册 → 提问 → 取列表 → 详情 → 反馈）：**

| 场景 | 用户 | 成功 | 校验通过 | 延迟 p50 / max | 墙钟 | 并发度 |
| --- | ---: | ---: | ---: | --- | ---: | ---: |
| **真模型 qwen-plus** | 15 | **15/15** | 15/15 | 13.7s / 15.8s | **16.3s** | **12.0** |
| 离线 RuleLLM（服务器本身） | 15 | 15/15 | 15/15 | 0.01s / 0.01s | 0.4s | — |
| 离线 RuleLLM（扩压） | 30 | 30/30 | 30/30 | 0.01s / 0.03s | 0.7s | — |

- **多用户隔离 OK**：并发下每人仍只看到自己的 1 张工单。
- **并发度 = Σ延迟 / 墙钟**：≈1 = 串行排队，≈15 = 全并行；实测 12.0。
- 一轮真模型并发 15 人：**Σ延迟 194.9s → 墙钟 16.3s**（改前串行要 ≈195s）。

**★ 怎么复现：**

```bash
python webapp/server.py --real --demo                  # 或 --port 8124（离线 RuleLLM）
python webapp/bench_concurrency.py --users 15           # 15 员工同时：注册→提问→列表→反馈
python tests/test_concurrency.py                        # 离线 8 条（慢 LLM 0.3s×15 → 墙钟 ~1.0s；串行会 ~9s）
```

**★ 结论：15 个员工同时用 → 满足。** 服务器本身（离线）15/15、30/30 都在 1 秒内；真模型下的瓶颈只剩 LLM 延迟（并发度 12 / 15）。

---

## 成功案例入库：四道闸（v0.7.0）

```bash
python examples/demo_cases.py
```

销售谈成的案例会进**共享知识库** —— 一个人写假的，会污染所有人的检索结果。

**★ 但不搞人工事前审批**（成本高、把用户当贼、阻碍分享）。改用「**信任用户 + 事后追责**」：

| # | 闸 | 时机 | 谁执行 |
| :---: | --- | :---: | :---: |
| ① | **结构校验 + 去重**（相似度 ≥ 0.72 合并） | 入库时 | 代码 |
| ② | **可追溯**（`user_id` / `session_id` / `created_at`） | 入库时 | 代码 |
| ③ | **使用反馈降权**（从没被命中 / 追问率过高 → 降权） | 运行中 | 代码 |
| ④ | ★ **提交前警告** | 动作前 | 用户 |

**★ 四道里三道是代码，只有第 ④ 道需要用户看一眼。**

### ★★ 第 ④ 道闸的关键：措辞要用「利益语言」

| 写法 | 用户想到什么 | 判断 |
| --- | --- | :---: |
| 「污染知识库、降低决策精度」 | 「关我什么事」 | ❌ 技术语言，无感 |
| ★ 「会混进**你下次**的搜索结果，你会照着一条错的方案去谈客户」 | 「那确实不能乱写」 | ✅ **利益语言，有感** |

**而且不每次弹**（会警告疲劳）。只在四个疑点触发：首次提交 / 描述 < 50 字 / 内容为空 / 当天 ≥ 5 条。

### 降权规则（全自动，不靠人审）

| 规则 | 权重 |
| --- | ---: |
| 创建 ≥ 30 天且 `hit_count == 0`（从没帮上忙） | × 0.4 |
| `followup_count / hit_count ≥ 0.5`（命中了但没解决问题） | × 0.6 |

### 实测（`demo_cases.py`）

| 场景 | 结果 |
| --- | --- |
| 首次提交 | ⚠ **弹警告，不写入**（仓库 0 条） |
| 确认后 | ✅ 入库，可追溯 `u-zhang / sess-001 / 2026-12-05T01:20:10Z` |
| 缺 `solution` | ❌ 拒绝 |
| 另一人提交相似案例 | ✅ **合并（100%），仓库仍是 1 条** |
| 命中 4 次但 3 次追问 | ★ **权重 → 0.6**，检索排名被拉低 |

### ⚠ 已知风险（诚实记录）

**公地悲剧**：单条假案例对个人几乎无感，累积才拉低整体检索质量。
缓解靠 ②③（可追溯 + 自动降权），**不靠事前审批**。

---

## 性能基准

```bash
python examples/bench.py
```

全部离线（`MockLLM` / `MockToolLLM`），所以测的是**框架开销**，不含模型延迟。
报 **P50 / P95**，不报平均值 —— 平均值会掩盖长尾。

### 实测（500 篇文档 · Python 3.12 · 预热 20 次）

| 场景 | n | P50 | P95 | P95/P50 |
| --- | ---: | ---: | ---: | ---: |
| **BM25 单路**（默认模式） | 240 | **0.31ms** | 0.54ms | 1.76 |
| **向量单路** | 240 | 0.22ms | 0.38ms | 1.73 |
| **混合 + rerank** | 240 | 0.98ms | 1.53ms | 1.56 |
| **工具循环 1 轮** | 100 | 0.01ms | 0.02ms | 1.21 |
| **工具循环 4 轮** | 100 | 0.05ms | 0.12ms | 2.53 |
| **完整工单（离线）** | 50 | 0.04ms | 0.25ms | 6.22 |
| **BM25 索引构建** | 5 | 35.55ms | 38.05ms | — |
| **向量索引构建** | 5 | 173.52ms | 179.28ms | — |

### ★★ 最值得带走的一条结论

把这张表和真实联调的实测放在一起看：

| 组件 | 耗时 | 量级 |
| --- | ---: | :---: |
| **检索（BM25）** | **0.31ms** | 微秒–毫秒 |
| **工具循环框架开销** | **0.05ms/4 轮** | 微秒 |
| ★ **真实模型调用** | ★ **6–17 秒** | ★ **秒** |

**★ 差了 **3 个数量级**（10⁴ 倍）。**

> **★ 所以优化优先级很明确：减少模型轮数 >> 优化检索。**
> **★ 「把检索优化 50%」省 0.15ms；「少一轮工具调用」省 8 秒。**

### 基准里的两个坑（都是自己踩的）

| 坑 | 现象 | 根因 |
| --- | --- | :---: |
| **① 构造参数传错** | BM25 测出 **0.00ms** | `BM25(DOCS)` 把 DOCS 赋给了 `k1`，`__post_init__` 又重置 `docs=[]` → **测的是空索引** |
| **② MockLLM 有状态** | 端到端全走 fallback | `self.calls` 累积，预热后永远返回最后一条回复 → 路由 JSON 解析失败 |

**★ 教训：基准测试本身也会撒谎 —— 必须先验证"测的是真东西"。**

---

## MCP 接入：零依赖手写，验证「上层零改动」

```bash
python examples/demo_mcp.py
```

### 最小闭环只有三段

| 阶段 | 请求 | 响应 |
| --- | --- | --- |
| 握手 | `initialize` | `{protocolVersion, capabilities, serverInfo}` |
| 列工具 | `tools/list` | `{tools:[{name, description, inputSchema}]}` |
| 调工具 | `tools/call` | `{content:[{type:"text", text}], isError}` |

**传输：stdio，每行一条 JSON-RPC 2.0**（不是 Content-Length 头）。
**零依赖**：只用 `subprocess` + `json`，没有引入 `mcp` SDK。

### ★ 这批要验证的那句话

README 一直写着「接入 MCP 只改 `ToolRegistry` 的两个方法」。**现在有代码证明了**：

```python
# 数据来自 tools/list，执行走 tools/call
names = register_mcp_tools(registry, client)
```

`tests/test_mcp.py` 里有一组断言直接对比：

| 断言 | 结果 |
| --- | --- |
| 轮数一致 | ✅ |
| 调用序列一致 | ✅ |
| 停止原因一致 | ✅ |
| `used_tools` 一致 | ✅ |
| **答案一致**（由模型脚本决定，与工具来源无关） | ✅ |
| ★ **两边工具返回内容确实不同**（一个含"本地"，一个不含） | ✅ |

**★ 上层的 `tool_loop` / `experts` 一行都不用改 —— 这是实测的，不是声明的。**

### ⚠️ 诚实的边界

**本项目只实现 `Tools` 原语。`Resources` / `Prompts` 没有消费接口。**

所以正确的说法是「**实现了 MCP 的 Tools 通道**」，不是「完整支持 MCP」。
（这也是为什么 demo 会打印 `capabilities: {'tools': {}}` —— 让边界可见。）

---

## 关于「和实习项目的关系」

作者 2026 年在杭州某 AI 公司实习时，做的是**真实业务的多智能体销售系统**（LangGraph 编排 + 指挥官路由 + 三个专家 + RAG + 两级记忆）。

**公司代码不能开源**，所以这里把同一套架构**重新实现了一遍**，并给两份虚构场景：

- **智能销售场景（v1.0.0 · 前端默认）** —— 售前 / 售中 / 售后 → 直接对应实习项目（`router_agent/sales.py`）
- **技术支持场景（引擎默认 demo / 测试）** —— 安装 / 使用 / 故障

两者的对应：

| 实习项目（不可开源） | 本项目（可开源） |
| --- | --- |
| 售前 / 售中 / 售后路由 | ★ **售前 / 售中 / 售后**（`router_agent/sales.py`）· 或 安装 / 使用 / 故障 |
| 销售领域知识库 | 虚构「云客通」销售文档（24 篇）· 或 虚构产品文档 |
| 置信度阈值 + 兜底 | 相同机制 |
| LangGraph | 手写状态图（为了讲清本质） |

---

## 文件结构

```
05-multi-agent-router/
├── router_agent/
│   ├── state.py          # 状态与数据结构（dataclass，字段拼错会报错）
│   ├── graph.py          # 手写状态图引擎（节点/固定边/条件边/步数上限）
│   ├── llm.py            # LLM 接口 + MockLLM + MockToolLLM + OpenAI 兼容客户端
│   ├── tools.py          # 工具层：ToolSpec / ToolRegistry / kb_search / ask_user
│   ├── tool_loop.py      # ReAct 工具调用循环（三出口 + 重复检测）
│   ├── retrieval.py      # BM25 + 向量 + RRF + Rerank（消融可切换）
│   ├── knowledge.py      # bigram + IDF 检索（旧基线，保留用于对照）
│   ├── knowledge_data.py # 手写 24 篇核心文档 + 24 条标注
│   ├── knowledge_gen.py  # 生成 476 篇长尾文档 + 476 条标注
│   ├── router.py         # 路由节点（唯一用模型做决策的地方）
│   ├── experts.py        # 四个专家 Agent（工具模式 + 固定模式回退）
│   ├── memory.py         # 两级记忆
│   ├── eval.py           # 检索评估：Recall@k / MRR / 跨类污染率
│   ├── sales.py          # ★ v1.0.0 智能销售场景（售前/售中/售后 + 24 篇知识库）
│   ├── company.py        # ★ v1.3.0 客户公司查询工具 + Mock 10 家（离线测试 / --mock-company）
│   ├── company_web.py    # ★ v1.4.0→v1.5.0 联网查公司：头条+360 搜索 → 百度百科卡/维基 → 抓页 → LLM 抽取
│   ├── company_registry.py # ★ v1.8.0 工商 API 补全：RegistryProvider（阿里云市场 / 天眼查 / Mock）+ enrich_company
│   ├── company_mcp.py    # ★ v1.9.0 MCP 版 CompanyProvider（Platform 预查询 → MCP company_profile）
│   └── orchestrator.py   # 组装图 + 校验（experts / router_system / route_labels 可传）
├── webapp/               # ★ v0.9.0 多用户平台前端（零依赖）
│   ├── platform.py       # 平台层：账户 / 每用户 Memory / 工单 / 共享案例
│   ├── server.py         # 标准库 ThreadingHTTPServer + JSON API + 静态
│   ├── rule_llm.py       # 离线 RuleLLM（无 key 也能看前端）
│   ├── bench_concurrency.py # 并发压测：15 员工同时提问（真模型 / 离线都可）
│   └── static/           # index.html · styles.css · app.js · fonts/（Space Grotesk woff2）
├── tests/
│   ├── run_all.py        # 55 个：图引擎 / 路由 / 检索 / 记忆 / 端到端 / JSON
│   ├── test_tools_and_eval.py  # 58 个：工具层 / 工具循环 / 专家双模式 / 评估 / 0 调用回退
│   ├── test_retrieval.py # 36 个：BM25 / 向量 / RRF / rerank / 消融 / 规模
│   ├── test_web.py       # 56 个：Web 平台 API / 鉴权 / 隔离 / 案例库 / 反馈 / 公司档案 / 会话线程 / 登录页断言
│   ├── test_sales.py     # 32 个：智能销售场景（售前 / 售中 / 售后）+ 引用抽取变体
│   ├── test_concurrency.py # 8 个：15 用户同时提问（慢 LLM）—— 并发度 + 隔离
│   ├── test_company.py   # 29 个：客户公司查询（provider / 工具 / 工具循环 / 注入 / calls 明细）
│   ├── test_company_web.py # 33 个：联网查公司（头条/360 解析 / DDG / prompt / 抽取 / 缓存 / 失败不缓存 / fallback）
│   ├── test_company_registry.py # 51 个：工商 API 补全（解析 / Mock / enrich / 鉴权 / env / 集成）
│   ├── test_company_mcp.py # 28 个：company_lookup 的 MCP 化（握手 / tools / 模型经 MCP 调 / 并发 / 锁）
│   └── test_all.py       # 一键跑全部（511）
└── examples/
    ├── demo.py           # 演示（离线 / --real）
    └── eval_retrieval.py # 出评估报告（消融表 + 路由收益）
```

---

## 测试覆盖什么

**511 个测试，全部离线**，重点在**编排与检索逻辑**而不是模型质量：

| 组 | 覆盖 |
| --- | --- |
| 图引擎 | 固定边、条件边、成环截断、未知节点报错、未知状态字段报错 |
| 路由 | 正常分派、低置信度兜底、非法 JSON 降级、未知类别降级、置信度夹紧 |
| **工具层** | 注册去重、schema 生成、必填校验、工具异常兜住、错误信息可读 |
| **工具循环** | 调 0/1/N 次工具、重复检测截断、轮数上限软着陆、ask_user 收集 |
| **专家双模式** | 工具模式 vs 固定模式、LLM 不支持工具时优雅降级 |
| **业务工具** | 幂等存储、读数/写数、缺幂等键双保险、高风险前置校验、schema 质量 |
| **检索** | BM25 正确性、RRF 免疫量纲、rerank 纠正顺序、三种模式可切换 |
| **消融实验** | BM25 > 旧基线、弱向量拖累融合（断言诚实结论） |
| 记忆 | 长期档案、会话隔离、上限截断 |
| 端到端 | 节点顺序、引用抽取、校验失败场景、多轮历史、乱答不崩溃 |
| **Web 平台** | 注册/登录/401/cookie、路由→回答→校验、**多用户隔离**（B 看不到 A）、案例四道闸、静态资源路径穿越 |
| **智能销售场景** | 4 类路由（售前/售中/售后/兜底）、24 篇销售知识库、检索不跨类、低置信度转兜底、销售口径 route_label、记忆 |
| **并发（v1.2）** | 15 用户同时注册+提问+反馈；慢 LLM 0.3s → 墙钟 <5s、并发度 >3、隔离不被并发破坏 |
| **客户公司（v1.3）** | 10 家中国公司 provider · 全称/简称/别名 · company_lookup 工具（工具循环真的调）· 公司档案注入 prompt · 查无此司 |
| **联网查公司（v1.4）** | 头条搜索解析 · zlink 解真实 URL · strip_html · DDG 备援 · LLM 抽取 prompt · 缓存 · found=false · fallback |

```bash
python tests/test_all.py
# 总计通过 511 / 511
```

---

## 扩展点（面试常被问「怎么继续做」）

| 想加什么 | 改哪里 |
| --- | --- |
| 新增一类专家 | 继承 `ExpertBase`，写 `config`，注册进 `EXPERTS` |
| ★ **换真正的语义向量** | 替换 `retrieval.VectorIndex`，然后 `HybridRetriever(mode="hybrid")` —— 上层不动 |
| ★ **调 rerank 特征** | `Reranker.score()` 里四个可解释特征（标题命中/短语/路由/长度），权重可调 |
| **加评审判定** | `verify` 里接第二个模型（成本翻倍，按需开） |
| 换持久化 | 实现 `Store` 协议（SQLite / Redis） |
| 用 LangGraph 重写 | 图结构直接映射，`nodes` 和条件边函数可原样复用 |
| ★ **接入 MCP 工具** | ★ **已实现**（v0.5.0）——见 [`mcp_demo/`](./mcp_demo/)。零依赖手写 JSON-RPC |
| 扩充知识库 | `knowledge_gen.py` 里改 `MODULES` 或 `ANCHORS`，自动生成文档 + 标注 |

---

## 项目状态

| 版本 | 内容 | 状态 |
| --- | --- | :---: |
| v0.1.0 | 编排（手写状态图）+ 路由 + 两级记忆 + 独立校验 | ✅ |
| v0.2.0 | 工具调用循环（ReAct）+ `ask_user` + 检索评估框架 | ✅ |
| v0.3.0 | BM25 + 500 篇知识库 + RRF + Rerank + 消融实验 | ✅ |
| **v0.4.0** | **工具集扩到 7 个**（读 3 / 写 1 / 高风险 1 / 基础 2）**+ 幂等 + 高风险三道闸** | ✅ |
| **v0.5.0** | ★ **MCP 层**（零依赖手写 JSON-RPC，Tools 通道，**上层零改动**） | ✅ |
| **v0.6.0** | ★ **真实 LLM 联调**（通义千问，3/3 路由 + 3/3 校验，¥0.0006）· **架构图** · ★ **性能基准** | ✅ |
| **v0.7.0** | ★★ **成功案例入库四道闸**（结构校验/可追溯/自动降权/提交前警告） | ✅ |
| **v0.8.0** | ★★ **多用户层**（账户 / PBKDF2 密码哈希 / 会话隔离 / 共享知识库） | ✅ |
| **v0.8.1** | ★ **审阅修复**（2026-12-16）：多轮历史 `summary` 读取、MCP `timeout` 生效、`add_edge` 防重复、memory UTC 时间 + 上限；**268 → 272 个测试** | ✅ |
| **v0.9.0** | ★★ **多用户平台前端**（Web UI：登录 / 工单工作台 / 共享案例库；stdlib HTTP + 原生 JS，零依赖）+ 分析页上线（htmlpreview） | ✅ |
| **v1.0.0** | ★★ **智能销售 Agent 场景**（售前 / 售中 / 售后 / 兜底）：24 篇虚构销售知识库 · 4 个销售专家 · `SalesOrchestrator` · 前端默认切换 + 品牌对齐 · **309 → 336 个测试** | ✅ |
| **v1.0.1** | ★ 前端 **「白昼霓虹 / DAYBREAK NEON」亮色赛博朋克主题**：浅色高调底 · 霓虹青 / 电光蓝 / 品红 · HUD 角标 · 登录页两栏 hero | ✅ |
| **v1.1.0** | ★ **Impeccable 精修**：Space Grotesk 自托管字体 · **Bento 六格结果区** · 回答反馈 👍/👎（`/api/feedback`）· 空态 Bento 示例卡 · a11y（focus / selection / 对比度）· 工具模式 0 调用→固定检索防呆 · **336 → 341 个测试** | ✅ |
| **v1.1.1** | ★ 登录/注册表单：**密码框 👁 显示/隐藏**（`aria-pressed` / `aria-label` 同步）· 注册加 **确认密码**（两次不一致 → 报错、不提交）· `?mode=register` 深链 | ✅ |
| **v1.2.0** | ★★ **并发改造**：`Platform.ask` 全局锁 → **每用户一把锁**（LLM 调用不再串行）+ listen backlog 5→64 · **15 人同时提问实测 15/15 成功 · 墙钟 16.3s · 并发度 12.0** · `bench_concurrency.py` + `test_concurrency.py` 8 条 · **342 → 350 个测试** | ✅ |
| **v1.3.0** | ★★ **客户公司查询 `company_lookup`**（demo · 10 家中国公司）：`company.py` + 前端「客户公司」输入框/下拉 + 公司档案卡 + 注入 prompt + 工具挂专家 · **350 → 383 个测试** | ✅ |
| **v1.4.0** | ★★ **联网查公司**：`company_web.py` —— 今日头条搜索 → 抓公开页面 → LLM 抽成档案（**不再固定 10 家名单**）· 实测「耐克」34.4s 查全 · 公司卡加参考链接 · **383 → 410 个测试** | ✅ |
| **v1.5.0** | ★★ **多源联网**：+360 搜索（带 cookie）+ **百度百科开放卡片** + 维基摘要；**失败不缓存**（修阿迪达斯查不到的根因）· 实测「阿迪达斯」36.4s 查全 · **410 → 416 个测试** | ✅ |
| **v1.6.0** | ★★ **会话线程**：多轮对话往上滚都能看到（`GET /api/sessions/<sid>` · 历史卡 + 最新完整卡）· **ticket_id 每轮唯一 / session_id 多轮共享**（数据模型修复）· 侧栏按会话去重 · **416 → 423 个测试** | ✅ |
| **v1.7.0** | ★★ **Bento 三格可展开明细**：执行轨迹 / 引用来源 / 工具调用 点一下展开、再点收起 · `tool_stats.calls` 工具名+参数 · **引用抽取变体**（【来源】/裸来源/章节式）· **423 → 432 个测试** | ✅ |
| **v1.8.0** | ★★ **工商 API 补全 enrich 适配器**：`company_registry.py`（阿里云市场 / 天眼查 / Mock）· 补 注册资本 / 法定代表人 / 信用代码 / 地址 / 状态 · 公司卡显示信用代码 + 工商补全来源 · **432 → 483 个测试** | ✅ |
| **v1.9.0** | ★★ **company_lookup 的 MCP 化**：`mcp_demo/company_server.py`（stdio JSON-RPC）· 模型工具 + 平台预填都走 MCP · `mcp_tool_specs` / 线程锁 / UTF-8 修复 · **483 → 511 个测试** | ✅ |

**当前版本：v1.9.0 ｜ ★ 511 个离线测试 ｜ ★ 9 个演示脚本 ｜ ★ 智能销售 Agent（售前 / 售中 / 售后）· MCP 工具**

**★ 9 个脚本各自测什么：**

| 脚本 | 测什么 |
| --- | --- |
| `demo.py` | 完整工单：路由 → 专家 → 校验 → 记忆 |
| `demo_agent.py` | Agent 自主调工具（ReAct 循环） |
| `demo_tools.py` | 工具集：读 / 写 / 高风险三种性质 |
| `demo_mcp.py` | 手写 MCP 客户端 + 最小 server |
| `eval_retrieval.py` | 检索消融（BM25 vs 向量 vs RRF） |
| ★ `demo_real.py` | **真实 LLM 联调**（需 API key） |
| ★ `bench.py` | **性能基准**（检索 / 工具循环 / 端到端） |
| ★ `demo_cases.py` | **成功案例入库四道闸** |
| ★ `demo_users.py` | **多用户层（账户/会话隔离）** |
