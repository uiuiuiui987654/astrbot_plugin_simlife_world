// Control bridge response order without starting AstrBot or a browser.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const requests = [];
const timers = new Map();
const rendered = [], toasts = [], gameReplies = [];
let ready = Promise.resolve(), timerId = 0, reply = '';
const location = { origin: 'http://local.test', search: '' };
const enqueue = (route, payload) => new Promise((resolve, reject) => {
  requests.push({ route, payload, resolve, reject });
});
const window = {
  location,
  fetch: () => { throw new Error('unexpected native fetch'); },
  AstrBotPluginView: { ready: () => ready, apiGet: enqueue, apiPost: enqueue },
  setTimeout: callback => { timers.set(++timerId, callback); return timerId; }
};
const context = vm.createContext({
  window, location, URL, URLSearchParams, console,
  document: { baseURI: location.origin + '/' },
  Response: class { constructor(body) { this.body = body; } json() { return JSON.parse(this.body); } },
  state: { interaction: { busy: false } },
  clearTimeout: id => timers.delete(id),
  setTimeout: window.setTimeout,
  $: () => ({ classList: { add() {}, remove() {} } })
});

function load(relativePath) {
  vm.runInContext(fs.readFileSync(path.join(__dirname, '../views/life', relativePath), 'utf8'), context);
}
load('transport.js');
context.fetch = window.fetch;
for (const file of ['01-data.js', '03-interactions-fridge.js', '09-games.js']) load('src/app/' + file);
const renderPendingActions = context.renderPendingActions;
Object.assign(context, {
  applyHerName() {}, checkDeliveryArrivals() {}, checkAffectionLevel() {},
  renderUpgradeNotice() {}, renderPendingActions() {}, renderHeader() {},
  fetchHomeItems() {}, fetchWishes() {}, fetchDecorItems() {}, closeItem() {},
  herName: () => '她',
  closeCookModal() {}, showSpeech() {},
  setInteractionReply: text => { reply = text; },
  showToast: text => toasts.push(text),
  showGameReply: text => gameReplies.push(text),
  render: () => rendered.push(context.state.data.persona)
});

const settle = () => new Promise(setImmediate);
const post = () => window.fetch('/api/interact', { method: 'POST', body: '{}' }).then(r => r.json());
async function request(route) {
  await settle();
  const next = requests.shift();
  assert.equal(next && next.route, 'view/' + route);
  return next;
}
function tick(id) {
  const callback = timers.get(id);
  assert.ok(callback);
  timers.delete(id);
  callback();
}

