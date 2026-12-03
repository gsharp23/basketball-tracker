/* 2 · Annotate, "Confirm the boxes": the box editor. One picture at a time from the queue (GET /api/training/queue),
   its boxes drawn over the picture in class colours (solid when the model is sure, dashed when not, red while it is
   the one being changed), drag to move, corner handles to resize, Delete to remove, B then drag to draw. Every
   answer and every change to a box is one small PUT at once (no picture work on the server), so leaving the page
   loses nothing. Undo keeps what each picture looked like before each change, in this page.
   The same page is a game's step 4, Check detections (?game=<stem>&check=1): see the end of this file. */

renderSidebar('annotate');

const CLASS_COLOURS = { Ball: '#ffd21f', Referee: '#4fa3ff', Player: '#15c2a0', Hoop: '#ff7a1a' };
const SURE = 0.6;                 // a model box under this confidence is drawn dashed
const MIN_DRAW = 4;               // a drawn box smaller than this (picture pixels) is a slip, not a box
const INSET_ZOOM = 3;             // the zoom inset shows the picture 3x bigger than on screen
const RED = '#d81e27';            // the box being changed (the app's red)
const DASH = '\u2014';            // nothing to show

const page = {
  mode: 'hard', game: urlParam('game') || '', check: urlParam('check') ? '1' : '',
  queue: [], pos: 0, counts: { pictures: 0, checked: 0, unchecked: 0, skipped: 0 },
  classes: Object.keys(CLASS_COLOURS), cls: 'Ball', assist: true, detector: null,
  current: null,                  // the answer of GET /api/training/frame/<game>/<frame>
  boxes: [], status: 'unchecked', // what is on the screen now (saved after every change)
  selected: -1, drawing: false, drag: null, pointer: null,
  history: [],                    // [{game, frame, before: {status, boxes}}] for Undo
  busy: false,
  isCheck: false, checkTarget: 0, // Check detections: the queue keeps to the game's check
  checkFrames: null,              // the frame numbers in that check, in order (null: not known)
  gameWords: '',                  // "vs Opponent · 3 Oct 2026" of ?game=, once a picture or the list has said it
};

function num(n) { return Number(n || 0).toLocaleString('en-US'); }
function copy(value) { return JSON.parse(JSON.stringify(value)); }
function W() { return page.current.record.size[0]; }
function H() { return page.current.record.size[1]; }

/* ---- the queue ---- */

async function loadQueue() {
  const reply = await api(withParams('/api/training/queue', { mode: page.mode, game: page.game, check: page.check }));
  page.queue = reply.queue;
  page.pos = 0;
  page.counts = reply.counts;
  page.classes = reply.classes;
  page.detector = reply.detector;
  page.isCheck = !!reply.check;
  page.checkTarget = reply.check_target || 0;
  page.checkFrames = page.isCheck ? await checkFrames() : null;
  showHead();
  byId('shots-words').textContent = 'Every shot tagged in game analysis is already a labelled 3-second clip. '
    + num(reply.shots_tagged) + ' clip' + (reply.shots_tagged === 1 ? '' : 's') + ' so far.';
  if (!page.classes.includes(page.cls)) page.cls = page.classes[0];
  if (reply.job_running && !page.warnedJob) {
    page.warnedJob = true;
    toast('The Upload screen is still taking pictures or running label assist. You can check pictures now; an answer you save is kept.', '');
  }
  showClasses();
  showAssistWords();
  showProgress();
}

function gameWords(words) { return (words || '').replace(/\d{4}-\d{2}-\d{2}/, fmtDate); }   // "vs Oakmont · 2026-10-03" -> "... · 3 Oct 2026"

// The numbers: the pill in the page head ("n of m frames"), the panel's big "n / m" with what is left, its bar,
// and the small line beside the title.
function showProgress() {
  const counts = page.counts;
  const total = counts.pictures || (page.isCheck ? page.checkTarget : 0);
  byId('progress-words').textContent = num(counts.checked) + ' of ' + num(total) + ' frames';
  byId('count-pill').title = num(counts.checked) + ' of ' + num(total) + ' frames confirmed' + (page.isCheck ? ' for this game\'s check' : '');
  byId('progress-big').textContent = num(counts.checked) + ' / ' + num(total);
  byId('progress-left').textContent = num(Math.max(0, total - counts.checked - counts.skipped)) + ' left'
    + (counts.skipped ? ' · ' + num(counts.skipped) + ' can\'t tell' : '');
  byId('progress-bar').style.width = (total ? Math.round(counts.checked / total * 100) : 0) + '%';
  const current = page.current;
  const game = current ? gameWords(current.words) : (page.gameWords ? gameWords(page.gameWords) : page.game);
  const where = byId('progress-where');
  if (page.isCheck) {
    where.textContent = 'Check detections' + (game ? ' · ' + game : '');
  } else if (current) {
    where.textContent = game + ' · ' + (current.record.conditions.light === 'dim' ? 'dim gym' : 'good light');
  } else {
    where.textContent = game || '';
  }
  where.title = where.textContent;
}

