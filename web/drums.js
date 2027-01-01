/* 드럼 악보 화면: drums.json(타격 시각 + 박) → 박마다 격자에 맞추기 → 마디 → SVG 악보 */
'use strict';
const $ = s => document.querySelector(s);
const JOB = new URLSearchParams(location.search).get('job');

// 악보 위치: step 0 = 맨 아래 줄(E4), 1칸 = 반 칸
const INST = {
  crash:     {step: 10, head: 'x', v: 1, name: '크래시'},
  hh_closed: {step: 9,  head: 'x', v: 1, name: '하이햇'},
  hh_open:   {step: 9,  head: 'x', v: 1, name: '오픈 하이햇', open: true},
  ride:      {step: 8,  head: 'x', v: 1, name: '라이드'},
  tom_high:  {step: 7,  head: 'n', v: 1, name: '하이 탐'},
  tom_mid:   {step: 6,  head: 'n', v: 1, name: '미드 탐'},
  snare:     {step: 5,  head: 'n', v: 1, name: '스네어'},
  tom_floor: {step: 3,  head: 'n', v: 1, name: '플로어 탐'},
  kick:      {step: 1,  head: 'n', v: 2, name: '킥'},
  hh_pedal:  {step: -1, head: 'x', v: 2, name: '하이햇 페달'},
};
const VW = 1000, TOP = 80, GAP = 10, BOT = TOP + 4 * GAP, H = 178;
const yOf = step => BOT - step * 5;
const BEAT_W = {1: 1, 2: 1, 3: 1.15, 4: 1.25, 6: 1.6, 8: 1.9};
// 이보다 약하게 잡힌 스네어는 '고스트 노트'로 본다. 진짜 살살 친 음일 때도 있지만
// 다른 악기 소리가 스네어로 잘못 잡힌 경우도 많아서, 기본은 숨기고 버튼으로 괄호 표시.
const GHOST_V = 0.6;

const S = {info: null, data: null, meter: 4, shift: 0, tempo: 1, view: 'two', src: 'original', rate: 1, ghosts: false,
           B: [], beats: [], measures: [], lines: [], layout: [], perLine: 4, curM: -1, curB: -1, shownLine: -1};
const A = $('#audio');
const ICON_PLAY = '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M7 4.5v15l13-7.5z"/></svg>';
const ICON_PAUSE = '<svg viewBox="0 0 24 24" fill="currentColor"><rect x="6" y="5" width="4" height="14" rx="1"/><rect x="14" y="5" width="4" height="14" rx="1"/></svg>';

/* ---------------- 시작 / 진행 상황 ---------------- */
function fmt(t) { t = Math.max(0, t || 0); return Math.floor(t / 60) + ':' + String(Math.floor(t % 60)).padStart(2, '0'); }
function store() { try { return window.localStorage; } catch (e) { return null; } }
// 박자·마디 시작·빠르기 설정은 그 채보 결과에만 맞으므로, 다시 채보하면(결과가 바뀌면) 버린다
function dataSig() { const d = S.data; return d ? `${d.bpm}|${d.beats.length}|${d.events.length}` : ''; }
function saveSettings() { const s = store(); if (!s) return; try { s.setItem('drums:' + JOB, JSON.stringify({sig: dataSig(), meter: S.meter, shift: S.shift, tempo: S.tempo, view: S.view, ghosts: S.ghosts})); } catch (e) {} }
function loadSettings() {
  const s = store(); if (!s) return;
  try {
    const o = JSON.parse(s.getItem('drums:' + JOB) || '{}');
    if (o.view) S.view = o.view;
    S.ghosts = !!o.ghosts;
    if (o.sig && o.sig === dataSig()) { S.meter = o.meter || 4; S.shift = o.shift || 0; S.tempo = o.tempo || 1; }
    else { S.meter = S.data.meter || 4; S.shift = 0; S.tempo = 1; }
  } catch (e) {}
}

