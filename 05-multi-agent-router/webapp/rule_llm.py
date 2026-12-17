"""离线演示用 LLM（无网络、无需 API Key）。

—— 只是让「不配 key 也能看到前端」。
   真模型（qwen-plus 等）走 `router_agent.OpenAICompatibleClient`（--real）。

它做两件事：
    ① 路由：按关键词猜 route → 返回 router 要的 JSON
    ② 专家回答：从【资料】里摘一段 + [来源: ...] 标注
"""
from __future__ import annotations

import json
import re

#: 关键词 → route（顺序有讲究：先 troubleshoot，再 install，最后 usage）
_ROUTE_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("troubleshoot", ("报错", "错误", "失败", "异常", "打不开", "超时", "e1024", "崩溃", "不能用", "没反应")),
    ("install", ("安装", "部署", "环境", "激活", "许可证", "配置", "下载", "装不上")),
    ("usage", ("怎么用", "怎么", "在哪", "哪里", "是什么", "意思", "参数", "设置", "功能", "入口", "报表")),
]


class RuleLLM:
    """规则版 LLM：关键词路由 + 资料摘录回答。"""

    name = "RuleLLM"

    # ---------- 入口（与 LLM Protocol 一致）----------
    def chat(self, messages: list[dict], temperature: float = 0.0) -> str:
        system = messages[0].get("content", "") if messages else ""
        user = messages[-1].get("content", "") if messages else ""
        if "工单分派器" in system:
            return self._route(user)
        if "通用客服" in system:
            return ("请补充一下：具体是什么问题、在哪一步出现、有没有报错信息？"
                    "我会据此给出更准确的建议。")
        return self._answer(user)

    # ---------- 路由 ----------
    def _route(self, text: str) -> str:
        low = text.lower()
        for route, kws in _ROUTE_RULES:
            for kw in kws:
                if kw in low:
                    return json.dumps(
                        {
                            "route": route,
                            "confidence": 0.92,
                            "reason": f"关键词命中「{kw}」",
                            "need_clarify": False,
                        },
                        ensure_ascii=False,
                    )
        return json.dumps(
            {
                "route": "fallback",
                "confidence": 0.25,
                "reason": "未命中任何类别关键词",
                "need_clarify": True,
            },
            ensure_ascii=False,
        )

    # ---------- 回答 ----------
    def _answer(self, user: str) -> str:
        m = re.search(r"【资料】\s*\n(.*)", user, re.S)
        if not m:
            return "资料中没有相关内容，建议转人工。"
        material = m.group(1).strip()
        if not material or "未检索到相关资料" in material:
            return "资料中没有相关内容，建议转人工。"
        blocks = [b.strip() for b in material.split("\n\n") if b.strip()]
        first = blocks[0]
        lines = first.split("\n")
        head = lines[0].strip()
        body = " ".join(x.strip() for x in lines[1:]).strip()
        mm = re.match(r"^\[(.+?)\]\s*(.*)$", head)
        source = mm.group(1) if mm else "资料"
        title = mm.group(2) if mm else ""
        snippet = body[:260]
        title_part = f"《{title}》" if title else ""
        return f"根据资料{title_part}：{snippet}\n\n[来源: {source}]"
