(function () {
  'use strict';
  var KIND_LABELS = {
    wording: '措辞 wording',
    data: '数据 data',
    layout: '版式 layout',
    style: '样式 style',
    figure: '图表 figure',
    other: '其他 other'
  };
  var state = null;
  var current = 1;
  var $ = function (id) { return document.getElementById(id); };

  function setMessage(text, kind) {
    var el = $('formMsg');
    el.textContent = text || '';
    el.className = 'msg' + (kind ? ' ' + kind : '');
  }

  function clear(node) {
    while (node.firstChild) { node.removeChild(node.firstChild); }
  }

  // Annotation notes are untrusted text: build nodes with textContent only.
  function renderPending(items) {
    var list = $('pendingList');
    clear(list);
    $('pendingCount').textContent = String(items.length);
    if (!items.length) {
      var empty = document.createElement('li');
      empty.className = 'empty-item';
      empty.textContent = '暂无待处理批注';
      list.appendChild(empty);
      return;
    }
    items.forEach(function (item) {
      var li = document.createElement('li');
      li.className = 'ann';
      li.dataset.id = item.id;
      var head = document.createElement('div');
      head.className = 'ann-head';
      var id = document.createElement('code');
      id.className = 'ann-id';
      id.textContent = item.id;
      var meta = document.createElement('span');
      meta.className = 'ann-meta';
      meta.textContent = 'p.' + item.page + ' · ' + (item.section || '整篇') + ' · ' + (KIND_LABELS[item.kind] || item.kind);
      head.appendChild(id);
      head.appendChild(meta);
      var note = document.createElement('p');
      note.className = 'ann-note';
      note.textContent = item.note;
      li.appendChild(head);
      li.appendChild(note);
      list.appendChild(li);
    });
  }

  function renderSections(sections) {
    var select = $('fSection');
    var selected = select.value;
    clear(select);
    var whole = document.createElement('option');
    whole.value = '';
    whole.textContent = '（整篇 / 未指定）';
    select.appendChild(whole);
    sections.forEach(function (section) {
      var option = document.createElement('option');
      option.value = section.id;
      option.textContent = (section.title || section.id) + (section.role ? ' · ' + section.role : '');
      select.appendChild(option);
    });
    if (selected) { select.value = selected; }
  }

  function render() {
    if (!state) { return; }
    var total = state.pages || 0;
    current = total > 0 ? Math.min(Math.max(1, current), total) : 0;

    $('counterTotal').textContent = String(total);
    $('counterCurrent').textContent = String(total > 0 ? current : 0);

    var img = $('pageImg');
    var hint = $('emptyHint');
    if (total > 0) {
      img.hidden = false;
      img.src = '/pages/p' + String(current).padStart(3, '0') + '.png';
      img.alt = '第 ' + current + ' 页';
      hint.hidden = true;
    } else {
      img.hidden = true;
      img.removeAttribute('src');
      hint.hidden = false;
    }
    $('prevBtn').disabled = total === 0 || current <= 1;
    $('nextBtn').disabled = total === 0 || current >= total;

    var jump = $('pageInput');
    jump.max = String(total > 0 ? total : 1);
    jump.value = String(total > 0 ? current : 1);
    jump.disabled = total === 0;

    var pageField = $('fPage');
    if (total > 0) {
      pageField.value = String(current);
      pageField.max = String(total);
    } else {
      pageField.removeAttribute('max');
    }

    var draft = $('draftLink');
    draft.hidden = !state.has_draft;

    renderSections(state.sections || []);
    renderPending(state.pending || []);
  }

  function refresh() {
    return fetch('/api/state', { cache: 'no-store' })
      .then(function (response) { return response.json(); })
      .then(function (data) {
        if (data && data.ok) { state = data; render(); }
      })
      .catch(function () {
        setMessage('无法连接预览服务，请确认服务仍在运行。', 'err');
      });
  }

  function goTo(page) {
    if (!state || !state.pages) { return; }
    current = Math.min(Math.max(1, page), state.pages);
    render();
  }

  document.addEventListener('DOMContentLoaded', function () {
    $('prevBtn').addEventListener('click', function () { goTo(current - 1); });
    $('nextBtn').addEventListener('click', function () { goTo(current + 1); });
    $('pageInput').addEventListener('change', function (event) {
      var target = parseInt(event.target.value, 10);
      if (!isNaN(target)) { goTo(target); } else { render(); }
    });
    $('fNote').addEventListener('input', function (event) {
      $('noteCount').textContent = String(event.target.value.length);
    });
    $('annotForm').addEventListener('submit', function (event) {
      event.preventDefault();
      var note = $('fNote').value;
      if (!note.trim()) {
        setMessage('请先填写批注内容。', 'err');
        $('fNote').focus();
        return;
      }
      var payload = {
        page: parseInt($('fPage').value, 10),
        section: $('fSection').value || null,
        kind: $('fKind').value,
        note: note
      };
      $('submitBtn').disabled = true;
      fetch('/api/annotations', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      }).then(function (response) {
        return response.json().then(function (data) {
          return { status: response.status, data: data };
        });
      }).then(function (result) {
        $('submitBtn').disabled = false;
        if (result.status === 200 && result.data && result.data.ok) {
          $('fNote').value = '';
          $('noteCount').textContent = '0';
          setMessage('已记录批注 ' + result.data.id + '，待 agent 处理。', 'ok');
          return refresh();
        }
        var error = (result.data && result.data.error) || {};
        setMessage((error.code || 'error') + '：' + (error.message || '提交失败'), 'err');
      }).catch(function () {
        $('submitBtn').disabled = false;
        setMessage('提交失败：无法连接预览服务。', 'err');
      });
    });
    refresh();
  });
})();