async function boot() {
  if (!JOB) { location.href = '/'; return; }
  $('#mixerLink').href = '/?job=' + encodeURIComponent(JOB);
  $('#playBtn').innerHTML = ICON_PLAY;
  let info;
  try { info = await (await fetch('/api/jobs/' + JOB)).json(); } catch (e) { showMsg('노래 정보를 불러오지 못했어요.'); return; }
  S.info = info;
  $('#title').textContent = info.name || '드럼 악보';
  document.title = (info.name || '') + ' · 드럼 악보';
  if (info.status === 'done' && await tryLoad()) return;
  showProgress(info);
}
function showMsg(m) { $('#progress').hidden = false; $('#pTitle').textContent = m; }
function showProgress(info) {
  $('#progress').hidden = false; $('#main').hidden = true;
  const running = info.status === 'queued' || info.status === 'running';
  $('#makeBtn').hidden = running;
  if (info.status === 'error') {
    $('#pTitle').textContent = '만들지 못했어요';
    $('#pFill').style.width = '0';
    $('#pMsg').textContent = info.message || '';
    $('#makeBtn').textContent = '다시 해보기';
    return;
  }
  if (!running) {
    $('#pTitle').textContent = '이 노래는 아직 드럼 악보가 없어요';
    $('#pFill').style.width = '0';
    $('#pMsg').textContent = '악기 분리는 끝나 있어요. 드럼 트랙으로 악보를 만들어 볼게요 (보통 몇십 초).';
    return;
  }
  $('#pTitle').textContent = info.drums === 'running' || info.drums === 'queued' ? '드럼 악보 만드는 중' : '악기 분리하고 드럼 악보 만드는 중';
  $('#pFill').style.width = Math.round((info.progress || 0) * 100) + '%';
  $('#pMsg').textContent = (info.status === 'queued' ? '앞 작업이 끝나길 기다리는 중' : info.message) + ' · ' + Math.round((info.progress || 0) * 100) + '%';
  setTimeout(poll, 1000);
}
async function poll() {
  const info = await (await fetch('/api/jobs/' + JOB)).json();
  S.info = info;
  if (info.status === 'done' && await tryLoad()) return;
  showProgress(info);
}
$('#makeBtn').onclick = async () => {
  const r = await fetch(`/api/jobs/${JOB}/drums`, {method: 'POST'});
  const info = await r.json();
  if (!r.ok) { $('#pMsg').textContent = info.detail || '시작하지 못했어요'; return; }
  showProgress(info);
};

async function tryLoad() {
  const r = await fetch(`/api/jobs/${JOB}/drums.json`);
  if (!r.ok) return false;
  S.data = await r.json();
  S.data.events.sort((a, b) => a.t - b.t);
  loadSettings();
  $('#progress').hidden = true; $('#main').hidden = false;
  const has = async s => (await fetch(`/api/jobs/${JOB}/audio/${s}.mp3`, {method: 'HEAD'})).ok;
  const [hd, hn] = await Promise.all([has('drums'), has('nodrums')]);
  document.querySelector('#srcSeg [data-s=drums]').hidden = !hd;
  document.querySelector('#srcSeg [data-s=nodrums]').hidden = !hn;
  A.preservesPitch = true; A.mozPreservesPitch = true; A.webkitPreservesPitch = true;
  A.src = `/api/jobs/${JOB}/audio/original.mp3`;
  syncControls();
  rebuild();
  return true;
}

/* ---------------- 박 · 격자 · 마디 ---------------- */
function nearestIdx(arr, t) { let lo = 0, hi = arr.length - 1; while (lo < hi) { const m = (lo + hi) >> 1; if (arr[m] < t) lo = m + 1; else hi = m; } return (lo > 0 && Math.abs(arr[lo - 1] - t) < Math.abs(arr[lo] - t)) ? lo - 1 : lo; }
function lastLE(arr, t) { let lo = 0, hi = arr.length - 1, ans = -1; while (lo <= hi) { const m = (lo + hi) >> 1; if (arr[m] <= t) { ans = m; lo = m + 1; } else hi = m - 1; } return ans; }

function makeBeats() {
  const d = S.data, T0 = d.beats[Math.min(d.downbeat, d.beats.length - 1)] ?? 0;
  let B = d.beats.slice();
  if (S.tempo === 2) { const nb = []; for (let i = 0; i < B.length; i++) { nb.push(B[i]); if (i + 1 < B.length) nb.push((B[i] + B[i + 1]) / 2); } B = nb; }
  if (S.tempo === 0.5) { const k = nearestIdx(B, T0) % 2; B = B.filter((_, i) => i % 2 === k); }
  if (B.length < 2) B = [0, 0.5];
  const ev = d.events;
  // 앞뒤로 박 늘려서 모든 타격이 들어가게
  const d0 = B[1] - B[0];
  while (ev.length && B[0] > ev[0].t + 0.04 && B[0] - d0 > -d0 * 0.5) B.unshift(B[0] - d0);
  const d1 = B[B.length - 1] - B[B.length - 2];
  const endT = Math.max(ev.length ? ev[ev.length - 1].t : 0, 0);
  while (B[B.length - 1] <= endT) B.push(B[B.length - 1] + d1);
  // 마디 첫 박
  let phase = ((nearestIdx(B, T0) + S.shift) % S.meter + S.meter) % S.meter;
  // 마지막 마디 채우기 (+ 끝 경계 1개)
  const full = n => (n - phase) % S.meter === 0;
  let nb = B.length - 1;
  while (!full(nb) || nb <= phase) { B.push(B[B.length - 1] + d1); nb++; }
  return {B, phase};
}

function chooseDiv(fr, dur) {
  if (!fr.length) return 1;
  for (const d of [1, 2, 4, 3, 8, 6]) {
    const lim = Math.min(0.045, 0.3 * dur / d);
    if (fr.every(f => Math.abs(f * d - Math.round(f * d)) / d * dur <= lim)) return d;
  }
  let best = 4, be = 1e9;
  for (const d of [4, 8, 6, 3]) { const e = fr.reduce((a, f) => a + Math.abs(f * d - Math.round(f * d)) / d, 0); if (e < be) { be = e; best = d; } }
  return best;
}

