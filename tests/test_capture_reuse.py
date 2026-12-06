import argparse
import asyncio
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import sweep  # noqa: E402
import weekly  # noqa: E402


class FakeBrowser:
    """Counts page() and shutdown() calls; capture --no-grid must not open a page for a grid."""

    def __init__(self):
        self.pages = 0
        self.shutdowns = 0

    def page(self):
        self.pages += 1
        raise AssertionError("no grid page expected")

    async def shutdown(self):
        self.shutdowns += 1


def _stub_modules(monkeypatch):
    class Client:
        def __init__(self, **kw): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False

    httpx = types.ModuleType("httpx")
    httpx.AsyncClient = Client
    sdk = types.ModuleType("instagram_sdk")
    dl = types.ModuleType("instagram_sdk.downloader")
    dl.extension_from_url = dl.fetch_bytes = dl.is_downloadable_media_url = None
    ep = types.ModuleType("instagram_sdk.endpoints")
    ep.post = None
    for name, mod in {"httpx": httpx, "instagram_sdk": sdk, "instagram_sdk.downloader": dl,
                      "instagram_sdk.endpoints": ep}.items():
        monkeypatch.setitem(sys.modules, name, mod)


def _args(tmp_path, **kw):
    base = dict(map=str(tmp_path / "map.json"), state_dir=str(tmp_path / "state"), collection="Shared",
                vault=str(tmp_path), limit=20, picks=str(tmp_path / "t.md"), handle="me", no_grid=True,
                pause_min=0, pause_max=0)
    return argparse.Namespace(**{**base, **kw})


def _setup(tmp_path, codes):
    (tmp_path / "map.json").write_text("{}", encoding="utf-8")
    (tmp_path / "t.md").write_text("".join(f"| keep | [{c}](x) | a | b |\n" for c in codes), encoding="utf-8")
    area = tmp_path / "Instagram Brain" / "Inbox"
    area.mkdir(parents=True)
    for c in codes:  # already captured, so capture only links them and never fetches
        (area / f"x - {c}.md").write_text(f"---\nsource: https://www.instagram.com/reel/{c}/\nfolder: Other\n---\n",
                                          encoding="utf-8")


def test_no_grid_capture_uses_the_picks_and_leaves_a_given_browser_open(tmp_path, monkeypatch):
    _stub_modules(monkeypatch)
    _setup(tmp_path, ["B2", "A1"])
    browser = FakeBrowser()
    assert asyncio.run(sweep.cmd_capture(_args(tmp_path), browser)) == 0
    assert browser.pages == 0 and browser.shutdowns == 0
    state = (tmp_path / "state" / "sweep_state.json").read_text(encoding="utf-8")
    assert '"A1"' in state and '"B2"' in state


def test_no_grid_without_picks_is_refused(tmp_path, monkeypatch):
    _stub_modules(monkeypatch)
    assert asyncio.run(sweep.cmd_capture(_args(tmp_path, picks=None), FakeBrowser())) == 2


def test_pick_codes_keep_table_order():
    table = "| keep | [B](x) | a | b |\n| skip | [S](x) | a | b |\n| keep | [A](x) | a | b |\n| keep | [B](x) | a | b |\n"
    assert sweep.pick_codes(table) == ["B", "A"]
    assert sweep.read_picks(table) == {"A", "B"}


def test_weekly_adds_no_grid_only_for_listed_collections(tmp_path):
    tri = tmp_path / "Instagram Brain" / "Triage"
    tri.mkdir(parents=True)
    for n in ("Shared", "Saved"):
        (tri / f"{n}.md").write_text("| keep | [A](x) | a | b |\n", encoding="utf-8")
    cfg = {"python": "py", "handle": "me", "vault": str(tmp_path), "map": "m", "no_grid": ["Shared"]}
    assert "--no-grid" in weekly.capture_cmd(cfg, "Shared", 5)
    assert "--no-grid" not in weekly.capture_cmd(cfg, "Saved", 5)
