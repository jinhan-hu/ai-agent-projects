"""工商登记信息补全 —— RegistryProvider 适配器（v1.8.0）。

为什么：联网搜索 + LLM 抽取拿不到稳定的「注册资本 / 法定代表人 / 统一社会信用代码」
→ 用持牌工商 API 补。选型结论见 `_work/uk-internship/05-工商API选型-20261217.md`：

  主选：阿里云市场「企业工商信息查询标准版」（¥5/100 次，APPCODE 鉴权，个人可购）
  备选：天眼查开放平台 baseinfoV2（¥0.20/次）；企查查 410（¥0.20/次）

统一接口：
    provider.lookup(company_name) -> RegistryRecord | None

环境变量（server 启动时 build_registry_from_env() 自动选）：
    REGISTRY_PROVIDER        auto(默认) | aliyun | tianyancha | mock | off
    ALIYUN_REGISTRY_APPCODE  阿里云市场 AppCode
    ALIYUN_REGISTRY_URL      商品详情里的请求地址（如 https://xxx.market.alicloudapi.com/...）
    ALIYUN_REGISTRY_PARAM    query 参数名（默认 keyword，以商品详情为准）
    TIANYANCHA_TOKEN         天眼查 token
    TIANYANCHA_URL           （默认 baseinfoV2 地址）
"""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from datetime import datetime, timezone

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

DEFAULT_TIANYANCHA_URL = "https://open.api.tianyancha.com/services/open/ic/baseinfoV2/2.0"

#: 工登记字段 → 各家 API 的字段别名（天眼查 / 阿里云市场 / 常见中文键）
_ALIASES = {
    "name": ("name", "companyName", "company_name", "entName", "企业名称"),
    "credit_code": ("creditCode", "credit_code", "unifiedSocialCreditCode", "统一社会信用代码", "uscc", "creditNo"),
    "legal_rep": ("legalPersonName", "legal_rep", "legalRepresentative", "法定代表人", "operName", "legalPerson"),
    "reg_capital": ("regCapital", "reg_capital", "registeredCapital", "注册资本"),
    "founded": ("estiblishTime", "establishDate", "founded", "成立日期", "regDate", "establishedTime", "regTime"),
    "address": ("regLocation", "address", "注册地址", "dom", "regAddress"),
    "company_type": ("companyOrgType", "company_type", "企业类型", "entityType", "orgType"),
    "status": ("regStatus", "status", "登记状态", "经营状态", "opStatus"),
    "industry": ("industry", "industryName", "所属行业", "category"),
    "employees": ("socialStaffNum", "staffNum", "参保人数", "employeesNum"),
}

#: 工商登记是权威来源的字段 —— enrich 时用 registry 值覆盖
REGISTRY_WINS = ("legal_rep", "reg_capital", "credit_code", "founded", "address", "company_type", "status")


@dataclass
class RegistryRecord:
    name: str = ""
    credit_code: str = ""
    legal_rep: str = ""
    reg_capital: str = ""
    founded: str = ""
    address: str = ""
    company_type: str = ""
    status: str = ""
    industry: str = ""
    employees: str = ""
    source: str = ""
    source_url: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def _norm(s: str | None) -> str:
    """归一化公司名：去空白、全角括号 → 半角。"""
    return (s or "").strip().replace(" ", "").replace("（", "(").replace("）", ")")


def _first(d: dict, key: str):
    """按别名列表从 dict 里取第一个非空值。"""
    for a in _ALIASES.get(key, ()):
        v = d.get(a)
        if v not in (None, "", [], {}):
            if isinstance(v, list):
                v = v[0] if v else ""
            return v
    return ""


def _fmt_founded(v) -> str:
    """时间戳（天眼查 estiblishTime 是毫秒）→ YYYY-MM-DD；其它原样。"""
    if isinstance(v, (int, float)) or (isinstance(v, str) and v.isdigit() and len(v) >= 10):
        try:
            n = float(v)
            if n > 1e11:            # 毫秒
                n /= 1000.0
            return datetime.fromtimestamp(n, tz=timezone.utc).strftime("%Y-%m-%d")
        except Exception:  # noqa: BLE001
            return str(v)
    return str(v)


