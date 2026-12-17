"""联网查公司 —— 搜索 → 抓页 → LLM 抽取（demo，零依赖）。

★ 不再用「固定 10 家名单」：任何公司名（耐克 / 宁德时代 / …）都去网上搜。

链路：
    公司名 → 今日头条搜索（so.toutiao.com，HTML 解析；备：DuckDuckGo HTML）
          → 取 Top 结果：标题 / 摘要 / URL；顺带解析头条自带的公司卡片
          → 抓取可访问的公开页面（官网等；被反爬 403/419 的站点自动跳过）
          → 把「搜索摘要 + 页面摘录」交给 LLM 抽成结构化「公司档案」JSON
          → 返回 dict（字段同 MockCompanyProvider.to_dict()）

★ 只读公开页面；每次查询 1 次搜索 + 最多 2 个页面；低频、不绕过验证码 / 登录。
★ 抽取不到 → 返回 None（上层会显示「未找到」）。
"""
from __future__ import annotations

import html
import json
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass

from .llm import extract_json

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

#: 已知反爬 / 不抓的站（抓了也 403/419 → 直接用摘要）
SKIP_HOSTS = (
    "baike.baidu.com", "baidu.com", "qcc.com", "tianyancha.com", "aiqicha.baidu.com",
    "zhihu.com", "zhuanlan.zhihu.com", "weibo.com", "douyin.com",
)

WEB_SOURCE = "联网检索 · 今日头条搜索 + 网页摘录 + LLM 抽取（公开信息，非实时工商数据）"


@dataclass
class SearchResult:
    title: str
    url: str
    snippet: str
    host: str = ""


def _clean(s: str | None) -> str:
    s = re.sub(r"<[^>]+>", "", s or "")
    s = html.unescape(s)
    return re.sub(r"\s+", " ", s).strip()


def _http_get(url: str, timeout: int = 20, max_bytes: int = 350_000) -> str:
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(max_bytes).decode("utf-8", "ignore")


def _real_url(u: str) -> str:
    """头条的跳转链接：从 h5_url 参数里解出真实 URL。"""
    u = (u or "").strip()
    if not u:
        return ""
    if "zlink.toutiao.com" in u or "toutiao.com/link" in u:
        q = urllib.parse.parse_qs(urllib.parse.urlparse(u).query)
        if q.get("h5_url"):
            return urllib.parse.unquote(q["h5_url"][0])
    return u


def parse_toutiao(html_text: str) -> tuple[list[SearchResult], str]:
    """解析头条搜索页 → (结果列表, 公司卡片文本)。"""
    out: list[SearchResult] = []
    seen: set[str] = set()
    kg_parts: list[str] = []

    # 公司卡片摘要（KGCard.short_summary）
    for m in re.finditer(r'"short_summary"\s*:\s*\{\s*"content"\s*:\s*"((?:[^"\\]|\\.)*)"', html_text):
        try:
            content = json.loads('"' + m.group(1) + '"')
            if content and content not in kg_parts:
                kg_parts.append(content)
        except Exception:  # noqa: BLE001
            pass

    scripts = re.findall(r'<script[^>]*data-for="ala-data"[^>]*>(.*?)</script>', html_text, re.S)
    dec = json.JSONDecoder()
    for s in scripts:
        i = s.find("data:")
        if i < 0:
            continue
        try:
            obj, _ = dec.raw_decode(s[i + 5:].strip())
        except Exception:  # noqa: BLE001
            continue
        d = obj.get("display") or {}
        if not isinstance(d, dict):
            continue
        title = _clean((d.get("title") or {}).get("text"))
        summ = d.get("summary") or {}
        snippet = _clean(summ.get("text") if isinstance(summ, dict) else "")
        if not snippet:
            em = (d.get("emphasized") or {}).get("summary")
            snippet = _clean(em) if isinstance(em, str) else ""
        url = _real_url(obj.get("url") or "")
        host = (obj.get("host") or "").strip().lower()
        if not host and url:
            host = urllib.parse.urlparse(url).netloc.lower()
        if not title and not snippet:
            continue
        key = url or title
        if key in seen:
            continue
        seen.add(key)
        out.append(SearchResult(title=title, url=url, snippet=snippet, host=host))
    return out, "\n".join(kg_parts)