// Where the open picture stands, and the pictures either side of it: among the frames of the game's check when it is
// one of them (Check detections), else among the game's own pictures (the filmstrip's neighbours).
function place() {
  const current = page.current;
  if (!current) return null;
  const game = current.record.game, frame = current.record.frame;
  const list = page.isCheck && game === page.game && page.checkFrames ? page.checkFrames : [];
  const at = list.indexOf(frame);
  if (at >= 0) {
    return { n: at + 1, m: list.length, prev: at > 0 ? { game: game, frame: list[at - 1] } : null,
             next: at < list.length - 1 ? { game: game, frame: list[at + 1] } : null };
  }
  const near = current.neighbours || [];
  const here = near.findIndex(function (item) { return item.current; });
  return { n: current.index + 1, m: current.count, prev: here > 0 ? near[here - 1] : null,
           next: here >= 0 && here < near.length - 1 ? near[here + 1] : null };
}

// Over and under the picture: "FRAME n OF m", the caption (the time in the video, the game), the count in the bar,
// and which buttons can be pressed.
function showFrameWords() {
  const current = page.current, where = place();
  const time = current && current.record.time !== null && current.record.time !== undefined ? fmtClock(current.record.time) : '';
  byId('frame-label').textContent = where ? 'Frame ' + num(where.n) + ' of ' + num(where.m) : 'No frame open';
  byId('caption').textContent = current ? [time ? 'Video ' + time : '', gameWords(current.words)].filter(Boolean).join(' · ') : '';
  byId('bar-count').textContent = where ? num(where.n) + ' / ' + num(where.m) : '';
  byId('bar-time').textContent = time;
  byId('btn-prev').disabled = !(where && where.prev);
  byId('btn-next').disabled = !(where && where.next);
  for (const id of ['btn-right', 'btn-right-panel', 'btn-noball', 'btn-skip', 'btn-draw']) byId(id).disabled = !current;
}

// Previous / Next: look at the picture before or after this one. Nothing is saved, the queue stays as it is.
async function step(by) {
  const where = place();
  const to = where && (by < 0 ? where.prev : where.next);
  if (!to || page.busy) return;
  await openFrame(to.game, to.frame);
}

/* ---- the panel on the right ---- */

function showClasses() {
  byId('classes').replaceChildren(...page.classes.map(function (name, index) {
    const colour = CLASS_COLOURS[name] || '#8a919c';
    return el('button', { type: 'button', class: 'class-row' + (name === page.cls ? ' on' : ''), 'data-cls': name,
                          onclick: function () { chooseClass(name); } },
      [el('span', { class: 'swatch', style: 'background:' + colour }), name, el('span', { class: 'key' }, String(index + 1))]);
  }));
  byId('key-last-class').textContent = String(Math.min(page.classes.length, 9));
}

function chooseClass(name) {
  page.cls = name;
  showClasses();
  // a selected box takes the class: click a wrong box, press the right number
  if (page.selected >= 0 && page.boxes[page.selected] && page.boxes[page.selected].cls !== name) {
    remember();
    page.boxes[page.selected].cls = name;
    page.boxes[page.selected].source = 'coach';
    page.boxes[page.selected].conf = null;
    render();
    save();
  }
}

function showAssistWords() {
  const model = page.detector ? page.detector.label : 'The model';
  byId('assist-words').textContent = page.assist
    ? model + ' draws its guesses. Solid boxes are sure; dashed ones need your call.'
    : 'Off: the model\'s guesses are hidden, and "Confirm" keeps only the boxes you drew yourself.';
}

