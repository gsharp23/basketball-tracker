/* Model Training > Learn from your marks (src/tag_learning.py): GET /api/training/tags shows the last run,
   POST /api/training/tags/learn runs it again. What it says: how many marks became labels, how the ball track's shot
   finder did against your marked shots before and after the learned confidence cut-off, game by game. */
(function () {
  function pct(value) { return value === null || value === undefined ? '—' : Math.round(value * 100) + '%'; }
  function line(row) {
    if (!row) return '—';
    return row.found + ' found · ' + row.missed + ' missed · ' + row.extra + ' wrong · recall ' + pct(row.recall) + ' · precision ' + pct(row.precision);
  }

  function draw(result) {
    const holder = document.getElementById('tags-result');
    if (!result) {
      holder.replaceChildren(el('span', { class: 'mt-hint' }, 'Not run yet. Mark a game or two on Game Footage, then press Learn from marks.'));
      return;
    }
    const kinds = Object.keys(result.kinds || {}).filter(function (kind) { return result.kinds[kind]; })
      .map(function (kind) { return plural(result.kinds[kind], kind); }).join(' · ');
    const cut = result.min_confidence;
    const made = result.after && result.after.made_called ? Math.round(100 * result.after.made_agree / result.after.made_called) + '% of made/missed calls agree with you' : '';
    const rows = (result.games || []).map(function (game) {
      return el('tr', {}, [el('td', {}, el('a', { href: withParams('footage.html', { game: game.stem }) }, game.stem)),
        el('td', {}, game.source === 'footage' ? 'Game Footage' : 'Tags'), el('td', {}, String(game.marks)),
        el('td', {}, game.proposals ? line(game.before) : 'Not through Colab yet'),
        el('td', {}, game.proposals && cut !== null ? line(game.after) : '—')]);
    });
    holder.replaceChildren.apply(holder, [
      el('div', { class: 'mt-hint', style: 'display: block; margin-bottom: 10px' }, [
        el('b', {}, plural(result.labels, 'label') + ' saved'), kinds ? ' (' + kinds + ')' : '', ' · learned ' + result.learned + '. ',
        result.marked_shots ? 'Shot finder on your ' + plural(result.marked_shots, 'marked shot') + ': ' + line(result.before) + '. ' : 'No marked shot has Colab\'s shot proposals to compare with yet. ',
        cut !== null ? 'Learned: hide proposals under ' + Math.round(cut * 100) + '% sure → ' + line(result.after) + '. ' :
          (result.enough ? 'Every proposal is worth showing: nothing to hide. ' : 'Needs ' + result.min_shots + ' marked shots before the cut-off is used. '),
        made]),
      rows.length ? el('table', { class: 'mt-table' }, [
        el('thead', {}, el('tr', {}, ['Game', 'Marked on', 'Marks', 'Shot finder now', 'With the learned cut-off'].map(function (h) { return el('th', {}, h); }))),
        el('tbody', {}, rows)]) : null].filter(Boolean));
  }

  if (STATIC) { document.getElementById('tags-card').hidden = true; return; }
  api('/api/training/tags').then(function (reply) { draw(reply.result); }).catch(function (problem) {
    document.getElementById('tags-result').replaceChildren(el('span', { class: 'mt-hint' }, problem.message));
  });
  document.getElementById('tags-learn').addEventListener('click', async function () {
    const button = this;
    button.disabled = true;
    const reply = await tryToast(function () { return postJSON('/api/training/tags/learn', {}); });
    button.disabled = false;
    if (!reply) return;
    draw(reply.result);
    toast('Learned from ' + plural(reply.result.labels, 'mark') + '.', 'good');
  });
})();