def parse_ddg(html_text: str) -> list[SearchResult]:
    """备选：DuckDuckGo HTML 版。"""
    out: list[SearchResult] = []
    links = re.findall(r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', html_text, re.S)
    snips = re.findall(r'class="result__snippet"[^>]*>(.*?)</a>', html_text, re.S)
    for i, (href, title) in enumerate(links):
        u = html.unescape(href)
        if "uddg=" in u:
            q = urllib.parse.parse_qs(urllib.parse.urlparse("https:" + u if u.startswith("//") else u).query)
            u = urllib.parse.unquote(q.get("uddg", [u])[0])
        out.append(SearchResult(
            title=_clean(title), url=u,
            snippet=_clean(snips[i]) if i < len(snips) else "",
            host=urllib.parse.urlparse(u).netloc.lower(),
        ))
    return out


def strip_html(text: str) -> str:
    """HTML → 可见文本（去 script/style/标签）。"""
    t = re.sub(r"<script[^>]*>.*?</script>", " ", text, flags=re.S | re.I)
    t = re.sub(r"<style[^>]*>.*?</style>", " ", t, flags=re.S | re.I)
    t = re.sub(r"<[^>]+>", " ", t)
    t = html.unescape(t)
    return re.sub(r"\s+", " ", t).strip()


# ──────────────────────────────────────────────────────────────────────
#  LLM 抽取
# ──────────────────────────────────────────────────────────────────────
EXTRACT_SYSTEM = """你是公司档案抽取器。只根据用户给的「网页搜索结果 + 页面摘录」，抽取这家公司的公开档案。
只输出一个 JSON 对象，不要任何解释：
{"found": true, "name": "", "short_name": "", "industry": "", "company_type": "",
 "city": "", "address": "", "founded": "", "employees_label": "", "reg_capital": "",
 "legal_rep": "", "status": "", "website": "", "tags": [], "summary": "", "sources": []}

规则：
1. 只能使用材料里出现的信息；没有的字段写 ""，不要编造。
2. 材料里找不到这家公司（或明显是另一家公司）→ {"found": false}。
3. sources 只填材料里真正支持结论的链接（1-5 条）。
4. summary 用两句话概括（不超过 120 字）；tags 给 2-4 个关键词。
5. company_type 写公司性质（如 民营企业·创业板上市 / 外资 / 国有控股）。
"""


def _as_text(s: str, n: int = 240) -> str:
    s = (s or "").replace("\n", " ").strip()
    return s[:n]


def build_extract_prompt(name: str, results: list[SearchResult], kg: str,
                         pages: list[tuple[str, str]]) -> str:
    lines = [f"公司名：{name}", "", "【搜索结果】"]
    for i, r in enumerate(results[:8], 1):
        lines.append(f"{i}. 标题：{r.title} ｜ 链接：{r.url}")
        lines.append(f"   摘要：{_as_text(r.snippet, 320)}")
    if kg:
        lines += ["", "【搜索结果自带的公司卡片】", _as_text(kg, 800)]
    if pages:
        lines += ["", "【页面摘录】"]
        for url, text in pages[:2]:
            lines.append(f"- 链接：{url}")
            lines.append(f"  文本：{_as_text(text, 1800)}")
    return "\n".join(lines)


def fallback_profile(name: str, results: list[SearchResult], kg: str) -> dict | None:
    """没有 LLM（或 LLM 失败）时的兜底：用搜索摘要拼一个档案。"""
    if not results:
        return None
    snips = [r.snippet for r in results if r.snippet][:3]
    summary = (kg or (snips[0] if snips else "")).strip()
    if not summary:
        return None
    return {
        "name": name, "short_name": name, "industry": "", "company_type": "",
        "city": "", "address": "", "founded": "", "employees_label": "",
        "reg_capital": "", "legal_rep": "", "status": "", "website": "",
        "tags": [], "summary": summary[:300],
        "sources": [r.url for r in results if r.url][:5],
        "source": WEB_SOURCE + " · 摘要版（未经 LLM 抽取）", "web": True,
    }


class WebCompanyResearcher:
    """联网查公司：搜索 → 抓页 → LLM 抽取 → 档案 dict。"""

    def __init__(self, llm=None, search_fn=None, fetch_fn=None, timeout: int = 20) -> None:
        self.llm = llm
        self._search_fn = search_fn or self._default_search
        self._fetch_fn = fetch_fn or self._default_fetch
        self.timeout = timeout
        self._cache: dict[str, dict | None] = {}

    def _default_search(self, query: str) -> tuple[list[SearchResult], str]:
        try:
            t = _http_get("https://so.toutiao.com/search?keyword=" + urllib.parse.quote(query),
                          timeout=self.timeout, max_bytes=2_500_000)   # 头条整页 ~1.9MB，不能截断
            res, kg = parse_toutiao(t)
            if res:
                return res, kg
        except Exception:  # noqa: BLE001
            pass
        try:  # 备选：DuckDuckGo HTML（可能被限流）
            t = _http_get("https://html.duckduckgo.com/html/?q=" + urllib.parse.quote(query),
                          timeout=self.timeout)
            return parse_ddg(t), ""
        except Exception:  # noqa: BLE001
            return [], ""

    def _default_fetch(self, url: str) -> str:
        return _http_get(url, timeout=12, max_bytes=220_000)

    def _pick_pages(self, results: list[SearchResult]) -> list[tuple[str, str]]:
        pages: list[tuple[str, str]] = []
        for r in results[:8]:
            host = (r.host or "").lower()
            if not host or any(h in host for h in SKIP_HOSTS):
                continue
            if "toutiao.com" in host or not r.url.startswith("http"):
                continue
            try:
                txt = strip_html(self._fetch_fn(r.url))
            except Exception:  # noqa: BLE001
                continue
            if len(txt) >= 80:
                pages.append((r.url, txt[:2500]))
            if len(pages) >= 2:
                break
        return pages

    def search(self, name: str) -> tuple[list[SearchResult], str]:
        return self._search_fn(f"{name} 公司简介 地址 员工规模")

    def lookup(self, name: str) -> dict | None:
        q = (name or "").strip()
        if not q:
            return None
        k = q.lower()
        if k in self._cache:
            return self._cache[k]

        results, kg = self.search(q)
        if not results and not kg:
            self._cache[k] = None
            return None
        pages = self._pick_pages(results)

        prof = None
        llm_said_not_found = False
        if self.llm is not None:
            try:
                prompt = build_extract_prompt(q, results, kg, pages)
                raw = self.llm.chat(
                    [{"role": "system", "content": EXTRACT_SYSTEM},
                     {"role": "user", "content": prompt}],
                    temperature=0.0,
                )
                d = extract_json(raw)
                if isinstance(d, dict) and d.get("found", True) is not False:
                    sources = [s for s in (d.get("sources") or []) if isinstance(s, str) and s.startswith("http")]
                    if not sources:
                        sources = [r.url for r in results if r.url][:5]
                    prof = {
                        "name": str(d.get("name") or q),
                        "short_name": str(d.get("short_name") or q),
                        "industry": str(d.get("industry") or ""),
                        "company_type": str(d.get("company_type") or ""),
                        "city": str(d.get("city") or ""),
                        "address": str(d.get("address") or ""),
                        "founded": str(d.get("founded") or ""),
                        "employees_label": str(d.get("employees_label") or ""),
                        "reg_capital": str(d.get("reg_capital") or ""),
                        "legal_rep": str(d.get("legal_rep") or ""),
                        "status": str(d.get("status") or ""),
                        "website": str(d.get("website") or ""),
                        "tags": [str(x) for x in (d.get("tags") or [])][:4],
                        "summary": str(d.get("summary") or ""),
                        "sources": sources[:5],
                        "source": WEB_SOURCE,
                        "web": True,
                    }
                elif isinstance(d, dict) and d.get("found") is False:
                    llm_said_not_found = True
            except Exception:  # noqa: BLE001
                prof = None
        if prof is None and not llm_said_not_found:
            prof = fallback_profile(q, results, kg)

        self._cache[k] = prof
        return prof


__all__ = [
    "SearchResult", "WebCompanyResearcher", "parse_toutiao", "parse_ddg",
    "strip_html", "build_extract_prompt", "fallback_profile", "EXTRACT_SYSTEM",
    "WEB_SOURCE",
]
