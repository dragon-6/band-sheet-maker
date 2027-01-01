const NAMES = {original: '원곡', drums: '드럼', bass: '베이스', vocals: '보컬', guitar: '기타', piano: '피아노', other: '그 외'};
const COLORS = {original: '#6b7280', drums: '#dc2626', bass: '#7c3aed', vocals: '#db2777', guitar: '#ea580c', piano: '#2563eb', other: '#059669'};
const $ = id => document.getElementById(id);

let ctx = null;
let current = null;
let tracks = [];
let duration = 0;
let playing = false, startCtxTime = 0, startPos = 0, sources = [];
let region = null, loopOn = false;
let pollTimer = null, loadToken = 0;
let drag = null;

function status(msg, isError) {
  $('status').textContent = msg;
  $('status').classList.toggle('error', !!isError);
}
function fmt(t) {
  if (!isFinite(t) || t < 0) t = 0;
  return Math.floor(t / 60) + ':' + String(Math.floor(t % 60)).padStart(2, '0');
}
function ensureCtx() {
  if (!ctx) {
    try { ctx = new AudioContext({sampleRate: 32000}); }
    catch (e) { ctx = new AudioContext(); }
  }
  if (ctx.state === 'suspended') ctx.resume();
}

/* ---------- 노래 목록 ---------- */
async function refreshJobs() {
  const list = await (await fetch('/api/jobs')).json();
  const box = $('jobList');
  box.innerHTML = '';
  if (!list.length) box.innerHTML = '<div class="hint">아직 없어요</div>';
  list.forEach(job => {
    const div = document.createElement('div');
    div.className = 'job' + (current && current.id === job.id ? ' active' : '');
    const st = job.status === 'done' ? '' : job.status === 'error' ? '⚠️ 실패' : Math.round(job.progress * 100) + '%';
    div.innerHTML = `<span class="name"></span><span class="st">${st}</span><button class="del" title="지우기">✕</button>`;
    div.querySelector('.name').textContent = job.name;
    div.onclick = () => openJob(job.id);
    div.querySelector('.del').onclick = async e => {
      e.stopPropagation();
      if (!confirm(`"${job.name}"을(를) 지울까요? 분리된 파일도 함께 지워져요.`)) return;
      const r = await fetch('/api/jobs/' + job.id, {method: 'DELETE'});
      if (!r.ok) { status((await r.json()).detail || '지울 수 없어요', true); return; }
      if (current && current.id === job.id) closeJob();
      refreshJobs();
    };
    box.appendChild(div);
  });
  return list;
}

async function upload(file) {
  if (!file) return;
  status(`"${file.name}" 올리는 중...`);
  const fd = new FormData();
  fd.append('file', file);
  const r = await fetch('/api/jobs', {method: 'POST', body: fd});
  if (!r.ok) { status('파일을 올리지 못했어요.', true); return; }
  const info = await r.json();
  await openJob(info.id);
  refreshJobs();
}

function closeJob() {
  stopPlayback();
  clearInterval(pollTimer);
  current = null;
  $('mixer').hidden = true;
  $('progressBox').hidden = true;
  $('drop').hidden = false;
}

async function openJob(id) {
  stopPlayback();
  clearInterval(pollTimer);
  const info = await (await fetch('/api/jobs/' + id)).json();
  current = info;
  $('drop').hidden = true;
  refreshJobs();
  if (info.status === 'done') {
    $('progressBox').hidden = true;
    loadMixer(info);
  } else {
    $('mixer').hidden = true;
    showProgress(info);
    if (info.status !== 'error') pollTimer = setInterval(poll, 1000);
  }
}

async function poll() {
  if (!current) return;
  const info = await (await fetch('/api/jobs/' + current.id)).json();
  if (!current || info.id !== current.id) return;
  current = info;
  showProgress(info);
  if (info.status === 'done' || info.status === 'error') {
    clearInterval(pollTimer);
    refreshJobs();
    if (info.status === 'done') { location.href = '/drums?job=' + encodeURIComponent(info.id); return; }
  }
}

