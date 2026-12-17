"""智能销售 Agent 场景 —— 售前 / 售中 / 售后（杭州实习项目的公开复刻）。

★ 为什么有这一层
    杭州实习做的「智能销售 Agent」是真实业务、公司代码不能开源。
    05 的默认示例是虚构的技术支持工单；这里把**同一个引擎**（Graph 路由 →
    专家 → 校验 → 记忆）套上**虚构的销售场景** —— 售前 / 售中 / 售后 ——
    对应实习项目的三条业务线。

    虚构产品：云客通（面向连锁零售 / 教培的智能营销 SaaS）
    全部数据均为虚构，不来自任何真实公司。

用法：
    from router_agent.sales import SalesOrchestrator, default_sales_kb
    orch = SalesOrchestrator(llm, default_sales_kb())
    state = orch.handle("你们的套餐怎么收费？", customer="王总")
    state.route  # 'presale'
"""
from __future__ import annotations

from .experts import ExpertBase, ExpertConfig
from .knowledge import Doc, KnowledgeBase
from .orchestrator import RouterOrchestrator
from .tools import make_ask_user_tool, ToolRegistry
from .company import MockCompanyProvider, make_company_lookup_tool

# ──────────────────────────────────────────────────────────────────────
#  路由表
# ──────────────────────────────────────────────────────────────────────
SALES_ROUTES = ("presale", "insale", "aftersale", "fallback")

SALES_ROUTE_LABELS = {
    "presale": "售前咨询",
    "insale": "售中推进",
    "aftersale": "售后支持",
    "fallback": "通用兜底",
}

SALES_SYSTEM = """你是「智能销售 Agent」的总指挥官。把客户的话归到下面四类之一：
- presale：售前咨询 —— 产品功能、套餐价格、免费试用、竞品对比、安全合规
- insale：售中推进 —— 报价折扣、合同条款、付款开票、下单开通、实施周期、培训验收
- aftersale：售后支持 —— 使用问题、故障报错、账号权限、续费升级、退款投诉
- fallback：信息不足、与业务无关、或不属于以上任何一类

只输出一个 JSON 对象，不要任何解释：
{"route": "presale|insale|aftersale|fallback",
  "confidence": 0.0 到 1.0,
  "reason": "一句话说明依据",
  "need_clarify": true 或 false}

判断规则：
1. 问价格/套餐/功能/试用/对比/安全 → presale
2. 问合同/付款/开票/开通/交付/培训/验收 → insale
3. 报故障、问怎么用、账号权限、续费退款投诉 → aftersale
4. 信息不足（比如只有"你好"、"想了解一下"）→ fallback 且 need_clarify=true
5. 拿不准就给低 confidence，不要硬猜
"""


