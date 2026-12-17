"""多智能体路由：把工单交给对的专家。

一个可运行的最小实现，用来把「多智能体编排」这件事讲清楚：
    - 编排图怎么搭（节点 / 固定边 / 条件边 / 步数上限）
    - 路由为什么是唯一该让模型做决策的地方
    - 工具调用循环怎么让专家「自己决定检索几次」
    - 检索、生成、校验、记忆为什么要拆成独立节点
    - 检索效果怎么量化（Recall@k / MRR / 跨类污染率）
"""

from .cases import Case, CaseStore, SubmitResult, similarity
from .users import AuthError, PerUserStore, Session, User, UserStore
from .biz_tools import (
    BizData,
    IdempotencyStore,
    register_biz_tools,
)
from .eval import (
    EvalCase,
    EvalReport,
    EvalResult,
    compare_routing,
    evaluate,
    format_table,
)
from .experts import EXPERTS, ExpertBase
from .graph import Graph, GraphError
from .knowledge import Doc, KnowledgeBase
from .knowledge_data import DOCS, EVAL_CASES
from .knowledge_gen import ALL_CASES, ALL_DOCS, GEN_CASES, GEN_DOCS
from .llm import (
    LLM,
    MockLLM,
    MockToolLLM,
    OpenAICompatibleClient,
    extract_json,
)
from .mcp import (
    MCPClient,
    MCPError,
    register_mcp_tools,
    register_mcp_tools_silently,
)
from .memory import InMemoryStore, Memory
from .orchestrator import (
    RouterConfig,
    RouterOrchestrator,
    default_knowledge_base,
)
from .retrieval import (
    BM25,
    HybridRetriever,
    Reranker,
    VectorIndex,
    rrf_fuse,
    tokenize,
)
from .router import CONFIDENCE_THRESHOLD, next_after_route, route_node
from .sales import (
    SALES_ROUTE_LABELS,
    SALES_ROUTES,
    SalesOrchestrator,
    default_sales_kb,
)
from .state import ROUTE_LABELS, ROUTES, Ticket, TicketState
from .tool_loop import LoopResult, ToolLLM, build_tool_messages, run_tool_loop
from .tools import (
    ToolRegistry,
    ToolResult,
    ToolSpec,
    make_ask_user_tool,
    make_kb_search_tool,
)

__all__ = [
    # 编排
    "Graph",
    "GraphError",
    "RouterConfig",
    "RouterOrchestrator",
    # 路由
    "CONFIDENCE_THRESHOLD",
    "route_node",
    "next_after_route",
    "ROUTES",
    "ROUTE_LABELS",
    # ★ 智能销售场景（v1.0.0）
    "SALES_ROUTES",
    "SALES_ROUTE_LABELS",
    "SalesOrchestrator",
    "default_sales_kb",
    # 状态
    "Ticket",
    "TicketState",
    # 专家
    "EXPERTS",
    "ExpertBase",
    # 知识库
    "Doc",
    "KnowledgeBase",
    "DOCS",
    "EVAL_CASES",
    "GEN_CASES",
    "GEN_DOCS",
    "ALL_CASES",
    "ALL_DOCS",
    "default_knowledge_base",
    # LLM
    "LLM",
    "MockLLM",
    "MockToolLLM",
    "OpenAICompatibleClient",
    "extract_json",
    # 工具
    "ToolRegistry",
    "ToolResult",
    "ToolSpec",
    "ToolLLM",
    "make_kb_search_tool",
    "make_ask_user_tool",
    "run_tool_loop",
    "LoopResult",
    "build_tool_messages",
    # 业务工具
    "BizData",
    "IdempotencyStore",
    "register_biz_tools",
    # 检索
    "BM25",
    "VectorIndex",
    "HybridRetriever",
    "Reranker",
    "rrf_fuse",
    "tokenize",
    # MCP
    "MCPClient",
    "MCPError",
    "register_mcp_tools",
    "register_mcp_tools_silently",
    # 记忆
    "Memory",
    "InMemoryStore",
    # 成功案例库（四道闸）
    "Case",
    "CaseStore",
    "SubmitResult",
    "similarity",
    # 用户层（账户 / 密码 / 会话）
    "AuthError",
    "User",
    "UserStore",
    "Session",
    "PerUserStore",
    # 评估
    "EvalCase",
    "EvalResult",
    "EvalReport",
    "evaluate",
    "compare_routing",
    "format_table",
]

__version__ = "1.9.0"











