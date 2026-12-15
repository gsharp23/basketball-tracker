"""Which games the next detector version is built from: Model Training's "Your games in the next build" and the
Training Film screen. No web code in here.

Two kinds of video teach the detector:
    SCS games       the coach's own games, from the Game Library (web/improve.html, improve_games.js)
    random games    videos that are not the coach's games, kept for training only (web/random.html): every video in the
                    clips folder's "Training Videos" folder, and any video the coach adds on the Training Film screen

The coach's choices are kept in one small file, data/_training/plan.json (never in git):
    {"left_out": ["<game>", ...],        games ticked off: the next build leaves their pictures out
     "mix": "both" | "scs" | "other",    Training mix on the Model Training screen: SCS games only, random games only, both
     "scs_share": 70,                    the slider's share of SCS pictures, in percent (kept; see below)
     "random": [{"stem", "name", "level": "Varsity" | "MS" | "Other", "notes", "added"}]}
                                         the random games added on the Training Film screen
A game is listed by what it LEAVES OUT, so a new game is used by the next build without anyone ticking it.

The game kept for testing is not kept here: it is project.json's "test_game", the same one the Dataset screen sets
(training_data.set_test_game). Its pictures are never trained on and the test set is never changed by this file:
keep_for_build always keeps the locked test pictures, so the scores of every version can still be compared.

The build (training_versions.plan_version and build_version) asks keep_for_build which checked pictures to use.
With no plan.json, or nothing left out and the mix at "both", it changes nothing. The SCS share is saved for the
slider only: the build uses every picture of the chosen games and does not thin either kind out to hit the share.
"""
from datetime import datetime
from pathlib import Path

import config
import training_versions as tv

RANDOM_FOLDER = "Training Videos"        # the clips folder's own folder of videos that are not the coach's games
MIXES = ("both", "scs", "other")
LEVELS = ("Varsity", "MS", "Other")
DEFAULT_SHARE = 70
MAX_NAME = 80
MAX_NOTES = 400


class Problem(ValueError):
    """Something the coach can put right; the text says what."""


def plan_path():
    return tv.training_dir() / "plan.json"


def clean_random(saved):
    """One random game as saved, every key present, or None when it has no game."""
    if not isinstance(saved, dict) or not isinstance(saved.get("stem"), str) or not saved["stem"].strip():
        return None
    level = saved.get("level") if saved.get("level") in LEVELS else "Other"
    return {"stem": saved["stem"].strip(), "name": str(saved.get("name") or saved["stem"]).strip()[:MAX_NAME],
            "level": level, "notes": str(saved.get("notes") or "").strip()[:MAX_NOTES],
            "added": str(saved.get("added") or "")}


def load_plan():
    """plan.json with every key present and of the right kind (the defaults when the file is missing or damaged)."""
    saved = tv.read_json(plan_path(), {})
    saved = saved if isinstance(saved, dict) else {}
    left_out = saved.get("left_out") if isinstance(saved.get("left_out"), list) else []
    mix = saved.get("mix") if saved.get("mix") in MIXES else "both"
    share = saved.get("scs_share")
    share = int(share) if isinstance(share, (int, float)) and 0 <= share <= 100 else DEFAULT_SHARE
    randoms = [row for row in map(clean_random, saved.get("random") or []) if row] if isinstance(saved.get("random"), list) else []
    return {"left_out": sorted({str(stem) for stem in left_out if isinstance(stem, str) and stem}), "mix": mix,
            "scs_share": share, "random": randoms}


def save_plan(changes):
    """Change plan.json (only the keys given) and return the whole plan. A wrong value is a Problem."""
    plan = load_plan()
    if "left_out" in changes:
        if not isinstance(changes["left_out"], list) or not all(isinstance(stem, str) for stem in changes["left_out"]):
            raise Problem("left_out must be a list of game names.")
        plan["left_out"] = sorted({stem for stem in changes["left_out"] if stem})
    if "mix" in changes:
        if changes["mix"] not in MIXES:
            raise Problem("The training mix is SCS only, Other only or Both.")
        plan["mix"] = changes["mix"]
    if "scs_share" in changes:
        share = changes["scs_share"]
        if isinstance(share, bool) or not isinstance(share, (int, float)) or not 0 <= share <= 100:
            raise Problem("The SCS share is a percentage, 0 to 100.")
        plan["scs_share"] = int(round(share))
    if "random" in changes:
        if not isinstance(changes["random"], list):
            raise Problem("random must be a list.")
        plan["random"] = [row for row in map(clean_random, changes["random"]) if row]
    folder = tv.training_dir()
    folder.mkdir(parents=True, exist_ok=True)
    config.save_json(plan_path(), plan, indent=2)
    return load_plan()


