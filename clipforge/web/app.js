'use strict';
/* ClipForge editor — vanilla JS, no build step. Sections: utils · state · media · timeline · preview · inspector · jobs · export · boot */

// ───────────────────────── utils
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const uid = () => Math.random().toString(36).slice(2, 10);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const cap = s => s[0].toUpperCase() + s.slice(1);
const round = (v, n = 2) => Math.round(v * 10 ** n) / 10 ** n;
const fmt = (t) => { t = Math.max(0, t || 0); const m = Math.floor(t / 60), s = t - m * 60;
  return `${m}:${String(Math.floor(s)).padStart(2, '0')}.${String(Math.floor((s % 1) * 100)).padStart(2, '0')}`; };
const fmtDur = t => { t = Math.round(t || 0); const h = Math.floor(t / 3600), m = Math.floor(t % 3600 / 60), s = t % 60;
  return h ? `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}` : `${m}:${String(s).padStart(2, '0')}`; };
const mb = n => n > 1e9 ? (n / 1e9).toFixed(2) + ' GB' : (n / 1e6).toFixed(1) + ' MB';

const ICONS = {
  play: '<polygon points="6 3 20 12 6 21 6 3"/>', pause: '<rect x="14" y="4" width="4" height="16" rx="1"/><rect x="6" y="4" width="4" height="16" rx="1"/>',
  skipb: '<polygon points="19 20 9 12 19 4 19 20"/><line x1="5" y1="19" x2="5" y2="5"/>', skipf: '<polygon points="5 4 15 12 5 20 5 4"/><line x1="19" y1="5" x2="19" y2="19"/>',
  scissors: '<circle cx="6" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><line x1="20" y1="4" x2="8.12" y2="15.88"/><line x1="14.47" y1="14.48" x2="20" y2="20"/><line x1="8.12" y1="8.12" x2="12" y2="12"/>',
  trash: '<path d="M3 6h18"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6"/><path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>',
  undo: '<path d="M3 7v6h6"/><path d="M21 17a9 9 0 0 0-9-9 9 9 0 0 0-6 2.3L3 13"/>', redo: '<path d="M21 7v6h-6"/><path d="M3 17a9 9 0 0 1 9-9 9 9 0 0 1 6 2.3l3 2.7"/>',
  plus: '<path d="M12 5v14M5 12h14"/>', x: '<path d="M18 6 6 18M6 6l12 12"/>',
  upload: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/>',
  download: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/>',
  copy: '<rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>',
  search: '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>',
  folder: '<path d="M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.7-.9l-.8-1.2A2 2 0 0 0 7.9 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z"/>',
  film: '<rect x="2" y="2" width="20" height="20" rx="2.2"/><path d="M7 2v20M17 2v20M2 12h20M2 7h5M2 17h5M17 17h5M17 7h5"/>',
  sliders: '<line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/><line x1="1" y1="14" x2="7" y2="14"/><line x1="9" y1="8" x2="15" y2="8"/><line x1="17" y1="16" x2="23" y2="16"/>',
  camera: '<path d="M14.5 4h-5L7 7H4a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-3l-2.5-3z"/><circle cx="12" cy="13" r="3"/>',
};
const ic = n => `<svg class="i" viewBox="0 0 24 24" aria-hidden="true">${ICONS[n] || ''}</svg>`;
const hydrateIcons = (root = document) => $$('[data-i]', root).forEach(e => { if (!e.firstChild) e.innerHTML = ic(e.dataset.i); });

async function api(path, o = {}) {
  const init = { method: o.method || 'GET', headers: {} };
  if (o.body !== undefined) { init.body = JSON.stringify(o.body); init.headers['Content-Type'] = 'application/json'; }
  const r = await fetch(path, init);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}
function toast(msg, kind = '') {
  const t = document.createElement('div'); t.className = 'toast ' + kind; t.textContent = msg;
  $('#toasts').appendChild(t); setTimeout(() => t.remove(), kind === 'bad' ? 6000 : 3200);
}

// ───────────────────────── state
const TRACKS = [
  { id: 'text', label: 'Text', h: 40, accepts: ['text'] },
  { id: 'overlay', label: 'Overlay', h: 52, accepts: ['video', 'image'] },
  { id: 'main', label: 'Main', h: 64, accepts: ['video', 'image'] },
  { id: 'audio', label: 'Audio', h: 52, accepts: ['audio'] },
];
const PAD = 16;
const DEFAULT_FX = { brightness: 0, contrast: 100, saturation: 100, hue: 0, blur: 0, sharpen: 0, vignette: 0, grayscale: false, sepia: false, negative: false };
const DEFAULT_TF = { scale: 1, x: 0, y: 0, rot: 0, opacity: 1, flip: false, fit: 'contain' };
const CANVASES = [['16:9', 1920, 1080], ['9:16', 1080, 1920], ['1:1', 1080, 1080], ['4:5', 1080, 1350], ['4:3', 1440, 1080]];
const FILTERS = [
  ['Original', {}], ['Vivid', { saturation: 140, contrast: 112 }], ['Mono', { grayscale: true, contrast: 115 }],
  ['Noir', { grayscale: true, contrast: 140, brightness: -8, vignette: 55 }], ['Sepia', { sepia: true, contrast: 105 }],
  ['Warm', { hue: -8, saturation: 115, brightness: 4 }], ['Cool', { hue: 14, saturation: 105 }],
  ['Faded', { contrast: 85, brightness: 8, saturation: 80 }], ['Dreamy', { blur: 2, brightness: 10, saturation: 120 }],
  ['Punchy', { contrast: 130, saturation: 125, sharpen: 40 }], ['Vignette', { vignette: 70 }], ['Invert', { negative: true }],
];
const TEXT_PRESETS = [
  ['Title', 'Big centered headline', { content: 'Your title', size: 12, bold: true, color: '#ffffff', outline: 2, bgOpacity: 0 }, { y: 0 }],
  ['Subtitle', 'Smaller line under a title', { content: 'Subtitle', size: 6, bold: false, color: '#ffffff', outline: 1, bgOpacity: 0 }, { y: 14 }],
  ['Caption', 'Bottom caption with a dark box', { content: 'Caption text', size: 5.5, bold: true, color: '#ffffff', bgOpacity: 0.6, outline: 0 }, { y: 38 }],
  ['Lower third', 'Name or label on a saffron box', { content: 'Name\nRole', size: 5, bold: true, color: '#12131a', bg: '#ffc247', bgOpacity: 1, outline: 0 }, { y: 30, x: -22 }],
  ['Neon', 'Bright outlined text', { content: 'NEON', size: 10, bold: true, color: '#7ce7ff', outline: 3, outlineColor: '#5b2bff', bgOpacity: 0 }, { y: -10 }],
];

const S = {
  p: null, media: [], mediaById: {}, sel: null, t: 0, playing: false, zoom: 80, snap: true,
  undo: [], redo: [], dirty: false, mf: 'all', jobs: [], jobSeen: null, uploads: [], dismissed: new Set(),
  drag: null, status: null, searchRes: null, _edit: false,
};
const getClip = id => S.p && S.p.clips.find(c => c.id === id);
const selClip = () => getClip(S.sel);
const projDur = () => S.p.clips.reduce((m, c) => Math.max(m, c.start + c.dur), 0);
const kcls = k => ({ video: 'v', image: 'im', audio: 'au', text: 'tx' }[k]);
const trackEnd = tr => S.p.clips.filter(c => c.track === tr).reduce((m, c) => Math.max(m, c.start + c.dur), 0);

// history
const snapshot = () => JSON.stringify({ canvas: S.p.canvas, bg: S.p.bg, clips: S.p.clips });
function pushHistory() { S.undo.push(snapshot()); if (S.undo.length > 100) S.undo.shift(); S.redo = []; updateUndo(); }
function restore(str) { const o = JSON.parse(str); S.p.canvas = o.canvas; S.p.bg = o.bg; S.p.clips = o.clips; if (!getClip(S.sel)) S.sel = null; afterEdit(); fitCanvas(); }
function undo() { if (!S.undo.length) return; S.redo.push(snapshot()); restore(S.undo.pop()); updateUndo(); }
function redo() { if (!S.redo.length) return; S.undo.push(snapshot()); restore(S.redo.pop()); updateUndo(); }
function updateUndo() { $('#btnUndo').disabled = !S.undo.length; $('#btnRedo').disabled = !S.redo.length; }