function showPicturePanel() {
  const current = page.current;
  byId('pic-game').textContent = current ? gameWords(current.words) : DASH;
  byId('pic-time').textContent = current && current.record.time !== null && current.record.time !== undefined ? fmtClock(current.record.time) : DASH;
  byId('pic-condition').textContent = current ? current.condition_words : DASH;
  byId('pic-reason').textContent = current ? current.reason_words : DASH;
  byId('pic-test-set').hidden = !(current && current.test_set);
  byId('pic-first-boxes').textContent = current ? firstBoxesWords(current.record.boxes) : DASH;
}

// This frame's boxes, one row each: the class in small capitals, where the box is and who drew it, and a pill:
// "fix" (red) for the box picked to be changed, "?" (amber) for a guess the model is unsure about, else "ok".
// A click on a row picks that box, as a click on the box itself does.
function boxWords(box) {
  const third = box.cx < W() / 3 ? 'Left' : box.cx > W() * 2 / 3 ? 'Right' : 'Middle';
  const sure = box.conf !== null && box.conf !== undefined ? ' ' + box.conf.toFixed(2) : '';
  if (box.source === 'grounding-dino') return third + ' · Grounding DINO\'s guess' + sure;
  if (box.source === 'model') return third + ' · the model\'s guess' + sure;
  return third + ' · drawn or fixed by you';
}

function showBoxList() {
  const list = byId('box-list');
  if (!page.current) { list.replaceChildren(); page.listed = -1; return; }
  const order = function (item) { const at = page.classes.indexOf(item.box.cls); return at < 0 ? page.classes.length : at; };
  const rows = shownBoxes().sort(function (a, b) { return order(a) - order(b) || a.box.cx - b.box.cx; }).map(function (item) {
    const box = item.box, picked = item.index === page.selected;
    const unsure = isModel(box) && (box.conf || 0) < SURE;
    const state = picked ? ['fix', 'state-fix', 'The box you are changing'] : unsure ? ['?', 'state-unsure', 'The model is unsure about this one']
      : ['ok', 'state-ok', 'Kept as it is drawn'];
    return el('button', { type: 'button', class: 'box-row' + (picked ? ' on' : ''), 'data-index': item.index,
                          onclick: function () { pickBox(item.index); } },
      [el('span', { class: 'what' }, [
         el('span', { class: 'cls' }, [el('i', { style: 'background:' + (CLASS_COLOURS[box.cls] || '#8a919c') }), box.cls]),
         el('span', { class: 'desc' }, boxWords(box))]),
       el('span', { class: 'state ' + state[1], title: state[2] }, state[0])]);
  });
  list.replaceChildren(...(rows.length ? rows : [el('div', { class: 'box-empty' }, 'No box on this frame. Press B, then drag on the picture to draw one.')]));
  if (page.listed !== page.selected) {            // a box picked on the picture: bring its row into sight
    page.listed = page.selected;
    const row = list.querySelector('.box-row.on');
    if (row) {
      if (row.offsetTop < list.scrollTop) list.scrollTop = row.offsetTop;
      else if (row.offsetTop + row.offsetHeight > list.scrollTop + list.clientHeight) list.scrollTop = row.offsetTop + row.offsetHeight - list.clientHeight;
    }
  }
}

function pickBox(index) {
  if (!page.current || page.busy || !page.boxes[index]) return;
  page.selected = index;
  render();
  drawInset();
}

function showFilmstrip() {
  const strip = byId('filmstrip');
  byId('strip-sec').hidden = !page.current;
  if (!page.current) { strip.replaceChildren(); return; }
  strip.replaceChildren(...page.current.neighbours.map(function (item) {
    const dot = item.status === 'checked' ? 'dot-green' : item.status === 'skipped' ? 'dot-grey' : 'dot-yellow';
    return el('a', { href: withParams('annotate.html', { game: item.game, frame: item.frame, check: page.check }), class: item.current ? 'on' : null,
                     title: 'Picture ' + item.frame, onclick: function (event) {
                       event.preventDefault(); tryToast(function () { return openFrame(item.game, item.frame); });
                     } },
      [el('img', { src: item.thumb, alt: '', loading: 'lazy' }), el('span', { class: 'dot ' + dot })]);
  }));
}

/* ---- showing a picture ---- */

function words(text, ...links) {
  const holder = byId('editor-words');
  holder.hidden = !text;
  holder.replaceChildren(text || '', ...links.filter(Boolean));
  byId('editor').classList.toggle('empty', !!text);     // no zoom inset over a message
}