async function run() {
  const initial = context.fetchState();
  const initialRequest = await request('state');
  const initialWrite = window.fetch('/api/setup/done', { method: 'POST', body: '{}' }).then(r => r.json());
  initialRequest.resolve({ ok: false });
  (await request('setup/done')).resolve({ ok: true });
  await initial;
  assert.equal((await initialWrite).ok, true, 'setup can write before a persona exists');

  const first = context.switchPanelPersona('A');
  const stale = await request('state');
  const second = context.switchPanelPersona('B');
  const current = await request('state');
  assert.equal(current.payload.persona, 'B');
  assert.equal((await post()).ok, false, 'no POST while switching');
  current.resolve({ ok: true, persona: 'B' });
  await second;
  stale.resolve({ ok: true, persona: 'A' });
  await first;
  assert.equal(context.state.persona, 'B');
  assert.deepEqual(rendered, [undefined, 'B']);
  assert.equal(context.stateRefreshStartedAt, null);

  const staleFailure = context.fetchState();
  const older = await request('state');
  const fresh = context.fetchState();
  const latest = await request('state');
  older.reject(new Error('late error'));
  await staleFailure;
  assert.equal(context.state.error, false);
  assert.equal(typeof context.stateRefreshStartedAt, 'number');
  latest.resolve({ ok: true, persona: 'B' });
  await fresh;

  let releaseBridge;
  ready = new Promise(resolve => { releaseBridge = resolve; });
  const delayedWrite = post();
  const switchBack = context.switchPanelPersona('A');
  releaseBridge();
  assert.equal((await delayedWrite).ok, false, 'a queued write cannot move to another persona');
  (await request('state')).resolve({ ok: true, persona: 'A' });
  await switchBack;
  const write = post();
  const sent = await request('interact');
  assert.equal(sent.payload.persona, 'A');
  sent.resolve({ ok: true });
  assert.equal((await write).ok, true);

  location.search = '?time=12:00';
  const preview = context.fetchState();
  const previewRequest = await request('state');
  assert.equal((await post()).ok, false, 'preview intent also blocks writes before it loads');
  location.search = '';
  const live = context.fetchState();
  (await request('state')).resolve({ ok: true, persona: 'A' });
  await live;
  previewRequest.resolve({ ok: true, persona: 'A', preview: true });
  await preview;
  const liveWrite = post();
  (await request('interact')).resolve({ ok: true });
  assert.equal((await liveWrite).ok, true, 'late preview cannot lock the live view');

  location.search = '?time=12:00';
  const activePreview = context.fetchState();
  (await request('state')).resolve({ ok: true, persona: 'A', preview: true });
  await activePreview;
  assert.match((await post()).error, /时间预览/);
  location.search = '';
  const returnToLive = context.fetchState();
  (await request('state')).resolve({ ok: true, persona: 'A' });
  await returnToLive;

  context.startInteraction({ text: '给 A' });
  (await request('interact')).resolve({ ok: true, id: 'A-chat' });
  const oldChat = await request('interact');
  const selectingB = context.switchPanelPersona('B');
  (await request('state')).resolve({ ok: true, persona: 'B' });
  await selectingB;
  context.acceptPendingAction('B-gift');
  const gift = await request('gift/accept');
  context.startInteraction({ text: '第二条' });
  await settle();
  assert.equal(context.state.interaction.busy, true);
  assert.equal(requests.length, 0, 'gift occupies the interaction slot while submitting');
  oldChat.resolve({ ok: true, response: { speech: 'A 的回复' } });
  await settle();
  assert.equal(reply, '');
  assert.equal(context.state.interaction.busy, true);
  gift.reject(new Error('gift failed'));
  (await request('state')).resolve({ ok: true, persona: 'B' });
  await settle();
  assert.equal(context.state.interaction.busy, false);

  context.state.interaction.busy = true;
  context.pollInteraction('offline', Date.now() - 46000, context.state.interaction);
  (await request('interact')).reject(new Error('offline'));
  await settle();
  assert.equal(context.state.interaction.busy, false);
  assert.match(reply, /超时/);

  context.sendGameChat('第一局');
  (await request('interact')).resolve({ ok: true, id: 'old-game' });
  await settle();
  tick(context.gameState.replyTimer);
  const oldGame = await request('interact');
  const selectingA = context.switchPanelPersona('A');
  (await request('state')).resolve({ ok: true, persona: 'A' });
  await selectingA;
  context.sendGameChat('第二局');
  (await request('interact')).resolve({ ok: true, id: 'new-game' });
  await settle();
  const currentTimer = context.gameState.replyTimer;
  oldGame.reject(new Error('old game network failure'));
  await settle();
  assert.equal(context.gameState.replyTimer, currentTimer);
  tick(currentTimer);
  (await request('interact')).resolve({ ok: true, response: { speech: '新一局回复' } });
  await settle();
  assert.equal(gameReplies.length, 3);
  assert.equal(gameReplies[2], '新一局回复');
  assert.equal(requests.length, 0);

  const classNames = new Set(['hidden']);
  const pendingBox = {
    classList: {
      add: name => classNames.add(name),
      remove: name => classNames.delete(name),
      toggle: (name, enabled) => enabled ? classNames.add(name) : classNames.delete(name)
    },
    setAttribute() {},
    querySelectorAll: () => []
  };
  context.$ = () => pendingBox;
  context.escapeHtml = String;
  context.document.title = '【1 个待处理】模拟人生_世界';
  const recoveredGift = { id: 'pa-gift0001', label: '把书递给她', source: '给你一本书' };
  renderPendingActions([recoveredGift], '待处理记录格式异常');
  assert.equal(pendingBox.textContent, '待处理记录格式异常');
  assert.equal(classNames.has('hidden'), false);
  assert.equal(context.document.title, '模拟人生_世界');
  renderPendingActions([recoveredGift]);
  assert.match(pendingBox.innerHTML, /pa-gift0001/);
  assert.equal(context.document.title, '【1 个待处理】模拟人生_世界');
}

run().then(() => console.log('Panel switch: state, preview, writes and stale replies passed.'))
  .catch(error => { console.error(error); process.exitCode = 1; });