# ──────────────────────────────────────────────────────────────────────
#  知识库（虚构「云客通」产品，24 篇）
# ──────────────────────────────────────────────────────────────────────
SALES_DOCS: list[Doc] = [
    # ---------- 售前 presale ----------
    Doc("sale-pa-01", "产品定位与核心功能",
        "云客通是面向连锁零售和教培行业的智能营销 SaaS 平台。五大核心模块：线索管理、会员运营、"
        "营销自动化、企微 SCRM、经营看板。SaaS 版开箱即用；客户数据可按门店 / 区域做权限隔离。",
        "presale", "产品手册 §1.1"),
    Doc("sale-pa-02", "套餐与定价",
        "云客通套餐怎么收费？按年付费，分三档：基础版 3,980 元/年（10 个坐席、2 万会员）；"
        "专业版 9,800 元/年（30 个坐席、10 万会员）；旗舰版 25,800 元/年（100 个坐席、50 万会员，"
        "含专属客户成功经理）。年付 9 折、两年付 8.5 折；超出坐席按 300 元/坐席/年 加购。"
        "以上为 SaaS 版官方价格，含标准技术支持；私有化部署需另报价。",
        "presale", "价格表 §1.1"),
    Doc("sale-pa-03", "免费试用政策",
        "新客户可申请 14 天全功能免费试用：最多 5 个坐席、1 万会员。试用到期后数据保留 30 天。"
        "申请方式：官网「免费试用」或联系销售。试用转正式无需重新录入数据，也不会自动扣费。",
        "presale", "试用协议 §1"),
    Doc("sale-pa-04", "与主要竞品对比",
        "与同类产品相比，云客通的差异点：① 企微 SCRM 与营销自动化原生一体；② 支持私有化部署；"
        "③ 同档价格约为竞品的 70%。短板：多语言与海外支付支持较弱，不适合出海团队。",
        "presale", "选型指南 §2"),
    Doc("sale-pa-05", "数据安全与合规",
        "云客通已通过等保三级；传输用 TLS 1.2+，存储用 AES-256 加密；支持数据本地化；"
        "每日全量备份保留 30 天；可签署 DPA 与保密协议。SaaS 数据存放在阿里云华东节点。",
        "presale", "安全白皮书 §1"),
    Doc("sale-pa-06", "客户案例与 ROI",
        "某连锁茶饮品牌（120 家门店）接入云客通后：会员复购率提升 18%，营销活动上线时间从 7 天"
        "缩短到 1 天，一年节省约 2.5 个人力。某教培机构用营销自动化把试听转化率提升了 22%。",
        "presale", "案例集 §1"),
    Doc("sale-pa-07", "部署方式",
        "云客通提供三种部署：SaaS 多租户（开箱即用，当天开通）、私有化部署（K8s，最低 3 台 8C16G）、"
        "混合部署（业务数据本地、AI 能力走云端）。私有化版本需另行报价。",
        "presale", "产品手册 §2.1"),
    Doc("sale-pa-08", "售前常见问题 FAQ",
        "FAQ：能否对接现有系统？开放标准 API，支持钉钉、企微、金蝶、用友。要不要 IT？SaaS 版不需要。"
        "数据归谁？归客户所有。能不能导出？支持随时导出 CSV。有没有培训？有。",
        "presale", "FAQ §1"),

    # ---------- 售中 insale ----------
    Doc("sale-in-01", "报价与折扣审批",
        "标准价见价格表。折扣审批：单笔 ≤10% 销售经理可批；10%–20% 需大客户总监；超过 20% 需 VP + 财务。"
        "报价单必须写明有效期（默认 14 天），不得口头承诺。",
        "insale", "销售政策 §2.1"),
    Doc("sale-in-02", "合同与条款",
        "标准合同为一年期服务协议。客户模板需法务审核（约 3 个工作日）。默认付款条款：签约后 5 个"
        "工作日内支付首款。可加入试运行条款（需审批）。",
        "insale", "合同模板 §1"),
    Doc("sale-in-03", "付款方式与开票",
        "对公转账 / 网银即可。支持分期：3-6-1（签约 30%、上线 60%、验收 10%）。开票：增值税专用发票"
        "（6% 技术服务费）或普票；收款后 5 个工作日内开出电子发票。",
        "insale", "财务流程 §1"),
    Doc("sale-in-04", "下单与开通流程",
        "收到合同盖章件 + 首款 → 需求确认（1 个工作日）→ 开通账号（1 个工作日）→ 初始化配置"
        "（2–3 个工作日）→ 客户验收。开通后系统会邮件发送管理员账号。",
        "insale", "交付手册 §1"),
    Doc("sale-in-05", "实施周期与上线排期",
        "SaaS 标准版 5–7 个工作日上线；含历史数据迁移再加 5 个工作日；私有化部署 4–6 周。"
        "排期从「首款到账 + 资料齐全」起算。",
        "insale", "交付手册 §2"),
    Doc("sale-in-06", "培训与交付",
        "交付含 2 次线上培训（管理员 2 小时、一线员工 2 小时）+ 操作手册 + 培训录屏。"
        "旗舰版另含 1 次现场培训。培训需在开通后 10 个工作日内完成。",
        "insale", "交付手册 §3"),
    Doc("sale-in-07", "验收标准",
        "验收标准：① 账号可登录；② 五大模块基础配置完成；③ 3 个常用业务场景跑通；④ 培训完成。"
        "客户签收验收单；若 5 个工作日内无反馈，视为验收通过。",
        "insale", "交付手册 §4"),
    Doc("sale-in-08", "增购与变更",
        "增购坐席按剩余月份折算（300 元/坐席/年 ÷ 12 × 剩余月数）；升级套餐补差价即可，"
        "下单当月生效；降级需等到期续约时办理。",
        "insale", "销售政策 §3"),

    # ---------- 售后 aftersale ----------
    Doc("sale-as-01", "账号与权限",
        "账号与登录：管理员在「设置 → 成员管理」添加成员，角色分管理员 / 主管 / 普通坐席。"
        "忘记密码：登录页「忘记密码」用绑定手机号验证重置；连续输错 5 次锁定 30 分钟。"
        "登录不上 / 登录页面一直转圈：① 先清浏览器缓存或用无痕窗口重试；② 确认网络能访问登录域名、"
        "未被企业防火墙拦截 WebSocket；③ 换一个账号试，判断是个别账号还是全员；④ 仍不行按 P1/P2 报障。",
        "aftersale", "帮助中心 §1"),
    Doc("sale-as-02", "常见使用问题",
        "客户导入：「客户 → 导入」，下载模板后上传（支持 xlsx / csv）。看不到数据：检查角色数据权限"
        "是否「仅自己负责」。活动暂停：「营销 → 活动列表 → 暂停」。单次导出上限 10 万行。",
        "aftersale", "FAQ §2"),
    Doc("sale-as-03", "故障报障与 SLA",
        "报障渠道：400 电话、在线工单、企微客服。SLA：P1 系统不可用 30 分钟响应 / 4 小时恢复；"
        "P2 主要功能受损 2 小时响应 / 24 小时恢复；P3 一般问题 24 小时响应 / 3 个工作日。",
        "aftersale", "SLA §1"),
    Doc("sale-as-04", "续费与到期",
        "到期前 30 天和 7 天会自动提醒。到期后账号转只读，数据保留 30 天。续费按原合同同价并享 9 折；"
        "到期超过 30 天未续费，数据将被归档。",
        "aftersale", "客户成功手册 §1"),
    Doc("sale-as-05", "升级套餐",
        "路径：「设置 → 订阅 → 升级」，按年补差价、即时生效。降级只能在到期续约时操作。"
        "升级后坐席与会员上限立即按新套餐生效。",
        "aftersale", "客户成功手册 §2"),
    Doc("sale-as-06", "退款与解约",
        "签约后 7 天内且未开通：可全额退款。已开通：按已使用月份退还剩余金额（扣 10% 手续费）。"
        "中途解约按已用月数 × 月单价（年价 ÷ 12）结算后退还余额。",
        "aftersale", "财务流程 §2"),
    Doc("sale-as-07", "数据导出与删除",
        "可在「数据 → 导出」随时导出 CSV。解约后可申请删除数据，15 个工作日内完成并出具删除证明。"
        "删除后不可恢复。",
        "aftersale", "安全白皮书 §2"),
    Doc("sale-as-08", "投诉与升级处理",
        "投诉 24 小时内响应。升级路径：客户成功经理 → 客户成功总监 → 分管副总。重大投诉 2 小时内上报。"
        "处理结果需在 3 个工作日内书面回复客户。",
        "aftersale", "客户成功手册 §3"),
]


