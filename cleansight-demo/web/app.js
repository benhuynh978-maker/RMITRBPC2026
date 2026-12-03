/* CleanSight – trang trình diễn. Bước A: hiệu chỉnh (ArUco / thông số giả định). Bước B: luồng xử lý 4 bước + bản đồ rác. */
(function () {
  'use strict';
  var $ = function (id) { return document.getElementById(id); };
  var S = {
    state: null, cal: null, mode: 'aruco', pending: null, aPos: null, sPos: null,
    seq: -1, live: [], shownId: null, revealed: 4, details: {}, logged: {}, histAt: 0, fittedB: false, fittedA: false
  };
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  function fmt(v, d) { return Number(v).toLocaleString('vi-VN', { maximumFractionDigits: d == null ? 2 : d, minimumFractionDigits: 0 }); }
  function areaTxt(m2) { return Number(m2).toLocaleString('vi-VN', { minimumFractionDigits: 4, maximumFractionDigits: 4 }) + ' m²' + (m2 < 0.1 ? ' (' + Math.round(m2 * 10000) + ' cm²)' : ''); }
  function hms(iso) { return iso ? String(iso).slice(11, 19) : '—'; }
  function toast(msg, err) { var t = $('toast'); t.textContent = msg; t.className = 'toast' + (err ? ' err' : ''); t.hidden = false; clearTimeout(toast.t); toast.t = setTimeout(function () { t.hidden = true; }, err ? 6000 : 2500); }
  function api(path, opts) {
    opts = opts || {};
    if (opts.json !== undefined) { opts.method = opts.method || 'POST'; opts.headers = { 'Content-Type': 'application/json' }; opts.body = JSON.stringify(opts.json); }
    return fetch(path, opts).then(function (r) { return r.json().catch(function () { return { ok: false, error: 'Máy chủ trả dữ liệu lạ.' }; }); })
      .catch(function () { return { ok: false, error: 'Không kết nối được máy chủ.', offline: true }; });
  }
  function img(id, kind) { return '/api/frames/' + id + '/image?kind=' + kind; }

  // ---------------------------------------------------------------- bản đồ
  function newMap(el) {
    var m = L.map(el, { maxZoom: 22 }).setView([10.7769, 106.7009], 16);
    L.tileLayer('/tiles/{z}/{x}/{y}.png', { maxZoom: 22, maxNativeZoom: 20, attribution: '&copy; OpenStreetMap France | &copy; OpenStreetMap contributors' }).addTo(m);
    return m;
  }
  var mapA = newMap('map-a'), mapB = null;
  var calLayerA = L.layerGroup().addTo(mapA), prevLayerA = L.layerGroup().addTo(mapA);
  var calLayerB = null, frameLayerB = null, regionMarkers = {};
  function camIcon() { return L.divIcon({ className: '', html: '<div class="campin">📷</div>', iconSize: [26, 26], iconAnchor: [13, 13] }); }
  function drawCal(layer, c, style) {
    layer.clearLayers();
    if (!c) return null;
    var b = [];
    if (c.footprint && c.footprint.length) { L.polygon(c.footprint, { color: '#0284c7', weight: 1.5, fillColor: '#38bdf8', fillOpacity: style === 'preview' ? 0.22 : 0.12, interactive: false }).addTo(layer); b = b.concat(c.footprint); }
    if (c.board) { L.polygon(c.board, { color: '#16a34a', weight: 2, fillOpacity: 0.4, interactive: false }).addTo(layer); b = b.concat(c.board); }
    if (c.camera) { L.marker(c.camera, { icon: camIcon(), interactive: false }).addTo(layer); b.push(c.camera); }
    if (c.mode === 'aruco' && c.marker_latlon) {   // mũi tên hướng cạnh trên của bảng (3 m)
      var a = (c.azimuth_deg || 0) * Math.PI / 180, lat = c.marker_latlon[0], lon = c.marker_latlon[1];
      var end = [lat + 3 * Math.cos(a) / 111320, lon + 3 * Math.sin(a) / (111320 * Math.cos(lat * Math.PI / 180))];
      L.polyline([c.marker_latlon, end], { color: '#1d4ed8', weight: 3, interactive: false }).addTo(layer);
    }
    return b.length ? L.latLngBounds(b) : null;
  }

  // ---------------------------------------------------------------- trạng thái chung
  function chip(id, text, cls) { var c = $(id); c.textContent = text; c.className = 'chip' + (cls ? ' ' + cls : ''); }
  function refreshState() {
    return api('/api/state').then(function (j) {
      if (!j.ok) { chip('c-server', 'Máy chủ: mất kết nối', 'bad'); return; }
      S.state = j; chip('c-server', 'Máy chủ: chạy', 'ok');
      chip('c-ai', j.ai.ready ? 'AI: sẵn sàng' : (j.ai.error ? 'AI: lỗi' : 'AI: đang nạp…'), j.ai.ready ? 'ok' : (j.ai.error ? 'bad' : 'warn'));
      var lf = j.last_camera_frame;
      if (!lf) chip('c-cam', 'Camera: chưa gửi ảnh', 'warn');
      else { var age = (new Date(j.now) - new Date(lf.received_at)) / 1000; chip('c-cam', 'Camera: ảnh cuối ' + (age < 90 ? Math.max(0, Math.round(age)) + ' giây trước' : hms(lf.received_at)), age < 90 ? 'ok' : 'warn'); }
      if (!j.device_key_set) chip('c-cam', 'Camera: chưa đặt khoá thiết bị', 'bad');
      var oldCal = S.cal && S.cal.created_at, newCal = j.calibration && j.calibration.created_at;
      S.cal = j.calibration;
      chip('c-cal', 'Hiệu chỉnh: ' + (S.cal ? (S.cal.mode === 'aruco' ? 'bảng ArUco' : 'giả định') : 'chưa'), S.cal ? (S.cal.mode === 'aruco' ? 'ok' : 'warn') : 'bad');
      $('tab-b').disabled = !S.cal;
      $('tab-b').title = S.cal ? '' : 'Hoàn thành bước A trước';
      if (oldCal !== newCal) { S.details = {}; renderCalSummary(); if (mapB) drawCalB(); }
      var v = j.latest_valid_frame;
      if (v) { var im = $('a-latest'); var src = img(v.id, 'original'); if (im.getAttribute('src') !== src) { im.src = src; } im.className = 'on'; $('a-latest-cap').textContent = 'Ảnh mới nhất: ' + hms(v.received_at) + ' (' + v.width + '×' + v.height + ')'; }
      if (!S.cal && S.tab === 'b') showTab('a');
    });
  }

  // ---------------------------------------------------------------- BƯỚC A
  function setMode(m) {
    S.mode = m; $('pane-aruco').hidden = m !== 'aruco'; $('pane-assumed').hidden = m !== 'assumed';
    prevLayerA.clearLayers(); preview();
  }
  Array.prototype.forEach.call(document.querySelectorAll('input[name=mode]'), function (r) { r.onchange = function () { setMode(r.value); }; });
  function renderCalSummary() {
    var c = S.cal, el = $('cal-sum');
    $('cal-reset').hidden = !c; $('go-b').hidden = !c;
    if (!c) { el.innerHTML = 'Chưa hiệu chỉnh. Hoàn thành một trong hai cách bên trên.'; calLayerA.clearLayers(); return; }
    var h = c.mode === 'aruco'
      ? '<div class="okmsg"><b>Bảng ArUco</b> · lưu lúc ' + hms(c.created_at) + '<br>Bảng trên ảnh ' + fmt(c.side_px_min, 1) + ' px (cần ≥ 50) · độ cao camera ước lượng ' + (c.camera_height_m_est == null ? '—' : fmt(c.camera_height_m_est) + ' m') + ' · hướng ' + fmt(c.azimuth_deg, 0) + '°</div>'
      : '<div class="warn"><b>Thông số giả định</b> · lưu lúc ' + hms(c.created_at) + '<br>Cao ' + fmt(c.height_m) + ' m · chúc ' + fmt(c.tilt_deg, 0) + '° · hướng ' + fmt(c.heading_deg, 0) + '° · góc nhìn ' + fmt(c.fov_deg, 0) + '°. Vị trí, diện tích là ước lượng.</div>';
    el.innerHTML = h;
    var b = drawCal(calLayerA, c, 'saved');
    if (b && !S.fittedA) { mapA.fitBounds(b.pad(0.3), { maxZoom: 20 }); S.fittedA = true; }
  }
  $('cal-reset').onclick = function () {
    if (!confirm('Xoá hiệu chỉnh hiện tại và làm lại bước A?')) return;
    api('/api/calibration', { method: 'DELETE' }).then(function () { S.cal = null; S.fittedA = false; refreshState().then(function () { renderCalSummary(); showTab('a'); }); });
  };
  $('go-b').onclick = function () { showTab('b'); };

  $('a-detect').onclick = function () {
    var b = this; b.disabled = true; $('a-detect-res').innerHTML = '<div class="hint"><span class="spin"></span> Đang dò bảng…</div>';
    api('/api/calibration/aruco/detect', { json: { marker_size_mm: Number($('a-size').value), fov_deg: Number($('a-fov').value) } }).then(function (j) {
      b.disabled = false;
      if (!j.ok) {
        S.pending = null; $('a-save').disabled = true;
        $('a-detect-res').innerHTML = '<div class="err">' + esc(j.error) + '</div>' + (j.overlay_jpg_b64 ? '<img alt="Ảnh dò bảng" src="data:image/jpeg;base64,' + j.overlay_jpg_b64 + '">' : '');
        return;
      }
      S.pending = j;
      $('a-detect-res').innerHTML = '<div class="okmsg">Đã thấy bảng: cạnh ' + fmt(j.side_px_min, 1) + ' px (≥ 50 px: đạt) · độ cao camera ước lượng ' + (j.camera_height_m_est == null ? '—' : fmt(j.camera_height_m_est) + ' m') + ' · sai số chiếu lại ' + fmt(j.reproj_error_px, 2) + ' px</div>' +
        '<img alt="Ảnh dò bảng: viền xanh lá = bảng, mũi tên xanh dương = cạnh trên (+Y)" src="data:image/jpeg;base64,' + j.overlay_jpg_b64 + '"><div class="hint">Viền xanh lá = bảng; mũi tên xanh dương = cạnh trên (+Y), đỏ = +X.</div>';
      bindZoom($('a-detect-res').querySelector('img'), 'Ảnh dò bảng ArUco');
      preview();
    });
  };
  function nudge(inputId, d) { var i = $(inputId); i.value = (((Number(i.value) || 0) + d) % 360 + 360) % 360; preview(); }
  Array.prototype.forEach.call(document.querySelectorAll('[data-rot]'), function (b) { b.onclick = function () { nudge('a-head', Number(b.getAttribute('data-rot'))); }; });
  Array.prototype.forEach.call(document.querySelectorAll('[data-srot]'), function (b) { b.onclick = function () { nudge('s-head', Number(b.getAttribute('data-srot'))); }; });
  ['a-head', 's-head', 's-h', 's-tilt', 's-fov'].forEach(function (id) { $(id).addEventListener('input', function () { clearTimeout(preview.t); preview.t = setTimeout(preview, 300); }); });
  mapA.on('click', function (e) {
    if (S.mode === 'aruco') { S.aPos = [e.latlng.lat, e.latlng.lng]; $('a-pos').textContent = 'Tâm bảng: ' + fmt(S.aPos[0], 7) + ', ' + fmt(S.aPos[1], 7); }
    else { S.sPos = [e.latlng.lat, e.latlng.lng]; $('s-pos').textContent = 'Camera: ' + fmt(S.sPos[0], 7) + ', ' + fmt(S.sPos[1], 7); }
    preview();
  });
  function body() {
    if (S.mode === 'aruco') return S.pending && S.aPos ? { mode: 'aruco', pending_id: S.pending.pending_id, lat: S.aPos[0], lon: S.aPos[1], heading_deg: Number($('a-head').value) || 0 } : null;
    return S.sPos ? { mode: 'assumed', lat: S.sPos[0], lon: S.sPos[1], heading_deg: Number($('s-head').value) || 0, height_m: Number($('s-h').value), tilt_deg: Number($('s-tilt').value), fov_deg: Number($('s-fov').value) } : null;
  }
  function preview() {
    var bd = body();
    $('a-save').disabled = !(S.mode === 'aruco' && bd); $('s-save').disabled = !(S.mode === 'assumed' && bd);
    if (!bd) { prevLayerA.clearLayers(); return; }
    api('/api/calibration/preview', { json: bd }).then(function (j) {
      if (!j.ok) { toast(j.error, true); return; }
      drawCal(prevLayerA, j.preview, 'preview');
    });
  }
  function save(url, bd) {
    api(url, { json: bd }).then(function (j) {
      if (!j.ok) { toast(j.error, true); return; }
      toast('Đã lưu hiệu chỉnh. Có thể sang Bước B.'); prevLayerA.clearLayers(); S.fittedA = false; S.fittedB = false;
      refreshState();
    });
  }
  $('a-save').onclick = function () { var bd = body(); if (bd) save('/api/calibration/aruco/save', bd); };
  $('s-save').onclick = function () { var bd = body(); if (bd) save('/api/calibration/assumed', bd); };
  $('goto-btn').onclick = function () {
    var m = $('goto').value.match(/(-?\d+(?:\.\d+)?)\s*[,;\s]\s*(-?\d+(?:\.\d+)?)/);
    if (!m || Math.abs(+m[1]) > 85 || Math.abs(+m[2]) > 180) { toast('Nhập dạng: 10.7295, 106.6935', true); return; }
    mapA.setView([+m[1], +m[2]], 20);
  };
  $('goto').onkeydown = function (e) { if (e.key === 'Enter') $('goto-btn').click(); };

  // ---------------------------------------------------------------- chuyển bước
  function showTab(t) {
    if (t === 'b' && !S.cal) { toast('Hoàn thành bước A (hiệu chỉnh) trước.', true); return; }
    S.tab = t; $('view-a').hidden = t !== 'a'; $('view-b').hidden = t !== 'b';
    $('tab-a').className = 'tab' + (t === 'a' ? ' on' : ''); $('tab-b').className = 'tab' + (t === 'b' ? ' on' : '');
    $('tab-a').setAttribute('aria-selected', t === 'a'); $('tab-b').setAttribute('aria-selected', t === 'b');
    if (t === 'b') {
      if (!mapB) { mapB = newMap('map-b'); calLayerB = L.layerGroup().addTo(mapB); frameLayerB = L.layerGroup().addTo(mapB); }
      setTimeout(function () { mapB.invalidateSize(); drawCalB(); renderShown(); }, 50);
    } else setTimeout(function () { mapA.invalidateSize(); }, 50);
  }
  $('tab-a').onclick = function () { showTab('a'); };
  $('tab-b').onclick = function () { showTab('b'); };
  function drawCalB() {
    if (!mapB) return;
    var b = drawCal(calLayerB, S.cal, 'saved');
    if (b && !S.fittedB) { mapB.fitBounds(b.pad(0.15), { maxZoom: 21 }); S.fittedB = true; }
  }

  // ---------------------------------------------------------------- BƯỚC B: luồng xử lý
  var STATUS = { waiting: 'Chờ', running: 'Đang chạy', ok: 'Xong ✓', fail: 'Bị từ chối ✗', skip: 'Bỏ qua', wait: 'Chờ hiệu chỉnh' };
  function shownRec() { for (var i = 0; i < S.live.length; i++) if (S.live[i].id === S.shownId) return S.live[i]; return S.histRec && S.histRec.id === S.shownId ? S.histRec : null; }
  function isFinal(r) { return r && r.status !== 'processing'; }
  function dur(st) { if (!st.started || !st.ended) return ''; var ms = new Date(st.ended) - new Date(st.started); return ms < 1000 ? ms + ' ms' : (ms / 1000).toFixed(1) + ' s'; }
  function renderFlow(r) {
    var flow = $('flow');
    if (!r) { flow.innerHTML = ['Camera gửi ảnh', 'Máy chủ kiểm tra & lưu', 'AI phân tích', 'Cập nhật bản đồ'].map(function (t, i) { return '<div class="card"><h4><span class="num">' + (i + 1) + '</span>' + t + '<span class="st">Chờ ảnh</span></h4></div>'; }).join(''); return; }
    flow.innerHTML = r.steps.map(function (st, i) {
      var hid = i >= S.revealed;
      var cls = hid ? 'hidden-step' : st.status;
      var stx = hid ? 'Chờ bấm Tiếp' : (st.status === 'running' ? '<span class="spin"></span> ' + STATUS.running : STATUS[st.status] || st.status);
      var items = hid ? '' : '<ul>' + st.items.map(function (it) { return '<li><span>' + esc(it.label) + '</span><b class="' + (it.ok === true ? 'y' : it.ok === false ? 'n' : '') + '">' + esc(it.value) + (it.ok === true ? ' ✓' : it.ok === false ? ' ✗' : '') + '</b></li>'; }).join('') + '</ul>';
      var note = (!hid && st.note) ? '<div class="note">' + esc(st.note) + '</div>' : '';
      return '<div class="card ' + cls + '"><h4><span class="num">' + st.n + '</span>' + esc(st.title) + '<span class="st">' + stx + '</span></h4>' + items + note + (hid ? '' : '<div class="dur">' + (st.started ? hms(st.started) : '') + (dur(st) ? ' · ' + dur(st) : '') + '</div>') + '</div>';
    }).join('');
    $('f-which').textContent = 'Ảnh lúc ' + hms(r.received_at) + ' · ' + (r.source === 'camera' ? 'Camera IMOU' : 'Ban giám khảo tải lên: ' + (r.file_name || '')) + (r.total_ms ? ' · tổng ' + fmt(r.total_ms / 1000, 1) + ' s' : '');
    var sm = $('stepmode').checked;
    $('next').disabled = !sm || S.revealed >= 4;
    var n = $('step-note');
    if (sm) { n.hidden = false; n.textContent = S.revealed >= 4 ? 'Chế độ từng bước: đã hiện đủ 4 bước của ảnh này. Ảnh mới sẽ bắt đầu lại từ bước 1.' : 'Chế độ từng bước: đang dừng ở bước ' + S.revealed + '/4 (phát lại đúng các bước hệ thống đã làm). Bấm "Tiếp" để sang bước sau.'; }
    else n.hidden = true;
  }
  function logLine(r, i, st) {
    var li = document.createElement('li');
    li.className = st.status === 'ok' ? 'ok' : st.status === 'fail' ? 'fail' : st.status === 'wait' ? 'wait' : '';
    var who = r.source === 'camera' ? 'Camera' : 'Giám khảo (' + (r.file_name || '') + ')';
    li.textContent = '[' + hms(st.ended || st.started) + '] Ảnh ' + hms(r.received_at) + ' · ' + who + ' · Bước ' + (i + 1) + ' ' + st.title + ': ' + (STATUS[st.status] || st.status) + (st.note ? ' — ' + st.note : '');
    var ol = $('log'); ol.insertBefore(li, ol.firstChild);
    while (ol.children.length > 200) ol.removeChild(ol.lastChild);
  }
  function pollPipeline() {
    return api('/api/pipeline').then(function (j) {
      if (!j.ok || j.seq === S.seq) return;
      S.seq = j.seq; S.live = j.frames;
      j.frames.forEach(function (r) {
        var prev = S.logged[r.id] || {};
        r.steps.forEach(function (st, i) { if (st.status !== 'waiting' && st.status !== 'running' && st.status !== 'skip' && prev[i] !== st.status) { prev[i] = st.status; logLine(r, i, st); } });
        S.logged[r.id] = prev;
      });
      var newest = j.frames.length ? j.frames[j.frames.length - 1] : null;
      if (newest && $('follow').checked && newest.id !== S.shownId) {
        var cur = shownRec();
        var holding = $('stepmode').checked && cur && S.revealed < 4;
        if (!holding) { S.shownId = newest.id; S.revealed = $('stepmode').checked ? 1 : 4; S.histRec = null; }
      }
      renderShown();
      clearTimeout(S.histT); S.histT = setTimeout(loadHistory, 500);
    });
  }
  $('stepmode').onchange = function () { S.revealed = 4; renderShown(); };   // bật: ảnh đang xem giữ nguyên, ảnh MỚI tiếp theo bắt đầu từ bước 1
  $('next').onclick = function () { S.revealed = Math.min(4, S.revealed + 1); renderShown(); };
  // ---- Ban giám khảo gửi file bất kỳ (đi qua đúng 4 bước)
  function sizeTxt(n) { return n < 1048576 ? fmt(n / 1024, 0) + ' KB' : fmt(n / 1048576, 2) + ' MB'; }
  $('up-btn').onclick = function (e) { e.stopPropagation(); $('up-panel').hidden = !$('up-panel').hidden; };
  $('up-panel').onclick = function (e) { e.stopPropagation(); };
  document.addEventListener('click', function () { $('up-panel').hidden = true; });
  $('up-file').onchange = function () {
    var f = this.files[0];
    $('up-info').textContent = f ? f.name + ' · ' + sizeTxt(f.size) : '';
    $('up-send').disabled = !f;
  };
  $('up-send').onclick = function () {
    var f = $('up-file').files[0]; if (!f) return;
    var b = this; b.disabled = true; b.textContent = 'Đang gửi…';
    $('follow').checked = true;
    fetch('/api/upload', { method: 'POST', body: f, headers: { 'Content-Type': 'application/octet-stream', 'X-File-Name': encodeURIComponent(f.name), 'X-As-Device': $('up-unknown').checked ? 'unknown' : 'demo' } })
      .then(function (r) { return r.json(); })
      .then(function (j) {
        b.disabled = false; b.textContent = 'Gửi file này';
        if (!j.ok) { toast(j.error || 'Gửi không được.', true); return; }
        $('up-panel').hidden = true; $('up-file').value = ''; $('up-info').textContent = ''; b.disabled = true;
        toast('Đã gửi "' + f.name + '": ' + (j.reason || 'xử lý xong'), !!j.reason);
        pollPipeline();
      })
      .catch(function () { b.disabled = false; b.textContent = 'Gửi file này'; toast('Không gửi được tới máy chủ.', true); });
  };
  $('follow').onchange = function () { if (this.checked) { S.seq = -1; pollPipeline(); } };

  // ---------------------------------------------------------------- BƯỚC B: kết quả
  function loadDetail(r) {
    var key = r.id + '|' + (S.cal && S.cal.created_at);
    if (S.details[key] || S.details[key] === 0) return S.details[key] ? Promise.resolve(S.details[key]) : null;
    S.details[key] = 0;
    return api('/api/frames/' + r.id).then(function (j) { if (j.ok) { S.details[key] = j.frame; renderShown(); } else delete S.details[key]; });
  }
  function kpi(label, val) { return '<div class="kpi"><span>' + label + '</span><b>' + val + '</b></div>'; }
  function renderShown() {
    var r = shownRec();
    renderFlow(r);
    if (S.tab !== 'b') return;
    var st = r ? r.steps : null;
    var show2 = r && S.revealed >= 2 && st[1].status === 'ok' && r.has_original;
    var show3 = r && S.revealed >= 3 && st[2].status === 'ok' && r.has_ai;
    var show4 = r && S.revealed >= 4 && isFinal(r);
    setImg('img-o', 'img-o-ph', show2 ? img(r.id, 'original') : null, r && !show2 && r.status === 'rejected' ? 'Ảnh bị từ chối, không lưu' : 'Chưa có');
    setImg('img-a', 'img-a-ph', show3 ? img(r.id, 'ai') : null, r && st && st[2].status === 'fail' ? 'AI không phân tích (ảnh bị loại)' : (r && S.revealed >= 3 && st[2].status === 'running' ? 'AI đang phân tích…' : 'Chưa có'));
    var d = r && isFinal(r) ? (S.details[r.id + '|' + (S.cal && S.cal.created_at)] || null) : null;
    if (r && isFinal(r) && !d) loadDetail(r);
    // chỉ số
    var k = '';
    if (r && r.status === 'rejected') k = '<div class="err" style="grid-column:1/-1"><b>Máy chủ từ chối ảnh:</b> ' + esc(r.reason) + '</div>';
    else if (r && r.status === 'too_dark') k = '<div class="err" style="grid-column:1/-1"><b>Ảnh bị loại ở bước AI:</b> ' + esc(r.reason) + ' (độ sáng ' + fmt(r.brightness, 0) + ')</div>';
    else if (show3) {
      k += kpi('Mức rác', '<span class="lvl ' + r.level + '">' + esc(r.level_label) + '</span>');
      k += kpi('Tỉ lệ rác trong ảnh', fmt(r.waste_pct) + ' %');
      k += kpi('Số vùng rác', r.n_regions != null ? r.n_regions : (d ? d.n_regions : '—'));
      k += kpi('Tổng diện tích rác', show4 && d && d.map && d.map.placed ? areaTxt(d.map.total_m2) : '…');
      k += kpi('Độ tin cậy AI (TB)', r.mean_conf == null ? '—' : fmt(r.mean_conf));
      k += kpi('Độ sáng ảnh', fmt(r.brightness, 0) + ' / 40');
      k += kpi('Giờ máy chủ nhận', hms(r.received_at));
      k += kpi('Thời gian xử lý', (r.total_ms ? fmt(r.total_ms / 1000, 1) + ' s' : '…') + (r.inference_ms ? ' (AI ' + fmt(r.inference_ms / 1000, 1) + ' s)' : ''));
      k += kpi('Hiệu chỉnh', S.cal ? (S.cal.mode === 'aruco' ? 'Bảng ArUco' : 'Giả định') : 'chưa');
      k += '<div class="hint" style="grid-column:1/-1">Kết quả là ước tính của AI; model còn bỏ sót rác (Recall 0,357 trên bộ kiểm tra).</div>';
    }
    $('kpis').innerHTML = k;
    // vùng rác + bản đồ
    frameLayerB && frameLayerB.clearLayers(); regionMarkers = {};
    var msg = $('map-msg'); msg.hidden = true;
    var rg = '';
    if (show4 && d && d.map) {
      if (!d.map.placed) { msg.hidden = false; msg.textContent = 'Chưa đặt lên bản đồ: ' + d.map.reason; }
      else {
        if (d.map.mode === 'assumed') { msg.hidden = false; msg.textContent = 'Hiệu chỉnh giả định: vị trí và diện tích là ước lượng.'; }
        d.map.regions.forEach(function (g) {
          var html = '<b>Vùng ' + g.num + '</b><br>Diện tích: ' + areaTxt(g.area_m2) + '<br>Cách camera: ' + fmt(g.dist_m, 1) + ' m<br>Vị trí: ' + g.center[0].toFixed(6) + ', ' + g.center[1].toFixed(6);
          var poly = L.polygon(g.ring, { color: '#b91c1c', weight: 2, fillColor: '#ef4444', fillOpacity: 0.5 }).addTo(frameLayerB).bindPopup(html);
          var lab = L.marker(g.center, { icon: L.divIcon({ className: '', html: '<div class="rlabel">' + g.num + '</div>', iconSize: [22, 22], iconAnchor: [11, 11] }) }).addTo(frameLayerB).bindPopup(html);
          regionMarkers[g.num] = lab;
        });
        rg = '<h3>Vị trí và diện tích từng vùng rác (số khớp với ảnh AI)</h3>' + (d.map.regions.length ? '<table><thead><tr><th>#</th><th>Diện tích</th><th>Cách camera</th><th>Toạ độ (vĩ độ, kinh độ)</th></tr></thead><tbody>' +
          d.map.regions.map(function (g) { return '<tr class="click" data-num="' + g.num + '"><td><span class="rnum">' + g.num + '</span></td><td>' + areaTxt(g.area_m2) + '</td><td>' + fmt(g.dist_m, 1) + ' m</td><td>' + g.center[0].toFixed(6) + ', ' + g.center[1].toFixed(6) + '</td></tr>'; }).join('') + '</tbody></table>'
          : '<div class="hint">Không có vùng rác nào đặt lên bản đồ.</div>') +
          (d.map.board_regions_dropped && d.map.board_regions_dropped.length ? '<div class="hint">Đã bỏ vùng ' + d.map.board_regions_dropped.join(', ') + ' (nằm trên tờ bảng ArUco).</div>' : '');
      }
    }
    $('regions').innerHTML = rg;
    Array.prototype.forEach.call($('regions').querySelectorAll('tr.click'), function (tr) {
      tr.onclick = function () { var m = regionMarkers[tr.getAttribute('data-num')]; if (m) { mapB.setView(m.getLatLng(), Math.max(mapB.getZoom(), 21)); m.openPopup(); } };
    });
    markHist();
  }
  function setImg(id, ph, src, phText) {
    var im = $(id), p = $(ph);
    if (src) { if (im.getAttribute('src') !== src) im.src = src; im.hidden = false; p.hidden = true; }
    else { im.hidden = true; im.removeAttribute('src'); p.hidden = false; p.textContent = phText; }
  }

  // ---------------------------------------------------------------- lịch sử
  function loadHistory() {
    S.histAt = Date.now();
    api('/api/frames?limit=30').then(function (j) {
      if (!j.ok) return;
      $('hist').innerHTML = j.frames.map(function (f) {
        var tag = f.source === 'upload' ? '<span class="tag up">giám khảo</span>' : '';
        var st = f.status === 'ok' ? '<span class="tag ok">' + esc(f.level_label || 'ok') + ' · ' + (f.n_regions || 0) + ' vùng</span>' : '<span class="tag fail">' + (f.status === 'too_dark' ? 'quá tối' : 'bị từ chối') + '</span>';
        var pic = f.has_original ? '<img alt="" loading="lazy" src="' + img(f.id, f.has_ai ? 'ai' : 'original') + '">' : '<div class="noimg">' + esc(f.reason || '') + '</div>';
        return '<div class="hitem" data-id="' + f.id + '">' + pic + '<div>' + hms(f.received_at) + ' ' + tag + '</div>' + st + '</div>';
      }).join('') || '<div class="hint">Chưa có ảnh.</div>';
      S.hist = j.frames;
      Array.prototype.forEach.call($('hist').querySelectorAll('.hitem'), function (el) {
        el.onclick = function () {
          var id = el.getAttribute('data-id'); $('follow').checked = false;
          S.shownId = id; S.revealed = 4;
          var inLive = S.live.some(function (r) { return r.id === id; });
          if (inLive) { S.histRec = null; renderShown(); return; }
          api('/api/frames/' + id).then(function (k) { if (k.ok) { S.histRec = k.frame; S.details[id + '|' + (S.cal && S.cal.created_at)] = k.frame; renderShown(); } });
        };
      });
      markHist();
    });
  }
  function markHist() { Array.prototype.forEach.call(document.querySelectorAll('.hitem'), function (el) { el.classList.toggle('sel', el.getAttribute('data-id') === S.shownId); }); }

  // ---------------------------------------------------------------- phóng ảnh
  function bindZoom(el, cap) { if (el) el.onclick = function () { $('lb-img').src = el.src; $('lb-cap').textContent = cap; $('lb').hidden = false; }; }
  bindZoom($('img-o'), 'Ảnh gốc từ camera'); bindZoom($('img-a'), 'Ảnh AI phân tích: vùng đỏ là rác, số khớp với bản đồ'); bindZoom($('a-latest'), 'Ảnh mới nhất từ camera');
  $('lb-x').onclick = function () { $('lb').hidden = true; };
  $('lb').onclick = function (e) { if (e.target === $('lb')) $('lb').hidden = true; };
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') $('lb').hidden = true; });

  // ---------------------------------------------------------------- khởi động
  S.tab = 'a';
  renderFlow(null);
  refreshState().then(function () { renderCalSummary(); if (S.cal) { var p = S.cal.marker_latlon; } });
  setInterval(refreshState, 3000);
  setInterval(pollPipeline, 700);
  pollPipeline(); loadHistory();
  window.__cs = { S: S, mapA: mapA, getMapB: function () { return mapB; } };   // chỉ để kiểm thử tự động
})();
