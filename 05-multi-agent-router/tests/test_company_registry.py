"""tests/test_company_registry.py —— 工商登记 API 补全（enrich 适配器）离线测试。

不联网：用合成响应 / 假 http / 假 LLM 来验解析、合并、鉴权与降级。
"""
from __future__ import annotations

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from router_agent.company_registry import (  # noqa: E402
    DEMO_RECORDS,
    HttpRegistryProvider,
    MockRegistryProvider,
    RegistryRecord,
    build_registry_from_env,
    enrich_company,
    parse_registry_payload,
    profile_from_registry,
)
from router_agent.company_web import SearchResult, WebCompanyResearcher  # noqa: E402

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


class FakeLLM:
    def __init__(self, reply: str):
        self.reply = reply

    def chat(self, messages, temperature: float = 0.0):
        return self.reply


def main() -> int:
    print("=" * 60)
    print("工商登记 API 补全 —— company_registry（离线）")
    print("=" * 60)

    # ── 1. 响应解析 ──
    print("\n[1] parse_registry_payload")
    tyc = {"error_code": 0, "reason": "ok", "result": {
        "name": "宁德时代新能源科技股份有限公司", "legalPersonName": "曾毓群",
        "regCapital": "440339.4911万人民币", "creditCode": "91350900587527783P",
        "estiblishTime": 1324051200000, "regLocation": "福建省宁德市蕉城区漳湾镇新港路2号",
        "companyOrgType": "股份有限公司(上市)", "regStatus": "存续",
        "socialStaffNum": 41900, "industry": "电气机械和器材制造业",
    }}
    r = parse_registry_payload(tyc)
    check("天眼查风格 response → RegistryRecord", isinstance(r, RegistryRecord))
    check("法人 / 注册资本", r.legal_rep == "曾毓群" and "440339" in r.reg_capital, str(r))
    check("信用代码 / 地址", r.credit_code == "91350900587527783P" and "新港路2号" in r.address)
    check("时间戳 → 日期", r.founded.startswith("2011-12-"), r.founded)
    check("参保人数 / 行业", r.employees == "41900" and "电气" in r.industry)

    ali = {"code": 200, "msg": "成功", "data": {
        "companyName": "北京泡泡玛特文化创意有限公司", "legalPerson": "王宁",
        "registeredCapital": "20000万人民币", "creditCode": "911101055636846881",
        "establishDate": "2010-10-20", "regAddress": "北京市朝阳区望京东园四区13号楼",
        "regStatus": "存续",
    }}
    a = parse_registry_payload(ali)
    check("阿里云市场风格 response（data 信封）", a is not None and a.legal_rep == "王宁", str(a)[:80])
    check("阿里云字段映射：注册资本 / 地址", "20000" in a.reg_capital and "朝阳区" in a.address)

    check("error_code≠0 → None", parse_registry_payload({"error_code": 300000, "reason": "没有数据"}) is None)
    check("code≠200 → None", parse_registry_payload({"code": 401, "msg": "unauthorized"}) is None)
    check("空 / 非 dict → None", parse_registry_payload({}) is None and parse_registry_payload("x") is None)

    # ── 2. Mock provider ──
    print("\n[2] MockRegistryProvider")
    mp = MockRegistryProvider()
    check("演示记录 ≥ 12 家", len(DEMO_RECORDS) >= 12, str(len(DEMO_RECORDS)))
    m = mp.lookup("泡泡玛特")
    check("别名：泡泡玛特 → 北京泡泡玛特文化创意有限公司", m is not None and m.name == "北京泡泡玛特文化创意有限公司")
    check("泡泡玛特 注册资本 / 法人 / 信用代码",
          "20000" in m.reg_capital and m.legal_rep == "王宁" and m.credit_code == "911101055636846881")
    check("全称也能查", mp.lookup("北京泡泡玛特文化创意有限公司") is m)
    check("宁德时代 → 曾毓群", mp.lookup("宁德时代").legal_rep == "曾毓群")
    check("别名：永辉 → 永辉超市股份有限公司", mp.lookup("永辉").name == "永辉超市股份有限公司")
    check("★ 耐克（品牌简称）不瞎配 → None", mp.lookup("耐克") is None)
    check("耐克体育（中国）有限公司 全称可查", mp.lookup("耐克体育（中国）有限公司") is not None)
    check("空 / 未知 → None", mp.lookup("") is None and mp.lookup("不存在的公司") is None)

    # ── 3. enrich 合并 ──
    print("\n[3] enrich_company")
    base = {
        "name": "泡泡玛特", "short_name": "泡泡玛特", "industry": "潮流文化娱乐·盲盒及IP衍生品",
        "company_type": "民营企业·港股上市", "city": "北京", "address": "",
        "founded": "2010-10-20", "employees_label": "4000余名员工", "reg_capital": "",
        "legal_rep": "王宁", "status": "", "website": "", "tags": ["潮玩"],
        "summary": "泡泡玛特是潮流文化娱乐公司。", "sources": ["https://m.baike.com/x"],
        "source": "联网检索 · 今日头条搜索 + 网页摘录 + LLM 抽取（公开信息，非实时工商数据）",
    }
    out = enrich_company(base, m)
    check("注册资本 补上", "20000" in out["reg_capital"], str(out.get("reg_capital")))
    check("统一社会信用代码 补上", out["credit_code"] == "911101055636846881")
    check("地址 补上", "朝阳区" in out["address"])
    check("状态 补上", out["status"] == "存续")
    check("公司全称以工商为准", out["name"] == "北京泡泡玛特文化创意有限公司")
    check("★ 保留 LLM 的 industry / summary / tags",
          out["industry"] == base["industry"] and out["summary"] == base["summary"] and out["tags"] == ["潮玩"])
    check("enriched_by 标注", out.get("enriched_by") == m.source)
    check("source 追加「工商登记 API 补全」", "工商" in out["source"], out["source"])
    check("原 sources 保留", "https://m.baike.com/x" in out["sources"])
    check("不修改入参（纯函数）", base["name"] == "泡泡玛特" and base["reg_capital"] == "")

    rec2 = RegistryRecord(name="X", legal_rep="MARY IRENE HUNTER", reg_capital="1 亿", source="测试")
    out2 = enrich_company({"name": "X", "legal_rep": "阿道夫·阿迪·达斯勒"}, rec2)
    check("★ 工商权威字段覆盖 LLM 值（法人）", out2["legal_rep"] == "MARY IRENE HUNTER")
    check("record=None → 原样返回", enrich_company(base, None) == base)
    pr = profile_from_registry("泡泡玛特", m)
    check("profile_from_registry：最小档案", pr["name"] == "北京泡泡玛特文化创意有限公司" and pr["legal_rep"] == "王宁"
          and pr["web"] is True and pr["credit_code"])

    # ── 4. Http provider + env 选择 ──
    print("\n[4] HttpRegistryProvider · build_registry_from_env")
    seen = {}

    def fake_http(url, headers, timeout=15):
        seen["url"] = url
        seen["headers"] = headers
        return json.dumps(tyc, ensure_ascii=False)

    hp = HttpRegistryProvider(name="阿里云市场 · 企业工商信息查询", endpoint="https://x.market.alicloudapi.com/q",
                              param="keyword", key="APPCODE123", auth_scheme="APPCODE ", http_get=fake_http)
    got = hp.lookup("宁德时代")
    check("URL 带 keyword 参数", "keyword=" in seen["url"] and "%E5%AE%81" in seen["url"], seen["url"][:100])
    check("★ Authorization: APPCODE xxx", seen["headers"].get("Authorization") == "APPCODE APPCODE123",
          str(seen["headers"].get("Authorization")))
    check("解析成功 + source 标注", got is not None and got.legal_rep == "曾毓群" and "阿里云" in got.source)
    check("source_url 记录接口 URL", got.source_url == seen["url"])

    tp = HttpRegistryProvider(name="天眼查", endpoint="https://open.api.tianyancha.com/services/open/ic/baseinfoV2/2.0",
                              param="keyword", key="tok-abc", http_get=fake_http)
    tgot = tp.lookup("宁德时代")
    check("天眼查：Authorization 直接放 token", seen["headers"].get("Authorization") == "tok-abc")
    check("天眼查：解析成功", tgot is not None and tgot.legal_rep == "曾毓群")

    def boom(url, headers, timeout=15):
        raise RuntimeError("network down")

    hb = HttpRegistryProvider(name="x", endpoint="https://x/q", key="k", http_get=boom)
    check("HTTP 失败 → None（不抛）", hb.lookup("宁德时代") is None)

    def badjson(url, headers, timeout=15):
        return "<html>bad gateway</html>"

    hj = HttpRegistryProvider(name="x", endpoint="https://x/q", key="k", http_get=badjson)
    check("非 JSON → None（不抛）", hj.lookup("宁德时代") is None)

    check("env 空 → Mock（默认演示）", isinstance(build_registry_from_env({}), MockRegistryProvider))
    check("env off → None", build_registry_from_env({"REGISTRY_PROVIDER": "off"}) is None)
    e_ali = build_registry_from_env({"ALIYUN_REGISTRY_APPCODE": "abc", "ALIYUN_REGISTRY_URL": "https://x/q"})
    check("env 有阿里云 AppCode → HttpRegistryProvider", isinstance(e_ali, HttpRegistryProvider)
          and e_ali.auth_scheme == "APPCODE " and e_ali.key == "abc")
    e_tyc = build_registry_from_env({"TIANYANCHA_TOKEN": "tok"})
    check("env 有天眼查 token → HttpRegistryProvider（默认 baseinfoV2 URL）",
          isinstance(e_tyc, HttpRegistryProvider) and "baseinfoV2" in e_tyc.endpoint)
    check("aliyun 缺 URL → 退回 Mock", isinstance(build_registry_from_env({"REGISTRY_PROVIDER": "aliyun"}),
                                                 MockRegistryProvider))

    # ── 5. 集成：WebCompanyResearcher + registry ──
    print("\n[5] 集成：WebCompanyResearcher.lookup → enrich")
    llm_profile = {
        "found": True, "name": "泡泡玛特", "short_name": "泡泡玛特",
        "industry": "潮流文化娱乐·盲盒及IP衍生品", "company_type": "民营企业·港股上市",
        "city": "北京", "address": "", "founded": "2010-10-20",
        "employees_label": "4000余名员工", "reg_capital": "", "legal_rep": "王宁",
        "status": "", "website": "", "tags": ["潮玩"], "summary": "泡泡玛特。",
        "sources": ["https://m.baike.com/x"],
    }
    llm = FakeLLM(json.dumps(llm_profile, ensure_ascii=False))

    def search_fn(q):
        return ([SearchResult("泡泡玛特", "https://m.baike.com/x", "泡泡玛特是潮流玩具公司", "m.baike.com")], "")

    def fetch_fn(url):
        return ("<html><body>" + "泡泡玛特是中国的潮流文化娱乐公司，主营盲盒与 IP 衍生品。" * 6 + "</body></html>")

    wr = WebCompanyResearcher(llm=llm, search_fn=search_fn, fetch_fn=fetch_fn, registry=MockRegistryProvider())
    p = wr.lookup("泡泡玛特")
    check("集成：注册资本被工商补全", p is not None and "20000" in (p.get("reg_capital") or ""), str(p)[:100])
    check("集成：credit_code / enriched_by", p.get("credit_code") == "911101055636846881" and p.get("enriched_by"))
    check("集成：industry 仍是 LLM 值", p.get("industry") == "潮流文化娱乐·盲盒及IP衍生品")

    wr0 = WebCompanyResearcher(llm=llm, search_fn=search_fn, fetch_fn=fetch_fn)   # 不接 registry
    p0 = wr0.lookup("泡泡玛特")
    check("不接 registry → 注册资本仍为空（对照）", p0 is not None and not p0.get("reg_capital"))

    wr_s = WebCompanyResearcher(llm=FakeLLM("{}"), search_fn=lambda q: ([], ""), fetch_fn=fetch_fn,
                                registry=MockRegistryProvider())
    ps = wr_s.lookup("泡泡玛特")
    check("搜索全空 → 工商数据兜底", ps is not None and ps["name"] == "北京泡泡玛特文化创意有限公司"
          and ps["legal_rep"] == "王宁", str(ps)[:80])

    class BadReg:
        def lookup(self, name):
            raise RuntimeError("registry down")

    wr_b = WebCompanyResearcher(llm=llm, search_fn=search_fn, fetch_fn=fetch_fn, registry=BadReg())
    pb = wr_b.lookup("泡泡玛特")
    check("registry 抛错 → 不崩溃，原档案照常", pb is not None and pb.get("name") == "泡泡玛特")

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
