/* Baixaí — lógica da interface */
'use strict';

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const api = () => window.pywebview.api;
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

/* ------------------------------------------------------------ plataformas */
const ALL = ['video', 'audio', 'image'];
const PLATFORMS = [
  { id: 'youtube', name: 'YouTube', color: '#FF2D3D', domains: ['youtube.com', 'youtu.be', 'youtube-nocookie.com'], modes: ALL, gallery: false },
  { id: 'tiktok', name: 'TikTok', color: '#FF2C6A', domains: ['tiktok.com'], modes: ALL, gallery: true },
  { id: 'twitter', name: 'X / Twitter', short: 'X / Twitter', color: '#E7E9EA', domains: ['twitter.com', 'x.com', 'fxtwitter.com', 'vxtwitter.com', 'fixupx.com', 't.co'], modes: ALL, gallery: true },
  { id: 'instagram', name: 'Instagram', color: '#F0466E', domains: ['instagram.com', 'instagr.am'], modes: ALL, gallery: true, note: 'O Instagram costuma exigir login. Se der erro, ative os cookies do navegador nas' },
  { id: 'spotify', name: 'Spotify', color: '#1ED760', domains: ['spotify.com', 'spotify.link'], modes: ['audio', 'image'], gallery: false, info: 'O Spotify não libera o áudio para download. Eu pego título, artista, álbum e capa do Spotify e baixo a mesma música do YouTube Music, conferindo a duração. Funciona com música, álbum e playlist.' },
  { id: 'facebook', name: 'Facebook', color: '#2D7FFF', domains: ['facebook.com', 'fb.watch', 'fb.com'], modes: ALL, gallery: false },
  { id: 'reddit', name: 'Reddit', color: '#FF5414', domains: ['reddit.com', 'redd.it'], modes: ALL, gallery: true },
  { id: 'twitch', name: 'Twitch', color: '#A970FF', domains: ['twitch.tv'], modes: ALL, gallery: false },
  { id: 'kick', name: 'Kick', color: '#53FC18', domains: ['kick.com'], modes: ALL, gallery: false },
  { id: 'soundcloud', name: 'SoundCloud', short: 'SoundCloud', color: '#FF6A1A', domains: ['soundcloud.com', 'on.soundcloud.com'], modes: ['audio', 'image'], gallery: false },
  { id: 'vimeo', name: 'Vimeo', color: '#1AB7EA', domains: ['vimeo.com'], modes: ALL, gallery: false },
  { id: 'pinterest', name: 'Pinterest', color: '#F0283B', domains: ['pinterest.com', 'pin.it', 'pinterest.com.br'], modes: ALL, gallery: true },
  { id: 'bluesky', name: 'Bluesky', color: '#3B9BFF', domains: ['bsky.app'], modes: ALL, gallery: true },
  { id: 'other', name: 'Outro site', short: 'Outro', color: '#9aa3b5', domains: [], modes: ALL, gallery: true },
];
const PF = Object.fromEntries(PLATFORMS.map((p) => [p.id, p]));

function detectPlatform(url) {
  let host = '';
  try { host = new URL(url.trim()).hostname.toLowerCase().replace(/^www\.|^m\.|^mobile\.|^music\./, ''); } catch { return null; }
  for (const p of PLATFORMS) {
    if (p.domains.some((d) => host === d || host.endsWith('.' + d))) return p.id;
  }
  if (/^pinterest\./.test(host)) return 'pinterest';
  return host ? 'other' : null;
}

/* ---------------------------------------------------------------- opções */
const VFMTS = [
  { v: 'mp4', t: 'MP4', s: 'o mais comum' },
  { v: 'mkv', t: 'MKV', s: 'sem perdas' },
  { v: 'webm', t: 'WEBM', s: 'VP9 / web' },
  { v: 'mov', t: 'MOV', s: 'Apple / edição' },
];
const AFMTS = [
  { v: 'mp3', t: 'MP3', s: 'universal', lossy: true },
  { v: 'wav', t: 'WAV', s: 'sem compressão', lossy: false },
  { v: 'flac', t: 'FLAC', s: 'sem perdas', lossy: false },
  { v: 'm4a', t: 'M4A', s: 'AAC · Apple', lossy: true },
  { v: 'opus', t: 'OPUS', s: 'leve e ótimo', lossy: true },
  { v: 'ogg', t: 'OGG', s: 'Vorbis', lossy: true },
];
const ABRS = [
  { v: '320', t: '320 kbps', s: 'máxima' },
  { v: '256', t: '256 kbps', s: 'alta' },
  { v: '192', t: '192 kbps', s: 'boa' },
  { v: '128', t: '128 kbps', s: 'leve' },
];
const IFMTS = [
  { v: 'original', t: 'Original', s: 'como veio' },
  { v: 'jpg', t: 'JPG', s: 'compatível' },
  { v: 'png', t: 'PNG', s: 'sem perdas' },
  { v: 'webp', t: 'WEBP', s: 'leve' },
];
const GENERIC_Q = [2160, 1440, 1080, 720, 480, 360];
const QTAG = { 4320: '8K', 2160: '4K', 1440: '2K', 1080: 'FHD', 720: 'HD' };

const state = {
  platform: null, platformAuto: false,
  info: null, analyzing: false, token: 0, analyzedUrl: '',
  images: null, imgToken: 0,
  mode: 'video', vfmt: 'mp4', quality: 'best', compat: true,
  afmt: 'mp3', abr: '320', meta: true,
  isrc: 'post', ifmt: 'original',
  trim: false, playlist: false,
  settings: {},
};
const jobEls = new Map();
const jobThumbs = {};
const jobReqs = {};