def add_random(stem, name="", level="Other", notes="", video=""):
    """Add a random game (or change the one with that stem) and return its row. `video` is only checked for the folder."""
    stem = str(stem or "").strip()
    if not stem:
        raise Problem("Pick a video.")
    if level not in LEVELS:
        raise Problem("Level: Varsity, MS or Other.")
    plan = load_plan()
    row = clean_random({"stem": stem, "name": str(name or "").strip() or stem, "level": level, "notes": notes,
                        "added": datetime.now().isoformat(timespec="seconds")})
    others = [old for old in plan["random"] if old["stem"] != stem]
    save_plan({"random": others + [row]})
    return row


def remove_random(stem):
    """Take a game off the random list (its pictures are kept). True when it was on it."""
    plan = load_plan()
    kept = [row for row in plan["random"] if row["stem"] != stem]
    if len(kept) == len(plan["random"]):
        return False
    save_plan({"random": kept})
    return True


# ---------------------------------------------------------------- which kind a game is

def in_random_folder(video):
    """True for "clips/Training Videos/clip.mp4" (any case)."""
    parts = Path(str(video or "")).parts
    return len(parts) >= 3 and parts[-2].lower() == RANDOM_FOLDER.lower()


def kind_of(stem, video, plan):
    """"random" for a video in the Training Videos folder or added on the Training Film screen, else "scs"."""
    if in_random_folder(video) or any(row["stem"] == stem for row in plan["random"]):
        return "random"
    return "scs"


def video_kinds(plan):
    """{stem: "scs" | "random"} for every video in the clips folder. Reads the clips folder (a slow drive)."""
    import dash_common
    return {path.stem: kind_of(path.stem, dash_common.clip_name(path), plan) for path in dash_common.video_files()}


def leaves_anything_out(plan):
    return bool(plan["left_out"]) or plan["mix"] != "both"


def used_for_training(stem, kind, plan):
    """True when the next build trains on this game's pictures (the test game aside: see keep_for_build)."""
    if stem in plan["left_out"]:
        return False
    if plan["mix"] == "scs" and kind == "random":
        return False
    if plan["mix"] == "other" and kind == "scs":
        return False
    return True


def keep_for_build(entries, test_ids=(), test_game=None, plan=None, kinds=None):
    """The checked pictures a build may use, as the coach chose them: the games left out and the training mix are
    taken away. The locked test pictures (test_ids: their "<game>/<frame>" ids) and the game kept for testing always
    stay, so the test set and the scores of every version stay the same. Nothing is read when nothing is left out."""
    plan = plan if plan is not None else load_plan()
    if not leaves_anything_out(plan):
        return list(entries)
    test_ids = set(test_ids or ())
    if kinds is None:
        kinds = video_kinds(plan) if plan["mix"] != "both" else {}
    kept = []
    for entry in entries:
        game = entry["game"]
        kind = kinds.get(game) or kind_of(game, "", plan)
        if tv.picture_id(entry) in test_ids or (test_game and game == test_game) or used_for_training(game, kind, plan):
            kept.append(entry)
    return kept


# ---------------------------------------------------------------- the rows of the two screens

def picture_counts(labels):
    """{game: {"pictures", "checked", "unchecked", "skipped", "boxes" (on the checked pictures)}} from labels.json."""
    return {row["game"]: dict(row, pictures=row["checked"] + row["unchecked"] + row["skipped"])
            for row in tv.games_of(list(labels["frames"].values()))}


def versions_with(versions):
    """{game: ["v6", "v8"]}: which built versions hold a game's pictures (version.json's "games")."""
    found = {}
    for info in sorted(versions, key=lambda row: row["number"]):
        for game in info.get("games") or []:
            found.setdefault(game, []).append(f"v{info['number']}")
    return found