def _find_company_dict(payload: dict) -> dict | None:
    """在可能的信封（data / result / result.data …）里找带工商字段的 dict。"""
    cands: list[dict] = [payload]
    for k in ("data", "result", "resultData", "body"):
        v = payload.get(k)
        if isinstance(v, dict):
            cands.append(v)
            for k2 in ("result", "data", "list", "items"):
                v2 = v.get(k2)
                if isinstance(v2, dict):
                    cands.append(v2)
                elif isinstance(v2, list) and v2 and isinstance(v2[0], dict):
                    cands.append(v2[0])
        elif isinstance(v, list) and v and isinstance(v[0], dict):
            cands.append(v[0])
    best, best_score = None, 0
    for c in cands:
        if not isinstance(c, dict):
            continue
        score = sum(1 for k in ("legal_rep", "credit_code", "reg_capital", "founded", "address",
                                "company_type", "status", "industry") if _first(c, k))
        if score > best_score:
            best, best_score = c, score
    return best


def parse_registry_payload(payload, fallback_name: str = "") -> RegistryRecord | None:
    """把（阿里云市场 / 天眼查 / 通用）响应转成 RegistryRecord；失败 → None。"""
    if not isinstance(payload, dict):
        return None
    # 常见错误信封
    for ck in ("error_code", "errorCode", "errcode"):
        if ck in payload and str(payload[ck]) not in ("0", "200"):
            return None
    code = payload.get("code")
    if code is not None and str(code) not in ("0", "200", "success", "ok"):
        return None
    cand = _find_company_dict(payload)
    if cand is None:
        return None
    rec = RegistryRecord(
        name=str(_first(cand, "name") or fallback_name),
        credit_code=str(_first(cand, "credit_code") or ""),
        legal_rep=str(_first(cand, "legal_rep") or ""),
        reg_capital=str(_first(cand, "reg_capital") or ""),
        founded=_fmt_founded(_first(cand, "founded")),
        address=str(_first(cand, "address") or ""),
        company_type=str(_first(cand, "company_type") or ""),
        status=str(_first(cand, "status") or ""),
        industry=str(_first(cand, "industry") or ""),
        employees=str(_first(cand, "employees") or ""),
    )
    # 一个工商字段都没有 → 认为没命中（防止把「未找到」的空壳当结果）
    if not any([rec.legal_rep, rec.reg_capital, rec.credit_code, rec.founded, rec.address, rec.status]):
        return None
    return rec


# ──────────────────────────────────────────────────────────────────────
#  Provider：Mock（演示）/ HTTP（阿里云市场 · 天眼查）
# ──────────────────────────────────────────────────────────────────────
class MockRegistryProvider:
    """本地演示数据（真实公开工商信息摘录）—— 没有 API key 时也能看 enrich 效果。"""

    name = "工商登记 API · Mock（演示数据）"
    source = "演示工商数据（公开信息摘录 · 非实时）"

    ALIASES = {
        "泡泡玛特": "北京泡泡玛特文化创意有限公司",
        "宁德时代": "宁德时代新能源科技股份有限公司",
        "比亚迪": "比亚迪股份有限公司",
        "美的": "美的集团股份有限公司",
        "美的集团": "美的集团股份有限公司",
        "海康威视": "杭州海康威视数字技术股份有限公司",
        "海康": "杭州海康威视数字技术股份有限公司",
        "科大讯飞": "科大讯飞股份有限公司",
        "三一重工": "三一重工股份有限公司",
        "农夫山泉": "农夫山泉股份有限公司",
        "顺丰": "顺丰控股股份有限公司",
        "顺丰控股": "顺丰控股股份有限公司",
        "永辉超市": "永辉超市股份有限公司",
        "永辉": "永辉超市股份有限公司",
        "伊利": "内蒙古伊利实业集团股份有限公司",
        "伊利股份": "内蒙古伊利实业集团股份有限公司",
    }

    def __init__(self, records: list[RegistryRecord] | None = None,
                 aliases: dict[str, str] | None = None) -> None:
        self._records = list(records if records is not None else DEMO_RECORDS)
        self._aliases = dict(aliases if aliases is not None else self.ALIASES)

    def all(self) -> list[RegistryRecord]:
        return list(self._records)

    def lookup(self, company_name: str) -> RegistryRecord | None:
        q = _norm(company_name)
        if not q:
            return None
        for r in self._records:
            if _norm(r.name) == q:
                return r
        target = _norm(self._aliases.get(company_name.strip(), ""))
        if target:
            for r in self._records:
                if _norm(r.name) == target:
                    return r
        # 去掉「股份有限公司 / 有限公司」后缀再试一次
        for suf in ("股份有限公司", "有限责任公司", "有限公司"):
            if q.endswith(suf) and len(q) > len(suf):
                return self.lookup(q[: -len(suf)])
        return None


