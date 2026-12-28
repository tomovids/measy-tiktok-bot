import json
from datetime import date

from measybot import briefs
from measybot.config import account_cfg, accounts, load_config
from measybot.history import SENT, History
from measybot.stores import load as load_stores


def write(folder, name, data):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")


DAY = date(2026, 12, 7)


def test_takes_the_oldest_live_brief_for_the_account(tmp_path):
    write(tmp_path, "2026-12-07-measy.json", {"account": "measy", "theme": "new"})
    write(tmp_path, "2026-12-06-all.json", {"account": "all", "theme": "older"})
    write(tmp_path, "2026-12-07-ethan.json", {"account": "ethaniscookingdaily", "theme": "not this"})
    b = briefs.pick("measy", DAY, set(), folder=tmp_path, log=lambda _: None)
    assert (b.id, b.theme) == ("2026-12-06-all.json", "older")
    b = briefs.pick("measy", DAY, {"2026-12-06-all.json"}, folder=tmp_path, log=lambda _: None)
    assert b.theme == "new"
    assert briefs.pick("measy", DAY, {"2026-12-06-all.json", "2026-12-07-measy.json"},
                       folder=tmp_path, log=lambda _: None) is None


def test_briefs_only_live_from_their_date_for_a_few_days(tmp_path):
    write(tmp_path, "2026-12-09-measy.json", {"account": "measy"})      # not yet
    write(tmp_path, "2026-12-01-measy.json", {"account": "measy"})      # too old
    assert briefs.pick("measy", DAY, set(), folder=tmp_path, log=lambda _: None) is None
    assert briefs.pick("measy", date(2026, 12, 9), set(), folder=tmp_path, log=lambda _: None).id \
        == "2026-12-09-measy.json"


def test_a_bad_brief_is_skipped_not_fatal(tmp_path):
    write(tmp_path, "2026-12-07-broken.json", "{not json")
    write(tmp_path, "no-date.json", {"account": "measy"})
    write(tmp_path, "2026-12-07-ok.json", {"account": "measy", "hooks": "one hook", "dishes": [1, "Pie"]})
    logs = []
    b = briefs.pick("measy", DAY, set(), folder=tmp_path, log=logs.append)
    assert (b.id, b.hooks, b.dishes) == ("2026-12-07-ok.json", ["one hook"], ["1", "Pie"])
    assert len(logs) == 2
    assert briefs.pick("measy", DAY, set(), folder=tmp_path / "missing") is None


def test_brief_goes_into_the_prompts():
    b = briefs.Brief("x.json", DAY, "measy", theme="Cosy pies", hooks=["POV: payday"], dishes=["Fish pie"],
                     notes="cheap")
    assert "Cosy pies" in b.for_dishes() and "Fish pie" in b.for_dishes() and "POV" not in b.for_dishes()
    assert "POV: payday" in b.for_hook() and "rules always win" in b.for_hook()
    assert briefs.Brief("y.json", DAY, "measy").for_hook() == ""


def test_store_names_are_matched_loosely():
    cfg = load_config()
    next(a for a in cfg["accounts"] if a["id"] == "mealswithmeasy").update(
        region="us", stores=["walmart", "aldius", "traderjoes"])       # an American account
    by = {a.id: a for a in accounts(cfg)}
    uk = load_stores(account_cfg(cfg, by["measy"]))
    us = load_stores(account_cfg(cfg, by["mealswithmeasy"]))

    def named(store, stores):
        s = briefs.store_for(briefs.Brief("x", DAY, "all", store=store), stores)
        return s.id if s else None
    assert named("Sainsbury's", uk) == "sainsburys"
    assert named("TESCO", uk) == "tesco"
    assert named("Trader Joe's", us) == "traderjoes"
    assert named("aldi-us", us) == "aldius"
    assert named("aldi", us) == "aldius"
    assert named("walmart", uk) is None
    assert named("", uk) is None


def test_only_sent_posts_use_up_a_brief():
    h = History([{"date": "2026-12-07", "status": SENT, "brief": "a.json"},
                 {"date": "2026-12-07", "status": "FAILED", "brief": "b.json"},
                 {"date": "2026-12-07", "status": SENT}])
    assert briefs.used(h) == {"a.json"}