function showProgress(info) {
  $('progressBox').hidden = false;
  if (info.status === 'error') {
    $('progressTitle').textContent = `"${info.name}" 분리 실패`;
    $('progressFill').style.width = '0';
    $('progressMsg').textContent = info.message;
    status('분리하지 못했어요. 아래 메시지를 확인해주세요.', true);
    return;
  }
  $('progressTitle').textContent = `"${info.name}" 악기 분리하고 드럼 악보 만드는 중`;
  $('progressFill').style.width = Math.round(info.progress * 100) + '%';
  const msg = info.status === 'queued' ? '앞 작업이 끝나길 기다리는 중' : info.message;
  $('progressMsg').textContent = `${msg} · ${Math.round(info.progress * 100)}%`;
  status('분리하는 동안 다른 일을 하셔도 돼요. 끝나면 자동으로 열려요.');
}

/* ---------- 믹서 ---------- */
async function loadMixer(info) {
  const token = ++loadToken;
  ensureCtx();
  $('mixer').hidden = false;
  $('songTitle').innerHTML = '';
  $('songTitle').append(info.name + ' ');
  const dl = document.createElement('a');
  dl.className = 'btn primary'; dl.href = '/drums?job=' + encodeURIComponent(info.id); dl.textContent = '🥁 드럼 악보 보기';
  dl.style.marginLeft = '8px'; dl.style.textDecoration = 'none';
  $('songTitle').appendChild(dl);
  $('tracks').innerHTML = '';
  tracks = [];
  region = null; loopOn = false; startPos = 0; duration = 0;
  const ids = ['original'].concat(info.stems);
  ids.forEach(id => tracks.push(makeTrack(info, id)));
  const overlay = document.createElement('div');
  overlay.id = 'overlay';
  overlay.innerHTML = '<div id="region"></div><div id="playhead"></div>';
  $('tracks').appendChild(overlay);
  updateRegionUI();
  status('악기별 소리 불러오는 중...');
  for (const t of tracks) {
    const ab = await (await fetch(`/api/jobs/${info.id}/audio/${t.id}.mp3`)).arrayBuffer();
    const buf = await ctx.decodeAudioData(ab);
    if (token !== loadToken) return;
    t.buffer = buf;
    duration = Math.max(duration, buf.duration);
    t.peaks = null;
    drawWave(t);
  }
  applyGains();
  status('준비 완료! 원곡은 꺼져 있어요. 듣고 싶은 악기만 켜거나 🎧로 하나만 들어보세요.');
}

function makeTrack(info, id) {
  const t = {id, buffer: null, mute: id === 'original', solo: false, vol: 1, peaks: null};
  t.gain = ctx.createGain();
  t.gain.connect(ctx.destination);
  const row = document.createElement('div');
  row.className = 'track';
  row.innerHTML = `
    <div class="ctrl">
      <span class="label"><span class="dot" style="background:${COLORS[id]}"></span>${NAMES[id]}</span>
      <button class="mute" title="끄기">🔇</button>
      <button class="solo" title="이 악기만 듣기">🎧</button>
      <input type="range" min="0" max="1.5" step="0.05" value="1" title="볼륨">
      <a href="/api/jobs/${info.id}/audio/${id}.mp3" download="${safeName(info.name + ' ' + NAMES[id])}.mp3" title="이 파트 mp3로 받기">⬇</a>
    </div>
    <canvas></canvas>`;
  t.row = row;
  t.canvas = row.querySelector('canvas');
  row.querySelector('.mute').onclick = () => { t.mute = !t.mute; applyGains(); };
  row.querySelector('.solo').onclick = () => { t.solo = !t.solo; if (t.solo) t.mute = false; applyGains(); };
  row.querySelector('input').oninput = e => { t.vol = +e.target.value; applyGains(); };
  t.canvas.addEventListener('mousedown', startDrag);
  $('tracks').appendChild(row);
  return t;
}

function audible(t) {
  const anySolo = tracks.some(x => x.solo);
  if (t.mute) return 0;
  if (anySolo && !t.solo) return 0;
  return t.vol;
}
function applyGains() {
  tracks.forEach(t => {
    const g = audible(t);
    t.gain.gain.setTargetAtTime(g, ctx.currentTime, 0.02);
    t.row.classList.toggle('off', g === 0);
    t.row.querySelector('.mute').classList.toggle('on', t.mute);
    t.row.querySelector('.solo').classList.toggle('on', t.solo);
  });
}

