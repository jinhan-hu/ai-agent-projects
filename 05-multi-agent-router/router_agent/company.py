"""公司信息查询 —— 演示版（本地 10 家中国公司档案）。

★ Demo：不联网、不需要 API key —— 数据是本地 fixture（公开资料整理，非实时工商信息）。
  真上线时把 MockCompanyProvider 换成 天眼查 / 企查查 等持牌 API 的 Provider 即可，
  上层（工具 / 专家 / 平台）接口不变。

用法：
    from router_agent.company import MockCompanyProvider, make_company_lookup_tool, format_company
    p = MockCompanyProvider()
    hit = p.lookup("宁德时代")
    tool = make_company_lookup_tool(p)
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

from .tools import ToolSpec

DEMO_SOURCE = "公开资料整理 · 演示数据（非实时工商信息，以国家企业信用信息公示系统为准）"


@dataclass
class CompanyProfile:
    """一家公司的公开档案（字段按销售常用口径）。"""

    name: str
    short_name: str
    aliases: tuple[str, ...]
    industry: str
    company_type: str          # 公司性质：民营/国有控股 · 上市地
    city: str
    address: str
    founded: str               # 成立时间
    employees: int             # 员工人数（约数）
    employees_label: str
    reg_capital: str           # 注册资本
    legal_rep: str             # 法定代表人
    status: str                # 经营状态
    website: str
    tags: tuple[str, ...]
    summary: str
    source: str = DEMO_SOURCE

    def to_dict(self) -> dict:
        d = asdict(self)
        d["aliases"] = list(self.aliases)
        d["tags"] = list(self.tags)
        return d


# ──────────────────────────────────────────────────────────────────────
#  10 家中国公司（公开资料整理 · 演示数据）
# ──────────────────────────────────────────────────────────────────────
COMPANIES: list[CompanyProfile] = [
    CompanyProfile(
        name="宁德时代新能源科技股份有限公司",
        short_name="宁德时代",
        aliases=("CATL", "宁德时代新能源"),
        industry="新能源 / 动力电池",
        company_type="民营企业 · 创业板上市（300750）",
        city="福建宁德",
        address="福建省宁德市蕉城区漳湾镇新港路 2 号",
        founded="2011-12-16",
        employees=131988,
        employees_label="131,988 人（2024 年报）",
        reg_capital="44.03 亿元",
        legal_rep="曾毓群",
        status="存续（在营）",
        website="www.catl.com",
        tags=("动力电池", "储能", "新能源"),
        summary="全球动力电池龙头，2018 年创业板上市；主营动力电池与储能系统。",
    ),
    CompanyProfile(
        name="比亚迪股份有限公司",
        short_name="比亚迪",
        aliases=("BYD",),
        industry="汽车 / 新能源",
        company_type="民营企业 · A+H 两地上市（002594 / 01211.HK）",
        city="广东深圳",
        address="广东省深圳市坪山区比亚迪路 3009 号",
        founded="1995-02",
        employees=900000,
        employees_label="约 90 万人（2024，公开报道）",
        reg_capital="约 91.17 亿元",
        legal_rep="王传福",
        status="存续（在营）",
        website="www.byd.com",
        tags=("新能源汽车", "动力电池", "电子代工"),
        summary="新能源汽车与动力电池龙头，业务覆盖汽车、电池、电子代工与轨道交通。",
    ),
    CompanyProfile(
        name="美的集团股份有限公司",
        short_name="美的",
        aliases=("美的集团", "Midea"),
        industry="家电 / 智能制造",
        company_type="民营企业 · A+H 两地上市（000333 / 00300.HK）",
        city="广东佛山",
        address="广东省佛山市顺德区北滘镇美的大道 6 号美的总部大楼",
        founded="2000-04-07",
        employees=198613,
        employees_label="198,613 人（2024）",
        reg_capital="76.76 亿元",
        legal_rep="方洪波",
        status="存续（在营）",
        website="www.midea.com",
        tags=("家电", "工业技术", "机器人"),
        summary="多品类家电与工业技术集团（美的、小天鹅、库卡等品牌）。",
    ),
    CompanyProfile(
        name="杭州海康威视数字技术股份有限公司",
        short_name="海康威视",
        aliases=("HIKVISION", "海康"),
        industry="智能物联 / 安防",
        company_type="国有控股 · A股上市（002415）",
        city="浙江杭州",
        address="浙江省杭州市滨江区阡陌路 555 号",
        founded="2001-11-30",
        employees=59689,
        employees_label="59,689 人（2025 半年报）",
        reg_capital="91.65 亿元",
        legal_rep="胡扬忠",
        status="存续（在营）",
        website="www.hikvision.com",
        tags=("视频监控", "智能物联", "AI"),
        summary="全球视频监控与智能物联龙头，实控人为中国电子科技集团。",
    ),
    CompanyProfile(
        name="科大讯飞股份有限公司",
        short_name="科大讯飞",
        aliases=("讯飞", "iFLYTEK"),
        industry="人工智能 / 智能语音",
        company_type="民营企业 · A股上市（002230）",
        city="安徽合肥",
        address="安徽省合肥市高新开发区望江西路 666 号",
        founded="1999-12-30",
        employees=16818,
        employees_label="16,818 人（最新年报）",
        reg_capital="23.12 亿元",
        legal_rep="刘庆峰",
        status="存续（在营）",
        website="www.iflytek.com",
        tags=("智能语音", "大模型", "智慧教育"),
        summary="智能语音与人工智能龙头，星火大模型；教育、医疗、办公等场景。",
    ),
    CompanyProfile(
        name="三一重工股份有限公司",
        short_name="三一重工",
        aliases=("三一", "SANY"),
        industry="工程机械",
        company_type="民营企业 · A股上市（600031）",
        city="北京",
        address="北京市昌平区北清路 8 号 6 幢 5 楼",
        founded="1994-11-22",
        employees=25363,
        employees_label="25,363 人（2024）",
        reg_capital="91.95 亿元",
        legal_rep="向文波",
        status="存续（在营）",
        website="www.sanygroup.com",
        tags=("工程机械", "挖掘机", "混凝土机械"),
        summary="工程机械龙头，挖掘机、混凝土机械、起重机械等。",
    ),
    CompanyProfile(
        name="农夫山泉股份有限公司",
        short_name="农夫山泉",
        aliases=("Nongfu Spring",),
        industry="食品饮料",
        company_type="民营企业 · 港股上市（09633.HK）",
        city="浙江杭州",
        address="浙江省杭州市",
        founded="1996-09-26",
        employees=20000,
        employees_label="约 2 万人（公开资料）",
        reg_capital="约 11.25 亿元",
        legal_rep="钟睒睒",
        status="存续（在营）",
        website="www.nongfuspring.com",
        tags=("包装饮用水", "茶饮料", "果汁"),
        summary="包装饮用水与饮料龙头（农夫山泉、东方树叶、茶π 等）。",
    ),
    CompanyProfile(
        name="顺丰控股股份有限公司",
        short_name="顺丰",
        aliases=("顺丰控股", "顺丰速运", "SF"),
        industry="物流 / 快递",
        company_type="民营企业 · A股上市（002352）",
        city="广东深圳",
        address="广东省深圳市宝安区航城街道草围社区深圳机场航站四路 1111 号",
        founded="2003-05-22",
        employees=170000,
        employees_label="约 17 万人（公开资料）",
        reg_capital="50.39 亿元",
        legal_rep="王卫",
        status="存续（在营）",
        website="www.sf-express.com",
        tags=("快递", "快运", "供应链"),
        summary="综合物流服务商：时效快递、快运、冷运、同城急送、供应链。",
    ),
    CompanyProfile(
        name="永辉超市股份有限公司",
        short_name="永辉超市",
        aliases=("永辉",),
        industry="连锁零售 / 超市",
        company_type="民营企业 · A股上市（601933）",
        city="福建福州",
        address="福建省福州市西二环中路 436 号",
        founded="2001-04-13",
        employees=79224,
        employees_label="79,224 人（2024）",
        reg_capital="90.75 亿元",
        legal_rep="张轩松",
        status="存续（在营）",
        website="www.yonghui.com.cn",
        tags=("超市", "生鲜", "连锁零售"),
        summary="以生鲜为特色的全国性连锁超市（永辉超市、Bravo 店等）。",
    ),
    CompanyProfile(
        name="内蒙古伊利实业集团股份有限公司",
        short_name="伊利",
        aliases=("伊利股份", "伊利集团"),
        industry="乳制品",
        company_type="民营企业 · A股上市（600887）",
        city="内蒙古呼和浩特",
        address="内蒙古自治区呼和浩特市敕勒川乳业开发区伊利大街 1 号",
        founded="1993-06-04",
        employees=63414,
        employees_label="63,414 人（2024）",
        reg_capital="63.66 亿元",
        legal_rep="潘刚",
        status="存续（在营）",
        website="www.yili.com",
        tags=("乳制品", "液态奶", "奶粉"),
        summary="亚洲乳业龙头，液态奶、奶粉、冷饮等全品类。",
    ),
]


class MockCompanyProvider:
    """本地 mock：按公司名 / 简称 / 别名查 10 家中国公司档案。"""

    name = "MockCompanyProvider（本地 10 家中国公司 · 演示）"

    def __init__(self, companies: list[CompanyProfile] | None = None) -> None:
        self._companies = list(companies if companies is not None else COMPANIES)

    def all(self) -> list[CompanyProfile]:
        return list(self._companies)

    def search(self, query: str) -> list[CompanyProfile]:
        """模糊查：全称 / 简称 / 别名（子串或反向包含）。"""
        q = (query or "").strip().lower()
        if not q:
            return []
        hits: list[tuple[int, CompanyProfile]] = []
        for c in self._companies:
            score = 0
            for k in (c.name, c.short_name, *c.aliases):
                kl = k.lower()
                if q == kl:
                    score = max(score, 100)
                elif q in kl or kl in q:
                    score = max(score, 60)
            if score:
                hits.append((score, c))
        hits.sort(key=lambda x: -x[0])
        return [c for _, c in hits]

    def lookup(self, name: str) -> CompanyProfile | None:
        hits = self.search(name)
        return hits[0] if hits else None


def format_company(c) -> str:
    """把公司档案（CompanyProfile 或 dict）格式化成给模型看的文本块。"""
    d = c.to_dict() if hasattr(c, "to_dict") else dict(c)
    g = d.get
    tags = g("tags") or []
    lines = [
        "【客户公司档案】",
        f"公司名称：{g('name') or '—'}（简称：{g('short_name') or '—'}）",
        f"统一社会信用代码：{g('credit_code') or '—'}",
        f"行业：{g('industry') or '—'}",
        f"公司性质：{g('company_type') or '—'}",
        f"注册地址：{g('address') or '—'}（{g('city') or '—'}）",
        f"成立时间：{g('founded') or '—'}",
        f"员工规模：{g('employees_label') or '—'}",
        f"注册资本：{g('reg_capital') or '—'}",
        f"法定代表人：{g('legal_rep') or '—'}",
        f"经营状态：{g('status') or '—'}",
        f"官网：{g('website') or '—'}",
        f"标签：{' / '.join(tags) or '—'}",
        f"简介：{g('summary') or '—'}",
        f"来源：{g('source') or ''}",
    ]
    sources = g("sources") or []
    if sources:
        lines.append("参考链接：" + " ; ".join(str(s) for s in sources[:5]))
    return "\n".join(lines)


def make_company_lookup_tool(provider: MockCompanyProvider) -> ToolSpec:
    """company_lookup 工具：模型自己决定要不要查客户公司。"""

    def _run(args: dict) -> str:
        query = str(args.get("query", "")).strip()
        if not query:
            return "（company_lookup 需要 query：公司名称）"
        hits = provider.search(query)
        if not hits:
            names = "、".join(c.short_name for c in provider.all())
            return (f"（未找到「{query}」的公司档案。演示库共 {len(provider.all())} 家：{names}。"
                    "可向客户确认公司全称，或如实说明演示库未收录。）")
        if len(hits) > 1:
            top = hits[0]
            others = "、".join(f"{c.short_name}（{c.name}）" for c in hits[1:4])
            return format_company(top) + f"\n（另有多家匹配：{others}；如不是请让用户确认全称）"
        return format_company(hits[0])

    return ToolSpec(
        name="company_lookup",
        description=(
            "按公司名称查询客户公司的公开工商档案（行业 / 公司性质 / 规模 / 地址 / 成立 / 注册资本 / 法定代表人 等）。\n"
            "① 客户提到自己的公司、或问「你们了解我们公司吗」时使用；\n"
            "② query 传公司全称或常见简称（如 宁德时代、比亚迪）；\n"
            "③ ★ 这是演示数据（本地 10 家中国公司），不是实时工商数据；查不到时如实说明。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "公司名称（全称或简称）"},
            },
            "required": ["query"],
        },
        func=_run,
    )


__all__ = [
    "DEMO_SOURCE",
    "CompanyProfile",
    "COMPANIES",
    "MockCompanyProvider",
    "format_company",
    "make_company_lookup_tool",
]
