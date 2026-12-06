"""Briefs from the Grok Bot researcher (config.toml [briefs]).

Grok writes briefs into a separate public repo (tomovids/measy-briefs), one JSON file each:

    briefs/2026-12-07-measy.json
    {"account": "measy", "theme": "...", "hooks": ["..."], "dishes": ["..."],
     "store": "tesco", "notes": "..."}

account is an account id or "all". Every field but account is optional. The workflow clones that
repo into .briefs/ before building. Each post takes the oldest unused brief for its account that is
live (from the date in its file name for [briefs] live_days days); each account uses a brief once.
No brief: the bot picks everything itself as before. A brief that can't be read is skipped, never
stopping a post. What each post used is in the account's history.json ("brief"), which Grok can read.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

DIR = Path(".briefs") / "briefs"
NAME = re.compile(r"^(\d{4}-\d{2}-\d{2})[-_.]?.*\.json$")
MAX_TEXT = 300      # characters per field
MAX_ITEMS = 10      # hooks / dishes


@dataclass
class Brief:
    id: str                     # the file name
    day: date
    account: str
    theme: str = ""
    hooks: list[str] = field(default_factory=list)
    dishes: list[str] = field(default_factory=list)
    store: str = ""
    notes: str = ""

    def for_dishes(self) -> str:
        """For the prompt that invents the dishes."""
        lines = []
        if self.theme:
            lines.append(f"Theme for this post: {self.theme}")
        if self.dishes:
            lines.append("Dish ideas (use these, or dishes very like them, as long as they fit every rule "
                         "below): " + "; ".join(self.dishes))
        if self.notes:
            lines.append(f"Notes: {self.notes}")
        return self._wrap(lines)

    def for_hook(self) -> str:
        """For the prompt that writes the hook."""
        lines = []
        if self.theme:
            lines.append(f"Theme for this post (it overrides the theme above): {self.theme}")
        if self.hooks:
            lines.append("Hook ideas (write candidates on these angles, or use the strongest as written, "
                         "as long as each still follows every rule): " + " | ".join(self.hooks))
        if self.notes:
            lines.append(f"Notes: {self.notes}")
        return self._wrap(lines)

    @staticmethod
    def _wrap(lines: list[str]) -> str:
        if not lines:
            return ""
        return ("\n\nThis post's brief from the trend research (follow it where it fits the rules; the "
                "rules always win):\n" + "\n".join(f"- {line}" for line in lines))


def _text(v) -> str:
    return " ".join(str(v).split())[:MAX_TEXT] if isinstance(v, (str, int, float)) else ""


def _items(v) -> list[str]:
    if isinstance(v, str):
        v = [v]
    if not isinstance(v, list):
        return []
    return [t for t in (_text(x) for x in v[:MAX_ITEMS]) if t]


def read(path: Path) -> Brief:
    m = NAME.match(path.name)
    if not m:
        raise ValueError("the file name must start with the date, like 2026-12-07-measy.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("not a JSON object")
    account = _text(data.get("account")).lower() or "all"
    return Brief(id=path.name, day=date.fromisoformat(m.group(1)), account=account,
                 theme=_text(data.get("theme")), hooks=_items(data.get("hooks")),
                 dishes=_items(data.get("dishes")), store=_text(data.get("store")),
                 notes=_text(data.get("notes")))


def pick(account: str, day: date, used: set[str], cfg: dict | None = None, folder: Path | None = None,
         log=print) -> Brief | None:
    """The brief this account's next post follows, or None."""
    b = (cfg or {}).get("briefs", {})
    if b and not b.get("enabled", True):
        return None
    folder = folder or DIR
    if not folder.is_dir():
        return None
    live = timedelta(days=b.get("live_days", 3))
    found = []
    for path in sorted(folder.glob("*.json")):
        if path.name in used:
            continue
        try:
            brief = read(path)
        except (OSError, ValueError) as e:
            log(f"Skipping brief {path.name}: {e}")
            continue
        if brief.account in (account, "all") and brief.day <= day < brief.day + live:
            found.append(brief)
    return min(found, key=lambda br: (br.day, br.id)) if found else None


def used(hist) -> set[str]:
    """Briefs this account's sent posts followed (a draft that never reached TikTok doesn't use one up)."""
    return {p["brief"] for p in hist.accepted() if p.get("brief")}


def _key(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def store_for(brief: Brief, stores: list):
    """The account's store the brief names ("tesco", "Trader Joe's", "aldi-us"...), or None."""
    want = _key(brief.store)
    if not want:
        return None
    for s in stores:
        if want in (_key(s.id), _key(s.name)) or _key(s.id) == want + "us":
            return s
    return None
