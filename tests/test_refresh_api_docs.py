"""Merge rules of scripts/refresh_api_docs.py (the knowledge-base scraper).

The script runs inside YADE; here ``yade.wrapper`` is stubbed so the pure
merge logic can be tested without it.
"""

import importlib.util
import sys
import types
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "refresh_api_docs.py"


@pytest.fixture(scope="module")
def scraper():
    stubs = {"yade": types.ModuleType("yade"), "yade.wrapper": types.ModuleType("yade.wrapper")}
    stubs["yade"].wrapper = stubs["yade.wrapper"]
    saved = {name: sys.modules.get(name) for name in stubs}
    sys.modules.update(stubs)
    try:
        spec = importlib.util.spec_from_file_location("refresh_api_docs_under_test", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        yield module
    finally:
        for name, old in saved.items():
            if old is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = old


FULL = "The actual length added to one bound can be only a fraction of verletDist when targetInterv is > 0."


def _merged_description(scraper, prior, runtime=FULL):
    merged = scraper._merge_list(
        [{"name": "verletDist", "description": runtime}],
        [{"name": "verletDist", "description": prior}],
        preserve_keys=(),
    )
    return merged[0]["description"]


def test_description_cut_short_by_an_earlier_scrape_is_replaced(scraper):
    prior = "The actual length added to one bound can be only a fraction of verletDist when"
    assert _merged_description(scraper, prior) == FULL


def test_curated_description_is_kept(scraper):
    prior = "Margin added to each bound; scaled down per body when targetInterv is positive."
    assert _merged_description(scraper, prior) == prior


def test_identical_description_is_kept(scraper):
    assert _merged_description(scraper, FULL) == FULL


def test_hand_authored_search_keywords_survive_a_refresh(scraper, tmp_path, monkeypatch):
    existing = {
        "name": "utils",
        "functions": [{"name": "sphere", "description": "Create a sphere.", "search_keywords": ["create particle"]}],
    }
    (tmp_path / "misc").mkdir()
    path = tmp_path / "misc" / "utils.json"
    path.write_text(scraper.json.dumps(existing), encoding="utf-8")
    monkeypatch.setattr(
        scraper,
        "extract_utils_functions",
        lambda: [{"name": "sphere", "signature": "utils.sphere(...)", "description": "Create a sphere."}],
    )

    scraper.refresh_utils(str(tmp_path))

    refreshed = scraper.json.loads(path.read_text(encoding="utf-8"))
    assert refreshed["functions"][0]["search_keywords"] == ["create particle"]


def test_default_holding_a_memory_address_is_dropped(scraper):
    class Engine:
        def __repr__(self):
            return "<ForceResetter instance at 0x555556a7f2c0>"

    assert scraper._repr_default([Engine()]) == ""
    assert scraper._repr_default(0.5) == "0.5"


def test_method_argument_default_loses_its_memory_address(scraper):
    doc = (
        "\ncountIntsWith( (Subdomain)arg1, (int)body, (Scene)scene=<Scene instance at 0x38e167d0>) -> int :\n    Count."
    )
    parsed = scraper._parse_method_doc(doc)
    assert parsed["args"][-1]["default"] == "<Scene instance at 0x...>"


def test_scene_tags_default_does_not_record_who_ran_the_scrape(scraper):
    class Scene:
        tags = property(doc="Tags. :ydefault:`` :yattrtype:`vector<string>` :yattrflags:`0` ")

    live = {"tags": ["author=someone~(someone@somehost)", "isoTime=20261211T213719"]}
    attr = scraper._extract_attr_from_descriptor("tags", Scene, Scene.__dict__["tags"], Scene, live, None)
    assert "someone" not in attr["default"]
    assert "isoTime" not in attr["default"]
