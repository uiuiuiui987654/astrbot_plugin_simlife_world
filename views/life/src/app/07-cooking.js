  // ---------------------------------------------------------------- 由我下厨
  var COOK_GAMES = [
    { id: 'chop', label: '切菜', hint: '按顺序把食材切好' },
    { id: 'heat', label: '火候', hint: '看准绿色区域，点「下锅」' },
    { id: 'season', label: '调味', hint: '把盐、酱、辣加到目标区' }
  ];

  var cookState = {
    dishes: [],
    unavailable: [],
    dishesRequest: 0,
    dishesError: '',
    loadingDishes: false,
    query: '',
    shoppingItems: [],
    shoppingNextAt: '',
    canRequestShopping: false,
    shoppingRequest: null,
    scheduledMeals: [],
    dish: null,
    games: [],
    gameIndex: 0,
    scores: [],
    result: null,
    submission: null,
    serving: null,
    pollTimer: 0,
    stopHandler: null
  };

  var cookRuntime = { cleanup: null, timer: 0, done: false };

  function isDiningTable(item) {
    if (!item) return false;
    var id = String(item.id || '');
    var name = String(item.name || '');
    return id === 'dining_table' || id === 'dining_room_table' || name.indexOf('餐桌') >= 0;
  }

  function openCookModal() {
    if (!state.selectedItem || !isDiningTable(state.selectedItem)) return;
    closeItem();
    clearCookRuntime();
    clearCookPoll();
    cookState.dishes = [];
    cookState.unavailable = [];
    cookState.dishesError = '';
    cookState.loadingDishes = true;
    cookState.query = '';
    cookState.shoppingItems = [];
    cookState.shoppingNextAt = '';
    cookState.canRequestShopping = false;
    cookState.shoppingRequest = null;
    cookState.scheduledMeals = [];
    cookState.dish = null;
    cookState.games = [];
    cookState.gameIndex = 0;
    cookState.scores = [];
    cookState.result = null;
    cookState.submission = null;
    cookState.serving = null;
    cookState.stopHandler = null;
    state.cookFilter = 'all';
    state.cookCuisine = 'all';
    $('cook-cuisine').innerHTML = '<option value="all">全部菜系</option>';
    $('cook-search').value = '';
    $('cook-count').textContent = '';
    $('cook-unavailable').hidden = true;
    $('cook-unavailable').open = false;
    $('cook-shopping').hidden = true;
    $('cook-shopping').open = false;
    document.querySelectorAll('[data-cook-filter]').forEach(function (button) {
      button.classList.toggle('active', button.getAttribute('data-cook-filter') === 'all');
    });
    resetCookCustom();
    $('cook-dishes').innerHTML = '<div class="cook-loading">打开冰箱看看有什么...</div>';
    $('cook-dish-step').classList.remove('hidden');
    $('cook-game-step').classList.add('hidden');
    $('cook-result-step').classList.add('hidden');
    $('cook-reply').classList.add('hidden');
    $('cook-reply').textContent = '';
    $('cook-modal').classList.remove('hidden');
    loadCookDishes();
    loadCookingHistory();
  }

  function closeCookModal() {
    clearCookRuntime();
    clearCookPoll();
    cookState.stopHandler = null;
    cookState.submission = null;
    cookState.serving = null;
    cookState.dishesRequest++;
    cookState.shoppingRequest = null;
    $('cook-modal').classList.add('hidden');
  }

  function clearCookRuntime() {
    if (cookRuntime.cleanup) {
      try { cookRuntime.cleanup(); } catch (e) {}
      cookRuntime.cleanup = null;
    }
    if (cookRuntime.timer) {
      clearTimeout(cookRuntime.timer);
      cookRuntime.timer = 0;
    }
    cookRuntime.done = false;
    cookState.stopHandler = null;
  }

  function loadCookDishes() {
    var request = ++cookState.dishesRequest;
    return fetch('/api/cooking/dishes?persona=' + encodeURIComponent(state.persona || ''), { cache: 'no-store' })
      .then(function (response) { return response.json(); })
      .then(function (data) {
        if (request !== cookState.dishesRequest) return;
        if (!data.ok) throw new Error(data.error || '读取失败');
        cookState.dishes = Array.isArray(data.dishes) ? data.dishes : [];
        cookState.unavailable = Array.isArray(data.unavailable) ? data.unavailable : [];
        cookState.dishesError = '';
        cookState.loadingDishes = false;
        cookState.shoppingItems = Array.isArray(data.shopping_requests) ? data.shopping_requests : [];
        cookState.shoppingNextAt = data.shopping_next_at === null ? null : String(data.shopping_next_at || '');
        cookState.canRequestShopping = Boolean(data.can_request_shopping);
        cookState.scheduledMeals = Array.isArray(data.scheduled_meals) ? data.scheduled_meals : [];
        renderCookCuisines(data.cuisines);
        renderCookDishes();
      })
      .catch(function (error) {
        if (request !== cookState.dishesRequest) return;
        cookState.dishes = [];
        cookState.unavailable = [];
        cookState.scheduledMeals = [];
        cookState.dishesError = error.message || '读取失败';
        cookState.loadingDishes = false;
        renderCookDishes();
      });
  }

  function changeCookShopping(payload) {
    if (cookState.shoppingRequest) return;
    var request = {};
    cookState.shoppingRequest = request;
    cookState.dishesRequest++;
    renderCookDishes();
    return postJson('/api/cooking/shopping', payload)
      .then(function (data) {
        if (request !== cookState.shoppingRequest) return;
        if (!data.ok) throw new Error(data.error || '采购清单保存失败');
        cookState.shoppingItems = data.shopping_requests || [];
        if (payload.dish && !data.ready) {
          $('cook-shopping').open = true;
          showToast('已加入下次日程采购');
        } else if (data.ready) {
          showToast('这道菜的食材已经齐全');
        }
        return loadCookDishes();
      })
      .catch(function (error) {
        if (request === cookState.shoppingRequest) showToast(error.message || '采购清单保存失败');
      })
      .finally(function () {
        if (request !== cookState.shoppingRequest) return;
        cookState.shoppingRequest = null;
        renderCookDishes();
      });
  }

  function loadCookingHistory() {
    var box = $('cook-history');
    if (!box) return;
    box.innerHTML = '';
    fetch('/api/cooking/history', { cache: 'no-store' })
      .then(function (response) { return response.json(); })
      .then(function (data) {
        if (!data.ok) return;
        var items = data.items || [];
        state.cookingHistory = items;
        if (!items.length) return;
        var scoreTotal = 0;
        var dishCounts = {};
        var topDish = '';
        var topDishCount = 0;
        items.forEach(function (item) {
          scoreTotal += Number(item.score || 0);
          var dish = String(item.dish || '');
          if (!dish) return;
          dishCounts[dish] = (dishCounts[dish] || 0) + 1;
          if (dishCounts[dish] > topDishCount) {
            topDish = dish;
            topDishCount = dishCounts[dish];
          }
        });
        var averageScore = Math.round(
          scoreTotal / items.length * 10
        ) / 10;
        box.innerHTML = '<div class="cook-history-head"><h4>最近下厨</h4>' +
          '<small class="cook-history-summary">共 ' + items.length +
          ' 道 · 均分 ' + averageScore +
          (topDishCount > 1
            ? ' · 常做 ' + escapeHtml(topDish) + ' ' + topDishCount + ' 次'
            : '') +
          '</small>' +
          '<button type="button" class="mini-btn" id="cook-history-export">导出</button>' +
          '</div>' +
          items.slice(-5).reverse().map(function (item) {
            return '<div class="cook-history-row"><b>' +
              escapeHtml(item.dish || '一道菜') + '</b><span>' +
              Number(item.score || 0) + ' 分 · ' +
              escapeHtml(item.grade || '') + ' · ' +
              escapeHtml(item.label || '') + '</span><small>' +
              escapeHtml(String(item.at || '').slice(5, 16).replace('T', ' ')) +
              '</small></div>';
          }).join('');
        var exportButton = $('cook-history-export');
        if (exportButton) {
          exportButton.addEventListener('click', exportCookingHistory);
        }
      })
      .catch(function () {
        box.innerHTML = '';
      });
  }

  function exportCookingHistory() {
    var items = state.cookingHistory || [];
    if (!items.length) {
      showToast('还没有可导出的下厨记录');
      return;
    }
    var lines = [['时间', '菜名', '分数', '等级', '评价', '食材']
      .map(csvCell).join(',')];
    items.forEach(function (item) {
      lines.push([
        String(item.at || ''),
        String(item.dish || ''),
        Number(item.score || 0),
        String(item.grade || ''),
        String(item.label || ''),
        (item.ingredients || []).join('、')
      ].map(csvCell).join(','));
    });
    var day = dateKeyFromDate(new Date());
    var blob = new Blob(['\ufeff' + lines.join('\r\n')], {
      type: 'text/csv;charset=utf-8'
    });
    var url = URL.createObjectURL(blob);
    var link = document.createElement('a');
    link.href = url;
    link.download = '下厨记录-' + day + '.csv';
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
    showToast('下厨记录已导出');
  }

  function renderCookCuisines(cuisines) {
    var names = [];
    var source = (Array.isArray(cuisines) ? cuisines : []).concat(
      (cookState.dishes || []).map(function (dish) { return dish.cuisine || '家常菜'; })
    );
    source.forEach(function (name) {
      if (typeof name === 'string' && name.trim() && names.indexOf(name.trim()) < 0) names.push(name.trim());
    });
    $('cook-cuisine').innerHTML = '<option value="all">全部菜系</option>' + names.map(function (name) {
      return '<option value="' + escapeHtml(name) + '">' + escapeHtml(name) + '</option>';
    }).join('');
    if (names.indexOf(state.cookCuisine) < 0) state.cookCuisine = 'all';
    $('cook-cuisine').value = state.cookCuisine || 'all';
  }

  function normalizeCookSearch(value) {
    return String(value || '').normalize('NFKC').toLowerCase().trim();
  }

  function cookSearchTerms(value) {
    return normalizeCookSearch(value).split(/[\s,、;]+/).filter(Boolean);
  }

  function setCookQuery(value) {
    var query = cookSearchTerms(value).join(' ');
    if (query === cookState.query) return;
    cookState.query = query;
    $('cook-unavailable').open = Boolean(query);
    renderCookDishes();
  }

  function filterCookDishes(dishes, meal, cuisine, query) {
    var terms = cookSearchTerms(query);
    return (dishes || []).filter(function (dish) {
      if (meal && meal !== 'all' && !(dish.meals || []).includes(meal)) return false;
      if (cuisine && cuisine !== 'all' && (dish.cuisine || '家常菜') !== cuisine) return false;
      if (!terms.length) return true;
      var names = [dish.name].concat(
        dish.ingredients || [], dish.seasonings || [],
        dish.resolved_ingredients || [], dish.resolved_seasonings || [],
        dish.missing_ingredients || [], dish.missing_seasonings || []
      );
      var text = normalizeCookSearch(names.join('\n'));
      return terms.every(function (term) { return text.includes(term); });
    });
  }

  function renderCookDishes() {
    if (cookState.loadingDishes) return;
    var root = $('cook-dishes');
    var missingPanel = $('cook-unavailable');
    var shoppingPanel = $('cook-shopping');
    if (cookState.dishesError) {
      $('cook-count').textContent = '';
      missingPanel.hidden = true;
      shoppingPanel.hidden = true;
      root.innerHTML = '<div class="cook-empty">菜谱读取失败：' +
        escapeHtml(cookState.dishesError) + '</div>';
      return;
    }
    var filter = state.cookFilter || 'all';
    var cuisine = state.cookCuisine || 'all';
    var query = cookState.query;
    var dishes = filterCookDishes(cookState.dishes, filter, cuisine, query);
    var readyNames = new Set(dishes.map(function (dish) { return dish.name; }));
    var unavailable = filterCookDishes(cookState.unavailable, filter, cuisine, query).filter(function (dish) {
      return !readyNames.has(dish.name);
    });
    var readOnly = Boolean(state.data && state.data.preview);
    var disabled = cookState.shoppingRequest ? ' disabled' : '';
    var shoppingItems = cookState.shoppingItems;
    shoppingPanel.hidden = !shoppingItems.length;
    $('cook-shopping-count').textContent = '采购清单（' + shoppingItems.length + ' 项）';
    var nextTrip = (cookState.shoppingNextAt || '').match(/^\d{4}-(\d{2})-(\d{2})T(\d{2}:\d{2})$/);
    var shoppingStatus = cookState.canRequestShopping ? '等待生成买菜日程' : '日程采购已关闭';
    if (cookState.shoppingNextAt === null) shoppingStatus = '暂时无法核对采购日程';
    if (nextTrip) {
      shoppingStatus = '预计 ' + Number(nextTrip[1]) + ' 月 ' + Number(nextTrip[2]) + ' 日 ' + nextTrip[3] + ' 入库';
    }
    $('cook-shopping-status').textContent = shoppingStatus;
    $('cook-shopping-items').innerHTML = shoppingItems.map(function (name) {
      return '<li><span>' + escapeHtml(name) + '</span>' + (readOnly ? '' :
        '<button type="button" class="mini-btn" data-remove-grocery="' + escapeHtml(name) + '"' +
        ' aria-label="移除' + escapeHtml(name) + '"' + disabled + '>移除</button>') + '</li>';
    }).join('');
    missingPanel.hidden = !unavailable.length;
    if (!dishes.length && unavailable.length) missingPanel.open = true;
    $('cook-unavailable-count').textContent = '缺料菜谱（' + unavailable.length + ' 道）';
    $('cook-unavailable-list').innerHTML = unavailable.map(function (dish) {
      var ingredients = dish.missing_ingredients || [];
      var seasonings = dish.missing_seasonings || [];
      var missing = [ingredients.length && ('缺食材：' + ingredients.join('、')),
        seasonings.length && ('缺调料：' + seasonings.join('、'))]
        .filter(Boolean).join(' · ');
      var queued = ingredients.concat(seasonings).every(function (name) {
        return shoppingItems.indexOf(name) >= 0;
      });
      var action = !cookState.canRequestShopping || readOnly ? '' :
        '<button type="button" class="mini-btn" data-shop-dish="' + escapeHtml(dish.name) + '"' +
        (queued ? ' disabled' : disabled) + '>' + (queued ? '已在采购清单' : '加入采购清单') + '</button>';
      return '<li><strong>' + escapeHtml(dish.name) + '</strong><span>' + escapeHtml(missing) +
        '</span>' + action + '</li>';
    }).join('');
    $('cook-count').textContent = '可制作 ' + dishes.length + ' 道';
    if (!dishes.length) {
      if (query && !unavailable.length) {
        root.innerHTML = '<div class="cook-empty"><p>当前筛选下没有匹配的菜谱。</p>' +
          '<button type="button" class="mini-btn" data-cook-clear-search>清除搜索</button></div>';
        return;
      }
      root.innerHTML = unavailable.length ? '' : '<div class="cook-empty">' +
        (!cookState.dishes.length
          ? '冰箱里凑不出一整道菜，先去买菜吧。'
          : '当前餐次和菜系没有食材齐全的菜，换个筛选或补充食材吧。') + '</div>';
      return;
    }
    root.innerHTML = dishes.map(function (dish) {
      var ingredients = (dish.ingredients || []).join('、');
      var meals = (dish.meals || []).join(' / ');
      return '<button type="button" class="cook-dish" data-name="' + escapeHtml(dish.name) + '">' +
        ItemArtwork.draw(dish, 'dish') + '<span class="cook-dish-name">' + escapeHtml(dish.name) +
        (dish.custom ? '<em class="cook-tag">自制</em>' : '') + '</span>' +
        '<span class="cook-dish-meta">食材：' + escapeHtml(ingredients) +
        (dish.seasonings && dish.seasonings.length ? '；调料：' + escapeHtml(dish.seasonings.join('、')) : '') + '</span>' +
        '<span class="cook-dish-foot"><span>' + escapeHtml(dish.cuisine || '家常菜') + ' · ' +
        escapeHtml(dish.method || '家常做法') + '</span>' +
        '<em>' + escapeHtml(meals) + '</em></span></button>';
    }).join('');
  }

  function startCookGame(name) {
    var dish = null;
    for (var i = 0; i < cookState.dishes.length; i++) {
      if (String(cookState.dishes[i].name) === String(name)) {
        dish = cookState.dishes[i];
        break;
      }
    }
    if (!dish) return;
    clearCookRuntime();
    clearCookPoll();
    cookState.serving = null;
    cookState.dish = dish;
    var choices = cookState.scheduledMeals.filter(function (meal) { return meal.dish === dish.name; });
    var mealSelect = $('cook-meal-event');
    mealSelect.innerHTML = '<option value="">单独下厨</option>' + choices.map(function (meal) {
      return '<option value="' + escapeHtml(meal.id) + '">日程' + escapeHtml(meal.meal) +
        ' · ' + escapeHtml(String(meal.end_at).slice(11)) + ' 结束</option>';
    }).join('');
    mealSelect.value = '';
    $('cook-plan-meal').classList.toggle('hidden', !choices.length);
    cookState.games = COOK_GAMES.slice();
    cookState.gameIndex = 0;
    cookState.scores = [];
    cookState.result = null;
    cookState.submission = null;
    $('cook-dish-step').classList.add('hidden');
    $('cook-game-step').classList.remove('hidden');
    $('cook-result-step').classList.add('hidden');
    $('cook-reply').classList.add('hidden');
    $('cook-reply').textContent = '';
    $('cook-sub').textContent = '做：' + dish.name;
    startCookStage();
  }

  function startCookStage() {
    clearCookRuntime();
    if (cookState.gameIndex >= cookState.games.length) {
      finishCookGame();
      return;
    }
    var game = cookState.games[cookState.gameIndex];
    $('cook-round').textContent = '第 ' + (cookState.gameIndex + 1) + ' / ' +
      cookState.games.length + ' 关 · ' + game.label;
    $('cook-hint').textContent = game.hint;
    $('cook-stop').classList.add('hidden');
    $('cook-stop').disabled = false;
    $('cook-stop').textContent = '下锅！';
    $('cook-game-stage').innerHTML = '';
    if (game.id === 'chop') startChopStage();
    else if (game.id === 'heat') startHeatStage();
    else startSeasonStage();
  }

  function completeCookStage(score, note) {
    if (cookRuntime.done) return;
    cookRuntime.done = true;
    var value = Math.max(0, Math.min(100, Math.round(Number(score) || 0)));
    cookState.scores.push(value);
    if (cookRuntime.cleanup) {
      try { cookRuntime.cleanup(); } catch (e) {}
      cookRuntime.cleanup = null;
    }
    cookState.stopHandler = null;
    $('cook-stop').disabled = true;
    $('cook-stop').classList.add('hidden');
    var game = cookState.games[cookState.gameIndex] || {};
    $('cook-hint').textContent = (game.label || '这一关') + '：' + value + ' 分' +
      (note ? '，' + note : '');
    cookRuntime.timer = window.setTimeout(function () {
      cookRuntime.timer = 0;
      cookState.gameIndex += 1;
      startCookStage();
    }, 850);
  }

  // ---------------------------------------------------------- 切菜
  function startChopStage() {
    var dish = cookState.dish || {};
    var source = Array.isArray(dish.ingredients) ? dish.ingredients.slice() : [];
    var ingredients = [];
    for (var i = 0; i < source.length && ingredients.length < 4; i++) {
      var name = String(source[i] || '').trim();
      if (name && ingredients.indexOf(name) < 0) ingredients.push(name);
    }
    if (ingredients.length < 2) {
      ingredients = ['青菜', '肉片', '葱花'].slice(0, Math.max(2, ingredients.length || 2));
    }
    var order = ingredients.slice();
    var buttons = ingredients.slice().sort(function () { return Math.random() - 0.5; });
    var step = 0;
    var mistakes = 0;
    var stage = $('cook-game-stage');
    $('cook-hint').textContent = '按顺序切：先切「' + order[0] + '」';
    stage.innerHTML = '<div class="cook-chop">' +
      '<div class="cook-chop-now">要切：<b id="cook-chop-target">' + escapeHtml(order[0]) + '</b></div>' +
      '<div class="cook-chop-progress" id="cook-chop-progress">1 / ' + order.length + '</div>' +
      '<div class="cook-chop-buttons">' + buttons.map(function (name) {
        return '<button type="button" class="cook-chop-btn" data-name="' +
          escapeHtml(name) + '">' + escapeHtml(name) + '</button>';
      }).join('') + '</div></div>';

    var nodes = stage.querySelectorAll('.cook-chop-btn');
    var onClick = function (event) {
      if (cookRuntime.done) return;
      var button = event.currentTarget;
      var name = button.getAttribute('data-name');
      if (name === order[step]) {
        step += 1;
        if (step >= order.length) {
          completeCookStage(Math.max(0, 100 - mistakes * 15), mistakes ? '手有点抖' : '刀工利落');
          return;
        }
        var target = $('cook-chop-target');
        var progress = $('cook-chop-progress');
        if (target) target.textContent = order[step];
        if (progress) progress.textContent = (step + 1) + ' / ' + order.length;
        $('cook-hint').textContent = '下一刀：「' + order[step] + '」';
      } else {
        mistakes += 1;
        button.classList.add('wrong');
        window.setTimeout(function () { button.classList.remove('wrong'); }, 260);
        $('cook-hint').textContent = '切歪了！下一刀还是「' + order[step] + '」';
      }
    };
    Array.prototype.forEach.call(nodes, function (node) {
      node.addEventListener('click', onClick);
    });
    cookRuntime.cleanup = function () {
      Array.prototype.forEach.call(nodes, function (node) {
        node.removeEventListener('click', onClick);
      });
    };
  }

  // ---------------------------------------------------------- 火候
  function startHeatStage() {
    var totalRounds = 2;
    var round = 0;
    var roundScores = [];
    var marker = 0;
    var direction = 1;
    var speed = 0;
    var active = false;
    var locked = false;
    var raf = 0;
    var lastTs = 0;
    var stage = $('cook-game-stage');
    stage.innerHTML = '<div class="cook-bar"><div class="cook-zone"></div>' +
      '<div class="cook-marker" id="cook-marker"></div></div>';
    $('cook-stop').classList.remove('hidden');

    function tick(ts) {
      if (!active) return;
      var last = lastTs || ts;
      var delta = Math.min(64, ts - last);
      lastTs = ts;
      marker += direction * speed * delta / 1000;
      if (marker >= 100) { marker = 100; direction = -1; }
      if (marker <= 0) { marker = 0; direction = 1; }
      var node = $('cook-marker');
      if (node) node.style.left = marker + '%';
      raf = requestAnimationFrame(tick);
    }

    function beginRound() {
      round += 1;
      if (round > totalRounds) {
        var total = 0;
        for (var i = 0; i < roundScores.length; i++) total += roundScores[i];
        completeCookStage(Math.round(total / Math.max(1, roundScores.length)), '两锅都出锅了');
        return;
      }
      marker = 0;
      direction = 1;
      speed = 70 + round * 26;
      locked = false;
      active = true;
      $('cook-stop').disabled = false;
      $('cook-stop').classList.remove('hidden');
      $('cook-stop').textContent = '下锅！';
      $('cook-hint').textContent = '第 ' + round + ' 锅：看准绿色区域，点「下锅」';
      lastTs = 0;
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(tick);
    }

    function stopRound() {
      if (!active || locked) return;
      locked = true;
      active = false;
      cancelAnimationFrame(raf);
      var score = Math.max(0, Math.min(100, Math.round(100 - Math.abs(marker - 50) * 2.2)));
      roundScores.push(score);
      $('cook-stop').disabled = true;
      $('cook-hint').textContent = '第 ' + round + ' 锅：' + score + ' 分' +
        (score >= 80 ? '，火候刚好' : score >= 50 ? '，还能吃' : '，有点悬');
      cookRuntime.timer = window.setTimeout(function () {
        cookRuntime.timer = 0;
        beginRound();
      }, 850);
    }

    cookState.stopHandler = stopRound;
    cookRuntime.cleanup = function () {
      active = false;
      cancelAnimationFrame(raf);
      cookState.stopHandler = null;
    };
    beginRound();
  }

  // ---------------------------------------------------------- 调味
  function startSeasonStage() {
    var flavors = [
      { key: 'salt', label: '盐', speed: 72, pos: Math.random() * 100, direction: 1 },
      { key: 'soy', label: '酱', speed: 98, pos: Math.random() * 100, direction: -1 },
      { key: 'spice', label: '辣', speed: 126, pos: Math.random() * 100, direction: 1 }
    ];
    var done = {};
    var scores = [];
    var raf = 0;
    var lastTs = 0;
    var stage = $('cook-game-stage');
    $('cook-hint').textContent = '看准目标区，点「加」，把三种味道调到合适的位置';
    stage.innerHTML = '<div class="cook-season">' + flavors.map(function (flavor) {
      return '<div class="cook-season-row" data-flavor="' + flavor.key + '">' +
        '<span class="cook-season-name">' + flavor.label + '</span>' +
        '<div class="cook-season-bar"><div class="cook-season-zone"></div>' +
        '<div class="cook-season-marker" id="cook-season-marker-' + flavor.key + '"></div></div>' +
        '<button type="button" class="cook-season-btn" data-flavor="' + flavor.key + '">加</button></div>';
    }).join('') + '</div>';

    function paint() {
      flavors.forEach(function (flavor) {
        var marker = $('cook-season-marker-' + flavor.key);
        if (marker) marker.style.left = flavor.pos + '%';
      });
    }

    function tick(ts) {
      var last = lastTs || ts;
      var delta = Math.min(64, ts - last);
      lastTs = ts;
      flavors.forEach(function (flavor) {
        if (done[flavor.key]) return;
        flavor.pos += flavor.direction * flavor.speed * delta / 1000;
        if (flavor.pos >= 100) { flavor.pos = 100; flavor.direction = -1; }
        if (flavor.pos <= 0) { flavor.pos = 0; flavor.direction = 1; }
      });
      paint();
      raf = requestAnimationFrame(tick);
    }

    function onAdd(event) {
      var key = event.currentTarget.getAttribute('data-flavor');
      var flavor = null;
      for (var i = 0; i < flavors.length; i++) {
        if (flavors[i].key === key) { flavor = flavors[i]; break; }
      }
      if (!flavor || done[key]) return;
      done[key] = true;
      var score = Math.max(0, Math.min(100, Math.round(100 - Math.abs(flavor.pos - 50) * 2.2)));
      scores.push(score);
      event.currentTarget.disabled = true;
      event.currentTarget.textContent = score + ' 分';
      $('cook-hint').textContent = flavor.label + '：' + score + ' 分' +
        (score >= 80 ? '，味道刚好' : score >= 50 ? '，还能入口' : '，手抖了');
      var remaining = 0;
      for (var k = 0; k < flavors.length; k++) {
        if (!done[flavors[k].key]) remaining += 1;
      }
      if (remaining === 0) {
        var total = 0;
        for (var j = 0; j < scores.length; j++) total += scores[j];
        completeCookStage(Math.round(total / scores.length), '味道定下来了');
      }
    }

    var nodes = stage.querySelectorAll('.cook-season-btn');
    Array.prototype.forEach.call(nodes, function (node) {
      node.addEventListener('click', onAdd);
    });
    cookRuntime.cleanup = function () {
      cancelAnimationFrame(raf);
      Array.prototype.forEach.call(nodes, function (node) {
        node.removeEventListener('click', onAdd);
      });
    };
    paint();
    raf = requestAnimationFrame(tick);
  }

  function stopCookRound() {
    if (cookState.stopHandler) cookState.stopHandler();
  }

  function finishCookGame() {
    if (!cookState.dish || cookState.submission) return;
    clearCookRuntime();
    var total = 0;
    var count = cookState.scores.length;
    for (var i = 0; i < count; i++) total += cookState.scores[i];
    var average = Math.round(total / Math.max(1, count));
    cookState.submission = {
      dish: cookState.dish.name,
      score: average,
      persona: String(state.persona || ''),
      meal_event_id: $('cook-meal-event').value || '',
      request_id: 'cook-' + (typeof crypto !== 'undefined' && crypto.randomUUID
        ? crypto.randomUUID() : Date.now().toString(36) + '-' + Math.random().toString(36).slice(2)),
      pending: false,
      done: false
    };
    submitCookResult(cookState.submission);
  }

  function submitCookResult(submission) {
    if (submission !== cookState.submission || submission.pending || submission.done) return;
    submission.pending = true;
    $('cook-game-step').classList.add('hidden');
    $('cook-result-step').classList.remove('hidden');
    $('cook-result-dish').innerHTML = '<div class="cook-cooking">正在尝味道...</div>';
    $('cook-taste').innerHTML = '';
    $('cook-reply').classList.add('hidden');
    $('cook-reply').textContent = '';
    $('cook-serve').classList.add('hidden');
    var url = '/api/cooking/cook' + (submission.persona ? '?persona=' + encodeURIComponent(submission.persona) : '');
    return fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ dish: submission.dish, score: submission.score, request_id: submission.request_id,
                             meal_event_id: submission.meal_event_id })
    })
      .then(function (response) { return response.json(); })
      .then(function (data) {
        if (submission !== cookState.submission) return;
        if (!data.ok) {
          var failure = new Error(data.error || '做菜失败');
          failure.mealUnavailable = data.code === 'meal_unavailable';
          throw failure;
        }
        submission.done = true;
        cookState.result = data;
        renderCookResult(data);
      })
      .catch(function (error) {
        if (submission !== cookState.submission) return;
        var saveSeparately = error.mealUnavailable && submission.meal_event_id;
        $('cook-result-dish').innerHTML = '<div class="cook-empty">' + escapeHtml(error.message) +
          '</div><button type="button" id="cook-retry-same">' +
          (saveSeparately ? '按单独下厨保存' : '重试保存这次结果') + '</button>';
        $('cook-retry-same').addEventListener('click', function () {
          if (saveSeparately) submission.meal_event_id = '';
          submitCookResult(submission);
        });
      })
      .finally(function () {
        submission.pending = false;
      });
  }

  function renderCookResult(data) {
    var dish = data.dish || {};
    var taste = data.taste || {};
    $('cook-sub').textContent = '做好了：' + (dish.name || '一道菜');
    $('cook-result-dish').innerHTML =
      '<button type="button" class="cook-result-card" id="cook-result-card">' +
      '<span class="cook-result-emoji">🍲</span>' +
      '<span class="cook-result-info"><b>' + escapeHtml(dish.name || '') + '</b>' +
      '<small>食材：' + escapeHtml((dish.ingredients || []).join('、')) +
      (dish.seasonings && dish.seasonings.length ? '；调料：' + escapeHtml(dish.seasonings.join('、')) : '') + '</small>' +
      '<small>' + escapeHtml(dish.method || '家常做法') + '</small>' +
      (dish.description ? '<small>' + escapeHtml(dish.description) + '</small>' : '') + '</span></button>';
    $('cook-taste').innerHTML =
      '<div class="cook-taste-line"><span class="cook-grade grade-' + escapeHtml(taste.grade || 'C') + '">' +
      escapeHtml(taste.grade || '') + '</span><b>' + escapeHtml(taste.label || '') + '</b>' +
      '<span class="cook-score">' + escapeHtml(String(taste.score != null ? taste.score : '')) +
      ' 分</span></div><p>' + escapeHtml(taste.comment || '') + '</p>' +
      (data.scheduled_meal ? '<p>已计入日程' + escapeHtml(data.scheduled_meal.meal) + '，食材已结算。</p>' : '');
    $('cook-serve').classList.remove('hidden');
    $('cook-serve').disabled = false;
    $('cook-serve').textContent = ('点这道菜，叫' + herName() + '来吃饭');
    $('cook-reply').classList.add('hidden');
    $('cook-reply').textContent = '';
    var card = $('cook-result-card');
    if (card) card.addEventListener('click', serveCookedDish);
  }

  function serveCookedDish() {
    if (!cookState.result || cookState.serving) return;
    var invitation = { result: cookState.result };
    cookState.serving = invitation;
    var dish = cookState.result.dish || {};
    var taste = cookState.result.taste || {};
    $('cook-serve').disabled = true;
    $('cook-serve').textContent = '去叫她了...';
    $('cook-reply').classList.remove('hidden');
    $('cook-reply').textContent = '正在传达用餐邀请...';
    fetch('/api/cooking/serve', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ dish: dish.name, taste: taste,
        cooking_request_id: (cookState.submission && cookState.submission.request_id) || '' })
    })
      .then(function (response) { return response.json(); })
      .then(function (data) {
        if (cookState.serving !== invitation) return;
        if (!data.ok) throw new Error(data.error || '呼叫失败');
        pollCookReply(data.id, Date.now(), invitation);
      })
      .catch(function (error) {
        if (cookState.serving !== invitation) return;
        cookState.serving = null;
        $('cook-serve').disabled = false;
        $('cook-serve').textContent = '再叫她一次';
        $('cook-reply').textContent = '没叫应：' + error.message;
      });
  }

  function pollCookReply(id, startedAt, invitation) {
    if (cookState.serving !== invitation) return;
    cookState.pollTimer = window.setTimeout(function () {
      if (cookState.serving !== invitation) return;
      fetch('/api/interact?id=' + encodeURIComponent(id), { cache: 'no-store' })
        .then(function (response) { return response.json(); })
        .then(function (data) {
          if (cookState.serving !== invitation) return;
          if (!data.ok) throw new Error(data.error || '读取失败');
          if (data.pending) {
            if (Date.now() - startedAt > 45000) throw new Error('她好像没听见');
            pollCookReply(id, startedAt, invitation);
            return;
          }
          $('cook-reply').textContent = interactionReplyText(data.response);
          $('cook-serve').textContent = '已收到她的回复';
          clearCookPoll();
        })
        .catch(function (error) {
          if (cookState.serving !== invitation) return;
          cookState.serving = null;
          $('cook-serve').disabled = false;
          $('cook-serve').textContent = '再叫她一次';
          $('cook-reply').textContent = '没叫应：' + error.message;
          clearCookPoll();
        });
    }, 1200);
  }

  function clearCookPoll() {
    if (cookState.pollTimer) {
      clearTimeout(cookState.pollTimer);
      cookState.pollTimer = 0;
    }
  }

