// AI agent: runs Claude's tool loop in the page. server.py makes each Claude
// call; every tool call is executed here, against the wallet's rules.
(function () {
  'use strict';

  const W = window.WalletApp;
  const { CATEGORIES, money } = window.Policy;
  const MAX_STEPS = 16;

  const $ = (s) => document.querySelector(s);
  const form = $('#ai-form');
  const taskInput = $('#ai-task');
  const startBtn = $('#ai-start');
  const stopBtn = $('#ai-stop');
  const log = $('#ai-log');
  const statusEl = $('#ai-status');
  const usageEl = $('#ai-usage');
  const offline = $('#ai-offline');

  let available = false;
  let running = false;
  let stopRequested = false;
  let inFlight = null; // lets Stop cancel the Claude call we're waiting for
  let currentTaskLabel = '';
  let runsLeft = null; // a number on the hosted demo, which caps AI runs per visitor

  function readyText() {
    if (runsLeft === null) return 'Ready';
    if (runsLeft === 0) return 'No AI runs left today';
    return `Ready · ${runsLeft} run${runsLeft === 1 ? '' : 's'} left today`;
  }

  function shortLabel(task) {
    const t = task.replace(/\s+/g, ' ').trim();
    return t.length > 60 ? t.slice(0, 57).trimEnd() + '…' : t;
  }

  // ---------- server ----------
  async function checkServer() {
    try {
      const r = await fetch('/api/agent/health', { cache: 'no-store' });
      if (!r.ok) throw new Error(String(r.status));
      const data = await r.json();
      $('#ai-model').textContent = data.model || 'Claude';
      available = true;
      offline.hidden = true;
      runsLeft = typeof data.runs_left === 'number' ? data.runs_left : null;
      setStatus('ready', readyText());
    } catch (e) {
      available = false;
      offline.hidden = false;
      offline.innerHTML = 'The AI agent needs the app’s server. Stop any other server on this port, then run ' +
        '<code>.venv\\Scripts\\python.exe server.py</code> and reload. See README.md for setup.';
      setStatus('paused', 'Server not running');
    }
    updateButtons();
  }

  async function step(messages) {
    const r = await fetch('/api/agent/step', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ messages }),
      signal: inFlight.signal,
    });
    let data = {};
    try { data = await r.json(); } catch (e) { /* non-JSON error */ }
    if (!r.ok) throw new Error(data.error || `Server error ${r.status}`);
    return data;
  }

  // ---------- tools ----------
  async function runTool(block) {
    const input = block.input || {};
    if (block.name === 'get_wallet_status') {
      return { content: JSON.stringify(W.status()) };
    }
    if (block.name === 'request_purchase') {
      const amount = Number(input.amount);
      const merchant = typeof input.merchant === 'string' ? input.merchant.trim() : '';
      const category = input.category;
      if (!merchant || !CATEGORIES.includes(category) || !isFinite(amount)) {
        return { content: 'Invalid request: merchant, a listed category and a numeric amount are required.', is_error: true };
      }
      const tx = await W.submit({
        merchant: merchant.slice(0, 80),
        category,
        amount,
        purpose: String(input.purpose || '').slice(0, 160),
      }, 'ai', { kind: 'ai', label: currentTaskLabel }, () => stopRequested);
      if (!tx) return null; // stopped while it waited its turn
      const outcome = {
        approved: `Approved. ${money(tx.amount)} spent at ${tx.merchant}.`,
        pending: `Pending: ${tx.reason}. Nothing is spent until the owner approves. Don't buy it again.`,
        blocked: `Blocked: ${tx.reason}. Nothing was spent.`,
      }[tx.status];
      return { content: JSON.stringify({ status: tx.status, message: outcome }), tx };
    }
    return { content: `Unknown tool: ${block.name}`, is_error: true };
  }

  // ---------- loop ----------
  async function run(task) {
    running = true;
    stopRequested = false;
    inFlight = new AbortController();
    currentTaskLabel = shortLabel(task);
    W.setBusy(true);
    updateButtons();
    log.innerHTML = '';
    let inTok = 0, outTok = 0;
    usageEl.textContent = '';
    addEntry('task', `<strong>Task:</strong> ${esc(task)}`);
    setStatus('working', 'Thinking…');

    const messages = [{ role: 'user', content: task }];
    let finished = false;

    try {
      for (let i = 0; i < MAX_STEPS; i++) {
        if (stopRequested) break;
        const thinkingEl = addEntry('pending-step', '<span class="spinner"></span> Claude is thinking…');
        const res = await step(messages);
        if (stopRequested) break; // never act on a reply that arrives after Stop
        if (typeof res.runs_left === 'number') runsLeft = res.runs_left;
        thinkingEl.remove();

        inTok += res.usage ? res.usage.input_tokens : 0;
        outTok += res.usage ? res.usage.output_tokens : 0;
        usageEl.textContent = `${(inTok + outTok).toLocaleString()} tokens used`;

        // Keep Claude's content exactly as returned (thinking blocks included).
        messages.push({ role: 'assistant', content: res.content });
        renderAssistant(res.content);

        if (res.stop_reason === 'pause_turn') continue;
        if (res.stop_reason === 'refusal') {
          addEntry('error', 'Claude declined this task.');
          finished = true;
          break;
        }
        if (res.stop_reason === 'max_tokens') {
          addEntry('error', 'Claude’s reply was cut off (output limit reached).');
          finished = true;
          break;
        }
        if (res.stop_reason !== 'tool_use') { finished = true; break; }

        const results = [];
        for (const block of res.content) {
          if (block.type !== 'tool_use') continue;
          if (stopRequested) break; // one reply can ask for several purchases
          const out = await runTool(block);
          if (!out) break;
          renderToolResult(block, out);
          results.push({
            type: 'tool_result',
            tool_use_id: block.id,
            content: out.content,
            ...(out.is_error ? { is_error: true } : {}),
          });
          await sleep(250);
        }
        messages.push({ role: 'user', content: results });
        setStatus('working', 'Thinking…');
      }
      if (!stopRequested && !finished) addEntry('note', `Stopped after ${MAX_STEPS} steps.`);
    } catch (e) {
      if (!stopRequested) addEntry('error', esc(e.message || String(e))); // Stop cancels the call, which lands here
      if (runsLeft !== null) checkServer(); // a cap may have been reached
    } finally {
      log.querySelectorAll('.pending-step').forEach(el => el.remove());
      if (stopRequested) addEntry('note', 'Stopped by you. This run won’t buy anything else. Purchases already made or held stay as they are.');
      running = false;
      W.setBusy(false);
      setStatus('ready', readyText());
      updateButtons();
    }
  }

  // ---------- rendering ----------
  function renderAssistant(content) {
    for (const b of content) {
      if (b.type === 'thinking' && b.thinking && b.thinking.trim()) {
        addEntry('thinking', `<details><summary>Claude’s reasoning</summary><p>${fmt(b.thinking)}</p></details>`);
      } else if (b.type === 'text' && b.text && b.text.trim()) {
        addEntry('say', fmt(b.text));
      } else if (b.type === 'tool_use' && b.name === 'get_wallet_status') {
        addEntry('tool', 'Checking the wallet’s budget…');
      }
    }
  }

  function renderToolResult(block, out) {
    if (block.name !== 'request_purchase') return;
    const tx = out.tx;
    if (!tx) {
      addEntry('error', esc(out.content));
      return;
    }
    const li = addEntry('purchase ' + tx.status, purchaseHtml(tx));
    li.dataset.tx = tx.id;
    li.dataset.status = tx.status;
  }

  function purchaseHtml(tx) {
    const label = { approved: 'Approved', pending: 'Needs you', blocked: 'Blocked', denied: 'Denied' }[tx.status] || tx.status;
    return `
      <span class="badge ${tx.status}">${label}</span>
      <span class="ai-purchase-body"><strong>${esc(tx.merchant)}</strong> <span class="cat">${esc(tx.category)}</span>
        <span class="ai-amount">${money(tx.amount)}</span><br>
        <span class="ai-reason">${esc(tx.reason)}</span>
        ${tx.purpose ? `<span class="ai-purpose"> · ${esc(tx.purpose)}</span>` : ''}</span>
      ${tx.status === 'pending' ? `
        <span class="ai-actions">
          <button type="button" class="btn small danger-ghost" data-ai-deny="${tx.id}">Deny</button>
          <button type="button" class="btn small primary" data-ai-approve="${tx.id}">Approve</button>
        </span>` : ''}`;
  }

  // Keep the run's purchase cards in step with the wallet (approved or denied
  // here, in the approval queue, or wiped by Reset demo).
  function syncPurchases() {
    const cards = log.querySelectorAll('[data-tx]');
    for (const el of cards) {
      const tx = W.getTx(el.dataset.tx);
      if (!tx) { if (!running) { log.innerHTML = ''; usageEl.textContent = ''; } return; }
      if (el.dataset.status !== tx.status) {
        el.className = 'ai-entry purchase ' + tx.status;
        el.innerHTML = purchaseHtml(tx);
        el.dataset.status = tx.status;
      }
    }
  }

  function addEntry(kind, html) {
    const li = document.createElement('li');
    li.className = 'ai-entry ' + kind;
    li.innerHTML = html;
    log.appendChild(li);
    li.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    return li;
  }

  function setStatus(kind, text) {
    statusEl.className = 'agent-status ' + kind;
    statusEl.innerHTML = `<span class="dot"></span>${esc(text)}`;
  }

  function updateButtons() {
    startBtn.disabled = !available || running;
    stopBtn.hidden = !running;
    taskInput.disabled = running;
  }

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, ch =>
      ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]));
  }
  // Escape, then allow **bold** and line breaks.
  function fmt(s) {
    return esc(s).replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>').replace(/\n/g, '<br>');
  }
  function sleep(ms) { return new Promise(r => setTimeout(r, ms)); }

  // ---------- wiring ----------
  form.addEventListener('submit', (e) => {
    e.preventDefault();
    const task = taskInput.value.trim();
    if (!task || running || !available) return;
    if (W.isBusy()) { W.toast('Wait for the current scenario to finish'); return; }
    run(task);
  });
  stopBtn.addEventListener('click', () => {
    stopRequested = true;
    if (inFlight) inFlight.abort();
    setStatus('working', 'Stopping…');
  });
  $('#ai-examples').addEventListener('click', (e) => {
    const b = e.target.closest('[data-task]');
    if (!b || running) return;
    taskInput.value = b.dataset.task;
    taskInput.focus();
  });
  log.addEventListener('click', (e) => {
    const a = e.target.closest('[data-ai-approve]');
    const d = e.target.closest('[data-ai-deny]');
    if (a) W.approve(a.dataset.aiApprove);
    if (d) W.deny(d.dataset.aiDeny);
  });
  W.onRender(syncPurchases);
  taskInput.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) form.requestSubmit();
  });

  checkServer();
})();
