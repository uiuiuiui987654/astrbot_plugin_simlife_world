  // ---- Companion features: what she notices, remembers and does on her own ----

  function openCompanion() {
    $('companion-modal').classList.remove('hidden');
    renderCompanion();
  }

  function closeCompanion() {
    $('companion-modal').classList.add('hidden');
  }

  function renderCompanion() {
    var body = $('companion-body');
    body.innerHTML = '<p class="inventory-empty">正在读取设置...</p>';
    fetch('/api/companion', { cache: 'no-store' })
      .then(function (response) { return response.json(); })
      .then(function (data) {
        if (!data.ok) throw new Error(data.error || '读取失败');
        var html = '';
        (data.groups || []).forEach(function (group) {
          html += '<section class="setup-step"><h4>' + escapeHtml(group.title) + '</h4>';
          group.items.forEach(function (item) {
            var blocked = item.needs && !item.needs_on;
            html += '<label class="companion-row' + (blocked ? ' blocked' : '') + '"><input type="checkbox" data-companion="' +
              escapeHtml(item.key) + '"' + (item.value ? ' checked' : '') + '><span><b>' + escapeHtml(item.label) + '</b><small>' +
              escapeHtml(item.hint) + (blocked ? '（要先打开「' + escapeHtml(item.needs_label) + '」）' : '') + '</small></span></label>';
          });
          html += '</section>';
        });
        body.innerHTML = html;
      })
      .catch(function (error) {
        body.innerHTML = '<p class="inventory-empty">' + escapeHtml(error && error.message ? error.message : '读取失败') + '</p>';
      });
  }

  function saveCompanion(key, value) {
    fetch('/api/companion', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ key: key, value: value })
    })
      .then(function (response) { return response.json(); })
      .then(function (data) {
        if (!data.ok) throw new Error(data.error || '保存失败');
        showToast(value ? '已打开' : '已关闭');
        renderCompanion();
      })
      .catch(function (error) {
        showToast(error && error.message ? error.message : '保存失败');
        renderCompanion();
      });
  }