// autosave
let saveTimer = 0;
function markDirty() { S.dirty = true; const s = $('#saveState'); s.textContent = 'Saving…'; s.classList.add('busy'); clearTimeout(saveTimer); saveTimer = setTimeout(saveNow, 700); }
async function saveNow() {
  if (!S.p || !S.dirty) return; S.dirty = false;
  try { await api('/api/projects/' + S.p.id, { method: 'PUT', body: S.p }); $('#saveState').textContent = 'Saved'; $('#saveState').classList.remove('busy'); }
  catch (e) { S.dirty = true; $('#saveState').textContent = 'Not saved'; toast('Could not save: ' + e.message, 'bad'); }
}
addEventListener('pagehide', () => { if (S.dirty && S.p) fetch('/api/projects/' + S.p.id, { method: 'PUT', body: JSON.stringify(S.p), keepalive: true, headers: { 'Content-Type': 'application/json' } }); });

function afterEdit() { renderTimeline(); renderInspector(); renderFilters(); updateTransport(); gcEls(); requestDraw(); markDirty(); }

// clip factories
function makeClip(m, track, start) {
  const c = { id: uid(), type: m.kind, track, media: m.id, start, in: 0, dur: m.kind === 'image' ? 5 : Math.max(0.2, m.duration), speed: 1, volume: 1, muted: false, fadeIn: 0, fadeOut: 0 };
  if (m.kind !== 'audio') { c.fx = { ...DEFAULT_FX }; c.tf = { ...DEFAULT_TF }; }
  return c;
}
function makeText(preset, start) {
  const [, , txt, tf] = preset;
  return { id: uid(), type: 'text', track: 'text', start, dur: 3, speed: 1, fadeIn: 0.2, fadeOut: 0.2,
    text: { content: 'Your text', size: 7, color: '#ffffff', bold: true, bg: '#000000', bgOpacity: 0, outline: 0, outlineColor: '#000000', ...txt },
    tf: { scale: 1, x: 0, y: 30, rot: 0, opacity: 1, ...tf } };
}

// ───────────────────────── media library
function mediaUrl(m) { return `/media/${m.id}/` + (m.proxy === 'ready' ? 'proxy' : 'file'); }
function indexMedia(list) { S.media = list; S.mediaById = Object.fromEntries(list.map(m => [m.id, m])); }
async function reloadMedia() { indexMedia(await api('/api/media')); renderMedia(); renderTimeline(); requestDraw(); }
function addToLib(m) { S.media.unshift(m); S.mediaById[m.id] = m; renderMedia(); }

function cardHTML(m) {
  const k = kcls(m.kind), th = m.thumb ? `background-image:url(/media/${m.id}/thumb)` : '';
  const sub = m.kind === 'image' ? `${m.width}×${m.height}` : `${fmtDur(m.duration)}${m.width ? ` · ${m.width}×${m.height}` : ''}`;
  return `<div class="card ${m.kind === 'audio' ? 'audio ' : ''}${k}" draggable="true" data-id="${m.id}" title="Drag to the timeline, or press +">
    <div class="th" style="${th}">${m.thumb ? '' : ic(m.kind === 'audio' ? 'film' : 'camera')}</div>
    ${m.proxy === 'pending' ? '<span class="tag">Optimising…</span>' : ''}
    <button class="add" aria-label="Add to timeline" title="Add to timeline (Shift = as overlay)">${ic('plus')}</button>
    <button class="x" aria-label="Delete from library" title="Delete from library">${ic('x')}</button>
    <div class="meta"><b>${esc(m.name)}</b><span>${sub}</span></div></div>`;
}
function renderMedia() {
  const list = S.media.filter(m => S.mf === 'all' || m.kind === S.mf);
  $('#pane-media').innerHTML = `<div class="row"><button class="btn" id="upBtn">${ic('upload')}Import files</button><span class="dim">${S.media.length} in library</span></div>
    <div class="chips">${['all', 'video', 'image', 'audio'].map(k => `<button class="chip ${S.mf === k ? 'on' : ''}" data-mf="${k}">${cap(k)}</button>`).join('')}</div>
    ${list.length ? `<div class="grid">${list.map(cardHTML).join('')}</div>` : `<div class="empty"><b>${S.media.length ? 'No ' + S.mf + ' files' : 'Your library is empty'}</b>Drop files onto the page, press Import files, or fetch something from the Web tab.</div>`}`;
}
$('#pane-media').addEventListener('click', e => {
  const t = e.target, card = t.closest('.card');
  if (t.closest('#upBtn')) return $('#fileInput').click();
  if (t.closest('.chip')) { S.mf = t.closest('.chip').dataset.mf; return renderMedia(); }
  if (!card) return;
  const id = card.dataset.id;
  if (t.closest('.x')) { if (confirm('Delete this file from your library? Clips using it will stop rendering.')) api('/api/media/' + id, { method: 'DELETE' }).then(reloadMedia); return; }
  if (t.closest('.add')) addMedia(id, e.shiftKey ? 'overlay' : null);
});
$('#pane-media').addEventListener('dblclick', e => { const c = e.target.closest('.card'); if (c) addMedia(c.dataset.id); });
$('#pane-media').addEventListener('dragstart', e => { const c = e.target.closest('.card'); if (c) { e.dataTransfer.setData('text/cf-media', c.dataset.id); e.dataTransfer.effectAllowed = 'copy'; } });

function autoCanvas(m) {
  if (!m.width || !m.height) return;
  const r = m.width / m.height, [, w, h] = r > 1.2 ? CANVASES[0] : r < 0.83 ? CANVASES[1] : CANVASES[2];
  S.p.canvas.w = w; S.p.canvas.h = h; fitCanvas();
}
function addMedia(mid, track, at) {
  const m = S.mediaById[mid]; if (!m) return;
  const acc = tr => TRACKS.find(t => t.id === tr).accepts.includes(m.kind);
  if (!track) track = m.kind === 'audio' ? 'audio' : 'main';
  if (!acc(track)) return toast(`${cap(m.kind)} files can't go on the ${track} track`, 'bad');
  pushHistory();
  if (at == null) at = track === 'main' ? trackEnd('main') : S.t;
  if (m.kind !== 'audio' && !S.p.clips.some(c => c.type === 'video' || c.type === 'image')) autoCanvas(m);
  const c = makeClip(m, track, at); if (track === 'overlay' && c.tf) c.tf.scale = 0.4;
  S.p.clips.push(c); S.sel = c.id;
  if (m.proxy === 'pending') toast('Preview is still being optimised — it will start working automatically.');
  afterEdit(); seek(at);
}
function addText(preset) {
  pushHistory(); const c = makeText(preset, S.t); S.p.clips.push(c); S.sel = c.id; afterEdit(); seek(S.t);
}

// uploads
async function uploadFiles(files) {
  for (const f of files) await uploadOne(f);
}
function uploadOne(file) {
  return new Promise(res => {
    const u = { name: file.name, p: 0 }; S.uploads.push(u); renderTray();
    const x = new XMLHttpRequest(); x.open('POST', '/api/upload');
    x.setRequestHeader('X-Filename', encodeURIComponent(file.name));
    x.upload.onprogress = e => { if (e.lengthComputable) { u.p = e.loaded / e.total; renderTray(); } };
    const done = () => { S.uploads = S.uploads.filter(z => z !== u); renderTray(); res(); };
    x.onload = () => { try { const j = JSON.parse(x.responseText); if (x.status === 200) { addToLib(j); toast('Added ' + j.name); } else toast(j.error || 'Upload failed', 'bad'); } catch { toast('Upload failed', 'bad'); } done(); };
    x.onerror = () => { toast('Upload failed: connection lost', 'bad'); done(); };
    x.send(file);
  });
}
$('#fileInput').addEventListener('change', e => { uploadFiles([...e.target.files]); e.target.value = ''; });
let dragDepth = 0;
addEventListener('dragenter', e => { if (e.dataTransfer?.types.includes('Files')) { dragDepth++; $('#drop').classList.add('on'); } });
addEventListener('dragleave', e => { if (e.dataTransfer?.types.includes('Files') && --dragDepth <= 0) { dragDepth = 0; $('#drop').classList.remove('on'); } });
addEventListener('dragover', e => { if (e.dataTransfer?.types.includes('Files')) e.preventDefault(); });
addEventListener('drop', e => { if (e.dataTransfer?.files.length) { e.preventDefault(); dragDepth = 0; $('#drop').classList.remove('on'); uploadFiles([...e.dataTransfer.files]); } });

// text + filters + web panes
function renderTextPane() {
  $('#pane-text').innerHTML = `<p class="hint">Adds a text clip at the playhead. Edit the words, colour and position in the Edit panel — or drag the text in the preview.</p>` +
    TEXT_PRESETS.map((p, i) => `<button class="txtp" data-i="${i}"><b>${p[0]}</b><small>${p[1]}</small></button>`).join('');
}
$('#pane-text').addEventListener('click', e => { const b = e.target.closest('.txtp'); if (b) addText(TEXT_PRESETS[+b.dataset.i]); });

