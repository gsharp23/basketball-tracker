/* The Game page's six-step tracker (GET /api/pipeline/<stem>) and step 4, Check detections
   (GET /api/detections/<stem>, POST .../start). Loaded after game.js; it reads the game from the URL. */
(function () {
  const stem = urlParam('game');
  let timer = null;

  function pct(value) { return value === null || value === undefined ? '–' : (value * 100).toFixed(0) + '%'; }
  function two(value) { return value === null || value === undefined ? '–' : Number(value).toFixed(2); }

  async function loadStrip() {
    const strip = byId('game-strip');
    if (!stem) { byId('pipeline-card').hidden = true; byId('detections').hidden = true; return; }
    let game;
    try { game = await api('/api/pipeline/' + encodeURIComponent(stem)); } catch (problem) {
      byId('pipeline-where').textContent = problem.message; return;
    }
    byId('pipeline-where').textContent = game.done ? 'All six steps done' : 'Now: ' + game.next.label + ' · ' + game.status_label;
    strip.replaceChildren.apply(strip, game.steps.map(function (step) {
      const words = step.state === 'done' ? 'Done' : step.state === 'current' ? 'Current' : 'Not started';
      const head = el('div', { class: 'pipe-state' }, [
        el('span', { class: 'pipe-no' }, step.state === 'done' ? icon('check', 13) : String(step.number)), words]);
      const body = [head, el('div', { class: 'pipe-label' }, step.label), el('div', { class: 'pipe-detail' }, step.detail)];
      if (step.state === 'current' && step.button) body.push(el('a', { class: 'btn btn-red btn-sm', href: step.url, style: 'align-self: flex-start; margin-top: 4px' }, step.button));
      // Step 6 is not done, but Colab's box score is back: "Early stats" opens it with a banner (numbers can change).
      if (step.key === 'stats' && step.state !== 'done' && game.early) {
        body.push(el('a', { class: 'btn btn-outline btn-sm', href: game.early.url, title: game.early.words, style: 'align-self: flex-start; margin-top: 4px' }, 'Early stats'));
      }
      return el('li', { class: 'pipe-step ' + step.state }, body);
    }));
  }

  function showScore(reply) {
    const score = reply.score;
    byId('det-score').hidden = !score;
    if (!score) return;
    byId('det-map').textContent = two(score.map50);
    byId('det-pr').textContent = 'Precision ' + pct(score.precision) + ' · Recall ' + pct(score.recall) + ' · ' + score.frames + ' pictures';
    const rows = Object.keys(score.per_class).map(function (name) {
      const row = score.per_class[name];
      return el('tr', {}, [el('td', {}, name), el('td', {}, two(row.ap50)), el('td', {}, pct(row.precision)), el('td', {}, pct(row.recall)),
        el('td', { class: 'muted' }, row.tp + ' found of ' + row.truth + (row.fp ? ' · ' + row.fp + ' extra' : ''))]);
    });
    byId('det-classes').replaceChildren.apply(byId('det-classes'), rows);
    byId('det-note').textContent = reply.final
      ? 'Final score from ' + reply.confirmed + ' confirmed pictures' + (reply.detector ? ' · detector ' + reply.detector : '') + '. IoU ≥ 0.5.'
      : 'Live score so far, from the ' + reply.confirmed + ' pictures confirmed. It becomes final at ' + reply.target + '.';
  }

  async function loadCheck() {
    clearTimeout(timer);
    if (!stem) return;
    let reply;
    try { reply = await api('/api/detections/' + encodeURIComponent(stem)); } catch (problem) {
      byId('det-progress').textContent = problem.message; return;
    }
    const chip = byId('det-chip');
    const words = { none: 'Not started', picking: 'Taking pictures', checking: 'In progress', done: 'Done' }[reply.state];
    chip.textContent = words;
    chip.className = 'chip ' + (reply.state === 'done' ? 'chip-green' : reply.state === 'none' ? 'chip-grey' : 'chip-red');
    byId('det-bar').style.width = Math.min(100, Math.round(reply.confirmed / reply.target * 100)) + '%';
    byId('det-progress').textContent = reply.state === 'none' ? 'No pictures checked yet.'
      : reply.confirmed + ' of ' + reply.target + ' confirmed · ' + reply.in_check + ' pictures ready in the editor'
        + (reply.job_running ? ' · taking more pictures and running the model on them…' : '');
    const buttons = [];
    if (reply.state === 'none') {
      buttons.push(el('button', { class: 'btn btn-red', type: 'button', onclick: start }, 'Check detections'));
    } else {
      if (reply.in_check) buttons.push(el('a', { class: 'btn btn-red', href: reply.editor_url }, reply.state === 'done' ? 'Open the pictures again' : 'Check detections'));
      if (reply.in_check < reply.target && !reply.job_running) buttons.push(el('button', { class: 'btn btn-outline', type: 'button', onclick: start }, 'Take more pictures'));
    }
    byId('det-buttons').replaceChildren.apply(byId('det-buttons'), buttons);
    showScore(reply);
    if (reply.job_running) timer = setTimeout(loadCheck, 5000);
  }

  async function start() {
    const reply = await tryToast(function () { return postJSON('/api/detections/' + encodeURIComponent(stem) + '/start'); });
    if (!reply) return;
    if (reply.in_check && !reply.job_running) { location.href = reply.editor_url; return; }
    toast('Taking pictures of this game and running the model on them. The editor opens when they are ready.', 'good');
    loadCheck();
    loadStrip();
  }

  loadStrip();
  loadCheck();
  if (location.hash === '#detections') setTimeout(function () { const card = byId('detections'); if (card) card.scrollIntoView(); }, 300);
})();