/* ------------------------------------------------------------------ util */
function hydrateIcons(root = document) {
  $$('i[data-ic]', root).forEach((el) => { el.outerHTML = icon(el.dataset.ic); });
}
function toast(msg, kind = '', ms = 3200) {
  const el = document.createElement('div');
  el.className = 'toast ' + kind;
  el.innerHTML = icon(kind === 'ok' ? 'check' : kind === 'err' ? 'alert' : 'spark') + `<span>${esc(msg)}</span>`;
  $('#toasts').appendChild(el);
  setTimeout(() => { el.classList.add('out'); setTimeout(() => el.remove(), 300); }, ms);
}
function humanSize(n) {
  if (!n) return '';
  const u = ['B', 'KB', 'MB', 'GB'];
  let i = 0;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
  return (i < 2 ? n.toFixed(0) : n.toFixed(n >= 100 ? 0 : 1)) + ' ' + u[i];
}
function fmtCount(n) {
  if (!n) return '';
  if (n >= 1e9) return (n / 1e9).toFixed(1).replace('.0', '') + ' bi';
  if (n >= 1e6) return (n / 1e6).toFixed(1).replace('.0', '') + ' mi';
  if (n >= 1e3) return (n / 1e3).toFixed(1).replace('.0', '') + ' mil';
  return String(n);
}
function fmtDate(d) { return d && d.length === 8 ? `${d.slice(6)}/${d.slice(4, 6)}/${d.slice(0, 4)}` : ''; }
function extractUrls(text) {
  const m = (text || '').match(/https?:\/\/[^\s"'<>]+/g) || [];
  return [...new Set(m.map((u) => u.replace(/[),.;]+$/, '')))];
}
function parseTime(t) {
  t = (t || '').trim().replace(',', '.');
  if (!t) return null;
  if (!/^\d+(?::\d{1,2}){0,2}(?:\.\d+)?$/.test(t)) return NaN;
  return t.split(':').reduce((acc, p) => acc * 60 + parseFloat(p), 0);
}
function curUrl() { return $('#url').value.trim(); }

/* ------------------------------------------------------- renderização UI */
function renderPlatforms() {
  const box = $('#platforms');
  box.innerHTML = PLATFORMS.map((p) => `
    <button class="pf" data-pf="${p.id}" style="--brand:${p.color}" title="${esc(p.name)}">
      ${brandIcon(p.id)}<span>${esc(p.short || p.name)}</span>
    </button>`).join('');
  box.addEventListener('click', (e) => {
    const b = e.target.closest('.pf');
    if (!b) return;
    setPlatform(b.dataset.pf, false);
  });
}

function setPlatform(id, auto) {
  state.platform = id;
  state.platformAuto = auto;
  $$('.pf').forEach((b) => {
    const on = b.dataset.pf === id;
    b.classList.toggle('on', on);
    b.querySelector('.tag')?.remove();
    if (on && auto) b.insertAdjacentHTML('beforeend', '<span class="tag">auto</span>');
  });
  const p = PF[id];
  $('#urlIcon').innerHTML = p && id !== 'other' ? `<span style="--brand:${p.color}" class="pfi">${brandIcon(id)}</span>` : icon('link');
  const svg = $('#urlIcon .brand');
  if (svg) svg.style.fill = p.color;
  $('#url').placeholder = p && id !== 'other' ? `Cole o link do ${p.name} (Ctrl+V)…` : 'Cole o link aqui (Ctrl+V)…';
  $('#detectHint').textContent = auto ? `detectei pelo link` : (id ? 'escolhida por você' : 'detecto sozinho quando você cola o link');
  const note = $('#pfNote');
  note.classList.toggle('info', !!(p && p.info));
  if (p && p.info) {
    note.innerHTML = icon('spark') + `<span>${esc(p.info)}</span>`;
    note.hidden = false;
  } else if (p && p.note && !(state.settings.cookies_browser || state.settings.cookies_file)) {
    note.innerHTML = icon('cookie') + `<span>${esc(p.note)} <a data-open-settings>Configurações</a>.</span>`;
    note.hidden = false;
  } else note.hidden = true;
  applyModeAvailability();
}

function applyModeAvailability() {
  const p = PF[state.platform] || PF.other;
  let modes = [...p.modes];
  if (state.info && state.info.ok) {
    if (!state.info.has_video) modes = modes.filter((m) => m !== 'video');
  }
  $$('#modeTabs .tab').forEach((t) => { t.disabled = !modes.includes(t.dataset.mode); });
  if (!modes.includes(state.mode)) setMode(modes[0], true);
  // fontes de imagem
  const gallery = p.gallery;
  renderSeg('#isrc', [
    ...(gallery ? [{ v: 'post', t: 'Fotos do post', s: 'todas as imagens' }] : []),
    { v: 'thumb', t: 'Capa / miniatura', s: 'thumbnail em alta' },
  ], gallery ? state.isrc : 'thumb', (v) => { state.isrc = v; onImageSource(); });
  if (!gallery) state.isrc = 'thumb';
  onImageSource(true);
}

function setMode(mode, silent) {
  state.mode = mode;
  $$('#modeTabs .tab').forEach((t) => t.classList.toggle('on', t.dataset.mode === mode));
  $$('.panel').forEach((p) => p.classList.toggle('on', p.dataset.panel === mode));
  $('#trimRow').hidden = mode === 'image';
  updatePlaylistRow();
  if (mode === 'image') onImageSource();
  updateSummary();
  if (!silent) saveLast();
}

function renderSeg(sel, items, current, onPick) {
  const box = $(sel);
  box.innerHTML = items.map((it) => `
    <button class="opt ${String(it.v) === String(current) ? 'on' : ''}" data-v="${esc(it.v)}">
      <span class="row">${esc(it.t)}${it.badge ? `<span class="badge-q">${esc(it.badge)}</span>` : ''}</span>${it.s ? `<small>${esc(it.s)}</small>` : ''}
    </button>`).join('');
  box.onclick = (e) => {
    const b = e.target.closest('.opt');
    if (!b) return;
    $$('.opt', box).forEach((o) => o.classList.toggle('on', o === b));
    onPick(b.dataset.v);
    updateSummary();
    saveLast();
  };
}

function renderQualities() {
  const info = state.info && state.info.ok ? state.info : null;
  const qs = info && info.qualities && info.qualities.length ? info.qualities : null;
  let items;
  if (qs) {
    const top = qs[0];
    items = [{ v: 'best', t: 'Melhor', s: `${top.p}p${top.fps > 30 ? top.fps : ''}${top.size ? ' · ~' + humanSize(top.size) : ''}` }];
    for (const q of qs) {
      const sub = [q.fps > 30 ? q.fps + ' fps' : '', q.size ? '~' + humanSize(q.size) : ''].filter(Boolean).join(' · ');
      items.push({ v: q.p, t: `${q.p}p`, s: sub || ' ', badge: QTAG[q.p] || '' });
    }
    if (state.quality !== 'best' && !qs.some((q) => String(q.p) === String(state.quality))) {
      const cap = parseInt(state.quality, 10);
      const pick = qs.find((q) => q.p <= cap);
      state.quality = pick ? pick.p : 'best';
    }
    $('#qualHint').textContent = `${qs.length} disponíve${qs.length > 1 ? 'is' : 'l'}`;
  } else {
    items = [{ v: 'best', t: 'Melhor', s: 'a maior que tiver' }, ...GENERIC_Q.map((p) => ({ v: p, t: `${p}p`, s: 'ou a mais próxima', badge: QTAG[p] || '' }))];
    $('#qualHint').textContent = info ? '' : 'analise o link para ver as disponíveis';
  }
  renderSeg('#quality', items, state.quality, (v) => { state.quality = v === 'best' ? 'best' : parseInt(v, 10); });
}

function renderAudioOpts() {
  renderSeg('#afmt', AFMTS, state.afmt, (v) => { state.afmt = v; renderAudioOpts(); });
  const lossy = AFMTS.find((a) => a.v === state.afmt)?.lossy;
  $('#abrField').hidden = !lossy;
  renderSeg('#abr', ABRS, state.abr, (v) => { state.abr = v; });
}

function setSwitch(id, on) {
  const el = $('#' + id);
  el.classList.toggle('on', !!on);
  el.setAttribute('aria-checked', on ? 'true' : 'false');
}

function updatePlaylistRow() {
  const info = state.info && state.info.ok ? state.info : null;
  const show = info && state.mode !== 'image' && (info.kind === 'playlist' || info.has_list);
  $('#plRow').hidden = !show;
  if (show) {
    if (info.kind === 'playlist') {
      $('#plText').textContent = info.spotify
        ? `${info.count} faixas, cada uma vira um arquivo numa pasta. Desligado = só a primeira.`
        : `${info.count} itens. Desligado = baixa só o primeiro.`;
    } else {
      $('#plText').textContent = 'O link é de um vídeo que faz parte de uma playlist.';
    }
  }
}

function updateSummary() {
  const n = extractUrls(curUrl()).length;
  let t = '';
  if (state.mode === 'video') {
    const q = state.quality === 'best' ? 'Melhor qualidade' : `${state.quality}p`;
    t = `${state.vfmt.toUpperCase()} · ${q}${state.compat && state.vfmt !== 'webm' ? ' · H.264' : ''}`;
  } else if (state.mode === 'audio') {
    const lossy = AFMTS.find((a) => a.v === state.afmt)?.lossy;
    t = `${state.afmt.toUpperCase()}${lossy ? ` · ${state.abr} kbps` : ' · sem perdas'}`;
  } else {
    t = `${state.isrc === 'thumb' ? 'Capa' : 'Fotos do post'} · ${state.ifmt === 'original' ? 'formato original' : state.ifmt.toUpperCase()}`;
  }
  if (state.trim && state.mode !== 'image') t += ' · trecho';
  if (state.playlist && !$('#plRow').hidden) t += ' · playlist inteira';
  $('#sumTitle').textContent = t;
  $('#sumPath').textContent = 'Salvar em ' + (state.settings.out_dir || '');
  const fmt = state.mode === 'video' ? state.vfmt.toUpperCase() : state.mode === 'audio' ? state.afmt.toUpperCase() : (state.isrc === 'thumb' ? 'capa' : 'imagens');
  $('#dlText').textContent = n > 1 ? `Baixar ${n} links` : `Baixar ${fmt}`;
  $('#btnClear').hidden = !curUrl();
}

/* ---------------------------------------------------------------- prévia */
function renderPreview() {
  const box = $('#preview');
  const urls = extractUrls(curUrl());
  box.className = 'preview';
  if (urls.length > 1) {
    box.innerHTML = `<div class="batch-ico">${icon('layers')}</div>
      <div class="meta"><div class="t">${urls.length} links colados</div>
      <div class="chips"><span class="chip">Todos vão pra fila com as opções abaixo</span></div></div>`;
    return;
  }
  if (state.analyzing) {
    box.innerHTML = `<div class="thumb skel"></div>
      <div class="meta"><div class="skel" style="height:16px;width:70%"></div><div class="skel" style="height:16px;width:45%"></div>
      <div class="chips"><span class="chip">${icon('search')}Analisando o link…</span></div></div>`;
    return;
  }
  const info = state.info;
  if (!info) {
    box.className = 'preview empty';
    box.innerHTML = `${icon('eye')}<span>Cole um link para ver a prévia, as qualidades e o tamanho.</span>`;
    return;
  }
  if (!info.ok) {
    box.className = 'preview error';
    const acts = [];
    if (wantsYtLogin(info, curUrl())) acts.push('<button class="btn primary sm" data-yt-login>' + brandIcon('youtube') + (yt.st.logged ? 'Entrar de novo no YouTube' : 'Entrar no YouTube') + '</button>');
    else if (info.hint === 'cookies') acts.push('<button class="btn sm" data-open-settings>' + icon('cookie') + 'Configurar cookies</button>');
    if (info.hint === 'update') acts.push('<button class="btn sm" data-open-settings>' + icon('refresh') + 'Atualizar motores</button>');
    if (info.hint === 'image' && state.mode !== 'image') acts.push('<button class="btn sm" data-goto-image>' + icon('image') + 'Ir para Imagem</button>');
    acts.push('<button class="btn ghost sm" data-reanalyze>' + icon('refresh') + 'Tentar de novo</button>');
    box.innerHTML = `${icon('alert', 'big')}<div class="msg"><b>${esc(info.message)}</b>
      ${info.raw && info.raw !== info.message ? `<span>${esc(info.raw)}</span>` : ''}
      <div class="actions">${acts.join('')}</div></div>`;
    return;
  }
  const p = PF[state.platform] || PF.other;
  const chips = [];
  chips.push(`<span class="chip" style="--brand:${p.color}">${brandIcon(p.id === 'other' ? 'x-none' : p.id)}${esc(p.id === 'other' ? (info.extractor || 'Site') : p.name)}</span>`);
  if (info.sp_kind) chips.push(`<span class="chip">${esc(info.sp_kind)}</span>`);
  if (info.uploader) chips.push(`<span class="chip">${icon('user')}${esc(info.uploader)}</span>`);
  if (info.kind === 'playlist') chips.push(`<span class="chip">${icon('list')}${info.count} ${info.spotify ? 'faixas' : 'itens'}</span>`);
  if (info.spotify) chips.push(`<span class="chip ok">${icon('music')}via YouTube Music</span>`);
  if (info.view_count) chips.push(`<span class="chip">${icon('eye')}${fmtCount(info.view_count)}</span>`);
  if (info.upload_date) chips.push(`<span class="chip">${icon('clock')}${fmtDate(info.upload_date)}</span>`);
  if (info.qualities && info.qualities.length) chips.push(`<span class="chip ok">até ${info.qualities[0].p}p${info.qualities[0].fps > 30 ? info.qualities[0].fps : ''}</span>`);
  else if (!info.has_video && !info.spotify) chips.push(`<span class="chip ok">${icon('music')}só áudio</span>`);
  const img = info.thumb_data
    ? `<div class="bg" style="background-image:url('${info.thumb_data}')"></div><img src="${info.thumb_data}" alt="">`
    : `<div class="noimg" style="--brand:${p.color}">${brandIcon(p.id)}</div>`;
  box.innerHTML = `<div class="thumb">${img}${info.duration_str ? `<span class="dur">${esc(info.duration_str)}</span>` : ''}</div>
    <div class="meta"><div class="t" title="${esc(info.title)}">${esc(info.title)}</div><div class="chips">${chips.join('')}</div></div>`;
  $$('.chip .brand', box).forEach((s) => { s.style.fill = p.color; });
}

/* ---------------------------------------------------------------- análise */
let debounce = null;
function scheduleAnalyze(delay = 550) {
  clearTimeout(debounce);
  debounce = setTimeout(() => {
    const urls = extractUrls(curUrl());
    if (urls.length === 1 && urls[0] !== state.analyzedUrl) analyze();
  }, delay);
}

async function analyze(force) {
  const urls = extractUrls(curUrl());
  if (urls.length !== 1) { renderPreview(); return; }
  const url = urls[0];
  if (!force && url === state.analyzedUrl && state.info) return;
  const det = detectPlatform(url);
  if (det && (state.platformAuto || !state.platform || state.platform !== det)) {
    if (state.platform && !state.platformAuto && state.platform !== det && det !== 'other') {
      toast(`Esse link é do ${PF[det].name} — troquei a plataforma.`);
    }
    if (!(det === 'other' && state.platform && !state.platformAuto)) setPlatform(det, true);
  }
  const token = ++state.token;
  state.analyzedUrl = url;
  state.analyzing = true;
  state.info = null;
  state.images = null;
  state.playlist = false; setSwitch('playlist', false);
  renderPreview();
  updatePlaylistRow();
  $('#btnAnalyze').disabled = true;
  let res;
  try { res = await api().analyze(url); } catch (e) { res = { ok: false, message: 'Falha interna ao analisar.', raw: String(e) }; }
  if (token !== state.token) return;
  state.analyzing = false;
  $('#btnAnalyze').disabled = false;
  state.info = res;
  // link que É uma playlist/álbum: o normal é querer tudo; vídeo dentro de playlist: só ele
  state.playlist = !!(res.ok && res.kind === 'playlist');
  setSwitch('playlist', state.playlist);
  renderPreview();
  renderQualities();
  applyModeAvailability();
  updatePlaylistRow();
  if (res.ok && state.mode === 'video' && !res.has_video) setMode('audio');
  if (!res.ok && res.hint === 'image' && (PF[state.platform] || PF.other).gallery) {
    setMode('image');
    state.isrc = 'post';
    applyModeAvailability();
  }
  if (state.mode === 'image') onImageSource();
  updateSummary();
}

function onImageSource(skipLoad) {
  $$('#isrc .opt').forEach((o) => o.classList.toggle('on', o.dataset.v === state.isrc));
  const g = $('#gallery');
  if (state.mode !== 'image' || state.isrc !== 'post') { g.hidden = true; updateSummary(); return; }
  const urls = extractUrls(curUrl());
  if (urls.length !== 1) { g.hidden = true; return; }
  if (!state.images && !skipLoad) loadImages(urls[0]);
  renderGallery();
  updateSummary();
}

async function loadImages(url) {
  const token = ++state.imgToken;
  state.images = { loading: true };
  renderGallery();
  let res;
  try { res = await api().analyze_images(url); } catch (e) { res = { ok: false, message: String(e) }; }
  if (token !== state.imgToken || url !== extractUrls(curUrl())[0]) return;
  state.images = res;
  renderGallery();
}

function renderGallery() {
  const g = $('#gallery');
  const im = state.images;
  if (state.mode !== 'image' || state.isrc !== 'post' || !im) { g.hidden = true; return; }
  g.hidden = false;
  g.className = 'gallery';
  if (im.loading) {
    g.innerHTML = `<div class="g skel"></div><div class="g skel"></div><div class="g skel"></div><span class="info">Procurando as imagens do post…</span>`;
    return;
  }
  if (!im.ok) {
    g.className = 'gallery err';
    g.innerHTML = `${icon('alert')}<span>${esc(im.message)}</span>${im.hint === 'cookies' ? ' <button class="btn sm" data-open-settings>' + icon('cookie') + 'Cookies</button>' : ''}`;
    return;
  }
  const thumbs = [im.preview, ...(im.previews || [])].filter(Boolean);
  const extra = im.count - thumbs.length;
  g.innerHTML = thumbs.map((t) => `<div class="g" style="background-image:url('${t}')"></div>`).join('') +
    (extra > 0 ? `<div class="more">+${extra}</div>` : '') +
    `<span class="info"><b>${im.count}</b> imagem${im.count === 1 ? '' : 'ns'}${im.videos ? ` · ${im.videos} vídeo(s) também` : ''}</span>`;
}

/* ---------------------------------------------------------------- baixar */
function buildOpts() {
  const o = {
    mode: state.mode, vfmt: state.vfmt, quality: state.quality, compat: state.compat,
    afmt: state.afmt, abr: state.abr, meta: state.meta,
    isrc: state.isrc, ifmt: state.ifmt,
    trim: state.trim && state.mode !== 'image', start: $('#tStart').value, end: $('#tEnd').value,
    playlist: state.playlist && !$('#plRow').hidden,
  };
  o.label = $('#sumTitle').textContent;
  return o;
}

async function download() {
  const urls = extractUrls(curUrl());
  if (!urls.length) { toast('Cole um link primeiro.', 'err'); $('#url').focus(); return; }
  const base = buildOpts();
  if (base.trim) {
    const s = parseTime(base.start), e = parseTime(base.end);
    $('#tStart').classList.toggle('bad', Number.isNaN(s));
    $('#tEnd').classList.toggle('bad', Number.isNaN(e) || (s != null && e != null && e <= s));
    if (Number.isNaN(s) || Number.isNaN(e)) { toast('Tempo do corte inválido. Use 1:23 ou 1:02:03.', 'err'); return; }
    if (s != null && e != null && e <= s) { toast('O fim do corte precisa ser depois do início.', 'err'); return; }
    if (s == null && e == null) base.trim = false;
  }
  const single = urls.length === 1;
  const info = single && state.info && state.info.ok && state.analyzedUrl === urls[0] ? state.info : null;
  $('#btnDownload').disabled = true;
  try {
    for (const u of urls) {
      const opts = { ...base, platform: detectPlatform(u) || state.platform || 'other' };
      if (info) {
        opts.title = info.title;
        opts.thumbnail = info.thumbnail;
      }
      if (single && state.images && state.images.ok) opts.img_count = state.images.count;
      const r = await api().start_download(u, opts);
      if (r && r.ok) {
        if (info && info.thumb_data) jobThumbs[r.id] = info.thumb_data;
        else if (single && state.images && state.images.ok && state.images.preview) jobThumbs[r.id] = state.images.preview;
        jobReqs[r.id] = { url: u, opts };
      } else toast(r?.message || 'Não consegui adicionar.', 'err');
    }
    toast(single ? 'Adicionado à fila' : `${urls.length} links adicionados à fila`, 'ok', 2000);
    if (!single) { $('#url').value = ''; resetInfo(); }
  } finally {
    $('#btnDownload').disabled = false;
  }
  refreshJobs();
}

function resetInfo() {
  state.info = null; state.images = null; state.analyzedUrl = ''; state.analyzing = false; state.token++;
  renderPreview(); renderQualities(); updatePlaylistRow(); applyModeAvailability(); updateSummary();
}

/* ------------------------------------------------------------------ fila */
const MODE_IC = { video: 'film', audio: 'music', image: 'image' };

function jobActions(j) {
  const b = (act, ic, title, cls = '') => `<button class="icon-btn ${cls}" data-act="${act}" title="${title}">${icon(ic)}</button>`;
  if (j.status === 'running' || j.status === 'queued') return b('cancel', 'x', 'Cancelar', 'danger');
  const out = [];
  if (j.status === 'done') {
    if (j.files.length === 1) out.push(b('open', 'play', 'Abrir arquivo'));
    out.push(b('reveal', 'folder', 'Mostrar na pasta'));
  } else {
    out.push(b('retry', 'refresh', 'Tentar de novo'));
  }
  out.push(b('remove', 'trash', 'Remover da lista', 'danger'));
  return out.join('');
}

function createJobEl(j) {
  const el = document.createElement('div');
  el.className = 'job';
  el.dataset.id = j.id;
  const p = PF[j.platform] || PF.other;
  const thumb = jobThumbs[j.id] ? `<img src="${jobThumbs[j.id]}" alt="">` : brandIcon(p.id);
  el.innerHTML = `
    <div class="job-thumb" style="--brand:${p.color}">${thumb}<span class="mode">${icon(MODE_IC[j.mode] || 'download')}</span></div>
    <div class="job-body">
      <div class="job-top"><div class="job-title"></div><div class="job-actions"></div></div>
      <div class="job-meta"><span class="lbl"></span></div>
      <div class="bar"><i></i></div>
      <div class="job-status"><span class="l"></span><span class="r"></span></div>
      <div class="job-err" hidden></div>
      <div class="job-files" hidden></div>
    </div>`;
  el.addEventListener('click', (e) => onJobClick(e, el.dataset.id));
  return el;
}

function updateJobEl(el, j) {
  $('.job-title', el).textContent = j.title;
  $('.job-title', el).title = j.title;
  $('.lbl', el).textContent = j.label || '';
  if (el.dataset.status !== j.status) {
    el.dataset.status = j.status;
    $('.job-actions', el).innerHTML = jobActions(j);
  }
  const bar = $('.bar', el);
  const running = j.status === 'running';
  bar.classList.toggle('indet', running && j.progress == null);
  $('.bar i', el).style.width = (j.status === 'done' ? 100 : (j.progress || 0)) + '%';
  bar.hidden = j.status === 'error' || j.status === 'canceled';
  const l = $('.job-status .l', el), r = $('.job-status .r', el);
  if (j.status === 'done') {
    l.innerHTML = icon('check') + 'Concluído';
    r.textContent = [j.size, j.files.length > 1 ? `${j.files.length} arquivos` : ''].filter(Boolean).join(' · ');
  } else if (running) {
    l.textContent = j.stage + (j.progress != null ? ` · ${Math.floor(j.progress)}%` : '');
    r.textContent = [j.speed, j.eta ? 'falta ' + j.eta : ''].filter(Boolean).join(' · ') || j.size || '';
  } else if (j.status === 'queued') {
    l.textContent = 'Na fila…'; r.textContent = '';
  } else if (j.status === 'canceled') {
    l.textContent = 'Cancelado'; r.textContent = '';
  } else {
    l.textContent = ''; r.textContent = '';
  }
  const err = $('.job-err', el);
  if (j.status === 'error' && j.error) {
    const key = JSON.stringify(j.error);
    if (err.dataset.key !== key) {
      err.dataset.key = key;
      const links = [];
      if (wantsYtLogin(j.error, j.url)) links.push('<a data-yt-login>Entrar no YouTube e tentar de novo</a>');
      else if (j.error.hint === 'cookies') links.push('<a data-open-settings>Configurar cookies</a>');
      if (j.error.hint === 'update') links.push('<a data-open-settings>Atualizar motores</a>');
      if (j.error.hint === 'image') links.push('<a data-act="as-image">Baixar como imagem</a>');
      err.innerHTML = `${esc(j.error.message)}${links.length ? '<br>' + links.join('') : ''}${j.error.raw && j.error.raw !== j.error.message ? `<span class="raw">${esc(j.error.raw)}</span>` : ''}`;
    }
    err.hidden = false;
  } else err.hidden = true;
  const files = $('.job-files', el);
  if (j.status === 'done' && j.files.length) {
    const name = j.files[0].split(/[\\/]/).pop();
    files.textContent = j.files.length > 1 ? `${name} + ${j.files.length - 1}` : name;
    files.title = j.files.join('\n');
    files.hidden = false;
  } else files.hidden = true;
}

function renderJobs(list) {
  const box = $('#queue');
  const ids = new Set(list.map((j) => j.id));
  for (const [id, el] of jobEls) if (!ids.has(id)) { el.remove(); jobEls.delete(id); }
  list.forEach((j, i) => {
    let el = jobEls.get(j.id);
    if (!el) { el = createJobEl(j); jobEls.set(j.id, el); }
    updateJobEl(el, j);
    if (box.children[i] !== el) box.insertBefore(el, box.children[i] || null);
  });
  $('#queueEmpty').hidden = list.length > 0;
  const active = list.filter((j) => j.status === 'running' || j.status === 'queued').length;
  $('#activeBadge').hidden = !active;
  $('#activeBadge').textContent = active;
  window.__jobs = list;
}

let refreshing = false;
async function refreshJobs() {
  if (refreshing) return;
  refreshing = true;
  try { renderJobs(await api().list_jobs()); } catch { /* janela fechando */ } finally { refreshing = false; }
}

async function onJobClick(e, id) {
  const j = (window.__jobs || []).find((x) => x.id === id);
  if (!j) return;
  const actEl = e.target.closest('[data-act]');
  if (!actEl) {
    if (e.target.closest('.job-files')) api().reveal(j.files[0]);
    return;
  }
  const act = actEl.dataset.act;
  if (act === 'cancel') await api().cancel(id);
  else if (act === 'open') { if (!(await api().open_file(j.files[0]))) toast('O arquivo não existe mais.', 'err'); }
  else if (act === 'reveal') { if (!(await api().reveal(j.files[0]))) toast('Abri a pasta de downloads.'); }
  else if (act === 'remove') await api().remove_job(id);
  else if (act === 'retry' || act === 'as-image') {
    const req = jobReqs[id];
    if (act === 'as-image' || !req) {
      $('#url').value = j.url;
      resetInfo();
      if (act === 'as-image') { setMode('image'); state.isrc = 'post'; }
      analyze(true);
      toast('Link de volta no campo — confira as opções e baixe.');
    } else await retryJob(id);
  }
  refreshJobs();
}

async function retryJob(id) {
  const req = jobReqs[id];
  if (!req) return false;
  const opts = { ...req.opts };
  const r = await api().start_download(req.url, opts);
  if (r.ok) { jobReqs[r.id] = { url: req.url, opts }; if (jobThumbs[id]) jobThumbs[r.id] = jobThumbs[id]; await api().remove_job(id); }
  return r.ok;
}

/* ------------------------------------------------------- conta do YouTube */
const yt = { st: { logged: false }, timer: null };

function isYoutubeUrl(u) { return detectPlatform(u || '') === 'youtube'; }
// erro que se resolve entrando no YouTube: o "não é um robô" e, no YouTube, o "exige login" (+18 etc.)
function wantsYtLogin(err, url) { return !!err && (err.hint === 'youtube' || (err.hint === 'cookies' && isYoutubeUrl(url))); }

function renderYt() {
  const box = $('#sYt');
  if (!box) return;
  const s = yt.st;
  const waiting = s.login === 'waiting';
  if (s.logged) {
    const since = s.since ? new Date(s.since * 1000).toLocaleDateString('pt-BR') : '';
    box.innerHTML = `<span class="chip ok">${icon('check')}Conectado${s.account ? ' como <b>' + esc(s.account) + '</b>' : ''}</span>
      ${since ? `<span class="hint">desde ${esc(since)}</span>` : ''}
      <span class="grow"></span>
      <button class="btn ghost sm" data-yt-login ${waiting ? 'disabled' : ''}>${icon('refresh')}Entrar de novo</button>
      <button class="btn ghost sm" data-yt-logout>Sair</button>`;
  } else {
    box.innerHTML = `<span class="chip">Não conectado</span><span class="grow"></span>
      <button class="btn primary sm" data-yt-login ${waiting ? 'disabled' : ''}>${waiting ? icon('refresh', 'spin') + 'Esperando o login…' : brandIcon('youtube') + 'Entrar no YouTube'}</button>`;
  }
}

async function refreshYt() {
  try { yt.st = await api().youtube_status(); } catch { /* janela fechando */ }
  renderYt();
  return yt.st;
}

async function ytLogin() {
  const r = await api().youtube_login();
  yt.st = r; renderYt();
  if (!r.ok) { toast(r.message || 'Não consegui abrir o login.', 'err', 5000); return; }
  toast('Entre na sua conta do Google na janela que abriu. Ela fecha sozinha quando terminar.', '', 6000);
  clearInterval(yt.timer);
  yt.timer = setInterval(async () => {
    const st = await refreshYt();
    if (st.login === 'waiting') return;
    clearInterval(yt.timer);
    if (st.login === 'done') { toast(st.message || 'YouTube conectado.', 'ok', 4500); afterYtLogin(); }
    else if (st.login === 'error') toast(st.message || 'O login não deu certo.', 'err', 6000);
  }, 1000);
}

// depois do login: refaz a prévia e tenta de novo os downloads que falharam por falta de login
async function afterYtLogin() {
  if (state.info && !state.info.ok && wantsYtLogin(state.info, curUrl())) analyze(true);
  const failed = (window.__jobs || []).filter((j) => j.status === 'error' && wantsYtLogin(j.error, j.url) && jobReqs[j.id]);
  let n = 0;
  for (const j of failed) if (await retryJob(j.id)) n++;
  if (n) toast(`Tentando de novo ${n} download${n > 1 ? 's' : ''} que tinha${n > 1 ? 'm' : ''} falhado.`, 'ok');
  refreshJobs();
}

async function ytLogout() {
  yt.st = await api().youtube_logout();
  renderYt();
  toast('Você saiu da conta do YouTube neste PC.');
}

/* ---------------------------------------------------------- configurações */
function openSettings() {
  const s = state.settings;
  $('#sOutDir').value = s.out_dir || '';
  $('#sName').value = s.name_template || 'title';
  $('#sBrowser').value = s.cookies_browser || '';
  $('#sCookieFile').value = s.cookies_file || '';
  $('#sParallel').value = String(s.max_parallel || 3);
  setSwitch('sGpu', s.use_gpu !== false);
  renderYt();
  refreshYt();
  $('#settingsModal').hidden = false;
  api().gpu_status().then((g) => {
    $('#sGpuStatus').textContent = g.nvenc ? 'NVENC disponível — conversões de 4K levam segundos.' : 'NVENC não encontrado — uso a CPU (libx264).';
  });
}
function closeSettings() { $('#settingsModal').hidden = true; setPlatform(state.platform, state.platformAuto); updateSummary(); }
async function saveSetting(values) {
  state.settings = await api().save_settings(values);
  updateSummary();
}
function renderTools(t) {
  $('#sTools').innerHTML = `<span class="chip">yt-dlp <b>${esc(t.yt_dlp)}</b></span>
    <span class="chip">gallery-dl <b>${esc(t.gallery_dl)}</b></span>
    <span class="chip ${t.ffmpeg ? 'ok' : ''}">ffmpeg <b>${t.ffmpeg ? 'ok' : 'não encontrado'}</b></span>`;
}

let saveTimer = null;
function saveLast() {
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => {
    api().save_settings({ last: { mode: state.mode, vfmt: state.vfmt, quality: state.quality, compat: state.compat, afmt: state.afmt, abr: state.abr, ifmt: state.ifmt, isrc: state.isrc, meta: state.meta } })
      .then((s) => { state.settings = s; });
  }, 400);
}