function cssFilterOf(fx, k = 1) {
  const p = [];
  if (fx.brightness) p.push(`brightness(${1 + fx.brightness / 100})`);
  if (fx.contrast !== 100) p.push(`contrast(${fx.contrast / 100})`);
  if (fx.grayscale) p.push('grayscale(1)'); else if (fx.saturation !== 100) p.push(`saturate(${fx.saturation / 100})`);
  if (fx.hue) p.push(`hue-rotate(${fx.hue}deg)`);
  if (fx.sepia) p.push('sepia(1)');
  if (fx.negative) p.push('invert(1)');
  if (fx.blur) p.push(`blur(${fx.blur * k}px)`);
  return p.join(' ') || 'none';
}
function renderFilters() {
  const c = selClip(), vis = c && c.fx, m = c && S.mediaById[c.media];
  const bg = m && m.thumb ? `url(/media/${m.id}/thumb)` : 'linear-gradient(135deg,#5b8cff,#ff5f7e 55%,#ffc247)';
  $('#pane-filters').innerHTML = `<p class="hint">${vis ? 'Click a look to apply it to the selected clip. Fine-tune it in the Edit panel.' : 'Select a video or image clip on the timeline to apply a look.'}</p>
    <div class="presets">${FILTERS.map(([n, fx], i) => {
      const on = vis && JSON.stringify({ ...DEFAULT_FX, ...fx }) === JSON.stringify({ ...DEFAULT_FX, ...c.fx });
      return `<button class="preset ${on ? 'on' : ''}" data-i="${i}" ${vis ? '' : 'disabled'}><span class="sw" style="background-image:${bg};filter:${cssFilterOf({ ...DEFAULT_FX, ...fx })}"></span>${n}</button>`;
    }).join('')}</div>`;
}
$('#pane-filters').addEventListener('click', e => {
  const b = e.target.closest('.preset'), c = selClip(); if (!b || !c || !c.fx) return;
  pushHistory(); c.fx = { ...DEFAULT_FX, ...FILTERS[+b.dataset.i][1] }; afterEdit();
});

function renderWeb() {
  const st = S.status?.tools || {};
  const warn = !st.yt_dlp ? '<div class="empty"><b>yt-dlp isn\'t installed</b>Run <code>pip install -U yt-dlp</code> and restart ClipForge to fetch media from the web.</div>' : '';
  const res = S.searchRes;
  $('#pane-web').innerHTML = `${warn}<p class="hint">Paste a link, or type words to search. Downloads land in your library.</p>
    <div class="row"><input type="search" id="webq" placeholder="Link or search" autocomplete="off"><button class="btn" id="webgo">${ic('search')}</button></div>
    <div class="two" style="margin:8px 0"><select id="webq-kind"><option value="video">Video</option><option value="audio">Audio (MP3)</option></select>
    <select id="webq-qual"><option>best</option><option selected>1080p</option><option>720p</option><option>480p</option><option>360p</option></select></div>
    <div class="list results" id="webres">${res === 'loading' ? '<p class="dim">Searching…</p>' : (res || []).map((h, i) => `<div class="it"><img src="${esc(h.thumb)}" alt="" loading="lazy"><div class="tt"><b>${esc(h.title)}</b><span>${esc(h.uploader)} · ${fmtDur(h.duration)}</span></div>
      <button class="btn sm" data-get="${i}">${ic('download')}Get</button></div>`).join('')}</div>`;
  $('#webq').value = S.webq || '';
}
async function webGo() {
  const q = $('#webq').value.trim(); S.webq = q; if (!q) return;
  if (/^(https?:\/\/|www\.|youtu\.be\/|(m\.|music\.)?youtube\.com\/)/i.test(q)) return importUrl(q);
  S.searchRes = 'loading'; renderWeb();
  try { S.searchRes = await api('/api/search?q=' + encodeURIComponent(q)); } catch (e) { S.searchRes = []; toast('Search failed: ' + e.message, 'bad'); }
  renderWeb();
}
async function importUrl(url) {
  const kind = $('#webq-kind')?.value || 'video', quality = $('#webq-qual')?.value || '1080p';
  try { await api('/api/import', { method: 'POST', body: { url, kind, quality } }); toast('Download started'); pollSoon(); } catch (e) { toast(e.message, 'bad'); }
}
$('#pane-web').addEventListener('click', e => {
  if (e.target.closest('#webgo')) return webGo();
  const g = e.target.closest('[data-get]'); if (g) importUrl(S.searchRes[+g.dataset.get].url);
});
$('#pane-web').addEventListener('keydown', e => { if (e.key === 'Enter' && e.target.id === 'webq') webGo(); });
$('#leftTabs').addEventListener('click', e => {
  const b = e.target.closest('button'); if (!b) return;
  $$('#leftTabs button').forEach(x => x.classList.toggle('on', x === b));
  $$('.pane').forEach(p => p.classList.toggle('on', p.id === 'pane-' + b.dataset.tab));
});

