  function clockText() {
    var data = state.data;
    var pageParams = new URLSearchParams(window.location.search);
    if (pageParams.get('time') && data && data.now_time) return data.now_time;
    var now = serverNow();
    return [now.getHours(), now.getMinutes(), now.getSeconds()]
      .map(function (n) { return String(n).padStart(2, '0'); })
      .join(':');
  }

  function updateClock() {
    var clock = $('clock');
    if (clock) clock.textContent = clockText();
    var timelineNow = $('timeline-now');
    if (timelineNow) timelineNow.textContent = '现在 ' + clockText().slice(0, 5);
  }

  function render() {
    updateClock();
    window.__VL_CHARACTER_SRC = characterArtSrc();
    renderHeader();
    renderHome();
    renderScene();
    renderRoomDecor();
    renderNext();
    renderTimeline();
    renderScenePicker();
  }

  function renderRoomDecor() {
    // 已摆放物品现在直接画进房间 SVG，和家具一起受镜头、遮挡与点击处理。
    var old = document.querySelector('.room-decor');
    if (old) old.remove();
  }

  function describeCondition(data) {
    var n = data.needs || {};
    var health = (data.health || {}).status;
    var feeling = [];
    var sensations = [];
    if (n.sick || health === 'sick' || n.fever) sensations.push(n.illness_label || '身体不太舒服');
    else if (n.recovering || health === 'recovering') sensations.push('身体还在恢复');
    else if (n.health != null && n.health < 55) sensations.push('身体有点不舒服');
    if (data.now && data.now.state === 'sleep') {
      feeling.push('正在睡觉');
    } else {
      if (n.mood != null) feeling.push(n.mood < 55 ? '心情有些低落' : n.mood >= 75 ? '心情很好' : '心情平静');
      if (n.energy != null) feeling.push(n.energy < 50 ? '有点累了' : n.energy >= 75 ? '精神很好' : '精神还不错');
      if (n.hydration != null && n.hydration < 50) sensations.push(n.hydration < 35 ? '很渴' : '有点口渴');
      if (n.satiety != null && n.satiety < 50) sensations.push('肚子有点饿');
      if (n.hygiene != null && n.hygiene < 45) sensations.push('想洗个澡');
    }
    return feeling.concat(sensations).join('，');
  }

  function renderCompactStatus(data) {
    var brief = $('status-brief');
    if (!brief) return;
    var dot = $('status-dot');
    var kind = (data.now || {}).kind || 'home';
    var place = kind === 'outside' ? '外出' : kind === 'transit' ? '路上' : '在家';
    var condition = describeCondition(data);
    brief.textContent = [place, condition].filter(Boolean).join(' · ');
    brief.title = condition || '查看完整状态';
    if (dot) dot.className = 'status-dot ' + kind;
    if (!$('status-modal').classList.contains('hidden')) renderStatusModal();
  }

  function statusMetric(label, value) {
    return '<div class="status-metric"><small>' + escapeHtml(label) +
      '</small><b>' + escapeHtml(String(value)) + '</b></div>';
  }

  function renderStatusModal() {
    var body = $('status-modal-body');
    if (!body) return;
    var data = state.data || {};
    var now = data.now || null;
    var condition = describeCondition(data);
    var affection = data.affection || {};
    var userState = data.user_state || {};
    var html = '<div class="status-hero"><div><small>现在</small><b>' +
      escapeHtml(now ? (now.activity || '自由时间') : '今日还没有日程') +
      '</b><span>' + escapeHtml(now ? (now.location || '未知') : '等待生成') +
      '</span>' + (condition ? '<span class="status-feeling">' + escapeHtml(condition) + '</span>' : '') +
      '</div><div class="status-hero-side">' +
      (userState.sleeping ? '<span class="status-sleep">主人在睡</span>' : '') +
      '<span>' + escapeHtml(now ? ({ blocked: '暂时别打扰', low: '回消息会慢些', normal: '可以聊几句', high: '现在有空' }[now.availability] || '') : '') +
      '</span></div></div>';
    var weather = data.weather || {};
    var outfit = data.outfit || {};
    var weatherText = weather.condition
      ? weather.condition +
        (weather.temperature_low != null && weather.temperature_high != null
          ? ' ' + weather.temperature_low + '~' + weather.temperature_high + '°C'
          : '')
      : '--';
    html += '<div class="status-context">' + [
      ['天气', weatherText],
      ['今日主题', data.theme || data.mood || '--'],
      ['穿搭', outfit.summary || outfit.style || '--'],
      ['计划', data.plan_date || '未生成']
    ].map(function (row) {
      return statusMetric(row[0], row[1]);
    }).join('') + '</div>';
    var timelineItems = data.timeline || [];
    if (timelineItems.length) {
      var next = timelineItems.find(function (item) {
        return data.now && item.start === data.now.end;
      });
      html += '<div class="status-plan-summary clickable" data-status-plan="1" role="button" tabindex="0">' +
        '<small>今日日程</small><b>' + (next
          ? '接下来 · ' + escapeHtml(next.start + ' ' + next.activity)
          : '查看完整日程') + '</b></div>';
    }
    var outfitItems = outfit.items || [];
    if (outfitItems.length) {
      var outfitLabels = {
        hairstyle: '发型', headwear: '帽子与发饰', underwear: '内衣与打底',
        underpants: '内裤', top: '上装', bottom: '下装',
        dress: '连衣身着装', legwear: '袜子与腿部穿搭', outerwear: '外套',
        shoes: '鞋履', accessory: '配饰', bag: '包具',
        makeup: '妆容', fragrance: '香氛', other: '其他'
      };
      html += '<div class="status-outfit clickable" data-status-outfit="1" ' +
        'role="button" tabindex="0" title="查看穿搭详情">' +
        '<small>今日穿搭</small><div>' +
        outfitItems.map(function (entry) {
          return '<span title="' + escapeHtml(entry.details || '') + '">' +
            escapeHtml(outfitLabels[entry.category] || entry.category) +
            ' · ' + escapeHtml(entry.name) + '</span>';
        }).join('') + '</div></div>';
    }
    var travelInfo = data.travel;
    if (travelInfo && travelInfo.city) {
      var daysUntil = Number(travelInfo.days_until || 0);
      var travelPhase = String(travelInfo.phase || '');
      var duringTrip = ['depart', 'away', 'return'].indexOf(travelPhase) >= 0;
      var travelText = duringTrip
        ? (travelPhase === 'return' ? '今天返程' : '旅行中')
        : travelPhase === 'afterglow' ? '旅行余韵'
          : daysUntil > 0 ? '还有 ' + daysUntil + ' 天出发'
            : daysUntil === 0 ? '今天出发' : '旅行中';
      html += '<div class="status-travel clickable" data-status-travel="1" ' +
        'role="button" tabindex="0" title="查看旅行计划">' +
        '<small>' + (duringTrip || travelPhase === 'afterglow'
          ? '正在旅行' : '下一次旅行') + '</small><b>' +
        escapeHtml(travelInfo.city) + '</b><span>' +
        escapeHtml(travelInfo.depart || '') + ' → ' +
        escapeHtml(travelInfo.back || '') + ' · ' +
        escapeHtml(travelText) + ' · ' +
        escapeHtml(travelInfo.transport || '') + '</span></div>';
    }
    var holidayInfo = data.holidays || {};
    var todayHolidays = holidayInfo.today || [];
    var upcomingHolidays = holidayInfo.upcoming || [];
    if (todayHolidays.length || upcomingHolidays.length) {
      var holidayParts = todayHolidays.map(function (item) {
        return '今天 · ' + String(item.name || '');
      });
      var holidayBase = new Date(
        String(data.plan_date || '') + 'T00:00:00'
      ).getTime();
      upcomingHolidays.slice(0, 3).forEach(function (item) {
        var target = new Date(
          String(item.date || '') + 'T00:00:00'
        ).getTime();
        var days = isFinite(target) && isFinite(holidayBase)
          ? Math.round((target - holidayBase) / 86400000) : NaN;
        holidayParts.push(
          (isFinite(days) && days > 0 ? days + ' 天后 · ' : '') +
          String(item.name || '')
        );
      });
      html += '<div class="status-holiday"><small>节日提醒</small><div>' +
        holidayParts.map(function (text) {
          return '<span>' + escapeHtml(text) + '</span>';
        }).join('') + '</div></div>';
    }
    var statusTodayReading = periodBookReadingLabel(1);
    var statusReadingStreak = bookReadingStreak();
    var statusReadingGoal = Math.max(1, Number(state.readingGoal) || 30);
    var statusReadingGoalPercent = Math.min(100, Math.round(
      periodBookReadingSeconds(1) / (statusReadingGoal * 60) * 100
    ));
    if (statusTodayReading || statusReadingStreak > 1) {
      var statusReadingMeta = [];
      if (statusReadingStreak > 1) {
        statusReadingMeta.push('连续 ' + statusReadingStreak + ' 天');
      }
      statusReadingMeta.push(statusTodayReading
        ? '目标 ' + statusReadingGoalPercent + '%'
        : '目标 ' + statusReadingGoal + ' 分钟');
      html += '<div class="status-reading clickable" data-status-reading="1" ' +
        'role="button" tabindex="0" title="打开书架"><small>阅读</small><b>' +
        (statusTodayReading
          ? '今日 ' + escapeHtml(statusTodayReading)
          : '今天还没读') + '</b>' +
        '<span class="status-reading-streak">' +
        escapeHtml(statusReadingMeta.join(' · ')) + '</span></div>';
    }
    var healthInfo = data.health || {};
    var healthParts = [];
    var healthStatus = String(healthInfo.status || '');
    if (healthStatus === 'sick') {
      healthParts.push('生病中 · 第 ' +
        Math.max(1, Number(healthInfo.sick_days || 1)) + ' 天');
      if (Number(healthInfo.recovery_required_days || 0) > 0) {
        healthParts.push('需要恢复 ' +
          Number(healthInfo.recovery_required_days) + ' 天');
      }
    } else if (healthStatus === 'recovering') {
      healthParts.push('恢复中' +
        (Number(healthInfo.recovery_required_days || 0) > 0
          ? ' · 还需 ' + Number(healthInfo.recovery_required_days) + ' 天'
          : ''));
    }
    if (healthParts.length) {
      html += '<div class="status-health clickable" data-status-health="1" ' +
        'role="button" tabindex="0" title="查看健康记录">' +
        '<small>健康记录</small><div>' +
        healthParts.map(function (text) {
          return '<span>' + escapeHtml(text) + '</span>';
        }).join('') + '</div></div>';
    }
    var worldEvent = data.world_event || {};
    if (worldEvent.title || worldEvent.summary) {
      html += '<div class="status-world clickable" data-status-world="1" ' +
        'role="button" tabindex="0" title="打开记忆">' +
        '<small>今天的小世界</small><b>' +
        escapeHtml(worldEvent.title || '今日小事') + '</b><p>' +
        escapeHtml(worldEvent.summary || '') + '</p></div>';
    }
    html += '<div class="status-relations">' + [
      ['关系', affection.level || '陌生'],
      ['认识', (affection.days_known == null ? '--' : affection.days_known + ' 天')],
      ['称呼', affection.nickname || '主人']
    ].map(function (row) {
      return statusMetric(row[0], row[1]);
    }).join('') + '</div>';
    html += '<div class="status-quick">' + [
      ['shop-toggle', '🛍️ 商店'],
      ['garage-toggle', '🚗 车库'],
      ['cook-open', '🍳 做饭'],
      ['trips-open', '✈️ 旅行'],
      ['affection-pill', '💗 关系'],
      ['health-open', '❤️ 健康'],
      ['weekly-toggle', '📊 周报']
    ].map(function (item) {
      return '<button type="button" data-status-target="' + item[0] + '">' +
        item[1] + '</button>';
    }).join('') + '<button type="button" data-status-activity>🌱 动态</button></div>';
    var statusActivityContent = state.statusActivityHtml ||
      (state.statusActivityLoaded
        ? ''
        : '<p class="inventory-empty">最近动态加载中...</p>');
    html += '<div class="status-activity" id="status-activity">' +
      statusActivityContent + '</div>';
    var previousScroll = body.scrollTop;
    body.innerHTML = html;
    if (previousScroll) body.scrollTop = previousScroll;
    if (state.statusActivityLoaded &&
        Date.now() - Number(state.statusActivityAt || 0) > 30000) {
      loadStatusActivity();
    }
  }

  function loadStatusActivity() {
    if (state.statusActivityLoading) return;
    state.statusActivityLoading = true;
    var box = $('status-activity');
    if (!box) {
      state.statusActivityLoading = false;
      return;
    }
    fetch('/api/recent_activity?persona=' + encodeURIComponent(
      (state.data && state.data.persona) || ''
    ), { cache: 'no-store' })
      .then(function (response) { return response.json(); })
      .then(function (data) {
        var events = (data && data.events) || [];
        var content = '';
        if (events.length) {
          content = '<div class="status-activity-head">' +
            '<small>最近动态</small>' +
            '<button type="button" class="mini-btn" ' +
            'data-status-activity-refresh="1">刷新</button>' +
            '<button type="button" class="mini-btn" ' +
            'data-status-activity="1">查看全部</button></div>' +
            events.slice(0, 3).map(function (event) {
              return '<div class="activity-row clickable" ' +
                'data-status-activity-kind="' + escapeHtml(event.kind || '') + '" ' +
                'role="button" tabindex="0"><span class="activity-icon">' +
                escapeHtml(event.icon || '·') + '</span>' +
                '<div class="activity-copy"><b>' +
                escapeHtml(event.title || '一件小事') + '</b><small>' +
                escapeHtml(event.detail || '') + '</small></div><em>' +
                escapeHtml(activityTimeText(event.at)) + '</em></div>';
            }).join('');
        }
        state.statusActivityHtml = content;
        state.statusActivityLoaded = true;
        state.statusActivityAt = Date.now();
        state.statusActivityLoading = false;
        box.innerHTML = content;
      })
      .catch(function () {
        state.statusActivityHtml = '';
        state.statusActivityLoaded = true;
        state.statusActivityAt = Date.now();
        state.statusActivityLoading = false;
        box.innerHTML = '';
      });
  }

  function openStatus() {
    state.statusActivityHtml = '';
    state.statusActivityLoaded = false;
    state.statusActivityAt = 0;
    state.statusActivityLoading = false;
    $('status-modal').classList.remove('hidden');
    renderStatusModal();
    loadStatusActivity();
  }

  function closeStatus() {
    $('status-modal').classList.add('hidden');
  }

  function openFunctionMenu() {
    $('function-menu').classList.remove('hidden');
    $('function-menu').scrollTop = 0;
  }

  function closeFunctionMenu() {
    $('function-menu').classList.add('hidden');
  }

  function openIntegrations() {
    closeFunctionMenu();
    $('integration-modal').classList.remove('hidden');
    loadIntegrations();
  }

  function closeIntegrations() {
    $('integration-modal').classList.add('hidden');
  }

  function integrationConfigText(summary) {
    if (!summary || typeof summary !== 'object') return '';
    var parts = [];
    Object.keys(summary).forEach(function (key) {
      var value = summary[key];
      if (value === null || value === undefined || value === '') return;
      if (typeof value === 'object') {
        try { value = JSON.stringify(value); } catch (error) { value = ''; }
      }
      if (value === '') return;
      parts.push(key + '=' + String(value));
    });
    return parts.slice(0, 5).join(' · ');
  }

  function renderIntegrations(data) {
    var list = $('integration-list');
    if (!list) return;
    var items = data && Array.isArray(data.items) ? data.items : [];
    var counts = (data && data.counts) || {};
    $('integration-sub').textContent = items.length
      ? ('共 ' + (counts.total || items.length) + ' 个插件 · 运行中 ' +
         (counts.active || 0) + ' · 未启用 ' + (counts.inactive || 0))
      : '没有发现已安装插件';
    if (!items.length) {
      list.innerHTML = '<div class="integration-empty">没有发现可整合的插件。</div>';
      return;
    }
    list.innerHTML = items.map(function (item) {
      var active = Boolean(item.activated);
      var title = item.title || item.display_name || item.name || '未命名插件';
      var name = item.name || '';
      var version = item.version ? ('v' + String(item.version).replace(/^v/i, '')) : '';
      var tags = Array.isArray(item.capabilities) ? item.capabilities : [];
      var configText = integrationConfigText(item.config_summary);
      return '<article class="integration-card' + (active ? '' : ' inactive') + '">' +
        '<div class="integration-card-head">' +
          '<span class="integration-emoji">' + escapeHtml(item.emoji || '🧩') + '</span>' +
          '<b class="integration-title">' + escapeHtml(title) + '</b>' +
          (version ? '<span class="integration-version">' + escapeHtml(version) + '</span>' : '') +
          '<span class="integration-badge' + (active ? '' : ' off') + '">' +
            (active ? '运行中' : '未启用') + '</span>' +
        '</div>' +
        '<p class="integration-desc">' + escapeHtml(item.desc || '') + '</p>' +
        (tags.length
          ? '<div class="integration-tags">' + tags.map(function (tag) {
              return '<span class="integration-tag">' + escapeHtml(tag) + '</span>';
            }).join('') + '</div>'
          : '') +
        '<p class="integration-note">' + escapeHtml(item.note || '') + '</p>' +
        (configText
          ? '<div class="integration-config">' + escapeHtml(configText) + '</div>'
          : '') +
      '</article>';
    }).join('');
  }

  function loadIntegrations() {
    var list = $('integration-list');
    if (list) list.innerHTML = '<div class="integration-empty">正在读取插件状态…</div>';
    fetch('/api/integrations', { cache: 'no-store' })
      .then(function (response) { return response.json(); })
      .then(function (data) {
        if (!data || !data.ok) throw new Error((data && data.error) || '读取失败');
        renderIntegrations(data);
      })
      .catch(function (error) {
        $('integration-sub').textContent = '读取失败';
        if (list) {
          list.innerHTML = '<div class="integration-empty">' +
            escapeHtml(error && error.message ? error.message : '读取失败') +
            '</div>';
        }
      });
  }

  function renderHeader() {
    var data = state.data || {};
    var now = data.now || null;
    var avatarImage = $('avatar');
    var appearance = data.appearance || {};
    if (avatarImage && appearance.avatar_src) {
      avatarImage.src = appearance.avatar_src;
      avatarImage.onerror = function () {
        avatarImage.onerror = null;
        avatarImage.src = 'assets/character_daily.png';
      };
    }
    var markerImage = document.querySelector('#character-marker img');
    if (markerImage && (appearance.avatar_src || appearance.src)) {
      markerImage.src = appearance.avatar_src || appearance.src;
      markerImage.onerror = function () {
        markerImage.onerror = null;
        markerImage.src = 'assets/character_daily.png';
      };
    }
    var persona = data.persona || '未连接';
    $('persona').textContent = persona;
    $('marker-name').textContent = persona;
    var weather = data.weather || {};
    var weatherText = weather.condition
      ? ' · ' + weather.condition +
        (weather.temperature_low != null && weather.temperature_high != null
          ? ' ' + weather.temperature_low + '~' + weather.temperature_high + '°C'
          : '')
      : '';
    $('meta').textContent = data.plan_date
      ? data.plan_date + ' · ' + (data.theme || '未生成') + ' · ' + (data.mood || '未知') + weatherText
      : '等待模拟人生_世界数据';
    $('clock').textContent = clockText();
    if (now) {
      $('now-line').textContent = (now.activity || '暂无活动') + '  ·  ' + (now.location || '未知');
    } else {
      $('now-line').textContent = state.error ? '等待数据服务...' : '今日还没有日程';
    }
    var planBadge = $('plan-badge');
    if (data.plan_date && data.is_today === false) {
      planBadge.textContent = '显示 ' + data.plan_date + ' 的计划';
      planBadge.classList.remove('hidden');
    } else {
      planBadge.classList.add('hidden');
    }
    var kindPill = $('kind-pill');
    var kind = now ? now.kind : 'home';
    kindPill.className = 'pill ' + (kind === 'outside' ? 'blue' : kind === 'transit' ? 'amber' : 'green');
    kindPill.textContent = kind === 'outside' ? '外出中' : kind === 'transit' ? '在路上' : '在家';
    var avail = now ? now.availability : 'normal';
    var availPill = $('avail-pill');
    availPill.className = 'pill ' + pillClassForAvailability(avail);
    availPill.textContent = '可打扰度 · ' + (AVAIL_LABEL[avail] || avail);
    var userState = data.user_state || {};
    state.userSleeping = Boolean(userState.sleeping);
    var sleepPill = $('sleep-pill');
    if (sleepPill) {
      sleepPill.classList.toggle('hidden', !state.userSleeping);
      if (state.userSleeping) {
        sleepPill.textContent = '主人在睡' + (userState.place ? ' · ' + userState.place : '');
      }
    }
    var moneyPill = $('money-pill');
    if (moneyPill) {
      var wallet = data.money || {};
      var walletBalance = Number(wallet.balance);
      if (!isNaN(walletBalance)) {
        var walletText = Number.isInteger(walletBalance)
          ? String(walletBalance)
          : walletBalance.toFixed(2);
        moneyPill.textContent = '💰 ' + walletText + ' 元';
      }
      moneyPill.classList.toggle('hidden', isNaN(walletBalance));
    }
    var affectionPill = $('affection-pill');
    if (affectionPill) {
      var affection = data.affection || {};
      var score = Number(affection.score);
      if (!isNaN(score)) {
        affectionPill.textContent = '💗 ' + (affection.level || '') + ' ' + score;
        affectionPill.title = '好感度 ' + score + ' / 1000';
      }
      affectionPill.classList.toggle('hidden', isNaN(score));
    }
    if ($('interact-action') && state.selectedItem) {
      $('interact-action').textContent = interactLabelFor(state.selectedItem);
      renderItemAway();  // 弹窗开着时她出门或回家了，提示和按钮跟着变
    }
    var cycle = $('persona-cycle');
    if (data.personas && data.personas.length > 1) {
      cycle.classList.remove('hidden');
    } else {
      cycle.classList.add('hidden');
    }
    renderCompactStatus(data);
  }

