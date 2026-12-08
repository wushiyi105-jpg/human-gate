from __future__ import annotations

import html
import json
from typing import Any

from . import domain

RISK_CLASS = {"low": "risk-low", "medium": "risk-medium", "high": "risk-high"}
STATUS_CLASS = {
    "pending": "status-pending",
    "review": "status-review",
    "approved": "status-approved",
    "rejected": "status-rejected",
}


def esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def layout(title: str, body: str, *, active: str = "") -> str:
    links = [
        ("/app", "决策台", "app"),
        ("/app/requests", "审批请求", "requests"),
        ("/app/ai", "AI 记录", "ai"),
        ("/app/settings/ai", "模型设置", "settings"),
        ("/help", "帮助", "help"),
    ]
    nav = "".join(
        f'<a class="nav-link{" active" if key == active else ""}" href="{href}">{label}</a>'
        for href, label, key in links
    )
    return f'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)} · Human Gate</title>
<style>
:root{{--ink:#182022;--ink-soft:#3d4645;--paper:#f4efe5;--card:#fffdf8;--line:#ded4c3;--muted:#776d60;--signal:#c25d17;--signal-soft:#f6e2cd;--green:#1d6b50;--green-soft:#e3f1e8;--red:#a82d24;--red-soft:#f8e2df;--amber:#9a6208;--amber-soft:#f7ecd1;--radius:14px}}
*{{box-sizing:border-box}} html{{background:var(--paper)}} body{{margin:0;color:var(--ink);font-family:"Noto Sans SC","PingFang SC","Microsoft YaHei",system-ui,sans-serif;background:radial-gradient(circle at 12% 0%,#fff9ee 0,transparent 32rem),var(--paper);line-height:1.55}}
a{{color:var(--signal);text-decoration:none}} a:hover{{text-decoration:underline}} .wrap{{max-width:1120px;margin:0 auto;padding:0 22px 56px}}
.topbar{{border-bottom:1px solid var(--line);background:#fbf7eecc;backdrop-filter:blur(8px)}} .topbar-inner{{max-width:1120px;margin:auto;padding:12px 22px;display:flex;gap:22px;align-items:center;justify-content:space-between}}
.brand{{display:flex;align-items:center;gap:10px;font-weight:800;letter-spacing:.02em;color:var(--ink)}} .brand-mark{{width:29px;height:29px;border:2px solid var(--ink);border-radius:8px 8px 2px 2px;display:grid;place-items:center;font-size:13px;background:var(--signal);color:#fff;transform:rotate(-2deg)}}
.brand small{{display:block;font-size:9px;letter-spacing:.18em;font-weight:600;color:var(--muted)}}
nav{{display:flex;gap:4px;flex-wrap:wrap;justify-content:flex-end}} .nav-link{{padding:8px 10px;border-radius:8px;color:var(--ink-soft);font-size:14px}} .nav-link.active{{background:var(--ink);color:#fff;text-decoration:none}}
h1,h2,h3{{line-height:1.2;margin:0 0 8px}} h1{{font-size:clamp(30px,5vw,52px);letter-spacing:-.035em}} h2{{font-size:23px;letter-spacing:-.02em}} h3{{font-size:16px}}
p{{margin:0 0 12px}} .muted{{color:var(--muted)}} .small{{font-size:13px}} .tiny{{font-size:11px;letter-spacing:.04em}} .mono{{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:12px;overflow-wrap:anywhere;word-break:break-all}}
.hero{{padding:54px 0 28px;display:grid;grid-template-columns:1.25fr .75fr;gap:34px;align-items:center}} .eyebrow{{font-size:11px;text-transform:uppercase;letter-spacing:.19em;color:var(--signal);font-weight:800;margin-bottom:12px}}
.hero p{{max-width:630px;font-size:17px;color:var(--ink-soft)}} .cta{{display:inline-flex;align-items:center;gap:8px;background:var(--ink);color:#fff;padding:12px 18px;border-radius:10px;margin:8px 8px 0 0;min-height:44px;font-weight:700}} .cta:hover{{background:#2b3636;text-decoration:none}}
.gate-art{{border:1px solid var(--line);background:linear-gradient(145deg,#fffdf8,#f0e7d8);border-radius:22px;padding:20px;box-shadow:12px 12px 0 #e8ddca;position:relative}} .gate-art:before{{content:"";position:absolute;inset:13px;border:1px dashed #cfbd9f;border-radius:14px;pointer-events:none}}
.gate-art .stamp{{font-size:10px;letter-spacing:.16em;color:var(--muted);margin-bottom:8px}} .gate-art .big{{font-size:30px;font-weight:800;line-height:1.1;margin:10px 0}} .gate-line{{display:flex;justify-content:space-between;align-items:center;border-top:1px solid var(--line);padding:12px 0;gap:8px}} .gate-line strong{{font-size:13px}} .gate-line span{{font-size:12px;color:var(--muted)}}
.grid{{display:grid;gap:16px}} .grid-2{{grid-template-columns:1.45fr .8fr}} .grid-3{{grid-template-columns:repeat(3,1fr)}} .stack{{display:grid;gap:12px}} .grid>*,.detail-grid>*{{min-width:0}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:var(--radius);padding:20px;box-shadow:0 8px 20px #4b3f2a0a}} .card.tight{{padding:16px}} .card.dark{{background:var(--ink);color:#f9f4e9;border-color:var(--ink)}} .card.dark .muted{{color:#c8c0b4}}
.page-head{{display:flex;justify-content:space-between;gap:18px;align-items:flex-end;margin:34px 0 18px;min-width:0}} .page-head h1{{font-size:36px;overflow-wrap:anywhere}} .page-actions{{display:flex;flex-wrap:wrap;gap:8px;align-items:center;max-width:100%}}
.stat-row{{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin:18px 0}} .stat{{border:1px solid var(--line);background:#fffaf0;border-radius:12px;padding:12px 14px}} .stat b{{display:block;font-size:26px;line-height:1.1}} .stat span{{font-size:11px;color:var(--muted);letter-spacing:.05em}}
.request-card{{display:grid;grid-template-columns:54px 1fr auto;gap:12px;align-items:start;padding:16px;border:1px solid var(--line);border-radius:12px;background:var(--card);margin-bottom:10px;position:relative;overflow:hidden;min-width:0}} .request-card>*{{min-width:0}} .request-card:before{{content:"";position:absolute;left:0;top:0;bottom:0;width:5px;background:var(--muted)}} .request-card.risk-high:before{{background:var(--red)}} .request-card.risk-medium:before{{background:var(--amber)}} .request-card.risk-low:before{{background:var(--green)}} .request-title{{font-weight:750;color:var(--ink);font-size:16px}} .request-meta{{font-size:12px;color:var(--muted);display:flex;gap:10px;flex-wrap:wrap;margin-top:3px}} .request-body{{min-width:0}} .request-actions{{display:flex;gap:6px;align-items:center;flex-wrap:wrap;justify-content:flex-end}}
.badge{{display:inline-flex;align-items:center;min-height:24px;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:700;white-space:nowrap}} .status-pending{{background:var(--amber-soft);color:var(--amber)}} .status-review{{background:#e8e4f7;color:#49358a}} .status-approved{{background:var(--green-soft);color:var(--green)}} .status-rejected{{background:var(--red-soft);color:var(--red)}} .risk-low{{background:var(--green-soft);color:var(--green)}} .risk-medium{{background:var(--amber-soft);color:var(--amber)}} .risk-high{{background:var(--red-soft);color:var(--red)}}
.filters{{display:flex;gap:7px;flex-wrap:wrap;margin:12px 0 16px}} .chip{{padding:7px 11px;border:1px solid var(--line);border-radius:999px;background:#fffaf0;color:var(--ink-soft);font-size:12px}} .chip.active{{background:var(--ink);color:#fff;border-color:var(--ink)}}
label{{display:block;font-weight:650;font-size:13px;margin:12px 0 5px}} input,textarea,select{{display:block;width:100%;max-width:100%;padding:10px 11px;border:1px solid #cbbda9;border-radius:8px;background:#fffefb;color:var(--ink);font:inherit;min-height:42px}} textarea{{resize:vertical}} input:focus,textarea:focus,select:focus,a:focus-visible,button:focus-visible{{outline:3px solid #e99a4b;outline-offset:2px}}
.form-grid{{display:grid;grid-template-columns:1fr 1fr;gap:0 14px}} .form-grid .wide{{grid-column:1/-1}} button{{border:1px solid transparent;border-radius:8px;padding:9px 13px;min-height:44px;background:var(--signal);color:#fff;font:inherit;font-weight:700;cursor:pointer}} button:hover{{filter:brightness(.95)}} button.secondary{{background:#e9e0d2;color:var(--ink)}} button.dark{{background:var(--ink)}} button.reject{{background:var(--red)}} button.small{{min-height:34px;padding:6px 10px;font-size:12px}}
.notice{{border-left:4px solid var(--signal);background:var(--signal-soft);padding:10px 13px;border-radius:0 8px 8px 0;margin:12px 0}} .notice.error{{border-color:var(--red);background:var(--red-soft)}} .notice.ok{{border-color:var(--green);background:var(--green-soft)}}
.detail-grid{{display:grid;grid-template-columns:1.5fr .9fr;gap:16px;align-items:start}} .meta-list{{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin:12px 0}} .meta-list div{{border-top:1px solid var(--line);padding-top:8px}} .meta-list span{{display:block;font-size:11px;color:var(--muted)}} .meta-list b{{font-size:14px;overflow-wrap:anywhere}}
pre{{white-space:pre-wrap;overflow-wrap:anywhere;word-break:break-word;background:#202a2b;color:#f4eddf;border-radius:10px;padding:14px;font-size:12px;line-height:1.6;max-height:420px;overflow:auto}}
.check{{display:flex;gap:10px;align-items:flex-start;padding:9px 0;border-bottom:1px solid #eee5d8}} .check:last-child{{border-bottom:0}} .dot{{width:9px;height:9px;border-radius:50%;margin-top:6px;flex:none;background:var(--green)}} .check.warn .dot{{background:var(--amber)}} .check.block .dot{{background:var(--red)}} .check b{{font-size:13px}} .check p{{font-size:12px;color:var(--muted);margin:1px 0 0}}
.timeline{{border-left:2px solid #dacdb9;margin-left:6px;padding-left:16px}} .event{{position:relative;padding:0 0 14px}} .event:before{{content:"";position:absolute;left:-21px;top:5px;width:8px;height:8px;border-radius:50%;background:var(--signal);border:2px solid var(--card)}} .event b{{font-size:12px}} .event p{{font-size:12px;color:var(--muted);margin:1px 0}}
.ai-grid{{display:grid;grid-template-columns:1fr 1fr;gap:12px}} .ai-grid>div{{min-width:0}} .ai-grid>div:last-child{{grid-column:1/-1}} .ai-form button{{width:100%;background:#2c3a39;font-size:12px}} .ai-form .hint{{font-size:11px;color:var(--muted);min-height:42px;margin:3px 0 0}}
.empty{{border:1px dashed #cdbfa9;border-radius:12px;padding:28px;text-align:center;color:var(--muted);background:#fffaf1}} .empty strong{{display:block;color:var(--ink);margin-bottom:4px}}
.export{{display:flex;gap:8px;flex-wrap:wrap;align-items:center}} .footer{{margin-top:40px;padding-top:16px;border-top:1px solid var(--line);color:var(--muted);font-size:11px;display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap}}
.landing-section{{padding:24px 0}} .feature{{border-top:3px solid var(--ink);padding-top:12px}} .feature b{{display:block;margin-bottom:4px}}
@media(max-width:850px){{.hero,.grid-2,.grid-3,.detail-grid{{grid-template-columns:1fr}} .stat-row{{grid-template-columns:repeat(2,1fr)}} .topbar-inner{{align-items:flex-start}} .page-head{{align-items:flex-start;flex-direction:column}} .gate-art{{box-shadow:6px 6px 0 #e8ddca}}}}
@media(max-width:520px){{.wrap{{padding:0 14px 40px}} .topbar-inner{{padding:10px 14px;display:block}} .brand{{margin-bottom:8px}} nav{{justify-content:flex-start;gap:2px}} .nav-link{{font-size:12px;padding:7px 8px}} h1{{font-size:32px}} .page-head h1{{font-size:30px}} .form-grid,.stat-row{{grid-template-columns:1fr}} .request-card{{grid-template-columns:1fr;padding:14px}} .request-actions{{justify-content:flex-start}} .meta-list{{grid-template-columns:1fr 1fr}} .ai-grid{{grid-template-columns:1fr}} .ai-grid>div:last-child{{grid-column:auto}} .hero{{padding-top:32px}} .card{{padding:15px}} .footer{{display:block}}}}
@media(prefers-reduced-motion:reduce){{*{{scroll-behavior:auto!important;transition:none!important}}}}
</style></head><body>
<header class="topbar"><div class="topbar-inner"><a class="brand" href="/app"><span class="brand-mark">HG</span><span>Human Gate<small>HUMAN APPROVAL DESK</small></span></a><nav>{nav}</nav></div></header>
<main class="wrap">{body}<div class="footer"><span>Human Gate 0.4.0 · 本地审批工作台 · 作者：小米</span><span>决定由人做出，回执由系统封存。</span></div></main></body></html>'''


def status_badge(status: str) -> str:
    return f'<span class="badge {STATUS_CLASS.get(status, "status-pending")}">{esc(domain.STATUS_LABEL.get(status, status))}</span>'


def risk_badge(risk: str) -> str:
    return f'<span class="badge {RISK_CLASS.get(risk, "risk-medium")}">{esc(domain.RISK_POLICY.get(risk, {}).get("label", risk))}</span>'


def _notice(message: str, kind: str = "") -> str:
    if not message:
        return ""
    return f'<div class="notice {esc(kind)}">{esc(message)}</div>'


def landing() -> str:
    body = '''
<section class="hero"><div><div class="eyebrow">Approval infrastructure · 人工闸门</div>
<h1>让高风险动作<br>停在人这里。</h1>
<p>Human Gate 把客户邮件、批量触达和外部动作集中到一张决策台：按风险会签，记录每个批准与拒绝，关闭时封存可复核回执。</p>
<div><a class="cta" href="/app">进入决策台 <span aria-hidden="true">→</span></a><a class="cta" style="background:#fff;color:var(--ink);border:1px solid var(--line)" href="/app/requests/new">提交一个审批</a></div>
<p class="small muted" style="margin-top:14px">无需登录 · 本地 SQLite · AI 可选自带 Key</p></div>
<aside class="gate-art" aria-label="审批闸门示意"><div class="stamp">GATE / 1280 · 高风险</div><div class="big">续费提醒<br>批量发送</div>
<div class="gate-line"><strong>安全会签</strong><span>security-li · 已批准</span></div><div class="gate-line"><strong>业务负责人</strong><span>owner-wang · 待会签</span></div><div class="gate-line"><strong>触达规模</strong><span>120 位客户</span></div><div class="gate-line"><strong>回执</strong><span>关闭时生成 SHA-256</span></div></aside></section>
<section class="landing-section grid grid-3">
<div class="feature"><b>按风险分流</b><p class="small muted">低风险一人放行，中风险需要复核说明，高风险强制安全与业务双人会签。</p></div>
<div class="feature"><b>不是橡皮图章</b><p class="small muted">申请人与审批人分离，同一审批人不能重复会签，拒绝必须有理由。</p></div>
<div class="feature"><b>可复核的关闭</b><p class="small muted">每次决定保留独立摘要；关闭时生成可复核的内容摘要回执，可导出 JSON。它能比对内容是否一致，但不是签名，也不证明身份已认证。</p></div>
</section>
<section class="landing-section card"><div class="grid grid-2"><div><div class="eyebrow">Core model path</div><h2>模型形成审批包，程序校验来源，人做最终决定。</h2><p class="muted">模型读取请求、政策与核验材料，产出风险分析、待核验事项和可采用摘要；程序校验 run、请求、版本与包摘要后，由用户显式采用。手工摘要保留但独立标注为非模型。</p></div><div class="stack small"><div><b>审批分析包</b> · 风险、发现、待核验与摘要</div><div><b>程序校验</b> · run 归属、provider、摘要与版本</div><div><b>显式采用</b> · 用户确认后才写回正式产物</div><div><b>可追溯导出</b> · 模型/手工来源、包摘要与 run</div></div></div></section>'''
    return layout("人工审批闸门", body)


def workbench(items: list[dict[str, Any]], counts: dict[str, int], message: str = "", error: str = "") -> str:
    queue = [item for item in items if item["result"].get("status") in ("pending", "review")]
    recent = items[:6]
    queue_html = "".join(request_card(item) for item in queue[:5]) or empty("当前没有待处理的审批", "从新建审批开始，把动作送上闸门。")
    recent_html = "".join(request_card(item) for item in recent) or "<p class='muted small'>暂无历史记录。</p>"
    body = f'''<div class="page-head"><div><div class="eyebrow">Decision desk / 今日闸门</div><h1>决策台</h1><p class="muted">先看需要人做决定的对象，再看最近关闭的回执。</p></div><div class="page-actions"><a class="cta" href="/app/requests/new">新建审批</a></div></div>
{_notice(message, "ok")}{_notice(error, "error")}
<div class="stat-row"><div class="stat"><b>{counts["pending"] + counts["review"]}</b><span>待处理</span></div><div class="stat"><b>{counts["approved"]}</b><span>已放行</span></div><div class="stat"><b>{counts["rejected"]}</b><span>已拒绝</span></div><div class="stat"><b>{counts["requests"]}</b><span>全部请求</span></div></div>
<div class="grid grid-2"><section><div class="card"><h2>等待决定</h2><p class="muted small">按风险与最近更新排序。点开一个请求，查看证据、会签进度和回执。</p>{queue_html}</div>
<div class="card" style="margin-top:16px"><h2>最近记录</h2>{recent_html}</div></section>
<aside class="stack"><div class="card dark"><div class="eyebrow" style="color:#f0ae6f">Gate rule</div><h2>高风险必须双人会签</h2><p class="small" style="color:#d9d0c2">安全与业务负责人各批准一次。申请智能体不能自己批准，也不能用同一个审批人补第二次。</p><div class="mono" style="color:#f0ae6f">2 approvals · separation of duties</div></div>
<div class="card"><h3>AI 助手</h3><p class="small muted">核心审批分析包必须由 BYOK 模型生成；本地规则只做判断、解释、观察辅助，不产出正式模型包。预览确认后才会发送请求。</p><a class="small" href="/app/settings/ai">打开模型设置 →</a></div>
<div class="card"><h3>导出与回执</h3><p class="small muted">每个请求可导出完整 JSON；关闭后的回执是内容摘要，用于比对，不防篡改，也不表示身份已认证。</p></div></aside></div>'''
    return layout("决策台", body, active="app")


def request_card(item: dict[str, Any]) -> str:
    r = item["result"]
    return f'''<a class="request-card risk-{esc(r.get("risk", "medium"))}" href="/app/requests/{esc(item["id"])}" style="color:inherit;text-decoration:none">
<div class="mono muted" style="padding-top:2px">{esc(item["id"][:6])}</div><div class="request-body"><div class="request-title">{esc(r.get("action", "未命名审批"))}</div>
<div class="request-meta"><span>{esc(r.get("requester", ""))}</span><span>{esc(r.get("recipients", 0))} 人</span><span>{esc(r.get("template", ""))}</span><span>更新 {esc(str(item.get("updated_at") or item.get("created_at", ""))[:16].replace("T", " "))}</span></div></div>
<div class="request-actions">{risk_badge(r.get("risk", "medium"))}{status_badge(r.get("status", "pending"))}<span class="muted small">→</span></div></a>'''


def requests_page(
    items: list[dict[str, Any]], status_filter: str = "", query: str = "", message: str = "", error: str = ""
) -> str:
    chips = [("", "全部"), ("pending", "待审批"), ("review", "会签中"), ("approved", "已放行"), ("rejected", "已拒绝")]
    filters = "".join(
        f'<a class="chip{" active" if status_filter == value else ""}" href="/app/requests?status={value}">{label}</a>'
        for value, label in chips
    )
    rows = "".join(request_card(item) for item in items) or empty("没有符合条件的审批", "换一个筛选条件，或新建一个审批请求。")
    body = f'''<div class="page-head"><div><div class="eyebrow">Approval register</div><h1>审批请求</h1><p class="muted">按业务动作、风险与关闭状态查看全部请求。</p></div><a class="cta" href="/app/requests/new">新建审批</a></div>
{_notice(message, "ok")}{_notice(error, "error")}
<div class="card tight"><form method="get" action="/app/requests" style="display:flex;gap:8px;flex-wrap:wrap"><input name="q" value="{esc(query)}" placeholder="搜索动作、申请人或模板" style="flex:1;min-width:220px"><button type="submit">搜索</button></form><div class="filters">{filters}</div>{rows}</div>'''
    return layout("审批请求", body, active="requests")


def new_page(values: dict[str, Any] | None = None, error: str = "") -> str:
    values = values or {}
    fields = []
    for field in domain.FIELDS:
        name = field["name"]
        value = values.get(name, field.get("default", ""))
        required = " required" if field.get("required") else ""
        attrs = f'name="{esc(name)}"'
        if field.get("placeholder"):
            attrs += f' placeholder="{esc(field["placeholder"])}"'
        if field.get("maxlength"):
            attrs += f' maxlength="{int(field["maxlength"])}"'
        if field.get("min") is not None:
            attrs += f' min="{int(field["min"])}"'
        if field.get("max") is not None:
            attrs += f' max="{int(field["max"])}"'
        if field.get("type") == "textarea":
            control = f'<textarea {attrs} rows="5"{required}>{esc(value)}</textarea>'
        elif field.get("type") == "select":
            options = "".join(
                f'<option value="{esc(option)}"{" selected" if str(value or "high") == option else ""}>{esc(option)}</option>'
                for option in field.get("options", [])
            )
            control = f'<select {attrs}{required}>{options}</select>'
        else:
            control = f'<input {attrs} type="{esc(field.get("type", "text"))}" value="{esc(value)}"{required}>'
        wide = " wide" if field.get("type") == "textarea" else ""
        fields.append(f'<label class="{wide}">{esc(field["label"])}{control}</label>')
    body = f'''<div class="page-head"><div><div class="eyebrow">New gate / 提交</div><h1>新建审批</h1><p class="muted">把一个外部动作写清楚，系统会按风险生成会签路线。</p></div><a class="cta" style="background:#e9e0d2;color:var(--ink)" href="/app/requests">返回列表</a></div>
{_notice(error, "error")}<div class="grid grid-2"><div class="card"><form method="post" action="/requests/create"><div class="form-grid">{"".join(fields)}</div><button type="submit" style="margin-top:16px">提交到闸门</button></form></div>
<aside class="card dark"><div class="eyebrow" style="color:#f0ae6f">How the gate works</div><h2>先声明，再会签</h2><p class="small" style="color:#d9d0c2">系统只保存你填写的业务事实，并按风险级别计算会签人数和角色。高风险需要至少 10 个字符的依据材料。</p><div class="stack small" style="color:#e8dfd0"><div>低风险 · 1 位运营</div><div>中风险 · 1 位复核人</div><div>高风险 · 安全 + 业务负责人</div><div>申请人与审批人必须分离</div></div></aside></div>'''
    return layout("新建审批", body, active="requests")


def _analysis_card(item: dict[str, Any]) -> str:
    r = item["result"]
    source = r.get("memo_source", "")
    if source == "model" and isinstance(r.get("analysis"), dict):
        ref = domain.analysis_ref(r) or {}
        package = r["analysis"].get("package") or {}
        risk = package.get("risk_assessment") or {}
        findings = "".join(f"<li>{esc(value)}</li>" for value in package.get("findings", []))
        verify = "".join(f"<li>{esc(value)}</li>" for value in package.get("verification_items", []))
        checklist = "".join(f"<li>{esc(value)}</li>" for value in package.get("checklist", []))
        edited = " · 用户编辑过摘要" if ref.get("edited") else ""
        return f'''<div class="card" style="margin-top:16px"><div class="eyebrow">Core model package</div><h2>{esc(package.get("title") or "模型审批分析包")}</h2>
<p class="small muted">来源 <b>模型审批分析包</b> · {esc(ref.get("model", ""))} · run <span class="mono">{esc(ref.get("run_id", ""))}</span>{esc(edited)}</p>
<p class="small">包摘要 <span class="mono">{esc(ref.get("package_digest", ""))}</span></p>
<h3>风险分析</h3><p class="small"><b>{esc(risk.get("level", ""))}</b> · {esc(risk.get("rationale", ""))}</p>
<div class="grid grid-2"><div><h3>风险发现</h3><ul class="small">{findings}</ul></div><div><h3>待核验事项</h3><ul class="small">{verify}</ul></div></div>
<h3>检查清单</h3><ul class="small">{checklist}</ul><h3>采用摘要</h3><pre>{esc(r.get("memo", ""))}</pre></div>'''
    if source == "manual":
        manual_form = ""
        if r.get("status") not in ("approved", "rejected"):
            manual_form = _manual_form(item, r.get("memo", ""), "替换手工摘要")
        return f'''<div class="card" style="margin-top:16px"><div class="eyebrow">Manual fallback</div><h2>手工审批摘要（非模型）</h2>
<div class="notice error">这条摘要没有模型审批包来源，不会被宣称为模型任务成功；导出会标记 <span class="mono">memo_source=manual</span>。</div><pre>{esc(r.get("memo", ""))}</pre>{manual_form}</div>'''
    if r.get("memo"):
        manual_form = ""
        if r.get("status") not in ("approved", "rejected"):
            manual_form = _manual_form(item, r.get("memo", ""), "标注为手工摘要并保存")
        return f'''<div class="card" style="margin-top:16px"><div class="eyebrow">Legacy memo</div><h2>历史审批摘要（来源未标注）</h2>
<div class="notice error">这是升级前保存的摘要，没有模型审批包来源。历史数据保持原样，不批量改写为模型结果；导出会标记为未标注来源。</div><pre>{esc(r.get("memo", ""))}</pre>{manual_form}</div>'''
    manual_form = _manual_form(item, "")
    if r.get("status") in ("approved", "rejected"):
        manual_form = ""
    return f'''<div class="card" style="margin-top:16px"><div class="eyebrow">Core model package / pending</div><h2>尚未形成核心审批分析包</h2>
<div class="notice">核心路径是：模型读取请求与政策，形成风险分析、待核验事项和可采用摘要；服务端校验 run 来源与摘要后，由你显式采用。手工摘要仅作为明确标注的备用路径。</div>
<div class="export"><form method="post" action="/ai/{esc(item["id"])}/generate"><button type="submit" class="dark">生成模型审批分析包</button></form></div>
{manual_form}</div>'''


def _manual_form(item: dict[str, Any], memo: str, label: str = "保存手工摘要（非模型）") -> str:
    return f'''<details style="margin-top:14px"><summary class="small">无模型时使用手工摘要（明确非模型来源）</summary><form method="post" action="/app/requests/{esc(item["id"])}/memo" style="margin-top:10px"><input type="hidden" name="manual" value="1"><textarea name="memo" rows="6" placeholder="手工填写审批摘要；不会获得模型来源标记">{esc(memo)}</textarea><button type="submit" class="secondary" style="margin-top:8px">{esc(label)}</button></form></details>'''


def detail_page(
    item: dict[str, Any],
    runs: list[dict[str, Any]],
    message: str = "",
    error: str = "",
) -> str:
    r = item["result"]
    checks = "".join(
        f'<div class="check {esc(c["status"])}"><span class="dot"></span><div><b>{esc(c["label"])}</b><p>{esc(c["detail"])}</p></div></div>'
        for c in r.get("checks", [])
    )
    timeline = "".join(
        f'<div class="event"><b>{esc(event.get("actor", ""))}</b><p>{esc(event.get("at", ""))} · {esc(event.get("text", ""))}</p></div>'
        for event in r.get("timeline", [])
    )
    approvals = "".join(
        f'<div class="event"><b>{esc(a.get("reviewer", ""))} · {esc(a.get("role", ""))} · {esc(a.get("decision", ""))}</b><p>{esc(a.get("at", ""))} · {esc(a.get("note", "") or "未填写说明")}</p></div>'
        for a in r.get("approvals", [])
    ) or '<p class="muted small">还没有人工决定。</p>'
    role_options = "".join(f'<option value="{esc(role)}">{esc(role)}</option>' for role in r["policy"]["roles"])
    ai_buttons = "".join(
        f'<div><form method="post" action="/ai/{esc(item["id"])}/{esc(cap["key"])}" class="ai-form"><button type="submit">{esc(cap["label"])}</button></form><p class="hint">{esc(cap["hint"])}</p></div>'
        if cap["key"] != "observe"
        else f'<div><form method="post" action="/ai/{esc(item["id"])}/observe" class="ai-form"><textarea name="output" rows="2" placeholder="可选：粘贴下游执行回执" style="min-height:64px;font-size:12px"></textarea><button type="submit">{esc(cap["label"])}</button></form><p class="hint">{esc(cap["hint"])}</p></div>'
        for cap in domain.CAPABILITIES
    )
    memo = _analysis_card(item)
    decide = ""
    if r.get("status") not in ("approved", "rejected"):
        decide = f'''<div class="card" style="margin-top:16px"><h2>做决定</h2><p class="small muted">当前角色允许：{esc("、".join(r["policy"]["roles"]))}。说明会写入时间线。采用模型审批包后，导出会保留模型、run 与包摘要；手工摘要会明确标注为非模型。</p>
<form method="post" action="/app/requests/{esc(item["id"])}/act"><div class="form-grid"><label>审批人<input name="reviewer" required placeholder="你的名字或工号"></label><label>角色<select name="role">{role_options}</select></label><label class="wide">审批说明<textarea name="note" rows="3" placeholder="至少 {r["policy"]["min_note"]} 个字符；拒绝时至少 8 个字符"></textarea></label></div><button type="submit" name="action" value="approve">批准并记录</button><button class="reject" type="submit" name="action" value="reject" style="margin-left:8px">拒绝</button></form></div>'''
    else:
        decide = f'''<div class="card" style="margin-top:16px"><h3>闸门已关闭</h3><p class="small muted">该请求不能再修改决定。回执 <span class="mono">{esc(r.get("receipt") or "")}</span></p></div>'''
    body = f'''<div class="page-head"><div><div class="eyebrow">Gate detail / {esc(item["id"])}</div><h1>{esc(r["action"])}</h1><p class="muted">{esc(r["summary"])}</p></div><div class="page-actions">{risk_badge(r["risk"])}{status_badge(r["status"])}<a class="cta" style="background:#e9e0d2;color:var(--ink)" href="/app/requests">返回列表</a></div></div>
{_notice(message, "ok")}{_notice(error, "error")}
<div class="detail-grid"><div><div class="card"><div class="meta-list"><div><span>申请人 / 智能体</span><b>{esc(r["requester"])}</b></div><div><span>触达规模</span><b>{esc(r["recipients"])} 位</b></div><div><span>模板版本</span><b>{esc(r["template"])}</b></div><div><span>会签要求</span><b>{esc(r["policy"]["required_approvals"])} 位 · {esc("、".join(r["policy"]["roles"]))}</b></div></div>
<h3>业务上下文</h3><p class="small" style="white-space:pre-wrap">{esc(r["context"])}</p><h3 style="margin-top:16px">依据与核验</h3><p class="small muted" style="white-space:pre-wrap">{esc(r.get("evidence") or "未提供额外依据。")}</p>
<div class="export" style="margin-top:14px"><a class="small" href="/app/requests/{esc(item["id"])}/export">导出完整 JSON ↗</a></div></div>
<div class="card" style="margin-top:16px"><h2>检查项</h2>{checks}</div>{decide}{memo}</div>
<aside class="stack"><div class="card"><h3>会签记录</h3>{approvals}<div style="height:12px"></div><div class="timeline">{timeline}</div></div>
<div class="card"><h3>身份与回执边界</h3><p class="small muted">审批人与角色由表单自填，本应用没有认证或可信角色来源；申请人与审批人分离只比较输入字符串。SHA-256 回执是内容摘要，可重算比对，不能单独证明不可篡改或真实授权。</p><p class="small muted">复核：导出 JSON 后重算 <span class="mono">request.result.receipt_payload</span> 的 canonical JSON，与 <span class="mono">request.result.receipt</span> 比对。</p></div>
<div class="card"><h3>AI 审批助手</h3><p class="small muted">核心审批分析包只由 BYOK 模型生成，本地规则不产出正式包；判断、解释、观察是辅助能力。点击后先进入预览，确认才发送；观察能力每一步只执行一个登记的只读工具，逐次确认。</p><div class="ai-grid">{ai_buttons}</div></div>
<div class="card"><h3>最近 AI 运行</h3>{runs_html(item, runs)}</div></aside></div>'''
    return layout(f"审批 {item['id']}", body, active="requests")


def runs_html(item: dict[str, Any], runs: list[dict[str, Any]]) -> str:
    if not runs:
        return '<p class="muted small">还没有 AI 运行。四项能力都可在上方发起。</p>'
    return "".join(
        f'<div style="border-bottom:1px solid var(--line);padding:8px 0"><a class="small" href="/app/ai/runs/{esc(run["id"])}">{esc(capability_label(run["capability"]))} · {esc(run["provider"])}</a><div class="tiny muted">{esc(run["created_at"])}</div></div>'
        for run in runs
    )


def capability_label(key: str) -> str:
    return next((item["label"] for item in domain.CAPABILITIES if item["key"] == key), key)


def audit_page(runs: list[dict[str, Any]], counts: dict[str, int], message: str = "", error: str = "") -> str:
    cards = "".join(
        f'''<a class="request-card risk-low" href="/app/ai/runs/{esc(run["id"])}" style="color:inherit;text-decoration:none"><div class="mono muted">{esc(run["provider"])}</div><div><div class="request-title">{esc(capability_label(run["capability"]))} · {esc(run["request_id"])}</div><div class="request-meta"><span>{esc(run.get("model") or "local rules")}</span><span>{esc(run["created_at"])}</span><span>{esc(run.get("latency_ms", 0))} ms</span></div></div><div class="request-actions"><span class="badge status-pending">{esc(run["provider"])}</span></div></a>'''
        for run in runs
    ) or empty("还没有 AI 运行", "打开一个审批请求，运行判断、解释、生成或观察。")
    body = f'''<div class="page-head"><div><div class="eyebrow">AI audit trail</div><h1>AI 记录</h1><p class="muted">每一次判断、解释、生成与观察都单独落档，保留 provider 与工具字段。</p></div><a class="cta" style="background:#e9e0d2;color:var(--ink)" href="/app/settings/ai">模型设置</a></div>
{_notice(message, "ok")}{_notice(error, "error")}<div class="stat-row"><div class="stat"><b>{counts.get("total", 0)}</b><span>全部运行</span></div><div class="stat"><b>{counts.get("local", 0)}</b><span>本地规则</span></div><div class="stat"><b>{counts.get("byok", 0)}</b><span>BYOK</span></div><div class="stat"><b>0</b><span>真实模型默认</span></div></div><div class="card">{cards}</div>'''
    return layout("AI 记录", body, active="ai")


def settings_page(settings: dict[str, Any], message: str = "", error: str = "") -> str:
    mode = "BYOK" if settings["mode"] == "byok" else "本地规则"
    key_state = (
        f'已保存 · 指纹 {esc(settings["api_key_fingerprint"])}' if settings["api_key_saved"] else "尚未保存"
    )
    body = f'''<div class="page-head"><div><div class="eyebrow">Model connection / BYOK</div><h1>模型设置</h1><p class="muted">只有在用户主动确认后，服务器才会用你的 Key 请求兼容端点。</p></div><a class="cta" style="background:#e9e0d2;color:var(--ink)" href="/app/ai">查看 AI 记录</a></div>
{_notice(message, "ok")}{_notice(error, "error")}<div class="grid grid-2"><div class="card"><h2>连接配置</h2><p class="small muted">当前模式：<b>{esc(mode)}</b>。Key 状态：{key_state}。页面不回显 Key 原文。</p>
<form method="post" action="/settings/ai"><label>运行模式<select name="mode"><option value="local"{" selected" if settings["mode"] == "local" else ""}>本地规则（不联网）</option><option value="byok"{" selected" if settings["mode"] == "byok" else ""}>自带模型 Key（BYOK）</option></select></label>
<div class="form-grid"><label>API Base URL<input name="base_url" value="{esc(settings["base_url"])}" placeholder="https://api.openai.com/v1"></label><label>模型名<input name="model_name" value="{esc(settings["model_name"])}" placeholder="gpt-4o-mini"></label><label>超时（秒）<input name="timeout_seconds" type="number" min="1" max="60" value="{esc(settings["timeout_seconds"])}"></label><label>最大输出 tokens<input name="max_output_tokens" type="number" min="64" max="4000" value="{esc(settings["max_output_tokens"])}"></label><label>每日请求上限<input name="daily_limit" type="number" min="1" max="200" value="{esc(settings["daily_limit"])}"></label><label>API Key<input name="api_key" type="password" autocomplete="new-password" placeholder="留空表示不替换"></label></div>
<label style="font-weight:500;font-size:12px"><input type="checkbox" name="clear_key" value="1" style="display:inline;width:auto;min-height:auto"> 清除已保存 Key</label><button type="submit" style="margin-top:12px">保存设置</button></form></div>
<aside class="card dark"><div class="eyebrow" style="color:#f0ae6f">Boundary</div><h2>模型不碰审批权</h2><p class="small" style="color:#d9d0c2">模型读取已授权快照，形成风险分析、待核验事项和可采用摘要；批准、拒绝、回执与状态永远由页面上的审批表单写入。手工摘要会独立标注为非模型。</p><div class="stack small" style="color:#e8dfd0"><div>核心审批包只接受 BYOK 成功 run</div><div>Key 服务端 AES-GCM 加密</div><div>拒绝重定向，响应上限 1 MiB</div><div>确认时校验请求、配置和发送摘要</div><div>采用时重核请求、版本与包摘要</div></div></aside></div>'''
    return layout("模型设置", body, active="settings")


def pending_page(pending: dict[str, Any], item: dict[str, Any], error: str = "") -> str:
    request_json = json.dumps(pending["request_json"], ensure_ascii=False, indent=2)
    body = f'''<div class="page-head"><div><div class="eyebrow">Confirmation required</div><h1>确认一次模型请求</h1><p class="muted">这是唯一会发送数据的步骤。核对预览后再确认。</p></div>{status_badge("pending")}</div>
{_notice(error, "error")}<div class="detail-grid"><div class="card"><h2>{esc(capability_label(pending["capability"]))} · {esc(item["result"]["action"])}</h2><p>{esc(pending["preview"])}</p><div class="meta-list"><div><span>供应商目的地</span><b class="mono">{esc(pending["request_json"].get("endpoint", ""))}</b></div><div><span>模型</span><b>{esc(pending["request_json"].get("model", ""))}</b></div><div><span>待确认 ID</span><b class="mono">{esc(pending["id"])}</b></div><div><span>过期时间</span><b>{esc(pending["expires_at"])}</b></div></div>
<p class="small muted">发送内容包括审批请求快照和只读工具结果。API Key 不在预览中，也不会写入页面或导出。</p>
<p class="small muted">步骤 {int(pending.get("step", 0)) + 1} / 4；当前只执行一个登记的工具，完成后若未结束，会生成下一次确认，不会连续自动外发。</p>
<p class="small muted">已观察：{esc("、".join(item.get("tool", "") for item in pending.get("tool_history", [])) or "尚无")}。审批人身份为表单自填，回执仅为内容摘要。</p><div class="export"><form method="post" action="/ai/pending/{esc(pending["id"])}/confirm"><button type="submit" class="dark">确认并发送</button></form><form method="post" action="/ai/pending/{esc(pending["id"])}/cancel"><button type="submit" class="secondary">取消</button></form></div></div>
<aside class="card"><h3>请求结构</h3><pre>{esc(request_json)}</pre></aside></div>'''
    return layout("确认模型请求", body, active="ai")


def run_page(run: dict[str, Any], item: dict[str, Any], message: str = "", error: str = "") -> str:
    output = run["output"]
    raw = json.dumps(output, ensure_ascii=False, indent=2)
    special = ""
    if run["capability"] == "generate" and output.get("memo"):
        package = output
        risk = package.get("risk_assessment") or {}
        findings = "".join(f"<li>{esc(value)}</li>" for value in package.get("findings", []))
        verify = "".join(f"<li>{esc(value)}</li>" for value in package.get("verification_items", []))
        checklist = "".join(f"<li>{esc(value)}</li>" for value in package.get("checklist", []))
        meta = output.get("_meta") or {}
        already = item["result"].get("memo_source") == "model"
        if already:
            adoption = '<div class="notice ok">该请求已经采用模型审批分析包；不会覆盖已有正式模型产物。</div>'
        elif not (risk and package.get("verification_items")):
            adoption = '<div class="notice error">这是旧格式输出，缺少风险分析与待核验事项，不能作为正式审批包采用。</div>'
        else:
            adoption = f'''<form method="post" action="/app/requests/{esc(item["id"])}/memo"><input type="hidden" name="run_id" value="{esc(run["id"])}"><textarea name="memo" rows="10">{esc(output["memo"])}</textarea><p class="small muted">可在采用前编辑摘要；若与模型原文不同，会标记为“基于模型编辑”。提交时服务端会重核请求、版本、run 与包摘要。</p><button type="submit" class="dark" style="margin-top:8px">采用模型审批包</button></form>'''
        special = f'''<div class="card" style="margin-top:16px"><div class="eyebrow">Model package review</div><h2>{esc(package.get("title") or "审批分析包")}</h2>
<p class="small muted">模型 <b>{esc(run.get("model", ""))}</b> · run <span class="mono">{esc(run["id"])}</span> · 包摘要 <span class="mono">{esc(meta.get("package_digest", ""))}</span></p>
<h3>风险分析</h3><p class="small"><b>{esc(risk.get("level", ""))}</b> · {esc(risk.get("rationale", ""))}</p>
<div class="grid grid-2"><div><h3>风险发现</h3><ul class="small">{findings}</ul></div><div><h3>待核验事项</h3><ul class="small">{verify}</ul></div></div>
<h3>检查清单</h3><ul class="small">{checklist}</ul><h3>可采用摘要</h3><pre>{esc(output["memo"])}</pre><div style="margin-top:12px">{adoption}</div></div>'''

    if run["capability"] == "observe":
        steps = output.get("steps", [])
        special = f'''<div class="card" style="margin-top:16px"><h3>工具轨迹</h3><div class="stack small">{"".join(f'<div><b>{esc(step.get("tool", ""))}</b> · <span class="mono">{esc(json.dumps(step.get("result", {}), ensure_ascii=False)[:240])}</span></div>' for step in steps)}</div><div class="notice" style="margin-top:12px">本机重算：下一步 <b>{esc(output.get("next_action", ""))}</b>，缺项 {esc("、".join(output.get("missing", [])) or "无")}。</div></div>'''
    body = f'''<div class="page-head"><div><div class="eyebrow">Run detail / {esc(run["id"])}</div><h1>{esc(capability_label(run["capability"]))}</h1><p class="muted">{esc(item["result"]["action"])} · {esc(run["provider"])}</p></div><a class="cta" style="background:#e9e0d2;color:var(--ink)" href="/app/requests/{esc(item["id"])}">返回审批</a></div>
{_notice(message, "ok")}{_notice(error, "error")}<div class="card"><div class="meta-list"><div><span>请求</span><b class="mono">{esc(item["id"])}</b></div><div><span>provider</span><b>{esc(run["provider"])}</b></div><div><span>模型</span><b>{esc(run.get("model") or "本地规则")}</b></div><div><span>耗时</span><b>{esc(run.get("latency_ms", 0))} ms</b></div></div><h3>结构化输出</h3><pre>{esc(raw)}</pre></div>{special}'''
    return layout(f"AI 运行 {run['id']}", body, active="ai")


def help_page() -> str:
    body = '''<div class="page-head"><div><div class="eyebrow">Help / boundary</div><h1>怎么使用</h1><p class="muted">Human Gate 是本地单人审批工作台，不是自动发送器。</p></div></div>
<div class="grid grid-2"><div class="card"><h2>一条完整路径</h2><ol class="small"><li>新建审批，填写动作、规模、模板、风险与依据；配置 BYOK 时会先进入核心审批包预览。</li><li>确认外发后，模型形成风险分析、待核验事项与可采用摘要；程序校验 run 来源、请求与审批版本。</li><li>在运行页显式采用模型审批包；引用任意 run_id、跨请求、失败或过期运行都不能写回。</li><li>系统按风险生成会签人数和角色；高风险需要安全与业务负责人各一次。审批人填写身份、角色和说明，提交后才写回执。</li><li>导出 JSON，保留请求、模型包摘要、手工/模型来源、决定、时间线和回执。</li></ol></div><div class="card"><h2>明确未做</h2><p class="small muted">没有真实邮件发送、真实模型默认调用、读屏测试、完整 WCAG 审计、多租户权限、后台驻留调度或生产级通知。</p><p class="small muted">核心审批分析包只由用户配置的 BYOK 模型生成；本地规则不产出正式包。没有 Key 时核心任务明确不可用，手工摘要会标注为非模型。</p><p class="small muted">审批人与角色是表单自填，不是企业 SSO；申请人与审批人分离只比较字符串。回执是 SHA-256 内容摘要，可复算比对，不宣称防篡改或真实授权。</p></div></div>'''
    return layout("帮助", body, active="help")


def empty(title: str, detail: str) -> str:
    return f'<div class="empty"><strong>{esc(title)}</strong><span class="small">{esc(detail)}</span></div>'


def error_page(message: str) -> str:
    body = f'<div class="page-head"><div><div class="eyebrow">Unable to continue</div><h1>请求没有完成</h1><p class="muted">{esc(message)}</p></div><a class="cta" href="/app">返回决策台</a></div><div class="card"><p>输入没有被静默忽略。修正后可以重新提交；已有记录和已关闭回执不会被覆盖。</p></div>'
    return layout("请求未完成", body)
