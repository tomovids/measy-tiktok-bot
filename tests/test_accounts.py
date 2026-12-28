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


@pytest.fixture
def us_cfg(cfg):
    """No account is American any more, but region = "us" still has to work for one that is."""
    row = next(a for a in cfg["accounts"] if a["id"] == "mealswithmeasy")
    row.update(region="us", timezone="Europe/London", store_plan=["smart"],
               stores=["walmart", "aldius", "traderjoes"])
    return cfg


def test_meals_with_measy_is_uk_aldi_only(cfg, restore_account):
    """The user stopped its US posts on 28 Dec 2026: Aldi did about twice Trader Joe's views."""
    from measybot import writer
    acct = config.get_account(cfg, "mealswithmeasy")
    acfg = config.account_cfg(cfg, acct)
    assert acfg["region"]["id"] == "uk" and acfg["region"]["currency"] == "£"
    assert acfg["schedule"]["post_times"] == ["06:30", "12:00", "16:00"]
    assert "#ukfood" in acfg["caption"]["hashtags"] and "UK" in acfg["cover"]["prompt"]
    hist = History()
    for i in range(12):         # even on days Measy and Ethan post Aldi, and several times in a row
        s = stores.choose(hist, acfg, random.Random(i), i % 3, taken={"aldi"}, mults={"tesco": 2.0})
        assert s.id == "aldi"
        hist.add({"date": f"2026-12-{10 + i}", "store": s.id, "status": SENT})
    # its old American hits don't teach the writer
    config.use_account(acct)
    assert stores.foreign() == {"walmart", "aldius", "traderjoes"}
    hooks = " ".join(f"{h} {s}" for _, h, s in writer.load_examples()).lower()
    assert "trader joe" not in hooks and "walmart" not in hooks and "grocery run" not in hooks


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
    assert acfg["schedule"]["post_times"] == ["06:30", "12:00", "16:00"]
    assert acfg["store_rotation"]["plan"] == ["smart"]
    assert {s.id for s in stores.load(acfg)} == {"tesco", "sainsburys", "asda", "aldi", "lidl"}
    assert acfg["account"]["primary"] is False
    # the first account is unchanged
    main = config.account_cfg(cfg, config.get_account(cfg, None))
    assert main["schedule"]["post_times"] == cfg["schedule"]["post_times"]
    assert len(stores.load(main)) == len(stores.load(cfg))


def test_unknown_account(cfg):
    with pytest.raises(config.ConfigError):
        config.get_account(cfg, "nobody")


def test_ethan_picks_by_results_and_skips_measys_store(cfg):
    """Aldi can come up any time (the anchor); the other stores skip the account's last store and
    the store Measy used today."""
    acfg = config.account_cfg(cfg, config.get_account(cfg, "ethaniscookingdaily"))
    hist = History()
    hist.add({"date": "2026-09-30", "store": "aldi", "status": SENT})
    hist.add({"date": "2026-10-01", "store": "lidl", "status": SENT})
    seen = set()
    for d in range(60):
        s = stores.choose(hist, acfg, random.Random(d), 0, taken={"tesco"}, mults={"lidl": 1.3})
        assert s.id not in {"lidl", "tesco"}           # not its last store, not Measy's today
        seen.add(s.id)
    assert "aldi" in seen and len(seen) >= 3


def test_rotate_plan_still_works(cfg):
    acfg = config.account_cfg(cfg, config.get_account(cfg, "ethaniscookingdaily"))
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


def test_us_account(us_cfg):
    cfg = us_cfg
    acfg = config.account_cfg(cfg, config.get_account(cfg, "mealswithmeasy"))
    assert acfg["region"]["id"] == "us" and acfg["region"]["currency"] == "$"
    assert acfg["schedule"]["timezone"] == "Europe/London"          # drafts on UK time
    assert acfg["schedule"]["post_times"] == ["06:30", "12:00", "16:00"]
    assert [s.id for s in stores.load(acfg)] == ["walmart", "aldius", "traderjoes"]
    assert "#ukfood" not in acfg["caption"]["hashtags"]
    assert "parking lot" in acfg["cover"]["prompt"]
    # UK accounts never see the US stores
    for a in ("measy", "ethaniscookingdaily"):
        ids = {s.id for s in stores.load(config.account_cfg(cfg, config.get_account(cfg, a)))}
        assert not ids & {"walmart", "aldius", "traderjoes"}


