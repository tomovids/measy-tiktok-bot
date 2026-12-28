"""TikTok performance tracking (state/stats.json).

Once a day: the account's followers / likes / post count, and every public post's views, likes,
comments and shares. Each post keeps daily snapshots for its first 14 days, so it can be scored
on its views at 3 days old (a fair comparison between old and new posts). Posts are matched back
to the bot's drafts (state/history.json) by their hook, which gives each one its supermarket,
theme, angle, time slot and dishes.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import median
from zoneinfo import ZoneInfo

from . import config
from .history import History

SCORE_AGE_H = 72          # posts are compared on their views at this age
KEEP_SNAPSHOTS_H = 14 * 24


def load(path: Path | None = None) -> dict:
    path = path or config.STATS_FILE
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"account": [], "videos": {}, "updated": None}


def save(stats: dict, path: Path | None = None) -> None:
    path = path or config.STATS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(stats, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (text or "").lower())


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9']+", (text or "").lower()))


def post_key(p: dict) -> str:
    return p.get("publish_id") or f"{p.get('date')}|{p.get('hook')}"


def match_post(video: dict, posts: list[dict], taken: set[str]) -> int | None:
    """Index of the bot post this TikTok post came from (its hook is in the title / caption)."""
    # A posted slideshow's title is replaced by its caption, so the caption is the best signature:
    # the bot's intro line, or most of its five dish names, or (if kept) the hook.
    text = (video.get("title") or "") + " " + (video.get("video_description") or "")
    nt = _norm(text)
    best, best_score = None, 0.0
    created = datetime.fromtimestamp(int(video.get("create_time") or 0), timezone.utc)
    for i, p in enumerate(posts):
        if post_key(p) in taken or not p.get("hook"):
            continue
        sent = p.get("sent_at") or p.get("built_at")
        if sent:
            try:
                if created < datetime.fromisoformat(sent).astimezone(timezone.utc) - timedelta(hours=1):
                    continue          # posted before this draft existed
            except ValueError:
                pass
        intro = (p.get("caption") or "").split("\n")[0]
        if len(_norm(intro)) >= 20 and _norm(intro)[:80] in nt:
            return i
        dishes = [d for d in (p.get("dishes") or []) if len(_norm(d)) >= 8]
        if dishes and sum(1 for d in dishes if _norm(d) in nt) >= min(3, len(dishes)):
            return i
        hook = p["hook"]
        if _norm(hook) and _norm(hook) in nt:
            return i
        hw, tw = _words(hook), _words(video.get("title") or "")
        if hw and tw:
            score = len(hw & tw) / len(hw | tw)
            if score > best_score:
                best, best_score = i, score
    return best if best_score >= 0.7 else None


def post_meta(p: dict) -> dict:
    theme = p.get("theme") or {}
    groups = p.get("groups") or []
    return {"date": p.get("date"), "hook": p.get("hook"), "subline": p.get("subline"),
            "store": p.get("store", "aldi"), "collection": theme.get("collection"),
            "angle": theme.get("angle"), "slot": p.get("slot"), "groups": groups,
            "lead": groups[0] if groups else None, "dishes": p.get("dishes") or [],
            "hook_score": p.get("hook_score"), "extra": bool(p.get("extra"))}


def update(stats: dict, account: dict, videos: list[dict], hist: History, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    today = now.date().isoformat()
    total_views = sum(int(v.get("view_count") or 0) for v in videos)
    acc = {"date": today, "followers": account.get("follower_count"), "likes": account.get("likes_count"),
           "videos": account.get("video_count"), "total_views": total_views}
    stats["account"] = [a for a in stats.get("account", []) if a["date"] != today] + [acc]

    posts = sorted((p for p in hist.accepted() if p.get("hook")), key=lambda p: (p["date"], p.get("sent_at", "")))
    known = stats.setdefault("videos", {})
    taken = {v["post_key"] for v in known.values() if v.get("post_key")}
    for v in videos:
        vid = str(v["id"])
        rec = known.setdefault(vid, {"id": vid, "snapshots": []})
        created = datetime.fromtimestamp(int(v.get("create_time") or 0), timezone.utc)
        rec.update({"posted": created.isoformat(timespec="minutes"), "title": v.get("title") or "",
                    "description": v.get("video_description") or "", "share_url": v.get("share_url"),
                    "cover": v.get("cover_image_url"), "duration": v.get("duration")})
        age_h = (now - created).total_seconds() / 3600
        snap = {"at": now.isoformat(timespec="minutes"), "age_h": round(age_h, 1),
                "views": int(v.get("view_count") or 0), "likes": int(v.get("like_count") or 0),
                "comments": int(v.get("comment_count") or 0), "shares": int(v.get("share_count") or 0)}
        rec["latest"] = snap
        if age_h <= KEEP_SNAPSHOTS_H or not rec["snapshots"]:
            rec["snapshots"] = [s for s in rec["snapshots"] if s["at"][:10] != today] + [snap]
        if rec.get("post") is None:
            i = match_post(v, posts, taken)
            if i is not None:
                rec["post_key"] = post_key(posts[i])
                rec["post"] = post_meta(posts[i])
                taken.add(rec["post_key"])
    stats["updated"] = now.isoformat(timespec="minutes")
    return stats


def views_at(rec: dict, age_h: float = SCORE_AGE_H) -> float | None:
    """Views when the post was `age_h` hours old (interpolated); None if it's younger than that."""
    snaps = sorted(rec.get("snapshots", []), key=lambda s: s["age_h"])
    latest = rec.get("latest")
    if not latest or latest["age_h"] < age_h:
        return None
    before = [s for s in snaps if s["age_h"] <= age_h]
    after = [s for s in snaps if s["age_h"] >= age_h]
    if before and after:
        a, b = before[-1], after[0]
        if b["age_h"] == a["age_h"]:
            return float(a["views"])
        t = (age_h - a["age_h"]) / (b["age_h"] - a["age_h"])
        return a["views"] + t * (b["views"] - a["views"])
    if after:          # first seen when already older than age_h: best we have
        return float(after[0]["views"])
    return float(latest["views"])


