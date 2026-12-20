  // ---- First-use wizard: intensity preset, subscribed chats, a test message ----

  function openSetup() {
    $('setup-modal').classList.remove('hidden');
    renderSetup();
  }

  function closeSetup() {
    $('setup-modal').classList.add('hidden');
  }

  function postJson(url, body) {
    return fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body || {})
    }).then(function (response) { return response.json(); });
  }

  function renderSetup() {
    var body = $('setup-body');
    body.innerHTML = '<p class="inventory-empty">正在读取设置...</p>';
    fetch('/api/setup', { cache: 'no-store' })
      .then(function (response) { return response.json(); })
      .then(function (data) {
        if (!data.ok) throw new Error(data.error || '读取失败');
        var html = '<section class="setup-step"><h4>1. 她该多“黏”你？</h4><div class="setup-presets">';
        (data.presets || []).forEach(function (preset) {
          var active = preset.name === data.preset;
          html += '<button type="button" class="setup-preset' + (active ? ' active' : '') +
            '" data-preset="' + escapeHtml(preset.name) + '"><b>' + escapeHtml(preset.name) +
            (active ? ' · 当前' : '') + '</b><small>' + escapeHtml(preset.description) + '</small></button>';
        });
        html += '</div>' + (data.preset ? '' : '<p class="setup-hint">现在的设置是手动调过的，选一档会覆盖频率、晚点回复和状态附带这几项。</p>') +
          '</section>';
        html += '<section class="setup-step"><h4>2. 在哪里找你？</h4>';
        if (!(data.sessions || []).length) {
          html += '<p class="setup-hint">还没有订阅的聊天。在要她主动找你的私聊（或群）里发送 <code>/模拟人生 订阅会话</code>，然后点“刷新”。</p>' +
            '<button type="button" class="mini-btn" data-setup-refresh>刷新</button>';
        } else {
          html += '<div class="setup-sessions">' + data.sessions.map(function (session) {
            return '<div class="setup-session"><span>' + escapeHtml(session.kind) + '</span><code>' +
              escapeHtml(session.umo) + '</code><button type="button" class="mini-btn" data-setup-test="' +
              escapeHtml(session.umo) + '">3. 试发一条</button></div>';
          }).join('') + '</div>';
        }
        html += '</section><div class="setup-footer"><button type="button" class="mini-btn primary" data-setup-done>' +
          (data.onboarded ? '关闭' : '完成，以后不再自动弹出') + '</button></div>';
        body.innerHTML = html;
        body.querySelectorAll('[data-preset]').forEach(function (button) {
          button.addEventListener('click', function () {
            postJson('/api/setup/preset', { name: button.dataset.preset }).then(function (result) {
              showToast(result.ok ? '已切换到「' + button.dataset.preset + '」' : (result.error || '切换失败'));
              renderSetup();
            });
          });
        });
        var refresh = body.querySelector('[data-setup-refresh]');
        if (refresh) refresh.addEventListener('click', renderSetup);
        body.querySelectorAll('[data-setup-test]').forEach(function (button) {
          button.addEventListener('click', function () {
            button.disabled = true;
            button.textContent = '发送中...';
            postJson('/api/setup/test', { umo: button.dataset.setupTest }).then(function (result) {
              showToast(result.ok ? '已经发出去了，去聊天里看看' : (result.error || '没发出去'));
              button.disabled = false;
              button.textContent = '3. 再试一次';
            });
          });
        });
        body.querySelector('[data-setup-done]').addEventListener('click', function () {
          postJson('/api/setup/done', {}).finally(closeSetup);
        });
      })
      .catch(function (error) {
        body.innerHTML = '<p class="inventory-empty">' + escapeHtml(error && error.message ? error.message : '读取失败') + '</p>';
      });
  }

  // Pops up once on a fresh install; afterwards it lives in the 功能 menu.
  function maybeOpenSetup() {
    fetch('/api/setup', { cache: 'no-store' })
      .then(function (response) { return response.json(); })
      .then(function (data) {
        if (data.ok && !data.onboarded && !new URLSearchParams(window.location.search).get('time')) openSetup();
      })
      .catch(function () {});
  }
