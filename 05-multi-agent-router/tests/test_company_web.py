"""tests/test_company_web.py —— 联网查公司（搜索 → 抓页 → LLM 抽取）离线测试。

不联网：用合成的头条 HTML / 假 search、fetch、LLM 来验解析与链路。
"""
from __future__ import annotations

import json
import os
import sys
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from router_agent.company import format_company  # noqa: E402
from router_agent.company_web import (  # noqa: E402
    EXTRACT_SYSTEM,
    SearchResult,
    WebCompanyResearcher,
    baike_card,
    build_extract_prompt,
    fallback_profile,
    parse_ddg,
    parse_360,
    parse_toutiao,
    strip_html,
    wiki_summary,
)

PASS = 0
FAIL = 0
FAILED: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  OK   {name}")
    else:
        FAIL += 1
        FAILED.append(name)
        print(f"  FAIL {name}  {detail}")


def _ala(obj: dict) -> str:
    return ('<script data-for="ala-data">window.T && (T.qf || T.flow) && (T.qf || T.flow).call(T, { data: '
            + json.dumps(obj, ensure_ascii=False) + " });</script>")


H5 = "https://wiki.mbalib.com/wiki/" + urllib.parse.quote("耐克")
ZL = "https://article.zlink.toutiao.com/J4dQM?h5_url=" + urllib.parse.quote(H5, safe="") + "&x=1"
SAMPLE = (
    "<html><head><title>耐克 公司简介-头条搜索</title></head><body>"
    + _ala({"display": {"title": {"text": "耐克公司 - MBA智库百科"},
                        "summary": {"text": "耐克公司简介 总部位于美国俄勒冈州Beaverton..."}},
           "url": ZL, "host": "wiki.mbalib.com", "cell_type": 67})
    + _ala({"display": {"title": {"text": "Nike(美国体育运动品牌)-百科"},
                        "emphasized": {"summary": "Nike是全球性的体育运动品牌，1962年创立..."}},
           "url": "https://baike.baidu.com/item/NIKE/162898", "host": "baike.baidu.com", "cell_type": 67})
    + '<script>var x = {"short_summary": {"content": "Nike 全球总部位于美国俄勒冈州比弗顿市。"}};</script>'
    + "</body></html>"
)


class FakeLLM:
    def __init__(self, reply: str):
        self.reply = reply
        self.calls: list = []

    def chat(self, messages, temperature: float = 0.0):
        self.calls.append(messages)
        return self.reply