def scs_status(stem, counts, used_in, test_game, plan):
    """The Status column of SCS Training (also the reason a box cannot be ticked)."""
    if stem == test_game:
        return "Held out for testing"
    if not counts["pictures"]:
        return "No pictures"
    if counts["unchecked"]:
        return "Needs confirming"
    if not used_for_training(stem, "scs", plan):
        return "Left out"
    return "In training" if used_in else "New"


def random_status(stem, counts, plan):
    """The Status column of Training Film."""
    if not counts["pictures"]:
        return "Take pictures"
    if not used_for_training(stem, "random", plan):
        return "Left out"
    if counts["unchecked"]:
        return "Needs confirming"
    return "In training"


EMPTY = {"pictures": 0, "checked": 0, "unchecked": 0, "skipped": 0, "boxes": 0}


def rows_for(games, labels, versions, test_game, plan):
    """The two tables: (scs rows, random rows).

    games: [{"stem", "video", "title", "date", "season", "season_name", "skip"}] for every video in the clips folder
    ("skip": a test clip or a second copy of a game, which the Game Library does not count either). Random games
    added on the Training Film screen whose video is gone are still listed, from the plan."""
    counts = picture_counts(labels)
    used = versions_with(versions)
    by_stem = {row["stem"]: row for row in plan["random"]}
    scs, randoms, seen = [], [], set()
    for game in games:
        stem = game["stem"]
        seen.add(stem)
        mine = counts.get(stem, EMPTY)
        kind = kind_of(stem, game["video"], plan)
        if kind == "scs" and game.get("skip") and not mine["pictures"]:
            continue
        row = {"stem": stem, "video": game["video"], "pictures": mine["pictures"], "confirmed": mine["checked"],
               "unchecked": mine["unchecked"], "boxes": mine["boxes"], "used_in": used.get(stem, []),
               "selected": stem not in plan["left_out"]}
        if kind == "scs":
            row.update(title=game["title"], date=game["date"], season=game["season"], season_name=game["season_name"],
                       test_game=stem == test_game, status=scs_status(stem, mine, row["used_in"], test_game, plan))
            scs.append(row)
        else:
            added = by_stem.get(stem)
            row.update(name=added["name"] if added else stem, level=added["level"] if added else "",
                       notes=added["notes"] if added else "",
                       source="Added here" if added else RANDOM_FOLDER + " folder",
                       date=(added["added"] or "")[:10] if added else game["date"],
                       status=random_status(stem, mine, plan), missing=False)
            randoms.append(row)
    for stem, added in by_stem.items():
        if stem in seen:
            continue
        mine = counts.get(stem, EMPTY)
        randoms.append({"stem": stem, "video": "", "name": added["name"], "level": added["level"], "notes": added["notes"],
                        "source": "Added here", "date": (added["added"] or "")[:10], "pictures": mine["pictures"],
                        "confirmed": mine["checked"], "unchecked": mine["unchecked"], "boxes": mine["boxes"],
                        "used_in": used.get(stem, []), "selected": stem not in plan["left_out"],
                        "status": random_status(stem, mine, plan), "missing": True})
    scs.sort(key=lambda row: (not row["date"], row["date"] or "", row["stem"]))
    randoms.sort(key=lambda row: (not row["date"], row["date"] or "", row["stem"]))
    return scs, randoms


def summary(scs, randoms, plan):
    """The header lines of the two screens and the fourth line of Model Training's header."""
    training = sum(1 for row in scs if row["status"] in ("In training", "New"))
    held = sum(1 for row in scs if row["test_game"])
    chosen = [row for row in scs + randoms if row["selected"] and not row.get("test_game") and row["pictures"]
              and used_for_training(row["stem"], "random" if "level" in row else "scs", plan)]
    return {"scs_games": len(scs), "random_games": len(randoms),
            "scs_pictures": sum(row["pictures"] for row in scs), "random_pictures": sum(row["pictures"] for row in randoms),
            "scs_training": training, "held_out": held,
            "selected_games": len(chosen), "selected_pictures": sum(row["pictures"] for row in chosen),
            "games_words": f"{len(scs)} SCS game{'s' if len(scs) != 1 else ''} · {len(randoms)} Training Film video{'s' if len(randoms) != 1 else ''}"}