// ───────────────────────── timeline
function renderLabels() { $('#tlLabels').innerHTML = TRACKS.map(t => `<div style="height:${t.h}px">${t.label}</div>`).join(''); }
function tickLabel(t, step) { const m = Math.floor(t / 60), s = t % 60; return step < 1 ? `${m}:${s.toFixed(1).padStart(4, '0')}` : `${m}:${String(Math.round(s)).padStart(2, '0')}`; }
function clipHTML(c) {
  const m = S.mediaById[c.media], k = kcls(c.type), left = PAD + c.start * S.zoom, w = Math.max(6, c.dur * S.zoom);
  let st = `left:${left}px;width:${w}px;`;
  if (m && m.thumb) {
    st += `--thumb:url(/media/${m.id}/thumb);`;
    if (c.type === 'audio') st += `--bgs:${Math.max(10, m.duration / c.speed * S.zoom)}px;--bgp:${-(c.in / c.speed) * S.zoom}px;`;
  }
  const label = c.type === 'text' ? (c.text.content.split('\n')[0] || 'Text') : (m ? m.name : 'Missing media');
  return `<div class="clip ${k}${c.id === S.sel ? ' sel' : ''}${c.muted ? ' muted' : ''}" data-id="${c.id}" style="${st}"><i class="h l"></i>
    ${c.fadeIn > 0 ? `<i class="fade" style="width:${Math.min(w, c.fadeIn * S.zoom)}px;left:0"></i>` : ''}${c.fadeOut > 0 ? `<i class="fade o" style="width:${Math.min(w, c.fadeOut * S.zoom)}px"></i>` : ''}
    <span class="lbl">${esc(label)}</span><i class="h r"></i></div>`;
}
function renderRows() {
  $('#rows').innerHTML = TRACKS.map(tr => `<div class="trk" data-track="${tr.id}" style="height:${tr.h}px">${S.p.clips.filter(c => c.track === tr.id).map(clipHTML).join('')}</div>`).join('') +
    (S.p.clips.length ? '' : '<div class="tl-hint">Drag media here, or press + on a media card.</div>');
}
function renderTimeline() {
  const sc = $('#tlScroll'), wsec = Math.max(projDur() + 10, (sc.clientWidth - PAD * 2) / S.zoom);
  $('#tlInner').style.width = PAD * 2 + wsec * S.zoom + 'px';
  const step = [0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600].find(s => s * S.zoom >= 76) || 600;
  let h = ''; for (let t = 0; t <= wsec; t += step) h += `<b style="left:${PAD + t * S.zoom}px">${tickLabel(t, step)}</b>`;
  $('#ruler').innerHTML = h; renderRows(); updatePlayhead();
}
function updatePlayhead(follow) {
  const x = PAD + S.t * S.zoom; $('#playhead').style.left = x + 'px';
  if (follow) { const sc = $('#tlScroll'); if (x > sc.scrollLeft + sc.clientWidth - 30 || x < sc.scrollLeft) sc.scrollLeft = Math.max(0, x - 60); }
}
const tlT = e => { const sc = $('#tlScroll'); return Math.max(0, (e.clientX - sc.getBoundingClientRect().left + sc.scrollLeft - PAD) / S.zoom); };
const rowAt = y => { for (const r of $$('.trk')) { const b = r.getBoundingClientRect(); if (y >= b.top && y < b.bottom) return r.dataset.track; } return null; };
function snapVal(v, ex) {
  if (!S.snap) return v; let best = v, bd = 8 / S.zoom;
  const pts = [0, S.t]; S.p.clips.forEach(o => { if (o.id !== ex) pts.push(o.start, o.start + o.dur); });
  for (const p of pts) { const d = Math.abs(p - v); if (d < bd) { bd = d; best = p; } }
  return best;
}
$('#tlScroll').addEventListener('pointerdown', e => {
  if (e.button !== 0) return;
  const ce = e.target.closest('.clip');
  if (ce) {
    const c = getClip(ce.dataset.id), h = e.target.classList.contains('h') ? (e.target.classList.contains('l') ? 'l' : 'r') : 'move';
    S.drag = { mode: h, id: c.id, x0: e.clientX, y0: e.clientY, o: { start: c.start, in: c.in, dur: c.dur }, moved: false };
    if (S.sel !== c.id) select(c.id); else renderRows();
  } else if (e.target.closest('.ruler') || e.target.closest('.trk') || e.target.closest('.tl-hint')) {
    if (!e.target.closest('.ruler') && S.sel) select(null);
    S.drag = { mode: 'seek' }; seek(tlT(e));
  } else return;
  addEventListener('pointermove', dragMove); addEventListener('pointerup', dragEnd, { once: true });
});
function dragMove(e) {
  const d = S.drag; if (!d) return;
  if (d.mode === 'seek') return seek(tlT(e));
  const c = getClip(d.id); if (!c) return;
  if (!d.moved) { if (Math.abs(e.clientX - d.x0) < 3 && Math.abs(e.clientY - d.y0) < 3) return; d.moved = true; pushHistory(); }
  const dx = (e.clientX - d.x0) / S.zoom, m = S.mediaById[c.media], bound = (c.type === 'video' || c.type === 'audio') && m;
  if (d.mode === 'move') {
    let st = Math.max(0, d.o.start + dx), a = snapVal(st, c.id);
    if (a !== st) st = a; else { const b = snapVal(st + c.dur, c.id); if (b !== st + c.dur) st = Math.max(0, b - c.dur); }
    c.start = st; const row = rowAt(e.clientY);
    if (row && row !== c.track && TRACKS.find(t => t.id === row).accepts.includes(c.type)) c.track = row;
  } else if (d.mode === 'l') {
    let dd = snapVal(d.o.start + dx, c.id) - d.o.start;
    dd = clamp(dd, Math.max(-d.o.start, bound ? -d.o.in / c.speed : -Infinity), d.o.dur - 0.1);
    c.start = d.o.start + dd; c.dur = d.o.dur - dd; if (bound) c.in = d.o.in + dd * c.speed;
  } else {
    const maxD = bound ? (m.duration - d.o.in) / c.speed : Infinity;
    c.dur = clamp(snapVal(d.o.start + d.o.dur + dx, c.id) - d.o.start, 0.1, maxD);
  }
  renderRows(); requestDraw(); updateTransport();
}
function dragEnd() {
  removeEventListener('pointermove', dragMove);
  const d = S.drag; S.drag = null;
  if (d && d.moved) { renderTimeline(); renderInspector(); markDirty(); requestDraw(); }
}
$('#tlScroll').addEventListener('dragover', e => { if (e.dataTransfer.types.includes('text/cf-media')) { e.preventDefault(); const r = rowAt(e.clientY); $$('.trk').forEach(t => t.classList.toggle('drop', t.dataset.track === r)); } });
$('#tlScroll').addEventListener('dragleave', e => { if (!e.relatedTarget || !$('#tlScroll').contains(e.relatedTarget)) $$('.trk').forEach(t => t.classList.remove('drop')); });
$('#tlScroll').addEventListener('drop', e => {
  const id = e.dataTransfer.getData('text/cf-media'); $$('.trk').forEach(t => t.classList.remove('drop'));
  if (!id) return; e.preventDefault(); addMedia(id, rowAt(e.clientY), snapVal(tlT(e)));
});
$('#zoom').addEventListener('input', e => { S.zoom = +e.target.value; renderTimeline(); });
$('#btnFit').onclick = () => { S.zoom = clamp(($('#tlScroll').clientWidth - PAD * 2) / Math.max(projDur(), 1), 10, 400); $('#zoom').value = S.zoom; renderTimeline(); };
$('#snapOn').onchange = e => { S.snap = e.target.checked; };

function select(id) { S.sel = id; renderRows(); renderInspector(); renderFilters(); requestDraw(); }
function splitAt() {
  let c = selClip();
  if (!c || S.t <= c.start + 0.1 || S.t >= c.start + c.dur - 0.1) {
    c = [...S.p.clips].filter(x => x.type !== 'audio' && S.t > x.start + 0.1 && S.t < x.start + x.dur - 0.1).sort((a, b) => (a.track === 'overlay') - (b.track === 'overlay'))[0]
      || S.p.clips.find(x => S.t > x.start + 0.1 && S.t < x.start + x.dur - 0.1);
  }
  if (!c) return toast('Move the playhead inside a clip to split it');
  pushHistory();
  const c2 = JSON.parse(JSON.stringify(c)); c2.id = uid();
  const first = S.t - c.start; c2.start = S.t; c2.dur = c.dur - first; c2.in = (c.in || 0) + first * c.speed; c2.fadeIn = 0;
  c.dur = first; c.fadeOut = 0; S.p.clips.push(c2); S.sel = c2.id; afterEdit();
}
function dupSel() {
  const c = selClip(); if (!c) return; pushHistory();
  const c2 = JSON.parse(JSON.stringify(c)); c2.id = uid(); c2.start = c.start + c.dur; S.p.clips.push(c2); S.sel = c2.id; afterEdit();
}
function delSel(ripple) {
  const c = selClip(); if (!c) return; pushHistory();
  S.p.clips = S.p.clips.filter(x => x !== c);
  if (ripple) S.p.clips.forEach(x => { if (x.track === c.track && x.start >= c.start + c.dur - 0.001) x.start = Math.max(0, x.start - c.dur); });
  S.sel = null; afterEdit(); seek(Math.min(S.t, projDur()));
}
$('#btnSplit').onclick = splitAt; $('#btnDup').onclick = dupSel; $('#btnDel').onclick = e => delSel(e.shiftKey);
$('#btnUndo').onclick = undo; $('#btnRedo').onclick = redo;

// ───────────────────────── preview engine
const pv = { c: $('#pv'), ctx: $('#pv').getContext('2d'), els: new Map(), boxes: [], k: 1, pending: false, raf: 0, w0: 0, t0: 0 };
function fitCanvas() {
  if (!S.p) return; const { w, h } = S.p.canvas; pv.k = Math.min(1, 960 / Math.max(w, h));
  pv.c.width = Math.round(w * pv.k); pv.c.height = Math.round(h * pv.k);
  const vp = $('#viewport'), aw = vp.clientWidth - 28, ah = vp.clientHeight - 28, s = Math.min(aw / w, ah / h);
  pv.c.style.width = Math.max(40, w * s) + 'px'; pv.c.style.height = Math.max(40, h * s) + 'px'; requestDraw();
}
new ResizeObserver(fitCanvas).observe($('#viewport'));
function getEl(c) {
  const m = S.mediaById[c.media]; if (!m) return null;
  const url = mediaUrl(m); let e = pv.els.get(c.id);
  if (!e || e.url !== url) {
    if (e) { e.el.pause?.(); }
    const el = c.type === 'image' ? new Image() : document.createElement(c.type === 'audio' ? 'audio' : 'video');
    if (c.type !== 'image') { el.preload = 'auto'; el.playsInline = true; }
    el.src = url; el.addEventListener(c.type === 'image' ? 'load' : 'seeked', requestDraw); el.addEventListener('loadeddata', requestDraw);
    e = { el, url }; pv.els.set(c.id, e);
  }
  return e.el;
}
function gcEls() { const ids = new Set(S.p.clips.map(c => c.id)); for (const [id, e] of pv.els) if (!ids.has(id)) { e.el.pause?.(); e.el.removeAttribute?.('src'); pv.els.delete(id); } }
const gain = (c, t) => { let g = 1; if (c.fadeIn > 0) g = Math.min(g, (t - c.start) / c.fadeIn); if (c.fadeOut > 0) g = Math.min(g, (c.start + c.dur - t) / c.fadeOut); return clamp(g, 0, 1); };
const active = (c, t) => t >= c.start && t < c.start + c.dur;