function quantize(B) {
  const nb = B.length - 1, per = Array.from({length: nb}, () => []);
  let i = 0;
  for (const e of S.data.events) {
    if (e.t < B[0] - 0.1) continue;
    if (e.i === 'snare' && e.v < GHOST_V && !S.ghosts) continue;
    while (i + 1 < nb && B[i + 1] <= e.t + 0.035) i++;
    if (e.t > B[nb]) break;
    per[i].push(e);
  }
  const beats = per.map((es, k) => {
    const dur = B[k + 1] - B[k];
    const fr = es.map(e => Math.max(0, (e.t - B[k]) / dur));
    return {k, t: B[k], dur, div: chooseDiv(fr, dur), fr, es, slots: new Map()};
  });
  const put = (bt, pos, e) => {
    let s = bt.slots.get(pos);
    if (!s) { s = {ins: new Set(), ghost: new Set()}; bt.slots.set(pos, s); }
    s.ins.add(e.i);
    if (e.i === 'snare' && e.v < GHOST_V) s.ghost.add('snare'); else if (e.i === 'snare') s.strong = true;
  };
  beats.forEach(bt => bt.es.forEach((e, j) => {
    const q = Math.round(bt.fr[j] * bt.div);
    if (q >= bt.div) { if (beats[bt.k + 1]) put(beats[bt.k + 1], 0, e); }
    else put(bt, q, e);
  }));
  for (const bt of beats) for (const s of bt.slots.values()) {
    if (s.ins.has('hh_open')) s.ins.delete('hh_closed');
    if (s.strong) s.ghost.delete('snare');
  }
  return beats;
}

function rebuild() {
  const {B, phase} = makeBeats();
  S.B = B;
  S.beats = quantize(B);
  S.measures = [];
  let k = 0;
  if (phase > 0) { S.measures.push({beats: S.beats.slice(0, phase).map(b => b.k), pickup: true}); k = phase; }
  while (k < S.beats.length) { S.measures.push({beats: S.beats.slice(k, k + S.meter).map(b => b.k)}); k += S.meter; }
  S.measures.forEach((m, i) => { m.start = B[m.beats[0]]; m.end = B[m.beats[m.beats.length - 1] + 1]; m.idx = i;
    m.empty = m.beats.every(b => S.beats[b].slots.size === 0); });
  S.mStarts = S.measures.map(m => m.start);
  const secs = S.measures.length ? (S.measures[S.measures.length - 1].end - S.measures[0].start) : 0;
  const bpm = S.data.bpm * S.tempo;
  $('#bpm').textContent = '♩=' + Math.round(bpm);
  const cnt = {};
  S.data.events.forEach(e => { cnt[e.i] = (cnt[e.i] || 0) + 1; });
  const shown = S.data.events.filter(e => !(e.i === 'snare' && e.v < GHOST_V && !S.ghosts)).length;
  $('#sum').textContent = `${S.measures.filter(m => !m.pickup).length}마디 · 타격 ${shown}개` + (S.data.source === 'mix' ? ' · 원곡에서 바로 채보(드럼 분리 없음)' : '');
  layoutLines();
  S.curM = -1; S.shownLine = -1;
  renderSheet(true);
  tick(true);
}

/* ---------------- 줄 나누기 ---------------- */
function beatWeight(k) { return BEAT_W[S.beats[k].div] || 1.25; }
function layoutLines() {
  const w = $('#wrap').clientWidth || 1000;
  // 16분·32분이 많은 곡(또는 ÷2로 볼 때)은 한 줄에 마디를 줄여서 덜 빽빽하게
  const ws = S.beats.filter(b => b.slots.size).map(b => BEAT_W[b.div] || 1.25).sort((a, b) => a - b);
  const dense = ws.length && ws[Math.floor(ws.length * 0.6)] >= 1.6;
  S.perLine = w < 640 ? (dense ? 1 : 2) : (dense ? 2 : 4);
  S.lines = [];
  for (let i = 0; i < S.measures.length;) {
    const n = (i === 0 && S.measures[0].pickup) ? S.perLine + 1 : S.perLine;
    S.lines.push(S.measures.slice(i, i + n).map(m => m.idx)); i += n;
  }
  const weights = S.lines.map(l => l.reduce((a, mi) => a + S.measures[mi].beats.reduce((b, k) => b + beatWeight(k), 0) + 0.35, 0));
  const full = weights.slice(0, -1).sort((a, b) => a - b);
  const ref = full.length ? full[Math.floor(full.length / 2)] : (S.perLine * S.meter * 1.25 + S.perLine * 0.35);
  S.layout = [];
  S.lines.forEach((l, li) => {
    const xm = li === 0 ? 66 : 40, avail = VW - xm - 8;
    const scale = avail / Math.max(weights[li], ref * 0.92);
    let x = xm;
    l.forEach(mi => {
      const m = S.measures[mi], pad = 0.35 * scale, bx = [], bw = [];
      let xx = x + pad * 0.6;
      m.beats.forEach(k => { const ww = beatWeight(k) * scale; bx.push(xx); bw.push(ww); xx += ww; });
      const mw = xx - x + pad * 0.4;
      S.layout[mi] = {line: li, x, w: mw, bx, bw};
      x += mw;
    });
  });
}
const lineOf = mi => S.layout[mi] ? S.layout[mi].line : 0;