/* ------------------------------------------------------- atualização do app */
const upd = { info: null, timer: null, dismissed: false };

async function checkUpdate(manual) {
  const btn = $('#sCheckUpd');
  if (manual) { btn.disabled = true; btn.innerHTML = icon('refresh', 'spin') + 'Procurando…'; }
  let r;
  try { r = await api().check_update(); } catch (e) { r = { ok: false, message: String(e) }; }
  finally { if (manual) { btn.disabled = false; btn.innerHTML = icon('refresh') + 'Procurar agora'; } }
  upd.info = r;
  renderUpdStatus();
  if (r.available) { upd.dismissed = false; renderBanner({ state: 'idle' }); }
  else if (manual) {
    if (!r.configured) toast('Canal de atualização ainda não configurado (veja o LEIA-ME).', 'err', 5000);
    else toast(r.ok ? `Você já está na versão mais recente (${r.current}).` : r.message, r.ok ? 'ok' : 'err');
  }
}

function renderUpdStatus() {
  const r = upd.info, el = $('#sUpdStatus');
  if (!r) el.textContent = '';
  else if (!r.configured) el.textContent = 'canal de atualização não configurado';
  else if (!r.ok) el.textContent = r.message;
  else el.textContent = r.available ? `versão ${r.latest} disponível` : 'você está na versão mais recente';
}