function syncMedia(t, playing) {
  for (const c of S.p.clips) {
    if (c.type !== 'video' && c.type !== 'audio') continue;
    const on = active(c, t), ahead = !on && c.start > t && c.start - t < 1.0;
    const el = on || ahead ? getEl(c) : pv.els.get(c.id)?.el;
    if (!el) continue;
    if (on) {
      const target = c.in + (t - c.start) * c.speed;
      el.playbackRate = clamp(c.speed, 0.25, 4); el.muted = !!c.muted; el.volume = clamp(c.volume * gain(c, t), 0, 1);
      if (playing) {
        if (el.paused) { if (Math.abs(el.currentTime - target) > 0.05) el.currentTime = target; el.play().catch(() => {}); }
        else if (Math.abs(el.currentTime - target) > 0.3) el.currentTime = target;
      } else { if (!el.paused) el.pause(); if (Math.abs(el.currentTime - target) > 0.03) el.currentTime = target; }
    } else {
      if (!el.paused) el.pause();
      if (ahead && !playing && Math.abs(el.currentTime - c.in) > 0.1) el.currentTime = c.in;
    }
  }
}
function requestDraw() { if (pv.pending || !S.p) return; pv.pending = true; requestAnimationFrame(() => { pv.pending = false; if (!S.playing) { syncMedia(S.t, false); drawFrame(S.t); } }); }

function drawFrame(t) {
  const { w: W, h: H } = S.p.canvas, ctx = pv.ctx; pv.boxes = [];
  ctx.setTransform(pv.k, 0, 0, pv.k, 0, 0); ctx.globalAlpha = 1; ctx.filter = 'none'; ctx.fillStyle = S.p.bg || '#000'; ctx.fillRect(0, 0, W, H);
  const order = { main: 0, overlay: 1 };
  const vis = S.p.clips.filter(c => (c.type === 'video' || c.type === 'image') && active(c, t)).sort((a, b) => order[a.track] - order[b.track] || a.start - b.start);
  vis.forEach(c => drawClip(c, t, W, H));
  S.p.clips.filter(c => c.type === 'text' && active(c, t)).forEach(c => drawText(c, t, W, H));
  $('#pvEmpty').style.display = S.p.clips.length ? 'none' : '';
  const sb = pv.boxes.find(b => b.id === S.sel); if (sb) drawSel(sb, W);
}
function drawClip(c, t, W, H) {
  const el = getEl(c); if (!el) return; const ctx = pv.ctx, tf = c.tf, fx = c.fx;
  const sw = c.type === 'image' ? el.naturalWidth : el.videoWidth, sh = c.type === 'image' ? el.naturalHeight : el.videoHeight;
  if (!sw || !sh || (c.type === 'video' && el.readyState < 2)) return;
  const pw = W * tf.scale, ph = H * tf.scale, k = tf.fit === 'cover' ? Math.max(pw / sw, ph / sh) : Math.min(pw / sw, ph / sh);
  const dw = sw * k, dh = sh * k, bw = tf.fit === 'cover' ? Math.min(dw, pw) : dw, bh = tf.fit === 'cover' ? Math.min(dh, ph) : dh;
  const cx = W / 2 + tf.x / 100 * W, cy = H / 2 + tf.y / 100 * H;
  ctx.save(); ctx.translate(cx, cy); ctx.rotate(tf.rot * Math.PI / 180); if (tf.flip) ctx.scale(-1, 1);
  ctx.globalAlpha = tf.opacity * gain(c, t);
  if (tf.fit === 'cover') { ctx.beginPath(); ctx.rect(-bw / 2, -bh / 2, bw, bh); ctx.clip(); }
  ctx.filter = cssFilterOf(fx); ctx.drawImage(el, -dw / 2, -dh / 2, dw, dh); ctx.filter = 'none';
  if (fx.vignette) { const g = ctx.createRadialGradient(0, 0, Math.min(bw, bh) * 0.25, 0, 0, Math.hypot(bw, bh) / 2); g.addColorStop(0, 'rgba(0,0,0,0)'); g.addColorStop(1, `rgba(0,0,0,${fx.vignette / 100 * 0.85})`); ctx.fillStyle = g; ctx.fillRect(-bw / 2, -bh / 2, bw, bh); }
  ctx.restore(); pv.boxes.push({ id: c.id, cx, cy, w: bw, h: bh, rot: tf.rot, kind: 'clip' });
}
function drawText(c, t, W, H) {
  const ctx = pv.ctx, T = c.text, tf = c.tf, px = T.size / 100 * H, lh = px * 1.17, lines = String(T.content).split('\n');
  ctx.save(); ctx.font = `${T.bold ? 700 : 400} ${px}px CFText, "DejaVu Sans", sans-serif`; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
  const tw = Math.max(...lines.map(l => ctx.measureText(l).width)), th = lh * lines.length, pad = Math.max(4, px / 4);
  const cx = W / 2 + tf.x / 100 * W, cy = H / 2 + tf.y / 100 * H; ctx.globalAlpha = gain(c, t);
  if (T.bgOpacity > 0) { ctx.globalAlpha *= T.bgOpacity; ctx.fillStyle = T.bg; ctx.fillRect(cx - tw / 2 - pad, cy - th / 2 - pad, tw + pad * 2, th + pad * 2); ctx.globalAlpha = gain(c, t); }
  lines.forEach((l, i) => {
    const y = cy - th / 2 + lh * (i + 0.5);
    if (T.outline) { ctx.lineWidth = T.outline * 2; ctx.lineJoin = 'round'; ctx.strokeStyle = T.outlineColor; ctx.strokeText(l, cx, y); }
    ctx.fillStyle = T.color; ctx.fillText(l, cx, y);
  });
  ctx.restore(); pv.boxes.push({ id: c.id, cx, cy, w: tw + pad * 2, h: th + pad * 2, rot: 0, kind: 'text' });
}
function drawSel(b, W) {
  const ctx = pv.ctx, u = 1 / (pv.c.getBoundingClientRect().width / W || 1);
  ctx.save(); ctx.translate(b.cx, b.cy); ctx.rotate(b.rot * Math.PI / 180); ctx.strokeStyle = '#fff'; ctx.lineWidth = 2 * u; ctx.setLineDash([8 * u, 5 * u]);
  ctx.strokeRect(-b.w / 2, -b.h / 2, b.w, b.h); ctx.setLineDash([]); ctx.fillStyle = '#fff';
  const r = 7 * u; ctx.beginPath(); ctx.arc(b.w / 2, b.h / 2, r, 0, 7); ctx.fill(); ctx.restore();
}
// preview interaction: select / move / scale
const pvPt = e => { const r = pv.c.getBoundingClientRect(), { w, h } = S.p.canvas; return { x: (e.clientX - r.left) / r.width * w, y: (e.clientY - r.top) / r.height * h, u: w / r.width }; };
const inBox = (b, x, y) => { const a = -b.rot * Math.PI / 180, dx = x - b.cx, dy = y - b.cy, lx = dx * Math.cos(a) - dy * Math.sin(a), ly = dx * Math.sin(a) + dy * Math.cos(a); return Math.abs(lx) <= b.w / 2 && Math.abs(ly) <= b.h / 2; };
pv.c.addEventListener('pointerdown', e => {
  if (!S.p || S.playing) return; const p = pvPt(e), sb = pv.boxes.find(b => b.id === S.sel);
  let mode = null, hit = null;
  if (sb) { const a = sb.rot * Math.PI / 180, lx = (p.x - sb.cx) * Math.cos(-a) - (p.y - sb.cy) * Math.sin(-a), ly = (p.x - sb.cx) * Math.sin(-a) + (p.y - sb.cy) * Math.cos(-a);
    if (Math.hypot(lx - sb.w / 2, ly - sb.h / 2) < 16 * p.u) { mode = 'scale'; hit = sb; } }
  if (!hit) { hit = [...pv.boxes].reverse().find(b => inBox(b, p.x, p.y)); mode = 'move'; }
  if (!hit) { if (S.sel) select(null); return; }
  if (S.sel !== hit.id) select(hit.id);
  const c = selClip(); if (!c) return; pv.c.setPointerCapture(e.pointerId);
  S.pvDrag = { mode, x0: p.x, y0: p.y, tx: c.tf.x, ty: c.tf.y, s0: c.type === 'text' ? c.text.size : c.tf.scale, d0: Math.hypot(p.x - hit.cx, p.y - hit.cy) || 1, cx: hit.cx, cy: hit.cy, moved: false };
});
pv.c.addEventListener('pointermove', e => {
  const d = S.pvDrag; if (!d) return; const c = selClip(); if (!c) return; const p = pvPt(e), { w, h } = S.p.canvas;
  if (!d.moved) { d.moved = true; pushHistory(); }
  if (d.mode === 'move') { c.tf.x = round(d.tx + (p.x - d.x0) / w * 100, 1); c.tf.y = round(d.ty + (p.y - d.y0) / h * 100, 1); }
  else { const f = Math.hypot(p.x - d.cx, p.y - d.cy) / d.d0; if (c.type === 'text') c.text.size = round(clamp(d.s0 * f, 1, 40), 1); else c.tf.scale = round(clamp(d.s0 * f, 0.05, 8), 2); }
  requestDraw();
});
const pvEnd = () => { const d = S.pvDrag; S.pvDrag = null; if (d && d.moved) { renderInspector(); markDirty(); } };
pv.c.addEventListener('pointerup', pvEnd); pv.c.addEventListener('pointercancel', pvEnd);

