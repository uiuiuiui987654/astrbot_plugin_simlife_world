// Audit round 2 frontend regressions: run the real source fragments in node vm, no browser.
//   node tests/test_audit2_frontend.cjs
process.env.TZ = process.env.TZ || 'Asia/Shanghai';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const SRC = path.join(__dirname, '../views/life/src/app');
const read = file => fs.readFileSync(path.join(SRC, file), 'utf8');
const settle = () => new Promise(setImmediate);

// Pull one top-level `function name(...) {...}` out of a fragment (skips strings and comments).
function extract(file, name) {
  const text = read(file);
  const start = text.indexOf('function ' + name + '(');
  assert.ok(start >= 0, name + ' not found in ' + file);
  let depth = 0, i = text.indexOf('{', start), quote = null;
  for (; i < text.length; i++) {
    const ch = text[i];
    if (quote) {
      if (ch === '\\') { i++; continue; }
      if (ch === quote) quote = null;
      continue;
    }
    if (ch === '/' && text[i + 1] === '/') { i = text.indexOf('\n', i); continue; }
    if (ch === '/' && text[i + 1] === '*') { i = text.indexOf('*/', i) + 1; continue; }
    if (ch === '"' || ch === "'" || ch === '`') { quote = ch; continue; }
    if (ch === '{') depth++;
    if (ch === '}' && --depth === 0) return text.slice(start, i + 1);
  }
  throw new Error('unbalanced ' + name);
}

function element(extra) {
  const classes = new Set();
  return Object.assign({
    innerHTML: '', textContent: '', value: '', disabled: false, title: '',
    classList: {
      add: name => classes.add(name), remove: name => classes.delete(name),
      contains: name => classes.has(name),
      toggle: (name, on) => { if (on === undefined) on = !classes.has(name); on ? classes.add(name) : classes.delete(name); }
    },
    addEventListener() {}, setAttribute() {}, focus() {}, querySelectorAll: () => [], querySelector: () => null
  }, extra || {});
}

function fakeFetch(requests) {
  return (url, options) => new Promise((resolve, reject) => requests.push({
    url, body: options && options.body ? JSON.parse(options.body) : null,
    resolve: data => resolve({ json: () => Promise.resolve(data) }), reject
  }));
}

// ---------------------------------------------------------------- camera-wardrobe-home#5
function testLocalPhotoTimes() {
  const ctx = vm.createContext({});
  vm.runInContext(extract('08-camera.js', 'photoTimeText') + extract('17-journals.js', 'dateKeyFromDate'), ctx);
  assert.equal(ctx.photoTimeText(new Date(2026, 10, 24, 22, 5).toISOString()), '11-24 22:05');
  assert.equal(ctx.photoTimeText(''), '');
  assert.equal(ctx.photoTimeText('not a date'), '');
  assert.equal(ctx.dateKeyFromDate(new Date(2026, 10, 25, 7, 30)), '2026-11-25');
  for (const file of fs.readdirSync(SRC).filter(name => name.endsWith('.js'))) {
    assert.ok(!read(file).includes('toISOString().slice(0, 10)'), file + ' still names files by the UTC date');
  }
  assert.ok(read('08-camera.js').includes("'模拟人生-拍立得-' + day"));
}

// ---------------------------------------------------------------- 01-data.js context
function dataContext() {
  const requests = [], toasts = [], elements = {};
  const ctx = vm.createContext({
    window: { location: { search: '' } }, location: { search: '' }, URLSearchParams, console,
    document: { title: '模拟人生_世界', activeElement: null, createElement: () => element(), body: { appendChild() {} } },
    state: { interaction: { busy: false }, homeItems: [], wishes: [], decorItems: [] },
    renderState: {},
    $: id => elements[id] || (elements[id] = element()),
    fetch: fakeFetch(requests),
    herName: () => '她', escapeHtml: value => String(value == null ? '' : value),
    showToast: text => toasts.push(text)
  });
  vm.runInContext(read('01-data.js'), ctx);
  vm.runInContext(extract('02-items-decor.js', 'fetchWishes'), ctx);
  Object.assign(ctx, {
    applyHerName() {}, checkDeliveryArrivals() {}, checkAffectionLevel() {}, renderUpgradeNotice() {},
    render() {}, renderHeader() {}, setInteractionReply() {}, hideSpeech() {}, closeCookModal() {},
    closeGameModal() {}, closeItem() {}, renderItemDrawer() {}, updateItemCounts() {}, openItem() {},
    fetchDecorItems() {}
  });
  return { ctx, requests, toasts, elements };
}

