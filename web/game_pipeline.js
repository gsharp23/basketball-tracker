/* The Game page's six-step tracker (GET /api/pipeline/<stem>), the "what now" panel and the Colab check-in under
   it, and step 4, Check detections (GET /api/detections/<stem>, POST .../start). Loaded after game.js; it reads the
   game from the URL (a page opened without ?game= shows the remembered game: its name comes with the summary).

   The "what now" panel says what the current step needs: a status pill, a headline, a sentence or two, three tiles
   and the one red button. The check-in lists the stages of main.py (main.STAGES) with what Colab said about each
   (GET /api/drive/status/<stem>: "stages", "progress", "heartbeat"); a game Colab never reported on shows what the
   files on this laptop say (the summary's game.stages). game.js hands over the summary and the checklist it reads
   (the 'game:summary' and 'game:checklist' events). Every value shown is one the server gave: a value nobody has
   is "—", never a guess. */
(function () {
  let stem = urlParam('game');
  let timer = null, refreshTimer = null, lastChecklistStep = null, lastRefresh = 0, filmTimer = null;
  const known = { game: null, check: null, drive: null, summary: null, checklist: null };

  // The stages in the order main.py runs them (main.STAGES); a stage the server names that is not here is added after.
  const STAGE_ORDER = ['detect', 'ball', 'court', 'teams', 'jerseys', 'tactical', 'stats'];
  const STAGE_PILLS = { done: 'Done', running: 'Running', half: 'Part-way', todo: 'Waiting' };
  // What each stage does, in words that read the same before, while and after it runs.
  const STAGE_WHAT = { detect: 'Finds the players', ball: 'Follows the ball', court: 'Maps the court', teams: 'Sorts the players into teams',
                       jerseys: 'Reads the jersey numbers', tactical: 'Draws the court view', stats: 'Works out the stats' };
  const NONE = '—';

  function pct(value) { return value === null || value === undefined ? '–' : (value * 100).toFixed(0) + '%'; }
  function two(value) { return value === null || value === undefined ? '–' : Number(value).toFixed(2); }
  function stepOf(key) { return (known.game.steps.find(function (step) { return step.key === key; })) || {}; }

  // "2026-12-01 13:41:30" -> {day: "1 Dec", time: "13:41"}; null when there is no time to show.
  function whenParts(text) {
    const found = /^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2}))?/.exec(text || '');
    if (!found) return null;
    return { day: Number(found[3]) + ' ' + MONTHS[Number(found[2]) - 1], time: found[4] ? found[4] + ':' + found[5] : '' };
  }

  // "62 min" from the summary's seconds, else from the pipeline's "62:09"; null when neither knows.
  function videoLength() {
    if (known.summary && known.summary.seconds) return fmtLength(known.summary.seconds);
    const found = /^(\d+):(\d{2})$/.exec((known.game && known.game.length_words) || '');
    return found ? fmtLength(Number(found[1]) * 60 + Number(found[2])) : null;
  }

  /* ================================ the six step cards ================================ */

  async function loadStrip() {
    const strip = byId('game-strip'), where = byId('pipeline-where');
    if (!stem) { ['pipeline-card', 'now-grid', 'detections'].forEach(function (id) { byId(id).hidden = true; }); return; }
    let game;
    try { game = await api('/api/pipeline/' + encodeURIComponent(stem)); } catch (problem) {
      where.hidden = false;
      where.textContent = problem.message;
      return;
    }
    const wasPending = known.game && !known.game.stem && known.game.film;
    known.game = game;
    // A training video that was being copied from Drive has arrived: the whole page reads itself again.
    if (wasPending && game.stem) { location.reload(); return; }
    clearTimeout(filmTimer);
    if (game.film && !game.stem && game.video && game.video.state === 'downloading') filmTimer = setTimeout(loadStrip, 4000);
    where.textContent = game.done ? 'All six steps done' : 'Now: ' + game.next.label + ' · ' + game.status_label;
    where.hidden = true;        // the pill of the panel under the steps says it
    strip.replaceChildren.apply(strip, game.steps.map(function (step) {
      const words = step.state === 'done' ? 'Done' : step.state === 'current' ? 'Current' : 'Not started';
      const head = el('div', { class: 'pipe-state' }, [
        el('span', { class: 'pipe-no' }, step.state === 'done' ? icon('check', 13) : String(step.number)), words]);
      // Compact, as the mockup has them: the state, the name, one line of detail (all of it in the tooltip).
      // The step's button is the red one in the panel below; "Early stats" (game.early) is beside it.
      return el('li', { class: 'pipe-step ' + step.state, title: step.detail },
        [head, el('div', { class: 'pipe-label' }, step.label), el('div', { class: 'pipe-detail' }, step.detail)]);
    }));
    showNow();
    showCheckin();
    showJerseyReminder();
  }

  /* ================================ the reminder before Colab: the opponent's jersey numbers ================================ */

  // Colab reads the jersey numbers against the opponent's roster, so the numbers go in before the game is sent.
  // GET /api/stats/<stem>/opponent gives the team and its saved roster (typed on Game stats, in the roster card
  // beside "Save roster" and "Save and run Colab"). Shown until Colab's results are back; never for a training video.
  let opponentAsked = null;

  function showJerseyReminder() {
    const holder = byId('jersey-reminder'), game = known.game;
    if (!game || game.film || game.archived || game.current > 3) { holder.hidden = true; return; }
    if (!opponentAsked) opponentAsked = api('/api/stats/' + encodeURIComponent(stem) + '/opponent').catch(function () { return null; });
    opponentAsked.then(function (reply) {
      if (!reply) { holder.hidden = true; return; }
      const team = reply.team, count = team ? Object.keys(team.roster || {}).length : 0;
      const link = withParams('stats.html', { game: stem }) + '#opp-card';
      holder.classList.toggle('ok', count > 0);
      if (!team) {
        holder.replaceChildren(el('span', {}, [el('b', {}, 'Opponent jerseys · before Colab: '), 'name the opponent, then enter their jersey numbers. Colab reads the numbers against them.']),
                               el('a', { class: 'btn btn-outline btn-sm', href: link }, 'Enter opponent jerseys'));
      } else if (!count) {
        holder.replaceChildren(el('span', {}, [el('b', {}, 'Opponent jerseys · before Colab: '), 'no jersey numbers are entered for ' + team.name + ' yet. Enter them first, so Colab reads the numbers against them.']),
                               el('a', { class: 'btn btn-red btn-sm', href: link }, 'Enter opponent jerseys'));
      } else {
        holder.replaceChildren(el('span', {}, [el('b', {}, 'Opponent jerseys: '), plural(count, 'number') + ' entered for ' + team.name + '. Check them before Colab if their roster changed.']),
                               el('a', { class: 'btn btn-outline btn-sm', href: link }, 'Check or change'));
      }
      holder.hidden = false;
    });
  }

  /* ================================ what now: the current step ================================ */

  function tile(label, value, sub, kind) {
    const missing = value === null || value === undefined || value === '';
    return el('div', { class: 'tile now-tile' }, [
      el('div', { class: 'tile-label' }, label),
      el('div', { class: 'tile-value' + (missing ? ' none' : kind ? ' ' + kind : '') }, missing ? NONE : String(value)),
      el('div', { class: 'tile-sub' }, sub || '')]);
  }

  function outline(words, href, more) {
    return el('a', Object.assign({ class: 'btn btn-outline btn-sm', href: href }, more || {}), words);
  }
  function primary(words, href, more) {
    return el('a', Object.assign({ class: 'btn btn-red btn-big', href: href }, more || {}), words);
  }

  /* ================================ Archive to Drive and Bring back (src/archive.py) ================================ */

  // A finished game's video and heavy results can move to the Hoops Tracker folder on Google Drive; the stats stay.
  // While a copy runs the panel shows how far (GET /api/archive/<stem> every 2 s), then the page reads the game again.
  let archiveTimer = null;
  const archiveState = { job: null };

  function fmtBytes(count) {
    if (count === null || count === undefined) return '—';
    if (count >= 1e9) return (count / 1e9).toFixed(1) + ' GB';
    if (count >= 1e6) return Math.round(count / 1e6) + ' MB';
    return Math.max(1, Math.round(count / 1e3)) + ' KB';
  }

  function archiveWhen(marker) {
    const text = marker && marker.when ? String(marker.when).slice(0, 10) : '';
    return text ? fmtDate(text) : '';
  }

  async function archiveAction(path, body, verb) {
    const reply = await tryToast(function () { return postJSON(path, body || {}); });
    if (!reply) return;
    archiveState.job = reply.job;
    toast(verb + ' started. This takes a few minutes for a full game.', 'good');
    showNow();
    watchArchive();
  }

  function watchArchive() {
    if (archiveTimer) clearTimeout(archiveTimer);
    archiveTimer = setTimeout(async function () {
      archiveTimer = null;
      let reply;
      try { reply = await api('/api/archive/' + encodeURIComponent(stem)); } catch (problem) { return; }
      archiveState.job = reply.job;
      if (reply.job && reply.job.state === 'copying') { showNow(); watchArchive(); return; }
      if (reply.job) toast(reply.job.message, reply.job.state === 'done' ? 'good' : 'bad');
      if (reply.job && reply.job.state === 'done') { location.reload(); return; }
      showNow();
    }, 2000);
  }

  function archiveButton(words, path, verb, kind) {
    return el('button', { type: 'button', class: kind === 'primary' ? 'btn btn-red btn-big' : 'btn btn-outline btn-sm',
                          onclick: function () { this.disabled = true; archiveAction(path, {}, verb); } }, words);
  }

  // The "what now" view of an archived game, or of a copy that is going on.
  function archiveView(view, game) {
    const job = archiveState.job;
    const marker = game.archived;
    if (job && job.state === 'copying') {
      view.kind = 'blue';
      const isFilm = !!(known.game && known.game.film);
      view.pill = job.kind === 'archive' ? (isFilm ? 'Cleaning up' : 'Archiving to Google Drive') : 'Bringing back from Google Drive';
      view.title = job.kind === 'archive' ? (isFilm ? 'Copying everything to Model Training Games on Google Drive' : 'Moving this game to Google Drive')
        : 'Copying this game back to the laptop';
      view.words = [job.words, el('div', { class: 'progress progress-blue' }, el('span', { style: 'width: ' + Math.round(job.how_far * 100) + '%' }))];
      view.primary = el('span', { class: 'small muted' }, 'Keep this page open until it is done.');
      return true;
    }
    if (!marker) return false;
    view.kind = 'grey';
    const when = archiveWhen(marker);
    if (marker.film) {
      // Clean up of a training video: everything is kept on Drive for good; only the working copy of the video left.
      view.pill = 'Cleaned up · kept on Google Drive';
      view.title = 'This training video is cleaned up';
      view.words = ['The video and every result (' + fmtBytes(marker.bytes) + ') are kept for good in Model Training Games on Google Drive' +
                    (when ? ', checked on ' + when : '') + '. Only the working copy of the video was deleted from this computer: ' +
                    'its results, marks and training labels are still here, so nothing that counts changed. ' +
                    'Bring the video back to mark the court again, check detections or watch it on Game Footage.',
                    el('div', { class: 'small muted' }, marker.drive_folder || '')];
      view.primary = archiveButton('Bring the video back', '/api/archive/' + encodeURIComponent(stem) + '/back', 'Bring back', 'primary');
      if (job && job.state === 'failed') view.words.push(el('div', { class: 'callout' }, job.message));
      return true;
    }
    view.pill = 'On Google Drive';
    view.title = 'This game is archived on Google Drive';
    view.words = ['Its video and heavy results (' + fmtBytes(marker.bytes) + ') moved to the Hoops Tracker folder on Google Drive' +
                  (when ? ' on ' + when : '') + '. The box score and play-by-play still count. ' +
                  'Bring it back to watch, tag or review it again; the copy on Drive stays as a backup.',
                  el('div', { class: 'small muted' }, marker.drive_folder || '')];
    view.primary = archiveButton('Bring back', '/api/archive/' + encodeURIComponent(stem) + '/back', 'Bring back', 'primary');
    if (job && job.state === 'failed') view.words.push(el('div', { class: 'callout' }, job.message));
    return true;
  }

  // Clean up, for a training video whose results are back: every result and the video are copied into Model
  // Training Games on Google Drive and checked; then only the working copy of the video is deleted from this computer.
  function cleanUpButton() {
    return el('button', { type: 'button', class: 'btn btn-outline btn-sm', title: 'Keep everything in Model Training Games on Google Drive, then delete only the working copy of the video from this computer',
      onclick: function () {
        if (!window.confirm('Clean up this training video?\n\n' +
          '1. The video and every result are copied into Model Training Games on Google Drive and each copy is checked. They stay there for good.\n' +
          '2. Only then the working copy of the video is deleted from the videos drive on this computer.\n\n' +
          'The results, stats, marks and training labels stay on this computer, so no number changes. ' +
          'Check detections and Game Footage need the video: Bring the video back copies it from Drive again.')) return;
        this.disabled = true;
        archiveAction('/api/archive/' + encodeURIComponent(stem), {}, 'Clean up');
      } }, 'Clean up');
  }

  // Step 1 of a training video that is on Google Drive only: copy it to this computer (POST .../bring), then watch it.
  async function bringFilm(button) {
    button.disabled = true;
    const reply = await tryToast(function () { return postJSON('/api/training/film/' + encodeURIComponent(stem) + '/bring', {}); });
    if (!reply) { button.disabled = false; return; }
    toast('Copying the video from Google Drive. This page follows it.', 'good');
    loadStrip();
  }

  function filmCopyView(view, game) {
    const video = game.video || {};
    view.pill = video.state === 'downloading' ? 'Copying from Google Drive' : video.state === 'failed' ? 'The copy stopped' : 'On Google Drive';
    view.kind = video.state === 'failed' ? 'red' : video.state === 'downloading' ? 'amber' : 'grey';
    view.title = video.state === 'downloading' ? 'Copying this video to this computer'
      : video.state === 'failed' ? 'The copy from Google Drive stopped' : 'Copy this training video to this computer';
    view.words = [video.message || '',
      video.state === 'downloading' ? el('div', { class: 'progress progress-blue' }, el('span', { style: 'width: ' + Math.max(2, video.percent || 0) + '%' }))
        : el('div', { class: 'small muted' }, 'A working copy goes into the Training Videos folder on the videos drive. The original stays in Model Training Games on Google Drive, always.')];
    view.primary = video.state === 'downloading' ? el('span', { class: 'small muted' }, 'Keep Hoops Tracker open until it is done.')
      : el('button', { class: 'btn btn-red btn-big', type: 'button', onclick: function () { bringFilm(this); } }, video.state === 'failed' ? 'Try again' : 'Copy to this computer');
  }

  // "Re-mark court" and "Mark the court" go to the court card at the foot of the page; a folded card opens.
  function openCourt() {
    const folded = byId('court-folded'), unfold = byId('court-unfold');
    if (folded && !folded.hidden && unfold) unfold.click();
  }

  // Did Colab itself say how far each stage is (its status file in Drive)? Else the rows are this laptop's files.
  function colabReported() { return !!(known.drive && known.drive.stages && Object.keys(known.drive.stages).length); }

  function stagesDone() {
    const rows = stageRows();
    const told = rows.filter(function (row) { return row.state; });
    return told.length ? rows.filter(function (row) { return row.state === 'done'; }).length + ' of ' + rows.length : null;
  }

  // The three tiles, by step. Only what the server said.
  function tilesFor(current) {
    const game = known.game, check = known.check, drive = known.drive || game.drive || {};
    const video = tile('Video', videoLength(), current > 2 && game.size_words ? game.size_words + ' file' : 'Of game video');
    const stepsDone = game.steps.filter(function (step) { return step.state === 'done'; }).length;
    if (current <= 2) {
      const loading = game.video && game.video.state === 'downloading' && typeof game.video.percent === 'number';
      return [current === 1 ? tile('Downloaded', loading ? game.video.percent + '%' : null, (game.video && game.video.words) || '') : video,
              tile('Video file', game.size_words || null, current === 1 ? '' : 'In the clips folder'),
              tile('Steps done', stepsDone + ' of ' + game.steps.length, 'Next: ' + game.next.label)];
    }
    if (current === 3) {
      const progress = drive.progress || {};
      const far = ['running', 'copying'].indexOf(drive.state) >= 0 && typeof progress.how_far === 'number' ? Math.round(100 * progress.how_far) + '%' : null;
      const sent = whenParts(drive.sent);
      return [tile(drive.state === 'copying' ? 'Copied to Drive' : 'Colab progress', far, far ? (progress.stage_words || progress.left || '') : (drive.words || 'Not running yet')),
              tile('Stages done', stagesDone(), colabReported() ? 'As Colab reported them' : 'From the files on this laptop'),
              tile('Last check-in', drive.heartbeat || null, sent ? 'Sent ' + sent.day + (sent.time ? ' ' + sent.time : '') : 'Not sent yet')];
    }
    const back = whenParts(drive.imported);
    const backTile = tile('Results back', back ? back.day : null, back ? [back.time, 'from Colab'].filter(Boolean).join(' · ') : 'Not brought back from Colab');
    const confirmed = check
      ? tile('Pictures confirmed', check.confirmed + ' of ' + check.target,
             check.state === 'none' ? 'No pictures checked yet' : check.needed > 0 ? check.needed + ' to go' : 'All confirmed', check.needed > 0 ? '' : 'good')
      : tile('Pictures confirmed', null, '');
    if (current === 4) return [confirmed, backTile, video];
    const score = check && check.score;
    return [tile('Detection score', score ? two(score.map50) : null, score ? 'mAP50 · ' + (check.final ? 'final' : 'so far') + ' · ' + score.frames + ' pictures' : 'Not scored'),
            confirmed, backTile];
  }

  // Step 3 follows the checklist game.js reads (the five steps of sending a game to Colab): its words, its button.
  function colabView(view) {
    const game = known.game, drive = known.drive || game.drive || {}, list = known.checklist;
    const step = list ? list.steps[list.current - 1] : null;
    if (['running', 'copying', 'waiting'].indexOf(drive.state) >= 0 && drive.words) view.pill = drive.words;
    else if (game.status_label === 'Send to Colab') view.pill = (stepOf('court').state === 'done' ? 'Court marked · ' : '') + 'Send to Colab is next';
    view.title = drive.state === 'failed' ? 'Colab stopped with an error'
      : drive.stale ? 'Colab has gone quiet'
      : drive.state === 'copy failed' ? 'The copy to Google Drive failed'
      : drive.state === 'running' ? 'Colab is working on this game'
      : drive.state === 'copying' ? 'Copying the game to Google Drive'
      : drive.state === 'done' ? 'Colab is done. The results are coming back.'
      : drive.state === 'waiting' ? 'Open Colab and press Run all'
      : drive.state === 'needs_court' ? 'Colab is waiting for the court files'
      : 'Send this game to Colab';
    if (step) {
      view.words = [step.explanation || '',
        step.note ? el('span', { class: 'text-orange' }, step.note) : null,
        step.state === 'locked' && step.locked_reason ? el('span', { class: 'text-orange' }, step.locked_reason) : null];
    } else {
      view.words = [drive.message || stepOf('colab').detail || ''];
    }
    if (step && step.state === 'live' && typeof checklistButton === 'function') {
      view.primary = checklistButton(step);              // the same button as the checklist's: Send to Colab, Open Colab, Mark the court
      view.primary.className = 'btn btn-red btn-big';
    } else {
      view.primary = primary(step && step.state === 'locked' ? 'See the checklist' : 'See the progress', '#processing');
    }
    const colabIsMain = step && step.action && step.action.kind === 'colab' && step.state === 'live';
    if (list && list.colab_url && !colabIsMain && ['waiting', 'running', 'failed'].indexOf(drive.state) >= 0) {
      view.others.push(outline('Open Colab', list.colab_url, { target: '_blank', rel: 'noopener' }));
    }
  }

  // Step 4: the same button as the Step 4 card below (start the check, or open the editor).
  function checkView(view) {
    const game = known.game, check = known.check, step = stepOf('detections');
    const colab = (known.drive || game.drive || {}).state === 'done';
    view.pill = (colab ? 'Colab finished' : 'Processing finished') + ' · Check detections is next';
    if (!check) {
      view.title = 'Check the model\'s boxes on this game';
      view.words = [step.detail || ''];
      view.primary = primary(step.button || 'Check detections', '#detections');
      return;
    }
    const about = 'about ' + check.target + ' pictures';
    if (check.state === 'none') {
      view.title = 'Check the model\'s boxes on this game';
      view.words = ['The results are here. Press Check detections: the app takes ' + about + ' of this game and runs the model on them. '
        + 'Then you confirm or fix its boxes (ball, referees, players, hoop). Your fixes also train the next detector.'];
    } else if (check.job_running && !check.in_check) {
      view.title = 'Taking pictures of this game for the check';
      view.words = ['The app is taking ' + about + ' of this game and running the model on them. The editor opens when they are ready.'];
    } else {
      view.title = 'Confirm the boxes from ' + (colab ? 'Colab' : 'the model') + '. Your fixes train the next model.';
      view.words = ['The model has drawn its boxes (ball, referees, players, hoop) on ' + plural(check.in_check, 'picture') + ' of this game. '
        + 'Confirm or fix them in the editor' + (check.needed > 0 ? ': ' + check.needed + ' more to reach ' + check.target : '') + '. Then review the shots on Shot Review.'];
    }
    if (check.state === 'none') view.primary = el('button', { class: 'btn btn-red btn-big', type: 'button', onclick: start }, 'Check detections');
    else if (check.in_check) view.primary = primary('Check detections', check.editor_url);
    else if (check.job_running) view.primary = el('button', { class: 'btn btn-red btn-big', type: 'button', disabled: true }, 'Taking pictures...');
    else view.primary = el('button', { class: 'btn btn-red btn-big', type: 'button', onclick: start }, 'Take more pictures');
  }

  function showNow() {
    const game = known.game;
    if (!game) return;
    const current = game.current, step = game.steps[Math.min(current, game.steps.length) - 1];
    const view = { kind: game.status_kind || 'grey', pill: game.status_label, title: '', words: [step.detail || ''], others: [], primary: null };
    if (archiveView(view, game)) {
      // On Drive (or a copy going on): the stats still open; nothing else runs until the files are back.
      if (stepOf('stats').state === 'done') view.others.push(outline('Open stats', stepOf('stats').url));
    } else if (current === 1 && game.film && !game.stem) {
      filmCopyView(view, game);
    } else if (current === 1) {
      const video = game.video || {};
      view.title = video.state === 'downloading' ? 'The game video is downloading' : video.state === 'failed' ? 'The video download failed' : 'This game is waiting for its video';
      view.words = [video.message || step.detail || ''];
      view.primary = primary(step.button, step.url);
    } else if (current === 2) {
      view.pill = 'Video is in · Mark the court is next';
      view.title = 'Mark the court so this game can go to Colab';
      view.words = [(step.detail || '') + ' The court steps are at the foot of this page; each one opens in a new tab.'];
      view.primary = primary(step.button || 'Mark the court', '#court', { onclick: openCourt });
    } else if (current === 3) {
      colabView(view);
    } else if (current === 4) {
      checkView(view);
    } else if (current === 5) {
      view.pill = 'Boxes confirmed · Review shots is next';
      view.title = 'Review the shots: made or miss, shot spot and jersey';
      view.words = [(step.detail || '') + ' The final box score and play-by-play come after that.'];
      view.primary = primary(step.button || 'Review shots', step.url);
    } else if (current === 6) {
      view.pill = 'Shots reviewed · Stats are next';
      view.title = 'Open the box score and play-by-play';
      view.words = [step.detail || ''];
      view.primary = primary(step.button || 'Open stats', step.url);
    } else {
      view.pill = 'All six steps done';
      view.title = 'This game is finished';
      view.words = ['Every step is done: the box score and play-by-play are ready.'];
      view.primary = primary('Open stats', stepOf('stats').url);
      // Finished: its video and heavy results can move to Google Drive to free this laptop (the stats stay).
      if (!game.film) view.others.push(archiveButton('Archive to Drive', '/api/archive/' + encodeURIComponent(stem), 'Archive to Drive', 'outline'));
    }
    // A training video whose results are back from Colab: Clean up keeps it all on Drive and frees the videos drive.
    if (game.film && game.stem && !game.archived && stepOf('colab').state === 'done') view.others.push(cleanUpButton());
    // The small buttons on the left: the other places of this game that are open already.
    const others = [];
    const archived = !!game.archived || !!(archiveState.job && archiveState.job.state === 'copying');
    const level = archived ? 0 : current;      // on Drive: none of the usual buttons, the files are not on this laptop
    if (level >= 3) others.push(outline('Re-mark court', '#court', { onclick: openCourt }));
    if (level >= 4 && level !== 5) others.push(outline('Review shots', stepOf('reviewed').url));
    if (level >= 5) others.push(outline('Detection check', '#detections'));
    // Step 6 is not done, but Colab's box score is back: "Early stats" opens it with a banner (numbers can change).
    if (game.early) others.push(outline('Early stats', game.early.url, { title: game.early.words }));

    const pill = byId('now-pill');
    pill.className = 'now-pill kind-' + view.kind;
    pill.textContent = view.pill;
    byId('now-title').textContent = view.title;
    byId('now-words').replaceChildren.apply(byId('now-words'), view.words.filter(Boolean));
    byId('now-tiles').replaceChildren.apply(byId('now-tiles'), tilesFor(current));
    byId('now-others').replaceChildren.apply(byId('now-others'), others.concat(view.others));
    byId('now-primary').replaceChildren(view.primary);
  }

  /* ================================ the Colab check-in, stage by stage ================================ */

  // One row per stage: {stage, state: 'done' | 'running' | 'half' | 'todo' | null (nobody said), detail}.
  // Colab's own word wins (its status file in Drive); else what the files on this laptop say.
  function stageRows() {
    const drive = known.drive || {}, colab = drive.stages || {}, summary = known.summary;
    const local = (summary && summary.game && summary.game.stages) || {};
    const names = STAGE_ORDER.concat(Object.keys(colab).concat(Object.keys(local)).filter(function (name, at, all) {
      return STAGE_ORDER.indexOf(name) < 0 && all.indexOf(name) === at;
    }));
    const runningNow = drive.state === 'running' && drive.progress ? drive.progress.stage : '';
    return names.map(function (stage) {
      const state = stage === runningNow ? 'running' : (colab[stage] || local[stage] || null);
      return { stage: stage, state: state, detail: stageDetail(stage, state) };
    });
  }

  // What the stage does, or a fact the server has about its result; while it runs, Colab's own progress line.
  function stageDetail(stage, state) {
    const what = STAGE_WHAT[stage] || (typeof STEP_WORDS === 'object' && STEP_WORDS[stage]) || '';
    const drive = known.drive || {}, summary = known.summary, game = known.game;
    if (state === 'running') {
      const progress = drive.progress || {};
      const line = String(progress.line || '').replace(/^Stage \d+ of \d+: \w+(?: - )?/, '');
      const far = typeof progress.how_far === 'number' ? Math.round(100 * progress.how_far) + '%' : '';
      return [far, line].filter(Boolean).join(' · ') || what;
    }
    if (state !== 'done') return what;
    if (stage === 'detect' && game && game.model && game.model.known) return what + ' · detector ' + game.model.label;
    if (stage === 'ball' && summary && summary.ball) return summary.ball.words;
    if (stage === 'court' && game && stepOf('court').state === 'done') return stepOf('court').detail || what;
    if (stage === 'teams' && summary && summary.teams.labels.length >= 2) return 'Two teams: ' + summary.teams.labels.join(' and ');
    if (stage === 'jerseys' && summary) {
      const read = (summary.players.us || []).length + (summary.players.them || []).length;
      // Reads above the league's highest jersey number: no player got them; said here so they are looked at.
      const flags = summary.jersey_flags || {}, aside = Object.keys(flags.set_aside || {}), kept = flags.kept || [];
      const flagWords = aside.length ? ' · read above ' + flags.max + ' and set aside for review: ' + aside.join(', ')
        : kept.length ? ' · above ' + flags.max + ' from an older run, check: ' + kept.join(', ') : '';
      if (read || flagWords) return (read ? plural(read, 'jersey number') + ' read' : what) + flagWords;
    }
    return what;
  }

  // Top right of the panel: when Colab finished, or when it last checked in. The laptop's clock, as the server words it.
  function checkinWhen() {
    const drive = known.drive;
    if (!drive) return '';
    if (drive.connected === false) return 'Google Drive is not connected';
    const back = whenParts(drive.imported);
    const backWords = back ? 'Results back ' + back.day + (back.time ? ' ' + back.time : '') : '';
    if (drive.state === 'done' || drive.state === 'needs_court') {
      const said = /finished at ([^.]+)\./.exec(drive.message || '');
      if (said) return 'Finished ' + said[1];
      return backWords || (drive.heartbeat ? 'Last check-in ' + drive.heartbeat : drive.state === 'done' ? 'Finished' : 'Waiting for the court');
    }
    if (drive.state === 'running') return drive.heartbeat ? (drive.stale ? 'No word since ' : 'Last check-in ') + drive.heartbeat : 'Running';
    if (drive.state === 'failed') return 'Failed' + (drive.error && drive.error.when ? ' ' + drive.error.when : '');
    if (drive.state === 'copying') return 'Copying to Drive';
    if (drive.state === 'waiting') return 'In Drive · waiting for Run all';
    if (drive.state === 'not sent') return 'Not sent to Colab';
    return drive.words || '';
  }

  function showCheckin() {
    const rows = stageRows(), drive = known.drive;
    const holder = byId('checkin-rows');
    holder.replaceChildren.apply(holder, rows.map(function (row, at) {
      return el('li', { class: row.state || 'unknown' }, [
        el('span', { class: 'stage-no' }, String(at + 1)),
        el('span', { class: 'stage-name' }, row.stage),
        el('span', { class: 'stage-detail' }, row.detail),
        el('span', { class: 'stage-pill' }, row.state ? (STAGE_PILLS[row.state] || row.state) : NONE)]);
    }));
    byId('checkin-when').textContent = checkinWhen();
    // Say where the rows come from when it is not Colab's own report.
    const note = byId('checkin-note');
    const fromColab = colabReported();
    const fromFiles = !fromColab && rows.some(function (row) { return row.state; });
    note.textContent = fromColab ? ''
      : drive && drive.connected === false ? (drive.message || 'Google Drive is not connected.') + (fromFiles ? ' The rows show what the files on this laptop say.' : '')
      : fromFiles ? 'Colab has not reported on this game: the rows show what the files on this laptop say.'
      : drive || known.summary ? '' : 'Reading what Colab said...';
    note.hidden = !note.textContent;
  }

  async function loadDrive() {
    clearTimeout(refreshTimer);
    if (!stem) return;
    try { known.drive = await api('/api/drive/status/' + encodeURIComponent(stem)); } catch (problem) {
      known.drive = { connected: false, state: 'not connected', message: problem.message };
    }
    showNow();
    showCheckin();
    // While the game is on its way (copying, waiting for Run all, running, results coming back) look again every half minute.
    const drive = known.drive;
    const live = ['copying', 'waiting', 'running'].indexOf(drive.state) >= 0 || !!drive.can_import;
    if (live) refreshTimer = setTimeout(refresh, 30000);
  }

  function refresh() {
    lastRefresh = Date.now();
    loadStrip();
    loadDrive();
  }

  /* ================================ step 4: Check detections ================================ */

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
    known.check = reply;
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
    showNow();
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

  /* ================================ what game.js read ================================ */

  // The summary: the video's length, the stages as this laptop's files have them, the facts of the check-in rows.
  // A summary read again (the score saved, the court marked, a run that ended) can move the game on: read the steps again.
  document.addEventListener('game:summary', function (event) {
    const again = !!known.summary;
    known.summary = event.detail;
    if (!stem && known.summary.game && known.summary.game.name) {
      // No ?game= in the address: game.js showed the remembered game, so the steps and the panels are for that one.
      stem = known.summary.game.name;
      ['pipeline-card', 'now-grid', 'detections'].forEach(function (id) { byId(id).hidden = false; });
      loadCheck();
      refresh();
      return;
    }
    showNow();
    showCheckin();
    if (again && stem && Date.now() - lastRefresh > 10000) refresh();
  });

  // The checklist (the five steps of sending the game to Colab): step 3 of the panel follows it.
  document.addEventListener('game:checklist', function (event) {
    known.checklist = event.detail;
    const moved = lastChecklistStep !== null && lastChecklistStep !== known.checklist.current;
    lastChecklistStep = known.checklist.current;
    showNow();
    if (moved && stem) refresh();
  });

  showCheckin();
  loadStrip();
  loadCheck();
  loadDrive();
  if (location.hash === '#detections') setTimeout(function () { const card = byId('detections'); if (card) card.scrollIntoView(); }, 300);
})();
