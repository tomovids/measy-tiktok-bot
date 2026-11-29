import random
from datetime import date

import pytest

from measybot import config, stage, stores
from measybot.catalogue import load_recipes
from measybot.history import SENT, History
from measybot.picker import pick


@pytest.fixture
def restore_account():
    yield
    config.use_account(config.accounts({})[0])


def test_first_account_keeps_the_old_paths(cfg, restore_account):
    accts = config.accounts(cfg)
    assert [a.id for a in accts][:2] == ["measy", "mealswithmeasy"]
    config.use_account(accts[0])
    assert config.HISTORY_FILE == config.STATE / "history.json"
    assert config.TOKEN_FILE == config.STATE / "tiktok_token.enc"
    assert stage.post_folder(date(2026, 10, 9), name="2026-10-09-1") == config.SITE / "p" / "2026-10-09-1"


def test_second_account_has_its_own_files(cfg, restore_account):
    acct = config.get_account(cfg, "@mealswithmeasy")
    config.use_account(acct)
    assert config.HISTORY_FILE == config.STATE / "mealswithmeasy" / "history.json"
    assert config.TOKEN_FILE == config.STATE / "mealswithmeasy" / "tiktok_token.enc"
    assert config.STATS_FILE.parent == config.STATE / "mealswithmeasy"
    folder = stage.post_folder(date(2026, 10, 9), name="2026-10-09-1")
    assert folder == config.SITE / "p" / "mealswithmeasy" / "2026-10-09-1"


def test_account_settings(cfg):
    acfg = config.account_cfg(cfg, config.get_account(cfg, "ethaniscookingdaily"))
    assert acfg["schedule"]["post_times"] == ["12:00"]
    assert acfg["store_rotation"]["plan"] == ["aldi"]
    assert {s.id for s in stores.load(acfg)} == {"tesco", "sainsburys", "asda", "aldi", "lidl"}
    assert acfg["account"]["primary"] is False
    # the first account is unchanged
    main = config.account_cfg(cfg, config.get_account(cfg, None))
    assert main["schedule"]["post_times"] == cfg["schedule"]["post_times"]
    assert len(stores.load(main)) == len(stores.load(cfg))


def test_unknown_account(cfg):
    with pytest.raises(config.ConfigError):
        config.get_account(cfg, "nobody")


def test_ethan_leans_on_aldi_and_tests_other_stores(cfg):
    acfg = config.account_cfg(cfg, config.get_account(cfg, "ethaniscookingdaily"))
    assert stores.choose(History(), acfg, random.Random(1), 0).id == "aldi"
    acfg["store_rotation"]["plan"] = ["aldi", "rotate"]          # with a tester slot, it rotates
    hist = History()
    tested = []
    for d in range(8):
        for i in range(2):
            s = stores.choose(hist, acfg, random.Random(d), i)
            if i == 0:
                assert s.id == "aldi"
            else:
                tested.append(s.id)
            hist.add({"date": f"2026-10-{10 + d:02d}", "store": s.id, "status": SENT})
    assert tested == ["tesco", "sainsburys", "asda", "lidl"] * 2
    # the store Measy tested today is skipped
    assert stores.choose(hist, acfg, random.Random(9), 1, taken={"tesco"}).id == "sainsburys"


def test_avoids_the_other_accounts_dishes(cfg):
    recipes = load_recipes()
    day = date(2026, 10, 9)
    first = pick(recipes, History(), day, cfg, random.Random(1))
    avoid = {r.group for r in first}
    second = pick(recipes, History(), day, cfg, random.Random(1), avoid=avoid)
    assert not avoid & {r.group for r in second}


def test_us_account(cfg):
    acfg = config.account_cfg(cfg, config.get_account(cfg, "mealswithmeasy"))
    assert acfg["region"]["id"] == "us" and acfg["region"]["currency"] == "$"
    assert acfg["schedule"]["timezone"] == "Europe/London"          # drafts on UK time
    assert acfg["schedule"]["post_times"] == ["16:00"]
    assert [s.id for s in stores.load(acfg)] == ["walmart", "aldius", "traderjoes"]
    assert "#ukfood" not in acfg["caption"]["hashtags"]
    assert "parking lot" in acfg["cover"]["prompt"]
    # UK accounts never see the US stores
    for a in ("measy", "ethaniscookingdaily"):
        ids = {s.id for s in stores.load(config.account_cfg(cfg, config.get_account(cfg, a)))}
        assert not ids & {"walmart", "aldius", "traderjoes"}


