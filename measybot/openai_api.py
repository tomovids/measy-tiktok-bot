"""A small OpenAI client: one JSON chat call and one image call, with retries.

The writing (chat_json) can go to another OpenAI-compatible service instead, such as xAI's Grok
(config.toml [writer]). If that service fails, OpenAI writes it, so a post is never lost over it."""
from __future__ import annotations

import base64
import json
import time

import requests

API = "https://api.openai.com/v1"
RETRY_STATUS = {408, 409, 429, 500, 502, 503, 504}


class OpenAIError(Exception):
    def __init__(self, message: str, status: int | None = None, body: str = ""):
        super().__init__(message)
        self.status = status
        self.body = body

    @property
    def no_credit(self) -> bool:
        """The OpenAI account has run out of credit: nothing works until the owner adds some."""
        b = self.body.lower()
        return any(w in b for w in ("insufficient_quota", "no credits remaining", "billing_hard_limit"))

    @property
    def is_model_problem(self) -> bool:
        b = self.body.lower()
        return self.status in (400, 403, 404) and ("model" in b or "not found" in b)


class Writer:
    """Another OpenAI-compatible service that does the writing (e.g. Grok at https://api.x.ai/v1)."""
    def __init__(self, name: str, api: str, key: str, model: str):
        self.name, self.api, self.key, self.model = name, api.rstrip("/"), key, model


class OpenAI:
    def __init__(self, api_key: str, timeout: float = 180, retries: int = 3,
                 session: requests.Session | None = None, sleep=time.sleep,
                 writer: Writer | None = None, log=print):
        self.key = api_key
        self.writer = writer
        self.log = log
        self.timeout = timeout
        self.retries = retries
        self.http = session or requests.Session()
        self.sleep = sleep

    def _post(self, path: str, body: dict, api: str = API, key: str | None = None,
              name: str = "OpenAI") -> dict:
        last: Exception | None = None
        for attempt in range(self.retries):
            try:
                r = self.http.post(f"{api}{path}", json=body, timeout=self.timeout,
                                   headers={"Authorization": f"Bearer {key or self.key}"})
            except requests.RequestException as e:
                last = OpenAIError(f"Network error calling {name}: {e}")
            else:
                if r.status_code == 200:
                    return r.json()
                last = OpenAIError(f"{name} {path} failed ({r.status_code}): {r.text[:500]}",
                                   r.status_code, r.text)
                if r.status_code not in RETRY_STATUS or last.no_credit:
                    raise last
            if attempt < self.retries - 1:
                self.sleep([3, 10, 30][min(attempt, 2)])
        raise last  # type: ignore[misc]

    def chat_json(self, model: str | list[str], system: str, user: str) -> dict:
        """The writer's JSON answer. With a [writer] service set up, it writes; `model` (an OpenAI
        model, or a list tried in order) is the fallback if that service fails."""
        if self.writer:
            w = self.writer
            try:
                return self._chat(model=w.model, system=system, user=user, api=w.api, key=w.key,
                                  name=w.name)
            except OpenAIError as e:
                self.log(f"{w.name} couldn't write it ({str(e)[:200]}); OpenAI is writing it instead.")
        return self._chat_models(model, system, user)

    def _chat_models(self, model: str | list[str], system: str, user: str) -> dict:
        """Tries each OpenAI model in order, skipping ones OpenAI has retired or doesn't offer (a
        retired model must never quietly stop the new dishes). Remembers the first that works."""
        models = [model] if isinstance(model, str) else list(model)
        good = getattr(self, "_good_model", None)
        if good in models:
            models = [good] + [m for m in models if m != good]
        errors = []
        for m in models:
            try:
                out = self._chat(model=m, system=system, user=user)
            except OpenAIError as e:
                if e.is_model_problem and m != models[-1]:
                    errors.append(m)
                    self.log(f"OpenAI model {m} isn't available ({str(e)[:120]}); trying the next one.")
                    continue
                raise
            self._good_model = m
            return out
        raise OpenAIError("None of the text models worked: " + ", ".join(errors))

    def _chat(self, model: str, system: str, user: str, api: str = API, key: str | None = None,
              name: str = "OpenAI") -> dict:
        data = self._post("/chat/completions", {
            "model": model,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": user}],
            "response_format": {"type": "json_object"},
        }, api=api, key=key, name=name)
        text = data["choices"][0]["message"]["content"] or ""
        try:
            return json.loads(text)
        except json.JSONDecodeError as e:
            raise OpenAIError(f"{name} did not return JSON: {text[:300]}") from e

    def image(self, models: list[str], prompt: str, size: str, quality: str) -> tuple[bytes, str]:
        """Returns (image bytes, model used). Tries each model until one is available."""
        errors = []
        for model in models:
            try:
                data = self._post("/images/generations", {
                    "model": model, "prompt": prompt, "size": size, "quality": quality, "n": 1})
            except OpenAIError as e:
                if e.is_model_problem:
                    errors.append(f"{model}: {e}")
                    continue
                raise
            item = data["data"][0]
            if item.get("b64_json"):
                return base64.b64decode(item["b64_json"]), model
            if item.get("url"):
                r = self.http.get(item["url"], timeout=self.timeout)
                r.raise_for_status()
                return r.content, model
            raise OpenAIError(f"No image in the response from {model}.")
        raise OpenAIError("None of the image models worked:\n" + "\n".join(errors))