// ---------------------------------------------------------------- frontend-a#1
function testPendingMoneyInputSurvivesPolls() {
  const { ctx } = dataContext();
  let fresh = [], writes = 0, html = '';
  const accepted = [];
  ctx.acceptPendingAction = (id, button, kind, amount) => accepted.push([id, kind, amount]);
  const box = element({
    querySelectorAll: selector => selector.includes('pending-money-input') ? fresh : []
  });
  Object.defineProperty(box, 'innerHTML', {
    get: () => html,
    set: value => {
      html = value; writes++;
      const match = /value="(\d*)"/.exec(value);
      fresh = [element({ value: match ? match[1] : '', getAttribute: () => 'pa-money01' })];
    }
  });
  ctx.$ = id => id === 'pending-actions' ? box : element();
  const money = [{ id: 'pa-money01', kind: 'money', amount: 200, label: '给她一点钱' }];
  ctx.renderPendingActions(money);
  assert.equal(writes, 1);
  assert.equal(fresh[0].value, '200');
  fresh[0].value = '50';
  ctx.renderPendingActions(JSON.parse(JSON.stringify(money)));
  assert.equal(writes, 1, 'an unchanged pending list is not rebuilt by the 2 s poll');
  assert.equal(fresh[0].value, '50');
  // a second item arrives: rebuild, but the typed amount is restored
  ctx.renderPendingActions(money.concat([{ id: 'pa-gift0002', label: '递书' }]));
  assert.equal(writes, 2);
  assert.equal(fresh[0].value, '50', 'typed amount kept across a rebuild');
  ctx.renderPendingActions([]);
  ctx.renderPendingActions(money);
  assert.equal(writes, 4, 'empty list resets the signature');
}

// ---------------------------------------------------------------- frontend-a#2/#3/#4/#6
async function testPersonaScopedItemsAndBaselines() {
  const { ctx, requests } = dataContext();
  const calls = [];
  ctx.fetchHomeItems = () => calls.push(['home', ctx.state.data.persona]);
  ctx.fetchWishes = () => calls.push(['wishes', ctx.state.data.persona]);
  const first = ctx.fetchState();
  requests.shift().resolve({ ok: true, persona: 'A' });
  await first;
  assert.deepEqual(calls, [['home', 'A'], ['wishes', 'A']], 'first state loads items and wishes for its persona');
  const poll = ctx.fetchState();
  requests.shift().resolve({ ok: true, persona: 'A' });
  await poll;
  assert.equal(calls.length, 2, 'ordinary polls do not reload items');

  Object.assign(ctx.state, {
    homeItems: [{ id: 'placed-A-0' }], wishes: [{ persona: 'A' }], decorItems: [{ id: 'x' }],
    deliveryMap: { o1: '台灯' }, lastAffectionLevel: '熟悉', lastAffectionScore: 120,
    lastGarageStatus: 'out', garageData: { vehicle: { fuel: 30 } }
  });
  const switching = ctx.switchPanelPersona('B');
  assert.equal(ctx.state.homeItems.length, 0);
  assert.equal(ctx.state.wishes.length, 0);
  assert.equal(ctx.state.decorItems.length, 0);
  assert.equal(ctx.state.deliveryMap, null);
  assert.equal(ctx.state.lastAffectionLevel, null);
  assert.equal(ctx.state.lastAffectionScore, 0);
  assert.equal(ctx.state.lastGarageStatus, null);
  assert.equal(ctx.state.garageData, null);
  requests.shift().resolve({ ok: true, persona: 'B' });
  await switching;
  assert.deepEqual(calls.slice(2), [['home', 'B'], ['wishes', 'B']]);

  // real fetchHomeItems / fetchWishes: persona in the URL, late responses dropped
  const real = dataContext();
  real.ctx.state.data = { persona: 'A' };
  real.ctx.fetchHomeItems();
  real.ctx.fetchWishes();
  real.ctx.state.data = { persona: 'B' };
  real.ctx.fetchHomeItems();
  real.ctx.fetchWishes();
  const [homeA, wishA, homeB, wishB] = real.requests;
  assert.match(homeA.url, /home_items\?persona=A/);
  assert.match(wishA.url, /item_wishes\?persona=A/);
  homeB.resolve({ items: [{ id: 'bed' }] });
  wishB.resolve({ wishes: [{ persona: 'B' }] });
  await settle();
  homeA.resolve({ items: [{ id: 'placed-A-0' }] });
  wishA.resolve({ wishes: [{ persona: 'A' }] });
  await settle();
  assert.deepEqual(Array.from(real.ctx.state.homeItems, item => item.id), ['bed']);
  assert.deepEqual(Array.from(real.ctx.state.wishes, wish => wish.persona), ['B']);
  assert.ok(!read('19-init.js').includes('    fetchWishes();\n'), 'init no longer loads wishes before the persona is known');
}

