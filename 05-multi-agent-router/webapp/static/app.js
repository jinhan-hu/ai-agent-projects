/* 05 · 多智能体路由平台 —— 前端逻辑（原生 JS，零依赖） */
'use strict';

const $ = (sel, el = document) => el.querySelector(sel);
const $$ = (sel, el = document) => Array.from(el.querySelectorAll(sel));

const ROUTE_DOT = { presale: 'dot-blue', insale: 'dot-cyan', aftersale: 'dot-rose', fallback: 'dot-amber' };
const NODE_LABELS = {
  load_memory: '读取记忆',
  route: '路由决策',
  expert_presale: '售前专家',
  expert_insale: '售中专家',
  expert_aftersale: '售后专家',
  expert_fallback: '兜底专家',
  verify: '独立校验',
  remember: '写入记忆',
};

const state = {
  user: null,
  tickets: [],
  current: null,
  sessionId: null,
  thread: [],          // ★ 当前会话的全部轮次（旧 → 新）
  view: 'chat',
  authMode: 'login',
  meta: null,
  cases: [],
  pendingCase: null,
  feedback: {},
  bentoDetail: null,   // ★ 当前展开的 Bento 明细：trace / cite / tools / null
};

/* ---------- 小工具 ---------- */
function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));
}

function fmtTime(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  if (isNaN(d.getTime())) return String(iso).slice(0, 16).replace('T', ' ');
  const p = (n) => String(n).padStart(2, '0');
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

function toast(msg, ms = 2600) {
  const el = $('#toast');
  el.textContent = msg;
  el.hidden = false;
  clearTimeout(toast._t);
  toast._t = setTimeout(() => { el.hidden = true; }, ms);
}

async function api(path, opts = {}) {
  const res = await fetch(path, {
    credentials: 'same-origin',
    ...opts,
    headers: { 'Content-Type': 'application/json', ...(opts.headers || {}) },
  });
  let data = null;
  try { data = await res.json(); } catch (e) { /* ignore */ }
  if (!res.ok) {
    const err = new Error((data && data.error) || ('请求失败 ' + res.status));
    err.status = res.status;
    throw err;
  }
  return data;
}

/* ---------- 登录 / 注册 ---------- */
function showLogin() {
  $('#app-view').hidden = true;
  $('#login-view').hidden = false;
  $('#password').value = '';
  $('#password2').value = '';
  $('#auth-error').hidden = true;
  setAuthMode('login');
}

function setPwVisible(btn, visible) {
  const input = document.getElementById(btn.dataset.target);
  if (!input) return;
  input.type = visible ? 'text' : 'password';
  btn.setAttribute('aria-pressed', visible ? 'true' : 'false');
  btn.setAttribute('aria-label', visible ? '隐藏密码' : '显示密码');
  btn.title = visible ? '隐藏密码' : '显示密码';
}

function setAuthMode(mode) {
  state.authMode = mode;
  $$('.auth-tab').forEach((b) => b.classList.toggle('active', b.dataset.mode === mode));
  $('#display-field').hidden = mode !== 'register';
  $('#confirm-field').hidden = mode !== 'register';
  $('#auth-submit').textContent = mode === 'login' ? '登录 →' : '注册并登录 →';
  $('#auth-error').hidden = true;
  $('#password').setAttribute('autocomplete', mode === 'register' ? 'new-password' : 'current-password');
  if (mode !== 'register') $('#password2').value = '';
  $$('.pw-toggle').forEach((b) => setPwVisible(b, false));
}

function showAuthError(msg) {
  const el = $('#auth-error');
  el.textContent = msg;
  el.hidden = false;
}

async function onAuthSubmit(e) {
  e.preventDefault();
  const username = $('#username').value.trim();
  const password = $('#password').value;
  const display_name = $('#display-name').value.trim();
  if (!username || !password) { showAuthError('请填用户名和密码'); return; }
  if (state.authMode === 'register') {
    if (password.length < 6) { showAuthError('密码至少 6 位'); $('#password').focus(); return; }
    if (password !== $('#password2').value) {
      showAuthError('两次输入的密码不一致，请再检查一下');
      $('#password2').focus();
      return;
    }
  }
  const btn = $('#auth-submit');
  btn.disabled = true;
  try {
    if (state.authMode === 'register') {
      await api('/api/auth/register', {
        method: 'POST',
        body: JSON.stringify({ username, password, display_name }),
      });
    } else {
      await api('/api/auth/login', {
        method: 'POST',
        body: JSON.stringify({ username, password }),
      });
    }
    const me = await api('/api/me');
    enterApp(me.user);
  } catch (err) {
    showAuthError(err.message || '失败');
  } finally {
    btn.disabled = false;
  }
}

function enterApp(user) {
  state.user = user;
  $('#login-view').hidden = true;
  $('#app-view').hidden = false;
  $('#user-name').textContent = user.display_name || user.username;
  $('#avatar').textContent = (user.display_name || user.username || '?').trim().slice(0, 1).toUpperCase();
    $('#user-role').textContent = user.role || 'sales';
    const startView = new URLSearchParams(location.search).get('view') === 'cases' ? 'cases' : 'chat';
    setView(startView);
    loadCompanies();
    loadTickets().then(() => {
      if (startView === 'cases') return;
      if (state.tickets.length) {
      selectTicket(state.tickets[0].ticket_id);
    } else {
      newTicket();
    }
  });
}

/* ---------- 工单列表（销售对话） ---------- */
async function loadTickets() {
    try {
      const r = await api('/api/tickets');
      // ★ 侧栏按会话去重：同一 session 的多轮只显示一条（用最新一轮的摘要）
      const seen = new Set();
      state.tickets = (r.tickets || []).filter((t) => {
        const k = t.session_id || t.ticket_id;
        if (seen.has(k)) return false;
        seen.add(k);
        return true;
      });
    } catch (err) {
    if (err.status === 401) { showLogin(); return; }
    toast(err.message);
  }
  $('#ticket-count').textContent = state.tickets.length;
  renderTicketList();
}

function renderTicketList() {
  const list = $('#ticket-list');
  if (!state.tickets.length) {
    list.innerHTML = '<div style="color:var(--faint);font-size:12px;padding:8px 4px;">还没有对话 —— 在下面输入一句，或点「＋ 新对话」。</div>';
    return;
  }
  list.innerHTML = '';
  for (const t of state.tickets) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'ticket-item' + (state.current && state.current.ticket_id === t.ticket_id ? ' active' : '');
    btn.dataset.id = t.ticket_id;
    btn.innerHTML =
      `<div class="t-txt">${esc(t.text)}</div>` +
      `<div class="t-sub"><span class="dot ${ROUTE_DOT[t.route] || ''}"></span>${esc(t.route_label)} · ${Math.round((t.route_confidence || 0) * 100)}%` +
      `<span style="margin-left:auto">${fmtTime(t.created_at)}</span></div>`;
    btn.addEventListener('click', () => selectTicket(t.ticket_id));
    list.appendChild(btn);
  }
}

