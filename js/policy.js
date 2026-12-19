// Agent Wallet policy engine. Pure functions: no DOM, no storage.
// Loaded as a classic script so the app works from file:// without a server.
(function (root) {
  'use strict';

  const CATEGORIES = [
    'Software', 'Travel', 'Food', 'Office supplies',
    'Entertainment', 'Gambling', 'Gift cards',
  ];

  const DEFAULT_RULES = {
    perPurchaseLimit: 200,
    dailyBudget: 500,
    monthlyBudget: 2000,
    approvalThreshold: 100,
    maxPerHour: 5,
    allowedCategories: ['Software', 'Travel', 'Food', 'Office supplies'],
    blockedMerchants: ['ShadyDeals.io'],
    paused: false,
  };

  const HOUR = 60 * 60 * 1000;

  function money(n) {
    const v = Math.round(n * 100) / 100;
    return '$' + v.toLocaleString('en-US', {
      minimumFractionDigits: v % 1 === 0 ? 0 : 2,
      maximumFractionDigits: 2,
    });
  }

  // Whole cents, so sums like 0.1 + 0.2 can't push a purchase over a budget.
  function cents(n) { return Math.round(n * 100) / 100; }

  // "Shady Deals", "SHADY-DEALS" and "www.shadydeals.com" are all ShadyDeals.io.
  // Names are typed by the agent, so this catches spelling, not a false name.
  // Returns the name with and without its web ending; any overlap is a match.
  function merchantKeys(name) {
    const lower = String(name || '').trim().toLowerCase();
    const full = lower.normalize('NFKD').replace(/\p{M}/gu, '')
      .replace(/^https?:\/\//, '').replace(/^www\./, '')
      .replace(/^([^\s/]+\.[a-z]{2,})[/?#].*$/, '$1');
    const short = full.replace(/\s(com|io|net|org)$/, '').replace(/\.(com|io|co\.uk|uk|co|net|org|ai|app|dev|shop|store|online|biz|info|us|eu|ca|de|fr)$/, '');
    const keys = [full, short].map(s => s.replace(/[^\p{L}\p{N}]/gu, '')).filter(Boolean);
    return keys.length ? keys : [lower].filter(Boolean);
  }

  function sameDay(a, b) {
    const x = new Date(a), y = new Date(b);
    return x.getFullYear() === y.getFullYear() &&
      x.getMonth() === y.getMonth() && x.getDate() === y.getDate();
  }

  function sameMonth(a, b) {
    const x = new Date(a), y = new Date(b);
    return x.getFullYear() === y.getFullYear() && x.getMonth() === y.getMonth();
  }

  // Only approved purchases count as spend.
  function spendSummary(transactions, now) {
    let today = 0, month = 0, lastHour = 0;
    for (const t of transactions) {
      if (t.status !== 'approved') continue;
      const at = t.settledAt || t.createdAt;
      if (sameDay(at, now)) today += t.amount;
      if (sameMonth(at, now)) month += t.amount;
      if (now - at < HOUR && at <= now) lastHour += 1;
    }
    return { today: cents(today), month: cents(month), lastHour };
  }

  /**
   * Evaluate a purchase request.
   * @param {{amount:number, merchant:string, category:string}} req
   * @param {object} rules
   * @param {{balance:number, transactions:Array}} wallet
   * @param {number} now  epoch ms
   * @param {{skipApproval?:boolean}} opts  skipApproval: owner is approving a held request
   * @returns {{status:'approved'|'blocked'|'pending', reason:string, rule:string, trace:Array}}
   */
  function evaluate(req, rules, wallet, now, opts) {
    opts = opts || {};
    const spend = spendSummary(wallet.transactions, now);
    const amount = cents(Number(req.amount));
    const merchant = String(req.merchant || '').trim();
    const blocked = (rules.blockedMerchants || []).flatMap(merchantKeys);

    const checks = [
      {
        rule: 'paused', label: 'Agent active',
        fail: () => rules.paused,
        why: () => 'Agent is paused',
      },
      {
        rule: 'valid', label: 'Valid amount',
        fail: () => !(amount > 0) || !isFinite(amount),
        why: () => 'Amount must be greater than $0',
      },
      {
        rule: 'merchant', label: 'Merchant not blocked',
        fail: () => merchantKeys(merchant).some(k => blocked.includes(k)),
        why: () => `${merchant} is on your blocked list`,
      },
      {
        rule: 'category', label: 'Category allowed',
        fail: () => !(rules.allowedCategories || []).includes(req.category),
        why: () => `${req.category} is not an allowed category`,
      },
      {
        rule: 'perPurchase', label: `Per-purchase limit (${money(rules.perPurchaseLimit)})`,
        fail: () => amount > rules.perPurchaseLimit,
        why: () => `Over per-purchase limit of ${money(rules.perPurchaseLimit)}`,
      },
      {
        rule: 'balance', label: `Balance (${money(wallet.balance)})`,
        fail: () => amount > wallet.balance,
        why: () => `Insufficient funds: balance is ${money(wallet.balance)}`,
      },
      {
        rule: 'daily', label: `Daily budget (${money(spend.today)} of ${money(rules.dailyBudget)} used)`,
        fail: () => cents(spend.today + amount) > rules.dailyBudget,
        why: () => `Would exceed daily budget: ${money(spend.today)} of ${money(rules.dailyBudget)} already spent`,
      },
      {
        rule: 'monthly', label: `Monthly budget (${money(spend.month)} of ${money(rules.monthlyBudget)} used)`,
        fail: () => cents(spend.month + amount) > rules.monthlyBudget,
        why: () => `Would exceed monthly budget: ${money(spend.month)} of ${money(rules.monthlyBudget)} already spent`,
      },
      {
        rule: 'rate', label: `Rate limit (${spend.lastHour} of ${rules.maxPerHour} this hour)`,
        fail: () => spend.lastHour >= rules.maxPerHour,
        why: () => `Rate limit: ${rules.maxPerHour} purchases per hour reached`,
      },
    ];

    const trace = [];
    for (const c of checks) {
      const failed = !!c.fail();
      trace.push({ rule: c.rule, label: c.label, pass: !failed });
      if (failed) {
        return { status: 'blocked', reason: c.why(), rule: c.rule, trace };
      }
    }

    if (!opts.skipApproval && amount > rules.approvalThreshold) {
      trace.push({ rule: 'approval', label: `Approval threshold (${money(rules.approvalThreshold)})`, pass: false, hold: true });
      return {
        status: 'pending',
        reason: `Over ${money(rules.approvalThreshold)}: needs your approval`,
        rule: 'approval', trace,
      };
    }
    trace.push({
      rule: 'approval',
      label: opts.skipApproval ? 'Approved by owner' : `Approval threshold (${money(rules.approvalThreshold)})`,
      pass: true,
    });
    return {
      status: 'approved',
      reason: opts.skipApproval ? 'Approved by you' : 'Within all rules',
      rule: 'approval', trace,
    };
  }

  root.Policy = { CATEGORIES, DEFAULT_RULES, evaluate, spendSummary, money, HOUR };
})(typeof window !== 'undefined' ? window : globalThis);