function drawWave(t) {
  const c = t.canvas, dpr = window.devicePixelRatio || 1;
  const w = c.clientWidth, h = c.clientHeight;
  if (!w || !t.buffer) return;
  c.width = w * dpr; c.height = h * dpr;
  const g = c.getContext('2d');
  g.scale(dpr, dpr);
  g.clearRect(0, 0, w, h);
  if (!t.peaks || t.peaks.length !== w) {
    const data = t.buffer.getChannelData(0);
    const total = duration * t.buffer.sampleRate;
    t.peaks = new Float32Array(w);
    for (let x = 0; x < w; x++) {
      const a = Math.floor(x / w * total), b = Math.min(data.length, Math.floor((x + 1) / w * total));
      let m = 0;
      for (let i = a; i < b; i += 4) { const v = Math.abs(data[i]); if (v > m) m = v; }
      t.peaks[x] = m;
    }
  }
  g.fillStyle = COLORS[t.id];
  for (let x = 0; x < w; x++) {
    const v = Math.min(1, t.peaks[x] * 1.2) * (h / 2 - 2);
    g.fillRect(x, h / 2 - v, 1, Math.max(1, v * 2));
  }
}
function redrawAll() { tracks.forEach(t => { t.peaks = null; drawWave(t); }); }

/* ---------- 재생 ---------- */
function position() {
  if (!playing) return startPos;
  let p = startPos + Math.max(0, ctx.currentTime - startCtxTime);
  if (loopOn && region && p >= region.b) p = region.a + (p - region.a) % (region.b - region.a);
  return Math.min(p, duration);
}
function play() {
  if (!tracks.length || !duration) return;
  ensureCtx();
  let pos = startPos;
  if (loopOn && region && (pos < region.a || pos >= region.b)) pos = region.a;
  if (pos >= duration) pos = 0;
  startCtxTime = ctx.currentTime + 0.05;
  sources = [];
  tracks.forEach(t => {
    if (!t.buffer) return;
    const s = ctx.createBufferSource();
    s.buffer = t.buffer;
    if (loopOn && region) { s.loop = true; s.loopStart = region.a; s.loopEnd = region.b; }
    s.connect(t.gain);
    s.start(startCtxTime, pos);
    sources.push(s);
  });
  startPos = pos;
  playing = true;
  $('btnPlay').textContent = '⏸';
}
function stopPlayback() {
  if (playing) startPos = position();
  sources.forEach(s => { try { s.stop(); } catch (e) {} });
  sources = [];
  playing = false;
  $('btnPlay').textContent = '▶';
}
function seek(t) {
  const was = playing;
  stopPlayback();
  startPos = Math.max(0, Math.min(duration, t));
  if (was) play();
}
function restartIfPlaying() {
  if (playing) seek(position());
}

/* ---------- 구간 선택 ---------- */
function timeAtX(clientX) {
  const r = tracks[0].canvas.getBoundingClientRect();
  return Math.max(0, Math.min(1, (clientX - r.left) / r.width)) * duration;
}
function startDrag(e) {
  if (!duration) return;
  drag = {x: e.clientX, t: timeAtX(e.clientX), moved: false};
  e.preventDefault();
}
window.addEventListener('mousemove', e => {
  if (!drag) return;
  if (Math.abs(e.clientX - drag.x) > 4) drag.moved = true;
  if (drag.moved) {
    const t = timeAtX(e.clientX);
    region = {a: Math.min(drag.t, t), b: Math.max(drag.t, t)};
    updateRegionUI();
  }
});
window.addEventListener('mouseup', () => {
  if (!drag) return;
  if (!drag.moved) {
    if (region && (drag.t < region.a || drag.t > region.b)) {
      region = null; loopOn = false;
      updateRegionUI();
    }
    seek(drag.t);
  } else if (region && region.b - region.a > 0.2) {
    loopOn = true;
    updateRegionUI();
    seek(region.a);
  } else {
    region = null;
    updateRegionUI();
  }
  drag = null;
});
function updateRegionUI() {
  const r = $('region');
  if (r) {
    if (region && duration) {
      r.style.display = 'block';
      r.style.left = (region.a / duration * 100) + '%';
      r.style.width = ((region.b - region.a) / duration * 100) + '%';
    } else r.style.display = 'none';
  }
  $('btnLoop').classList.toggle('on', loopOn && !!region);
  $('regionLabel').textContent = region ? `선택: ${fmt(region.a)} ~ ${fmt(region.b)} (${(region.b - region.a).toFixed(1)}초)` : '';
}
$('btnLoop').onclick = () => {
  if (!region) { status('먼저 파형을 드래그해서 구간을 선택해주세요.'); return; }
  loopOn = !loopOn;
  updateRegionUI();
  restartIfPlaying();
};
$('btnClear').onclick = () => {
  region = null; loopOn = false;
  updateRegionUI();
  restartIfPlaying();
};