async function loadThread(sid) {
  try {
    const r = await api('/api/sessions/' + encodeURIComponent(sid));
    state.thread = r.tickets || [];
  } catch (e) {
    state.thread = state.current ? [state.current] : [];
  }
  return state.thread;
}

async function selectTicket(id) {
  try {
    const r = await api('/api/tickets/' + encodeURIComponent(id));
    state.current = r.ticket;
    state.sessionId = r.ticket.session_id;
    $('#company-input').value = r.ticket.company ? (r.ticket.company.short_name || r.ticket.company.name) : '';
    await loadThread(r.ticket.session_id);
    if (state.thread.length) state.current = state.thread[state.thread.length - 1];   // 打开会话 → 最新一轮在下面，往上是历史
    renderTicket();
    renderTicketList();
    updateComposerHint();
    $('#empty-state').hidden = true;
    $('#ticket-view').hidden = false;
  } catch (err) {
    toast(err.message);
  }
}

/* ---------- 渲染一张对话 ---------- */
/* 轻量 Markdown：标题 / 粗体 / 行内代码 / 列表 / 分隔线 / 引用胶囊 */
function mdInline(s) {
  let h = esc(s);
  h = h.replace(/`([^`]+)`/g, '<code>$1</code>');
  h = h.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
  h = h.replace(/\[来源[:：]\s*([^\]]+)\]/g, (m, src) => `<span class="cite">◈ ${src}</span>`);
  return h;
}

function formatAnswer(text) {
  const lines = String(text || '').split('\n');
  const out = [];
  let list = null;       // 'ul' | 'ol' | null
  let inCode = false;
  const closeList = () => { if (list) { out.push('</' + list + '>'); list = null; } };
  const isRow = (l) => /^\s*\|.*\|\s*$/.test(l);
  const isSep = (l) => /^\s*\|?\s*:?-{2,}[\s:|-]*$/.test(l) && l.includes('-');
  const cells = (l) => l.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map((s) => s.trim());

  let i = 0;
  while (i < lines.length) {
    const line = lines[i].replace(/\r$/, '');
    if (/^\s*```/.test(line)) {
      closeList();
      out.push(inCode ? '</code></pre>' : '<pre class="md-pre"><code>');
      inCode = !inCode;
      i++; continue;
    }
    if (inCode) { out.push(esc(line)); i++; continue; }
    if (/^\s*$/.test(line)) { closeList(); i++; continue; }

    // Markdown 表格（| a | b | + |---|---|）
    if (isRow(line) && i + 1 < lines.length && isSep(lines[i + 1])) {
      closeList();
      const header = cells(line);
      let j = i + 2;
      const rows = [];
      while (j < lines.length && isRow(lines[j])) { rows.push(cells(lines[j])); j++; }
      out.push('<div class="md-table-wrap"><table class="md-table"><thead><tr>' +
        header.map((h) => `<th>${mdInline(h)}</th>`).join('') + '</tr></thead><tbody>' +
        rows.map((r) => '<tr>' + r.map((c) => `<td>${mdInline(c)}</td>`).join('') + '</tr>').join('') +
        '</tbody></table></div>');
      i = j; continue;
    }

    // 引用块（> ...）
    if (/^\s*>\s?/.test(line)) {
      closeList();
      const q = [];
      while (i < lines.length && /^\s*>\s?/.test(lines[i])) {
        q.push(lines[i].replace(/^\s*>\s?/, ''));
        i++;
      }
      out.push(`<blockquote class="md-quote">${q.map(mdInline).join('<br />')}</blockquote>`);
      continue;
    }

    const h = line.match(/^\s*(#{1,6})\s+(.*)$/);
    if (h) { closeList(); out.push(`<h4 class="md-h">${mdInline(h[2])}</h4>`); i++; continue; }
    if (/^\s*([-*_]\s*){3,}$/.test(line)) { closeList(); out.push('<hr class="md-hr" />'); i++; continue; }
    const ul = line.match(/^\s*[-*•]\s+(.*)$/);
    if (ul) {
      if (list !== 'ul') { closeList(); out.push('<ul class="md-ul">'); list = 'ul'; }
      out.push(`<li>${mdInline(ul[1])}</li>`);
      i++; continue;
    }
    const ol = line.match(/^\s*\d+[.)]\s+(.*)$/);
    if (ol) {
      if (list !== 'ol') { closeList(); out.push('<ol class="md-ol">'); list = 'ol'; }
      out.push(`<li>${mdInline(ol[1])}</li>`);
      i++; continue;
    }
    closeList();
    out.push(`<p class="md-p">${mdInline(line)}</p>`);
    i++;
  }
  closeList();
  if (inCode) out.push('</code></pre>');
  return out.join('\n');
}