function renderBanner(st) {
  const b = $('#updBanner');
  const r = upd.info || {};
  if (upd.dismissed && st.state === 'idle') { b.hidden = true; return; }
  b.className = 'upd-banner' + (st.state === 'error' ? ' err' : '');
  const ver = st.version || r.latest || '';
  let ic = 'spark', title = '', sub = '', actions = '', bar = '';
  if (st.state === 'idle') {
    title = `Baixaí ${ver} disponível`;
    sub = (r.notes || '').split('\n').find((l) => l.trim()) || 'Melhorias e correções.';
    actions = `<button class="btn primary sm" data-upd="go">${icon('download')}Atualizar agora</button>
               <button class="icon-btn" data-upd="close" title="Agora não">${icon('x')}</button>`;
  } else if (st.state === 'downloading' || st.state === 'installing') {
    ic = 'refresh';
    title = `Atualizando para ${ver}…`;
    sub = st.message || '';
    const indet = st.state === 'installing' || !st.progress;
    bar = `<div class="bar ${indet ? 'indet' : ''}"><i style="width:${st.progress || 0}%"></i></div>`;
  } else if (st.state === 'ready') {
    ic = 'check';
    title = 'Atualização instalada';
    sub = st.message || '';
    actions = `<button class="btn primary sm" data-upd="restart">${icon('refresh')}Reiniciar agora</button>`;
  } else if (st.state === 'error') {
    ic = 'alert';
    title = 'A atualização não deu certo';
    sub = st.message || '';
    actions = `<button class="btn sm" data-upd="go">${icon('refresh')}Tentar de novo</button>
               <button class="icon-btn" data-upd="close" title="Fechar">${icon('x')}</button>`;
  }
  b.innerHTML = `<div class="ub-ic">${icon(ic, st.state === 'downloading' || st.state === 'installing' ? 'spin' : '')}</div>
    <div class="ub-txt"><b>${esc(title)}</b><span title="${esc(sub)}">${esc(sub)}</span>${bar}</div>${actions}`;
  b.hidden = false;
}

