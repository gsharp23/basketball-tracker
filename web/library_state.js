/* The Game Library's words for each game, worked out from its row of GET /api/pipeline (pipeline.home()).
   No page code here, so the tests can run it with node: games.js draws the page from these.

   The six places a game can be (the chips, in this order after "All games"):
     review      Ready for review  the coach has to act: mark the court, check the detections or review the shots
     processing  Processing        the video is downloading or Colab is working on it
     notdl       Not downloaded    the game was played but its video is not in yet
     done        Done              all six steps done, the stats are final
     drive       On Drive          archived: its video and heavy results are in the Hoops Tracker folder on Google
                                   Drive (archive.py); the stats still count. The Game page has Bring back
     upcoming    Upcoming          on the schedule, not played yet */

const LIBRARY_CHIPS = [['all', 'All games'], ['review', 'Ready for review'], ['processing', 'Processing'],
                       ['notdl', 'Not downloaded'], ['done', 'Done'], ['drive', 'On Drive'], ['upcoming', 'Upcoming']];

// The steps where the game waits on the coach.
const COACH_STEPS = ['court', 'detections', 'reviewed'];

function libraryState(game) {
  if (game.archived) return 'drive';
  if (game.done) return 'done';
  const video = game.video || {};
  const step = (game.steps || [])[game.current - 1] || {};
  if (game.current === 1 || step.key === 'downloads') {
    if (video.scheduled) return 'upcoming';
    if (video.active || video.state === 'downloading' || video.state === 'queued') return 'processing';
    return 'notdl';
  }
  if (COACH_STEPS.indexOf(step.key) >= 0) return 'review';
  return 'processing';
}

// How far a processing game is, 0 to 100, or null when nobody said: the download's percent, or the "57%" Colab
// writes into the step's words while it works. Nothing is guessed.
function libraryPercent(game) {
  const video = game.video || {};
  if (game.current === 1 && (video.active || video.state === 'downloading') && video.percent !== null && video.percent !== undefined) {
    return Math.max(0, Math.min(100, Math.round(Number(video.percent) || 0)));
  }
  const step = (game.steps || [])[game.current - 1] || {};
  const match = /(\d{1,3})\s*%/.exec(String(step.detail || '') + ' ' + String(game.progress_words || ''));
  return match ? Math.min(100, Number(match[1])) : null;
}

// The grey words after the status: "Stats final", "Review now", "62%", "No video yet".
function libraryNote(game, state) {
  const video = game.video || {};
  const step = (game.steps || [])[game.current - 1] || {};
  if (state === 'done') return 'Stats final';
  if (state === 'drive') return game.done ? 'Stats final · files on Drive' : 'Files on Drive';
  if (state === 'review') return step.key === 'court' ? 'Mark the court' : 'Review now';
  if (state === 'processing') {
    const percent = libraryPercent(game);
    if (percent !== null) return percent + '%';
    return game.current === 1 ? 'Downloading' : (game.progress_words || step.label || '');
  }
  if (state === 'notdl') return video.state === 'failed' ? 'Download failed' : video.state === 'done' ? 'Video in' : 'No video yet';
  return '';
}

// Where clicking the game goes: a finished game opens on its stats; one waiting on the coach opens on that step
// (the #court / #detections part of its next link); anything else opens the game.
function libraryHref(game, state) {
  const stem = game.stem || game.pending_stem || '';
  if (state === 'done' && game.stem) return 'stats.html?game=' + encodeURIComponent(game.stem);
  if (state === 'drive') return 'game.html?game=' + encodeURIComponent(stem);      // the Game page has Bring back
  const next = (game.next && game.next.url) || '';
  const hash = state === 'review' && next.indexOf('game.html') === 0 && next.indexOf('#') > 0 ? next.slice(next.indexOf('#')) : '';
  return 'game.html?game=' + encodeURIComponent(stem) + hash;
}

// Where the game's files are (the "Where" column of the table): "Drive" for an archived game, "Laptop" for one
// with a video here, "—" for a scheduled game that has no video anywhere yet.
function libraryWhere(game) { return game.archived ? 'Drive' : game.stem ? 'Laptop' : '—'; }

// "5–2" from the typed results ("5–2–1" with ties), the same words as library.record_of; '' with no result yet.
function libraryRecord(games) {
  let wins = 0, losses = 0, ties = 0;
  games.forEach(function (game) {
    if (game.result === 'W') wins += 1;
    else if (game.result === 'L') losses += 1;
    else if (game.result === 'T') ties += 1;
  });
  if (!wins && !losses && !ties) return '';
  return wins + '–' + losses + (ties ? '–' + ties : '');
}

// "2026-27" -> "2026–27 Season"; a season with another kind of name keeps it as it is.
function librarySeasonLabel(name) {
  const text = String(name || '').trim();
  if (/^\d{4}\s*[-–]\s*\d{2,4}$/.test(text)) return text.replace(/\s*[-–]\s*/, '–') + ' Season';
  return text || 'Season';
}

// The games in season groups, newest season first (the order of the seasons list, which is newest first), games
// with no season last. Inside a season the games go in date order, earliest first, the time breaking a tie,
// undated games last. seasons: [{id, name}] from the same answer.
function libraryGroups(games, seasons) {
  const order = (seasons || []).map(function (season) { return season.id; });
  const groups = {};
  games.forEach(function (game) {
    const id = game.season_id && game.season_id !== 'unassigned' ? game.season_id : 'unassigned';
    if (!groups[id]) groups[id] = { id: id, name: id === 'unassigned' ? '' : (game.season_name || id), games: [] };
    groups[id].games.push(game);
  });
  const rank = function (id) {
    if (id === 'unassigned') return 1e6;
    const at = order.indexOf(id);
    return at >= 0 ? at : 1e5;
  };
  return Object.keys(groups).sort(function (a, b) { return rank(a) - rank(b) || (a < b ? 1 : a > b ? -1 : 0); }).map(function (id) {
    const group = groups[id];
    group.games.sort(function (a, b) {
      if (!a.date !== !b.date) return a.date ? -1 : 1;
      return (a.date || '').localeCompare(b.date || '') || (a.time || '').localeCompare(b.time || '');
    });
    const record = libraryRecord(group.games);
    const known = (seasons || []).find(function (season) { return season.id === id; });
    group.label = id === 'unassigned' ? 'Not in a season' : librarySeasonLabel(known ? known.name : group.name);
    group.sub = group.games.length + (group.games.length === 1 ? ' game' : ' games') + (record ? ' · ' + record : '');
    return group;
  });
}

// How many games are in each chip.
function libraryCounts(games) {
  const counts = { all: games.length, review: 0, processing: 0, notdl: 0, done: 0, drive: 0, upcoming: 0 };
  games.forEach(function (game) { counts[libraryState(game)] += 1; });
  return counts;
}

if (typeof module !== 'undefined') {
  module.exports = { LIBRARY_CHIPS, libraryState, libraryPercent, libraryNote, libraryHref, libraryRecord, librarySeasonLabel,
                     libraryGroups, libraryCounts, libraryWhere };
}
