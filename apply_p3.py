from pathlib import Path


def edit(path, old, new, count=1):
    p = Path(path); t = p.read_text(encoding="utf-8")
    if new in t:
        print("already", path); return
    assert t.count(old) == count, (path, old[:70], t.count(old))
    p.write_text(t.replace(old, new), encoding="utf-8"); print("edited", path)


# tag.js: deep links from Camera (seek to t, open the shot's editor, back to Camera after saving). No layout change.
edit("web/tag.js", "  video.src = state.setup.watch.url;\n  showMode();\n", """  video.src = state.setup.watch.url;
  // Opened from Camera (camera.html: Fix, + Made, + Miss): start at that moment, open that shot's editor, and go
  // back to Camera once the shot is saved. The screen itself stays as it is: full size, nothing added to it.
  const wantT = parseFloat(urlParam('t'));
  const wantShot = Number(urlParam('shot')) || null;
  if (wantShot) state.openShot = wantShot;
  if (urlParam('from') === 'camera') {
    state.returnTo = withParams('camera.html', { game: state.game.name, shot: wantShot ? String(wantShot) : null });
    byId('back-link').href = state.returnTo;
    byId('back-link').textContent = '← Back to Camera';
  }
  if (!isNaN(wantT)) video.addEventListener('loadedmetadata', function () { seekTo(wantT); }, { once: true });
  showMode();
""")
edit("web/tag.js", "  await loadShots();\n  video.play().catch(function () {});           // on to the next shot",
     "  await loadShots();\n  if (state.returnTo) { location.href = withParams('camera.html', { game: state.game.name, shot: String(shot.id) }); return; }\n  video.play().catch(function () {});           // on to the next shot")

# step 5 goes to Camera; the schedule's Review button too
edit("src/pipeline.py", '"reviewed": f"tag.html?game={stem}"', '"reviewed": f"camera.html?game={stem}"')
edit("web/sched.js", "el('a', { class: 'btn btn-outline btn-sm', href: 'tag.html?game=' + encodeURIComponent(game.stem) }, 'Review')",
     "el('a', { class: 'btn btn-outline btn-sm', href: 'camera.html?game=' + encodeURIComponent(game.stem) }, 'Review')")
edit("web/app.js", "seasons: 'stats', season: 'stats',", "camera: 'games', seasons: 'stats', season: 'stats',")
edit("src/dashboard.py", '"api_pipeline", "api_detections"]', '"api_pipeline", "api_detections", "api_review"]')
