  var stateSequence = 0;
  var stateRefreshStartedAt = null;
  // 当前家具/灵感列表对应的角色；null 表示还没按状态里的角色加载过
  var itemsPersona = null;
  var homeItemsSequence = 0;
  var wishesSequence = 0;
  // 插件时区与浏览器时区之差（毫秒），由状态里的 now_time 推算
  var serverClockOffsetMs = 0;
  var pendingActionsSignature = '';
  // 家里的改动版本（她换了画、挪了家具）：变了就重新读一遍家具，面板不用刷新
  var homeRevision = null;
  function fetchState() {
    var sequence = ++stateSequence;
    stateRefreshStartedAt = Date.now();
    var params = new URLSearchParams();
    if (state.persona) params.set('persona', state.persona);
    var pageParams = new URLSearchParams(window.location.search);
    if (pageParams.get('time')) params.set('time', pageParams.get('time'));
    var url = '/api/state' + (params.toString() ? '?' + params.toString() : '');
    return fetch(url, { cache: 'no-store' })
      .then(function (response) { return response.json(); })
      .then(function (data) {
        if (sequence !== stateSequence) return;
        state.data = data;
        state.error = !data.ok;
        state.lastData = data;
        state.lastFetchErrorAt = 0;
        if (data.ok && data.persona) {
          if (state.persona && state.persona !== data.persona) resetPanelChat();
          state.persona = data.persona;
          $('talk-panel').hidden = $('talk-open').hidden = data.allow_user_chat === false;
        }
        updateServerClock(data);
        try {
          applyHerName();
        } catch (error) {
          console.error('[模拟人生] her name update failed', error);
        }
        try {
          checkDeliveryArrivals(data.deliveries || []);
        } catch (error) {
          console.error('[模拟人生] delivery check failed', error);
        }
        try {
          checkAffectionLevel(data.affection || {});
        } catch (error) {
          console.error('[模拟人生] affection level check failed', error);
        }
        try {
          renderUpgradeNotice(data.notices || []);
        } catch (error) {
          console.error('[模拟人生] upgrade notice render failed', error);
        }
        try {
          renderPendingActions(data.pending_actions, data.pending_actions_error);
        } catch (error) {
          console.error('[模拟人生] pending actions render failed', error);
        }
        render();
        // 家具/摆放物品/灵感按角色区分：首次拿到状态或换了角色时重新加载
        var loadedPersona = String(data.persona || '');
        if (itemsPersona === null || itemsPersona !== loadedPersona) {
          itemsPersona = loadedPersona;
          try {
            fetchHomeItems();
            fetchWishes();
            if (state.decorMode) fetchDecorItems(false);
          } catch (error) {
            console.error('[模拟人生] home items reload failed', error);
          }
          homeRevision = String(data.home_revision || '');
        } else if (data.ok && String(data.home_revision || '') !== homeRevision) {
          // 她在聊天里把画换了/把家具挪了：家里跟着变
          var firstRevision = homeRevision === null;
          homeRevision = String(data.home_revision || '');
          if (!firstRevision) {
            try {
              fetchHomeItems().then(function () { announceHomeChange(); });
              if (state.decorMode) fetchDecorItems(false);
            } catch (error) {
              console.error('[模拟人生] home change reload failed', error);
            }
          }
        }
      })
      .catch(function () {
        if (sequence !== stateSequence) return;
        state.error = true;
        var now = Date.now();
        if (!state.lastFetchErrorAt || now - state.lastFetchErrorAt > 15000) {
          showToast('无法连接本地数据服务，稍后自动重试');
          state.lastFetchErrorAt = now;
        }
        renderHeader();
      })
      .finally(function () {
        if (sequence === stateSequence) stateRefreshStartedAt = null;
      });
  }

  function resetPanelChat() {
    state.interaction = { busy: false };
    $('talk-log').textContent = '';
    $('talk-input').value = '';
    $('talk-send').disabled = false;
    setInteractionReply('');
    hideSpeech();
  }

  function switchPanelPersona(persona) {
    state.persona = persona;
    resetPanelChat();
    closeCookModal();
    closeGameModal();
    renderPendingActions([]);
    state.previewScene = null;
    state.previewRoom = null;
    // 上一个角色的家具和灵感不能留给新角色；新角色的状态到了再重新加载
    if (state.selectedItem) {
      try { closeItem(); } catch (error) { state.selectedItem = null; }
    }
    state.homeItems = [];
    state.wishes = [];
    state.decorItems = [];
    state.pendingItem = null;
    itemsPersona = null;
    homeItemsSequence++;
    wishesSequence++;
    // 快递、好感、车库的对比基线也按角色区分，换角色后以新角色第一份状态为准
    state.deliveryMap = null;
    state.lastAffectionLevel = null;
    state.lastAffectionScore = 0;
    state.lastGarageStatus = null;
    state.garageData = null;
    return fetchState();
  }

  function showToast(text) {
    var toast = $('toast');
    if (!toast) return;
    toast.textContent = text;
    toast.classList.remove('hidden');
    clearTimeout(showToast.timer);
    showToast.timer = setTimeout(function () { toast.classList.add('hidden'); }, 3200);
  }

  // "What changed" note after an upgrade; shown until dismissed once.
  function renderUpgradeNotice(notes) {
    var box = $('upgrade-notice');
    if (!box) return;
    if (!notes.length || state.upgradeNoticeClosed) {
      box.hidden = true;
      return;
    }
    $('upgrade-notice-text').innerHTML = notes.map(function (note) {
      return '<p>' + escapeHtml(note).replace(/\n/g, '<br>') + '</p>';
    }).join('');
    box.hidden = false;
    if (!box.dataset.bound) {
      box.dataset.bound = '1';
      $('upgrade-notice-close').addEventListener('click', function () {
        state.upgradeNoticeClosed = true;
        box.hidden = true;
        fetch('/api/notice/dismiss', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ persona: state.persona || '' })
        }).catch(function () {});
      });
    }
  }

  function renderPendingActions(actions, error) {
    var box = $('pending-actions');
    if (!box) {
      box = document.createElement('div');
      box.id = 'pending-actions';
      box.className = 'pending-actions pending-floating';
      document.body.appendChild(box);
    }
    var items = !error && Array.isArray(actions) ? actions : [];
    var baseTitle = document.title.replace(/^【\d+ 个待处理】/, '');
    document.title = items.length
      ? ('【' + items.length + ' 个待处理】' + baseTitle)
      : baseTitle;
    box.setAttribute('aria-live', 'polite');
    box.classList.toggle('pending-floating', Boolean(error) || items.length > 0);
    if (error) {
      pendingActionsSignature = '';
      box.classList.remove('hidden');
      box.textContent = error;
      return;
    }
    if (!items.length) {
      pendingActionsSignature = '';
      box.classList.add('hidden');
      box.innerHTML = '';
      return;
    }
    box.classList.remove('hidden');
    // 每 2 秒轮询一次：列表没变就不重建，免得主人正在填的金额被建议金额覆盖
    var signature = JSON.stringify([herName(), items.map(function (action) {
      return [action.id, action.kind, action.amount, action.label, action.source];
    })]);
    if (signature === pendingActionsSignature && box.innerHTML) return;
    var typedAmounts = {};
    var focusedId = '';
    if (box.querySelectorAll) {
      box.querySelectorAll('.pending-money-input[data-pending-input]').forEach(function (input) {
        var inputId = input.getAttribute('data-pending-input');
        typedAmounts[inputId] = input.value;
        if (document.activeElement === input) focusedId = inputId;
      });
    }
    pendingActionsSignature = signature;
    box.innerHTML ='<span class="pending-actions-label">待处理</span>' +
      items.map(function (action) {
      var id = escapeHtml(action.id || '');
      var source = String(action.source || '').trim();
      var labelText = action.label || ('把东西递给' + herName());
      var kind = String(action.kind || 'gift');
      var hint = source
        ? ('来自：' + source)
        : (kind === 'money'
          ? ('填写金额后给' + herName() + '钱')
          : kind === 'wish'
            ? ('点击实现' + herName() + '的愿望')
            : '点击把东西递过去');
      var ariaLabel = labelText + '，' + hint;
      var control = '';
      if (kind === 'money') {
        var suggested = Number(action.amount) || 0;
        control =
          '<span class="pending-action-label">' + escapeHtml(labelText) + '</span>' +
          '<input type="number" class="pending-money-input" data-pending-input="' + id + '" min="1" step="1" ' +
          'max="100000" value="' + (suggested > 0 ? suggested : '') + '" ' +
          ('placeholder="填写金额" aria-label="给' + herName() + '的金额">') +
          '<button type="button" class="pending-action-btn" data-pending-kind="money" ' +
          'data-pending-id="' + id + '" title="' + escapeHtml(hint) + '" ' +
          'aria-label="' + escapeHtml(ariaLabel) + '">给</button>';
      } else {
        control = '<button type="button" class="pending-action-btn" data-pending-kind="' +
          escapeHtml(kind) + '" data-pending-id="' + id + '" title="' +
          escapeHtml(hint) + '" aria-label="' + escapeHtml(ariaLabel) + '">' +
          escapeHtml(labelText) + '</button>';
      }
      return '<span class="pending-action-item">' +
        '<span class="pending-action-main">' +
        control +
        '<button type="button" class="pending-action-cancel" data-dismiss-id="' +
        id + '" title="取消这个待处理" aria-label="取消这个待处理">×</button>' +
        '</span>' +
        (source
          ? '<span class="pending-action-source" title="' +
            escapeHtml(hint) + '">' + escapeHtml(hint) + '</span>'
          : '') +
        '</span>';
    }).join('');
    box.querySelectorAll('.pending-money-input[data-pending-input]').forEach(function (input) {
      var inputId = input.getAttribute('data-pending-input');
      if (Object.prototype.hasOwnProperty.call(typedAmounts, inputId)) {
        input.value = typedAmounts[inputId];
      }
      if (focusedId && inputId === focusedId) input.focus();
    });
    box.querySelectorAll('[data-pending-id]').forEach(function (button) {
      button.addEventListener('click', function () {
        var kind = button.getAttribute('data-pending-kind') || 'gift';
        var item = button.closest('.pending-action-item');
        var input = item ? item.querySelector('.pending-money-input') : null;
        var amount = input ? Number(input.value) : 0;
        if (kind === 'money' && (!amount || amount <= 0)) {
          showToast(('先填写要给' + herName() + '的金额'));
          if (input) input.focus();
          return;
        }
        acceptPendingAction(
          button.getAttribute('data-pending-id'),
          button,
          kind,
          amount
        );
      });
    });
    box.querySelectorAll('[data-dismiss-id]').forEach(function (button) {
      button.addEventListener('click', function () {
        dismissPendingAction(button.getAttribute('data-dismiss-id'), button);
      });
    });
  }

  function dismissPendingAction(id, button) {
    if (!id) return;
    var scope = state.interaction;
    if (button) {
      button.disabled = true;
      button.textContent = '…';
    }
    fetch('/api/gift/dismiss', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ id: id })
    })
      .then(function (response) { return response.json(); })
      .then(function (data) {
        if (scope !== state.interaction) return;
        if (!data.ok) throw new Error(data.error || '取消失败');
        showToast('已取消这个待处理');
        fetchState();
      })
      .catch(function (error) {
        if (scope !== state.interaction) return;
        if (button) {
          button.disabled = false;
          button.textContent = '×';
        }
        showToast(error && error.message ? error.message : '取消失败');
        fetchState();
      });
  }

  function acceptPendingAction(id, button, kind, amount) {
    if (!id) return;
    var scope = state.interaction;
    kind = kind || 'gift';
    var waitsForReply = kind === 'gift';
    if (waitsForReply && scope.busy) {
      showToast('上一个互动还在等她回应');
      return;
    }
    if (waitsForReply) scope.busy = true;
    var originalText = button ? button.textContent : '';
    if (button) {
      button.disabled = true;
      button.textContent = kind === 'money'
        ? '正在给钱...'
        : kind === 'wish'
          ? '正在实现...'
          : '正在递过去...';
    }
    var payload = { id: id };
    if (kind === 'money') {
      payload.amount = Number(amount) || 0;
    }
    fetch('/api/gift/accept', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    })
      .then(function (response) { return response.json(); })
      .then(function (data) {
        if (scope !== state.interaction) return;
        if (!data.ok) throw new Error(data.error || '操作失败');
        if (data.kind === 'money') {
          showToast(('已给' + herName() + ' ') + data.amount + ' 元');
          fetchState();
          return;
        }
        if (data.kind === 'wish') {
          showToast(('已实现' + herName() + '的愿望'));
          fetchState();
          return;
        }
        state.interaction.busy = true;
        state.interaction.fromGift = true;
        setInteractionReply('她正在接你递过去的东西...');
        showToast('已经把东西递过去了');
        fetchState();
        pollInteraction(data.id, Date.now(), scope);
      })
      .catch(function (error) {
        if (scope !== state.interaction) return;
        if (waitsForReply) scope.busy = false;
        showToast(error && error.message ? error.message : '操作失败');
        if (button) {
          button.disabled = false;
          button.textContent = originalText || ('把东西递给' + herName());
        }
        fetchState();
      });
  }

  // 后端按插件时区（默认 Asia/Shanghai）算「现在」；浏览器在别的时区时，
  // 用 now_time 推出时区差（取整到 15 分钟，忽略几秒的时钟误差和网络延迟）。
  function updateServerClock(data) {
    if (!data || !data.ok || data.preview) return;
    if (new URLSearchParams(window.location.search).get('time')) return;
    var match = /^(\d{1,2}):(\d{2})(?::(\d{2}))?/.exec(String(data.now_time || ''));
    if (!match) return;
    var serverSeconds = Number(match[1]) * 3600 + Number(match[2]) * 60 + Number(match[3] || 0);
    var local = new Date();
    var localSeconds = local.getHours() * 3600 + local.getMinutes() * 60 + local.getSeconds();
    var diff = serverSeconds - localSeconds;
    if (diff > 43200) diff -= 86400;
    if (diff < -43200) diff += 86400;
    serverClockOffsetMs = Math.round(diff / 900) * 900 * 1000;
  }

  // 插件时区下的当前时间；用本地 getter（getHours/getDate…）读取
  function serverNow() {
    return new Date(Date.now() + serverClockOffsetMs);
  }

  function todayString() {
    var now = serverNow();
    return [
      now.getFullYear(),
      String(now.getMonth() + 1).padStart(2, '0'),
      String(now.getDate()).padStart(2, '0')
    ].join('-');
  }

  // 每个画框现在挂的内容：用来找出这次是哪一幅变了
  function homeArtIndex(items) {
    var index = {};
    (items || []).forEach(function (item) {
      if (item && item.id != null) index[item.id] = item.art ? String(item.art.content || '') + '@' + String(item.art.changed_at || '') : '';
    });
    return index;
  }

  function homeArtDiff(before, after) {
    var changed = [];
    Object.keys(after).forEach(function (id) {
      if (before[id] !== undefined && before[id] !== after[id]) changed.push(id);
    });
    return changed;
  }

  function announceHomeChange() {
    var changed = state.homeArtChanged || [];
    state.homeArtChanged = [];
    var news = state.homeChangeNews;
    state.homeChangeNews = null;
    if (news && news.text) {
      // 改动记录里最新的一条：换画、换颜色、刷墙、挪家具都在这
      // 主人自己在面板里改的，点「应用」时已经提示过了
      if (news.by !== '主人') showToast('她刚改了家里：' + news.text);
      return;
    }
    if (!changed.length) return;
    var item = (state.homeItems || []).filter(function (entry) { return entry.id === changed[0]; })[0];
    if (!item) return;
    showToast(item.art
      ? (item.room || '家里') + '的画换成了「' + (item.art.title || item.name) + '」'
      : (item.room || '家里') + '的' + item.name + '换回了原样');
  }

  // 绘图服务画好了真实画面时再取一次，取到就重画场景
  function loadHomeArtPictures(persona) {
    var H = window.SimLifeHomeArt;
    if (!H) return;
    (state.homeItems || []).forEach(function (item) {
      if (!item || !item.art) return;
      H.ensureImage(item.id, item.art, function (id) {
        return fetch('/api/home_art?persona=' + encodeURIComponent(persona) + '&item_id=' + encodeURIComponent(id), { cache: 'no-store' })
          .then(function (response) { return response.json(); })
          .then(function (data) { return data && data.ok ? data.image : ''; });
      }, function () {
        renderState.home = ""; renderState.scene = "";
        render();
        renderItemDrawer();
      });
    });
  }

  function fetchHomeItems() {
    var persona = String((state.data && state.data.persona) || '');
    var sequence = ++homeItemsSequence;
    return fetch('/api/home_items?persona=' + encodeURIComponent(persona), { cache: 'no-store' })
      .then(function (response) { return response.json(); })
      .then(function (data) {
        // 换角色或有更新的请求后，旧响应不能覆盖当前角色的家具
        if (sequence !== homeItemsSequence) return;
        var before = homeArtIndex(state.homeItems);
        var lastChange = state.homeChanges && state.homeChanges[0] ? state.homeChanges[0].at : '';
        state.homeItems = Array.isArray(data.items) ? data.items : [];
        // 墙面、地板、地毯、窗帘的改动，3D 房间从这里读
        state.homeSurfaces = data.surfaces && typeof data.surfaces === 'object' ? data.surfaces : {};
        window.SimLifeHomeSurfaces = state.homeSurfaces;
        var hadChanges = Array.isArray(state.homeChanges);
        state.homeChanges = Array.isArray(data.changes) ? data.changes : [];
        var newest = state.homeChanges[0];
        state.homeChangeNews = hadChanges && newest && newest.at !== lastChange ? newest : null;
        state.homeArtChanged = homeArtDiff(before, homeArtIndex(state.homeItems));
        loadHomeArtPictures(persona);
        renderState.home = ""; renderState.scene = "";
        render();
        renderItemDrawer();
        updateItemCounts();
        if (state.pendingItem) {
          openItem(state.pendingItem);
          state.pendingItem = null;
        }
      })
      .catch(function () {
        if (sequence !== homeItemsSequence) return;
        state.homeItems = [];
        updateItemCounts();
      });
  }