// transport
function play() {
  if (S.playing || !S.p.clips.length) return; const dur = projDur(); if (S.t >= dur - 0.02) S.t = 0;
  S.playing = true; pv.w0 = performance.now(); pv.t0 = S.t; pv.raf = requestAnimationFrame(tick); updateTransport();
}
function pause() {
  if (!S.playing) return; S.playing = false; cancelAnimationFrame(pv.raf);
  pv.els.forEach(e => e.el.pause?.()); updateTransport(); requestDraw();
}
function tick(now) {
  S.t = pv.t0 + (now - pv.w0) / 1000; const dur = projDur();
  if (S.t >= dur) { S.t = dur; pause(); drawFrame(S.t); updatePlayhead(); return; }
  syncMedia(S.t, true); drawFrame(S.t); updatePlayhead(true); $('#tcNow').textContent = fmt(S.t); pv.raf = requestAnimationFrame(tick);
}
function seek(t) { S.t = clamp(t, 0, Math.max(projDur(), 0)); if (S.playing) { pv.w0 = performance.now(); pv.t0 = S.t; } updatePlayhead(!S.drag); updateTransport(); requestDraw(); }
function updateTransport() {
  $('#btnPlay').innerHTML = ic(S.playing ? 'pause' : 'play'); $('#tcNow').textContent = fmt(S.t); $('#tcDur').textContent = fmt(projDur());
}
$('#btnPlay').onclick = () => S.playing ? pause() : play();
$('#btnStart').onclick = () => seek(0); $('#btnEnd').onclick = () => seek(projDur());

// ───────────────────────── inspector
const getPath = (o, p) => p.split('.').reduce((a, k) => a?.[k], o);
function setPath(o, p, v) { const ks = p.split('.'), last = ks.pop(); ks.reduce((a, k) => a[k], o)[last] = v; }
const rng = (label, path, min, max, step, o = {}) => { const c = o.proj ? S.p : selClip(), div = o.div || 1, v = round((getPath(c, path) ?? 0) * div, 2);
  return `<label class="fld"><span>${label}</span><input type="range" data-p="${path}" data-div="${div}" data-unit="${o.unit || ''}" ${o.proj ? 'data-proj="1"' : ''} min="${min}" max="${max}" step="${step}" value="${v}"><output>${v}${o.unit || ''}</output></label>`; };
const tog = (label, path) => `<button class="btn sm ${getPath(selClip(), path) ? 'on' : ''}" data-tog="${path}">${label}</button>`;
const colorFld = (label, path) => `<label class="fld wide"><span>${label}</span><input type="color" data-p="${path}" value="${getPath(selClip(), path) || '#ffffff'}"></label>`;

function renderInspector() {
  const el = $('#inspector'), c = selClip();
  if (!c) {
    const cv = S.p.canvas;
    el.innerHTML = `<h3>Project</h3>
      <div class="hint">Canvas shape</div><div class="btns">${CANVASES.map(([n, w, h]) => `<button class="btn sm ${cv.w === w && cv.h === h ? 'on' : ''}" data-canvas="${w}x${h}">${n}</button>`).join('')}</div>
      <div class="hint">${cv.w}×${cv.h} · ${cv.fps} fps</div>
      <label class="fld wide"><span>Frame rate</span><select data-p="canvas.fps" data-proj="1" data-num="1">${[24, 25, 30, 50, 60].map(f => `<option ${f === cv.fps ? 'selected' : ''}>${f}</option>`).join('')}</select></label>
      <label class="fld wide"><span>Background</span><input type="color" data-p="bg" data-proj="1" value="${S.p.bg || '#000000'}"></label>
      <h3>Shortcuts</h3><div class="hint"><span class="kbd">Space</span> play · <span class="kbd">S</span> split · <span class="kbd">Del</span> delete (<span class="kbd">Shift</span> closes the gap)<br>
      <span class="kbd">←</span><span class="kbd">→</span> step a frame · <span class="kbd">Ctrl</span>+<span class="kbd">Z</span> undo · <span class="kbd">Ctrl</span>+<span class="kbd">D</span> duplicate<br>Drag text and images right in the preview; drag the corner dot to resize.</div>
      <h3>Tip</h3><div class="hint">Overlapping two clips with a fade in/out gives you a cross-dissolve. Clips on the Overlay track sit on top of Main.</div>`;
    return;
  }
  const k = kcls(c.type), vis = c.type === 'video' || c.type === 'image', m = S.mediaById[c.media];
  let h = `<h3 style="--c:var(--${{ v: 'video', im: 'image', au: 'audio', tx: 'textc' }[k]})"><i class="dot"></i>${c.type === 'text' ? 'Text' : cap(c.type)} clip<button class="btn sm" data-act="reset">Reset</button></h3>
    <div class="hint">${esc(c.type === 'text' ? c.text.content.split('\n')[0] : m ? m.name : 'Missing media')} · ${fmt(c.start)} → ${fmt(c.start + c.dur)}</div>`;
  if (c.type === 'text') {
    h += `<textarea data-p="text.content" rows="3" spellcheck="false">${esc(c.text.content)}</textarea>
      ${rng('Size', 'text.size', 1, 40, 0.5, { unit: '%' })}<div class="btns">${tog('Bold', 'text.bold')}</div>${colorFld('Colour', 'text.color')}
      ${rng('Box', 'text.bgOpacity', 0, 1, 0.05, { div: 100, unit: '%' })}${colorFld('Box colour', 'text.bg')}${rng('Outline', 'text.outline', 0, 12, 0.5)}${colorFld('Outline colour', 'text.outlineColor')}
      <h3>Position</h3>${rng('Across', 'tf.x', -100, 100, 0.5, { unit: '%' })}${rng('Down', 'tf.y', -100, 100, 0.5, { unit: '%' })}`;
  }
  if (vis) {
    h += `<h3>Layout</h3>${rng('Size', 'tf.scale', 5, 300, 1, { div: 100, unit: '%' })}${rng('Across', 'tf.x', -100, 100, 0.5, { unit: '%' })}${rng('Down', 'tf.y', -100, 100, 0.5, { unit: '%' })}
      ${rng('Rotate', 'tf.rot', -180, 180, 1, { unit: '°' })}${rng('Opacity', 'tf.opacity', 0, 1, 0.01, { div: 100, unit: '%' })}
      <div class="btns"><button class="btn sm ${c.tf.fit !== 'cover' ? 'on' : ''}" data-fit="contain">Fit inside</button><button class="btn sm ${c.tf.fit === 'cover' ? 'on' : ''}" data-fit="cover">Fill frame</button>${tog('Mirror', 'tf.flip')}</div>
      <h3>Adjust<button class="btn sm" data-act="resetfx">Reset</button></h3>${rng('Brightness', 'fx.brightness', -100, 100, 1)}${rng('Contrast', 'fx.contrast', 0, 200, 1, { unit: '%' })}${rng('Saturation', 'fx.saturation', 0, 300, 1, { unit: '%' })}
      ${rng('Hue', 'fx.hue', -180, 180, 1, { unit: '°' })}${rng('Blur', 'fx.blur', 0, 20, 0.5)}${rng('Sharpen', 'fx.sharpen', 0, 100, 1)}${rng('Vignette', 'fx.vignette', 0, 100, 1)}
      <div class="btns">${tog('Black & white', 'fx.grayscale')}${tog('Sepia', 'fx.sepia')}${tog('Negative', 'fx.negative')}</div>
      <div class="hint">Sharpen isn't shown in the preview but is applied when you export.</div>`;
  }
  if (c.type === 'video' || c.type === 'audio') {
    h += `<h3>Speed</h3>${rng('Speed', 'speed', 0.25, 4, 0.05, { unit: '×' })}<h3>Sound</h3>${rng('Volume', 'volume', 0, 2, 0.05, { div: 100, unit: '%' })}`;
    if (c.type === 'video') h += `<div class="btns">${tog('Mute clip', 'muted')}</div>`;
  }
  h += `<h3>Fade</h3>${rng('Fade in', 'fadeIn', 0, 5, 0.1, { unit: 's' })}${rng('Fade out', 'fadeOut', 0, 5, 0.1, { unit: 's' })}
    <h3>Actions</h3><div class="btns"><button class="btn sm" data-act="split">${ic('scissors')}Split</button><button class="btn sm" data-act="dup">${ic('copy')}Duplicate</button>
    ${vis || c.type === 'text' ? `<button class="btn sm" data-act="snap">${ic('camera')}Save frame</button>` : ''}<button class="btn sm danger" data-act="del">${ic('trash')}Delete</button></div>`;
  el.innerHTML = h;
}
const insp = $('#inspector');
insp.addEventListener('input', e => {
  const t = e.target, p = t.dataset.p; if (!p) return;
  if (!S._edit) { pushHistory(); S._edit = true; }
  const target = t.dataset.proj ? S.p : selClip(); if (!target) return;
  const div = parseFloat(t.dataset.div) || 1;
  let v = t.type === 'range' ? parseFloat(t.value) / div : t.dataset.num ? parseFloat(t.value) : t.value;
  if (p === 'speed') { const span = target.dur * target.speed; target.speed = v; target.dur = Math.max(0.1, span / v); } else setPath(target, p, v);
  const o = t.parentElement.querySelector('output'); if (o) o.textContent = round(parseFloat(t.value), 2) + (t.dataset.unit || '');
  if (!t.dataset.proj) renderRows(); else if (p === 'canvas.fps') updateTransport();
  requestDraw(); markDirty(); if (p === 'speed') updateTransport();
});
insp.addEventListener('change', () => { S._edit = false; renderFilters(); });
insp.addEventListener('click', e => {
  const b = e.target.closest('button'); if (!b) return; const c = selClip();
  if (b.dataset.canvas) { pushHistory(); const [w, h] = b.dataset.canvas.split('x').map(Number); S.p.canvas.w = w; S.p.canvas.h = h; fitCanvas(); renderInspector(); return markDirty(); }
  if (!c) return;
  if (b.dataset.tog) { pushHistory(); setPath(c, b.dataset.tog, !getPath(c, b.dataset.tog)); return afterEdit(); }
  if (b.dataset.fit) { pushHistory(); c.tf.fit = b.dataset.fit; return afterEdit(); }
  const a = b.dataset.act; if (!a) return;
  if (a === 'split') splitAt(); else if (a === 'dup') dupSel(); else if (a === 'del') delSel(e.shiftKey); else if (a === 'snap') snapshotFrame();
  else if (a === 'resetfx') { pushHistory(); c.fx = { ...DEFAULT_FX }; afterEdit(); }
  else if (a === 'reset') { pushHistory(); if (c.fx) c.fx = { ...DEFAULT_FX }; if (c.tf) c.tf = c.type === 'text' ? { scale: 1, x: 0, y: 30, rot: 0, opacity: 1 } : { ...DEFAULT_TF }; c.speed = 1; c.volume = 1; c.fadeIn = 0; c.fadeOut = 0; c.muted = false; afterEdit(); }
});