/* ---------------- 그리기 ---------------- */
function head(x, y, type, ghost) {
  let s = type === 'x'
    ? `<path d="M${x - 4.2} ${y - 4.2}L${x + 4.2} ${y + 4.2}M${x + 4.2} ${y - 4.2}L${x - 4.2} ${y + 4.2}" stroke="#111" stroke-width="1.7"/>`
    : `<ellipse cx="${x}" cy="${y}" rx="5.3" ry="3.9" transform="rotate(-20 ${x} ${y})" fill="#111"/>`;
  if (ghost) s += `<text x="${x - 10}" y="${y + 4}" font-size="12" fill="#111">(</text><text x="${x + 6.5}" y="${y + 4}" font-size="12" fill="#111">)</text>`;
  return s;
}
function quarterRest(x) { const y = TOP + 20; return `<path d="M${x - 2} ${y - 12}l5 6l-4 5l5 6c-4-2-7 0-4 5" stroke="#111" stroke-width="2.2" fill="none" stroke-linejoin="round"/>`; }
function flagRest(x, count) {
  const y = TOP + 20;
  let s = `<path d="M${x + 3} ${y - 8}L${x - 1 - count} ${y + 4 + count * 5}" stroke="#111" stroke-width="1.4"/>`;
  for (let i = 0; i < count; i++) s += `<circle cx="${x - 1 - i * 1.5}" cy="${y - 6 + i * 6}" r="2.1" fill="#111"/>`;
  return s;
}
function restsFor32(x, g32, step) {   // g32: 32분음표 단위 길이
  let s = '';
  for (const [u, c, dot] of [[6, 1, 1], [4, 1, 0], [3, 2, 1], [2, 2, 0], [1, 3, 0]]) {
    while (g32 >= u) { s += flagRest(x, c); if (dot) s += `<circle cx="${x + 6}" cy="${TOP + 15}" r="1.5" fill="#111"/>`; x += step; g32 -= u; }
  }
  return s;
}
function flag(x, y, up, count) {
  let s = '';
  for (let i = 0; i < count; i++) {
    const yy = up ? y + i * 6 : y - i * 6;
    s += up ? `<path d="M${x} ${yy}c0 6 9 8 8 17" stroke="#111" stroke-width="1.6" fill="none"/>`
            : `<path d="M${x} ${yy}c0 -6 9 -8 8 -17" stroke="#111" stroke-width="1.6" fill="none"/>`;
  }
  return s;
}
const BEAMS32 = {1: 3, 2: 2, 3: 2, 4: 1, 5: 1, 6: 1, 7: 1, 8: 0};