def main() -> int:
    print("=" * 60)
    print("联网查公司 company_web（离线 · 合成数据）")
    print("=" * 60)

    # ── 1. 解析头条搜索页 ──
    print("\n[1] parse_toutiao")
    res, kg = parse_toutiao(SAMPLE)
    check("解析出 2 条搜索结果", len(res) == 2, str(len(res)))
    check("标题正确", res[0].title == "耐克公司 - MBA智库百科", res[0].title)
    check("摘要正确", "Beaverton" in res[0].snippet, res[0].snippet[:60])
    check("zlink → 解出真实 URL", res[0].url == urllib.parse.unquote(H5), res[0].url[:80])
    check("host 正确", res[0].host == "wiki.mbalib.com", res[0].host)
    check("emphasized.summary 兜底 → 第二条有摘要", "Nike" in res[1].snippet, res[1].snippet[:60])
    check("公司卡片 short_summary 已解析", "俄勒冈" in kg, kg[:80])

    # ── 2. strip_html / DDG 备选 ──
    print("\n[2] strip_html · parse_ddg")
    t = strip_html("<html><script>bad()</script><style>.x{}</style><p>你好 <b>世界</b></p></html>")
    check("strip_html 去 script/style/标签", t == "你好 世界", repr(t))
    ddg_html = ('<a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fa">'
                'Nike 官网</a><a class="result__snippet">鞋类 服装</a>')
    dr = parse_ddg(ddg_html)
    check("DDG 解析出 1 条", len(dr) == 1)
    check("DDG uddg → 真实 URL", dr[0].url == "https://example.com/a", dr[0].url)

    # 360 搜索解析（备援源）
    html360 = ('<ul class="result"><li class="res-list" data-pos="1"><h3 class="res-title">'
               '<a href="https://baike.so.com/doc/5348669-7115584.html" target="_blank">'
               '<em>阿迪达斯公司</em>_360百科</a></h3><div class="res-rich">'
               '阿迪达斯（adidas），德国运动用品制造商。</div></li>'
               '<li class="res-list"><h3 class="res-title"><a href="https://example.com/b">第二条</a></h3>'
               '<p>摘要二</p></li></ul>')
    r360 = parse_360(html360)
    check("360 解析出 2 条", len(r360) == 2, str(len(r360)))
    check("360 标题去 em 标签", r360[0].title == "阿迪达斯公司_360百科", r360[0].title)
    check("360 host / 摘要", r360[0].host == "baike.so.com" and "德国运动用品" in r360[0].snippet,
          r360[0].snippet[:60])
    check("百度百科卡片 / 维基摘要是可调用函数", callable(baike_card) and callable(wiki_summary))

    # ── 3. prompt 拼装 ──
    print("\n[3] build_extract_prompt")
    prompt = build_extract_prompt("耐克", res, kg, [("https://about.nike.com/", "Nike 是一家体育用品公司")])
    check("prompt 含公司名", "公司名：耐克" in prompt)
    check("prompt 含搜索结果标题/链接", "MBA智库百科" in prompt and "wiki.mbalib.com" in prompt)
    check("prompt 含公司卡片", "俄勒冈" in prompt)
    check("prompt 含页面摘录", "about.nike.com" in prompt)
    check("系统 prompt 要求 JSON / 不编造", "只输出一个 JSON" in EXTRACT_SYSTEM and "不要编造" in EXTRACT_SYSTEM)

    # ── 4. WebCompanyResearcher（注入假 search/fetch/LLM）──
    print("\n[4] WebCompanyResearcher.lookup")
    h_q = []
    llm = FakeLLM(json.dumps({
        "found": True, "name": "耐克公司", "short_name": "耐克", "industry": "体育用品",
        "company_type": "外资 · 美国上市公司（NYSE: NKE）", "city": "美国俄勒冈州比弗顿",
        "address": "One Bowerman Drive, Beaverton, Oregon", "founded": "1964 年",
        "employees_label": "约 8.3 万人", "reg_capital": "", "legal_rep": "",
        "status": "存续", "website": "www.nike.com",
        "tags": ["体育用品", "鞋服"], "summary": "Nike 是全球体育用品品牌。",
        "sources": ["https://about.nike.com/"],
    }, ensure_ascii=False))

    def search_fn(q):
        h_q.append(q)
        return ([SearchResult("Nike 官网", "https://about.nike.com/", "Nike 是一家体育用品公司", "about.nike.com")], kg)

    def fetch_fn(url):
        return ("<html><body><h1>About Nike</h1><p>Nike Inc, Beaverton, Oregon. "
                "Nike is a global sportswear company founded in 1964, headquartered in Beaverton, Oregon. "
                "The company designs and sells athletic footwear, apparel and equipment worldwide.</p></body></html>")

    wr = WebCompanyResearcher(llm=llm, search_fn=search_fn, fetch_fn=fetch_fn)
    prof = wr.lookup("耐克")
    check("lookup 返回 dict", isinstance(prof, dict))
    check("name / industry 正确", prof["name"] == "耐克公司" and prof["industry"] == "体育用品", str(prof)[:100])
    check("web=True + 来源标注", prof.get("web") is True and "联网" in prof.get("source", ""))
    check("sources 保留", prof["sources"] == ["https://about.nike.com/"], str(prof.get("sources")))
    check("search query = 公司名 + 简介", "耐克" in h_q[0] and "简介" in h_q[0], h_q[0])
    check("LLM 收到搜索结果 + 页面摘录", any("About Nike" in m.get("content", "") for m in llm.calls[-1]))
    check("缓存：第二次不再搜", (wr.lookup("耐克") is prof) and len(h_q) == 1)

    # found=false → None
    llm2 = FakeLLM('{"found": false}')
    wr2 = WebCompanyResearcher(llm=llm2, search_fn=search_fn, fetch_fn=fetch_fn)
    check("LLM 说 found=false → None", wr2.lookup("不存在的公司xyz") is None)

    # LLM 抛错 → fallback 摘要
    class Boom:
        def chat(self, *a, **k):
            raise RuntimeError("llm down")
    wr3 = WebCompanyResearcher(llm=Boom(), search_fn=search_fn, fetch_fn=fetch_fn)
    p3 = wr3.lookup("耐克")
    check("LLM 失败 → fallback 摘要版", p3 is not None and p3.get("summary") and "摘要版" in p3.get("source", ""), str(p3)[:80])

    # 没结果 → None
    wr4 = WebCompanyResearcher(llm=llm, search_fn=lambda q: ([], ""), fetch_fn=fetch_fn)
    check("搜不到任何结果 → None", wr4.lookup("不存在的公司xyz") is None)

    # 失败不缓存：第一次空结果 → None；第二次（重查）成功
    calls = {"n": 0}

    def flaky_search(q):
        calls["n"] += 1
        if calls["n"] == 1:
            return [], ""
        return ([SearchResult("Nike 官网", "https://about.nike.com/", "Nike 体育用品公司", "about.nike.com")], kg)

    wr5 = WebCompanyResearcher(llm=llm, search_fn=flaky_search, fetch_fn=fetch_fn)
    check("第一次搜不到 → None", wr5.lookup("阿迪达斯") is None)
    p5 = wr5.lookup("阿迪达斯")
    check("★ 失败不缓存：第二次重查成功", p5 is not None and calls["n"] == 2, str(calls))

    # ── 5. format_company 兼容 dict ──
    print("\n[5] format_company(dict)")
    txt = format_company(prof)
    check("format_company 接受 dict", "耐克公司" in txt and "体育用品" in txt)
    check("含参考链接", "about.nike.com" in txt and "参考链接" in txt)

    print("\n" + "=" * 60)
    print(f"通过 {PASS} / {PASS + FAIL}")
    if FAILED:
        print("失败项：")
        for f in FAILED:
            print("  -", f)
    print("=" * 60)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