async function testBaselinesDoNotFireAcrossPersonas() {
  const toasts = [], levelUps = [];
  const ctx = vm.createContext({
    state: { deliveryMap: null, lastAffectionLevel: null, lastAffectionScore: 0 },
    showToast: text => toasts.push(text), showLevelUp: (...args) => levelUps.push(args)
  });
  vm.runInContext(extract('00-core.js', 'checkDeliveryArrivals') + extract('00-core.js', 'checkAffectionLevel'), ctx);
  ctx.checkDeliveryArrivals([{ id: 'o1', goods: { name: '台灯' } }]);
  ctx.checkAffectionLevel({ level: '熟悉', score: 120 });
  // what switchPanelPersona now resets
  const { ctx: data, requests } = dataContext();
  data.state = ctx.state;
  const switching = data.switchPanelPersona('B');
  requests.shift().resolve({ ok: true, persona: 'B' });
  await switching;
  ctx.checkDeliveryArrivals([]);
  ctx.checkAffectionLevel({ level: '亲密', score: 400 });
  assert.deepEqual(toasts, []);
  assert.deepEqual(levelUps, []);
  ctx.checkDeliveryArrivals([{ id: 'o2', goods: { name: '杯子' } }]);
  ctx.checkDeliveryArrivals([]);
  assert.deepEqual(toasts, ['快递到了：杯子'], 'same-persona arrivals still notify');
}

async function testServerClock() {
  const { ctx, requests } = dataContext();
  const shifted = new Date(Date.now() + 8 * 3600 * 1000);
  const pad = n => String(n).padStart(2, '0');
  const nowTime = [shifted.getHours(), shifted.getMinutes(), shifted.getSeconds()].map(pad).join(':');
  const loading = ctx.fetchState();
  requests.shift().resolve({ ok: true, persona: 'A', now_time: nowTime });
  await loading;
  const expectedDay = [shifted.getFullYear(), pad(shifted.getMonth() + 1), pad(shifted.getDate())].join('-');
  assert.equal(ctx.todayString(), expectedDay, 'today follows the plugin timezone, not the browser');
  const server = ctx.serverNow();
  assert.equal(pad(server.getHours()) + ':' + pad(server.getMinutes()), nowTime.slice(0, 5));
  assert.ok(read('04-status-header.js').includes('var now = serverNow();'), 'clockText reads the plugin clock');
  const wish = extract('03-interactions-fridge.js', 'sendItemWish');
  assert.ok(!wish.includes('todayString()'), 'item_wish lets the server pick today');
}

// ---------------------------------------------------------------- frontend-a#7
function testHeaderPillsCanReappear() {
  const header = extract('04-status-header.js', 'renderHeader');
  assert.ok(header.includes("moneyPill.classList.toggle('hidden', isNaN(walletBalance));"));
  assert.ok(header.includes("affectionPill.classList.toggle('hidden', isNaN(score));"));
  assert.ok(!/moneyPill\.classList\.add\('hidden'\)|affectionPill\.classList\.add\('hidden'\)/.test(header));
}