async function startUpdate() {
  const r = await api().start_update();
  if (!r.ok && r.message) { toast(r.message, 'err', 5000); return; }
  clearInterval(upd.timer);
  upd.timer = setInterval(async () => {
    const st = await api().update_status();
    renderBanner(st);
    if (st.state !== 'downloading' && st.state !== 'installing') clearInterval(upd.timer);
  }, 400);
}

/* ------------------------------------------------------------------ init */
function bind() {
  const url = $('#url');
  url.addEventListener('input', () => {
    updateSummary();
    const urls = extractUrls(url.value);
    if (!urls.length) { if (state.info || state.analyzing) resetInfo(); return; }
    if (urls.length > 1) { state.token++; state.info = null; state.analyzing = false; state.analyzedUrl = ''; renderPreview(); return; }
    if (urls[0] !== state.analyzedUrl) {
      // link novo: descarta a análise anterior na hora (senão abas/qualidades ficam do link antigo)
      state.token++; state.info = null; state.images = null; state.analyzedUrl = '';
      state.analyzing = true;
      renderPreview(); renderQualities(); updatePlaylistRow(); renderGallery();
    }
    const det = detectPlatform(urls[0]);
    if (det && (state.platformAuto || !state.platform)) setPlatform(det, true);
    else applyModeAvailability();
    scheduleAnalyze();
  });
  url.addEventListener('paste', () => setTimeout(() => scheduleAnalyze(50), 0));
  url.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); download(); }
    else if (e.key === 'Enter') { e.preventDefault(); analyze(true); }
  });
  $('#btnPaste').addEventListener('click', async (e) => {
    e.preventDefault();
    const t = await api().clipboard();
    if (!t || !extractUrls(t).length) { toast('A área de transferência não tem um link.', 'err'); return; }
    url.value = t.trim();
    url.dispatchEvent(new Event('input'));
    scheduleAnalyze(20);
  });
  $('#btnClear').addEventListener('click', (e) => { e.preventDefault(); url.value = ''; resetInfo(); url.focus(); });
  $('#btnAnalyze').addEventListener('click', () => analyze(true));
  $('#btnDownload').addEventListener('click', download);
  $('#btnFolder').addEventListener('click', () => api().open_folder());
  $('#sumPath').addEventListener('click', () => api().open_folder());
  $('#btnSettings').addEventListener('click', openSettings);
  $('#btnClearDone').addEventListener('click', async () => { await api().clear_finished(); refreshJobs(); });

  $('#modeTabs').addEventListener('click', (e) => {
    const t = e.target.closest('.tab');
    if (t && !t.disabled) setMode(t.dataset.mode);
  });
  const sw = (id, key, after) => $('#' + id).addEventListener('click', () => {
    state[key] = !state[key]; setSwitch(id, state[key]); after && after(); updateSummary(); saveLast();
  });
  sw('compat', 'compat');
  sw('meta', 'meta');
  sw('trim', 'trim', () => { $('#trimInputs').hidden = !state.trim; if (state.trim) $('#tStart').focus(); });
  sw('playlist', 'playlist');
  ['tStart', 'tEnd'].forEach((id) => $('#' + id).addEventListener('input', (e) => e.target.classList.remove('bad')));

  // atalhos globais: Ctrl+V fora do campo cola o link
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && !$('#settingsModal').hidden) closeSettings();
    const tag = (document.activeElement?.tagName || '').toLowerCase();
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'v' && tag !== 'input' && tag !== 'select') {
      e.preventDefault(); $('#btnPaste').click();
    }
  });
  // arrastar um link pra janela
  document.addEventListener('dragover', (e) => e.preventDefault());
  document.addEventListener('drop', (e) => {
    e.preventDefault();
    const t = e.dataTransfer.getData('text/uri-list') || e.dataTransfer.getData('text');
    if (t && extractUrls(t).length) { url.value = t.trim(); url.dispatchEvent(new Event('input')); scheduleAnalyze(20); }
  });

  // ações genéricas
  document.addEventListener('click', (e) => {
    if (e.target.closest('[data-open-settings]')) { e.preventDefault(); openSettings(); }
    const yl = e.target.closest('[data-yt-login]');
    if (yl && !yl.disabled) { e.preventDefault(); e.stopPropagation(); ytLogin(); }
    if (e.target.closest('[data-yt-logout]')) { e.preventDefault(); ytLogout(); }
    if (e.target.closest('[data-reanalyze]')) analyze(true);
    if (e.target.closest('[data-goto-image]')) { state.isrc = 'post'; setMode('image'); applyModeAvailability(); }
  });

  // configurações
  $('#settingsModal').addEventListener('click', (e) => {
    if (e.target.id === 'settingsModal' || e.target.closest('[data-close]')) closeSettings();
  });
  $('#sChooseDir').addEventListener('click', async () => {
    const p = await api().choose_folder();
    if (p) { $('#sOutDir').value = p; state.settings = (await api().get_state()).settings; updateSummary(); }
  });
  $('#sOpenDir').addEventListener('click', () => api().open_folder());
  $('#sName').addEventListener('change', (e) => saveSetting({ name_template: e.target.value }));
  $('#sBrowser').addEventListener('change', (e) => saveSetting({ cookies_browser: e.target.value }));
  $('#sChooseCookie').addEventListener('click', async () => {
    const p = await api().choose_cookies_file();
    if (p) { $('#sCookieFile').value = p; state.settings = (await api().get_state()).settings; }
  });
  $('#sClearCookie').addEventListener('click', () => { $('#sCookieFile').value = ''; saveSetting({ cookies_file: '' }); });
  $('#sParallel').addEventListener('change', (e) => saveSetting({ max_parallel: parseInt(e.target.value, 10) }));
  $('#sGpu').addEventListener('click', () => {
    const on = !$('#sGpu').classList.contains('on'); setSwitch('sGpu', on); saveSetting({ use_gpu: on });
  });
  $('#sCheckUpd').addEventListener('click', () => checkUpdate(true));
  $('#sAutoUpd').addEventListener('click', () => {
    const on = !$('#sAutoUpd').classList.contains('on'); setSwitch('sAutoUpd', on); saveSetting({ auto_update: on });
  });
  $('#updBanner').addEventListener('click', async (e) => {
    const a = e.target.closest('[data-upd]');
    if (!a) return;
    if (a.dataset.upd === 'close') { upd.dismissed = true; $('#updBanner').hidden = true; }
    else if (a.dataset.upd === 'go') startUpdate();
    else if (a.dataset.upd === 'restart') {
      const r = await api().restart_app();
      if (!r.ok) toast(r.message || 'Não consegui reiniciar.', 'err');
    }
  });
  $('#sUpdate').addEventListener('click', async () => {
    const b = $('#sUpdate');
    b.disabled = true;
    b.innerHTML = icon('refresh', 'spin') + 'Atualizando…';
    try {
      const r = await api().update_tools();
      if (r.ok) {
        renderTools({ yt_dlp: r.yt_dlp, gallery_dl: r.gallery_dl, ffmpeg: true });
        toast(r.changed ? 'Atualizado! Feche e abra o Baixaí para usar a versão nova.' : 'Já estava tudo na versão mais recente.', 'ok', 5000);
      } else toast('Não consegui atualizar: ' + (r.message || ''), 'err', 6000);
    } finally {
      b.disabled = false;
      b.innerHTML = icon('refresh') + 'Atualizar yt-dlp e gallery-dl';
    }
  });
}