def test_dollar_claims(cfg):
    from measybot import writer
    acfg = config.account_cfg(cfg, config.get_account(cfg, "mealswithmeasy"))
    facts = writer.Facts(total_gbp=31.2, max_serving_gbp=2.4, max_time=25)
    assert writer.claim_problems("5 dinners for under $35", facts, "$") == []
    assert writer.claim_problems("5 dinners for under $20", facts, "$")
    assert writer.claim_problems("5 dinners for under £35", facts, "$")    # wrong currency
    assert writer.claim_problems("only 99 cents", facts, "$")
    assert writer.load_fallbacks(region="us")
    w = writer.fallback(facts, [], acfg, random.Random(1), store=stores.load(acfg)[0])
    assert "Walmart" in w.hook and "takeaway" not in w.hook.lower()


def test_yesterdays_dishes_elsewhere_are_only_avoided_when_possible(cfg):
    recipes = load_recipes()
    groups = {r.group for r in recipes}
    # the other accounts used every dish yesterday: still five dishes
    picks = pick(recipes, History(), date(2026, 10, 9), cfg, random.Random(2), avoid=dict.fromkeys(groups, 1))
    assert len({r.group for r in picks}) == 5
    # ...and all of them today: their posts are ignored rather than failing
    picks = pick(recipes, History(), date(2026, 10, 9), cfg, random.Random(2), avoid=dict.fromkeys(groups, 0))
    assert len({r.group for r in picks}) == 5


def test_one_dashboard_for_every_account(cfg):
    from measybot import dashboard
    data = dashboard.build_all(cfg)
    assert [a["id"] for a in data["accounts"]] == ["measy", "mealswithmeasy", "ethaniscookingdaily"]
    us = data["accounts"][1]
    assert us["currency"] == "$" and us["region"] == "us"
    assert us["drafts"]["times"] == ["16:00"]
    assert config.HISTORY_FILE == config.STATE / "history.json"      # back on the first account


def test_us_cards_show_dollars(cfg, restore_account):
    from measybot import card, library
    config.use_account(config.get_account(cfg, "mealswithmeasy"))
    lib = library.load()
    assert len(lib) == len(library.load("uk"))
    assert card.money(1.5) == "$1.50"
    config.use_account(config.get_account(cfg, None))
    assert card.money(1.5) == "£1.50"


def test_waits_after_tiktok_inbox_is_full():
    from datetime import datetime, timezone
    from measybot.__main__ import inbox_full_wait
    hist = History()
    hist.add({"date": "2026-10-09", "status": "FAILED", "sent_at": "2026-10-09T14:30:09+00:00",
              "error": "TikTok error spam_risk_too_many_pending_share: ..."})
    assert inbox_full_wait(hist, datetime(2026, 10, 9, 15, 0, tzinfo=timezone.utc)) == 90
    assert inbox_full_wait(hist, datetime(2026, 10, 9, 16, 31, tzinfo=timezone.utc)) == 0
    hist.add({"date": "2026-10-09", "status": "FAILED", "sent_at": "2026-10-09T15:00:00+00:00", "error": "other"})
    assert inbox_full_wait(hist, datetime(2026, 10, 9, 15, 1, tzinfo=timezone.utc)) == 0


THREE_A_DAY = {"post_times": ["06:30", "12:00", "16:00"], "send_early_hours": [8, 3, 3],
               "timezone": "Europe/London"}


def _fake_build(monkeypatch, now):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    import measybot.__main__ as m
    made = []

    def fake_build_post(day, cfg, hist, folder, ai, **kw):
        made.append((cfg["account"]["id"], day.isoformat(), kw["index"]))
        return {"date": day.isoformat(), "groups": [f"dish-{len(made)}"], "hook": f"hook {len(made)}",
                "store": "aldi", "slot": kw["slot"], "extra": kw.get("extra", False)}

    monkeypatch.setattr(m, "build_post", fake_build_post)
    monkeypatch.setattr(m, "openai_client", lambda required: None)
    monkeypatch.setattr(m, "local_now", lambda cfg: datetime.fromisoformat(now).astimezone(
        ZoneInfo(cfg["schedule"]["timezone"])))
    return m, made


