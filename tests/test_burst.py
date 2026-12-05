import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import weekly  # noqa: E402


def _setup(tmp_path, keeps: dict[str, int], burst: dict):
    tri = tmp_path / "Instagram Brain" / "Triage"
    tri.mkdir(parents=True)
    for name, n in keeps.items():
        rows = "".join(f"| keep | [{name}{i}](x) | a | b |\n" for i in range(n))
        (tri / f"{name}.md").write_text(rows, encoding="utf-8")
    cfg = {"python": "py", "handle": "me", "vault": str(tmp_path), "map": "m", "ig_py": "ig",
           "collections": list(keeps), "burst": burst}
    state: dict[str, list[str]] = {}
    calls: list[tuple[str, int]] = []
    sleeps: list[float] = []

    def runner(cmd):
        if cmd[2] == "analyse":
            calls.append(("analyse", 0))
            return 0
        name = cmd[cmd.index("--collection") + 1]
        limit = int(cmd[cmd.index("--limit") + 1])
        calls.append((name, limit))
        got = state.setdefault(name, [])
        got.extend(f"{name}{i}" for i in range(len(got), min(keeps[name], len(got) + limit)))
        return 0

    return cfg, state, calls, sleeps, runner


def test_bursts_until_the_daily_cap_with_a_break_between_bursts(tmp_path):
    cfg, state, calls, sleeps, runner = _setup(tmp_path, {"A": 100}, {"size": 15, "break_s": [60, 120], "daily_cap": 45})
    assert weekly.run_burst(cfg, runner, lambda: state, sleeps.append) == 0
    assert calls == [("A", 15), ("A", 15), ("A", 15), ("analyse", 0)]
    assert len(sleeps) == 2 and all(60 <= s <= 120 for s in sleeps)


def test_last_burst_is_cut_to_what_is_left_of_the_cap(tmp_path):
    cfg, state, calls, sleeps, runner = _setup(tmp_path, {"A": 100}, {"size": 15, "break_s": [60, 120], "daily_cap": 20})
    weekly.run_burst(cfg, runner, lambda: state, sleeps.append)
    assert calls == [("A", 15), ("A", 5), ("analyse", 0)]


def test_a_burst_fills_from_the_next_collection_and_stops_when_nothing_is_left(tmp_path):
    cfg, state, calls, sleeps, runner = _setup(tmp_path, {"A": 10, "B": 8}, {"size": 15, "break_s": [1, 2], "daily_cap": 60})
    assert weekly.run_burst(cfg, runner, lambda: state, sleeps.append) == 0
    assert calls == [("A", 10), ("B", 5), ("B", 3), ("analyse", 0)]
    assert len(sleeps) == 1


def test_stops_without_a_break_or_analysis_when_instagram_blocks(tmp_path):
    cfg, state, calls, sleeps, runner = _setup(tmp_path, {"A": 100}, {"size": 15, "break_s": [1, 2], "daily_cap": 60})
    assert weekly.run_burst(cfg, lambda cmd: calls.append(cmd[2]) or 4, lambda: state, sleeps.append) == 4
    assert calls == ["capture"] and sleeps == []


def test_a_burst_that_captures_nothing_ends_the_run(tmp_path):
    cfg, state, calls, sleeps, _ = _setup(tmp_path, {"A": 100}, {"size": 15, "break_s": [1, 2], "daily_cap": 60})

    def stuck(cmd):
        calls.append(cmd[2])
        return 0

    assert weekly.run_burst(cfg, stuck, lambda: state, sleeps.append) == 0
    assert calls == ["capture", "analyse"] and sleeps == []


def test_analyse_uses_the_configured_whisper_model():
    cmd = weekly.analyse_cmd({"python": "py", "vault": "V", "ig_py": "ig", "whisper_model": "base"})
    assert cmd[cmd.index("--whisper-model") + 1] == "base"
    assert "--whisper-model" not in weekly.analyse_cmd({"python": "py", "vault": "V", "ig_py": "ig"})
