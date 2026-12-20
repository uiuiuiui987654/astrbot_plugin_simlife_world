// Offline UI logic checks: node tests/test_cooking_filters.cjs (no browser).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const elements = {};
const context = vm.createContext({
  state: {},
  $: id => elements[id] || (elements[id] = { innerHTML: '', textContent: '', value: '' }),
  escapeHtml: value => String(value).replace(/[&<>"']/g, char => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[char])),
  ItemArtwork: { draw: () => '' }
});
vm.runInContext(fs.readFileSync(path.join(__dirname, '../views/life/src/app/07-cooking.js'), 'utf8'), context);
const dishes = [
  { name: '宫保鸡丁', cuisine: '川菜', meals: ['午餐'], ingredients: ['鸡胸', '花生'], method: '炒' },
  { name: '回锅肉配米饭', cuisine: '川菜', meals: ['晚餐'] },
  { name: '法式煎吐司', cuisine: '西餐', meals: ['早餐'] },
  { name: '旧菜谱', meals: ['晚餐'] }
];
const names = (meal, cuisine, query) => Array.from(context.filterCookDishes(dishes, meal, cuisine, query), dish => dish.name);
assert.deepEqual(names('all', 'all'), dishes.map(dish => dish.name));
assert.deepEqual(names('all', '川菜'), ['宫保鸡丁', '回锅肉配米饭']);
assert.deepEqual(names('晚餐', '川菜'), ['回锅肉配米饭']);
assert.deepEqual(names('早餐', '西餐'), ['法式煎吐司']);
assert.deepEqual(names('晚餐', '家常菜'), ['旧菜谱']);
assert.deepEqual(names('早餐', '川菜'), []);
assert.deepEqual(names('午餐', '川菜', '鸡胸，花生'), ['宫保鸡丁']);
assert.deepEqual(names('晚餐', '川菜', '花生'), []);

const catalog = require('../core/food_catalog.json');
const allDishes = Object.entries(catalog.meals).flatMap(([meal, recipes]) =>
  recipes.map(dish => ({ ...dish, meals: [meal] })));
const matching = Array.from(context.filterCookDishes(allDishes, '午餐', '东南亚料理', '河粉、青柠'), dish => dish.name);
assert.deepEqual(matching, ['越式牛肉河粉', '泰式鸡肉炒河粉']);
const custom = [{ name: 'ＡＢＣ鸡蛋饼', seasonings: ['芝麻酱'], resolved_ingredients: ['土鸡蛋'] }];
assert.equal(context.filterCookDishes(custom, 'all', 'all', 'abc 芝麻酱 土鸡蛋').length, 1);

context.cookState.dishes = dishes;
context.state.cookCuisine = '川菜';
context.renderCookCuisines(['川菜', '川菜', '粤菜', '西餐', '东南亚料理']);
assert.equal(elements['cook-cuisine'].value, '川菜');
assert.equal(elements['cook-cuisine'].innerHTML.split('value="川菜"').length - 1, 1);
assert.ok(elements['cook-cuisine'].innerHTML.includes('粤菜')); // Categories with no stock remain selectable.
assert.ok(elements['cook-cuisine'].innerHTML.includes('东南亚料理'));
context.state.cookFilter = '晚餐';
context.renderCookDishes();
assert.equal(elements['cook-count'].textContent, '可制作 1 道');
assert.ok(elements['cook-dishes'].innerHTML.includes('回锅肉配米饭'));
assert.ok(!elements['cook-dishes'].innerHTML.includes('宫保鸡丁'));
context.state.cookFilter = '早餐';
context.renderCookDishes();
assert.equal(elements['cook-count'].textContent, '可制作 0 道');
assert.ok(elements['cook-dishes'].innerHTML.includes('当前餐次和菜系'));

context.cookState.unavailable = [
  { name: '川味<早餐>', cuisine: '川菜', meals: ['早餐'], missing_ingredients: ['米饭'],
    missing_seasonings: ['<辣酱>'] },
  { name: '西餐早餐', cuisine: '西餐', meals: ['早餐'], missing_ingredients: ['奶油'] },
  { name: '川味晚餐', cuisine: '川菜', meals: ['晚餐'], missing_ingredients: ['青椒'] }
];
context.renderCookDishes();
assert.equal(elements['cook-unavailable'].hidden, false);
assert.equal(elements['cook-unavailable'].open, true);
assert.equal(elements['cook-unavailable-count'].textContent, '缺料菜谱（1 道）');
const missing = elements['cook-unavailable-list'].innerHTML;
assert.match(missing, /川味&lt;早餐&gt;/);
assert.match(missing, /缺食材：米饭/);
assert.match(missing, /缺调料：&lt;辣酱&gt;/);
assert.doesNotMatch(missing, /西餐早餐|川味晚餐|data-name=/);
assert.equal(elements['cook-dishes'].innerHTML, '');

context.setCookQuery('辣酱');
assert.match(elements['cook-unavailable-list'].innerHTML, /缺调料：&lt;辣酱&gt;/);
assert.equal(elements['cook-unavailable'].open, true);
context.setCookQuery('不存在的菜名');
assert.equal(elements['cook-unavailable'].hidden, true);
assert.match(elements['cook-dishes'].innerHTML, /data-cook-clear-search/);
context.setCookQuery('');
assert.equal(elements['cook-unavailable'].hidden, false);
assert.equal(context.state.cookFilter, '早餐');
assert.equal(context.state.cookCuisine, '川菜');

context.cookState.canRequestShopping = true;
context.renderCookDishes();
assert.match(elements['cook-unavailable-list'].innerHTML, /加入采购清单/);
context.cookState.shoppingItems = ['米饭', '<辣酱>'];
context.renderCookDishes();
assert.match(elements['cook-unavailable-list'].innerHTML, /disabled>已在采购清单/);
assert.match(elements['cook-shopping-items'].innerHTML, /data-remove-grocery="&lt;辣酱&gt;"/);
assert.equal(elements['cook-shopping-count'].textContent, '采购清单（2 项）');
assert.equal(elements['cook-shopping-status'].textContent, '等待生成买菜日程');
context.cookState.shoppingNextAt = '2026-11-22T18:05';
context.renderCookDishes();
assert.equal(elements['cook-shopping-status'].textContent, '预计 11 月 22 日 18:05 入库');
context.cookState.shoppingNextAt = null;
context.renderCookDishes();
assert.equal(elements['cook-shopping-status'].textContent, '暂时无法核对采购日程');
context.state.data = { preview: true };
context.renderCookDishes();
assert.doesNotMatch(elements['cook-unavailable-list'].innerHTML, /data-shop-dish/);
assert.doesNotMatch(elements['cook-shopping-items'].innerHTML, /data-remove-grocery/);
context.state.data = null;

context.cookState.loadingDishes = true;
elements['cook-dishes'].innerHTML = '正在加载';
context.setCookQuery('吐司');
assert.equal(elements['cook-dishes'].innerHTML, '正在加载');
context.cookState.loadingDishes = false;
context.setCookQuery('');

context.cookState.dishes = [];
context.cookState.unavailable = [];
context.renderCookDishes();
assert.ok(elements['cook-dishes'].innerHTML.includes('先去买菜'));
context.renderCookCuisines(['<西餐>']);
assert.ok(elements['cook-cuisine'].innerHTML.includes('&lt;西餐&gt;'));
assert.equal(elements['cook-cuisine'].value, 'all');
console.log('Cooking filters: meals, cuisine, search, missing stock, shopping and escaping passed.');
