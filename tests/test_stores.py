import copy
import random
from datetime import date, timedelta

import pytest

from measybot import stores, writer
from measybot.catalogue import Recipe
from measybot.history import SENT, History
from measybot.writer import Words, facts_for, problems

FIVE = [Recipe(f"{i}.webp", f"Dish {i}", f"dish-{i}", "chicken", "rice", "GBP", 2.5, None, 4, 20 + i)
        for i in range(5)]


@pytest.fixture
def tester_cfg(cfg):
    """A plan with a tester slot (accounts use "smart" now; the rotation still works for plans that use it)."""
    c = copy.deepcopy(cfg)
    c["store_rotation"]["plan"] = ["aldi", "rotate", "aldi"]
    return c


def test_smart_picks_better_stores_more_but_tests_them_all(cfg):
    """Aldi (the anchor) about 65% of posts and never 3 posts in a row without it; the other stores
    picked by results, every one still tested, and none of them twice in a row."""
    from collections import Counter
    assert cfg["store_rotation"]["plan"] == ["smart"]
    mults = {"aldi": 1.5, "tesco": 1.2, "lidl": 1.0, "asda": 0.8, "sainsburys": 0.8}
    hist, picks = History(), []
    for d in range(400):
        s = stores.choose(hist, cfg, random.Random(d), d % 2, mults=mults)
        if picks and s.id != "aldi":
            assert s.id != picks[-1]
        if len(picks) >= 2:
            assert "aldi" in (picks[-2], picks[-1], s.id)
        picks.append(s.id)
        day = date(2026, 1, 1) + timedelta(days=d // 2)
        hist.add({"date": day.isoformat(), "sent_at": f"{day}T{6 + 10 * (d % 2):02d}:30", "store": s.id,
                  "status": SENT})
    n = Counter(picks)
    assert 0.6 <= n["aldi"] / len(picks) <= 0.85
    assert set(n) == {"aldi", "tesco", "lidl", "asda", "sainsburys"}
    others = {k: v for k, v in n.items() if k != "aldi"}
    assert max(others, key=others.get) == "tesco"            # the best of the rest comes up most
    assert min(n.values()) >= 0.02 * len(picks)


def test_smart_weights_have_a_floor():
    pool = [stores.Store(i, i, "", [i]) for i in ("a", "b", "c")]
    w = stores.smart_weights(pool, {"a": 2.0, "b": 0.5, "c": 0.5})
    assert abs(sum(w.values()) - 1) < 1e-9
    assert w["a"] > w["b"] and min(w.values()) >= stores.SMART_FLOOR - 1e-9
    assert stores.smart_weights(pool, {}) == {"a": 1 / 3, "b": 1 / 3, "c": 1 / 3}


def test_plan_two_aldi_one_tester(tester_cfg):
    cfg = tester_cfg
    h = History()
    assert stores.choose(h, cfg, random.Random(1), 0).id == "aldi"
    assert stores.choose(h, cfg, random.Random(1), 2).id == "aldi"
    assert stores.choose(h, cfg, random.Random(1), 1).id in {"tesco", "sainsburys", "asda", "lidl"}


def test_tester_stores_take_turns(tester_cfg):
    cfg = tester_cfg
    h = History()
    seen = []
    for i in range(8):
        s = stores.choose(h, cfg, random.Random(i), 1)
        seen.append(s.id)
        h.add({"date": f"2026-10-{10 + i}", "store": s.id, "status": SENT, "files": [], "groups": []})
    assert seen == ["tesco", "sainsburys", "asda", "lidl"] * 2   # fixed order, repeating


def test_test_drafts_dont_shift_the_rotation(tester_cfg):
    cfg = tester_cfg
    h = History([{"date": "2026-10-09", "store": "tesco", "status": SENT, "files": [], "groups": [],
                  "extra": True}])
    assert stores.choose(h, cfg, random.Random(1), 1).id == "tesco"


def test_tesco_post_rules(cfg):
    tesco = stores.by_id(cfg, "tesco")
    f = facts_for(FIVE)
    ok = Words("5 Tesco Dinners Better Than a Takeaway 🍔", "", "intro", source="ai")
    assert problems(ok, f, [], cfg, store=tesco) == []
    aldi_hook = Words("5 Aldi Dinners Better Than a Takeaway 🍔", "", "intro", source="ai")
    assert any("mention Tesco" in p for p in problems(aldi_hook, f, [], cfg, store=tesco))
    knock = Words("5 Tesco Dinners Cheaper Than Aldi 😏", "", "intro", source="ai")
    assert any("aldi" in p for p in problems(knock, f, [], cfg, store=tesco))
    # an Aldi post may of course say Aldi, and still can't name Tesco
    assert problems(aldi_hook, f, [], cfg) == []
    assert any("tesco" in p for p in problems(Words("5 Aldi Dinners Cheaper Than Tesco 😏", "", "i", source="ai"),
                                              f, [], cfg))


def test_no_price_claims_off_aldi(cfg):
    class Stub:
        def __init__(self):
            self.prompts = []

        def chat_json(self, model, system, user):
            self.prompts.append(user)
            return {"candidates": [{"hook": "5 Tesco Dinners Under £13 😳", "subline": ""},
                                   {"hook": "5 Tesco Dinners Ready in 25 Minutes ⏰", "subline": ""}],
                    "intro": "Go on 👀", "question": "Which one first? 👇"}
    tesco = stores.by_id(cfg, "tesco")
    client = Stub()
    w = writer.write(FIVE, [], cfg, client, random.Random(1), log=lambda m: None, store=tesco)
    assert w.hook == "5 Tesco Dinners Ready in 25 Minutes ⏰"
    assert "Do NOT mention any prices" in client.prompts[0]


def test_caption_uses_store_hashtags_and_save_line(cfg):
    lidl = stores.by_id(cfg, "lidl")
    w = Words("5 Lidl Dinners 😋", "", "intro 👇", source="ai", question="Which one? 👇")
    text = writer.caption(w, FIVE, cfg, store=lidl, rng=random.Random(0))
    assert "#lidl" in text and "#aldi" not in text and "#measy" in text
    assert "Aldi" not in text