function loadCompanies() {
  api('/api/companies').then((r) => {
    const dl = $('#company-options');
    if (!dl) return;
    dl.innerHTML = (r.companies || []).map((c) =>
      `<option value="${esc(c.short_name)}">${esc(c.industry)} · ${esc(c.city)}</option>`).join('');
  }).catch(() => {});
}

function renderCompany(t) {
  const card = $('#t-company');
  if (!card) return;
  const co = t.company;
  if (!co) { card.hidden = true; return; }
  card.hidden = false;
  $('#t-co-name').textContent = co.name || '—';
  $('#t-co-sub').textContent = `${co.short_name || ''} · ${co.industry || ''}` +
    (co.credit_code ? ` · 统一社会信用代码 ${co.credit_code}` : '');
  $('#t-co-tags').innerHTML = (co.tags || []).map((x) => `<span class="co-tag">${esc(x)}</span>`).join('');
  $('#t-co-type').textContent = co.company_type || '—';
  $('#t-co-emp').textContent = co.employees_label || '—';
  $('#t-co-addr').textContent = [co.city, co.address].filter(Boolean).join(' · ') || '—';
  $('#t-co-founded').textContent = co.founded || '—';
  $('#t-co-capital').textContent = co.reg_capital || '—';
  $('#t-co-legal').textContent = co.legal_rep || '—';
  $('#t-co-summary').textContent = co.summary || '';
  $('#t-co-src').textContent = '来源：' + (co.source || '演示数据') +
    (co.enriched_by ? ` · 工商补全：${co.enriched_by}` : '');
  const links = co.sources || [];
  $('#t-co-links').innerHTML = links.length
    ? '参考链接：' + links.map((u) => {
        let label = u;
        try { const x = new URL(u); label = x.hostname + x.pathname.slice(0, 32); } catch (e) { /* keep */ }
        return `<a href="${esc(u)}" target="_blank" rel="noopener">${esc(label)}</a>`;
      }).join(' · ')
    : '';
}

