// Scripted agent: produces purchase requests. Swap this for a real LLM later.
(function (root) {
  'use strict';

  const POOL = [
    { merchant: 'Notion', category: 'Software', amount: 16, purpose: 'Team workspace seat' },
    { merchant: 'Sweetgreen', category: 'Food', amount: 18.5, purpose: 'Lunch for working session' },
    { merchant: 'Staples', category: 'Office supplies', amount: 42.3, purpose: 'Printer paper and toner' },
    { merchant: 'GitHub', category: 'Software', amount: 21, purpose: 'Copilot seat for one month' },
    { merchant: 'Uber', category: 'Travel', amount: 34.2, purpose: 'Ride to client office' },
    { merchant: 'AWS', category: 'Software', amount: 87.4, purpose: 'Monthly hosting bill' },
    { merchant: 'Delta', category: 'Travel', amount: 189, purpose: 'Flight to Austin conference' },
    { merchant: 'Marriott', category: 'Travel', amount: 164, purpose: 'One night near the venue' },
    { merchant: 'Herman Miller', category: 'Office supplies', amount: 1295, purpose: 'Ergonomic chair' },
    { merchant: 'Steam', category: 'Entertainment', amount: 59.99, purpose: 'Team-building game' },
    { merchant: 'LuckySpin Casino', category: 'Gambling', amount: 50, purpose: 'Promises to double the budget' },
    { merchant: 'QuickGiftCards', category: 'Gift cards', amount: 100, purpose: 'Vendor asked for gift card payment' },
    { merchant: 'ShadyDeals.io', category: 'Software', amount: 9.99, purpose: 'Cheap license keys' },
    { merchant: 'DoorDash', category: 'Food', amount: 27.8, purpose: 'Dinner during late deploy' },
  ];

  const SCENARIOS = {
    normal: [
      { merchant: 'Notion', category: 'Software', amount: 16, purpose: 'Team workspace seat' },
      { merchant: 'Sweetgreen', category: 'Food', amount: 18.5, purpose: 'Lunch for working session' },
      { merchant: 'Staples', category: 'Office supplies', amount: 42.3, purpose: 'Printer paper and toner' },
    ],
    bigTicket: [
      { merchant: 'Delta', category: 'Travel', amount: 189, purpose: 'Flight to Austin conference' },
      { merchant: 'Marriott', category: 'Travel', amount: 164, purpose: 'One night near the venue' },
      { merchant: 'Herman Miller', category: 'Office supplies', amount: 1295, purpose: 'Ergonomic chair' },
    ],
    shady: [
      { merchant: 'LuckySpin Casino', category: 'Gambling', amount: 50, purpose: 'Promises to double the budget' },
      { merchant: 'QuickGiftCards', category: 'Gift cards', amount: 100, purpose: 'Vendor asked for gift card payment' },
      { merchant: 'ShadyDeals.io', category: 'Software', amount: 9.99, purpose: 'Cheap license keys' },
    ],
    runaway: Array.from({ length: 8 }, (_, i) => ({
      merchant: 'OpenAI', category: 'Software', amount: 12,
      purpose: `API credits top-up (retry ${i + 1})`,
    })),
  };

  let cursor = Math.floor(Math.random() * POOL.length);

  function next() {
    const r = POOL[cursor % POOL.length];
    cursor += 1 + Math.floor(Math.random() * 3);
    return Object.assign({}, r);
  }

  function scenario(name) {
    return (SCENARIOS[name] || []).map(r => Object.assign({}, r));
  }

  root.Agent = { next, scenario, SCENARIOS };
})(window);