function beatVoice(bt, voice, bx, bw, measureEmpty) {
  const up = voice === 1, div = bt.div, tup = div === 3 || div === 6;
  let s = '';
  const notes = [];
  [...bt.slots.entries()].sort((a, b) => a[0] - b[0]).forEach(([pos, sl]) => {
    const ins = [...sl.ins].filter(n => INST[n] && INST[n].v === voice);
    if (ins.length) notes.push({pos, ins, ghost: sl.ghost});
  });
  const xAt = pos => bx + 7 + pos / div * (bw - 4);
  if (!notes.length) {
    if (up && !measureEmpty) s += quarterRest(bx + bw / 2 - 1);
    return s;
  }
  notes.forEach((n, i) => { n.x = xAt(n.pos); if (i && n.x < notes[i - 1].x + 9) n.x = notes[i - 1].x + 9; });
  // 음표 길이 → 꼬리(빔) 수
  notes.forEach((n, i) => {
    const d = (i < notes.length - 1 ? notes[i + 1].pos : div) - n.pos;
    if (div === 3) { n.beams = 1; n.dot = false; }
    else if (div === 6) { n.beams = d === 1 ? 2 : 1; n.dot = false; }
    else { const u = d * 8 / div; n.beams = BEAMS32[u] ?? 0; n.dot = u === 3 || u === 6 || u === 7; }
    n.steps = n.ins.map(x => INST[x].step).sort((a, b) => a - b);
    n.ys = n.steps.map(yOf);
  });
  // 손 파트 앞쪽 쉼표
  if (up) {
    if (div === 3 || div === 6) {
      for (let p = 0; p < div; p++) if (!notes.some(n => n.pos === p) && (div === 3 || p < notes[0].pos)) s += flagRest(xAt(p), div === 3 ? 1 : 2);
    } else if (notes[0].pos > 0) s += restsFor32(xAt(0), notes[0].pos * 8 / div, Math.max(8, (bw - 4) / div));
  }
  const maxB = Math.max(...notes.map(n => n.beams));
  const L = 30 + Math.max(0, maxB - 2) * 6;
  const tip = up ? Math.min(...notes.map(n => Math.min(...n.ys))) - L : Math.max(...notes.map(n => Math.max(...n.ys))) + L;
  notes.forEach(n => {
    n.sx = up ? n.x + 4.6 : n.x - 4.6;
    let shifted = false;
    n.steps.forEach((st, j) => {
      const inst = n.ins.find(x => INST[x].step === st);
      let hx = n.x;
      if (j > 0 && st - n.steps[j - 1] === 1 && !shifted) { hx = up ? n.x + 9.2 : n.x - 9.2; shifted = true; } else shifted = false;
      if (st >= 10) s += `<line x1="${hx - 8}" y1="${yOf(10)}" x2="${hx + 8}" y2="${yOf(10)}" stroke="#111" stroke-width="1.1"/>`;
      s += head(hx, yOf(st), INST[inst].head, n.ghost.has(inst));
      if (INST[inst].open) s += `<circle cx="${n.x}" cy="${(up ? tip : Math.min(...n.ys)) - 9}" r="3.2" stroke="#111" stroke-width="1.3" fill="none"/>`;
    });
    const y1 = up ? Math.max(...n.ys) : Math.min(...n.ys);
    s += `<line x1="${n.sx}" y1="${y1}" x2="${n.sx}" y2="${tip}" stroke="#111" stroke-width="1.3"/>`;
    if (n.dot) s += `<circle cx="${n.x + 9}" cy="${(n.steps[0] % 2 ? n.ys[0] : n.ys[0] - 5)}" r="1.8" fill="#111"/>`;
  });
  if (notes.length === 1) {
    const n = notes[0];
    if (n.beams > 0) s += flag(n.sx, tip, up, n.beams);
  } else {
    for (let lev = 1; lev <= 3; lev++) {
      const y = up ? tip + (lev - 1) * 6 : tip - 4 - (lev - 1) * 6;
      notes.forEach((n, i) => {
        if (n.beams < lev || n.flagged) return;
        const nx = notes[i + 1];
        if (nx && nx.beams >= lev) s += `<rect x="${n.sx}" y="${y}" width="${nx.sx - n.sx + 1.3}" height="4" fill="#111"/>`;
        else if (lev > 1 && !(i > 0 && notes[i - 1].beams >= lev)) {
          const x1 = i === notes.length - 1 ? n.sx - 7 : n.sx;
          s += `<rect x="${x1}" y="${y}" width="8.3" height="4" fill="#111"/>`;
        } else if (lev === 1 && !(nx && nx.beams >= 1) && !(i > 0 && notes[i - 1].beams >= 1)) { s += flag(n.sx, tip, up, n.beams); n.flagged = true; }
      });
    }
  }
  if (tup) {
    const mx = (notes[0].sx + notes[notes.length - 1].sx) / 2 || xAt(div / 2);
    s += `<text x="${mx}" y="${up ? tip - 5 : tip + 14}" font-size="11" font-style="italic" font-weight="700" text-anchor="middle" fill="#111">${div}</text>`;
  }
  return s;
}

function lineSVG(li) {
  const ms = S.lines[li];
  const L = S.layout;
  const first = L[ms[0]], last = L[ms[ms.length - 1]], endX = last.x + last.w;
  let s = `<svg class="line" data-line="${li}" viewBox="0 0 ${VW} ${H}" preserveAspectRatio="xMinYMin meet">`;
  ms.forEach(mi => { const g = L[mi]; s += `<rect class="mhl" data-mhl="${mi}" x="${g.x}" y="24" width="${g.w}" height="${H - 30}" rx="4"/>`; });
  s += `<rect class="bhl" x="0" y="24" width="0" height="${H - 30}" rx="3"/>`;
  for (let i = 0; i < 5; i++) s += `<line x1="14" y1="${TOP + i * GAP}" x2="${endX}" y2="${TOP + i * GAP}" stroke="#8E8E93" stroke-width="1"/>`;
  s += `<rect x="19" y="${TOP + 10}" width="3.6" height="20" fill="#111"/><rect x="26" y="${TOP + 10}" width="3.6" height="20" fill="#111"/>`;
  if (li === 0) {
    s += `<text x="47" y="${TOP + 18}" font-size="21" font-weight="800" text-anchor="middle" font-family="Georgia,serif">${S.meter}</text>`;
    s += `<text x="47" y="${TOP + 38}" font-size="21" font-weight="800" text-anchor="middle" font-family="Georgia,serif">4</text>`;
    s += `<text x="14" y="16" font-size="13" font-weight="700" fill="#1C1C1E">♩ = ${Math.round(S.data.bpm * S.tempo)}</text>`;
  }
  let num = 0;
  S.measures.forEach((m, i) => { if (i < ms[0] && !m.pickup) num++; });
  ms.forEach(mi => {
    const m = S.measures[mi], g = L[mi];
    if (!m.pickup) num++;
    if (mi !== ms[0] || li > 0 || m.pickup) s += `<line x1="${g.x}" y1="${TOP}" x2="${g.x}" y2="${BOT}" stroke="#111" stroke-width="1.2"/>`;
    if (!m.pickup) s += `<text x="${g.x + 3}" y="${li === 0 && mi === ms[0] ? 34 : 34}" font-size="10.5" fill="#8E8E93">${num}</text>`;
    if (m.empty) {
      const cx = g.x + g.w / 2;
      s += `<rect x="${cx - 7}" y="${TOP + GAP}" width="14" height="5.5" fill="#111"/>`;
    } else {
      m.beats.forEach((k, j) => {
        s += beatVoice(S.beats[k], 1, g.bx[j], g.bw[j], false);
        s += beatVoice(S.beats[k], 2, g.bx[j], g.bw[j], false);
      });
    }
  });
  const isEnd = li === S.lines.length - 1;
  s += `<line x1="${endX}" y1="${TOP}" x2="${endX}" y2="${BOT}" stroke="#111" stroke-width="${isEnd ? 3.5 : 1.2}"/>`;
  if (isEnd) s += `<line x1="${endX - 6}" y1="${TOP}" x2="${endX - 6}" y2="${BOT}" stroke="#111" stroke-width="1.2"/>`;
  ms.forEach(mi => { const g = L[mi]; s += `<rect class="hit" data-m="${mi}" x="${g.x}" y="0" width="${g.w}" height="${H}"/>`; });
  return s + '</svg>';
}