// ───────────────────────── jobs tray
let pollTimer = 0;
const pollSoon = () => { clearTimeout(pollTimer); pollTimer = setTimeout(pollJobs, 150); };
async function pollJobs() {
  let busy = false;
  try {
    const jobs = await api('/api/jobs'); const first = S.jobSeen === null; if (first) S.jobSeen = {};
    for (const j of jobs) {
      if (S.jobSeen[j.id] !== j.status) {
        S.jobSeen[j.id] = j.status;
        if (!first) {
          if (j.status === 'done' && (j.kind === 'proxy' || j.kind === 'import')) { await reloadMedia(); if (j.kind === 'import') toast(j.title); }
          if (j.status === 'failed' && j.kind === 'import') toast('Download failed: ' + (j.message || 'unknown error'), 'bad');
          if (j.status === 'done' && j.kind === 'export') toast('Export finished');
        }
      }
      if (j.status === 'queued' || j.status === 'running') busy = true;
    }
    S.jobs = jobs; renderTray();
  } catch { /* server restarting */ }
  pollTimer = setTimeout(pollJobs, busy || S.uploads.length ? 800 : 3000);
}
function renderTray() {
  const items = [];
  S.uploads.forEach(u => items.push(`<div class="job"><div class="t"><b>Uploading ${esc(u.name)}</b></div><div class="bar"><i style="width:${Math.round(u.p * 100)}%"></i></div></div>`));
  S.jobs.filter(j => !S.dismissed.has(j.id) && !(j.kind === 'proxy' && j.status !== 'running' && j.status !== 'queued') && !(j.kind === 'import' && j.status === 'done') && j.status !== 'cancelled').forEach(j => {
    const live = j.status === 'running' || j.status === 'queued';
    items.push(`<div class="job ${j.status}"><div class="t"><b>${esc(j.title)}</b>${live ? `<button class="x" data-cancel="${j.id}" title="Cancel">${ic('x')}</button>` : `<button class="x" data-dismiss="${j.id}" title="Dismiss">${ic('x')}</button>`}</div>
      ${live ? `<div class="bar"><i style="width:${Math.round(j.progress * 100)}%"></i></div>${j.message && j.kind === 'import' ? `<div class="m">${esc(j.message)}</div>` : ''}` : ''}
      ${j.status === 'failed' ? `<div class="m">${esc(j.message || 'Failed')}</div>` : ''}
      ${j.status === 'done' && j.kind === 'export' ? `<div class="m ok">Saved ${mb(j.result.size)}</div><div class="btns"><a class="btn sm" href="/exports/${encodeURIComponent(j.result.file)}" download>${ic('download')}Download</a></div>` : ''}</div>`);
  });
  $('#tray').innerHTML = items.join('');
}
$('#tray').addEventListener('click', e => {
  const c = e.target.closest('[data-cancel]'), d = e.target.closest('[data-dismiss]');
  if (c) api(`/api/jobs/${c.dataset.cancel}/cancel`, { method: 'POST', body: {} }).then(pollSoon);
  if (d) { S.dismissed.add(d.dataset.dismiss); renderTray(); }
});

// ───────────────────────── modals: export + projects
function openModal(html, mount) {
  closeModal(); const bg = document.createElement('div'); bg.className = 'modal-bg'; bg.innerHTML = `<div class="modal" role="dialog" aria-modal="true">${html}</div>`;
  bg.addEventListener('pointerdown', e => { if (e.target === bg) closeModal(); }); $('#modalRoot').appendChild(bg); hydrateIcons(bg); mount && mount(bg.firstChild);
}
const closeModal = () => { $('#modalRoot').innerHTML = ''; };
const FORMATS = [['mp4', 'MP4', 'H.264 + AAC, plays anywhere'], ['webm', 'WebM', 'VP9 + Opus, slower'], ['gif', 'GIF', 'Silent, 480 px wide'], ['mp3', 'MP3', 'Audio only'], ['png', 'PNG', 'Current frame']];
function openExport() {
  if (!S.p.clips.length) return toast('Add something to the timeline first');
  const o = { format: 'mp4', scale: 1, crf: 23 }, cv = S.p.canvas;
  const draw = root => {
    const sz = o.format === 'gif' ? '480 px wide' : `${Math.round(cv.w * o.scale / 2) * 2}×${Math.round(cv.h * o.scale / 2) * 2}`;
    root.innerHTML = `<h2>Export<button class="btn sm" data-close>${ic('x')}</button></h2>
      <h4>Format</h4><div class="opts">${FORMATS.map(([k, n, d]) => `<button class="opt ${o.format === k ? 'on' : ''}" data-f="${k}"><b>${n}</b><small>${d}</small></button>`).join('')}</div>
      ${['mp4', 'webm', 'gif', 'png'].includes(o.format) ? `<h4>Size</h4><div class="opts">${[[1, 'Full'], [0.667, 'Medium'], [0.5, 'Small'], [0.333, 'Tiny']].map(([s, n]) => `<button class="opt ${o.scale === s ? 'on' : ''}" data-s="${s}"><b>${n}</b><small>${Math.round(cv.w * s / 2) * 2}×${Math.round(cv.h * s / 2) * 2}</small></button>`).join('')}</div>` : ''}
      ${['mp4', 'webm'].includes(o.format) ? `<h4>Quality</h4><div class="opts">${[[18, 'High', 'Larger file'], [23, 'Balanced', 'Recommended'], [28, 'Small', 'Smaller file']].map(([q, n, d]) => `<button class="opt ${o.crf === q ? 'on' : ''}" data-q="${q}"><b>${n}</b><small>${d}</small></button>`).join('')}</div>` : ''}
      <p class="hint" style="margin-top:14px">${o.format === 'png' ? `Saves the frame at ${fmt(S.t)}.` : `${fmtDur(projDur())} long · ${o.format === 'mp3' ? 'audio only' : sz}.`} Files are saved on this machine in <code>${esc(S.status?.export_dir || 'exports')}</code> and listed under Projects.</p>
      <div class="btns" style="justify-content:flex-end"><button class="btn" data-close>Cancel</button><button class="btn cta" data-go>${ic('download')}${o.format === 'png' ? 'Save frame' : 'Start export'}</button></div>`;
    hydrateIcons(root);
  };
  openModal('', root => {
    draw(root);
    root.addEventListener('click', async e => {
      const b = e.target.closest('button'); if (!b) return;
      if (b.dataset.close !== undefined) return closeModal();
      if (b.dataset.f) { o.format = b.dataset.f; return draw(root); }
      if (b.dataset.s) { o.scale = +b.dataset.s; return draw(root); }
      if (b.dataset.q) { o.crf = +b.dataset.q; return draw(root); }
      if (b.dataset.go !== undefined) {
        pause(); await saveNow();
        try { await api(o.format === 'png' ? '/api/frame' : '/api/export', { method: 'POST', body: { project: S.p, opts: { ...o, frame_at: S.t } } }); closeModal(); pollSoon(); toast('Rendering started — progress is bottom right'); }
        catch (err) { toast(err.message, 'bad'); }
      }
    });
  });
}
function snapshotFrame() { pause(); api('/api/frame', { method: 'POST', body: { project: S.p, opts: { scale: 1, frame_at: S.t } } }).then(() => { pollSoon(); toast('Saving frame…'); }).catch(e => toast(e.message, 'bad')); }
$('#btnExport').onclick = openExport;