/* ---------- 구간 저장 ---------- */
function safeName(s) {
  return s.replace(/[^\p{L}\p{N} ._-]/gu, '').replace(/\s+/g, ' ').trim() || 'audio';
}
$('btnExport').onclick = async () => {
  if (!duration) return;
  const on = tracks.filter(t => t.buffer && audible(t) > 0);
  if (!on.length) { status('켜져 있는 악기가 없어요.', true); return; }
  const a = region ? region.a : 0, b = region ? region.b : duration;
  const sr = ctx.sampleRate, len = Math.ceil((b - a) * sr);
  status('저장할 파일 만드는 중...');
  const off = new OfflineAudioContext(2, len, sr);
  on.forEach(t => {
    const s = off.createBufferSource();
    s.buffer = t.buffer;
    const g = off.createGain();
    g.gain.value = audible(t);
    s.connect(g); g.connect(off.destination);
    s.start(0, a, b - a);
  });
  const out = await off.startRendering();
  const parts = on.length === tracks.length - 1 && !on.some(t => t.id === 'original') ? '전체' : on.map(t => NAMES[t.id]).join(' ');
  const name = safeName(`${current.name} ${parts} ${fmt(a).replace(':', '-')}_${fmt(b).replace(':', '-')}`) + '.wav';
  const blob = new Blob([wavBytes(out)], {type: 'audio/wav'});
  const link = document.createElement('a');
  link.href = URL.createObjectURL(blob);
  link.download = name;
  document.body.appendChild(link); link.click(); link.remove();
  status(`"${name}" 저장했어요.`);
};
function wavBytes(buf) {
  const ch = buf.numberOfChannels, sr = buf.sampleRate, n = buf.length;
  const size = 44 + n * ch * 2, ab = new ArrayBuffer(size), v = new DataView(ab);
  const ws = (o, s) => { for (let i = 0; i < s.length; i++) v.setUint8(o + i, s.charCodeAt(i)); };
  ws(0, 'RIFF'); v.setUint32(4, size - 8, true); ws(8, 'WAVE'); ws(12, 'fmt ');
  v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, ch, true);
  v.setUint32(24, sr, true); v.setUint32(28, sr * ch * 2, true); v.setUint16(32, ch * 2, true); v.setUint16(34, 16, true);
  ws(36, 'data'); v.setUint32(40, n * ch * 2, true);
  const chans = [];
  for (let c = 0; c < ch; c++) chans.push(buf.getChannelData(c));
  let o = 44;
  for (let i = 0; i < n; i++) {
    for (let c = 0; c < ch; c++) {
      const s = Math.max(-1, Math.min(1, chans[c][i]));
      v.setInt16(o, s < 0 ? s * 0x8000 : s * 0x7fff, true);
      o += 2;
    }
  }
  return ab;
}

/* ---------- 화면 갱신 / 입력 ---------- */
function frame() {
  if (duration) {
    let p = position();
    if (playing && !(loopOn && region) && p >= duration) { stopPlayback(); startPos = 0; p = 0; }
    $('time').textContent = `${fmt(p)} / ${fmt(duration)}`;
    const ph = $('playhead');
    if (ph) ph.style.left = (p / duration * 100) + '%';
  }
  requestAnimationFrame(frame);
}
$('btnPlay').onclick = () => playing ? stopPlayback() : play();
$('btnStart').onclick = () => seek(loopOn && region ? region.a : 0);
document.addEventListener('keydown', e => {
  const tag = (e.target.tagName || '').toLowerCase();
  if (tag === 'input' || tag === 'textarea') return;
  if (e.code === 'Space' && duration) { e.preventDefault(); playing ? stopPlayback() : play(); }
});
$('fileInput').onchange = e => { upload(e.target.files[0]); e.target.value = ''; };
$('drop').onclick = () => $('fileInput').click();
window.addEventListener('dragover', e => { e.preventDefault(); document.body.classList.add('dragging'); });
window.addEventListener('dragleave', e => { if (!e.relatedTarget) document.body.classList.remove('dragging'); });
window.addEventListener('drop', e => {
  e.preventDefault();
  document.body.classList.remove('dragging');
  upload(e.dataTransfer.files[0]);
});
window.addEventListener('resize', redrawAll);

refreshJobs();
requestAnimationFrame(frame);

/* 주소에 ?job=ID 가 있으면 그 노래를 바로 열기 */
(function () {
  const id = new URLSearchParams(location.search).get('job');
  if (id) openJob(id);
})();
