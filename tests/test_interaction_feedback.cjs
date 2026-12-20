// Real feedback logic with in-memory DOM, fetch and timers; no browser.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const elements = {}, requests = [], timers = new Map(), speech = [], feedback = [], gameReplies = [];
let timerId = 0, interactionText = '';
const context = vm.createContext({
  state: { interaction: {} },
  $: id => elements[id] || (elements[id] = {
    innerHTML: '', textContent: '', disabled: false,
    classList: { add() {}, remove() {}, contains() { return true; } },
    addEventListener() {}
  }),
  showSpeech: text => speech.push(text), showToast() {},
  setInteractionReply: text => { interactionText = text; },
  herName: () => '她',
  fetch: (url, options) => new Promise((resolve, reject) => requests.push({
    url, body: options.body && JSON.parse(options.body),
    resolve: data => resolve({ json: () => Promise.resolve(data) }), reject
  })),
  window: { setTimeout: callback => { const id = ++timerId; timers.set(id, callback); return id; } },
  clearTimeout: id => timers.delete(id)
});
for (const file of ['03-interactions-fridge.js', '07-cooking.js', '09-games.js']) {
  vm.runInContext(fs.readFileSync(path.join(__dirname, '../views/life/src/app', file), 'utf8'), context);
}
context.showAffectionFeedback = (...args) => feedback.push(args);
context.showGameReply = text => gameReplies.push(text);
context.setInteractionReply = text => { interactionText = text; };
context.showSpeech = text => speech.push(text);
context.clearCookRuntime = () => {};
const settle = () => new Promise(setImmediate);
function tick(id) { const callback = timers.get(id); assert.ok(callback); timers.delete(id); callback(); }

async function run() {
  context.state.interaction = { busy: true, fromGift: true, affectionAction: 'hug' };
  context.finishInteraction({ ok: false, speech: '', error: '模型调用失败' });
  assert.equal(context.state.interaction.busy, false);
  assert.ok(interactionText.includes('模型调用失败'));
  assert.equal(speech.length, 0, 'System errors are not character speech');
  assert.equal(feedback.length, 0, 'Failed interactions do not animate affection or gift acceptance');
  assert.throws(() => context.interactionReplyText({ ok: true, speech: '' }));

  context.state.interaction = { busy: true, affectionAction: 'hug' };
  context.finishInteraction({ ok: true, speech: '现在还不太熟呢。', rejected: true });
  assert.equal(speech[0], '现在还不太熟呢。');
  assert.equal(feedback.length, 0);

  context.cookState.result = { dish: { name: '煎蛋' }, taste: { label: '意外好吃' } };
  context.cookState.submission = { request_id: 'cook-older0001' };
  context.serveCookedDish();
  context.serveCookedDish();
  assert.equal(requests.length, 1, 'An invitation is only sent once while pending');
  assert.equal(requests[0].body.cooking_request_id, 'cook-older0001');
  assert.ok(!elements['cook-reply'].textContent.includes('往餐桌'));
  requests[0].resolve({ ok: true, id: 'it-test0001' });
  await settle();
  tick(context.cookState.pollTimer);
  requests[1].resolve({ ok: true, response: { ok: false, error: '模型调用失败', speech: '' } });
  await settle();
  assert.ok(elements['cook-reply'].textContent.includes('模型调用失败'));
  assert.equal(elements['cook-serve'].disabled, false);
  assert.equal(context.cookState.serving, null);

  context.serveCookedDish();
  requests[2].resolve({ ok: true, id: 'it-test0002' });
  await settle();
  tick(context.cookState.pollTimer);
  requests[3].resolve({ ok: true, response: { ok: true, speech: '我还不饿，等会儿再吃。' } });
  await settle();
  assert.equal(elements['cook-reply'].textContent, '我还不饿，等会儿再吃。');
  assert.equal(elements['cook-serve'].textContent, '已收到她的回复');
  context.serveCookedDish();
  assert.equal(requests.length, 4, 'Clicking a completed invitation cannot send another request');

  context.closeCookModal();
  context.serveCookedDish();
  requests[4].resolve({ ok: true, id: 'it-test0003' });
  await settle();
  tick(context.cookState.pollTimer);
  context.closeCookModal();
  elements['cook-reply'].textContent = '新的制作';
  requests[5].resolve({ ok: true, response: { ok: true, speech: '上一轮的回复' } });
  await settle();
  assert.equal(elements['cook-reply'].textContent, '新的制作');

  context.pollGameReply('it-game0001', Date.now(), context.gameState.replyVersion);
  tick(context.gameState.replyTimer);
  requests[6].resolve({ ok: true, response: { ok: false, speech: '', error: '模型调用失败' } });
  await settle();
  assert.ok(gameReplies[0].includes('模型调用失败'));
  assert.ok(!gameReplies[0].includes('哼了一声'));
  console.log('Interaction feedback: errors, rejection, invitation guards, neutral outcomes and stale replies passed.');
}
run().catch(error => { console.error(error); process.exitCode = 1; });