def test_dollar_claims(us_cfg):
    cfg = us_cfg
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
    mwm = data["accounts"][1]
    assert mwm["currency"] == "£" and mwm["region"] == "uk"
    assert mwm["drafts"]["times"] == ["06:30", "12:00", "16:00"]
    assert config.HISTORY_FILE == config.STATE / "history.json"      # back on the first account


def test_us_cards_show_dollars(us_cfg, restore_account):
    cfg = us_cfg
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


THREE_A_DAY = {"post_times": ["06:30", "12:00", "16:00"], "build_ahead_minutes": 30,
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
    # yesterday's two missing drafts (overdue: sent straight away); today's 06:30 one isn't due yet
    assert [e["post"] for e in out] == ["2026-10-12-2", "2026-10-12-3"]


def test_each_draft_is_built_just_before_its_time_and_sent_at_it(cfg, monkeypatch, restore_account):
    import argparse
    args = argparse.Namespace(date=None, force=False, again=False, slot=None)
    acct = config.get_account(cfg, "measy")
    # 22:45 UK: today's three are done; tomorrow's 06:30 draft is NOT sent the night before
    m, made = _fake_build(monkeypatch, "2026-10-13T22:45:00+01:00")
    acfg = m.switch(acct, cfg)
    acfg["schedule"] = dict(THREE_A_DAY)
    hists = {a.id: History() for a in config.accounts(cfg)}
    for i in range(3):
        hists["measy"].add({"date": "2026-10-13", "status": SENT})
    assert m.build_due(args, acfg, acct, hists) == []
    m, made = _fake_build(monkeypatch, "2026-10-14T05:55:00+01:00")    # before 06:00: not yet
    assert m.build_due(args, acfg, acct, hists) == []
    m, made = _fake_build(monkeypatch, "2026-10-14T06:01:00+01:00")    # built from 06:00, sent at 06:30
    out = m.build_due(args, acfg, acct, hists)
    assert [(e["post"], e["send_at"]) for e in out] == [("2026-10-14-1", "2026-10-14T05:30:00+00:00")]
    m, made = _fake_build(monkeypatch, "2026-10-14T11:10:00+01:00")    # 12:00 one not before 11:30
    assert m.build_due(args, acfg, acct, hists) == []
    m, made = _fake_build(monkeypatch, "2026-10-14T11:35:00+01:00")
    assert [e["send_at"] for e in m.build_due(args, acfg, acct, hists)] == ["2026-10-14T11:00:00+00:00"]


def test_every_account_gets_its_draft_at_its_own_time(cfg, monkeypatch, restore_account):
    """Every account: 06:30, 12:00 and 16:00 (UK), three a day. Each one is built 40 minutes
    before and sent at the time, never the evening before."""
    import argparse
    from datetime import datetime, timedelta
    args = argparse.Namespace(date=None, force=False, again=False, slot=None)
    for acct in config.accounts(cfg):
        m, made = _fake_build(monkeypatch, "2026-11-29T18:10:00+00:00")
        acfg = m.switch(acct, cfg)
        acfg["schedule"].pop("schedule_from", None)
        hists = {a.id: History() for a in config.accounts(cfg)}
        for _ in acfg["schedule"]["post_times"]:
            hists[acct.id].add({"date": "2026-11-29", "status": SENT})
        assert m.build_due(args, acfg, acct, hists) == [], acct.id      # nothing the evening before
        for i, t in enumerate(acfg["schedule"]["post_times"]):
            at = datetime.fromisoformat(f"2026-11-30T{t}:00+00:00")          # UK = UTC in winter
            m, made = _fake_build(monkeypatch, (at - timedelta(minutes=41)).isoformat())
            assert m.build_due(args, acfg, acct, hists) == [], (acct.id, t)
            m, made = _fake_build(monkeypatch, (at - timedelta(minutes=39)).isoformat())
            out = m.build_due(args, acfg, acct, hists)
            assert [(e["post"], e["send_at"]) for e in out] == [(f"2026-11-30-{i + 1}", at.isoformat())], acct.id


def test_send_holds_a_draft_until_its_time():
    from datetime import datetime, timezone
    import measybot.__main__ as m
    slept = []
    now = datetime(2026, 11, 30, 15, 40, tzinfo=timezone.utc)
    m.hold_until("2026-11-30T16:00:00+00:00", "Measy", now=now, sleep=slept.append)
    assert slept == [20 * 60]
    m.hold_until("2026-11-30T15:00:00+00:00", "Measy", now=now, sleep=slept.append)    # overdue: no wait
    m.hold_until(None, "Measy", now=now, sleep=slept.append)
    assert slept == [20 * 60]


def test_ticker_starts_the_bot_just_before_every_post_time(cfg):
    from datetime import datetime, timezone
    from measybot import ticker
    start = datetime(2026, 11, 30, 0, 0, tzinfo=timezone.utc)
    moments = [f"{t:%H:%M}" for t, why in ticker.plan(cfg, start, 24 * 60) if why == "post time"]
    # 06:30, 12:00 and 16:00 on every account: 40 and 18 minutes before
    assert moments == ["05:50", "06:12", "11:20", "11:42", "15:20", "15:42"]


def test_days_before_the_schedule_start_are_not_made_up(cfg, monkeypatch, restore_account):
    """Going to three a day on 6 Dec: 5 Dec isn't "missing" its extra drafts."""
    import argparse
    args = argparse.Namespace(date=None, force=False, again=False, slot=None)
    m, made = _fake_build(monkeypatch, "2026-12-05T19:02:00+00:00")
    acct = config.get_account(cfg, "ethaniscookingdaily")
    acfg = m.switch(acct, cfg)
    assert acfg["schedule"]["schedule_from"] == "2026-12-06"
    hists = {a.id: History() for a in config.accounts(cfg)}
    hists[acct.id].add({"date": "2026-12-05", "status": SENT})
    assert m.build_due(args, acfg, acct, hists) == []
    m, made = _fake_build(monkeypatch, "2026-12-06T05:51:00+00:00")       # tomorrow's 06:30 is built
    assert [e["post"] for e in m.build_due(args, acfg, acct, hists)] == ["2026-12-06-1"]



def test_phone_notification():
    from measybot import notify

    class Http:
        def __init__(self):
            self.calls = []

        def post(self, url, data, headers, timeout):
            self.calls.append((url, data.decode(), headers))

            class R:
                def raise_for_status(self):
                    pass
            return R()

    http = Http()
    assert notify.send("Measy: 12:00 draft is in the inbox 😋", "5 Aldi dinners 🛒", topic="", http=http) is False
    assert notify.send("Measy: 12:00 draft is in the inbox 😋", "5 Aldi dinners 🛒", tags="white_check_mark",
                       topic="abc", http=http) is True
    url, body, headers = http.calls[0]
    assert url == "https://ntfy.sh/abc" and body == "5 Aldi dinners 🛒"
    assert headers["Title"] == "Measy: 12:00 draft is in the inbox"      # no emoji in headers


def test_draft_time_is_the_post_time_in_uk_time(cfg):
    import measybot.__main__ as m
    assert m.draft_time({"send_at": "2026-07-01T11:00:00+00:00"}, cfg) == "12:00"     # BST
    assert m.draft_time({"send_at": "2026-12-06T12:00:00+00:00"}, cfg) == "12:00"
    assert m.draft_time({}, cfg) == "test"