function loadPicture(url) {
  return new Promise(function (done, fail) {
    const img = byId('picture');
    img.onload = function () { done(); };
    img.onerror = function () { fail(new Error('The picture could not be read from the data folder. Reload the page.')); };
    img.src = url;
  });
}

async function openFrame(game, frame) {
  page.busy = true;
  try {
    const reply = await api('/api/training/frame/' + encodeURIComponent(game) + '/' + frame);
    page.current = reply;
    if (game === page.game) page.gameWords = reply.words;
    page.boxes = copy(reply.record.boxes);
    page.status = reply.record.status;
    page.selected = -1;
    page.drawing = false;
    page.drag = null;
    byId('editor').classList.remove('drawing');
    await loadPicture(reply.url);
    const img = byId('picture');
    img.hidden = false;
    byId('editor').style.aspectRatio = W() + ' / ' + H();
    byId('editor').style.setProperty('--ratio', String(W() / H()));     // the stage fits the picture by this (annotate.html)
    words('');
    byId('inset-words').hidden = false;
    render();
    showPicturePanel();
    showFilmstrip();
    showProgress();
    showFrameWords();
    drawInset();
    preloadNext();
  } finally {
    page.busy = false;
  }
}

// The next picture of the queue is fetched now, so "Confirm" shows it at once.
function preloadNext() {
  const next = page.queue[page.pos + 1] || page.queue[page.pos];
  if (!next || !page.current || next.frame === page.current.record.frame) return;
  const img = new Image();
  img.src = page.current.url.replace(/[^/]+\/[^/]+$/, next.game + '/' + next.game + '_' + String(next.frame).padStart(6, '0') + '.jpg');
}

function showDone() {
  page.current = null;
  byId('picture').hidden = true;
  byId('boxes').replaceChildren();
  byId('inset-words').hidden = true;
  render();
  showPicturePanel();
  showFilmstrip();
  showProgress();
  showFrameWords();
  const again = page.isCheck && page.checkFrames && page.checkFrames.length
    ? el('a', { href: '#', onclick: function (event) { event.preventDefault(); tryToast(function () { return openFrame(page.game, page.checkFrames[0]); }); } }, 'Look at the frames again')
    : null;
  if (!page.counts.pictures) {
    words('No pictures yet.', el('a', { href: 'upload.html' }, 'Get some from your games on the Upload screen →'));
  } else if (page.mode === 'unsure') {
    words('No picture the model is unsure about is left.', el('a', { href: '#', onclick: function (event) { event.preventDefault(); setMode('hard'); } }, 'Show the other pictures →'));
  } else if (page.isCheck) {
    words('Every picture is checked: ' + num(page.counts.checked) + ' of ' + num(page.counts.pictures) + '.',
      el('a', { href: gameLink() }, 'Back to the game and its score →'), again);
  } else {
    words('Every picture is checked: ' + num(page.counts.checked) + ' of ' + num(page.counts.pictures) + '.',
      el('a', { href: 'dataset.html' }, 'Build the dataset →'));
  }
  if (page.game && !page.gameWords) nameTheGame();
}

async function openQueued() {
  if (!page.queue.length) { showDone(); return; }
  page.pos = Math.min(page.pos, page.queue.length - 1);
  const next = page.queue[page.pos];
  await openFrame(next.game, next.frame);
}

/* ---- drawing the boxes ---- */

// A first box a model drew: our detector ('model') or Grounding DINO on Colab ('grounding-dino', shown as "GD").
function isModel(box) { return box.source === 'model' || box.source === 'grounding-dino'; }

function firstBoxesWords(boxes) {
  const gd = boxes.some(function (box) { return box.source === 'grounding-dino'; });
  const ours = boxes.some(function (box) { return box.source === 'model'; });
  if (gd && ours) return 'Grounding DINO (Colab) and our detector';
  if (gd) return 'Grounding DINO (Colab)';
  if (ours) return 'Our detector';
  return 'None';
}

function shownBoxes() {
  return page.boxes.map(function (box, index) { return { box: box, index: index }; })
    .filter(function (item) { return page.assist || !isModel(item.box); });
}

function pct(value, whole) { return (value / whole * 100) + '%'; }