def engagement(snap: dict) -> float | None:
    v = snap.get("views") or 0
    return (snap.get("likes", 0) + snap.get("comments", 0) + snap.get("shares", 0)) / v if v else None


def scored_posts(stats: dict) -> list[dict]:
    """Bot posts old enough to score, with their score ratio vs the median of recent posts."""
    rows = []
    for rec in stats.get("videos", {}).values():
        if not rec.get("post"):
            continue
        v72 = views_at(rec)
        if v72 is None:
            continue
        rows.append({**rec["post"], "id": rec["id"], "posted": rec["posted"], "views72": v72,
                     "views": rec["latest"]["views"], "engagement": engagement(rec["latest"]),
                     "share_url": rec.get("share_url"), "cover": rec.get("cover")})
    rows.sort(key=lambda r: r["posted"])
    recent = [r["views72"] for r in rows[-30:]]
    base = median(recent) if recent else 0
    for r in rows:
        r["ratio"] = (r["views72"] / base) if base else 1.0
    return rows


def local_hour(iso: str, tz: str = "Europe/London") -> int:
    return datetime.fromisoformat(iso).astimezone(ZoneInfo(tz)).hour


# ---- the account's winners, the bot's posts and hand-made ones ----------------------------------

HOOK_LINE = re.compile(r"((?:an? )?(?:full week|\d+)\b[^.!?\n#*]*?\b(?:dinners?|meals?)\b"
                       r"[^.!?\n#*\U0001F300-\U0001FAFF]{0,70})", re.I)
DISH_SPLIT = re.compile(r"[*•\n]|\b\d\.\s|[\U0001F300-\U0001FAFF☀-➿]+")
NOT_A_DISH = re.compile(r"SAVE|#|\?|!|Measy|Aldi|Tesco|Lidl|Asda|Sainsbury|Walmart|Trader|NEED|Which|Cheap|Easy|Budget")


def caption_dishes(text: str) -> list[str]:
    """Dish names listed in a caption ("* Lemon Pepper Chicken Couscous 🍋", "1. Sticky Beef Noodles")."""
    out = []
    for chunk in DISH_SPLIT.split(text or ""):
        c = chunk.strip(" -–—,:")
        words = c.split()
        caps = sum(w[0].isupper() for w in words if w[0].isalpha())
        if 2 <= len(words) <= 7 and caps >= len(words) - 1 and not NOT_A_DISH.search(c):
            out.append(c)
    return out


def winners(st: dict, n: int = 10, days: int = 180, now: datetime | None = None,
            skip_stores: set[str] | frozenset = frozenset()) -> list[dict]:
    """The most-viewed posts of the last `days`, whoever made them (the hand-made posts from before
    the bot, with up to 2M views, and the uploader's count too): {"views", "hook", "subline",
    "dishes", "bot"}. A hand-made post's hook is the "5 ... dinners" line of its caption (None if it
    has none). Bot posts about `skip_stores` are left out."""
    now = now or datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=days)).isoformat()
    vids = [v for v in st.get("videos", {}).values() if (v.get("posted") or "") >= cutoff and v.get("latest")
            and (v.get("post") or {}).get("store") not in skip_stores]
    out = []
    for v in sorted(vids, key=lambda v: -v["latest"]["views"])[:n]:
        p = v.get("post")
        if p:
            out.append({"views": v["latest"]["views"], "hook": p.get("hook"), "subline": p.get("subline") or "",
                        "dishes": p.get("dishes") or [], "bot": True})
        else:
            text = v.get("title") or v.get("description") or ""
            m = HOOK_LINE.search(text)
            hook = m.group(1) if m else None
            if hook and text[m.end():m.end() + 1].isalpha():
                hook = hook.rsplit(" ", 1)[0]          # cut off mid-word: drop the partial word
            out.append({"views": v["latest"]["views"], "hook": hook.strip(" :,;-—") if hook else None, "subline": "",
                        "dishes": caption_dishes(text), "bot": False})
    return out