function renderHistory(turns) {
  const wrap = $('#t-history');
  if (!wrap) return;
  if (!turns || !turns.length) { wrap.hidden = true; wrap.innerHTML = ''; return; }
  wrap.hidden = false;
  const cap = `<div class="t-history-cap">对话记录 · 共 ${turns.length + 1} 轮 · 以下是最新一轮 ↓（往上滚动看历史）</div>`;
  wrap.innerHTML = cap + turns.map((t, i) => {
    const conf = Math.round((t.route_confidence || 0) * 100);
    const cites = t.citations || [];
    const ts = t.tool_stats || {};
    const badges = [];
    badges.push(t.verified
      ? '<span class="turn-badge ok">✓ 通过</span>'
      : '<span class="turn-badge bad">✗ 未通过</span>');
    if (t.need_clarify) badges.push('<span class="turn-badge warn">需澄清</span>');
    if (t.company_note) badges.push(`<span class="turn-badge warn">${esc(t.company_note)}</span>`);
    const co = t.company ? `<span class="turn-co">◈ ${esc(t.company.short_name || t.company.name)}</span>` : '';
    return `<article class="turn-card" data-tid="${esc(t.ticket_id)}">
      <div class="turn-head">
        <span class="turn-no">第 ${i + 1} 轮</span>
        <span class="turn-time">${esc(fmtTime(t.created_at))}</span>
        <span class="turn-route"><span class="dot ${ROUTE_DOT[t.route] || ''}"></span>${esc(t.route_label || t.route || '')} · ${conf}%</span>
        ${co}${badges.join('')}
        <span class="turn-nums">引用 ${cites.length} · 工具 ${ts.tool_calls != null ? ts.tool_calls : 0} 次 · ${(t.trace || []).length} 步</span>
      </div>
      <div class="turn-q"><span class="turn-q-k">客户</span>${esc(t.text)}</div>
      <div class="answer-text turn-answer">${formatAnswer(t.answer) || '<span style="color:var(--faint)">（无回答）</span>'}</div>
      ${cites.length ? `<div class="cites">${cites.map((c) => `<span class="cite-chip">◈ ${esc(c)}</span>`).join('')}</div>` : ''}
    </article>`;
  }).join('');
}

function renderTicket() {
  const t = state.current;
  if (!t) return;

  // ★ 会话历史：把本轮之前的轮次渲染在上面（往上滚动可见）
  renderHistory((state.thread || []).filter((x) => x.ticket_id !== t.ticket_id));

  $('#t-meta-time').textContent = fmtTime(t.created_at);
  $('#t-meta-customer').textContent = t.customer ? ('客户 · ' + t.customer) : '未指定客户';
  $('#t-meta-id').textContent = '#' + t.ticket_id;
  $('#t-text').textContent = t.text;
  renderCompany(t);

  const route = t.route || '';
  $('#t-banner').dataset.route = route;
  $('#t-bento').dataset.route = route;
  $('#t-route-label').textContent = t.route_label || t.route || '—';
  $('#t-route-reason').textContent = t.route_reason || '';

  const conf = Math.round((t.route_confidence || 0) * 100);
  $('#t-conf-num').textContent = conf;
  $('#t-conf-bar').style.width = Math.max(2, conf) + '%';

  const badges = [];
  if (t.need_clarify) badges.push('<span class="pill pill-amber">需澄清</span>');
  if (t.asked_user && t.asked_user.length) badges.push('<span class="pill pill-violet">模型主动提问</span>');
  if (t.company_note) badges.push(`<span class="pill pill-amber">${esc(t.company_note)}</span>`);
  $('#t-badges').innerHTML = badges.join('');

  // ── Bento 数字 ──
  const trace = t.trace || [];
  const totalMs = trace.reduce((a, s) => a + (s.duration_ms || 0), 0);
  $('#t-step-num').textContent = trace.length;
  $('#t-step-ms').textContent = totalMs >= 1000 ? (totalMs / 1000).toFixed(1) + ' s 合计' : totalMs + ' ms 合计';
  const cites = t.citations || [];
  $('#t-cite-num').textContent = cites.length;
  const ts = t.tool_stats || {};
  $('#t-tool-num').textContent = ts.tool_calls != null ? ts.tool_calls : 0;
  $('#t-tool-sub').textContent = ts.rounds != null
    ? `轮数 ${ts.rounds} · ${ts.used_tools ? '已用工具' : '未用工具'}` : '';

  const vw = $('#t-verify-word');
  vw.textContent = t.verified ? '通过' : '未通过';
  vw.classList.toggle('is-ok', !!t.verified);
  vw.classList.toggle('is-bad', !t.verified);
  $('#t-verify-sub').textContent = (t.verify_note && t.verify_note !== '通过')
    ? t.verify_note : `${cites.length} 条引用可追溯`;

  $('#t-answer').innerHTML = formatAnswer(t.answer) || '<span style="color:var(--faint)">（无回答）</span>';

  $('#t-cites').innerHTML = cites.length
    ? cites.map((c) => `<span class="cite-chip">◈ ${esc(c)}</span>`).join('')
    : '<span style="color:var(--faint);font-size:11.5px">无引用（兜底专家不要求引用）</span>';

  renderFeedback(t);

  $('#t-loading').hidden = true;
  $('#t-result').hidden = false;

  state.bentoDetail = null;
  renderBentoDetail();
  renderInspector(t);
}