class HttpRegistryProvider:
    """配置驱动的工商 API 客户端（阿里云市场 APPCODE / 天眼查 token 都能用）。"""

    def __init__(self, *, name: str, endpoint: str, param: str = "keyword", key: str = "",
                 auth_header: str = "Authorization", auth_scheme: str = "",
                 timeout: int = 15, http_get=None) -> None:
        self.name = name
        self.endpoint = endpoint
        self.param = param
        self.key = key
        self.auth_header = auth_header
        self.auth_scheme = auth_scheme
        self.timeout = timeout
        self._http_get = http_get or _http_get

    def lookup(self, company_name: str) -> RegistryRecord | None:
        q = (company_name or "").strip()
        if not q or not self.endpoint:
            return None
        sep = "&" if "?" in self.endpoint else "?"
        url = self.endpoint + sep + urllib.parse.urlencode({self.param: q})
        headers = {"User-Agent": UA, "Accept": "application/json"}
        if self.auth_header and self.key:
            headers[self.auth_header] = (self.auth_scheme + self.key).strip()
        try:
            text = self._http_get(url, headers, self.timeout)
            data = json.loads(text) if isinstance(text, (str, bytes)) else text
        except Exception:  # noqa: BLE001
            return None
        rec = parse_registry_payload(data, fallback_name=q)
        if rec is not None:
            rec.source = rec.source or self.name
            rec.source_url = rec.source_url or url
        return rec


def _http_get(url: str, headers: dict, timeout: int = 15) -> str:
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(500_000).decode("utf-8", "ignore")


def build_registry_from_env(env=None):
    """按环境变量选 Provider：有 key → 真 API；没有 → mock；off → 关闭。"""
    e = os.environ if env is None else env
    kind = (e.get("REGISTRY_PROVIDER") or "auto").strip().lower()
    appcode = (e.get("ALIYUN_REGISTRY_APPCODE") or "").strip()
    tyc = (e.get("TIANYANCHA_TOKEN") or "").strip()
    if kind in ("off", "none", "0", "false"):
        return None
    if kind in ("", "auto"):
        if appcode:
            kind = "aliyun"
        elif tyc:
            kind = "tianyancha"
        else:
            return MockRegistryProvider()
    if kind == "mock":
        return MockRegistryProvider()
    if kind == "aliyun":
        url = (e.get("ALIYUN_REGISTRY_URL") or "").strip()
        if not appcode or not url:
            return MockRegistryProvider()
        return HttpRegistryProvider(
            name="阿里云市场 · 企业工商信息查询",
            endpoint=url,
            param=(e.get("ALIYUN_REGISTRY_PARAM") or "keyword").strip(),
            key=appcode,
            auth_scheme="APPCODE ",
        )
    if kind == "tianyancha":
        if not tyc:
            return MockRegistryProvider()
        return HttpRegistryProvider(
            name="天眼查开放平台 · 企业基本信息 baseinfoV2",
            endpoint=(e.get("TIANYANCHA_URL") or DEFAULT_TIANYANCHA_URL).strip(),
            param=(e.get("TIANYANCHA_PARAM") or "keyword").strip(),
            key=tyc,
            auth_scheme="",
        )
    return MockRegistryProvider()