def default_sales_kb() -> KnowledgeBase:
    """智能销售场景的知识库（24 篇虚构「云客通」文档）。"""
    return KnowledgeBase(SALES_DOCS)


# ──────────────────────────────────────────────────────────────────────
#  四个销售专家
# ──────────────────────────────────────────────────────────────────────
class PresaleExpert(ExpertBase):
    config = ExpertConfig(
        route="presale",
        persona="你是智能销售 Agent 的售前顾问，熟悉产品功能、套餐定价、试用政策、安全合规与竞品对比。",
        task="给出清晰的售前解答：先回答问题，再给可执行的下一步（如申请试用 / 预约演示）。价格一律引用官方口径。",
        keywords=("功能", "套餐", "价格", "试用", "对比"),
    )


class InsaleExpert(ExpertBase):
    config = ExpertConfig(
        route="insale",
        persona="你是智能销售 Agent 的售中顾问，熟悉报价折扣、合同条款、付款开票、下单开通与交付培训。",
        task="给出可执行的推进步骤与时限（谁在几个工作日内做什么）；涉及政策时引用原文。",
        keywords=("报价", "合同", "付款", "开通", "交付"),
    )


class AftersaleExpert(ExpertBase):
    config = ExpertConfig(
        route="aftersale",
        persona="你是智能销售 Agent 的售后支持专家，熟悉使用问题、故障报障、续费升级、退款与投诉处理。",
        task="先给最可能的原因 / 处理路径，再给验证或办理步骤；涉及 SLA 与政策时引用原文。",
        keywords=("故障", "续费", "退款", "账号", "权限"),
    )