/* ---------- Bento 三格：点击展开明细 / 再点收起 ---------- */
const BENTO_TITLES = { trace: '执行轨迹', cite: '引用来源', tools: '工具调用' };

function bentoTraceHtml(t) {
  const trace = t.trace || [];
  if (!trace.length) return '<div class="bd-empty">本轮没有执行轨迹记录。</div>';
  const total = trace.reduce((a, s) => a + (s.duration_ms || 0), 0);
  return '<div class="bd-steps">' + trace.map((s, i) =>
    `<div class="bd-row"><span class="bd-idx">${i + 1}</span>` +
    `<span class="bd-node">${esc(NODE_LABELS[s.node] || s.node)}</span>` +
    `<span class="bd-ms">${s.duration_ms} ms</span></div>`).join('') + '</div>' +
    `<div class="bd-foot">共 ${trace.length} 步 · 合计 ${total >= 1000 ? (total / 1000).toFixed(1) + ' s' : total + ' ms'}</div>`;
}

function bentoCiteHtml(t) {
  const cites = t.citations || [];
  if (!cites.length) return '<div class="bd-empty">本轮没有引用来源（兜底专家不要求引用）。</div>';
  return '<ol class="bd-cites">' + cites.map((c) => `<li>${esc(c)}</li>`).join('') + '</ol>' +
    (t.verify_note ? `<div class="bd-foot">独立校验：${esc(t.verify_note)}</div>` : '');
}

function bentoToolsHtml(t) {
  const ts = t.tool_stats || {};
  const calls = ts.calls || [];
  const meta = `轮数 ${ts.rounds != null ? ts.rounds : '—'} · 工具调用 ${ts.tool_calls != null ? ts.tool_calls : calls.length} 次 · ${ts.used_tools ? '用到工具' : '未用工具'}` +
    (ts.stop_reason ? ` · stop=${esc(ts.stop_reason)}` : '');
  if (!calls.length) {
    const why = ts.mode === 'fixed'
      ? '固定检索模式（未走工具循环）' + (ts.fallback_reason ? '：' + esc(ts.fallback_reason) : '')
      : '本轮模型没有调用工具';
    return `<div class="bd-empty">${why}</div><div class="bd-foot">${meta}</div>`;
  }
  return '<div class="bd-calls">' + calls.map((c, i) => {
    let args = '';
    try { args = JSON.stringify(c.arguments || {}); } catch (e) { args = String(c.arguments); }
    if (args.length > 260) args = args.slice(0, 260) + '…';
    const ok = c.ok !== false;
    return `<div class="bd-call"><div class="bd-call-head"><span class="bd-idx">${i + 1}</span>` +
      `<b>${esc(c.name || '?')}</b><span class="bd-ok ${ok ? 'is-ok' : 'is-bad'}">${ok ? '✓ 成功' : '✗ 失败'}</span></div>` +
      `<div class="bd-args"><code>${esc(args)}</code></div>` +
      (c.error ? `<div class="bd-err">${esc(c.error)}</div>` : '') + '</div>';
  }).join('') + '</div>' + `<div class="bd-foot">${meta}</div>`;
}

function renderBentoDetail() {
  const box = $('#t-bento-detail');
  if (!box) return;
  const k = state.bentoDetail;
  $$('.bento-click').forEach((el) => {
    const on = el.dataset.bento === k;
    el.classList.toggle('is-open', on);
    el.setAttribute('aria-expanded', on ? 'true' : 'false');
    const m = el.querySelector('.bento-more');
    if (m) m.textContent = on ? '收起 ▴' : '明细 ▾';
  });
  const t = state.current;
  if (!k || !t) { box.hidden = true; box.innerHTML = ''; return; }
  const body = k === 'trace' ? bentoTraceHtml(t) : (k === 'cite' ? bentoCiteHtml(t) : bentoToolsHtml(t));
  box.hidden = false;
  box.innerHTML = `<div class="bd-head"><div class="bd-title">${BENTO_TITLES[k] || ''} · 明细</div>` +
    `<button type="button" class="bd-close" id="bd-close">收起 ✕</button></div>` + body;
  const btn = $('#bd-close');
  if (btn) btn.addEventListener('click', () => { state.bentoDetail = null; renderBentoDetail(); });
}