// The boxes over the picture and their rows in the panel. A tag says the class ("PLAYER"), " · ?" when the model is
// unsure, " · GD" for a Grounding DINO box; how sure the model is stands in the box's row. The picked box is red.
function render() {
  const holder = byId('boxes');
  showBoxList();
  if (!page.current) { holder.replaceChildren(); return; }
  holder.replaceChildren(...shownBoxes().map(function (item) {
    const box = item.box, picked = item.index === page.selected;
    const colour = picked ? RED : (CLASS_COLOURS[box.cls] || '#8a919c');
    const unsure = isModel(box) && (box.conf || 0) < SURE;
    const label = box.cls + (unsure ? ' · ?' : '') + (box.source === 'grounding-dino' ? ' · GD' : '') + (picked ? ' · drag to fix' : '');
    const node = el('div', {
      class: 'box cls-' + box.cls + (unsure ? ' unsure' : '') + (picked ? ' selected' : ''),
      'data-index': item.index,
      style: '--box:' + colour + ';left:' + pct(box.cx - box.w / 2, W()) + ';top:' + pct(box.cy - box.h / 2, H())
        + ';width:' + pct(box.w, W()) + ';height:' + pct(box.h, H()),
    }, [el('span', { class: 'label' }, label)]);
    for (const corner of ['nw', 'ne', 'sw', 'se']) node.appendChild(el('span', { class: 'handle ' + corner, 'data-corner': corner }));
    return node;
  }));
}

function toPicture(event) {
  const rect = byId('boxes').getBoundingClientRect();
  return { x: Math.min(Math.max((event.clientX - rect.left) / rect.width * W(), 0), W()),
           y: Math.min(Math.max((event.clientY - rect.top) / rect.height * H(), 0), H()) };
}

/* ---- the zoom inset: the picture around the pointer, 3x bigger than on screen ---- */

function drawInset() {
  const canvas = byId('inset'), img = byId('picture');
  const ctx = canvas.getContext('2d');
  ctx.fillStyle = '#2b2b30';
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  if (!page.current || img.hidden || !img.naturalWidth) return;
  const rect = byId('boxes').getBoundingClientRect();
  const screenScale = rect.width / W();                         // screen px per picture px
  const side = canvas.width / (INSET_ZOOM * screenScale);         // picture px shown across the inset
  const at = page.pointer || { x: W() / 2, y: H() / 2 };
  const sx = at.x - side / 2, sy = at.y - side / 2;
  ctx.drawImage(img, sx, sy, side, side, 0, 0, canvas.width, canvas.height);
  const k = canvas.width / side;
  ctx.lineWidth = 2;
  shownBoxes().forEach(function (item) {
    const box = item.box;
    ctx.strokeStyle = item.index === page.selected ? RED : (CLASS_COLOURS[box.cls] || '#8a919c');
    ctx.setLineDash(isModel(box) && (box.conf || 0) < SURE ? [6, 4] : []);
    ctx.strokeRect((box.cx - box.w / 2 - sx) * k, (box.cy - box.h / 2 - sy) * k, box.w * k, box.h * k);
  });
  ctx.setLineDash([]);
  ctx.strokeStyle = 'rgba(255,255,255,0.7)';
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(canvas.width / 2, 0); ctx.lineTo(canvas.width / 2, canvas.height);
  ctx.moveTo(0, canvas.height / 2); ctx.lineTo(canvas.width, canvas.height / 2);
  ctx.stroke();
}

/* ---- moving, resizing, drawing with the pointer ---- */

function edges(box) { return { x1: box.cx - box.w / 2, y1: box.cy - box.h / 2, x2: box.cx + box.w / 2, y2: box.cy + box.h / 2 }; }
function fromEdges(box, e) {
  const x1 = Math.min(e.x1, e.x2), x2 = Math.max(e.x1, e.x2), y1 = Math.min(e.y1, e.y2), y2 = Math.max(e.y1, e.y2);
  box.cx = (x1 + x2) / 2; box.cy = (y1 + y2) / 2; box.w = x2 - x1; box.h = y2 - y1;
}

function onPointerDown(event) {
  if (!page.current || page.busy || event.button !== 0) return;
  const editor = byId('editor');
  editor.setPointerCapture(event.pointerId);
  const at = toPicture(event);
  const handle = event.target.closest('.handle');
  const boxNode = event.target.closest('.box');
  const snapshot = copy(page.boxes);
  if (handle && boxNode) {
    const index = Number(boxNode.dataset.index);
    page.selected = index;
    page.drag = { kind: 'resize', index: index, corner: handle.dataset.corner, start: at, orig: copy(page.boxes[index]), snapshot: snapshot, moved: false };
  } else if (boxNode && !page.drawing) {
    const index = Number(boxNode.dataset.index);
    page.selected = index;
    page.drag = { kind: 'move', index: index, start: at, orig: copy(page.boxes[index]), snapshot: snapshot, moved: false };
  } else if (page.drawing) {
    page.drag = { kind: 'draw', start: at, moved: false };
  } else {
    page.selected = -1;
  }
  render();
  event.preventDefault();
}