class SalesFallbackExpert(ExpertBase):
    config = ExpertConfig(
        route="fallback",
        persona="你是智能销售 Agent 的通用客服。客户这句话信息不足，或不属于售前 / 售中 / 售后任何一类。",
        task="先用一句话请客户补充关键信息（想了解哪个阶段、哪款产品、遇到什么问题），再给出通用的自助指引。"
             "不要假装知道具体答案。",
        keywords=("补充", "确认", "信息"),
    )

    def retrieve(self, state) -> list:
        # 兜底专家不做定向检索：它的问题就是「不知道属于哪类」
        return []

    def make_registry(self) -> ToolRegistry:
        reg = ToolRegistry()
        reg.register(make_ask_user_tool())
        return reg


SALES_EXPERTS = {
    "presale": PresaleExpert,
    "insale": InsaleExpert,
    "aftersale": AftersaleExpert,
    "fallback": SalesFallbackExpert,
}


# ──────────────────────────────────────────────────────────────────────
#  编排器
# ──────────────────────────────────────────────────────────────────────
class SalesOrchestrator(RouterOrchestrator):
    """智能销售场景的编排器 —— 同一套图引擎，换路由表 / 专家 / 知识库。"""

    def __init__(
        self,
        llm,
        kb: KnowledgeBase | None = None,
        memory=None,
        config=None,
        company_provider: MockCompanyProvider | None = None,
        company_tools: list | None = None,
    ) -> None:
        self.company_provider = company_provider or MockCompanyProvider()
        # ★ v1.9.0：company_tools = 来自 MCP server 的 ToolSpec 列表（传入就用它，否则本地函数工具）
        extra = list(company_tools) if company_tools else [make_company_lookup_tool(self.company_provider)]
        super().__init__(
            llm,
            kb if kb is not None else default_sales_kb(),
            memory=memory,
            config=config,
            experts=SALES_EXPERTS,
            router_system=SALES_SYSTEM,
            route_labels=SALES_ROUTE_LABELS,
            extra_tools=extra,
        )


__all__ = [
    "SALES_ROUTES",
    "SALES_ROUTE_LABELS",
    "SALES_SYSTEM",
    "SALES_DOCS",
    "SALES_EXPERTS",
    "SalesOrchestrator",
    "default_sales_kb",
    "PresaleExpert",
    "InsaleExpert",
    "AftersaleExpert",
    "SalesFallbackExpert",
]