function toggleBento(kind) {
  state.bentoDetail = state.bentoDetail === kind ? null : kind;
  renderBentoDetail();
}

function renderFeedback(t) {
  const wrap = $('#t-feedback');
  if (!wrap) return;
  const fb = state.feedback[t.ticket_id];
  $$('.fb-btn', wrap).forEach((b) => {
    const on = !!fb && fb === b.dataset.fb;
    b.classList.toggle('active', on);
    b.disabled = !!fb;
  });
  $('.fb-q', wrap).textContent = fb ? '已记录你的反馈，谢谢' : '这条回答有用吗？';
}

function renderInspector(t) {
  $('#insp-empty').hidden = true;
  $('#insp-body').hidden = false;

  $('#i-verify').innerHTML = t.verified
    ? `<span class="verify-ok">✓ 校验通过</span><span class="verify-note">${esc(t.verify_note || '')}</span>`
    : `<span class="verify-bad">✗ 校验未通过</span><span class="verify-note">${esc(t.verify_note || '')}</span>`;

  const trace = t.trace || [];
  $('#i-step-count').textContent = trace.length + ' 步';
  $('#i-trace').innerHTML = trace.map((s, i) =>
    `<li><span class="t-idx">${i + 1}</span><span class="t-node">${esc(NODE_LABELS[s.node] || s.node)}</span>` +
    `<span class="t-ms">${s.duration_ms} ms</span></li>`).join('');

  const cites = t.citations || [];
  $('#i-cites').innerHTML = cites.length
    ? cites.map((c) => `<div class="cite-item">▪ ${esc(c)}</div>`).join('')
    : '<div class="tools-line">无</div>';

  const ts = t.tool_stats || {};
  $('#i-tools').innerHTML =
    `轮数 <b>${ts.rounds != null ? ts.rounds : '—'}</b> · 工具调用 <b>${ts.tool_calls != null ? ts.tool_calls : '—'}</b> · 用到工具 <b>${ts.used_tools ? '是' : '否'}</b>`;
}

function updateComposerHint() {
  const hint = $('#composer-hint');
  if (state.sessionId) hint.textContent = '继续会话 · ' + state.sessionId;
  else hint.textContent = '新会话';
}

/* ---------- 新对话 ---------- */
function newTicket() {
  state.current = null;
  state.sessionId = null;
  state.thread = [];
  state.bentoDetail = null;
  renderHistory([]);
  $('#ticket-view').hidden = true;
  $('#t-loading').hidden = true;
  $('#empty-state').hidden = false;
  $('#insp-body').hidden = true;
  $('#insp-empty').hidden = false;
  $('#ask-input').value = '';
  $('#customer-input').value = '';
  $('#company-input').value = '';
  renderTicketList();
  updateComposerHint();
  $('#ask-input').focus();
  setView('chat');
}

/* ---------- 发送 ---------- */
async function submitAsk(e) {
  if (e) e.preventDefault();
  const input = $('#ask-input');
  const text = input.value.trim();
  if (!text) { toast('先写点内容'); return; }
  const customer = $('#customer-input').value.trim();
  const company = $('#company-input').value.trim();

  // 立即进入 ticket 视图的 loading 态
  if (state.current) {
    state.current = null;
    renderTicketList();
  }
  renderHistory(state.thread || []);   // ★ 发送中：上一轮及以上保持在上面
  $('#empty-state').hidden = true;
  $('#ticket-view').hidden = false;
  $('#t-meta-time').textContent = '刚刚';
  $('#t-meta-customer').textContent = customer ? ('客户 · ' + customer) : '未指定客户';
  $('#t-meta-id').textContent = '#…';
  $('#t-text').textContent = text;
  $('#t-loading').hidden = false;
  $('#t-result').hidden = true;

  const btn = $('#send-btn');
  btn.disabled = true;
  input.disabled = true;
  try {
    const payload = { text, customer, company };
    if (state.sessionId) payload.session_id = state.sessionId;
    const r = await api('/api/ask', { method: 'POST', body: JSON.stringify(payload) });
    state.current = r.ticket;
    state.sessionId = r.ticket.session_id;
    await loadThread(state.sessionId);
    if (state.thread.length) state.current = state.thread[state.thread.length - 1];
    renderTicket();
    updateComposerHint();
    input.value = '';
    await loadTickets();
    renderTicketList();
  } catch (err) {
    $('#t-loading').hidden = true;
    $('#t-result').hidden = true;
    if (err.status === 401) { showLogin(); return; }
    toast(err.message || '请求失败');
  } finally {
    btn.disabled = false;
    input.disabled = false;
    input.focus();
  }
}

