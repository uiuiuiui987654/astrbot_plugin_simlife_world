// In-memory UI checks: no browser or model.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const elements = {};
const requests = [];
const rendered = [];
let identifier = 0;
const context = vm.createContext({
  state: {},
  crypto: { randomUUID: () => 'round-' + (++identifier).toString().padStart(8, '0') },
  $: id => elements[id] || (elements[id] = {
    innerHTML: '', textContent: '', handlers: {},
    classList: { add() {}, remove() {}, toggle() {} },
    addEventListener(event, handler) { this.handlers[event] = handler; }
  }),
  escapeHtml: text => String(text).replace(/</g, '&lt;'),
  fetch: (url, options) => new Promise((resolve, reject) => requests.push({
    url, body: JSON.parse(options.body), resolve: data => resolve({ json: () => Promise.resolve(data) }), reject
  }))
});
vm.runInContext(fs.readFileSync(path.join(__dirname, '../views/life/src/app/07-cooking.js'), 'utf8'), context);
context.clearCookRuntime = () => {};
context.clearCookPoll = () => {};
context.startCookStage = () => {};
context.renderCookResult = data => rendered.push(data);
const settle = () => new Promise(setImmediate);

async function run() {
  context.cookState.dishes = [{ name: '煎蛋' }, { name: '炒饭' }];
  context.state.persona = 'p';
  context.cookState.scheduledMeals = [{ dish: '煎蛋', meal: '午餐', id: 'meal-42', end_at: '2026-11-23T12:30' }];
  context.startCookGame('煎蛋');
  assert.match(elements['cook-meal-event'].innerHTML, /午餐.*12:30/);
  assert.equal(elements['cook-meal-event'].value, '', 'A new round defaults to separate cooking');
  elements['cook-meal-event'].value = 'meal-42';
  context.cookState.scores = [80, 90];
  context.finishCookGame();
  context.finishCookGame();
  context.submitCookResult(context.cookState.submission);
  assert.equal(requests.length, 1, 'Repeated finish and pending retry send just one request');
  assert.equal(requests[0].body.score, 85);
  assert.equal(requests[0].body.meal_event_id, 'meal-42');
  assert.equal(requests[0].url, '/api/cooking/cook?persona=p');
  assert.match(requests[0].body.request_id, /^cook-/);

  requests[0].reject(new Error('response lost'));
  await settle();
  assert.ok(elements['cook-result-dish'].innerHTML.includes('重试保存这次结果'));
  elements['cook-retry-same'].handlers.click();
  assert.equal(requests.length, 2);
  assert.deepEqual(requests[1].body, requests[0].body, 'A retry retains the dish, score and identifier');
  const result = { ok: true, dish: { name: '煎蛋' }, taste: { score: 85 } };
  requests[1].resolve(result);
  await settle();
  assert.equal(context.cookState.result, result);
  assert.equal(rendered.length, 1);
  context.finishCookGame();
  context.submitCookResult(context.cookState.submission);
  assert.equal(requests.length, 2, 'A completed round is not submitted again');

  context.startCookGame('炒饭');
  context.cookState.scores = [90];
  context.finishCookGame();
  assert.notEqual(requests[2].body.request_id, requests[0].body.request_id);
  context.closeCookModal();
  requests[2].resolve({ ok: true, dish: { name: '炒饭' } });
  await settle();
  assert.equal(rendered.length, 1, 'A response arriving after closing cannot render an old result');

  context.startCookGame('煎蛋');
  context.finishCookGame();
  context.startCookGame('炒饭');
  context.finishCookGame();
  const active = context.cookState.submission;
  requests[3].reject(new Error('old failure'));
  await settle();
  assert.equal(context.cookState.submission, active);
  assert.equal(active.pending, true, 'An old failure does not unlock the new submission');
  const current = { ok: true, dish: { name: '炒饭' } };
  requests[4].resolve(current);
  await settle();
  assert.equal(context.cookState.result, current);
  assert.equal(rendered.length, 2);
  context.startCookGame('煎蛋');
  elements['cook-meal-event'].value = 'meal-42';
  context.finishCookGame();
  requests[5].resolve({ ok: false, code: 'meal_unavailable', error: '该餐已结算' });
  await settle();
  assert.match(elements['cook-result-dish'].innerHTML, /按单独下厨保存/);
  elements['cook-retry-same'].handlers.click();
  assert.equal(requests[6].body.meal_event_id, '');
  assert.equal(requests[6].body.request_id, requests[5].body.request_id);
  requests[6].resolve({ ok: true });
  await settle();
  console.log('Cooking submission: duplicate guards, stable retry IDs, new rounds and stale responses passed.');
}

run().catch(error => { console.error(error); process.exitCode = 1; });