# ──────────────────────────────────────────────────────────────────────
#  enrich：把工商字段合进公司档案
# ──────────────────────────────────────────────────────────────────────
def enrich_company(profile: dict | None, record: RegistryRecord | None) -> dict:
    """工商登记字段合进档案：权威字段用 registry 覆盖；保留 LLM 的其它字段。"""
    out = dict(profile or {})
    if record is None:
        return out
    for k in REGISTRY_WINS:
        v = getattr(record, k, "") or ""
        if v:
            out[k] = v
    if record.name:
        out["name"] = record.name
    if record.industry and not (out.get("industry") or "").strip():
        out["industry"] = record.industry
    if record.employees and not (out.get("employees_label") or "").strip():
        out["employees_label"] = record.employees

    out["credit_code"] = record.credit_code or out.get("credit_code", "")
    out["enriched_by"] = record.source or "工商登记 API"
    src = (out.get("source") or "").strip()
    if "工商" not in src:
        out["source"] = (src + "；工商字段：工商登记 API 补全").strip("； ")
    if record.source_url:
        ss = list(out.get("sources") or [])
        if record.source_url not in ss:
            ss.append(record.source_url)
        out["sources"] = ss
    return out


def profile_from_registry(name: str, record: RegistryRecord) -> dict:
    """只有工商数据时（LLM 抽不到 / 搜索为空）拼一个最小档案。"""
    return {
        "name": record.name or name,
        "short_name": name,
        "industry": record.industry or "",
        "company_type": record.company_type or "",
        "city": record.address or "",
        "address": record.address or "",
        "founded": record.founded or "",
        "employees_label": record.employees or "",
        "reg_capital": record.reg_capital or "",
        "legal_rep": record.legal_rep or "",
        "status": record.status or "",
        "website": "",
        "tags": [],
        "summary": "",
        "sources": [record.source_url] if record.source_url else [],
        "source": record.source or "工商登记 API",
        "web": True,
        "credit_code": record.credit_code or "",
        "enriched_by": record.source or "工商登记 API",
    }