/* ---------- 视图切换 ---------- */
function setView(view) {
  state.view = view;
  $$('.nav-btn').forEach((b) => b.classList.toggle('active', b.dataset.view === view));
  $('#view-chat').hidden = view !== 'chat';
  $('#view-cases').hidden = view !== 'cases';
  if (view === 'cases') loadCases();
}

/* ---------- 共享案例库 ---------- */
async function loadCases() {
  try {
    const r = await api('/api/cases');
    state.cases = r.cases || [];
  } catch (err) {
    if (err.status === 401) { showLogin(); return; }
    toast(err.message);
  }
  renderCases();
}

function renderCases() {
  const grid = $('#cases-grid');
  if (!state.cases.length) {
    grid.innerHTML = '<div class="cases-empty">还没有案例 —— 点右上角「＋ 提交案例」，当第一个。</div>';
    return;
  }
  grid.innerHTML = state.cases.map((c) => `
    <article class="case-card">
      <div class="case-scene">${esc(c.scene)}</div>
      <div class="case-row"><span class="k">问题</span><span>${esc(c.problem)}</span></div>
      <div class="case-row"><span class="k">解法</span><span>${esc(c.solution)}</span></div>
      <div class="case-row"><span class="k">结果</span><span>${esc(c.result)}</span></div>
      <div class="case-foot">
        <span class="author">${esc(c.author || c.user_id)}</span>
        <span>· ${fmtTime(c.created_at)}</span>
        <span style="margin-left:auto">权重 ${Number(c.weight).toFixed(2)} · 命中 ${c.hit_count}</span>
      </div>
    </article>`).join('');
}

function casePayload() {
  return {
    scene: $('#c-scene').value.trim(),
    problem: $('#c-problem').value.trim(),
    solution: $('#c-solution').value.trim(),
    result: $('#c-result').value.trim(),
  };
}

function resetCaseForm() {
  ['c-scene', 'c-problem', 'c-solution', 'c-result'].forEach((id) => { $('#' + id).value = ''; });
  $('#case-warn').hidden = true;
  $('#case-form-msg').hidden = true;
  state.pendingCase = null;
}

async function onCaseSubmit(e) {
  if (e) e.preventDefault();
  const payload = casePayload();
  if (!payload.scene || !payload.problem || !payload.solution || !payload.result) {
    const m = $('#case-form-msg'); m.textContent = '四个字段都要填（scene / problem / solution / result）'; m.hidden = false; return;
  }
  $('#case-form-msg').hidden = true;
  const btn = $('#toggle-case-form');
  try {
    const r = await api('/api/cases', { method: 'POST', body: JSON.stringify({ ...payload, confirmed: false }) });
    const res = r.result;
    if (res.should_warn) {
      state.pendingCase = payload;
      $('#case-warn-text').textContent = res.warning || ('触发：' + (res.reason || ''));
      $('#case-warn').hidden = false;
      $('#case-form-actions').hidden = true;
      return;
    }
    await afterCase(res);
  } catch (err) { toast(err.message); }
}

async function afterCase(res) {
  if (res && res.accepted) {
    toast(res.reason || '已入库');
    resetCaseForm();
    $('#case-form').hidden = true;
    await loadCases();
  } else {
    const m = $('#case-form-msg'); m.textContent = (res && res.reason) || '未通过'; m.hidden = false;
  }
}

async function onCaseConfirm() {
  const payload = state.pendingCase;
  if (!payload) return;
  try {
    const r = await api('/api/cases', { method: 'POST', body: JSON.stringify({ ...payload, confirmed: true }) });
    await afterCase(r.result);
  } catch (err) { toast(err.message); }
}

