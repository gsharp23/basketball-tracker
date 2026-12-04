/* The game workflow: one of the six steps (?step=1..6, from the sidebar under Home) and the games waiting at it,
   one full-width card each: the game, where it is in words, what this step asks, and the button that does it.
   Data: GET /api/pipeline?season=<id> (the same games as the Games page). A game is at step N when its current step
   is N; step 6 (Stats) also lists the finished games. Games not played yet are one line at the foot of step 1
   (their video comes after the game), not a card each. */

renderSidebar('workflow');

const step = Math.min(6, Math.max(1, Number(urlParam('step')) || 1));

function stepTabs() {
  const holder = byId('wf-steps');
  holder.replaceChildren.apply(holder, GAME_STEPS.map(function (words, index) {
    const number = index + 1;
    return el('a', { href: 'workflow.html?step=' + number, class: 'wf-tab' + (number === step ? ' on' : '') },
              [el('span', { class: 'side-step-no' }, String(number)), words]);
  }));
}

function atStep(game) {
  if (game.unattached) return step === 1;
  if (step === 6) return game.done || game.current === 6;
  return !game.done && game.current === step;
}

// One card: the game and its date on the left, the step's words in the middle, the six dots and the button on the right.
function card(game) {
  const stem = game.stem || game.pending_stem;
  const now = game.steps ? game.steps[step - 1] : null;
  const name = game.unattached ? (game.unattached.file || stem) : (game.opponent || game.title || stem);
  const title = game.stem ? el('a', { href: 'game.html?game=' + encodeURIComponent(game.stem) }, name) : el('span', {}, name);
  const when = [game.date_words || (game.date ? fmtDate(game.date) : 'No date'), game.time, homeWords(game) !== '—' ? homeWords(game) : null,
                game.result_words].filter(Boolean).join(' · ');
  let action = null;
  if (game.unattached) {
    action = el('a', { class: 'btn btn-red', href: withParams('settings.html', { game: game.stem }) + '#add-game' }, 'Add this game');
  } else if (step === 6 && game.done) {
    action = el('a', { class: 'btn btn-red', href: 'stats.html?game=' + encodeURIComponent(game.stem) }, 'Game Stats');
  } else if (game.video && game.video.scheduled && step === 1) {
    action = el('span', { class: 'small muted' }, 'Not played yet');
  } else if (game.video && game.video.state === 'failed' && step === 1) {
    action = el('button', { class: 'btn btn-red', type: 'button', onclick: function () { retryDownload(game, this); } }, 'Try again');
  } else if (step === 1 && game.video && ['waiting', 'missing', 'failed'].indexOf(game.video.state) < 0) {
    action = el('span', { class: 'small muted' }, 'Auto-pickup in progress');
  } else if (now && now.url && game.next) {
    action = el('a', { class: 'btn btn-red', href: game.next.url }, game.next.button);
  }
  return el('section', { class: 'card wf-card', id: 'wf-' + stem }, [
    el('div', { class: 'wf-game' }, [el('div', { class: 'wf-name' }, title), el('div', { class: 'small muted' }, when), modelPill(game)]),
    el('div', { class: 'wf-words' }, [
      el('span', { class: 'spill spill-' + (game.status_kind || 'grey') }, game.unattached ? 'New video' : (game.progress_words || game.status_label || '')),
      el('div', { class: 'small' }, game.unattached ? 'This video is not on the schedule yet.' : now ? now.detail : '')]),
    el('div', { class: 'wf-side' }, [game.steps ? dotsOf(game) : null, action])]);
}

async function load() {
  stepTabs();
  byId('wf-step').textContent = 'Step ' + step;
  document.title = 'Step ' + step + ': ' + GAME_STEPS[step - 1] + ' · Hoops Tracker';
  const season = await pickedSeason(true);
  const reply = await api('/api/pipeline?season=' + encodeURIComponent(season));
  Sched.modelsOf(reply.games);
  const all = reply.games.filter(atStep);
  const games = all.filter(function (g) { return !(g.video && g.video.scheduled); });
  const later = all.length - games.length;
  byId('wf-line').textContent = GAME_STEPS[step - 1] + ' · ' + (games.length ? plural(games.length, 'game') + ' here' : 'no game waiting at this step') +
    (season === ALL_VIDEOS ? ' · All videos' : reply.summary.season.name ? ' · Season ' + seasonName(reply.summary.season.name) : '');
  const holder = byId('wf-cards');
  const cards = games.length ? games.map(card)
    : [el('div', { class: 'card hint wf-empty' }, ['No game is at this step. ', el('a', { href: 'games.html' }, 'See every game'), '.'])];
  if (later) cards.push(el('div', { class: 'wf-later small muted' }, [plural(later, 'game') + ' not played yet: each one joins this step when its video comes in. ',
                                                                       el('a', { href: 'games.html' }, 'See them on Games'), '.']));
  holder.replaceChildren.apply(holder, cards);
}

onSeasonPicked(function () { load().catch(function (problem) { toast(problem.message, 'bad'); }); });
load().catch(function (problem) { toast(problem.message, 'bad'); byId('wf-line').textContent = problem.message; });