async function openProjects() {
  const [ps, ex] = await Promise.all([api('/api/projects'), api('/api/exports')]);
  openModal(`<h2>Projects<button class="btn sm" data-close>${ic('x')}</button></h2>
    <div class="btns"><button class="btn" data-new>${ic('plus')}New project</button></div>
    <div class="list">${ps.map(p => `<div class="it"><b>${esc(p.name)}${p.id === S.p.id ? ' (open)' : ''}</b><span>${p.clips} clips · ${new Date(p.updated * 1000).toLocaleString()}</span>
      ${p.id === S.p.id ? '' : `<button class="btn sm" data-open="${p.id}">Open</button>`}<button class="btn sm danger" data-del="${p.id}" title="Delete project">${ic('trash')}</button></div>`).join('')}</div>
    <h4>Exports</h4><div class="list">${ex.length ? ex.slice(0, 30).map(f => `<div class="it"><b>${esc(f.name)}</b><span>${mb(f.size)}</span><a class="btn sm" href="/exports/${encodeURIComponent(f.name)}" download>${ic('download')}</a>
      <button class="btn sm danger" data-delex="${esc(f.name)}" title="Delete file">${ic('trash')}</button></div>`).join('') : '<p class="dim">Nothing exported yet.</p>'}</div>`, root => {
    root.addEventListener('click', async e => {
      const b = e.target.closest('button'); if (!b) return;
      if (b.dataset.close !== undefined) closeModal();
      else if (b.dataset.new !== undefined) { await saveNow(); const p = await api('/api/projects', { method: 'POST', body: { name: 'Untitled project' } }); closeModal(); loadProject(p); }
      else if (b.dataset.open) { await saveNow(); closeModal(); loadProject(await api('/api/projects/' + b.dataset.open)); }
      else if (b.dataset.del) { if (confirm('Delete this project? Media files stay in your library.')) { await api('/api/projects/' + b.dataset.del, { method: 'DELETE' }); openProjects(); } }
      else if (b.dataset.delex) { if (confirm('Delete this exported file?')) { await api('/api/exports/' + encodeURIComponent(b.dataset.delex), { method: 'DELETE' }); openProjects(); } }
    });
  });
}
$('#btnProjects').onclick = openProjects;
$('#projName').addEventListener('input', e => { S.p.name = e.target.value || 'Untitled'; markDirty(); });

// ───────────────────────── keyboard + mobile sheets
addEventListener('keydown', e => {
  if (e.key === 'Escape') return closeModal();
  if (e.target.closest('input:not([type=range]):not([type=checkbox]), textarea, select') || $('.modal-bg')) return;
  const mod = e.ctrlKey || e.metaKey, fr = 1 / (S.p?.canvas.fps || 30);
  if (e.code === 'Space') { e.preventDefault(); S.playing ? pause() : play(); }
  else if (mod && e.key.toLowerCase() === 'z') { e.preventDefault(); e.shiftKey ? redo() : undo(); }
  else if (mod && e.key.toLowerCase() === 'y') { e.preventDefault(); redo(); }
  else if (mod && e.key.toLowerCase() === 'd') { e.preventDefault(); dupSel(); }
  else if (e.key === 's' || e.key === 'S') { if (!mod) splitAt(); }
  else if (e.key === 'Delete' || e.key === 'Backspace') { e.preventDefault(); delSel(e.shiftKey); }
  else if (e.key === 'ArrowLeft') { e.preventDefault(); seek(S.t - (e.shiftKey ? 1 : fr)); }
  else if (e.key === 'ArrowRight') { e.preventDefault(); seek(S.t + (e.shiftKey ? 1 : fr)); }
  else if (e.key === 'Home') seek(0); else if (e.key === 'End') seek(projDur());
  else if (e.key === '=' || e.key === '+') { S.zoom = clamp(S.zoom * 1.25, 10, 400); $('#zoom').value = S.zoom; renderTimeline(); }
  else if (e.key === '-') { S.zoom = clamp(S.zoom / 1.25, 10, 400); $('#zoom').value = S.zoom; renderTimeline(); }
});
$('.mnav').addEventListener('click', e => {
  const b = e.target.closest('button'); if (!b) return; const which = b.dataset.sheet;
  $('#left').classList.toggle('open', which === 'left' && !$('#left').classList.contains('open')); $('#right').classList.toggle('open', which === 'right' && !$('#right').classList.contains('open'));
  $$('.mnav button').forEach(x => x.classList.toggle('on', (x.dataset.sheet === 'left' && $('#left').classList.contains('open')) || (x.dataset.sheet === 'right' && $('#right').classList.contains('open')) || (x.dataset.sheet === 'stage' && !$('#left').classList.contains('open') && !$('#right').classList.contains('open'))));
  setTimeout(fitCanvas, 220);
});

// ───────────────────────── boot
function loadProject(p) {
  pause(); p.canvas = { w: 1920, h: 1080, fps: 30, ...(p.canvas || {}) }; p.clips = p.clips || []; p.bg = p.bg || '#000000';
  p.clips.forEach(c => { c.speed = c.speed || 1; c.fadeIn = c.fadeIn || 0; c.fadeOut = c.fadeOut || 0; if (c.fx) c.fx = { ...DEFAULT_FX, ...c.fx }; if (c.tf && c.type !== 'text') c.tf = { ...DEFAULT_TF, ...c.tf }; });
  pv.els.forEach(e => e.el.pause?.()); pv.els.clear();
  S.p = p; S.sel = null; S.t = 0; S.undo = []; S.redo = []; S.dirty = false; localStorage.setItem('cf_last', p.id);
  $('#projName').value = p.name; $('#saveState').textContent = 'Saved'; $('#saveState').classList.remove('busy');
  fitCanvas(); renderTimeline(); renderInspector(); renderFilters(); updateTransport(); updateUndo(); requestDraw();
  setTimeout(() => { if (p.clips.length) $('#btnFit').click(); }, 0);
}
async function boot() {
  hydrateIcons(); renderLabels(); renderTextPane();
  try {
    S.status = await api('/api/status'); indexMedia(await api('/api/media'));
    if (!S.status.tools.font) toast('No font found for text clips — install fonts-dejavu-core (Mint) or ttf-dejavu (Termux).', 'bad');
    ['bold', 'regular'].forEach(w => new FontFace('CFText', `url(/font/${w})`, { weight: w === 'bold' ? '700' : '400' }).load().then(f => { document.fonts.add(f); requestDraw(); }).catch(() => {}));
    renderMedia(); renderWeb();
    const last = localStorage.getItem('cf_last'); let p = null;
    if (last) { try { p = await api('/api/projects/' + last); } catch { /* deleted */ } }
    if (!p) { const list = await api('/api/projects'); p = list.length ? await api('/api/projects/' + list[0].id) : await api('/api/projects', { method: 'POST', body: { name: 'Untitled project' } }); }
    loadProject(p); pollJobs();
  } catch (e) { document.body.insertAdjacentHTML('beforeend', `<div class="modal-bg"><div class="modal"><h2>Can't reach ClipForge</h2><p>${esc(e.message)}</p></div></div>`); }
}
boot();
