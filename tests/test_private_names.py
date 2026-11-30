"""The commit and push guard for real names (.githooks/private_names.py), and the status page staying out of git."""
import importlib.util
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

HOOK = Path(__file__).resolve().parent.parent / ".githooks" / "private_names.py"


def load_hook(root):
    spec = importlib.util.spec_from_file_location("private_names", HOOK)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.ROOT = root
    return module


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def test_names_come_from_the_local_files_and_match_any_spelling(tmp_path, monkeypatch):
    monkeypatch.delenv("HOOPS_BRANDING_DIR", raising=False)
    write(tmp_path / "data" / "_library" / "teams.json",
          {"teams": {"t1": {"name": "Maple Ridge Academy", "roster": {"4": "Sam Example"}}}, "home": {"place": "Exampleton, ZZ"}})
    write(tmp_path / "data" / "_library" / "seasons.json",
          {"seasons": {"s1": {"roster": {"name": "Sample Prep", "players": {"5": "Alex Test"}}, "schedule": []}}})
    write(tmp_path / "data" / "g1" / "game_info.json", {"opponent": "Pine Valley"})
    write(tmp_path / "data" / "_dashboard" / "branding" / "branding.json", {"school_name": "Sample Prep", "mascot": "Hawks"})
    (tmp_path / "clips").mkdir()
    (tmp_path / "clips" / "St-Example's-Day_2026-11-17.mp4").write_bytes(b"")
    hook = load_hook(tmp_path)
    wanted = hook.patterns(hook.collect())
    assert hook.hits('STEM = "Maple-Ridge-Academy_2026-11-17"', wanted) == ["Maple Ridge Academy"]
    assert hook.hits("vs pine_valley", wanted) == ["Pine Valley"]
    assert hook.hits("# the HAWKS of sample prep", wanted) == ["Hawks", "Sample Prep"]
    assert hook.hits("from Exampleton", wanted) == ["Exampleton"]
    assert hook.hits("players: Alex Test, Sam Example", wanted) == ["Alex Test", "Sam Example"]
    assert hook.hits("St Examples Day", wanted) == ["St-Example's-Day"]
    assert hook.hits("pineapple valleys, home team, Opponent A", wanted) == []


def test_without_local_files_nothing_is_blocked(tmp_path):
    hook = load_hook(tmp_path)
    assert hook.patterns(hook.collect()) == {}


def test_the_status_page_is_written_outside_git():
    import status_page
    # data/ is never tracked (.gitignore); other tests point config at scratch folders, so compare the last parts
    assert status_page.STATUS_PATH.parts[-3:] == ("data", "_training", "status.md")