async function init() {
  hydrateIcons();
  renderPlatforms();
  const st = await api().get_state();
  state.settings = st.settings;
  Object.assign(state, {
    mode: st.settings.last.mode || 'video', vfmt: st.settings.last.vfmt || 'mp4',
    quality: st.settings.last.quality ?? 'best', compat: st.settings.last.compat !== false,
    afmt: st.settings.last.afmt || 'mp3', abr: String(st.settings.last.abr || '320'),
    ifmt: st.settings.last.ifmt || 'original', isrc: st.settings.last.isrc || 'post',
    meta: st.settings.last.meta !== false,
  });
  renderTools(st.tools);
  refreshYt();
  $('#sVersion').textContent = st.version;
  setSwitch('sAutoUpd', st.settings.auto_update !== false);
  if (st.settings.auto_update !== false) setTimeout(() => checkUpdate(false), 2500);
  renderSeg('#vfmt', VFMTS, state.vfmt, (v) => { state.vfmt = v; $('#compatRow').hidden = v === 'webm'; });
  $('#compatRow').hidden = state.vfmt === 'webm';
  renderSeg('#ifmt', IFMTS, state.ifmt, (v) => { state.ifmt = v; });
  renderQualities();
  renderAudioOpts();
  setSwitch('compat', state.compat);
  setSwitch('meta', state.meta);
  setSwitch('trim', false);
  setSwitch('playlist', false);
  bind();
  setPlatform(null, false);
  setMode(state.mode, true);
  renderPreview();
  updateSummary();
  refreshJobs();
  setInterval(refreshJobs, 600);
  $('#url').focus();
}

window.addEventListener('pywebviewready', init);
