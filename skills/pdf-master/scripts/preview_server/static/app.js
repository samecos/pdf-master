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
    renderOverlay();
  }

  function refresh() {
    return fetch('/api/state', { cache: 'no-store' })
      .then(function (response) { return response.json(); })
      .then(function (data) {
        if (data && data.ok) { state = data; render(); return refreshFigures(); }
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

  // -- figure replacement / lock panel -----------------------------------
  var figuresState = null;
  var selectedFigureId = null;
  var figureUpload = null;
  var lastPreview = null;
  var previewSeq = 0;

  function selectedFigure() {
    if (!figuresState || !selectedFigureId) { return null; }
    var figures = figuresState.figures || [];
    for (var i = 0; i < figures.length; i += 1) {
      if (figures[i].id === selectedFigureId) { return figures[i]; }
    }
    return null;
  }

  function setFigureMessage(text, kind) {
    var el = $('figMsg');
    el.textContent = text || '';
    el.className = 'msg' + (kind ? ' ' + kind : '');
  }

  function invalidatePreview() {
    previewSeq += 1;
    lastPreview = null;
    $('figRecordBtn').disabled = true;
    $('figPreviewBtn').disabled = false;
  }

  function renderFigureList() {
    var list = $('figureList');
    clear(list);
    var figures = (figuresState && figuresState.figures) || [];
    $('figureCount').textContent = String(figures.length);
    if (!figures.length) {
      var empty = document.createElement('li');
      empty.className = 'empty-item';
      empty.textContent = '没有可编辑的图表（内容尚不可构建或项目中没有图表）。';
      list.appendChild(empty);
      return;
    }
    figures.forEach(function (fig) {
      var li = document.createElement('li');
      li.className = 'figure-item' + (fig.id === selectedFigureId ? ' selected' : '') +
        (fig.needs_replacement ? ' needs-replacement' : '');
      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'figure-pick';
      var title = document.createElement('strong');
      title.textContent = fig.id;
      var meta = document.createElement('span');
      meta.className = 'ann-meta';
      meta.textContent = (fig.section || '-') + ' · rev ' + fig.revision + ' · ' +
        (fig.locked ? '已锁定' : '未锁定') + (fig.needs_replacement ? ' · 需要替换' : '');
      btn.appendChild(title);
      btn.appendChild(meta);
      btn.addEventListener('click', function () { selectFigure(fig.id); });
      li.appendChild(btn);
      list.appendChild(li);
    });
  }

  function updateFigureFields() {
    var action = $('figAction').value;
    var crop = action === 'replace' || action === 'candidate' || action === 'crop';
    var text = action === 'replace' || action === 'candidate';
    $('figReplaceFields').hidden = action !== 'replace';
    $('figCandidateFields').hidden = action !== 'candidate';
    $('figCropFields').hidden = !crop;
    $('figTextFields').hidden = !text;
    $('figFit').disabled = !crop;
  }

  function updateCandidateMeta() {
    var fig = selectedFigure();
    var meta = $('figCandidateMeta');
    if (!fig) { meta.textContent = ''; return; }
    var value = $('figCandidate').value;
    var list = fig.alternatives || [];
    var found = null;
    for (var i = 0; i < list.length; i += 1) {
      if (String(list[i].id) === value) { found = list[i]; break; }
    }
    if (!found) { meta.textContent = '没有本地候选图片。'; return; }
    var parts = ['候选 ' + found.id];
    if (found.kind) { parts.push(found.kind); }
    if (found.width && found.height) { parts.push(found.width + '×' + found.height); }
    if (found.reason) { parts.push(found.reason); }
    meta.textContent = parts.join(' · ');
  }

  function renderFigureEditor() {
    var fig = selectedFigure();
    var editor = $('figureEditor');
    if (!fig) { editor.hidden = true; return; }
    editor.hidden = false;
    var summary = $('figureSummary');
    clear(summary);
    var lines = [
      fig.id + ' · ' + (fig.section || '-') + ' · rev ' + fig.revision + ' · ' + (fig.locked ? '已锁定' : '未锁定'),
      '资源：' + (fig.asset || '（无）') + (fig.asset_exists === false ? '（文件缺失）' : ''),
      '适应：' + (fig.fit || 'contain') + ' · 焦点：' + (fig.focus || [0.5, 0.5]).join(',') +
        ' · 宽高比：' + (fig.aspect || '（原始）') + ' · 有效 dpi：' + (fig.effective_dpi === null || fig.effective_dpi === undefined ? '-' : fig.effective_dpi),
      '尺寸：' + (fig.width ? fig.width + '×' + fig.height + ' px' : (fig.width === null ? '未知' : '-')) +
        ' · 位置：' + (fig.page ? '第 ' + fig.page + ' 页' : '未测量'),
    ];
    lines.forEach(function (line) {
      var row = document.createElement('p');
      row.className = 'fig-summary-line';
      row.textContent = line;
      summary.appendChild(row);
    });
    var select = $('figCandidate');
    var previous = select.value;
    clear(select);
    var alts = fig.alternatives || [];
    if (!alts.length) {
      var none = document.createElement('option');
      none.value = '';
      none.textContent = '（无本地候选）';
      select.appendChild(none);
    } else {
      alts.forEach(function (alt) {
        var option = document.createElement('option');
        option.value = alt.id;
        option.textContent = alt.id + (alt.kind ? ' · ' + alt.kind : '') +
          (alt.width && alt.height ? ' · ' + alt.width + '×' + alt.height : '');
        select.appendChild(option);
      });
      if (previous) { select.value = previous; }
    }
    updateCandidateMeta();
    if (fig.fit) { $('figFit').value = fig.fit; }
    var focus = fig.focus || [0.5, 0.5];
    $('figFocusX').value = String(focus[0]);
    $('figFocusY').value = String(focus[1]);
    $('figAspect').value = fig.aspect || '';
    updateFigureFields();
  }

  function selectFigure(id) {
    selectedFigureId = id;
    figureUpload = null;
    invalidatePreview();
    $('figUploadMsg').textContent = '';
    $('figResult').hidden = true;
    $('figCompare').hidden = true;
    $('figCompare').removeAttribute('src');
    $('figFile').value = '';
    var fig = selectedFigure();
    if (fig && typeof fig.page === 'number' && fig.page >= 1 && state && state.pages) {
      current = Math.min(fig.page, state.pages);
      render();
    }
    renderFigureList();
    renderFigureEditor();
    renderOverlay();
  }

  function renderOverlay() {
    var overlay = $('figureOverlay');
    var img = $('pageImg');
    var fig = selectedFigure();
    if (!fig || !fig.bounds || typeof fig.page !== 'number' || fig.page !== current || !img ||
        img.hidden || !img.naturalWidth) {
      overlay.hidden = true;
      return;
    }
    var dpi = (figuresState && figuresState.preview_dpi) || 110;
    // Manifest bounds are PDF points; the preview PNG is dpi/72 pixels per point.
    var scale = dpi / 72;
    var rect = img.getBoundingClientRect();
    if (!rect.width || !rect.height) { overlay.hidden = true; return; }
    var fx = rect.width / img.naturalWidth;
    var fy = rect.height / img.naturalHeight;
    overlay.style.left = (Number(fig.bounds[0]) * scale * fx) + 'px';
    overlay.style.top = (Number(fig.bounds[1]) * scale * fy) + 'px';
    overlay.style.width = (Number(fig.bounds[2]) * scale * fx) + 'px';
    overlay.style.height = (Number(fig.bounds[3]) * scale * fy) + 'px';
    $('figureOverlayLabel').textContent = fig.id;
    overlay.hidden = false;
  }

  function refreshFigures() {
    return fetch('/api/figures', { cache: 'no-store' })
      .then(function (response) { return response.json(); })
      .then(function (data) {
        if (!data || !data.ok) { return; }
        figuresState = data;
        var figures = data.figures || [];
        if (selectedFigureId && !selectedFigure()) { selectedFigureId = null; }
        if (!selectedFigureId && figures.length) {
          selectedFigureId = figures[0].id;
          renderFigureEditor();
        }
        renderFigureList();
        renderFigureEditor();
        renderOverlay();
      })
      .catch(function () { /* the figure panel stays empty when offline */ });
  }

  function uploadFigureFile() {
    var input = $('figFile');
    var file = input.files && input.files[0];
    figureUpload = null;
    invalidatePreview();
    if (!file) { $('figUploadMsg').textContent = ''; return; }
    var limits = (figuresState && figuresState.upload_limits) || {};
    if (!/^image\/(png|jpeg|webp)$/i.test(file.type || '')) {
      $('figUploadMsg').textContent = '只支持 PNG、JPEG 或 WebP 图片。';
      $('figUploadMsg').className = 'msg err';
      input.value = '';
      return;
    }
    if (limits.max_bytes && file.size > limits.max_bytes) {
      $('figUploadMsg').textContent = '图片超过 ' + limits.max_bytes + ' 字节上限。';
      $('figUploadMsg').className = 'msg err';
      input.value = '';
      return;
    }
    $('figUploadMsg').className = 'msg';
    $('figUploadMsg').textContent = '正在上传到临时收件区…';
    file.arrayBuffer().then(function (buffer) {
      return fetch('/api/figures/upload', {
        method: 'POST',
        headers: {
          'Content-Type': file.type || 'application/octet-stream',
          'X-Upload-Token': (figuresState && figuresState.upload_token) || ''
        },
        body: buffer
      }).then(function (response) {
        return response.json().then(function (data) {
          return { status: response.status, data: data };
        });
      });
    }).then(function (result) {
      if (result.status === 200 && result.data && result.data.ok) {
        figureUpload = result.data.upload;
        $('figUploadMsg').className = 'msg ok';
        $('figUploadMsg').textContent = '已上传临时文件 ' + result.data.upload +
          '（' + result.data.width + '×' + result.data.height + '，' + result.data.format + '）';
      } else {
        var error = (result.data && result.data.error) || {};
        $('figUploadMsg').className = 'msg err';
        $('figUploadMsg').textContent = (error.code || 'upload_failed') + '：' + (error.message || '上传失败');
      }
    }).catch(function () {
      $('figUploadMsg').className = 'msg err';
      $('figUploadMsg').textContent = '上传失败：无法连接预览服务。';
    });
  }

  function buildFigurePayload(action) {
    var fig = selectedFigure();
    if (!fig) { throw new Error('请先选择一个图表。'); }
    var payload = { figure_id: fig.id, action: action };
    if (action === 'replace') {
      if (!figureUpload) { throw new Error('请先上传一张本地图片。'); }
      payload.upload = figureUpload;
    }
    if (action === 'candidate') {
      var candidate = $('figCandidate').value;
      if (!candidate) { throw new Error('请选择一个本地候选。'); }
      payload.candidate = candidate;
    }
    if (action === 'replace' || action === 'candidate' || action === 'crop') {
      payload.fit = $('figFit').value;
      var fx = parseFloat($('figFocusX').value);
      var fy = parseFloat($('figFocusY').value);
      if (!isNaN(fx) && !isNaN(fy)) { payload.focus = [fx, fy]; }
      var aspect = $('figAspect').value.trim();
      if (aspect) { payload.aspect = aspect; }
    }
    if (action === 'replace' || action === 'candidate') {
      var textFields = [
        ['caption', 'figCaption'], ['alt', 'figAlt'],
        ['attribution', 'figAttribution'], ['license', 'figLicense']
      ];
      textFields.forEach(function (pair) {
        var value = $(pair[1]).value;
        if (value !== '') { payload[pair[0]] = value; }
      });
    }
    payload.no_lock = Boolean($('figNoLock').checked);
    payload.verify = $('figVerify').checked;
    return payload;
  }

  function renderFigureResult(receipt) {
    var status = receipt.status === 'needs_review' ? '需人工确认 needs_review' : '预览通过 preview';
    $('figStatus').textContent = '状态：' + status + '（动作 ' + receipt.action + '，修订 ' +
      receipt.revision_before + ' → ' + receipt.revision_after + '）';
    var notes = $('figNotes');
    clear(notes);
    (receipt.review_reasons || []).forEach(function (reason) {
      var li = document.createElement('li');
      li.className = 'note-err';
      li.textContent = '需要确认：' + reason.code + ' — ' + reason.message;
      notes.appendChild(li);
    });
    (receipt.warnings || []).forEach(function (warning) {
      var li = document.createElement('li');
      li.className = 'note-warn';
      li.textContent = '提示：' + warning.code + ' — ' + warning.message;
      notes.appendChild(li);
    });
    if (receipt.vision_request) {
      var vision = document.createElement('li');
      vision.className = 'note-info';
      vision.textContent = '视觉复核：' + receipt.vision_status + '（请求 ' +
        receipt.vision_request.request_id + '）';
      notes.appendChild(vision);
    }
    var changes = (receipt.comparison && receipt.comparison.changes) || {};
    ['asset', 'caption', 'alt', 'attribution', 'license'].forEach(function (key) {
      var change = changes[key];
      if (change && change.changed) {
        var li = document.createElement('li');
        li.className = 'note-info';
        li.textContent = key + '：' + (change.from === null || change.from === undefined ? '无' : change.from) +
          ' → ' + (change.to === null || change.to === undefined ? '无' : change.to);
        notes.appendChild(li);
      }
    });
    var res = changes.effective_resolution || {};
    if (res.changed || res.below_min) {
      var resItem = document.createElement('li');
      resItem.className = res.below_min ? 'note-warn' : 'note-info';
      resItem.textContent = '有效分辨率：' + (res.from_dpi === null ? '-' : res.from_dpi) + ' dpi → ' +
        (res.to_dpi === null ? '-' : res.to_dpi) + ' dpi（最低 ' + res.min_dpi + ' dpi）';
      notes.appendChild(resItem);
    }
    var crop = changes.crop || {};
    if (crop.changed) {
      var cropItem = document.createElement('li');
      cropItem.className = 'note-info';
      var to = crop.to || {};
      cropItem.textContent = '裁剪：' + (crop.from || {}).fit + ' → ' + to.fit +
        '，焦点 ' + (to.focus || [0.5, 0.5]).join(',') + '，宽高比 ' + (to.aspect || '（原始）');
      notes.appendChild(cropItem);
    }
    if (changes.locked && changes.locked.changed) {
      var lockItem = document.createElement('li');
      lockItem.className = 'note-info';
      lockItem.textContent = '锁定：' + (changes.locked.from ? '是' : '否') + ' → ' +
        (changes.locked.to ? '是' : '否');
      notes.appendChild(lockItem);
    }
    if (receipt.verification) {
      var verify = document.createElement('li');
      verify.className = receipt.verification.ok ? 'note-info' : 'note-err';
      verify.textContent = '副本验证：' + (receipt.verification.status || 'unknown') +
        (receipt.verification.error ? ' — ' + receipt.verification.error.code + '：' +
          receipt.verification.error.message : '');
      notes.appendChild(verify);
    }
    var pagination = receipt.pagination || {};
    $('figPagination').textContent = pagination.before_pages !== undefined && pagination.before_pages !== null
      ? '分页：' + pagination.before_pages + ' → ' + (pagination.after_pages === null ? '-' : pagination.after_pages) +
        ' 页；变化页 ' + JSON.stringify(pagination.changed_pages || []) +
        '，新增页 ' + JSON.stringify(pagination.added_pages || []) +
        '，影响页 ' + JSON.stringify(pagination.affected_pages || []) +
        (pagination.verified ? '（已验证）' : '（未验证）')
      : '分页：尚未生成草稿或未验证。';
    var compare = $('figCompare');
    if (receipt.image_url) {
      compare.src = receipt.image_url;
      compare.hidden = false;
    } else {
      compare.hidden = true;
      compare.removeAttribute('src');
    }
    $('figResult').hidden = false;
  }

  function runFigurePreview(action) {
    var fig = selectedFigure();
    if (!fig) { return; }
    var payload;
    try { payload = buildFigurePayload(action); } catch (error) {
      setFigureMessage(error.message, 'err');
      return;
    }
    previewSeq += 1;
    var seq = previewSeq;
    var snapshot = {
      seq: seq,
      figure_id: payload.figure_id,
      expected_revision: fig.revision || 0,
      draft_digest: (figuresState && figuresState.draft_digest) || '',
      page: fig.page,
      section: fig.section || null,
      payload: JSON.parse(JSON.stringify(payload))
    };
    $('figAction').value = action;
    updateFigureFields();
    lastPreview = null;
    $('figPreviewBtn').disabled = true;
    $('figRecordBtn').disabled = true;
    setFigureMessage('正在生成对比预览（试运行不修改项目）…', '');
    fetch('/api/figures/preview', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(snapshot.payload)
    }).then(function (response) {
      return response.json().then(function (data) {
        return { status: response.status, data: data };
      });
    }).then(function (result) {
      if (seq !== previewSeq) { return; }
      $('figPreviewBtn').disabled = false;
      if (result.status !== 200 || !result.data || !result.data.ok) {
        var error = (result.data && result.data.error) || {};
        setFigureMessage((error.code || 'error') + '：' + (error.message || '预览失败'), 'err');
        return;
      }
      if (!result.data.preview_token || selectedFigureId !== snapshot.figure_id) { return; }
      snapshot.receipt = result.data;
      lastPreview = snapshot;
      renderFigureResult(result.data);
      $('figRecordBtn').disabled = false;
      setFigureMessage('预览已生成；可记录为请求交给 agent 应用。', 'ok');
    }).catch(function () {
      if (seq !== previewSeq) { return; }
      $('figPreviewBtn').disabled = false;
      setFigureMessage('预览失败：无法连接预览服务。', 'err');
    });
  }

  function recordFigureRequest() {
    if (!lastPreview || lastPreview.seq !== previewSeq || !lastPreview.receipt) {
      setFigureMessage('预览已失效；请重新预览后再记录。', 'err');
      $('figRecordBtn').disabled = true;
      return;
    }
    var snapshot = lastPreview;
    if (selectedFigureId !== snapshot.figure_id) {
      invalidatePreview();
      setFigureMessage('选中图位已改变；请重新预览后再记录。', 'err');
      return;
    }
    var source = snapshot.payload;
    var page = (typeof snapshot.page === 'number' && snapshot.page >= 1) ? snapshot.page :
      (state && state.pages ? current : 1);
    var body = {
      page: page,
      section: snapshot.section,
      kind: 'figure',
      note: source.action + ' ' + snapshot.figure_id,
      action: source.action,
      figure_id: snapshot.figure_id,
      expected_revision: snapshot.expected_revision,
      draft_digest: snapshot.draft_digest || snapshot.receipt.draft_digest || '',
      preview_token: snapshot.receipt.preview_token
    };
    ['upload', 'candidate', 'fit', 'focus', 'aspect', 'caption', 'alt', 'attribution', 'license', 'no_lock']
      .forEach(function (key) {
        if (source[key] !== undefined && source[key] !== null && source[key] !== '') {
          body[key] = source[key];
        }
      });
    var seqAtRecord = previewSeq;
    $('figRecordBtn').disabled = true;
    fetch('/api/annotations', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    }).then(function (response) {
      return response.json().then(function (data) {
        return { status: response.status, data: data };
      });
    }).then(function (result) {
      if (previewSeq !== seqAtRecord || lastPreview !== snapshot) { return; }
      $('figRecordBtn').disabled = false;
      if (result.status === 200 && result.data && result.data.ok) {
        var requestId = result.data.request_id || result.data.id;
        setFigureMessage('已记录请求 ' + requestId + '（批注 ' + result.data.id +
          '）。由 agent 运行 figure_assets.py <project> request ' + requestId + ' --json 应用。', 'ok');
        refresh();
        return;
      }
      var error = (result.data && result.data.error) || {};
      setFigureMessage((error.code || 'error') + '：' + (error.message || '记录失败'), 'err');
    }).catch(function () {
      if (previewSeq !== seqAtRecord || lastPreview !== snapshot) { return; }
      $('figRecordBtn').disabled = false;
      setFigureMessage('记录失败：无法连接预览服务。', 'err');
    });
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
    $('pageImg').addEventListener('load', renderOverlay);
    window.addEventListener('resize', renderOverlay);
    $('figAction').addEventListener('change', function () { updateFigureFields(); invalidatePreview(); });
    ['figFit', 'figFocusX', 'figFocusY', 'figAspect', 'figCaption', 'figAlt', 'figAttribution', 'figLicense',
      'figNoLock', 'figVerify'].forEach(function (id) {
      $(id).addEventListener('input', invalidatePreview);
      $(id).addEventListener('change', invalidatePreview);
    });
    $('figCandidate').addEventListener('change', function () { updateCandidateMeta(); invalidatePreview(); });
    $('figFile').addEventListener('change', uploadFigureFile);
    $('figPreviewBtn').addEventListener('click', function () { runFigurePreview($('figAction').value); });
    $('figRecordBtn').addEventListener('click', recordFigureRequest);
    $('figLockBtn').addEventListener('click', function () { runFigurePreview('lock'); });
    $('figUnlockBtn').addEventListener('click', function () { runFigurePreview('unlock'); });
    $('figUndoBtn').addEventListener('click', function () { runFigurePreview('undo'); });
    refresh();
  });
})();