function onPointerMove(event) {
  if (!page.current) return;
  const at = toPicture(event);
  page.pointer = at;
  const drag = page.drag;
  if (drag) {
    const dx = at.x - drag.start.x, dy = at.y - drag.start.y;
    if (Math.abs(dx) > 1 || Math.abs(dy) > 1) drag.moved = true;
    if (drag.kind === 'move') {
      const box = page.boxes[drag.index], o = drag.orig;
      // the box keeps its size and stays inside the picture
      box.cx = Math.min(Math.max(o.cx + dx, o.w / 2), W() - o.w / 2);
      box.cy = Math.min(Math.max(o.cy + dy, o.h / 2), H() - o.h / 2);
      render();
    } else if (drag.kind === 'resize') {
      const e = edges(drag.orig);
      if (drag.corner.includes('w')) e.x1 = at.x; else e.x2 = at.x;
      if (drag.corner.includes('n')) e.y1 = at.y; else e.y2 = at.y;
      fromEdges(page.boxes[drag.index], e);
      render();
    } else if (drag.kind === 'draw') {
      const draft = byId('draft');
      draft.hidden = false;
      const x1 = Math.min(drag.start.x, at.x), y1 = Math.min(drag.start.y, at.y);
      draft.style.left = pct(x1, W()); draft.style.top = pct(y1, H());
      draft.style.width = pct(Math.abs(at.x - drag.start.x), W()); draft.style.height = pct(Math.abs(at.y - drag.start.y), H());
    }
  }
  drawInset();
}

function onPointerUp(event) {
  const drag = page.drag;
  if (!drag) return;
  page.drag = null;
  const at = toPicture(event);
  if (drag.kind === 'draw') {
    byId('draft').hidden = true;
    page.drawing = false;
    byId('editor').classList.remove('drawing');
    const w = Math.abs(at.x - drag.start.x), h = Math.abs(at.y - drag.start.y);
    if (w >= MIN_DRAW && h >= MIN_DRAW) {
      remember();
      page.boxes.push({ cls: page.cls, cx: (at.x + drag.start.x) / 2, cy: (at.y + drag.start.y) / 2, w: w, h: h, source: 'coach', conf: null });
      page.selected = page.boxes.length - 1;
      render();
      save();
    }
    return;
  }
  if (drag.moved) {
    const box = page.boxes[drag.index];
    if (box.w < MIN_DRAW || box.h < MIN_DRAW) {        // squeezed to nothing: put it back
      page.boxes[drag.index] = drag.orig;
      render();
      return;
    }
    // a box the coach touched is the coach's box now
    remember(drag.snapshot);
    box.source = 'coach';
    box.conf = null;
    render();
    save();
  }
}

function deleteSelected() {
  if (page.selected < 0 || !page.boxes[page.selected]) return;
  remember();
  page.boxes.splice(page.selected, 1);
  page.selected = -1;
  render();
  save();
}

function startDrawing() {
  if (!page.current) return;
  page.drawing = !page.drawing;
  page.selected = -1;
  byId('editor').classList.toggle('drawing', page.drawing);
  byId('btn-draw').classList.toggle('on', page.drawing);
  render();
  if (page.drawing) toast('Drag on the picture to draw a ' + page.cls + ' box.', '');
}

/* ---- saving, answering, undo ---- */

// Keep what this picture looked like before a change, for Undo. `boxes` is the state before the change
// (the boxes as they are now, unless a drag already moved them: then the copy taken when the drag began).
function remember(boxes) {
  page.history.push({ game: page.current.record.game, frame: page.current.record.frame,
                      before: { status: page.status, boxes: copy(boxes || page.boxes) } });
  if (page.history.length > 200) page.history.shift();
}

function boxesToSave() {
  return page.assist ? page.boxes : page.boxes.filter(function (box) { return !isModel(box); });
}

