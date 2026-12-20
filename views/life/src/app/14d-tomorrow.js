  // ---- 日程控制台: a day's weather and what that day must contain — tomorrow before it is planned,
  //      today by planning the rest of it again ----

  var tomorrowData = null;
  var tomorrowDay = 'tomorrow';
  var tomorrowBusy = false;
  var tomorrowResult = null;
  var CUSTOM_WEATHER = '__custom__';

  function openTomorrow() {
    $('tomorrow-modal').classList.remove('hidden');
    loadTomorrow();
  }

  function closeTomorrow() {
    $('tomorrow-modal').classList.add('hidden');
  }

  function loadTomorrow() {
    $('tomorrow-body').innerHTML = '<p class="inventory-empty">正在读取这一天的设定...</p>';
    fetch('/api/tomorrow?day=' + tomorrowDay, { cache: 'no-store' })
      .then(function (response) { return response.json(); })
      .then(function (data) {
        if (!data.ok) throw new Error(data.error || '读取失败');
        renderTomorrow(data);
      })
      .catch(function (error) {
        $('tomorrow-body').innerHTML = '<p class="inventory-empty">' +
          escapeHtml(error && error.message ? error.message : '读取失败') + '</p>';
      });
  }

  function tomorrowPreset(name) {
    return ((tomorrowData && tomorrowData.presets) || []).filter(function (item) { return item.condition === name; })[0] || null;
  }

  function renderTomorrow(data) {
    tomorrowData = data;
    var weather = data.weather || {};
    var today = data.day === 'today';
    var locked = !!data.locked || tomorrowBusy;
    var off = locked ? ' disabled' : '';
    var known = !!tomorrowPreset(weather.condition);
    var day = String(data.date || '').slice(5).replace('-', ' 月 ') + ' 日 ' + (data.weekday || '');
    $('tomorrow-day').textContent = day + (today ? ' · 天气马上生效，行程要重排今天才排进去' : ' · 她排这一天的日程时照这里来');

    var html = '<div class="tomorrow-days" role="tablist">' +
      '<button type="button" role="tab" class="mini-btn' + (today ? ' active' : '') + '" data-tomorrow-day="today" aria-selected="' + today + '">今天</button>' +
      '<button type="button" role="tab" class="mini-btn' + (today ? '' : ' active') + '" data-tomorrow-day="tomorrow" aria-selected="' + !today + '">明天</button></div>';
    if (data.locked) {
      html += '<p class="tomorrow-locked">这一天的日程已经排好了，现在改天气和行程来不及用上。等过了零点，在「今天」里改。</p>';
    }

    html += '<section class="setup-step"><h4>天气</h4>' +
      '<p class="tomorrow-now"><b>' + escapeHtml(weather.label || '') + '</b><span class="tomorrow-tag' +
      (weather.set_by_hand ? ' by-hand">你设定的' : '">模拟天气') + '</span>' +
      (weather.description ? '<small>' + escapeHtml(weather.description) + '</small>' : '') + '</p>' +
      '<div class="tomorrow-form">' +
      '<label>天气<select id="tomorrow-condition"' + off + '>' +
      (data.presets || []).map(function (item) {
        return '<option value="' + escapeHtml(item.condition) + '"' + (item.condition === weather.condition ? ' selected' : '') + '>' +
          escapeHtml(item.condition) + '</option>';
      }).join('') +
      '<option value="' + CUSTOM_WEATHER + '"' + (known ? '' : ' selected') + '>自己写…</option></select></label>' +
      '<label class="tomorrow-custom' + (known ? ' hidden' : '') + '">名称<input type="text" id="tomorrow-condition-custom" maxlength="' +
      ((data.limits || {}).condition || 8) + '" placeholder="例如 大雪" value="' + (known ? '' : escapeHtml(weather.condition || '')) + '"' + off + '></label>' +
      '<label>最低<input type="number" id="tomorrow-low" min="-30" max="45" step="1" value="' + escapeHtml(weather.temperature_low) + '"' + off + '></label>' +
      '<label>最高<input type="number" id="tomorrow-high" min="-30" max="45" step="1" value="' + escapeHtml(weather.temperature_high) + '"' + off + '></label>' +
      '<label class="tomorrow-wide">说明<input type="text" id="tomorrow-description" maxlength="160" placeholder="可以不填" value="' +
      escapeHtml(weather.description || '') + '"' + off + '></label>' +
      '</div>' +
      '<div class="reminder-actions"><button type="button" class="mini-btn" id="tomorrow-weather-save"' + off + '>设定这天的天气</button>' +
      (weather.set_by_hand ? '<button type="button" class="mini-btn" id="tomorrow-weather-clear"' + off + '>改回模拟天气（' +
        escapeHtml((data.simulated || {}).label || '') + '）</button>' : '') + '</div>' +
      '<small class="tomorrow-hint">' + (today
        ? '设定后她今天说起天气就按这个来；已经排好的活动不会自己变，想让安排也跟着天气改，在下面重排今天。'
        : '排日程、穿搭和「明天要下雨」这类提醒都会按这里的天气来。雨、雪、大风、寒冷的日子她会少出门。') + '</small>' +
      '</section>';

    var entries = data.entries || [];
    html += '<section class="setup-step"><h4>必须安排的行程</h4>';
    if (entries.length) {
      html += '<div class="tomorrow-entries">' + entries.map(function (entry) {
        return '<div class="tomorrow-entry' + (entry.must ? '' : ' wish') + '">' +
          '<time>' + (entry.start ? escapeHtml(entry.start + '–' + entry.end) : (entry.must ? '时间不限' : '预留要求')) + '</time>' +
          '<span>' + escapeHtml(entry.text || '') + (entry.days > 1 ? '<small>（连着 ' + entry.days + ' 天的要求，删掉就都没了）</small>' : '') + '</span>' +
          '<button type="button" class="mini-btn" data-tomorrow-remove="' + escapeHtml(entry.id) + '" title="删掉这一条"' + off + '>×</button></div>';
      }).join('') + '</div>';
    } else {
      html += '<p class="inventory-empty">' + (today ? '还没有。加上之后点「重排今天」，才会排进今天的日程。' : '还没有。加上的每一条，她那天的日程里都会有单独的一段。') + '</p>';
    }
    html += '<div class="tomorrow-form">' +
      '<label>从<input type="time" id="tomorrow-start"' + off + '></label>' +
      '<label>到<input type="time" id="tomorrow-end"' + off + '></label>' +
      '<label class="tomorrow-wide">做什么<input type="text" id="tomorrow-text" maxlength="' + ((data.limits || {}).text || 120) +
      '" placeholder="例如 去书店买手账"' + off + '></label></div>' +
      '<div class="reminder-actions"><button type="button" class="mini-btn" id="tomorrow-add"' + off + '>加上这一条</button></div>' +
      '<small class="tomorrow-hint">时间可以不填，由她自己找时段。排日程时会核对每一条都排进去了，没排进去就让模型重排；' +
      '最后一次仍缺的话照常采用日程，并在日志里记一笔。</small></section>';

    if (today && data.can_drive) {
      html += '<section class="setup-step"><h4>开车出门</h4><div class="tomorrow-form">' +
        '<label>去哪儿<select id="tomorrow-drive-to"' + off + '>' + (data.destinations || []).map(function (name) {
          return '<option value="' + escapeHtml(name) + '">' + escapeHtml(name) + '</option>';
        }).join('') + '</select></label>' +
        '<label>谁开车<select id="tomorrow-drive-who"' + off + '><option value="master">我载她去</option><option value="self">她自己开</option></select></label>' +
        '<label>几点出发<input type="time" id="tomorrow-drive-start"' + off + '></label>' +
        '<label>待多久<select id="tomorrow-drive-stay"' + off + '>' + (data.stays || [120]).map(function (minutes) {
          return '<option value="' + minutes + '"' + (minutes === 120 ? ' selected' : '') + '>' + (minutes / 60) + ' 小时</option>';
        }).join('') + '</select></label></div>' +
        '<div class="reminder-actions"><button type="button" class="mini-btn tomorrow-go" id="tomorrow-drive"' + off + '>排进今天的日程</button></div>' +
        '<small class="tomorrow-hint">和车库里选目的地、选谁开车是同一件事，只是定在今天稍后的时间。直接写进日程，不经过模型：' +
        '去程和回程各半小时，这段时间原来的安排会被顶掉。</small></section>';
    }

    if (today) {
      html += '<section class="setup-step"><h4>重排今天</h4>' +
        '<div class="reminder-actions"><button type="button" class="mini-btn tomorrow-go" id="tomorrow-rewrite"' +
        (data.can_rewrite && !tomorrowBusy ? '' : ' disabled') + '>' + (tomorrowBusy ? '正在重排，大约要一分钟…' : '按上面的天气和行程重排今天') + '</button></div>' +
        '<small class="tomorrow-hint">' + (data.can_rewrite
          ? '会调用一次排日程的模型：已经过去的时段照原样保留，从现在往后重新安排，穿搭不变。'
          : '这里排不了日程，在聊天里发「/日程 重写」。') + '</small>';
      if (tomorrowResult && tomorrowDay === 'today') {
        if ((tomorrowResult.left_out || []).length) {
          html += '<p class="tomorrow-locked">这几条这次没排进去：' + tomorrowResult.left_out.map(escapeHtml).join('；') + '。可以再重排一次。</p>';
        }
        html += '<div class="tomorrow-timeline">' + (tomorrowResult.timeline || []).map(function (item) {
          return '<div><time>' + escapeHtml(item.start + '–' + item.end) + '</time><span>' + escapeHtml(item.activity || '') +
            (item.location ? '<small>' + escapeHtml(item.location) + '</small>' : '') + '</span></div>';
        }).join('') + '</div>';
      }
      html += '</section>';
    }

    $('tomorrow-body').innerHTML = html;
  }

  function tomorrowPost(endpoint, payload, done) {
    payload.day = tomorrowDay;
    fetch('/api/tomorrow/' + endpoint, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    })
      .then(function (response) { return response.json(); })
      .then(function (data) {
        if (!data.ok) throw new Error(data.error || '没保存上');
        if (data.timeline) tomorrowResult = data;
        renderTomorrow(data);
        showToast(done);
        if (data.timeline && typeof fetchState === 'function') fetchState();
      })
      .catch(function (error) {
        showToast(error && error.message ? error.message : '没保存上');
      });
  }

  function tomorrowConditionChanged() {
    var value = $('tomorrow-condition').value;
    var custom = value === CUSTOM_WEATHER;
    var label = $('tomorrow-condition-custom').closest('label');
    label.classList.toggle('hidden', !custom);
    if (custom) {
      $('tomorrow-condition-custom').focus();
      return;
    }
    var preset = tomorrowPreset(value);
    if (!preset) return;
    // each kind of weather comes with the temperatures it usually has that day
    $('tomorrow-low').value = preset.temperature_low;
    $('tomorrow-high').value = preset.temperature_high;
    $('tomorrow-description').value = preset.description || '';
  }

  function saveTomorrowWeather() {
    var chosen = $('tomorrow-condition').value;
    var condition = chosen === CUSTOM_WEATHER ? $('tomorrow-condition-custom').value.trim() : chosen;
    if (!condition) {
      showToast('写一下是什么天气');
      return;
    }
    var low = parseInt($('tomorrow-low').value, 10);
    var high = parseInt($('tomorrow-high').value, 10);
    if (isNaN(low) || isNaN(high)) {
      showToast('气温要填整数');
      return;
    }
    tomorrowPost('weather', {
      condition: condition,
      temperature_low: low,
      temperature_high: high,
      description: $('tomorrow-description').value.trim()
    }, '天气设好了');
  }

  function addTomorrowEntry() {
    var text = $('tomorrow-text').value.trim();
    if (!text) {
      showToast('写一下要安排什么');
      $('tomorrow-text').focus();
      return;
    }
    tomorrowPost('must/add', { text: text, start: $('tomorrow-start').value, end: $('tomorrow-end').value }, '加上了');
  }

  function driveToday() {
    var start = $('tomorrow-drive-start').value;
    if (!start) {
      showToast('选一下几点出发');
      $('tomorrow-drive-start').focus();
      return;
    }
    tomorrowPost('drive', {
      destination: $('tomorrow-drive-to').value,
      driver: $('tomorrow-drive-who').value,
      start: start,
      stay: parseInt($('tomorrow-drive-stay').value, 10)
    }, '排进今天的日程了');
  }

  function rewriteToday() {
    if (tomorrowBusy) return;
    tomorrowBusy = true;
    tomorrowResult = null;
    if (tomorrowData) renderTomorrow(tomorrowData);
    fetch('/api/tomorrow/rewrite', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ day: 'today' })
    })
      .then(function (response) { return response.json(); })
      .then(function (data) {
        tomorrowBusy = false;
        if (!data.ok) throw new Error(data.error || '没排成');
        tomorrowResult = data;
        if (tomorrowDay === 'today') renderTomorrow(data);
        showToast('今天的日程重排好了');
        if (typeof fetchState === 'function') fetchState();
      })
      .catch(function (error) {
        tomorrowBusy = false;
        if (tomorrowData && tomorrowDay === 'today') renderTomorrow(tomorrowData);
        showToast(error && error.message ? error.message : '没排成');
      });
  }

  function bindTomorrow() {
    $('tomorrow-toggle').addEventListener('click', openTomorrow);
    $('tomorrow-close').addEventListener('click', closeTomorrow);
    $('tomorrow-body').addEventListener('change', function (event) {
      if (event.target.id === 'tomorrow-condition') tomorrowConditionChanged();
    });
    $('tomorrow-body').addEventListener('keydown', function (event) {
      if (event.key === 'Enter' && event.target.id === 'tomorrow-text') addTomorrowEntry();
    });
    $('tomorrow-body').addEventListener('click', function (event) {
      var tab = event.target.closest('[data-tomorrow-day]');
      if (tab) {
        if (tab.getAttribute('data-tomorrow-day') !== tomorrowDay) {
          tomorrowDay = tab.getAttribute('data-tomorrow-day');
          loadTomorrow();
        }
        return;
      }
      var remove = event.target.closest('[data-tomorrow-remove]');
      if (remove) {
        tomorrowPost('must/remove', { id: remove.getAttribute('data-tomorrow-remove') }, '删掉了');
        return;
      }
      var button = event.target.closest('button');
      if (!button) return;
      if (button.id === 'tomorrow-weather-save') saveTomorrowWeather();
      if (button.id === 'tomorrow-weather-clear') tomorrowPost('weather', { clear: true }, '改回模拟天气了');
      if (button.id === 'tomorrow-add') addTomorrowEntry();
      if (button.id === 'tomorrow-rewrite') rewriteToday();
      if (button.id === 'tomorrow-drive') driveToday();
    });
  }
