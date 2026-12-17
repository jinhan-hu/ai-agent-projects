# AI Agent 工程实践集

> 2026 年在杭州某 AI 公司实习 6 个月，独立负责三个生产项目的研发与上线。
> 本仓库整理其**技术方案与架构设计**（已脱敏，不含客户数据与商业代码），
> 并附一份**可运行的同架构开源实现**（05 号项目）。

---

## 项目一览

| 项目 | 核心技术 | 关键指标 |
| --- | --- | --- |
| **智能销售 Agent** | LangGraph 多智能体 · RAG 混合检索（向量 + BM25）· 两级记忆 | 置信度 0.9 阈值路由；生产环境供一线销售使用 |
| **通话转写系统** | faster-whisper INT8 量化 · VAD · 多策略断句 · 模型常驻内存 | 内存占用 −50%；单通录音处理约 30 秒 |
| **号码解码引擎** | 16 进程并行穷举 · 哈希集合查表 · 流式 XML 解析 | 24 万条记录 100% 还原；单遍处理 500MB+ |

---

## 技术栈

`Python` · `LangGraph` · `RAG (Vector + BM25)` · `FastAPI` · `SSE` · `Docker` · `Linux` · `faster-whisper` · `ffmpeg`

---

## 架构

三张架构图与设计取舍见 **[ARCHITECTURE.md](./ARCHITECTURE.md)**

---

## 目录

- ★ [01-sales-agent/](./01-sales-agent/) — 多智能体销售系统（LangGraph 编排 + RAG + 两级记忆）
- ★ [02-asr-system/](./02-asr-system/) — 通话语音转写（faster-whisper INT8 + VAD + 多策略断句）
- ★ [03-decoder/](./03-decoder/) — 高性能数据还原工具（并行穷举 + 流式解析）
- ★ [04-agent-harness/](./04-agent-harness/) — 从零实现的 Agent 执行框架（工具注册 / Loop / 沙箱 / 记忆 / 重试 / 追踪 / 评测）
- ★★ **[05-multi-agent-router/](./05-multi-agent-router/)** — **可运行的多智能体路由 / 智能销售 Agent 工作台**（手写状态图 + 工具调用循环 + BM25/混合检索 + 幂等工具 + **MCP 接入** + 检索消融实验 + **多用户 Web 前端** + **联网查公司 company_lookup** + 会话线程 + 可展开 Bento 明细，**432 个离线测试**）

> **关于 01–03**：这三个目录是**脱敏后的架构说明**（公司代码不可开源），不含业务实现。
> 想看**同架构的可运行代码**，请直接看 [05-multi-agent-router](./05-multi-agent-router/)——它用虚构场景把多智能体路由的架构重新实现了一遍。

## 技术博客

- [Agent 为什么停不下来？——从零实现 Agent Loop 的终止设计](./blog/01-agent-loop-termination.md)
- [RAG 混合检索：为什么纯向量不够](./blog/02-hybrid-retrieval.md)
- [给 Boss 装一个 LLM：延迟、公平性与成本的三角](./blog/03-llm-boss-design.md)
- [多智能体路由：一份可运行的最小实现](./blog/04-multi-agent-router.md)

---

## 说明

- 所有内容已脱敏：**无客户名称、无真实数据、无商业代码**
- 仅用于技术交流与求职展示