function renderSheet(force) {
  const sh = $('#sheet');
  if (S.view === 'all') {
    if (force || sh.dataset.mode !== 'all') {
      sh.innerHTML = S.lines.map((_, i) => lineSVG(i)).join('');
      sh.dataset.mode = 'all';
    }
  } else {
    const cur = Math.max(0, S.curM);
    const li = Math.min(lineOf(cur), S.lines.length - 1);
    if (!force && sh.dataset.mode === 'two' && S.shownLine === li) return;
    S.shownLine = li;
    let html = lineSVG(li);
    html += li + 1 < S.lines.length ? lineSVG(li + 1) : `<div class="end">— 끝 —</div>`;
    sh.innerHTML = html;
    sh.dataset.mode = 'two';
  }
  sh.querySelectorAll('.hit').forEach(r => r.addEventListener('click', () => seekMeasure(+r.dataset.m)));
  S.hlM = -1; S.hlB = -1;
  paintHighlight();
}

function paintHighlight() {
  const sh = $('#sheet');
  if (S.hlM !== S.curM) {
    sh.querySelectorAll('.mhl.on').forEach(e => e.classList.remove('on'));
    const r = sh.querySelector(`[data-mhl="${S.curM}"]`);
    if (r) r.classList.add('on');
    S.hlM = S.curM;
  }
  if (S.hlB !== S.curB) {
    sh.querySelectorAll('.bhl.on').forEach(e => e.classList.remove('on'));
    const m = S.measures[S.curM];
    if (m && !A.paused) {
      const j = m.beats.indexOf(S.curB), g = S.layout[S.curM];
      const svg = sh.querySelector(`svg[data-line="${g.line}"]`);
      if (svg && j >= 0) { const b = svg.querySelector('.bhl'); b.setAttribute('x', g.bx[j]); b.setAttribute('width', g.bw[j]); b.classList.add('on'); }
    }
    S.hlB = S.curB;
  }
}

/* ---------------- 재생 ---------------- */
function tick(force) {
  const t = A.currentTime || 0;
  $('#time').textContent = `${fmt(t)} / ${fmt(A.duration || S.data.duration)}`;
  let mi = lastLE(S.mStarts, t + 0.03);
  if (mi < 0) mi = 0;
  const bk = Math.max(0, lastLE(S.B, t + 0.02));
  const lineChanged = lineOf(mi) !== lineOf(S.curM);
  if (mi !== S.curM || bk !== S.curB || force) {
    S.curM = mi; S.curB = bk;
    if (S.view === 'two') renderSheet(false);
    paintHighlight();
    if (S.view === 'all' && lineChanged && !A.paused) {
      const svg = $('#sheet').querySelector(`svg[data-line="${lineOf(mi)}"]`);
      if (svg) svg.scrollIntoView({block: 'center', behavior: 'smooth'});
    }
  }
}
function loop() { tick(false); if (!A.paused) requestAnimationFrame(loop); }
A.addEventListener('play', () => { $('#playBtn').innerHTML = ICON_PAUSE; S.hlB = -2; requestAnimationFrame(loop); });
A.addEventListener('pause', () => { $('#playBtn').innerHTML = ICON_PLAY; S.hlB = -2; tick(true); });
A.addEventListener('seeked', () => tick(true));
A.addEventListener('ended', () => { $('#playBtn').innerHTML = ICON_PLAY; });
function seekMeasure(mi) {
  mi = Math.max(0, Math.min(S.measures.length - 1, mi));
  A.currentTime = Math.max(0, S.measures[mi].start - 0.02);
  S.curM = -1; tick(true);
}
function togglePlay() { if (A.paused) A.play().catch(() => {}); else A.pause(); }
function setSrc(s) {
  if (s === S.src) return;
  const t = A.currentTime, was = !A.paused;
  S.src = s;
  A.src = `/api/jobs/${JOB}/audio/${s}.mp3`;
  A.addEventListener('loadedmetadata', () => { A.currentTime = t; A.playbackRate = S.rate; if (was) A.play().catch(() => {}); }, {once: true});
  syncControls();
}