// ---------------------------------------------------------------- frontend-a#8
function testBusyInteractionKeepsText() {
  const requests = [], toasts = [], elements = {};
  const ctx = vm.createContext({
    state: { interaction: { busy: false } },
    $: id => elements[id] || (elements[id] = element()),
    fetch: fakeFetch(requests), showToast: text => toasts.push(text), showSpeech() {},
    setInteractionReply() {}, herName: () => '她', window: { setTimeout() {} }, clearTimeout() {}
  });
  vm.runInContext(read('03-interactions-fridge.js'), ctx);
  ctx.addChatLine = () => ({ remove() {} });
  ctx.isGameItem = () => false;
  ctx.showSpeech = () => {};
  ctx.setInteractionReply = () => {};
  const input = ctx.$('talk-input');
  input.value = '今天吃什么';
  ctx.sendChat();
  assert.equal(input.value, '');
  input.value = '我想吃火锅，你觉得呢？';
  ctx.sendChat();
  assert.equal(requests.length, 1, 'nothing posted while busy');
  assert.equal(input.value, '我想吃火锅，你觉得呢？', 'the typed message stays in the box');
  assert.equal(toasts.pop(), '上一个互动还在等她回应');
  const button = element({ textContent: '坐坐' });
  ctx.interactItemAction({ id: 'sofa', name: '沙发', room: '客厅', actions: ['坐坐'] }, '坐坐', button);
  assert.equal(button.textContent, '坐坐', 'refused interaction is not marked 已互动');
  ctx.state.interaction = { busy: false };
  ctx.interactItemAction({ id: 'sofa', name: '沙发', room: '客厅', actions: ['坐坐'] }, '坐坐', button);
  assert.equal(button.textContent, '已互动');
  const init = read('19-init.js');
  const bed = init.slice(init.indexOf("if (String(item.id) === 'bed')"), init.indexOf("已告诉她你上床睡了"));
  assert.ok(bed.includes('if (!told) return;'), 'bed toggle stops when the message was not sent');
}

// ---------------------------------------------------------------- frontend-b#1
function testShopFavoriteKeys() {
  const store = {};
  const ctx = vm.createContext({
    localStorage: {
      getItem: key => (key in store ? store[key] : null),
      setItem: (key, value) => { store[key] = String(value); }, removeItem: key => { delete store[key]; }
    },
    state: { shopItems: [] }, renderShop() {}, showToast() {}
  });
  vm.runInContext(extract('00-core.js', 'storedSort') + extract('00-core.js', 'saveSort') +
    extract('15-shop-list.js', 'shopFavorites') + extract('15-shop-list.js', 'toggleShopFavorite'), ctx);
  ctx.toggleShopFavorite('milk_tea');
  ctx.toggleShopFavorite('cake');
  const init = read('19-init.js');
  const key = /saveSort\('([^']+)', state\.shopOnlyFavorites/.exec(init)[1];
  assert.notEqual('vl-' + key, 'vl-shop-favorites');
  ctx.saveSort(key, '1');
  assert.deepEqual(Array.from(ctx.shopFavorites()), ['milk_tea', 'cake'], 'filter toggle keeps the favorites list');
  assert.ok(read('00-core.js').includes("'" + key + "',"), 'state reads the same toggle key');
  const reset = extract('14-system.js', 'resetViewPreferences');
  assert.ok(reset.includes("'vl-" + key + "'"));
  assert.ok(!reset.includes("'vl-shop-favorites'"), 'resetting preferences keeps starred items');
}

// ---------------------------------------------------------------- frontend-b#2
function testVehiclePanelUsesFreshGarage() {
  const requests = [], elements = {};
  const ctx = vm.createContext({
    state: { data: { persona: 'A', garage: { vehicle: { fuel: 100 } } }, garageData: { vehicle: { fuel: 30 } }, vehicleKey: 'white' },
    $: id => elements[id] || (elements[id] = element()), fetch: fakeFetch(requests),
    showToast() {}, fetchState() {}, renderVehicle() {}
  });
  vm.runInContext(['vehicleGarageData', 'rememberGarage', 'beginVehicleRequest', 'failVehicleRequest',
    'vehicleRefresh'].map(name => extract('13-garage.js', name)).join('\n') + '\nvar vehicleBusy = false;', ctx);
  assert.equal(ctx.vehicleGarageData().vehicle.fuel, 100, 'polled state wins over the garage panel cache');
  ctx.rememberGarage({ vehicle: { fuel: 55 } });
  assert.equal(ctx.state.garageData.vehicle.fuel, 55);
  assert.equal(ctx.state.data.garage.vehicle.fuel, 55);
  assert.equal(ctx.beginVehicleRequest(), true);
  assert.equal(ctx.beginVehicleRequest(), false, 'a second click while refuelling is ignored');
  ctx.vehicleRefresh({ garage: { vehicle: { fuel: 100 } } }, '');
  assert.equal(ctx.beginVehicleRequest(), true);
  for (const name of ['refuelGarage']) {
    assert.ok(extract('13-garage.js', name).includes('rememberGarage(data.garage'), name);
  }
  for (const name of ['startGarageTrip', 'returnGarage']) {
    assert.ok(extract('14-system.js', name).includes('rememberGarage(data.garage'), name);
  }
}

