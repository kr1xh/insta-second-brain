"""Unattended capture runs: weekly (a fixed limit per collection) or daily (a total budget in priority order).

Usage: python scripts/weekly.py --config ~/.insta-second-brain/weekly.json

Config (keep it private, outside the repo):
  {"python": "<instagram-mcp venv python>", "handle": "...", "vault": "...", "map": "...",
   "ig_py": "<doughrun ig.py>", "collections": ["Cold email", "..."], "limit": 20}
Add "daily_total": 10 for daily mode: collections are filled in the listed order from their
remaining triage keeps, untriaged ones last, and "limit" is ignored.
Add "burst": {"size": 15, "break_s": [60, 120], "daily_cap": 60} for burst mode: the same order, in bursts
of `size` with a random break between them, until `daily_cap` posts or nothing is left.
Optional "whisper_model" (for example "base") is passed to analyse.
Optional "no_grid": ["Name"] lists collections that are only a triage table, not a saved folder (capture --no-grid).

Stops everything if Instagram shows a challenge or login page (exit code 4 from capture).
Output is appended to weekly.log next to the config.
"""
import argparse
import json
import os
import random
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sweep import safe_name  # noqa: E402  (same naming as the triage command)

SWEEP = Path(__file__).resolve().parent / "sweep.py"
BLOCKED = 4


KEEP_ROW = re.compile(r"^\| keep \| \[([^\]]+)\]", re.M)


def triage_table(vault: str | Path, name: str) -> Path:
    return Path(vault) / "Instagram Brain" / "Triage" / f"{safe_name(name)}.md"


def remaining_keeps(vault: str | Path, collections: list[str], state: dict) -> dict[str, int | None]:
    """Keep rows not captured yet, per collection; None when a collection has no triage table."""
    out: dict[str, int | None] = {}
    for name in collections:
        table = triage_table(vault, name)
        if not table.exists():
            out[name] = None
            continue
        keeps = set(KEEP_ROW.findall(table.read_text(encoding="utf-8")))
        out[name] = len(keeps - set(state.get(name, [])))
    return out


def capture_cmd(cfg: dict, name: str, limit: int) -> list[str]:
    cmd = [cfg["python"], str(SWEEP), "capture", "--handle", cfg["handle"], "--collection", name,
           "--vault", cfg["vault"], "--map", cfg["map"], "--limit", str(limit)]
    table = triage_table(cfg["vault"], name)
    if table.exists():
        cmd += ["--picks", str(table)]
        if name in cfg.get("no_grid", []):
            cmd.append("--no-grid")
    return cmd


def analyse_cmd(cfg: dict) -> list[str]:
    cmd = [cfg["python"], str(SWEEP), "analyse", "--vault", cfg["vault"], "--ig-py", cfg["ig_py"]]
    if cfg.get("whisper_model"):
        cmd += ["--whisper-model", cfg["whisper_model"]]
    return cmd


def plan(cfg: dict) -> list[list[str]]:
    """Weekly mode: one capture per collection with the same limit, then one analyse."""
    steps = [capture_cmd(cfg, name, int(cfg.get("limit", 20))) for name in cfg["collections"]]
    steps.append(analyse_cmd(cfg))
    return steps


def run_daily(cfg: dict, runner, load_state) -> int:
    """Daily mode: spend `daily_total` captures on collections in priority order (untriaged ones last).

    The budget is charged with what each capture actually added to sweep state, so a folder whose
    remaining keeps can never be captured (deleted, unsaved, always timing out) passes its share on.
    """
    if capture_budget(cfg, runner, load_state, int(cfg["daily_total"]))[0] == BLOCKED:
        return BLOCKED
    return runner(analyse_cmd(cfg))


def capture_budget(cfg: dict, runner, load_state, budget: int) -> tuple[int, int]:
    """Capture up to `budget` posts across the collections in priority order. Returns (exit code, posts added)."""
    order = cfg["collections"]
    first = remaining_keeps(cfg["vault"], order, load_state())
    queue = [n for n in order if first[n]] + [n for n in order if first[n] is None]
    added = 0
    for name in queue:
        if added >= budget:
            break
        left = remaining_keeps(cfg["vault"], [name], load_state())[name]
        if left == 0:
            continue
        take = budget - added if left is None else min(left, budget - added)
        before = len(load_state().get(name, []))
        if runner(capture_cmd(cfg, name, take)) == BLOCKED:
            return BLOCKED, added
        added += max(0, len(load_state().get(name, [])) - before)
    return 0, added


def run_burst(cfg: dict, runner, load_state, sleep=time.sleep) -> int:
    """Burst mode: capture `size` posts, rest a random `break_s` [min, max] seconds, repeat up to `daily_cap`.

    Ends early when a burst adds nothing or no triage keeps are left, and runs analyse once at the end.
    """
    b = cfg["burst"]
    size, cap = int(b["size"]), int(b["daily_cap"])
    lo, hi = b.get("break_s", [60, 120])
    done = 0
    while done < cap:
        if done:
            left = remaining_keeps(cfg["vault"], cfg["collections"], load_state()).values()
            if not any(n is None or n > 0 for n in left):
                break
            sleep(random.uniform(lo, hi))
        code, added = capture_budget(cfg, runner, load_state, min(size, cap - done))
        if code == BLOCKED:
            return BLOCKED
        if added == 0:
            break
        done += added
    return runner(analyse_cmd(cfg))


def no_window_flags() -> int:
    """On Windows, start steps without a console window, so closing a window cannot kill the run."""
    return 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW


def run(cfg: dict, runner) -> int:
    steps = plan(cfg)
    for cmd in steps[:-1]:
        if runner(cmd) == BLOCKED:
            return BLOCKED
    return runner(steps[-1])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", required=True, type=Path)
    args = ap.parse_args(argv)
    cfg = json.loads(args.config.read_text(encoding="utf-8"))
    log = args.config.with_name("weekly.log")

    def runner(cmd: list[str]) -> int:
        with log.open("a", encoding="utf-8") as fh:
            step = " ".join(cmd[2:5])
            fh.write(f"\n== {datetime.now():%Y-%m-%d %H:%M} {step}\n")
            fh.flush()
            return subprocess.run(cmd, stdout=fh, stderr=subprocess.STDOUT, creationflags=no_window_flags(),
                                  env={**os.environ, "PYTHONIOENCODING": "utf-8"}).returncode

    state_path = Path(cfg.get("state", args.config.with_name("sweep_state.json")))

    def load_state() -> dict:
        return json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}

    if cfg.get("burst"):
        code = run_burst(cfg, runner, load_state)
    elif cfg.get("daily_total"):
        code = run_daily(cfg, runner, load_state)
    else:
        code = run(cfg, runner)
    with log.open("a", encoding="utf-8") as fh:
        fh.write(f"== finished with exit code {code}\n")
    return code


if __name__ == "__main__":
    sys.exit(main())