# ──────────────────────────────────────────────────────────────────────
#  演示数据（公开工商信息摘录 · 2026-12-17 搜到的）
# ──────────────────────────────────────────────────────────────────────
DEMO_RECORDS: list[RegistryRecord] = [
    RegistryRecord(
        name="北京泡泡玛特文化创意有限公司",
        credit_code="911101055636846881",
        legal_rep="王宁",
        reg_capital="20000 万元人民币（2 亿元）",
        founded="2010-10-20",
        address="北京市朝阳区望京东园四区13号楼-4至33层101内A座36层3606室",
        status="存续",
        industry="零售 / 潮流文化娱乐",
        source="演示工商数据（公开信息摘录 · 非实时）",
    ),
    RegistryRecord(
        name="宁德时代新能源科技股份有限公司",
        legal_rep="曾毓群",
        reg_capital="440339.4911 万元人民币（约 44.03 亿元）",
        founded="2011-12-16",
        address="福建省宁德市蕉城区漳湾镇新港路2号",
        status="存续",
        industry="电气机械和器材制造业",
        source="演示工商数据（公开信息摘录 · 非实时）",
    ),
    RegistryRecord(
        name="比亚迪股份有限公司",
        legal_rep="王传福",
        reg_capital="约 91.17 亿元",
        founded="1995-02",
        address="广东省深圳市坪山区比亚迪路 3009 号",
        status="存续",
        industry="汽车制造业",
        source="演示工商数据（公开信息摘录 · 非实时）",
    ),
    RegistryRecord(
        name="美的集团股份有限公司",
        credit_code="91440606722473344C",
        legal_rep="方洪波",
        reg_capital="76.76 亿元",
        founded="2000-04-07",
        address="广东省佛山市顺德区北滘镇美的大道6号美的总部大楼",
        status="存续",
        industry="电气机械和器材制造业",
        source="演示工商数据（公开信息摘录 · 非实时）",
    ),
    RegistryRecord(
        name="杭州海康威视数字技术股份有限公司",
        legal_rep="胡扬忠",
        reg_capital="91.65 亿元",
        founded="2001-11-30",
        address="浙江省杭州市滨江区阡陌路555号",
        status="存续",
        industry="计算机、通信和其他电子设备制造业",
        source="演示工商数据（公开信息摘录 · 非实时）",
    ),
    RegistryRecord(
        name="科大讯飞股份有限公司",
        legal_rep="刘庆峰",
        reg_capital="23.12 亿元",
        founded="1999-12-30",
        address="合肥市高新开发区望江西路666号",
        status="存续",
        industry="软件和信息技术服务业",
        source="演示工商数据（公开信息摘录 · 非实时）",
    ),
    RegistryRecord(
        name="三一重工股份有限公司",
        credit_code="91110000616800612P",
        legal_rep="向文波",
        reg_capital="91.95 亿元",
        founded="1994-11-22",
        address="北京市昌平区北清路8号6幢5楼",
        status="存续",
        industry="专用设备制造业",
        source="演示工商数据（公开信息摘录 · 非实时）",
    ),
    RegistryRecord(
        name="农夫山泉股份有限公司",
        legal_rep="钟睒睒",
        reg_capital="约 11.25 亿元",
        founded="1996-09-26",
        address="浙江省杭州市",
        status="存续",
        industry="酒、饮料和精制茶制造业",
        source="演示工商数据（公开信息摘录 · 非实时）",
    ),
    RegistryRecord(
        name="顺丰控股股份有限公司",
        legal_rep="王卫",
        reg_capital="50.39 亿元",
        founded="2003-05-22",
        address="广东省深圳市宝安区航城街道草围社区深圳机场航站四路1111号",
        status="存续",
        industry="邮政业",
        source="演示工商数据（公开信息摘录 · 非实时）",
    ),
    RegistryRecord(
        name="永辉超市股份有限公司",
        legal_rep="张轩松",
        reg_capital="90.75 亿元",
        founded="2001-04-13",
        address="福建省福州市西二环中路436号",
        status="存续",
        industry="零售业",
        source="演示工商数据（公开信息摘录 · 非实时）",
    ),
    RegistryRecord(
        name="内蒙古伊利实业集团股份有限公司",
        legal_rep="潘刚",
        reg_capital="63.66 亿元",
        founded="1993-06-04",
        address="内蒙古自治区呼和浩特市敕勒川乳业开发区伊利大街1号",
        status="存续",
        industry="食品制造业",
        source="演示工商数据（公开信息摘录 · 非实时）",
    ),
    RegistryRecord(
        name="耐克体育（中国）有限公司",
        credit_code="9132058571785883XA",
        legal_rep="MARY IRENE HUNTER",
        reg_capital="48530.75 万元人民币",
        founded="2005-09-02",
        address="江苏省太仓经济开发区广州西路88号",
        status="存续",
        industry="批发和零售业",
        source="演示工商数据（公开信息摘录 · 非实时）",
    ),
    RegistryRecord(
        name="阿里巴巴（中国）有限公司",
        credit_code="91330100799655058B",
        legal_rep="蒋芳",
        reg_capital="15460.5504 万美元",
        founded="2007-03-26",
        address="浙江省杭州市滨江区",
        status="存续",
        industry="软件和信息技术服务业",
        source="演示工商数据（公开信息摘录 · 非实时）",
    ),
]


__all__ = [
    "RegistryRecord", "MockRegistryProvider", "HttpRegistryProvider",
    "parse_registry_payload", "build_registry_from_env",
    "enrich_company", "profile_from_registry",
    "DEMO_RECORDS", "REGISTRY_WINS", "DEFAULT_TIANYANCHA_URL",
]