/* ---------- 事件绑定 ---------- */
function bind() {
  $$('.auth-tab').forEach((b) => b.addEventListener('click', () => setAuthMode(b.dataset.mode)));
  $('#auth-form').addEventListener('submit', onAuthSubmit);
  $$('.pw-toggle').forEach((b) => {
    b.addEventListener('click', () => setPwVisible(b, b.getAttribute('aria-pressed') !== 'true'));
  });

  $('#logout-btn').addEventListener('click', async () => {
    try { await api('/api/auth/logout', { method: 'POST' }); } catch (e) { /* ignore */ }
    state.user = null; state.current = null; state.tickets = [];
    showLogin();
  });

    $$('.nav-btn').forEach((b) => b.addEventListener('click', () => setView(b.dataset.view)));
    $('#new-ticket-btn').addEventListener('click', newTicket);
    $('#ask-form').addEventListener('submit', submitAsk);

    // Bento 三格：点击展开明细 / 再点收起（键盘 Enter / Space 也可）
    $$('.bento-click').forEach((el) => {
      el.addEventListener('click', () => toggleBento(el.dataset.bento));
      el.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); toggleBento(el.dataset.bento); }
      });
    });

  const ta = $('#ask-input');
  ta.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') { e.preventDefault(); submitAsk(e); }
  });
  ta.addEventListener('input', () => {
    ta.style.height = 'auto';
    ta.style.height = Math.min(160, ta.scrollHeight) + 'px';
  });

  $('#toggle-case-form').addEventListener('click', () => {
    const f = $('#case-form');
    f.hidden = !f.hidden;
    if (!f.hidden) $('#c-scene').focus();
  });
  $('#case-close-btn').addEventListener('click', () => { $('#case-form').hidden = true; resetCaseForm(); $('#case-form-actions').hidden = false; });
  $('#case-form').addEventListener('submit', onCaseSubmit);
  $('#case-confirm-btn').addEventListener('click', onCaseConfirm);
  $('#case-cancel-btn').addEventListener('click', () => {
    $('#case-warn').hidden = true;
    $('#case-form-actions').hidden = false;
    state.pendingCase = null;
  });

  // 回答反馈（事件委托）
  document.addEventListener('click', async (e) => {
    const btn = e.target.closest ? e.target.closest('.fb-btn') : null;
    if (!btn || btn.disabled) return;
    const tid = state.current && state.current.ticket_id;
    if (!tid || state.feedback[tid]) return;
    try {
      await api('/api/feedback', { method: 'POST', body: JSON.stringify({ ticket_id: tid, value: btn.dataset.fb }) });
      state.feedback[tid] = btn.dataset.fb;
      renderFeedback(state.current);
      toast(btn.dataset.fb === 'up' ? '已记录：有用' : '已记录：没用 —— 谢谢，会用来改进');
    } catch (err) {
      toast(err.message);
    }
  });
}

/* ---------- 初始化 ---------- */
async function init() {
  bind();
  setAuthMode('login');
  if (new URLSearchParams(location.search).get('mode') === 'register') setAuthMode('register');
  try {
    state.meta = await api('/api/meta');
    renderExamples();
  } catch (e) { /* ignore */ }

  const params = new URLSearchParams(location.search);
  if (params.get('autologin') === '1') {
    try {
      await api('/api/auth/login', { method: 'POST', body: JSON.stringify({ username: 'demo', password: 'demo1234' }) });
    } catch (e) { /* ignore */ }
  }

  try {
    const me = await api('/api/me');
    enterApp(me.user);
  } catch (e) {
    showLogin();
    if (new URLSearchParams(location.search).get('mode') === 'register') setAuthMode('register');
  }
}

function renderExamples() {
  const ex = (state.meta && state.meta.examples) || [];
  if (!ex.length) return;
  const routes = (state.meta && state.meta.routes) || [];
  const labelOf = (k) => { const r = routes.find((x) => x.key === k); return r ? r.label : k; };
  const html = ex.map((e) =>
    `<button type="button" class="example-card" data-route="${esc(e.route)}">` +
    `<span class="example-k"><i class="dot ${ROUTE_DOT[e.route] || ''}"></i>${esc(labelOf(e.route))}</span>` +
    `<span class="example-t">${esc(e.text)}</span>` +
    `<span class="example-arrow">→</span></button>`).join('');
  const chipsHtml = ex.map((e) =>
    `<button type="button" class="composer-chip" data-route="${esc(e.route)}">${esc(e.text)}</button>`).join('');
  $('#examples').innerHTML = html;
  $('#composer-chips').innerHTML = chipsHtml;
  $$('#examples .example-card, #composer-chips .composer-chip').forEach((b) => {
    b.addEventListener('click', () => {
      const ta = $('#ask-input');
      const t = b.querySelector('.example-t') || b;
      ta.value = t.textContent.trim();
      ta.focus();
      ta.dispatchEvent(new Event('input'));
    });
  });
}

document.addEventListener('DOMContentLoaded', init);
