  // ---- 生成人格: fill in what she should be like, get a persona written for this plugin ----

  function openPersonaBuilder() {
    $('persona-modal').classList.remove('hidden');
    var name = $('persona-form').elements.name;
    if (name && !name.value) name.focus();
  }

  function closePersonaBuilder() {
    $('persona-modal').classList.add('hidden');
  }

  function personaFields() {
    var data = {};
    Array.prototype.forEach.call($('persona-form').elements, function (field) {
      if (!field.name || (field.type === 'radio' && !field.checked)) return;
      data[field.name] = String(field.value || '').trim();
    });
    return data;
  }

  function setPersonaStatus(text, bad) {
    var status = $('persona-status');
    status.textContent = text || '';
    status.classList.toggle('bad', !!bad);
  }

  function generatePersona() {
    var fields = personaFields();
    if (!fields.name && !fields.existing) {
      setPersonaStatus('先填她的名字', true);
      $('persona-form').elements.name.focus();
      return;
    }
    var button = $('persona-generate');
    button.disabled = true;
    setPersonaStatus('正在写，通常要半分钟左右……');
    postJson('/api/persona/generate', fields)
      .then(function (data) {
        if (!data.ok) throw new Error(data.error || '生成失败');
        $('persona-result').value = data.text || '';
        $('persona-id').value = data.persona_id || fields.name;
        $('persona-result-box').classList.remove('hidden');
        renderPersonaRemoved(data.removed || [], data.missed || []);
        setPersonaStatus(data.note || '写好了，可以直接改，满意了再复制或保存');
      })
      .catch(function (error) {
        setPersonaStatus(error.message || '生成失败', true);
      })
      .then(function () {
        button.disabled = false;
      });
  }

  function renderPersonaRemoved(removed, missed) {
    var box = $('persona-removed');
    if (!removed.length && !missed.length) {
      box.classList.add('hidden');
      box.innerHTML = '';
      return;
    }
    var html = '';
    if (removed.length) {
      html += '<b>删掉了这 ' + removed.length + ' 句（和插件冲突）：</b><ul>' +
        removed.map(function (line) { return '<li>' + escapeHtml(line) + '</li>'; }).join('') + '</ul>';
    }
    if (missed.length) {
      html += '<b>这几句模型说要删，但原文里没找到一模一样的，没有删，请自己看一眼：</b><ul>' +
        missed.map(function (line) { return '<li>' + escapeHtml(line) + '</li>'; }).join('') + '</ul>';
    }
    box.innerHTML = html;
    box.classList.remove('hidden');
  }
  function copyPersona() {
    var box = $('persona-result');
    var text = box.value;
    var done = function () { showToast('已复制，到 AstrBot 的人格设置里粘贴'); };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done, function () {
        box.select();
        document.execCommand('copy');
        done();
      });
    } else {
      box.select();
      document.execCommand('copy');
      done();
    }
  }

  function savePersona() {
    var text = $('persona-result').value.trim();
    var personaId = $('persona-id').value.trim();
    if (!text || !personaId) {
      setPersonaStatus('先生成人格并填一个人格 ID', true);
      return;
    }
    var button = $('persona-save');
    button.disabled = true;
    postJson('/api/persona/save', { text: text, persona_id: personaId })
      .then(function (data) {
        if (!data.ok) throw new Error(data.error || '保存失败');
        setPersonaStatus('已存为人格「' + data.persona_id + '」，到 AstrBot 里切换过去就能用');
        showToast('已新建人格「' + data.persona_id + '」');
      })
      .catch(function (error) {
        setPersonaStatus(error.message || '保存失败', true);
      })
      .then(function () {
        button.disabled = false;
      });
  }

  function loadCurrentPersona() {
    var button = $('persona-load-current');
    button.disabled = true;
    fetch('/api/persona/current', { cache: 'no-store' })
      .then(function (response) { return response.json(); })
      .then(function (data) {
        if (!data.ok) throw new Error(data.error || '读取失败');
        var form = $('persona-form').elements;
        form.existing.value = data.text || '';
        if (data.name && !form.name.value) form.name.value = data.name;
        if (data.owner_title && !form.owner_title.value) form.owner_title.value = data.owner_title;
        setPersonaStatus('已读取当前人格' + (data.persona_id ? '「' + data.persona_id + '」' : '') + '，点「生成」改写' + (data.truncated ? '（原文较长，模型只检查前 8000 字）' : ''));
      })
      .catch(function (error) {
        setPersonaStatus(error.message || '读取失败', true);
      })
      .then(function () {
        button.disabled = false;
      });
  }
  function initPersonaBuilder() {
    $('persona-open').addEventListener('click', function () {
      closeSystem();
      openPersonaBuilder();
    });
    $('persona-close').addEventListener('click', closePersonaBuilder);
    $('persona-modal').addEventListener('click', function (event) {
      if (event.target === $('persona-modal')) closePersonaBuilder();
    });
    $('persona-form').addEventListener('submit', function (event) {
      event.preventDefault();
      generatePersona();
    });
    $('persona-generate').addEventListener('click', generatePersona);
    $('persona-copy').addEventListener('click', copyPersona);
    $('persona-load-current').addEventListener('click', loadCurrentPersona);
    $('persona-save').addEventListener('click', savePersona);
    document.addEventListener('keydown', function (event) {
      if (event.key === 'Escape' && !$('persona-modal').classList.contains('hidden')) closePersonaBuilder();
    });
  }