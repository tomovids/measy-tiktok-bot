import json

from measybot import __main__ as m
from measybot.config import load_config
from measybot.openai_api import OpenAI, Writer


class Resp:
    def __init__(self, status, payload):
        self.status_code = status
        self._payload = payload
        self.text = json.dumps(payload)

    def json(self):
        return self._payload


def answer(obj):
    return Resp(200, {"choices": [{"message": {"content": json.dumps(obj)}}]})


class Session:
    def __init__(self, replies):
        self.replies = replies          # url prefix -> Resp
        self.calls = []

    def post(self, url, json=None, timeout=None, headers=None):
        self.calls.append((url, json["model"], headers["Authorization"]))
        for prefix, r in self.replies.items():
            if url.startswith(prefix):
                return r
        raise AssertionError(url)


GROK = Writer("Grok", "https://api.x.ai/v1", "xai-key", "grok-4.7")


def test_grok_writes_when_set_up():
    s = Session({"https://api.x.ai/v1": answer({"hook": "from grok"})})
    ai = OpenAI("oa-key", session=s, sleep=lambda _: None, writer=GROK, log=lambda _: None)
    assert ai.chat_json("gpt-5-mini", "sys", "user") == {"hook": "from grok"}
    assert s.calls == [("https://api.x.ai/v1/chat/completions", "grok-4.7", "Bearer xai-key")]


def test_openai_writes_if_grok_fails():
    s = Session({"https://api.x.ai/v1": Resp(500, {"error": "down"}),
                 "https://api.openai.com/v1": answer({"hook": "from openai"})})
    logs = []
    ai = OpenAI("oa-key", session=s, sleep=lambda _: None, writer=GROK, log=logs.append)
    assert ai.chat_json("gpt-5-mini", "sys", "user") == {"hook": "from openai"}
    assert s.calls[-1] == ("https://api.openai.com/v1/chat/completions", "gpt-5-mini", "Bearer oa-key")
    assert any("OpenAI is writing it instead" in line for line in logs)


def test_photos_stay_with_openai():
    s = Session({"https://api.openai.com/v1": Resp(200, {"data": [{"b64_json": "aGk="}]})})
    ai = OpenAI("oa-key", session=s, sleep=lambda _: None, writer=GROK)
    assert ai.image(["gpt-image-2"], "p", "1024x1536", "medium") == (b"hi", "gpt-image-2")
    assert s.calls[0][0].startswith("https://api.openai.com/v1/images")


def test_grok_is_the_writer_only_with_its_key(monkeypatch):
    cfg = load_config()
    assert cfg["writer"]["provider"] == "grok"
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    monkeypatch.setattr(m, "secret", lambda name, required=True: None)
    assert m.writer_service(cfg) is None
    monkeypatch.setattr(m, "secret", lambda name, required=True: "k" if name == "XAI_API_KEY" else None)
    w = m.writer_service(cfg)
    assert (w.api, w.model, w.key) == ("https://api.x.ai/v1", "grok-4.7", "k")
    assert m.writer_service({**cfg, "writer": {"provider": "openai"}}) is None
