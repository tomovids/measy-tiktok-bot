"""A post that can't be made from new pictures is held: reused ones get restricted on TikTok."""
import argparse
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

import measybot.__main__ as m
from measybot import config, cover, fresh, notify, pipeline
from measybot.history import History
from measybot.openai_api import OpenAI, OpenAIError

NO_CREDIT = '{"error": {"message": "You have no credits remaining.", "type": "insufficient_quota"}}'


class Reply:
    def __init__(self, status=200, text=""):
        self.status_code, self.text = status, text

    def raise_for_status(self):
        assert self.status_code == 200


class NoCreditHttp:
    calls = 0

    def post(self, *a, **k):
        self.calls += 1
        return Reply(429, NO_CREDIT)


def no_credit_ai():
    return OpenAI("k", session=NoCreditHttp(), sleep=lambda s: pytest.fail("waited"), log=lambda *a: None)


@pytest.fixture
def measy(cfg):
    before = {k: getattr(config, k) for k in dir(config) if k.isupper()}
    yield m.switch(config.get_account(cfg, "measy"), cfg)
    for k, v in before.items():
        setattr(config, k, v)


def test_no_credit_is_recognised_and_not_retried():
    ai = no_credit_ai()
    with pytest.raises(OpenAIError) as e:
        ai.chat_json("x", "s", "u")
    assert e.value.no_credit and ai.http.calls == 1
    assert not OpenAIError("busy", 429, "rate limit reached").no_credit


def test_out_of_credit_holds_the_post_instead_of_using_library_photos(measy, tmp_path, monkeypatch):
    assert measy["cards"]["fresh_dishes"]
    monkeypatch.setattr(pipeline, "pick", lambda *a, **k: pytest.fail("used the recipe library"))
    with pytest.raises(pipeline.HeldPost) as e:
        pipeline.build_post(date(2026, 12, 28), measy, History(), tmp_path / "p", no_credit_ai(), log=lambda *a: None)
    assert e.value.no_credit and not (tmp_path / "p").exists()


def test_any_new_dish_failure_holds_the_post(measy, tmp_path, monkeypatch):
    monkeypatch.setattr(fresh, "make", lambda *a, **k: (_ for _ in ()).throw(ValueError("bad photo")))
    monkeypatch.setattr(pipeline, "pick", lambda *a, **k: pytest.fail("used the recipe library"))
    with pytest.raises(pipeline.HeldPost) as e:
        pipeline.build_post(date(2026, 12, 28), measy, History(), tmp_path / "p", no_credit_ai(), log=lambda *a: None)
    assert not e.value.no_credit


def test_an_old_cover_is_never_reused(measy, monkeypatch):
    monkeypatch.setattr(cover, "spare_background", lambda *a, **k: pytest.fail("reused a cover"))
    with pytest.raises(pipeline.HeldPost):
        pipeline._background(date(2026, 12, 28), "scene", measy, no_credit_ai(), lambda *a: None, reuse=False)


def test_held_post_keeps_earlier_ones_and_is_retried(measy, cfg, monkeypatch):
    broken = [True]

    def build_post(day, cfg, hist, folder, ai, **kw):
        if kw["index"] == 1 and broken[0]:
            raise pipeline.HeldPost("no credit", True)
        return {"date": day.isoformat(), "hook": f"h{kw['index']}", "store": "aldi"}

    monkeypatch.setattr(m, "build_post", build_post)
    monkeypatch.setattr(m, "openai_client", lambda required: None)
    monkeypatch.setattr(m, "local_now", lambda c: datetime(2026, 12, 28, 18, 0, tzinfo=ZoneInfo("Europe/London")))
    measy["schedule"] = {"post_times": ["06:30", "12:00", "16:00"], "build_ahead_minutes": 30, "timezone": "Europe/London"}
    acct = config.get_account(cfg, "measy")
    hists = {a.id: History() for a in config.accounts(cfg)}
    args, held = argparse.Namespace(date=None, force=False, again=False, slot=None), []
    assert [e["post"] for e in m.build_due(args, measy, acct, hists, held)] == ["2026-12-28-1"]
    assert len(held) == 1 and held[0][1].no_credit
    broken[0] = False
    assert [e["post"] for e in m.build_due(args, measy, acct, hists, held)] == ["2026-12-28-2", "2026-12-28-3"]


def test_one_alert_for_all_accounts_and_not_again_for_hours(monkeypatch):
    sent = []
    monkeypatch.setattr(notify, "send", lambda title, msg, **k: sent.append((title, msg)) or True)
    monkeypatch.setattr(notify, "sent_lately", lambda title: bool(sent))
    held = [("@a", pipeline.HeldPost("x", True)), ("@b", pipeline.HeldPost("x", True))]
    assert m.alert_held(held) is True and m.alert_held(held) is False
    assert len(sent) == 1 and "out of credit" in sent[0][0] and "@a, @b" in sent[0][1]


def test_sent_lately_reads_ntfy():
    class Http:
        def __init__(self, text): self.text = text
        def get(self, url, **k): return Reply(200, self.text)
    log = '{"event":"message","title":"Posts on hold"}\n{"event":"message","message":"hi"}\n'
    assert notify.sent_lately("Posts on hold", topic="t", http=Http(log)) is True
    assert notify.sent_lately("Other", topic="t", http=Http(log)) is False
    assert notify.sent_lately("Other", topic="t", http=Http("not json")) is None
    assert notify.sent_lately("Other", topic="") is None


def test_the_build_step_can_send_alerts():
    """The alert added on 14 Dec never went out: only the send step had the ntfy topic."""
    text = (config.ROOT / ".github/workflows/daily.yml").read_text(encoding="utf-8")
    step = text.split("- name: Build today's slides")[1].split("- name:")[0]
    assert "NTFY_TOPIC: ${{ secrets.NTFY_TOPIC }}" in step
