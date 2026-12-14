from measybot.openai_api import OpenAI, OpenAIError


class Fake(OpenAI):
    def __init__(self, dead):
        super().__init__("k", log=lambda *a: None)
        self.dead, self.calls = dead, []

    def _chat(self, model, system, user, **kw):
        self.calls.append(model)
        if model in self.dead:
            raise OpenAIError("gone", 404, '{"error": {"message": "The model `x` has been deprecated"}}')
        return {"model": model}


def test_retired_model_falls_through_to_the_next():
    c = Fake({"old"})
    assert c.chat_json(["old", "new"], "s", "u") == {"model": "new"}
    c.calls.clear()
    assert c.chat_json(["old", "new"], "s", "u") == {"model": "new"} and c.calls == ["new"]


def test_a_single_model_string_still_works():
    assert Fake(set()).chat_json("only", "s", "u") == {"model": "only"}


def test_all_retired_raises():
    import pytest
    with pytest.raises(OpenAIError):
        Fake({"a", "b"}).chat_json(["a", "b"], "s", "u")