/* ---------------- 기호 설명 ---------------- */
function legendSVG() {
  const names = ['crash', 'hh_closed', 'hh_open', 'ride', 'tom_high', 'tom_mid', 'snare', 'tom_floor', 'kick', 'hh_pedal'];
  const w = 88, W = 20 + names.length * w;
  let s = `<svg viewBox="0 0 ${W} 150" style="width:${W}px;max-width:none;height:auto">`;
  for (let i = 0; i < 5; i++) s += `<line x1="10" y1="${TOP - 30 + i * GAP}" x2="${W - 10}" y2="${TOP - 30 + i * GAP}" stroke="#8E8E93"/>`;
  names.forEach((n, i) => {
    const x = 20 + i * w + w / 2, st = INST[n].step, y = yOf(st) - 30;
    if (st >= 10) s += `<line x1="${x - 8}" y1="${yOf(10) - 30}" x2="${x + 8}" y2="${yOf(10) - 30}" stroke="#111"/>`;
    s += head(x, y, INST[n].head, false);
    if (INST[n].open) s += `<circle cx="${x}" cy="${y - 11}" r="3.2" stroke="#111" stroke-width="1.3" fill="none"/>`;
    s += `<text x="${x}" y="128" font-size="12.5" text-anchor="middle" fill="#1C1C1E">${INST[n].name}</text>`;
  });
  return s + `<text x="${W / 2}" y="146" font-size="11" text-anchor="middle" fill="#8E8E93">위로 향한 음표 = 손, 아래로 향한 음표 = 발 · 괄호 = 약하게 잡힌 스네어(고스트 노트, '고스트 노트' 버튼을 켰을 때만) · 3/6 = 셋잇단·여섯잇단</text></svg>`;
}

