  // ---------------------------------------------------------------- 自制菜品
  // Pick ingredients, seasonings and a method from the fridge; the AI invents the dish;
  // it is saved as a recipe, then cooked with the same three mini-games as any other dish.

  var cookPick = { ingredients: [], seasonings: [], method: '' };
  var cookPantry = { ingredients: [], seasonings: [], methods: [], saved: [], limits: { ingredients: 8, seasonings: 4, note: 40 } };
  var cookCustomBusy = false;

  function setCookTab(tab) {
    var custom = tab === 'custom';
    $('cook-fridge-pane').classList.toggle('hidden', custom);
    $('cook-custom-pane').classList.toggle('hidden', !custom);
    document.querySelectorAll('[data-cook-tab]').forEach(function (button) {
      var on = button.getAttribute('data-cook-tab') === tab;
      button.classList.toggle('active', on);
      button.setAttribute('aria-selected', on ? 'true' : 'false');
    });
    $('cook-sub').textContent = custom ? '自己搭一道菜' : '冰箱里能做这些菜';
    if (custom) loadCookPantry();
  }

  function resetCookCustom() {
    cookPick = { ingredients: [], seasonings: [], method: '' };
    cookCustomBusy = false;
    $('cook-custom-note').value = '';
    $('cook-custom-status').textContent = '';
    $('cook-custom-status').classList.remove('bad');
    $('cook-custom-result').classList.add('hidden');
    $('cook-custom-result').innerHTML = '';
    $('cook-custom-go').disabled = false;
    setCookTab('fridge');
  }

  function loadCookPantry() {
    fetch('/api/cooking/pantry', { cache: 'no-store' })
      .then(function (response) { return response.json(); })
      .then(function (data) {
        if (!data.ok) throw new Error(data.error || '读取失败');
        cookPantry = data;
        // something eaten since the last visit can no longer be picked
        var has = function (list, name) { return list.some(function (item) { return item.name === name; }); };
        cookPick.ingredients = cookPick.ingredients.filter(function (name) { return has(data.ingredients, name); });
        cookPick.seasonings = cookPick.seasonings.filter(function (name) { return has(data.seasonings, name); });
        renderCookPantry();
      })
      .catch(function (error) {
        setCookCustomStatus('冰箱打不开了：' + error.message, true);
      });
  }

  function setCookCustomStatus(text, bad) {
    var status = $('cook-custom-status');
    status.textContent = text || '';
    status.classList.toggle('bad', !!bad);
  }

  function cookChip(item, kind, picked) {
    var quantity = item.quantity != null ? ' · ' + item.quantity + (item.unit || '') : '';
    return '<button type="button" class="cook-chip' + (picked ? ' on' : '') + '" data-kind="' + kind +
      '" data-name="' + escapeHtml(item.name) + '" aria-pressed="' + (picked ? 'true' : 'false') + '">' +
      escapeHtml(item.name) + (kind === 'method' ? '' : '<small>' + escapeHtml(quantity) + '</small>') + '</button>';
  }

  function renderCookPantry() {
    var limits = cookPantry.limits || {};
    $('cook-ingredients').innerHTML = cookPantry.ingredients.length
      ? cookPantry.ingredients.map(function (item) {
        return cookChip(item, 'ingredient', cookPick.ingredients.indexOf(item.name) >= 0);
      }).join('')
      : '<span class="cook-empty">冰箱里没有食材了，先去买菜吧。</span>';
    $('cook-seasonings').innerHTML = cookPantry.seasonings.length
      ? cookPantry.seasonings.map(function (item) {
        return cookChip(item, 'seasoning', cookPick.seasonings.indexOf(item.name) >= 0);
      }).join('')
      : '<span class="cook-empty">没有调料；不选也行，会只用盐、水、油。</span>';
    $('cook-methods').innerHTML = (cookPantry.methods || []).map(function (name) {
      return cookChip({ name: name }, 'method', cookPick.method === name);
    }).join('');
    $('cook-pick-ing-count').textContent = cookPick.ingredients.length + ' / ' + (limits.ingredients || 8);
    $('cook-pick-sea-count').textContent = cookPick.seasonings.length + ' / ' + (limits.seasonings || 4);
    $('cook-custom-note').maxLength = limits.note || 40;
    renderCookSaved();
  }

  function toggleCookPick(kind, name) {
    var limits = cookPantry.limits || {};
    if (kind === 'method') {
      cookPick.method = cookPick.method === name ? '' : name;
    } else {
      var list = kind === 'ingredient' ? cookPick.ingredients : cookPick.seasonings;
      var limit = kind === 'ingredient' ? (limits.ingredients || 8) : (limits.seasonings || 4);
      var index = list.indexOf(name);
      if (index >= 0) {
        list.splice(index, 1);
      } else if (list.length >= limit) {
        setCookCustomStatus((kind === 'ingredient' ? '食材' : '调料') + '最多选 ' + limit + ' 样', true);
        return;
      } else {
        list.push(name);
      }
    }
    setCookCustomStatus('');
    renderCookPantry();
  }

  function generateCookDish() {
    if (cookCustomBusy) return;
    if (!cookPick.ingredients.length) {
      setCookCustomStatus('至少选一样食材', true);
      return;
    }
    if (!cookPick.method) {
      setCookCustomStatus('选一个做法', true);
      return;
    }
    cookCustomBusy = true;
    $('cook-custom-go').disabled = true;
    $('cook-custom-result').classList.add('hidden');
    setCookCustomStatus('AI 正在想这道菜，通常要十来秒……');
    postJson('/api/cooking/custom', {
      ingredients: cookPick.ingredients,
      seasonings: cookPick.seasonings,
      method: cookPick.method,
      note: $('cook-custom-note').value.trim()
    })
      .then(function (data) {
        if (!data.ok) throw new Error(data.error || '没想出来');
        setCookCustomStatus('想好了');
        renderCookCustomResult(data.dish);
        loadCookPantry();
        loadCookDishes();
      })
      .catch(function (error) {
        setCookCustomStatus(error.message || '没想出来', true);
      })
      .then(function () {
        cookCustomBusy = false;
        $('cook-custom-go').disabled = false;
      });
  }

  function renderCookCustomResult(dish) {
    var box = $('cook-custom-result');
    var parts = (dish.ingredients || []).join('、') + (dish.seasonings && dish.seasonings.length
      ? '；调料：' + dish.seasonings.join('、') : '');
    box.innerHTML =
      '<h4>' + escapeHtml(dish.name) + ' <small>' + escapeHtml(dish.cuisine || '自制') + ' · ' +
      escapeHtml(dish.method || '') + '</small></h4>' +
      (dish.description ? '<p>' + escapeHtml(dish.description) + '</p>' : '') +
      '<small>食材：' + escapeHtml(parts) + '</small>' +
      '<ol>' + (dish.steps || []).map(function (step) { return '<li>' + escapeHtml(step) + '</li>'; }).join('') + '</ol>' +
      '<button type="button" class="cook-main-btn" id="cook-custom-start">开始做</button>';
    box.classList.remove('hidden');
    $('cook-custom-start').addEventListener('click', function () { cookCustomDish(dish); });
  }

  function cookCustomDish(dish) {
    // the dish is already saved on the server; make sure the list the game looks in has it
    var known = cookState.dishes.some(function (entry) { return String(entry.name) === String(dish.name); });
    if (!known) cookState.dishes.unshift(dish);
    startCookGame(dish.name);
  }

  function renderCookSaved() {
    var box = $('cook-saved');
    var saved = cookPantry.saved || [];
    if (!saved.length) {
      box.innerHTML = '';
      return;
    }
    box.innerHTML = '<h4>我的自制菜谱</h4>' + saved.map(function (dish) {
      return '<div class="cook-saved-row"><span><b>' + escapeHtml(dish.name) + '</b><small>' +
        escapeHtml((dish.ingredients || []).join('、') + (dish.seasonings && dish.seasonings.length
          ? ' + ' + dish.seasonings.join('、') : '') + ' · ' + (dish.method || '')) + '</small></span>' +
        '<button type="button" class="mini-btn" data-saved-cook="' + escapeHtml(dish.name) + '">做</button>' +
        '<button type="button" class="mini-btn" data-saved-delete="' + escapeHtml(dish.name) +
        '" aria-label="删除' + escapeHtml(dish.name) + '">删</button></div>';
    }).join('');
  }

  function cookSavedDish(name) {
    var dish = cookState.dishes.filter(function (entry) { return String(entry.name) === String(name); })[0];
    if (!dish) {
      setCookCustomStatus('这道菜现在做不了：食材或调料不够了', true);
      return;
    }
    startCookGame(dish.name);
  }

  function deleteSavedCookDish(name) {
    postJson('/api/cooking/custom_delete', { name: name })
      .then(function (data) {
        if (!data.ok) throw new Error(data.error || '删除失败');
        cookState.dishes = cookState.dishes.filter(function (entry) { return String(entry.name) !== String(name); });
        loadCookPantry();
        loadCookDishes();
      })
      .catch(function (error) {
        setCookCustomStatus(error.message || '删除失败', true);
      });
  }

  function initCookCustom() {
    document.querySelectorAll('[data-cook-tab]').forEach(function (button) {
      button.addEventListener('click', function () { setCookTab(button.getAttribute('data-cook-tab')); });
    });
    $('cook-custom-pane').addEventListener('click', function (event) {
      var chip = event.target.closest('.cook-chip');
      if (chip) {
        toggleCookPick(chip.getAttribute('data-kind'), chip.getAttribute('data-name'));
        return;
      }
      var cookButton = event.target.closest('[data-saved-cook]');
      if (cookButton) {
        cookSavedDish(cookButton.getAttribute('data-saved-cook'));
        return;
      }
      var deleteButton = event.target.closest('[data-saved-delete]');
      if (deleteButton) deleteSavedCookDish(deleteButton.getAttribute('data-saved-delete'));
    });
    $('cook-custom-go').addEventListener('click', generateCookDish);
  }
