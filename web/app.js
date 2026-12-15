/* Hoops Tracker v3: what every screen shares. Plain functions, no framework.
   The names used by the screens are listed in the contract in src/dash_api.py. */

/* ---- talking to the dashboard ---- */

// Fetch JSON from the dashboard. A problem becomes an Error with a plain message
// (the "detail" the API sent, or what went wrong with the connection).
// A read-only copy of the stats pages (Export for the web) reads its numbers from files instead of the dashboard.
const STATIC = !!window.HOOPS_STATIC;

// The Drive and Colab actions: before any of them the Drive link is checked (one shared check, see driveReady).
const DRIVE_ACTIONS = /^\/api\/(drive\/(send|import)|models\/(send|fetch))/;

async function api(path, options) {
  options = options || {};
  if (STATIC) return staticApi(path, options);
  if (DRIVE_ACTIONS.test(path)) await driveReady();
  // X-Hoops says "this comes from the dashboard's own pages": the server changes nothing without it, and no
  // other website's page can add it (see own_pages_only in src/dashboard.py).
  const settings = { method: options.method || 'GET', headers: { 'X-Hoops': '1' } };
  if (options.body !== undefined) {
    settings.headers['Content-Type'] = 'application/json';
    settings.body = JSON.stringify(options.body);
  }
  let reply;
  try {
    reply = await fetch(path, settings);
  } catch (problem) {
    throw new Error('Hoops Tracker is not answering. Is the black window still open?');
  }
  let data = null;
  try { data = await reply.json(); } catch (problem) { data = null; }
  if (!reply.ok) {
    const detail = data && data.detail;
    throw new Error(typeof detail === 'string' ? detail : 'Something went wrong (' + reply.status + ').');
  }
  return data;
}
// The read-only copy: GET /api/x/y?view=z becomes the file api/x/y__view=z.json next to the page; nothing can be changed.
async function staticApi(path, options) {
  if ((options.method || 'GET') !== 'GET') throw new Error('This is a read-only copy of the stats. Changes are made in Hoops Tracker on the laptop.');
  const file = 'api/' + path.replace(/^\/api\//, '').replace('?', '__') + '.json';
  let reply;
  try { reply = await fetch(file); } catch (problem) { throw new Error('This page of the copy is missing.'); }
  if (!reply.ok) throw new Error('This page of the copy is missing (' + file + ').');
  return reply.json();
}

/* ---- Google Drive and Colab: one check before every Drive action, with a plain card and a retry ---- */

let driveCard = null;

// Resolves once the Drive folder is connected. Shows a card with what is wrong and a "Try again" button; the
// action that asked goes on by itself once the retry finds the folder. "Not now" stops the action.
function driveReady() {
  return new Promise(async function (resolve, reject) {
    async function check() {
      let reply;
      try {
        reply = await fetch('/api/drive/check', { method: 'POST', headers: { 'X-Hoops': '1' } }).then(function (r) { return r.json(); });
      } catch (problem) {
        reply = { connected: false, message: 'Hoops Tracker is not answering. Is the black window still open?' };
      }
      if (reply.connected) { hideDriveCard(); resolve(reply); return true; }
      showDriveCard(reply.message || 'Google Drive is not connected.', check, function () { hideDriveCard(); reject(new Error('Stopped: Google Drive is not connected.')); });
      return false;
    }
    check();
  });
}

function showDriveCard(message, retry, cancel) {
  hideDriveCard();
  const again = el('button', { class: 'btn btn-red', type: 'button' }, 'Try again');
  again.addEventListener('click', async function () { again.disabled = true; again.textContent = 'Checking...'; const ok = await retry(); if (!ok) { again.disabled = false; again.textContent = 'Try again'; } });
  driveCard = el('div', { class: 'drive-card', role: 'alertdialog' }, [
    el('div', { class: 'drive-card-title' }, 'Google Drive is not connected'),
    el('div', { class: 'drive-card-text' }, message),
    el('div', { class: 'row', style: 'margin-top: 12px' }, [again, el('button', { class: 'btn btn-light', type: 'button', onclick: cancel }, 'Not now')]),
    el('div', { class: 'small muted', style: 'margin-top: 8px' }, 'Once the folder is back, press Try again and what you asked for carries on by itself.')]);
  document.body.appendChild(driveCard);
}

function hideDriveCard() { if (driveCard) { driveCard.remove(); driveCard = null; } }

/* ---- "Send to Colab": the one action that sends a game to Colab, whichever page the button is on ---- */

// The Games list, the game page and Process a game all call this: the same question, the same call
// (POST /api/drive/send/<stem>, which refuses a game whose court is not set up) and the same words.
//   game     {stem, title ("vs Opponent D · 24 Jan 2026" or the video's name), court_marked}
//   options  noOpponent: a training video (no opponent, so no jersey reminder).
//            allowAnyway: the court is not marked but the coach may send regardless ({anyway: true}, the one way
//            round the server's gate; the game page's court card offers it). onNotConnected(message): what the
//            page does when Drive is not connected (the shared Drive card has already been shown).
// Returns the server's reply, or null when the coach said no or the send failed (the problem is a toast).
async function sendGameToColab(game, options) {
  options = options || {};
  const title = game.title || game.stem;
  let question;
  if (game.court_marked) {
    question = 'Send ' + title + ' to Google Drive for Colab?\n\n' +
      'The court is marked, so Colab runs every step and the stats come back by themselves.\n\n' +
      'The video is copied into the Drive folder on this computer; Google Drive for desktop uploads it to your Google account. ' +
      'Then open Colab and press Run all; a full game takes 3 to 4 hours there. The results come back the same way.';
  } else if (options.allowAnyway) {
    question = 'The court of ' + title + ' is not marked yet. Colab would do the long steps and then wait for the court. Send anyway?\n\n' +
      '(Cancel, and mark the court first, to get the whole game in one go.)';
  } else {
    toast(title + ' was not sent: mark the court first.', 'bad');
    return null;
  }
  // The reminder before Colab: the opponent's jersey numbers. With none entered the question says so first (a
  // training video has no opponent: options.noOpponent).
  if (!options.noOpponent) {
    const opponent = await api('/api/stats/' + encodeURIComponent(game.stem) + '/opponent').catch(function () { return null; });
    if (opponent && !(opponent.team && Object.keys(opponent.team.roster || {}).length)) {
      question = 'REMINDER: no opponent jersey numbers are entered yet' + (opponent.team ? ' for ' + opponent.team.name : '') +
        '. Colab reads the numbers against them. Press Cancel to enter them first (Game stats, the opponent roster card), or OK to send without them.\n\n' + question;
    }
  }
  if (!window.confirm(question)) return null;
  try {
    const reply = await postJSON('/api/drive/send/' + encodeURIComponent(game.stem), game.court_marked ? {} : { anyway: true });
    toast((reply && reply.message) || 'Sent. Open Colab and press Run all.', 'good');
    return reply || {};
  } catch (problem) {
    if (/not connected/i.test(problem.message) && options.onNotConnected) options.onNotConnected(problem.message);
    toast(problem.message, 'bad');
    return null;
  }
}

function getJSON(path) { return api(path); }
function putJSON(path, body) { return api(path, { method: 'PUT', body: body }); }
function postJSON(path, body) { return api(path, { method: 'POST', body: body || {} }); }
function deleteJSON(path) { return api(path, { method: 'DELETE' }); }

// A short message at the bottom of the screen. kind: '' (plain), 'bad' (a problem) or 'good'.
function toast(text, kind) {
  let holder = document.querySelector('.toasts');
  if (!holder) {
    holder = el('div', { class: 'toasts' });
    document.body.appendChild(holder);
  }
  const box = el('div', { class: 'toast' + (kind ? ' toast-' + kind : '') }, text);
  holder.appendChild(box);
  setTimeout(function () { box.remove(); }, kind === 'bad' ? 9000 : 5000);
}

// Run an action and show its error as a toast, so a button never fails silently.
async function tryToast(action) {
  try { return await action(); } catch (problem) { toast(problem.message, 'bad'); return undefined; }
}

/* ---- building the page ---- */

function byId(id) { return document.getElementById(id); }

// "2026-27" is shown with both years in full: "2026-2027". (The season's id stays "2026-27".)
function seasonName(name) {
  return String(name || '').replace(/\b(\d{2})(\d{2})\s*[-–]\s*(\d{2})\b(?!\d)/, function (all, century, from, to) {
    return century + from + '-' + (Number(to) < Number(from) ? Number(century) + 1 : century) + to;
  });
}

// The season dropdown's last choice: every game of every season, no season filter.
const ALL_VIDEOS = 'all';

// HTML-escape anything that came from a file or from typing.
function esc(text) {
  return String(text == null ? '' : text)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

// Make an element: el('a', {href: 'games.html', class: 'btn'}, 'Games') or el('div', {}, [child, 'text']).
function el(tag, attrs, children) {
  const node = document.createElement(tag);
  for (const name in (attrs || {})) {
    const value = attrs[name];
    if (name === 'html') node.innerHTML = value;
    else if (name.slice(0, 2) === 'on') node.addEventListener(name.slice(2), value);
    else if (value !== null && value !== undefined && value !== false) node.setAttribute(name, value === true ? '' : value);
  }
  const list = Array.isArray(children) ? children : (children === undefined ? [] : [children]);
  for (const child of list) {
    if (child === null || child === undefined) continue;
    node.appendChild(typeof child === 'string' || typeof child === 'number' ? document.createTextNode(child) : child);
  }
  return node;
}

// An inline stroke icon (no image files in the repo). name: 'arrow', 'plus', 'back', 'play', 'gear', 'home', 'bars',
// 'check-square', 'list', 'check'.
function icon(name, size, colour) {
  const paths = {
    arrow: '<path d="M5 12h14"></path><path d="M13 6l6 6-6 6"></path>',
    plus: '<path d="M12 5v14"></path><path d="M5 12h14"></path>',
    back: '<path d="M19 12H5"></path><path d="M11 18l-6-6 6-6"></path>',
    play: '<path d="M7 4l13 8-13 8z" fill="currentColor" stroke="none"></path>',
    home: '<path d="M3 11l9-8 9 8"></path><path d="M5 10v10h5v-6h4v6h5V10"></path>',
    bars: '<path d="M4 20V10"></path><path d="M10 20V4"></path><path d="M16 20v-7"></path><path d="M22 20H2"></path>',
    'check-square': '<rect x="3" y="3" width="18" height="18" rx="3"></rect><path d="M8 12l3 3 5-6"></path>',
    list: '<path d="M8 6h13"></path><path d="M8 12h13"></path><path d="M8 18h13"></path><path d="M3 6h.01"></path><path d="M3 12h.01"></path><path d="M3 18h.01"></path>',
    check: '<path d="M5 12l5 5 9-10"></path>',
    pencil: '<path d="M4 20h4L19 9l-4-4L4 16z"></path><path d="M13.5 6.5l4 4"></path>',
    gear: '<circle cx="12" cy="12" r="3"></circle><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3h.1a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8v.1a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"></path>',
  };
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('width', size || 20);
  svg.setAttribute('height', size || 20);
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('fill', 'none');
  svg.setAttribute('stroke', colour || 'currentColor');
  svg.setAttribute('stroke-width', '2');
  svg.setAttribute('stroke-linecap', 'round');
  svg.setAttribute('stroke-linejoin', 'round');
  svg.setAttribute('aria-hidden', 'true');
  svg.innerHTML = paths[name] || '';
  return svg;
}

// A file in one of the data folders: fileUrl('outputs', 'test/tracked.mp4') -> '/files/outputs/test/tracked.mp4'.
function fileUrl(folder, path) {
  return '/files/' + folder + '/' + String(path).split('/').map(encodeURIComponent).join('/');
}

/* ---- the current game, season and team ---- */

function urlParam(name) { return new URLSearchParams(location.search).get(name); }

function remembered(key) {
  try { return localStorage.getItem('hoops.' + key); } catch (problem) { return null; }
}
function remember(key, value) {
  try { if (value) localStorage.setItem('hoops.' + key, value); else localStorage.removeItem('hoops.' + key); } catch (problem) { /* a private window */ }
}
function rememberSeason(id) { remember('season', id); }
function rememberTeam(id) { remember('team', id); }

// 'clips/test.mp4' -> 'test'
function gameStem(video) {
  return String(video).split('/').pop().replace(/\.[^.]+$/, '');
}

// The game this screen is about: {video: 'clips/test.mp4', name: 'test', game: <row of /api/games or null>} or null.
// From the URL (?game=test) first; else the one the dashboard remembers.
async function currentGame() {
  const fromUrl = urlParam('game');
  if (fromUrl) {
    const reply = await api('/api/games');
    const match = reply.games.find(function (game) { return game.name === fromUrl; });
    if (match) {
      if (reply.chosen !== match.video) putJSON('/api/game/chosen', { video: match.video }).catch(function () {});
      return { video: match.video, name: match.name, game: match };
    }
    toast('There is no game called "' + fromUrl + '" in the clips folder.', 'bad');
  }
  const chosen = await api('/api/game/chosen');
  if (!chosen.video) return null;
  return { video: chosen.video, name: gameStem(chosen.video), game: null };
}

// The season this screen is about: a row of /api/seasons (with "id"), from ?season=, else the one
// remembered in this browser, else the current season. "unassigned" is allowed and gives {id: 'unassigned', name: 'Unassigned'}.
async function currentSeason() {
  const reply = await api('/api/seasons');
  const wanted = urlParam('season') || remembered('season') || reply.current;
  if (wanted === 'unassigned') { rememberSeason(wanted); return { id: 'unassigned', name: 'Unassigned', current: false, roster: { name: '', players: {} }, games: reply.unassigned }; }
  let match = reply.seasons.find(function (season) { return season.id === wanted; });
  if (!match) {
    if (urlParam('season') && wanted !== ALL_VIDEOS) toast('There is no season "' + wanted + '". Showing the current one.', 'bad');
    match = reply.seasons.find(function (season) { return season.id === reply.current; });
  }
  if (wanted !== ALL_VIDEOS) rememberSeason(match.id);      // "All videos" stays the choice; this screen shows the current season
  return match;
}

// The team id this screen is about, from ?team= (remembered), else the remembered one, else null.
function currentTeam() {
  const fromUrl = urlParam('team');
  if (fromUrl) rememberTeam(fromUrl);
  return fromUrl || remembered('team');
}

// A link to another screen carrying ids: withParams('game.html', {game: 'test', season: '2026-27'}).
function withParams(page, params) {
  const query = new URLSearchParams();
  for (const name in (params || {})) if (params[name]) query.set(name, params[name]);
  const text = query.toString();
  return text ? page + '?' + text : page;
}
function withGame(page, name) { return withParams(page, { game: name || urlParam('game') }); }
function withSeason(page, id) { return withParams(page, { season: id || urlParam('season') || remembered('season') }); }
function withTeam(page, id) { return withParams(page, { team: id || urlParam('team') }); }

/* ---- the season picker: one choice for Home, Games and Stats, remembered in this browser ---- */

// The sidebar has a season picker (and Home's schedule and Stats have one too). They all share the remembered
// 'hoops.season': picking a season on one screen keeps it on every screen. A screen that redraws itself registers
// with onSeasonPicked(listener); any other screen reloads when the season changes.
let seasonChoicesAsked = null;
const seasonListeners = [];

// GET /api/seasons once per page: {current, seasons: [{id, name, start, current, games}] newest first, unassigned: count}.
function seasonChoices() {
  if (!seasonChoicesAsked) seasonChoicesAsked = api('/api/seasons').catch(function (problem) { seasonChoicesAsked = null; throw problem; });
  return seasonChoicesAsked;
}

// The season to show: ?season= first, else the one remembered in this browser, else the current season.
// allowAll: this screen can show "All videos" (Home's schedule). A screen that is about one season gets the current
// season instead, and the choice stays remembered.
async function pickedSeason(allowAll) {
  const reply = await seasonChoices();
  const wanted = urlParam('season') || remembered('season');
  if (wanted === ALL_VIDEOS) return allowAll ? ALL_VIDEOS : reply.current;
  if (wanted === 'unassigned' && reply.unassigned) return wanted;
  if (wanted && reply.seasons.some(function (season) { return season.id === wanted; })) return wanted;
  return reply.current;
}

function onSeasonPicked(listener) { seasonListeners.push(listener); }

// Choose a season everywhere: remember it, set every picker on the page, then redraw (or reload) the screen.
function pickSeason(id) {
  rememberSeason(id);
  if (urlParam('season')) {
    const address = new URL(location.href);
    address.searchParams.set('season', id);
    history.replaceState(null, '', address);
  }
  document.querySelectorAll('select.season-pick').forEach(function (select) { select.value = id; });
  showSideRecord(id);
  if (!seasonListeners.length) { location.reload(); return; }
  seasonListeners.forEach(function (listener) { listener(id); });
}

// A <select class="season-pick">: every season, newest first ("· current" on the current one), "No season" when
// some game has none, and "All videos" last (every game of every season). Changing it calls pickSeason.
function seasonSelect(reply, picked, attrs) {
  const options = reply.seasons.map(function (season) {
    return el('option', { value: season.id, selected: season.id === picked }, 'Season ' + seasonName(season.name) + (season.current ? ' · current' : ''));
  });
  options.push(el('option', { value: 'unassigned', selected: picked === 'unassigned' }, 'No season (' + (reply.unassigned || 0) + ')'));
  options.push(el('option', { value: ALL_VIDEOS, selected: picked === ALL_VIDEOS }, 'All videos'));
  const select = el('select', Object.assign({ class: 'season-pick', 'aria-label': 'Season' }, attrs || {}), options);
  select.addEventListener('change', function () { pickSeason(select.value); });
  return select;
}

// The record line under the sidebar's picker, for the chosen season.
function showSideRecord(id) {
  const holder = document.getElementById('side-season');
  if (!holder || STATIC) return;
  api('/api/pipeline/side' + (id ? '?season=' + encodeURIComponent(id) : '')).then(function (info) {
    holder.replaceChildren(el('b', {}, (info.season_id === 'unassigned' ? 'No season' : 'Season ' + seasonName(info.season)) + (info.record ? ' · ' + info.record : '')));
  }).catch(function () {});
}

/* ---- the brand block, shared by the top bar and the sidebar ---- */

// The emblem is the school picture dropped on Settings > School (GET /api/branding's logo_url), else web/img/emblem.png
// (served at /img/emblem.png); neither is tracked by git (pictures stay out of the repo). When there is none the
// picture hides itself and the words stand alone.
const TEAM_WORDS = 'Our team';

function brandBlock() {
  const emblem = el('img', { class: 'brand-emblem', alt: '', hidden: true });
  emblem.addEventListener('load', function () { emblem.hidden = false; });
  emblem.addEventListener('error', function () {
    if (emblem.dataset.tried) { emblem.remove(); return; }
    emblem.dataset.tried = '1';
    emblem.src = '/img/emblem.png';
  });
  const area = el('span', { class: 'brand-area' }, TEAM_WORDS);
  const words = el('span', { class: 'brand-words' }, [el('span', { class: 'brand-name' }, 'HOOPS TRACKER'), area]);
  if (!STATIC) {
    api('/api/branding').then(function (info) {
      const said = [info.school_name, info.mascot].filter(Boolean).join(' ');
      if (said) area.textContent = said;
      if (info.logo_url) emblem.src = info.logo_url;
      else { emblem.dataset.tried = '1'; emblem.src = '/img/emblem.png'; }
    }).catch(function () { emblem.dataset.tried = '1'; emblem.src = '/img/emblem.png'; });
  } else emblem.src = '/img/emblem.png';
  return el('a', { class: 'brand', href: 'home.html' }, [emblem, words]);
}

/* ---- the one menu: Home (with the season's schedule under it), Game Library, Model Training (Training Film
   under it), Settings at the foot ---- */

// [id, words, page]. Home is the season: its numbers, the roster and the schedule; the game screens light Home too.
const SIDEBAR_TABS = [['home', 'Home', 'home.html'], ['library', 'Game Library', 'games.html'],
                      ['training', 'Model Training', 'improve.html']];
// Under Model Training: Training Film. (The coach's own games in the next build are on Model Training itself.)
const TRAINING_SUBS = [['random', 'Training Film', 'random.html']];
// The six steps of a game (the workflow page and the Pipeline tab name them).
const GAME_STEPS = ['Downloads', 'Mark the court', 'Colab processing', 'Check detections', 'Reviewed', 'Stats'];
// Which menu item a screen lights: the game screens light Home (and their game in the Schedule list), the option
// screens of Training light Model Training, the old names follow.
const SIDEBAR_ALIASES = { dashboard: 'home', games: 'library', process: 'library', improve: 'training', overview: 'training',
                          upload: 'training', annotate: 'training', dataset: 'training', train: 'training', models: 'training',
                          versions: 'training', camera: 'home', game: 'home', stats: 'home', tag: 'home', review: 'home',
                          final: 'home', report: 'home', workflow: 'home', seasons: 'home', season: 'home', teams: 'home',
                          team: 'home', players: 'home', player: 'home', squad: 'home', '': 'settings' };
// The screens about one game: their game is lit in the menu's Schedule list.
const GAME_SCREENS = ['camera', 'game', 'stats', 'footage', 'tag', 'review', 'final', 'report'];
// No screen keeps the old top bar any more: the Tags screen has the menu too (it can be folded away for width).
const KEEP_TOP_BAR = /^$/;

// The top bar's links (the read-only copy): the same places as the menu.
const NAV_LINKS = SIDEBAR_TABS.concat([['settings', 'Settings', 'settings.html']]);

function staticTrim() {
  // The read-only copy: buttons, forms, edit links and links to screens that are not in the copy go.
  if (!STATIC) return;
  document.documentElement.classList.add('static');
  // Hidden, not removed: the pages' scripts still find their buttons and forms by id and carry on quietly.
  document.querySelectorAll('button, form, select:not(#season-pick):not(.season-pick), input:not([type=search]), .edit-only, .card-dashed').forEach(function (node) { node.classList.add('static-hidden'); });
  document.querySelectorAll('a[href="#"]').forEach(function (node) { node.classList.add('static-hidden'); });     // Edit links
  document.querySelectorAll('a[href^="game.html"], a[href^="footage.html"], a[href^="report.html"], a[href^="games.html"], a[href^="process.html"], a[href^="index.html"], a[href^="seasons.html"], a[href$="#roster"]').forEach(function (node) {
    if (node.dataset.staticDone) return;
    node.dataset.staticDone = '1';
    node.removeAttribute('href');
    node.classList.add('static-plain');
  });
}

// The slim top bar: the brand, the nav links and the search box. Used as it is by the Tag screen and the read-only
// copy; every other page that has <header id="site-header"> is turned into the sidebar shell (see renderHeader).
function renderTopBar(header, active, options) {
  const current = SIDEBAR_ALIASES[active] || active;
  const nav = el('nav', { class: 'nav', 'aria-label': 'Screens' }, NAV_LINKS.map(function (link) {
    return el('a', { href: link[2], class: link[0] === current ? 'active' : null }, link[1]);
  }));
  const side = el('div', { class: 'header-side' }, [searchBox(options)]);
  header.replaceChildren(brandBlock(), nav, side);
  if (STATIC) { setTimeout(staticTrim, 0); new MutationObserver(function () { staticTrim(); }).observe(document.body, { childList: true, subtree: true }); }
}

function searchBox(options) {
  const search = el('input', { id: 'site-search', class: 'search', type: 'search', placeholder: 'Search games, teams, players' });
  search.addEventListener('input', function () { if (options.search) options.search(search.value.trim()); });
  search.addEventListener('keydown', function (event) {
    if (event.key === 'Enter' && !options.search) location.href = withParams('season.html', {});
  });
  return el('span', { class: 'search-holder' }, [el('label', { for: 'site-search', class: 'visually-hidden' }, 'Search'), search]);
}

// Every screen shares the sidebar shell. A page built with <header id="site-header"> + <main class="page"> is
// rearranged here: the header goes, an <aside id="side-bar"> comes first and the page's own <main> sits beside it.
// `active` marks the tab ('games', 'seasons', 'teams', 'players', 'settings'...). options.search(text) answers typing
// (the box then sits at the top of the page).
function renderHeader(active, options) {
  options = options || {};
  const header = document.getElementById('site-header');
  if (header && (STATIC || KEEP_TOP_BAR.test(location.pathname))) { renderTopBar(header, active, options); return; }
  if (header) {
    const main = document.querySelector('main');
    const shell = el('div', { class: 'train-shell' });
    const aside = el('aside', { class: 'side-bar', id: 'side-bar' });
    header.replaceWith(shell);
    shell.appendChild(aside);
    if (main) {
      main.classList.add('train-main');
      shell.appendChild(main);
      if (options.search) main.insertBefore(el('div', { class: 'topbar' }, [searchBox(options)]), main.firstChild);
    }
  }
  renderSidebar(active);
}

/* ---- the five tabs of one game, the same bar on each of its screens ---- */

// [id, words, page]. Game Stats is first: the score sits in the middle of it by default. Then the game is worked
// from left to right: Pipeline (court, Colab, detections), Game Footage (watch the whole game and mark it from the
// keyboard), AI Review (the marks lined up with the AI's calls: settle each difference) and Final Review (the last
// check, then the stats are locked). Shot Review and Tags are gone: the marks of Game Footage took their place.
const GAME_TABS = [['stats', 'Game stats', 'stats.html'], ['pipeline', 'Pipeline', 'game.html'], ['footage', 'Game footage', 'footage.html'],
                   ['ai', 'AI review', 'review.html'], ['final', 'Final review', 'final.html']];

// The on/off switch for a temporary hold: the tabs named here are greyed out with a "paused while training" note,
// and opening one of their pages goes to Pipeline instead. Empty ([]): every tab is on.
const PAUSED_GAME_TABS = [];
const PAUSED_WORDS = 'Paused while training';

// Fill <nav id="game-tabs"> (or the holder given) with the tabs of this game, `active` lit. AI Review carries
// the number of flags still open, read from GET /api/ai-review/<stem> (nothing shows when that cannot be read).
function fillGameTabs(stem, active, holder) {
  holder = holder || document.getElementById('game-tabs');
  if (!holder) return;
  if (PAUSED_GAME_TABS.indexOf(active) >= 0 && stem) { location.replace(withParams('game.html', { game: stem })); return; }
  const badge = el('span', { class: 'tab-badge', hidden: true });
  holder.classList.add('game-tabs');
  holder.replaceChildren.apply(holder, GAME_TABS.map(function (tab) {
    if (PAUSED_GAME_TABS.indexOf(tab[0]) >= 0) {
      return el('span', { class: 'paused', id: 'gtab-' + tab[0], title: PAUSED_WORDS, 'aria-disabled': 'true' },
                [tab[1], el('small', { class: 'tab-paused-note' }, 'paused')]);
    }
    return el('a', { href: withParams(tab[2], { game: stem }), class: tab[0] === active ? 'on' : null, 'aria-current': tab[0] === active ? 'page' : null,
                     id: 'gtab-' + tab[0] }, [tab[1], tab[0] === 'ai' ? badge : null]);
  }));
  if (!STATIC && stem) {
    api('/api/ai-review/' + encodeURIComponent(stem) + '?count=1').then(function (reply) {
      if (reply && reply.open) { badge.textContent = String(reply.open); badge.hidden = false; badge.title = reply.open + ' flags still open'; }
    }).catch(function () {});
  }
}

// The house drawn beside Home in the menu.
function houseIcon() {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('width', 18); svg.setAttribute('height', 18); svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('fill', 'none'); svg.setAttribute('stroke', 'currentColor'); svg.setAttribute('stroke-width', '1.8');
  svg.setAttribute('stroke-linejoin', 'round'); svg.setAttribute('aria-hidden', 'true');
  svg.innerHTML = '<path d="M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z"></path>';
  return svg;
}

// The menu folds to a 64px strip (only the fold button shows) and stays folded on every page, remembered between visits.
function menuFolded() { return remembered('menu-folded') === '1'; }
function foldMenu(aside, folded) {
  remember('menu-folded', folded ? '1' : '0');
  aside.classList.toggle('folded', folded);
  const button = aside.querySelector('.side-fold');
  if (button) { button.title = folded ? 'Show side panel' : 'Hide side panel'; button.setAttribute('aria-expanded', String(!folded)); }
}

// The Schedule list under Home: every game of the chosen season ("Nov 10  vs Team A"), each opening its Game Stats
// tab (a game always opens there, video or not); the game the page is about is lit. Read from GET /api/pipeline/side (cheap: no Drive), which also gives the record.
function fillSideSchedule(list, season, openStem) {
  if (STATIC) return;
  api('/api/pipeline/side' + (season ? '?season=' + encodeURIComponent(season) : '')).then(function (info) {
    const games = info.games || [];
    list.replaceChildren.apply(list, games.length ? games.map(function (game) {
      const on = game.stem === openStem;
      return el('a', { class: 'side-game' + (on ? ' active' : ''), href: withParams('stats.html', { game: game.stem }),
                       title: game.title + ' · ' + fmtDate(game.date), 'aria-current': on ? 'page' : null },
                [el('span', { class: 'side-game-date' }, game.date_words), el('span', { class: 'side-game-name' }, game.title)]);
    }) : [el('span', { class: 'side-game-none' }, 'No games in this season yet')]);
  }).catch(function () { list.replaceChildren(el('span', { class: 'side-game-none' }, 'The schedule could not be read')); });
}

// The Training Film list under Model Training: every training video ("Feb 11  Team A vs Team B"), in date order,
// each opening its own Pipeline page (the same six steps as a game). Read from GET /api/training/film/side, which
// lists the Model Training Games folder on Google Drive. onKnown(true) when the page's game is one of them.
function fillSideFilm(list, openStem, onKnown) {
  if (STATIC) return;
  api('/api/training/film/side').then(function (info) {
    const films = info.films || [];
    list.replaceChildren.apply(list, films.length ? films.map(function (film) {
      const on = film.stem === openStem;
      return el('a', { class: 'side-game' + (on ? ' active' : ''), href: withParams('game.html', { game: film.stem }),
                       title: film.name + (film.date ? ' · ' + fmtDate(film.date) : ''), 'aria-current': on ? 'page' : null },
                [el('span', { class: 'side-game-date' }, film.date_words || ''), el('span', { class: 'side-game-name' }, film.name)]);
    }) : [el('span', { class: 'side-game-none' }, 'No training videos yet')]);
    if (onKnown) onKnown(!!openStem && films.some(function (film) { return film.stem === openStem; }));
  }).catch(function () { list.replaceChildren(el('span', { class: 'side-game-none' }, 'The training videos could not be read')); });
}

// Fill <aside id="side-bar"> as the design draws it: the emblem with the names and the fold button, the season
// picker, Home with the Schedule under it, Game Library, Model Training with Training Film under it,
// and Settings at the foot. `active` names the screen (an alias is fine: 'annotate' lights Model Training).
function renderSidebar(active) {
  const aside = document.getElementById('side-bar');
  if (!aside) return;
  const current = SIDEBAR_ALIASES[active] || active;
  const openStem = GAME_SCREENS.indexOf(active) >= 0 ? (urlParam('game') || urlParam('name') || '') : '';
  const fold = el('button', { class: 'side-fold', type: 'button', 'aria-label': 'Fold the menu' }, el('span', { class: 'side-fold-mark' }, el('span')));
  fold.addEventListener('click', function () { foldMenu(aside, !aside.classList.contains('folded')); });
  const top = el('div', { class: 'side-top' }, [brandBlock(), fold]);

  const picker = el('div', { class: 'side-season-pick', id: 'side-season-pick' });
  const schedule = el('div', { class: 'side-schedule-list', id: 'side-schedule' });
  const scheduleOpen = remembered('menu-schedule') !== '0';
  const scheduleHead = el('a', { class: 'side-schedule-head', href: 'home.html#schedule' },
                          [el('span', { class: 'side-caret' }, scheduleOpen ? '▼' : '▶'), 'Schedule']);
  scheduleHead.querySelector('.side-caret').addEventListener('click', function (event) {
    event.preventDefault();
    const open = schedule.hidden;
    schedule.hidden = !open;
    this.textContent = open ? '▼' : '▶';
    remember('menu-schedule', open ? '1' : '0');
  });
  schedule.hidden = !scheduleOpen;
  if (!STATIC) {
    Promise.all([seasonChoices(), pickedSeason(true)]).then(function (got) {
      picker.replaceChildren(el('label', { class: 'side-label', for: 'side-season-select' }, 'Season'),
                             seasonSelect(got[0], got[1], { id: 'side-season-select' }));
      fillSideSchedule(schedule, got[1] === ALL_VIDEOS ? null : got[1], openStem);
    }).catch(function () { fillSideSchedule(schedule, null, openStem); });
    onSeasonPicked(function (id) { fillSideSchedule(schedule, id === ALL_VIDEOS ? null : id, openStem); });
  }

  function item(link, extra) {
    return el('a', { href: link[2], class: 'side-item' + (extra ? ' ' + extra : '') + (link[0] === current ? ' active' : ''),
                     'aria-current': link[0] === current ? 'page' : null }, [link[0] === 'home' ? houseIcon() : null, link[1]]);
  }
  // Training Film has its own list under it, as Home has the Schedule: the caret folds it (remembered).
  const film = el('div', { class: 'side-schedule-list', id: 'side-film' });
  const filmOpen = remembered('menu-film') !== '0';
  film.hidden = !filmOpen;
  const subs = el('div', { class: 'side-tree' }, TRAINING_SUBS.map(function (link) {
    const isFilm = link[0] === 'random';
    const caret = isFilm ? el('span', { class: 'side-caret' }, filmOpen ? '▼' : '▶') : null;
    if (caret) caret.addEventListener('click', function (event) {
      event.preventDefault();
      const open = film.hidden;
      film.hidden = !open;
      caret.textContent = open ? '▼' : '▶';
      remember('menu-film', open ? '1' : '0');
    });
    return el('a', { href: link[2], class: 'side-sub-item' + (link[0] === active ? ' active' : ''), id: 'side-sub-' + link[0],
                     'aria-current': link[0] === active ? 'page' : null }, [caret, link[1]]);
  }));
  subs.appendChild(film);
  const home = item(SIDEBAR_TABS[0], 'side-home'), training = item(SIDEBAR_TABS[2]);
  const body = el('div', { class: 'side-body' }, [
    picker,
    home,
    el('div', { class: 'side-tree' }, [scheduleHead, schedule]),
    item(SIDEBAR_TABS[1]),
    training,
    subs,
    el('div', { class: 'side-foot' }, [item(['settings', 'Settings', 'settings.html'])]),
  ]);
  // A training video's own page belongs to Model Training > Training Film, not to Home and its Schedule.
  fillSideFilm(film, openStem, function (isFilm) {
    if (!isFilm) return;
    home.classList.remove('active'); home.removeAttribute('aria-current');
    training.classList.add('active');
    film.hidden = false;
    document.body.classList.add('is-film');
  });
  aside.replaceChildren(top, body);
  aside.classList.toggle('folded', menuFolded());
  fold.title = menuFolded() ? 'Show side panel' : 'Hide side panel';
}

/* ---- the court drawings: one half court as the shooter sees it, hoop at the top ---- */

// Draw a half court into an <svg class="court"> and put the shots on it.
// court = the svg; courtSize = {length_ft, width_ft}; marks = [{across, from_baseline (feet, null when unknown),
// made, worth, kind}] as library.marks_of gives them; colour = the made-shot colour (red for us, blue for them).
// A soft disc round every made shot builds up where they cluster: that is the "heat".
function drawHalfCourt(court, courtSize, marks, colour) {
  const SVG = 'http://www.w3.org/2000/svg';
  function shape(tag, attrs) {
    const node = document.createElementNS(SVG, tag);
    for (const name in attrs) node.setAttribute(name, attrs[name]);
    court.appendChild(node);
    return node;
  }
  const width = courtSize.width_ft, half = courtSize.length_ft / 2;
  const scale = 480 / width;                       // feet -> picture units; the court is 480 wide inside a 10 margin
  const x = function (across) { return 10 + across * scale; };
  const y = function (fromBaseline) { return 10 + fromBaseline * scale; };
  const bottom = y(half);
  court.setAttribute('viewBox', '0 0 500 ' + Math.round(bottom + 10));
  court.replaceChildren();
  const ink = { fill: 'none', stroke: '#15171c', 'stroke-width': 2 };
  const line = function (tag, attrs) { shape(tag, Object.assign({}, ink, attrs)); };
  // This court's markings (court_model.Court on the Python side); the usual ones when the game does not say.
  const hoopY = 5.25, lane = courtSize.lane_ft || 12, freeThrow = courtSize.free_throw_ft || 19, three = courtSize.three_point_ft || 19.75;
  line('rect', { x: 10, y: 10, width: 480, height: bottom - 10 });
  line('rect', { x: x(width / 2 - lane / 2), y: 10, width: lane * scale, height: freeThrow * scale });
  line('circle', { cx: x(width / 2), cy: y(freeThrow), r: 6 * scale });
  // the three-point line: straight beside the hoop, then an arc round it
  const left = x(width / 2 - three), right = x(width / 2 + three), r = three * scale;
  line('path', { d: 'M' + left + ' 10 L' + left + ' ' + y(hoopY) + ' A ' + r + ' ' + r + ' 0 0 0 ' + right + ' ' + y(hoopY) + ' L' + right + ' 10' });
  line('line', { x1: x(width / 2 - 3), y1: y(4), x2: x(width / 2 + 3), y2: y(4), 'stroke-width': 3 });
  line('circle', { cx: x(width / 2), cy: y(hoopY), r: 0.75 * scale + 2, stroke: '#c2410c' });
  const placed = (marks || []).filter(function (mark) { return mark.kind === 'field goal' && mark.across !== null && mark.across !== undefined; });
  placed.forEach(function (mark) {
    if (mark.made) shape('circle', { cx: x(mark.across), cy: y(mark.from_baseline), r: 34, fill: colour, opacity: 0.14 });
  });
  // Misses first, then the made shots on top: at one spot the dot shows and the x peeks out behind it.
  placed.filter(function (mark) { return !mark.made; }).forEach(function (mark) {
    const cx = x(mark.across), cy = y(mark.from_baseline);
    shape('path', { d: 'M' + (cx - 6) + ' ' + (cy - 6) + 'l12 12m0-12l-12 12', stroke: '#15171c', 'stroke-width': 2.5, 'stroke-linecap': 'round', fill: 'none' });
  });
  placed.filter(function (mark) { return mark.made; }).forEach(function (mark) {
    shape('circle', { cx: x(mark.across), cy: y(mark.from_baseline), r: mark.worth === 3 ? 8 : 7, fill: colour, stroke: '#ffffff', 'stroke-width': 1.5 });
  });
  if (!placed.length) {
    const text = shape('text', { x: 250, y: Math.round(bottom * 0.7), 'text-anchor': 'middle', 'font-size': 18, fill: '#5a5f6a', 'font-weight': 600, 'font-family': 'Barlow, sans-serif' });
    text.textContent = (marks || []).length ? 'No shot with a known position yet' : 'No shots tagged yet';
  }
}

// Points by area from the marks, most first: [{area, points}].
function pointsByArea(marks) {
  const totals = {};
  marks.forEach(function (mark) { if (mark.made) totals[mark.area] = (totals[mark.area] || 0) + mark.worth; });
  return Object.keys(totals).sort(function (a, b) { return totals[b] - totals[a]; })
    .map(function (area) { return { area: area, points: totals[area] }; });
}

// What the court does not show: free throws and shots with no known position.
function undrawnNote(marks) {
  const unknown = marks.filter(function (mark) { return mark.kind === 'field goal' && mark.across === null; }).length;
  const free = marks.filter(function (mark) { return mark.kind === 'free throw'; }).length;
  const notes = [];
  if (unknown) notes.push(plural(unknown, 'shot') + ' with position unknown not drawn');
  if (free) notes.push(plural(free, 'free throw') + ' not drawn');
  notes.push('Both ends of the court are shown as one, hoop at the top');
  return notes.join('. ') + '.';
}

/* ---- jersey numbers: the league's highest ---- */

// No jersey in the coach's league goes above this (config.MAX_JERSEY_NUMBER on the Python side: the number reader
// never gives a player a higher number). A higher number typed or left over from an older run is highlighted.
const MAX_JERSEY = 50;
function jerseyOutOfRange(number) { return /^\d+$/.test(String(number || '')) && Number(number) > MAX_JERSEY; }
const JERSEY_FLAG_WORDS = 'Above ' + MAX_JERSEY + ': no jersey in this league goes that high. Check this number.';

/* ---- formatting ---- */

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

// 1062 -> '17:42'
function fmtClock(seconds) {
  seconds = Math.max(0, Math.round(seconds || 0));
  const minutes = Math.floor(seconds / 60), rest = seconds % 60;
  return minutes + ':' + (rest < 10 ? '0' : '') + rest;
}
// 3120 -> '52 min', 20 -> '20 sec'
function fmtLength(seconds) {
  if (seconds === null || seconds === undefined) return 'length unknown';
  if (seconds < 90) return Math.round(seconds) + ' sec';
  return Math.round(seconds / 60) + ' min';
}
// '2026-01-24' -> '24 Jan 2026'; anything else is given back as it is.
function fmtDate(text) {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(text || '');
  if (!match) return text || '';
  return Number(match[3]) + ' ' + MONTHS[Number(match[2]) - 1] + ' ' + match[1];
}
// 58, 49 -> '58–49'; '' when either is missing
function fmtScore(us, them) {
  if (us === null || us === undefined || them === null || them === undefined) return '';
  return us + '–' + them;
}
// A game row (library.game_row): 'W 58–49', 'L 51–57', or '58–49 (tagged)' or '—' when nothing is known.
function fmtResult(row) {
  if (row.result) return row.result + ' ' + fmtScore(row.score_us, row.score_them);
  if (row.points_from === 'tags') return fmtScore(row.points_us, row.points_them) + ' (tagged)';
  return '—';
}
function resultClass(row) { return row.result === 'W' ? 'win' : row.result === 'L' ? 'loss' : 'muted'; }
// {made: 5, tried: 11} -> '5/11'
function fmtMadeTried(pair) {
  if (!pair) return '—';
  return pair.made + '/' + pair.tried;
}
function fmtPct(value) {
  if (value === null || value === undefined) return '—';
  return Math.round(value) + '%';
}
function fmtFeet(feet) {
  if (feet === null || feet === undefined) return '';
  return (feet >= 100 ? Math.round(feet) : Math.round(feet * 10) / 10) + ' ft';
}
// 7920 -> '1.5 mi', 300 -> '300 ft'
function fmtMiles(feet) {
  if (feet === null || feet === undefined) return '';
  return feet >= 528 ? (feet / 5280).toFixed(1) + ' mi' : Math.round(feet) + ' ft';
}
// 9123456789 -> '9 GB'
function fmtBytes(bytes) {
  if (bytes === null || bytes === undefined) return '';
  if (bytes >= 1e9) return (bytes / 1e9 < 10 ? (bytes / 1e9).toFixed(1) : Math.round(bytes / 1e9)) + ' GB';
  if (bytes >= 1e6) return Math.round(bytes / 1e6) + ' MB';
  return Math.round(bytes / 1e3) + ' KB';
}
// plural(3, 'game') -> '3 games', plural(1, 'shot') -> '1 shot'
function plural(count, word, words) {
  return count + ' ' + (count === 1 ? word : (words || word + 's'));
}

/* ---- watching a background job ---- */

// Ask about a job every `every` ms (default 2000) until it is no longer running.
// onUpdate(info) gets the answer of GET /api/jobs/<name> each time. Returns a function that stops the polling.
function pollJob(name, onUpdate, every) {
  let stopped = false, timer = null;
  async function ask() {
    if (stopped) return;
    try {
      const info = await api('/api/jobs/' + encodeURIComponent(name));
      onUpdate(info);
      if (!info.running && !info.starting) { stopped = true; return; }
    } catch (problem) {
      onUpdate({ name: name, running: false, lines: [], progress: {}, error: problem.message });
      stopped = true;
      return;
    }
    timer = setTimeout(ask, every || 2000);
  }
  ask();
  return function () { stopped = true; clearTimeout(timer); };
}

// Ask a URL every `every` ms until `until(reply)` is true (a job that runs inside the dashboard). Returns a stop function.
function pollUntil(path, onUpdate, until, every) {
  let stopped = false, timer = null;
  async function ask() {
    if (stopped) return;
    try {
      const reply = await api(path);
      onUpdate(reply);
      if (until(reply)) { stopped = true; return; }
    } catch (problem) {
      toast(problem.message, 'bad');
      stopped = true;
      return;
    }
    timer = setTimeout(ask, every || 1000);
  }
  ask();
  return function () { stopped = true; clearTimeout(timer); };
}
