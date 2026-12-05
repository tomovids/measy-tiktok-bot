"""Phone notifications through ntfy (https://ntfy.sh): one when a draft reaches an account's TikTok
inbox, one when it doesn't. The channel ("topic") name is the GitHub secret NTFY_TOPIC, so it isn't in
this public repo; anyone subscribed to it in the free ntfy app gets the messages. No topic: no messages.
A notification that can't be delivered never stops a send.
"""
from __future__ import annotations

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
