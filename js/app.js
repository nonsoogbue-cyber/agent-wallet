(function () {
  'use strict';

  const { CATEGORIES, DEFAULT_RULES, evaluate, spendSummary, money } = window.Policy;
  const STORE_KEY = 'agent-wallet-v1';
  const START_BALANCE = 1000;
  const TOP_UP = 250;

  const $ = (s) => document.querySelector(s);
  const $$ = (s) => Array.from(document.querySelectorAll(s));

  // ---------- state ----------
  function freshState() {
    return {
      balance: START_BALANCE,
      rules: JSON.parse(JSON.stringify(DEFAULT_RULES)),
      transactions: [],
    };
  }

  // The saved wallet, or null if there isn't a readable one.
  function readSaved() {
    try {
      const raw = localStorage.getItem(STORE_KEY);
      if (!raw) return null;
      const s = JSON.parse(raw);
      s.rules = Object.assign({}, DEFAULT_RULES, s.rules);
      s.transactions = Array.isArray(s.transactions) ? s.transactions : [];
      if (typeof s.balance !== 'number') s.balance = START_BALANCE;
      return s;
    } catch (e) {
      return null;
    }
  }

  let state = readSaved() || freshState();
  let saving = true; // false once the browser refuses to save: then only this tab's copy is right
  let filter = 'all';
  let busy = false;
  const expanded = new Set();

  function save() {
    if (!saving) return; // a late success would overwrite newer history from another tab
    state.version = `${Date.now()}-${Math.random()}`;
    try { localStorage.setItem(STORE_KEY, JSON.stringify(state)); } catch (e) { saving = false; }
  }

  // The latest wallet's version, kept in IndexedDB. A tab can be let in before the last
  // tab's localStorage write reaches it, but IndexedDB is always up to date, so comparing
  // the two shows whether to wait. If IndexedDB is unavailable, this does nothing.
  const versions = new Promise((resolve) => {
    try {
      const open = indexedDB.open(STORE_KEY, 1);
      open.onupgradeneeded = () => open.result.createObjectStore('version');
      open.onsuccess = () => resolve(open.result);
      open.onerror = () => resolve(null);
      setTimeout(() => resolve(null), 1000); // never let a stuck database hold up the wallet
    } catch (e) { resolve(null); }
  });

  async function latestVersion(set) {
    const db = await versions;
    if (!db) return undefined;
    return new Promise((resolve) => {
      try {
        const t = db.transaction('version', set ? 'readwrite' : 'readonly');
        const r = set ? t.objectStore('version').put(set, 'latest') : t.objectStore('version').get('latest');
        t.oncomplete = () => resolve(r.result);
        t.onabort = () => resolve(undefined);
      } catch (e) { resolve(undefined); }
    });
  }

  // Every change goes through here. The browser lets one tab in at a time, and that
  // tab starts from the latest saved wallet, so two tabs can't both spend the same
  // budget or overwrite each other's history. Changes run in the order they're made.
  async function change(fn) {
    let started = false;
    const go = async () => {
      started = true;
      if (saving) {
        const latest = await latestVersion();
        let saved = readSaved();
        // Give up after a second: the saved wallet may have been cleared by hand.
        for (const end = Date.now() + 1000; latest && (!saved || saved.version !== latest) && Date.now() < end; saved = readSaved()) {
          await new Promise(r => setTimeout(r, 5));
        }
        state = saved || state;
      }
      const result = fn();
      if (saving && state.version) await latestVersion(state.version);
      return result;
    };
    if (!navigator.locks) return go();
    try {
      return await navigator.locks.request(STORE_KEY, go);
    } catch (e) {
      if (started) throw e;
      return go(); // some browsers refuse locks when site data is blocked
    }
  }

  // ---------- actions ----------
  // Where a purchase came from: { kind: 'ai' | 'scenario' | 'custom', label }.
  function originOf(t) {
    if (t.origin) return t.origin;
    if (t.source === 'ai') return { kind: 'ai', label: 'Earlier AI task' };
    if (t.source === 'you') return { kind: 'custom', label: 'Custom request' };
    return { kind: 'scenario', label: 'Simulated agent' };
  }

  function originText(o) {
    if (o.kind === 'ai') return `AI task: “${o.label}”`;
    if (o.kind === 'scenario') return `Simulated scenario: ${o.label}`;
    return 'Custom request';
  }

  // cancelled: checked once it's this purchase's turn, so Stop also covers one that is queued.
  function submit(req, source, origin, cancelled) {
    return change(() => (cancelled && cancelled() ? null : submitNow(req, source, origin)));
  }

  function submitNow(req, source, origin) {
    const now = Date.now();
    const decision = evaluate(req, state.rules, state, now);
    const tx = {
      id: now.toString(36) + Math.random().toString(36).slice(2, 7),
      createdAt: now,
      settledAt: decision.status === 'approved' ? now : null,
      amount: Math.round(Number(req.amount) * 100) / 100,
      merchant: String(req.merchant).trim(),
      category: req.category,
      purpose: req.purpose || '',
      source: source || 'agent',
      origin: origin || null,
      status: decision.status,
      reason: decision.reason,
      rule: decision.rule,
      trace: decision.trace,
    };
    if (tx.status === 'approved') state.balance = round(state.balance - tx.amount);
    state.transactions.unshift(tx);
    save();
    render();
    flash(tx.id);
    return tx;
  }

  function approve(id) { return change(() => approveNow(id)); }
  function deny(id) { return change(() => denyNow(id)); }

  function approveNow(id) {
    const tx = state.transactions.find(t => t.id === id);
    if (!tx || tx.status !== 'pending') return;
    const now = Date.now();
    // Re-check every hard rule against today's numbers; only the approval gate is waived.
    const others = { balance: state.balance, transactions: state.transactions.filter(t => t.id !== id) };
    const d = evaluate(tx, state.rules, others, now, { skipApproval: true });
    tx.trace = d.trace;
    tx.rule = d.rule;
    if (d.status === 'approved') {
      tx.status = 'approved';
      tx.settledAt = now;
      tx.reason = 'Approved by you';
      state.balance = round(state.balance - tx.amount);
      toast(`Approved ${money(tx.amount)} at ${tx.merchant}`);
    } else {
      tx.status = 'blocked';
      tx.reason = 'Couldn’t approve: ' + d.reason.charAt(0).toLowerCase() + d.reason.slice(1);
      toast(tx.reason, 'bad');
    }
    save();
    render();
    flash(tx.id);
  }

  function denyNow(id) {
    const tx = state.transactions.find(t => t.id === id);
    if (!tx || tx.status !== 'pending') return;
    tx.status = 'denied';
    tx.reason = 'Denied by you';
    save();
    render();
    toast(`Denied ${money(tx.amount)} at ${tx.merchant}`);
  }

  async function runQueue(requests, label) {
    if (busy) return;
    busy = true;
    render();
    setAgentStatus('working', label ? `Running: ${label}` : 'Shopping…');
    let counts = { approved: 0, pending: 0, blocked: 0 };
    for (const r of requests) {
      await sleep(450);
      const tx = await submit(r, 'agent', { kind: 'scenario', label: label || 'Run once' });
      counts[tx.status] = (counts[tx.status] || 0) + 1;
    }
    busy = false;
    render();
    const parts = [];
    if (counts.approved) parts.push(`${counts.approved} approved`);
    if (counts.pending) parts.push(`${counts.pending} held`);
    if (counts.blocked) parts.push(`${counts.blocked} blocked`);
    if (parts.length) toast(parts.join(' · '));
  }

  // ---------- rendering ----------
  function render() {
    renderWallet();
    renderRules();
    renderApprovals();
    renderActivity();
    $$('.scenario, #run-agent-btn').forEach(b => { b.disabled = busy; });
    renderListeners.forEach(fn => { try { fn(); } catch (e) { console.error(e); } });
  }
  const renderListeners = [];

  function renderWallet() {
    const now = Date.now();
    const s = spendSummary(state.transactions, now);
    const r = state.rules;
    $('#balance').textContent = money(state.balance);
    meter('today', s.today, r.dailyBudget, `${money(s.today)} of ${money(r.dailyBudget)}`);
    meter('month', s.month, r.monthlyBudget, `${money(s.month)} of ${money(r.monthlyBudget)}`);
    meter('rate', s.lastHour, r.maxPerHour, `${s.lastHour} of ${r.maxPerHour}`);
  }

  function meter(key, used, cap, text) {
    const pct = cap > 0 ? Math.min(100, (used / cap) * 100) : (used > 0 ? 100 : 0);
    const bar = $(`#${key}-bar`);
    bar.style.width = pct + '%';
    bar.classList.toggle('warn', pct >= 75 && pct < 100);
    bar.classList.toggle('full', pct >= 100);
    $(`#${key}-text`).textContent = text;
  }

  function renderRules() {
    const r = state.rules;
    const form = $('#rules-form');
    ['perPurchaseLimit', 'dailyBudget', 'monthlyBudget', 'approvalThreshold', 'maxPerHour'].forEach(k => {
      const input = form.elements[k];
      if (document.activeElement !== input) input.value = r[k];
    });

    $('#category-chips').innerHTML = CATEGORIES.map(c => {
      const on = r.allowedCategories.includes(c);
      return `<button type="button" class="chip ${on ? 'on' : ''}" data-cat="${esc(c)}" aria-pressed="${on}">${on ? '✓ ' : ''}${esc(c)}</button>`;
    }).join('');

    $('#blocked-tags').innerHTML = r.blockedMerchants.length
      ? r.blockedMerchants.map((m, i) =>
          `<span class="tag">${esc(m)}<button type="button" data-unblock="${i}" aria-label="Unblock ${esc(m)}">×</button></span>`).join('')
      : '<span class="muted small">None</span>';

    $('#pause-toggle').checked = r.paused;
    $('#pause-label').textContent = r.paused ? 'Agent paused' : 'Agent active';
    document.body.classList.toggle('paused', r.paused);
    if (!busy) setAgentStatus(r.paused ? 'paused' : 'ready');
  }

  function renderApprovals() {
    const pending = state.transactions.filter(t => t.status === 'pending');
    $('#approvals-count').textContent = pending.length;
    $('#approvals-count').classList.toggle('hot', pending.length > 0);
    $('#approvals-card').classList.toggle('attention', pending.length > 0);
    $('#approvals-empty').hidden = pending.length > 0;

    // Group held purchases by the task or scenario that asked for them.
    approvalGroups = [];
    const byKey = new Map();
    pending.forEach(t => {
      const o = originOf(t);
      const key = o.kind + '|' + o.label;
      if (!byKey.has(key)) { byKey.set(key, { origin: o, items: [] }); approvalGroups.push(byKey.get(key)); }
      byKey.get(key).items.push(t);
    });

    $('#approvals').innerHTML = approvalGroups.map((g, gi) => {
      const total = g.items.reduce((a, t) => a + t.amount, 0);
      return `
      <li class="approval-group">
        <div class="group-head">
          <span class="group-title"><span class="cat src src-${g.origin.kind}">${kindLabel(g.origin.kind)}</span> ${esc(originText(g.origin))}</span>
          ${g.items.length > 1 ? `<button class="btn small" data-approve-all="${gi}">Approve all ${g.items.length} · ${money(total)}</button>` : ''}
        </div>
        <ul class="approvals-inner">${g.items.map(approvalItem).join('')}</ul>
      </li>`;
    }).join('');
  }
  let approvalGroups = [];

  function kindLabel(kind) {
    return { ai: 'AI agent', scenario: 'Scenario', custom: 'Custom' }[kind] || kind;
  }

  function approvalItem(t) {
    return `
      <li class="approval" data-id="${t.id}">
        <div class="approval-main">
          <div class="amount">${money(t.amount)}</div>
          <div>
            <div class="merchant">${esc(t.merchant)} <span class="cat">${esc(t.category)}</span></div>
            <div class="purpose">${esc(t.purpose) || '<span class="muted">No purpose given</span>'}</div>
            <div class="reason">${esc(t.reason)}</div>
          </div>
        </div>
        <div class="approval-actions">
          <button class="btn danger-ghost" data-deny="${t.id}">Deny</button>
          <button class="btn primary" data-approve="${t.id}">Approve</button>
        </div>
      </li>`;
  }

  function renderActivity() {
    const all = state.transactions;
    const list = filter === 'all' ? all : all.filter(t => t.status === filter);
    const c = { approved: 0, pending: 0, blocked: 0, denied: 0 };
    all.forEach(t => { c[t.status] = (c[t.status] || 0) + 1; });
    const spent = all.filter(t => t.status === 'approved').reduce((a, t) => a + t.amount, 0);
    const stopped = all.filter(t => t.status === 'blocked' || t.status === 'denied').reduce((a, t) => a + t.amount, 0);

    $('#stats').innerHTML = all.length ? `
      <div class="stat"><span>${all.length}</span>requests</div>
      <div class="stat good"><span>${money(spent)}</span>spent</div>
      <div class="stat bad"><span>${money(stopped)}</span>stopped by rules or you</div>` : '';

    $$('.filter').forEach(b => {
      const f = b.dataset.filter;
      b.classList.toggle('active', f === filter);
      const n = f === 'all' ? all.length : (c[f] || 0);
      b.textContent = `${labelFor(f)}${n ? ' ' + n : ''}`;
    });

    $('#activity-empty').hidden = list.length > 0;
    $('#activity-empty').textContent = all.length
      ? 'Nothing matches this filter.'
      : 'No activity yet. Run a scenario to see your rules at work.';

    $('#activity').innerHTML = list.map(t => {
      const open = expanded.has(t.id);
      return `
      <li class="tx ${t.status}" data-id="${t.id}">
        <button class="tx-row" data-toggle="${t.id}" aria-expanded="${open}">
          <span class="badge ${t.status}">${badgeText(t.status)}</span>
          <span class="tx-body">
            <span class="tx-top"><strong>${esc(t.merchant)}</strong> <span class="cat">${esc(t.category)}</span> <span class="cat src src-${originOf(t).kind}" title="${esc(originText(originOf(t)))}">${kindLabel(originOf(t).kind)}</span></span>
            <span class="tx-reason">${esc(t.reason)}</span>
            ${t.purpose ? `<span class="tx-purpose">“${esc(t.purpose)}”</span>` : ''}
          </span>
          <span class="tx-right">
            <span class="tx-amount">${t.status === 'approved' ? '−' : ''}${money(t.amount)}</span>
            <span class="tx-time">${timeAgo(t.createdAt)}</span>
          </span>
        </button>
        ${open ? traceHtml(t) : ''}
      </li>`;
    }).join('');
  }

  function traceHtml(t) {
    return `<ol class="trace">${t.trace.map(s => `
      <li class="${s.hold ? 'hold' : s.pass ? 'pass' : 'fail'}">
        <span class="mark">${s.hold ? '⏸' : s.pass ? '✓' : '✕'}</span>${esc(s.label)}
      </li>`).join('')}</ol>`;
  }

  function labelFor(f) {
    return { all: 'All', approved: 'Approved', pending: 'Held', blocked: 'Blocked', denied: 'Denied' }[f];
  }

  function badgeText(s) {
    return { approved: 'Approved', pending: 'Held', blocked: 'Blocked', denied: 'Denied' }[s] || s;
  }

  function setAgentStatus(kind, text) {
    const el = $('#agent-status');
    el.className = 'agent-status ' + kind;
    el.innerHTML = `<span class="dot"></span>${esc(text || { ready: 'Ready', paused: 'Paused', working: 'Shopping…' }[kind])}`;
  }

  function flash(id) {
    requestAnimationFrame(() => {
      document.querySelectorAll(`[data-id="${id}"]`).forEach(el => {
        el.classList.add('flash');
        setTimeout(() => el.classList.remove('flash'), 1200);
      });
    });
  }

  let toastTimer;
  function toast(msg, tone) {
    const el = $('#toast');
    el.textContent = msg;
    el.className = 'toast show ' + (tone || '');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { el.className = 'toast'; }, 2600);
  }

  // ---------- helpers ----------
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, ch =>
      ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]));
  }
  function round(n) { return Math.round(n * 100) / 100; }
  function sleep(ms) { return new Promise(r => setTimeout(r, ms)); }
  function timeAgo(ts) {
    const s = Math.round((Date.now() - ts) / 1000);
    if (s < 10) return 'just now';
    if (s < 60) return `${s}s ago`;
    const m = Math.round(s / 60);
    if (m < 60) return `${m}m ago`;
    const h = Math.round(m / 60);
    if (h < 24) return `${h}h ago`;
    return new Date(ts).toLocaleDateString();
  }

  // ---------- wiring ----------
  function bind() {
    const customCat = $('#custom-category');
    customCat.innerHTML = CATEGORIES.map(c => `<option>${esc(c)}</option>`).join('');

    $('#rules-form').addEventListener('input', (e) => {
      const name = e.target.name;
      if (!name || !(name in DEFAULT_RULES)) return;
      const v = Number(e.target.value);
      if (e.target.value === '' || !isFinite(v) || v < 0) return;
      change(() => {
        state.rules[name] = name === 'maxPerHour' ? Math.floor(v) : v;
        save();
        renderWallet();
      });
    });
    $('#rules-form').addEventListener('change', () => render());
    $('#rules-form').addEventListener('submit', (e) => e.preventDefault());

    $('#category-chips').addEventListener('click', (e) => {
      const b = e.target.closest('[data-cat]');
      if (!b) return;
      const cat = b.dataset.cat;
      change(() => {
        const list = state.rules.allowedCategories;
        state.rules.allowedCategories = list.includes(cat) ? list.filter(c => c !== cat) : list.concat(cat);
        save();
        render();
      });
    });

    const addBlocked = () => {
      const input = $('#blocked-input');
      const v = input.value.trim();
      if (!v) return;
      change(() => {
        if (state.rules.blockedMerchants.some(m => m.toLowerCase() === v.toLowerCase())) return;
        state.rules.blockedMerchants.push(v);
        save();
        render();
        toast(`Blocked ${v}`);
      });
      input.value = '';
    };
    $('#blocked-add').addEventListener('click', addBlocked);
    $('#blocked-input').addEventListener('keydown', (e) => {
      if (e.key === 'Enter') { e.preventDefault(); addBlocked(); }
    });
    $('#blocked-tags').addEventListener('click', (e) => {
      const b = e.target.closest('[data-unblock]');
      if (!b) return;
      const name = state.rules.blockedMerchants[Number(b.dataset.unblock)];
      change(() => {
        state.rules.blockedMerchants = state.rules.blockedMerchants.filter(m => m !== name);
        save();
        render();
      });
    });

    $('#pause-toggle').addEventListener('change', (e) => {
      const paused = e.target.checked;
      change(() => {
        state.rules.paused = paused;
        save();
        render();
        toast(paused ? 'Agent paused: all purchases will be blocked' : 'Agent resumed');
      });
    });

    $('#add-funds-btn').addEventListener('click', () => {
      change(() => {
        state.balance = round(state.balance + TOP_UP);
        save();
        render();
        toast(`Added ${money(TOP_UP)} demo credits`);
      });
    });

    $('#reset-btn').addEventListener('click', () => {
      if (busy) return;
      if (!confirm('Reset the demo? This clears all activity and restores default rules.')) return;
      change(() => {
        state = freshState();
        expanded.clear();
        filter = 'all';
        save();
        render();
        toast('Demo reset');
      });
    });

    $$('.scenario').forEach(b => b.addEventListener('click', () => {
      runQueue(window.Agent.scenario(b.dataset.scenario), b.querySelector('strong').textContent);
    }));
    $('#run-agent-btn').addEventListener('click', () => runQueue([window.Agent.next()]));

    $('#custom-toggle').addEventListener('click', () => {
      const f = $('#custom-form');
      f.hidden = !f.hidden;
      $('#custom-toggle').setAttribute('aria-expanded', String(!f.hidden));
    });
    $('#custom-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const f = e.target.elements;
      const tx = await submit({
        amount: Number(f.amount.value),
        merchant: f.merchant.value,
        category: f.category.value,
        purpose: f.purpose.value,
      }, 'you', { kind: 'custom', label: 'Custom request' });
      toast(`${badgeText(tx.status)}: ${tx.reason}`, tx.status === 'blocked' ? 'bad' : '');
    });

    $('#approvals').addEventListener('click', (e) => {
      const all = e.target.closest('[data-approve-all]');
      if (all) {
        const g = approvalGroups[Number(all.dataset.approveAll)];
        // Oldest first, so budgets fill in the order the agent asked.
        if (g) g.items.slice().reverse().forEach(t => approve(t.id));
        return;
      }
      const a = e.target.closest('[data-approve]');
      const d = e.target.closest('[data-deny]');
      if (a) approve(a.dataset.approve);
      if (d) deny(d.dataset.deny);
    });

    $$('.filter').forEach(b => b.addEventListener('click', () => {
      filter = b.dataset.filter;
      renderActivity();
    }));

    $('#activity').addEventListener('click', (e) => {
      const row = e.target.closest('[data-toggle]');
      if (!row) return;
      const id = row.dataset.toggle;
      expanded.has(id) ? expanded.delete(id) : expanded.add(id);
      renderActivity();
    });

    // Another tab changed the same wallet: show its version straight away.
    window.addEventListener('storage', (e) => {
      if (e.key !== STORE_KEY) return;
      if (!saving) return; // this tab's copy has purchases that couldn't be saved
      state = readSaved() || state;
      render();
    });

    // Keep "x ago" labels and hourly meters fresh.
    setInterval(() => { renderWallet(); renderActivity(); }, 30000);
  }

  // What the AI agent can see about its own budget (not the blocked-merchant list).
  function status() {
    const now = Date.now();
    const s = spendSummary(state.transactions, now);
    const r = state.rules;
    const left = (cap, used) => round(Math.max(0, cap - used));
    return {
      agent_paused: r.paused,
      balance: state.balance,
      per_purchase_limit: r.perPurchaseLimit,
      approval_needed_above: r.approvalThreshold,
      daily_budget: r.dailyBudget,
      daily_budget_left: left(r.dailyBudget, s.today),
      monthly_budget: r.monthlyBudget,
      monthly_budget_left: left(r.monthlyBudget, s.month),
      purchases_left_this_hour: Math.max(0, r.maxPerHour - s.lastHour),
      allowed_categories: r.allowedCategories.slice(),
      recent_activity: recentActivity(now),
    };
  }

  // The last week's purchases (newest first, at most 20), with the owner's
  // decisions, so the agent doesn't rebuy what was denied or is still waiting.
  const OUTCOME = {
    approved: 'bought',
    pending: 'waiting for the owner’s approval',
    blocked: 'blocked by a rule',
    denied: 'denied by the owner',
  };
  function recentActivity(now) {
    const WEEK = 7 * 24 * 60 * 60 * 1000;
    return state.transactions
      .filter(t => now - t.createdAt < WEEK)
      .slice(0, 20)
      .map(t => {
        const item = {
          when: agoText(now - t.createdAt),
          merchant: t.merchant,
          category: t.category,
          amount: t.amount,
          purpose: t.purpose,
          outcome: OUTCOME[t.status] || t.status,
          requested_by: originText(originOf(t)),
        };
        if (t.status === 'approved' && t.reason === 'Approved by you') item.outcome = 'bought after the owner approved it';
        if (t.status === 'blocked') item.reason = t.reason;
        return item;
      });
  }
  function agoText(ms) {
    const m = Math.round(ms / 60000);
    if (m < 1) return 'just now';
    if (m < 60) return `${m} min ago`;
    const h = Math.round(m / 60);
    if (h < 24) return `${h} h ago`;
    return `${Math.round(h / 24)} days ago`;
  }

  function setExternalBusy(on) {
    busy = on;
    render();
    if (on) setAgentStatus('working', 'AI agent working…');
  }

  window.WalletApp = {
    submit, status, approve, deny, toast, money,
    setBusy: setExternalBusy,
    isBusy: () => busy,
    getTx: (id) => state.transactions.find(t => t.id === id),
    onRender: (fn) => renderListeners.push(fn),
  };

  bind();
  render();
})();
