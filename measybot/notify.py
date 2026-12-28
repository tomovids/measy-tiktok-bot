"""Phone notifications through ntfy (https://ntfy.sh): one when a draft reaches an account's TikTok
inbox, one when it doesn't. The channel ("topic") name is the GitHub secret NTFY_TOPIC, so it isn't in
this public repo; anyone subscribed to it in the free ntfy app gets the messages. No topic: no messages.
A notification that can't be delivered never stops a send.
"""
from __future__ import annotations

import json
import os

import requests

SERVER = "https://ntfy.sh"


def send(title: str, message: str, tags: str = "", priority: str = "default", log=print,
         topic: str | None = None, http=requests) -> bool:
    topic = topic if topic is not None else os.environ.get("NTFY_TOPIC", "").strip()
    if not topic:
        return False
    # HTTP headers must be plain text: emoji and other characters go in the message body only
    headers = {"Title": title.encode("ascii", "ignore").decode().strip() or "Measy bot",
               "Priority": priority}
    if tags:
        headers["Tags"] = tags
    try:
        r = http.post(f"{SERVER}/{topic}", data=message.encode("utf-8"), headers=headers, timeout=15)
        r.raise_for_status()
        return True
    except Exception as e:          # never lose a send over a notification
        log(f"Couldn't send the phone notification ({type(e).__name__}).")
        return False


def sent_lately(title: str, hours: int = 6, topic: str | None = None, http=requests) -> bool | None:
    """Whether this alert already went out in the last few hours (ntfy keeps messages for 12), so a
    problem that lasts days doesn't buzz the phone every half hour. None: can't tell (no topic, or
    ntfy didn't answer)."""
    topic = topic if topic is not None else os.environ.get("NTFY_TOPIC", "").strip()
    if not topic:
        return None
    try:
        r = http.get(f"{SERVER}/{topic}/json", params={"poll": "1", "since": f"{hours}h"}, timeout=15)
        r.raise_for_status()
        return any(json.loads(line).get("title") == title for line in r.text.splitlines() if line.strip())
    except Exception:
        return None
