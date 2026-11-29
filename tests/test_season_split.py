"""Seasons kept apart (the season-separation build): Home, Games and Stats show one season at a time, the season totals
never blend two seasons, a second copy of a game is hidden (never deleted), and the Dataset screen knows each game's
season (since Item 3 a version is built from one season, see test_training_seasons). Everything happens in a temp folder (the pretend laptop of test_colab_gate).
Run:  /home/gshar/venvs/hoops-tracker/bin/python -m pytest -q tests
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from test_colab_gate import STEM, scratch   # noqa: E402,F401

import api_models      # noqa: E402
import api_stats       # noqa: E402
import config          # noqa: E402
import dash_api        # noqa: E402
import downloader      # noqa: E402
import library         # noqa: E402
import pipeline        # noqa: E402

OLD, COPY = "old_game", "old_game_copy"
WEB = Path(__file__).resolve().parent.parent / "web"


@pytest.fixture
def seasons(scratch, monkeypatch):
    """Two seasons: the current one with STEM (a 40-30 win), an old one with OLD (a 20-25 loss); COPY has no info."""
    monkeypatch.setattr(downloader, "_jobs", {})
    for stem in (OLD, COPY):
        (config.CLIPS_DIR / f"{stem}.mp4").write_bytes(b"not really a video")
    new_id = library.current_season_id()
    old_id, _ = library.create_season("2019-20", start="2019-08-01")
    library.save_game_info(STEM, {"season_id": new_id, "opponent": "Opponent C", "date": "2026-11-17", "score_us": 40, "score_them": 30})
    library.save_game_info(OLD, {"season_id": old_id, "opponent": "Hill Top", "date": "2020-01-10", "score_us": 20, "score_them": 25})
    return new_id, old_id


def stems(games):
    return [game["stem"] or game["pending_stem"] for game in games]


def test_home_and_games_show_one_season_at_a_time(seasons):
    new_id, old_id = seasons
    reply = pipeline.home(new_id)
    assert reply["season"] == new_id and stems(reply["games"]) == [STEM]
    assert reply["summary"]["season"]["id"] == new_id and reply["summary"]["season"]["record"] == "1–0"
    old = pipeline.home(old_id)
    assert stems(old["games"]) == [OLD] and old["summary"]["season"]["record"] == "0–1"
    assert old["summary"]["season"]["name"] == "2019-20"
    # Every game for no season (the old answer), the video with no season too.
    everything = pipeline.home()
    assert everything["season"] == "all" and set(stems(everything["games"])) == {STEM, OLD, COPY}
    assert everything["games_total"] == reply["games_total"] == 3
    assert stems(pipeline.home(library.UNASSIGNED)["games"]) == [COPY]
    # The pickers' list: every season, newest first, the current one marked.
    listed = reply["seasons"]
    assert [row["id"] for row in listed] == [new_id, old_id] and listed[0]["current"] and not listed[1]["current"]
    # The strip and Next up stay on the game that needs the coach most, whatever season is shown.
    assert old["current"] == reply["current"]


def test_a_season_that_is_gone_shows_the_current_one(seasons):
    new_id, _ = seasons
    assert pipeline.home("no-such-season")["season"] == new_id
    assert pipeline.pick_season("all") == "all" and pipeline.pick_season(None) == "all"


def test_the_sidebar_line_follows_the_chosen_season(seasons):
    new_id, old_id = seasons
    assert pipeline.side(old_id) == {"season": "2019-20", "season_id": old_id, "record": "0–1"}
    side = pipeline.side()
    assert side["season_id"] == new_id and side["record"] == "1–0"


def test_a_copy_of_a_game_is_hidden_and_kept(seasons):
    _, old_id = seasons
    saved = library.save_game_info(COPY, {"duplicate_of": OLD})
    assert saved["duplicate_of"] == OLD
    reply = pipeline.home()
    assert COPY not in stems(reply["games"])
    assert reply["duplicates"] == [{"stem": COPY, "video": f"clips/{COPY}.mp4", "duplicate_of": OLD}]
    assert not any(item["stem"] == COPY for item in reply["new_videos"])
    assert library.games_in(season_id=library.UNASSIGNED) == []
    assert [game["name"] for game in library.games_in(season_id=library.UNASSIGNED, include_duplicates=True)] == [COPY]
    assert COPY not in downloader.unclaimed_videos()                 # never linked to a fixture by the watcher
    assert dash_api.seasons_reply()["unassigned"] == 0
    assert COPY not in [game["stem"] for game in api_stats.games()["games"]]
    assert (config.CLIPS_DIR / f"{COPY}.mp4").is_file()              # the video is never deleted
    # Undo: it is a game again.
    library.save_game_info(COPY, {"duplicate_of": None})
    assert COPY in stems(pipeline.home()["games"])


def test_a_copy_must_point_at_a_real_other_game(seasons):
    with pytest.raises(library.Problem):
        library.save_game_info(COPY, {"duplicate_of": COPY})
    with pytest.raises(library.Problem):
        library.save_game_info(COPY, {"duplicate_of": "not_a_video"})
    library.save_game_info(COPY, {"duplicate_of": OLD})
    with pytest.raises(library.Problem):
        library.save_game_info(STEM, {"duplicate_of": COPY})       # a copy of a copy


def test_stats_games_carry_their_season_and_filter(seasons):
    new_id, old_id = seasons
    every = {game["stem"]: game["season_id"] for game in api_stats.games()["games"]}
    assert every == {STEM: new_id, OLD: old_id, COPY: library.UNASSIGNED}
    assert [game["stem"] for game in api_stats.games(season=old_id)["games"]] == [OLD]
    assert [game["stem"] for game in api_stats.games(season=new_id)["games"]] == [STEM]


def test_season_totals_never_blend_two_seasons(seasons):
    new_id, old_id = seasons
    old = api_stats.season_totals(old_id)
    new = api_stats.season_totals(new_id)
    assert old["season"]["id"] == old_id and old["season"]["name"] == "2019-20"
    assert [game["stem"] for game in old["games"]] == [OLD] and old["games_count"] == 1 and old["record"]["text"] == "0–1"
    assert [game["stem"] for game in new["games"]] == [STEM] and new["record"]["text"] == "1–0"
    assert old["points_per_game"] == 20 and new["points_per_game"] == 40
    with pytest.raises(Exception):
        api_stats.season_totals("no-such-season")


def test_the_dataset_screen_knows_each_games_season(seasons):
    new_id, old_id = seasons
    assert api_models.game_season(STEM) == new_id and api_models.game_season(OLD) == old_id
    assert api_models.game_season(COPY) == library.UNASSIGNED
    reply = api_models.dataset_reply()
    assert [row["id"] for row in reply["seasons"]] == [new_id, old_id]
    assert all("season_id" in row and "season_name" in row for row in reply["games"])
    assert all("seasons" in row for row in reply["versions"])


def test_the_pages_ask_for_the_chosen_season_and_the_tag_screen_is_left_alone():
    app = (WEB / "app.js").read_text(encoding="utf-8")
    assert "function pickSeason(" in app and "function seasonSelect(" in app and "side-season-pick" in app
    for page in ("home.js", "games.js"):
        assert "/api/pipeline?season=" in (WEB / page).read_text(encoding="utf-8")
    stats = (WEB / "stats.js").read_text(encoding="utf-8")
    assert "/api/stats/season/" in stats and "Season totals" in stats
    assert "ds-season" in (WEB / "dataset.js").read_text(encoding="utf-8")
    # The Tag screen keeps its own full-width top bar: no sidebar, no season picker.
    tag = (WEB / "tag.html").read_text(encoding="utf-8")
    assert "season-pick" not in tag and "side-bar" not in tag
    assert "KEEP_TOP_BAR = /(^|\\/)tag\\.html$/" in app