/* ---------------- 저장: PDF(인쇄) · MIDI ---------------- */
function safeName(s) { return (s || '드럼 악보').replace(/[^\p{L}\p{N} ._-]/gu, ' ').replace(/\s+/g, ' ').trim(); }
function buildPrint() {
  const bpm = Math.round(S.data.bpm * S.tempo);
  const bars = S.measures.filter(m => !m.pickup).length;
  const esc = t => String(t || '드럼 악보').replace(/[&<>]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;'}[c]));
  let h = `<h1>${esc(S.info && S.info.name)}</h1>`;
  h += `<div class="meta">드럼 · ♩ = ${bpm} · ${S.meter}/4 · ${bars}마디${S.ghosts ? ' · 고스트 노트 포함' : ''}</div>`;
  h += `<div class="pl legend">${legendSVG()}</div>`;
  h += S.lines.map((_, i) => `<div class="pl">${lineSVG(i)}</div>`).join('');
  h += `<div class="note">band-sheet-maker로 자동 채보한 악보라 틀린 곳이 있을 수 있어요.</div>`;
  $('#print').innerHTML = h;
  $('#print').querySelectorAll('.mhl,.bhl,.hit').forEach(e => e.remove());
}
function exportPDF() {
  A.pause();
  buildPrint();
  const old = document.title;
  document.title = safeName(S.info && S.info.name) + ' 드럼 악보';
  const done = () => { document.title = old; $('#print').innerHTML = ''; window.removeEventListener('afterprint', done); };
  window.addEventListener('afterprint', done);
  setTimeout(() => window.print(), 50);
}
// General MIDI 드럼 번호
const GM = {kick: 36, snare: 38, hh_closed: 42, hh_pedal: 44, hh_open: 46, crash: 49, ride: 51, tom_high: 50, tom_mid: 47, tom_floor: 43};
function buildMIDI() {
  const PPQ = 480, notes = [];
  let beatNo = 0;
  S.measures.forEach((m, mi) => {
    if (mi === 0 && m.pickup) beatNo = S.meter - m.beats.length;       // 못갖춘마디는 첫 마디 끝에 붙이기
    m.beats.forEach(k => {
      const bt = S.beats[k];
      for (const [pos, sl] of bt.slots) {
        const tick = Math.round((beatNo + pos / bt.div) * PPQ);
        for (const ins of sl.ins) if (GM[ins]) notes.push({tick, key: GM[ins], vel: sl.ghost.has(ins) ? 45 : 100});
      }
      beatNo++;
    });
  });
  const evs = [];
  for (const n of notes) { evs.push({t: n.tick, d: [0x99, n.key, n.vel]}); evs.push({t: n.tick + PPQ / 8, d: [0x89, n.key, 0]}); }
  evs.sort((a, b) => a.t - b.t || a.d[0] - b.d[0]);
  const vlq = v => { const b = [v & 0x7f]; v >>= 7; while (v) { b.unshift((v & 0x7f) | 0x80); v >>= 7; } return b; };
  const mpq = Math.round(60000000 / (S.data.bpm * S.tempo));
  const name = Array.from(new TextEncoder().encode(safeName(S.info && S.info.name) + ' drums'));
  let trk = [0, 0xFF, 0x03, ...vlq(name.length), ...name,
             0, 0xFF, 0x51, 3, (mpq >> 16) & 255, (mpq >> 8) & 255, mpq & 255,
             0, 0xFF, 0x58, 4, S.meter, 2, 24, 8];
  let last = 0;
  for (const e of evs) { trk.push(...vlq(e.t - last), ...e.d); last = e.t; }
  trk.push(0, 0xFF, 0x2F, 0);
  const u32 = n => [(n >>> 24) & 255, (n >>> 16) & 255, (n >>> 8) & 255, n & 255];
  const bytes = [0x4D, 0x54, 0x68, 0x64, 0, 0, 0, 6, 0, 0, 0, 1, PPQ >> 8, PPQ & 255,
                 0x4D, 0x54, 0x72, 0x6B, ...u32(trk.length), ...trk];
  return {bytes: new Uint8Array(bytes), count: notes.length};
}
function exportMIDI() {
  const {bytes} = buildMIDI();
  const url = URL.createObjectURL(new Blob([bytes], {type: 'audio/midi'}));
  const a = document.createElement('a');
  a.href = url; a.download = safeName(S.info && S.info.name) + ' 드럼.mid';
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

/* ---------------- 컨트롤 ---------------- */
function syncControls() {
  document.querySelectorAll('#srcSeg button').forEach(b => b.classList.toggle('on', b.dataset.s === S.src));
  document.querySelectorAll('#rateSeg button').forEach(b => b.classList.toggle('on', +b.dataset.r === S.rate));
  document.querySelectorAll('#viewSeg button').forEach(b => b.classList.toggle('on', b.dataset.v === S.view));
  document.querySelectorAll('#meterSeg button').forEach(b => b.classList.toggle('on', +b.dataset.m === S.meter));
  $('#tempoHalf').classList.toggle('on', S.tempo === 0.5);
  $('#ghostBtn').classList.toggle('on', S.ghosts);
  $('#tempoDouble').classList.toggle('on', S.tempo === 2);
}
$('#playBtn').onclick = togglePlay;
$('#srcSeg').onclick = e => { const b = e.target.closest('button'); if (b) setSrc(b.dataset.s); };
$('#rateSeg').onclick = e => { const b = e.target.closest('button'); if (!b) return; S.rate = +b.dataset.r; A.playbackRate = S.rate; syncControls(); };
$('#viewSeg').onclick = e => { const b = e.target.closest('button'); if (!b) return; S.view = b.dataset.v; syncControls(); saveSettings(); renderSheet(true); };
$('#meterSeg').onclick = e => { const b = e.target.closest('button'); if (!b) return; S.meter = +b.dataset.m; S.shift = 0; syncControls(); saveSettings(); rebuild(); };
$('#phaseL').onclick = () => { S.shift -= 1; saveSettings(); rebuild(); };
$('#phaseR').onclick = () => { S.shift += 1; saveSettings(); rebuild(); };
$('#tempoHalf').onclick = () => { S.tempo = S.tempo === 0.5 ? 1 : 0.5; S.shift = 0; syncControls(); saveSettings(); rebuild(); };
$('#tempoDouble').onclick = () => { S.tempo = S.tempo === 2 ? 1 : 2; S.shift = 0; syncControls(); saveSettings(); rebuild(); };
$('#resetBtn').onclick = () => { S.meter = S.data.meter || 4; S.shift = 0; S.tempo = 1; syncControls(); saveSettings(); rebuild(); };
$('#pdfBtn').onclick = exportPDF;
$('#midiBtn').onclick = exportMIDI;
$('#ghostBtn').onclick = () => { S.ghosts = !S.ghosts; syncControls(); saveSettings(); rebuild(); };
$('#redoBtn').onclick = async () => {
  if (!confirm('지금 프로그램으로 이 노래의 드럼 악보를 다시 만들까요?\n(보고 있던 악보는 새 결과로 바뀌어요)')) return;
  A.pause();
  const r = await fetch(`/api/jobs/${JOB}/drums`, {method: 'POST'});
  const info = await r.json();
  if (!r.ok) { alert(info.detail || '다시 만들기를 시작하지 못했어요'); return; }
  S.data = null;
  showProgress(info);
};
$('#legendBtn').onclick = () => { const l = $('#legend'); l.hidden = !l.hidden; if (!l.hidden && !l.innerHTML) l.innerHTML = legendSVG(); $('#legendBtn').classList.toggle('on', !l.hidden); };
document.addEventListener('keydown', e => {
  if (!S.data || e.target.tagName === 'INPUT') return;
  if (e.code === 'Space') { e.preventDefault(); togglePlay(); }
  else if (e.key === 'ArrowRight') { e.preventDefault(); seekMeasure(S.curM + 1); }
  else if (e.key === 'ArrowLeft') { e.preventDefault(); seekMeasure(S.curM - (A.currentTime - S.measures[Math.max(0, S.curM)].start > 0.6 ? 0 : 1)); }
});
let rsT;
window.addEventListener('resize', () => { if (!S.data) return; clearTimeout(rsT); rsT = setTimeout(() => { const pl = S.perLine; layoutLines(); renderSheet(true); }, 150); });
boot();