async function save(status) {
  if (!page.current) return null;
  const record = page.current.record;
  if (status) page.status = status;
  const body = { status: page.status, boxes: boxesToSave() };
  const reply = await tryToast(function () {
    return putJSON('/api/training/frame/' + encodeURIComponent(record.game) + '/' + record.frame, body);
  });
  if (reply) {
    if (page.game) countsOfThisGame(record, reply.record); else page.counts = reply.counts;
    page.boxes = copy(reply.record.boxes);
    page.current.record = reply.record;
    render();
    showProgress();
  }
  return reply;
}

// The PUT answers with the counts of every picture there is. A page that keeps to one game (or to that game's
// check) moves its own counts by the answer just saved, then asks the queue for the exact ones. A change to a box
// alone moves no count, so it asks nothing.
function countsOfThisGame(before, after) {
  if (before.status === after.status) return;
  const counted = before.game === page.game && (!page.isCheck || !page.checkFrames || page.checkFrames.includes(before.frame));
  if (counted) {
    page.counts = Object.assign({}, page.counts);
    page.counts[before.status] = Math.max(0, (page.counts[before.status] || 0) - 1);
    page.counts[after.status] = (page.counts[after.status] || 0) + 1;
  }
  const mode = page.mode;
  api(withParams('/api/training/queue', { mode: mode, game: page.game, check: page.check })).then(function (reply) {
    if (mode !== page.mode) return;
    page.counts = reply.counts;
    showProgress();
  }).catch(function () { /* the counts stay as they were moved */ });
}

function dropFromQueue(game, frame) {
  const index = page.queue.findIndex(function (item) { return item.game === game && item.frame === frame; });
  if (index >= 0) {
    page.queue.splice(index, 1);
    if (index < page.pos) page.pos -= 1;
  }
}

async function answer(kind) {
  if (!page.current || page.busy) return;
  const record = page.current.record;
  remember();
  if (kind === 'noball') page.boxes = page.boxes.filter(function (box) { return box.cls !== 'Ball'; });
  const reply = await save(kind === 'skip' ? 'skipped' : 'checked');
  if (!reply) { page.history.pop(); return; }
  dropFromQueue(record.game, record.frame);
  await openQueued();
}

async function undo() {
  const last = page.history.pop();
  if (!last) { toast('Nothing to undo.', ''); return; }
  if (!page.current || page.current.record.game !== last.game || page.current.record.frame !== last.frame) {
    await openFrame(last.game, last.frame);
  }
  page.boxes = copy(last.before.boxes);
  page.status = last.before.status;
  page.selected = -1;
  const saved = page.assist;
  page.assist = true;                 // an undo puts every box back, model boxes included
  const reply = await save(page.status);
  page.assist = saved;
  render();
  if (reply && page.status === 'unchecked') {
    // back in the queue, at the front, so "next" carries on from here
    dropFromQueue(last.game, last.frame);
    page.queue.splice(page.pos, 0, { game: last.game, frame: last.frame, reason: reply.record.queue_reason });
  }
}

/* ---- the queue modes, the assist switch, the keys ---- */

async function setMode(mode) {
  page.mode = mode;
  for (const button of byId('modes').children) button.classList.toggle('on', button.dataset.mode === mode);
  try { localStorage.setItem('hoops.annotate.mode', mode); } catch (problem) { /* a private window */ }
  await loadQueue();
  await openQueued();
}

function typing(event) {
  const target = event.target;
  return target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.tagName === 'SELECT' || target.isContentEditable);
}

function onKey(event) {
  if (typing(event) || event.ctrlKey || event.metaKey || event.altKey) return;
  const key = event.key;
  if (key === ' ') { event.preventDefault(); tryToast(function () { return answer('right'); }); }
  else if (key === 'n' || key === 'N') tryToast(function () { return answer('noball'); });
  else if (key === 's' || key === 'S' || key === '?') tryToast(function () { return answer('skip'); });
  else if (key === 'z' || key === 'Z') tryToast(undo);
  else if (key === 'b' || key === 'B') startDrawing();
  else if (key === 'Delete' || key === 'Backspace') { event.preventDefault(); deleteSelected(); }
  else if (key === 'Escape') { page.drawing = false; byId('editor').classList.remove('drawing'); byId('btn-draw').classList.remove('on'); byId('draft').hidden = true; page.drag = null; page.selected = -1; render(); }
  else if (key >= '1' && key <= '9' && page.classes[Number(key) - 1]) chooseClass(page.classes[Number(key) - 1]);
}