// ---------------------------------------------------------------- frontend-b#3
function testOpeningBookDoesNotRecordProgress() {
  const recorded = [], opened = [];
  const ctx = vm.createContext({
    state: { bookId: 'b', bookChapter: 2, bookChapters: 5 },
    recordBookProgress: (id, chapter) => recorded.push([id, chapter]),
    openBook: (id, chapter) => opened.push(chapter)
  });
  vm.runInContext(extract('11-books.js', 'changeBookChapter'), ctx);
  ctx.changeBookChapter(-1);
  assert.deepEqual(recorded, []);
  ctx.state.bookChapter = 2;
  ctx.changeBookChapter(1);
  assert.deepEqual(recorded, [['b', 2]], 'reading on to the next chapter records the one just read');
  assert.deepEqual(opened, [1, 3]);
  assert.ok(!extract('11-books.js', 'openBook').includes('recordBookProgress'), 'opening a chapter does not mark it read');
}

// ---------------------------------------------------------------- frontend-b#4/#5/#6
function relationsContext() {
  const requests = [], toasts = [], elements = {};
  const ctx = vm.createContext({
    state: { data: { persona: 'A', her_name: '小雨', affection: { level: '熟悉', score: 120, nickname: '主人' } } },
    $: id => elements[id] || (elements[id] = element()), fetch: fakeFetch(requests),
    escapeHtml: value => String(value == null ? '' : value).replace(/"/g, '&quot;'),
    herName: () => '小雨', showToast: text => toasts.push(text), fetchState() {}, saveSort() {},
    console, Math, Number, String, Array, JSON, Date
  });
  vm.runInContext(read('16-relations-weekly.js'), ctx);
  return { ctx, requests, toasts, elements };
}

async function testRelationsNickname() {
  const { ctx, requests, elements } = relationsContext();
  assert.ok(!read('16-relations-weekly.js').includes('怎么称呼她'));
  assert.ok(read('16-relations-weekly.js').includes("escapeHtml(herName()) + '怎么称呼你</label>'"));
  ctx.renderRelations = () => { ctx.$('relations-body').innerHTML = 'value="' + ctx.state.data.affection.nickname + '"'; };
  elements['relations-nickname'] = element({ value: '老公' });
  ctx.saveRelationsNickname();
  requests.shift().resolve({ ok: true, nickname: '老公' });
  await settle();
  assert.equal(ctx.state.data.affection.nickname, '老公');
  assert.match(elements['relations-body'].innerHTML, /value="老公"/);
}

async function testWeeklyStaleResponse() {
  const { ctx, requests, elements } = relationsContext();
  ctx.state.weeklyDays = 365;
  ctx.renderWeekly();
  ctx.state.weeklyDays = 7;
  ctx.renderWeekly();
  const [yearly, weekly] = requests;
  assert.match(yearly.url, /days=365/);
  // render the newer week only through the data guard, keep the body simple
  weekly.resolve({ ok: false, error: '本周出错' });
  await settle();
  assert.match(elements['weekly-body'].innerHTML, /本周出错/);
  yearly.resolve({ ok: true, report: { days: 365, start: '2025-11-25', end: '2026-11-24' } });
  await settle();
  assert.match(elements['weekly-body'].innerHTML, /本周出错/, 'a late yearly response cannot replace the weekly view');
  assert.equal(ctx.state.weeklyReport, undefined);
}

// ---------------------------------------------------------------- frontend-b#7
function testWalletSearchShowsQuery() {
  const wallet = extract('12-shop-wallet.js', 'renderWallet');
  assert.ok(wallet.includes('<input id="wallet-search" type="search" placeholder="搜索流水..." value="\' +'));
  assert.ok(wallet.includes("escapeHtml(state.walletQuery || '')"));
}

async function run() {
  testLocalPhotoTimes();
  testPendingMoneyInputSurvivesPolls();
  await testPersonaScopedItemsAndBaselines();
  await testBaselinesDoNotFireAcrossPersonas();
  await testServerClock();
  testHeaderPillsCanReappear();
  testBusyInteractionKeepsText();
  testShopFavoriteKeys();
  testVehiclePanelUsesFreshGarage();
  testOpeningBookDoesNotRecordProgress();
  await testRelationsNickname();
  await testWeeklyStaleResponse();
  testWalletSearchShowsQuery();
}

run().then(() => console.log('Audit2 frontend: times, pending money, persona switch, clock, pills, busy chat, shop, garage, books, relations, weekly, wallet passed.'))
  .catch(error => { console.error(error); process.exitCode = 1; });
