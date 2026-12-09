"""Refuses a commit or push that holds a real name: a school (ours or an opponent), our mascot or town, or a player.

The names are read from this laptop's own files, which never go to git (data/, clips/, roster.json, the branding
folder), so the list itself is never committed:
    data/_library/teams.json          every opponent's name and their players; our town ("home" place)
    data/_library/seasons.json        our team's name, our players, the opponents named on the schedules
    data/<game>/game_info.json        the opponent of each game
    data/_dashboard/branding/branding.json   our school's name and mascot (HOOPS_BRANDING_DIR if set)
    (data/ and clips/ are the project's own on Linux; on Windows they are the data root and videos folder
     that folders.json names, data-root/ by default: see folders())
    roster.json                       our players
    clips/**/<Opponent>_<YYYY-MM-DD>.mp4     the opponent in each video's name

A name matches whatever is between its words ("Pine Ridge", "Pine-Ridge_2026-02-20", "pine_ridge" all match), in any
case. Names shorter than MIN_LENGTH letters are not checked (too many false alarms).

    python3 .githooks/private_names.py --staged          the files staged for the next commit (pre-commit)
    python3 .githooks/private_names.py --push <sha>      everything new in <sha> that the remote does not have yet,
                                                         commit messages included (pre-push)
Exit code 1 and a list of the files when a name is found; 0 otherwise.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MIN_LENGTH = 4
# Words a name may be that are also ordinary words in the code; never checked on their own.
COMMON = {"home", "away", "team", "opponent", "school", "unknown", "none", "null", "test", "game", "player",
          "players", "name", "ball", "hoop", "court", "black", "white", "red", "blue", "green"}
STEM = re.compile(r"^(?P<opponent>[^_]+)_\d{4}-\d{2}-\d{2}$")


def read(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def texts(value):
    """Every string inside a JSON value."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from texts(item)
    elif isinstance(value, list):
        for item in value:
            yield from texts(item)


def folders():
    """(the data folder, the videos folder). data/ and clips/ in the project when they are there (the Linux copy
    links them); else what folders.json names, with data-root/ as the default (the Windows copy: config.data_folders).
    A Windows drive letter read from WSL is turned into its /mnt path, so either side finds the same names."""
    saved = read(ROOT / "folders.json")
    saved = saved if isinstance(saved, dict) else {}

    def here(text):
        text = str(text or "")
        if os.name != "nt" and re.match(r"^[A-Za-z]:[\\/]", text):
            return f"/mnt/{text[0].lower()}/" + text[3:].replace("\\", "/")
        return text

    data = ROOT / "data"
    if not data.is_dir():
        data = Path(here(saved.get("data_root")) or ROOT / "data-root") / "data"
    clips = Path(here(saved["videos"])) if saved.get("videos") else ROOT / "clips"
    return data, clips


def collect():
    """The names to look for, as they were typed."""
    found = set()
    data, clips = folders()
    teams = read(data / "_library" / "teams.json")
    for team in (teams.get("teams") or {}).values() if isinstance(teams, dict) else []:
        if isinstance(team, dict):
            found.update(texts(team.get("name")))
            found.update(texts(team.get("roster")))
    home = (teams.get("home") or {}) if isinstance(teams, dict) else {}
    if isinstance(home, dict) and isinstance(home.get("place"), str):
        found.add(home["place"].split(",")[0])                 # our town, without the state
    seasons = read(data / "_library" / "seasons.json")
    for season in (seasons.get("seasons") or {}).values() if isinstance(seasons, dict) else []:
        if not isinstance(season, dict):
            continue
        roster = season.get("roster") or {}
        if isinstance(roster, dict):
            found.update(texts(roster.get("name")))
            found.update(texts(roster.get("players")))
        for fixture in season.get("schedule") or []:
            if isinstance(fixture, dict):
                found.update(texts(fixture.get("opponent")))
    if data.is_dir():
        for info in data.glob("*/game_info.json"):
            found.update(texts(read(info).get("opponent")))
    branding = Path(os.environ.get("HOOPS_BRANDING_DIR") or data / "_dashboard" / "branding") / "branding.json"
    said = read(branding)
    if isinstance(said, dict):
        found.update(texts(said.get("school_name")))
        found.update(texts(said.get("mascot")))
    roster = read(ROOT / "roster.json")
    found.update(texts(roster))
    if clips.is_dir():
        for video in clips.rglob("*.mp4"):
            match = STEM.match(video.stem)
            if match:
                found.add(match.group("opponent"))
    return found


def words(text):
    """Lower case, every run of anything that is not a letter or digit made one space."""
    return " " + re.sub(r"[^a-z0-9]+", " ", text.lower()).strip() + " "


def patterns(names):
    """{the name's words: the name as typed} for every name worth checking (with and without its apostrophes)."""
    wanted = {}
    for name in names:
        for variant in (name, name.replace("'", "").replace("’", "")):
            key = words(variant).strip()
            if len(key.replace(" ", "")) < MIN_LENGTH or key in COMMON or key.isdigit():
                continue
            wanted[key] = name
    return wanted


def hits(text, wanted):
    flat = words(text)
    return sorted({name for key, name in wanted.items() if f" {key} " in flat})


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, check=True).stdout


def staged():
    """[(file, text)] of the files staged for the next commit."""
    names = git("-c", "core.quotePath=false", "diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z").split(b"\0")
    for name in filter(None, names):
        path = name.decode("utf-8", "replace")
        yield path, git("show", f":{path}").decode("utf-8", "replace")


def pushed(sha):
    """[(what, text)] of every file version and commit message in sha that no remote branch has yet."""
    objects = git("rev-list", "--objects", sha, "--not", "--remotes").decode("utf-8", "replace").splitlines()
    for line in objects:
        object_id, _, path = line.partition(" ")
        kind = git("cat-file", "-t", object_id).strip()
        if kind == b"blob":
            yield path, git("cat-file", "-p", object_id).decode("utf-8", "replace")
        elif kind == b"commit":
            yield f"commit message {object_id[:10]}", git("log", "-1", "--format=%B", object_id).decode("utf-8", "replace")


def main():
    wanted = patterns(collect())
    if not wanted:
        print("(name check: no local team, school or player names found to check against)", file=sys.stderr)
        return 0
    if sys.argv[1:2] == ["--staged"]:
        items = staged()
    elif sys.argv[1:2] == ["--push"] and len(sys.argv) == 3:
        items = pushed(sys.argv[2])
    else:
        sys.exit("say --staged or --push <sha>")
    blocked = [(what, found) for what, text in items for found in [hits(text, wanted)] if found]
    if not blocked:
        return 0
    print("BLOCKED: real names (schools, mascot, town or players) must not go to GitHub. Found in:")
    for what, found in blocked:
        print(f"    {what}: {', '.join(found)}")
    print("Replace them with made-up names (\"Opponent A\", \"Player 5\") and try again.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