function wire() {
  const editor = byId('editor');
  // A drag over the picture would otherwise start the browser's own image drag, which cancels the pointer
  // events half-way: no box gets drawn or moved. (draggable="false" on the img and the CSS do the same job.)
  editor.addEventListener('dragstart', function (event) { event.preventDefault(); });
  editor.addEventListener('pointerdown', onPointerDown);
  editor.addEventListener('pointermove', onPointerMove);
  editor.addEventListener('pointerup', onPointerUp);
  editor.addEventListener('pointercancel', function () { page.drag = null; byId('draft').hidden = true; render(); });
  document.addEventListener('keydown', onKey);
  window.addEventListener('resize', drawInset);
  byId('btn-right').addEventListener('click', function () { tryToast(function () { return answer('right'); }); });
  byId('btn-right-panel').addEventListener('click', function () { tryToast(function () { return answer('right'); }); });
  byId('btn-prev').addEventListener('click', function () { tryToast(function () { return step(-1); }); });
  byId('btn-next').addEventListener('click', function () { tryToast(function () { return step(1); }); });
  // A pressed button lets go of the keyboard, so the next Space confirms once and never presses the button again.
  for (const id of ['btn-right', 'btn-right-panel', 'btn-prev', 'btn-next', 'btn-noball', 'btn-skip', 'btn-undo', 'btn-draw']) {
    byId(id).addEventListener('click', function () { byId(id).blur(); });
  }
  byId('btn-noball').addEventListener('click', function () { tryToast(function () { return answer('noball'); }); });
  byId('btn-skip').addEventListener('click', function () { tryToast(function () { return answer('skip'); }); });
  byId('btn-undo').addEventListener('click', function () { tryToast(undo); });
  byId('btn-draw').addEventListener('click', startDrawing);
  byId('assist').addEventListener('change', function () {
    page.assist = byId('assist').checked; page.selected = -1; showAssistWords(); render(); drawInset();
    byId('assist').blur();            // the keys go back to the picture: the next Space confirms, it does not flip this switch
  });
  for (const button of byId('modes').children) {
    button.addEventListener('click', function () { tryToast(function () { return setMode(button.dataset.mode); }); });
  }
}

async function start() {
  wire();
  let mode = 'hard';
  try { mode = localStorage.getItem('hoops.annotate.mode') || 'hard'; } catch (problem) { /* a private window */ }
  page.mode = ['hard', 'order', 'unsure'].includes(mode) ? mode : 'hard';
  for (const button of byId('modes').children) button.classList.toggle('on', button.dataset.mode === page.mode);
  await loadQueue();
  const wanted = urlParam('frame');
  if (page.game && wanted !== null && wanted !== '') {
    await openFrame(page.game, Number(wanted));
    history.replaceState(null, '', withParams('annotate.html', { game: page.game, check: page.check }));
  } else {
    await openQueued();
  }
}

tryToast(start);

/* Check detections (pipeline step 4): opened from the Game page with ?game=<stem>&check=1. The queue keeps to the
   game's ~40 pictures in the check and the counts are theirs; the page head says so and leads back to the Game page
   and its score. Without check=1 this is Training's own screen and the head leads back to the six steps. */
function gameLink() { return withParams('game.html', { game: page.game }) + '#detections'; }

// The two links of the page head. "Finish later" leaves to the same place as the back link: there is nothing to
// save first, every answer and every change to a box was saved when it was made.
function showHead() {
  const back = byId('back-link'), later = byId('finish-later');
  back.textContent = page.isCheck ? 'Back to game' : 'Back to training';
  back.title = page.isCheck ? 'Back to the game and its score' : 'Back to the six steps of Training';
  back.href = later.href = page.isCheck ? gameLink() : 'improve.html';
}

// The frames in the game's check, in order (GET /api/detections/<stem>), for "FRAME n OF m" and Previous / Next.
async function checkFrames() {
  try {
    const reply = await api('/api/detections/' + encodeURIComponent(page.game));
    return Array.isArray(reply.frames) ? reply.frames : null;
  } catch (problem) {
    return null;                    // the place among the game's own pictures is shown instead
  }
}

// With no picture open nothing has said the game's name yet: ask the list of its pictures for it.
function nameTheGame() {
  api(withParams('/api/training/pictures', { game: page.game })).then(function (reply) {
    page.gameWords = reply.words || '';
    showProgress();
  }).catch(function () { /* the line keeps the name in the address */ });
}