def test_one_run_catches_up_every_due_draft(cfg, monkeypatch, restore_account):
    import argparse
    m, made = _fake_build(monkeypatch, "2026-10-13T18:00:00+01:00")    # 18:00 UK: all 3 Measy slots due
    acct = config.get_account(cfg, "measy")
    acfg = m.switch(acct, cfg)
    acfg["schedule"] = dict(THREE_A_DAY)
    hists = {a.id: History() for a in config.accounts(cfg)}
    args = argparse.Namespace(date=None, force=False, again=False, slot=None)
    out = m.build_due(args, acfg, acct, hists)
    assert [e["post"] for e in out] == ["2026-10-13-1", "2026-10-13-2", "2026-10-13-3"]
    assert [i for _, _, i in made] == [0, 1, 2]
    assert m.build_due(args, acfg, acct, hists) == []          # nothing left


def test_early_run_sends_yesterdays_missing_drafts(cfg, monkeypatch, restore_account):
    import argparse
    m, made = _fake_build(monkeypatch, "2026-10-13T03:00:00+01:00")    # 03:00 UK, before 06:30
    acct = config.get_account(cfg, "measy")
    acfg = m.switch(acct, cfg)
    acfg["schedule"] = dict(THREE_A_DAY)
    hists = {a.id: History() for a in config.accounts(cfg)}
    hists["measy"].add({"date": "2026-10-12", "status": SENT})          # only 1 of 3 went out yesterday
    args = argparse.Namespace(date=None, force=False, again=False, slot=None)
    out = m.build_due(args, acfg, acct, hists)
    # yesterday's two missing drafts, and today's 06:30 one (it's sent from 22:30 the evening before)
    assert [e["post"] for e in out] == ["2026-10-12-2", "2026-10-12-3", "2026-10-13-1"]


def test_drafts_go_out_early_enough_to_be_waiting(cfg, monkeypatch, restore_account):
    import argparse
    args = argparse.Namespace(date=None, force=False, again=False, slot=None)
    acct = config.get_account(cfg, "measy")
    # 22:45 UK: today's three are done; tomorrow's 06:30 draft is sent tonight
    m, made = _fake_build(monkeypatch, "2026-10-13T22:45:00+01:00")
    acfg = m.switch(acct, cfg)
    acfg["schedule"] = dict(THREE_A_DAY)
    hists = {a.id: History() for a in config.accounts(cfg)}
    for i in range(3):
        hists["measy"].add({"date": "2026-10-13", "status": SENT})
    assert [e["post"] for e in m.build_due(args, acfg, acct, hists)] == ["2026-10-14-1"]
    # 09:10 next day: the 12:00 draft is already out (from 09:00), the 16:00 one isn't yet (from 13:00)
    m, made = _fake_build(monkeypatch, "2026-10-14T09:10:00+01:00")
    assert [e["post"] for e in m.build_due(args, acfg, acct, hists)] == ["2026-10-14-2"]
    m, made = _fake_build(monkeypatch, "2026-10-14T13:05:00+01:00")
    assert [e["post"] for e in m.build_due(args, acfg, acct, hists)] == ["2026-10-14-3"]


def test_every_account_sends_tomorrows_drafts_the_evening_before(cfg, monkeypatch, restore_account):
    """GitHub can skip the schedule for 9+ hours, so every draft is in the inbox by the night before."""
    import argparse
    args = argparse.Namespace(date=None, force=False, again=False, slot=None)
    for acct in config.accounts(cfg):
        m, made = _fake_build(monkeypatch, "2026-11-29T22:40:00+00:00")    # 22:40 UK
        acfg = m.switch(acct, cfg)
        hists = {a.id: History() for a in config.accounts(cfg)}
        for _ in acfg["schedule"]["post_times"]:
            hists[acct.id].add({"date": "2026-11-29", "status": SENT})
        n = len(acfg["schedule"]["post_times"])
        out = m.build_due(args, acfg, acct, hists)
        assert [e["post"] for e in out] == [f"2026-11-30-{i + 1}" for i in range(n)], acct.id
        m, made = _fake_build(monkeypatch, "2026-11-29T22:20:00+00:00")    # not before 22:30
        hists = {a.id: History() for a in config.accounts(cfg)}
        for _ in acfg["schedule"]["post_times"]:
            hists[acct.id].add({"date": "2026-11-29", "status": SENT})
        assert m.build_due(args, acfg, acct, hists) == [], acct.id
