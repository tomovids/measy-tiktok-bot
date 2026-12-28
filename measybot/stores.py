"""Which supermarket a post is about (config.toml [[stores]]).

The recipe cards stay the same for every store; the hook, the cover's store front and the
hashtags change. Stores without `price_claims` get no £ claims in their hooks (the card prices
are Aldi prices). With plan "smart" (the default) each post's store is picked by results: stores
whose posts get more views (state/tuning.json, "store") come up more often, but every store keeps
a share so it's still being tested, and an account doesn't use the same store twice in a row.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

from . import config
from .history import History


@dataclass
class Store:
    id: str
    name: str
    sign: str
    words: list[str]
    hashtags: list[str] = field(default_factory=list)
    price_claims: bool = False
    weight: float = 1.0

    def mentioned_in(self, text: str) -> bool:
        t = text.lower()
        return any(w in t for w in self.words)


def load(cfg: dict) -> list[Store]:
    out = []
    region = cfg.get("region", {}).get("id", "uk")
    for s in cfg.get("stores", []):
        if s.get("region", "uk") != region:
            continue
        out.append(Store(id=s["id"], name=s["name"], sign=s["sign"],
                         words=[w.lower() for w in s.get("words", [s["name"]])],
                         hashtags=list(s.get("hashtags", [])), price_claims=s.get("price_claims", False),
                         weight=float(s.get("weight", 1))))
    return out or [default()]


def default() -> Store:
    return Store("aldi", "Aldi", "the blue Aldi logo sign with its yellow, orange and red border",
                 ["aldi"], ["#aldi", "#aldiuk", "#aldidinners"], True, 1.0)


def foreign() -> set[str]:
    """Ids of the stores outside the current account's region. An account that changed region (Meals with
    Measy, US to UK) mustn't learn wording or dishes from its old posts."""
    return {s["id"] for s in config.load_config().get("stores", []) if s.get("region", "uk") != config.REGION}


def by_id(cfg: dict, store_id: str) -> Store:
    return next((s for s in load(cfg) if s.id == store_id), default())


SMART_FLOOR = 0.12      # every store keeps at least this share of posts, so it keeps being tested


def smart_weights(stores: list[Store], mults: dict[str, float]) -> dict[str, float]:
    """Each store's chance: its view multiplier (relative to the others) squared, with a floor."""
    m = {s.id: float(mults.get(s.id, 1.0)) for s in stores}
    mean = sum(m.values()) / len(m)
    w = {k: (v / mean) ** 2 for k, v in m.items()}
    total = sum(w.values())
    w = {k: v / total for k, v in w.items()}
    floored: set[str] = set()
    while True:     # stores under the floor get exactly the floor; the rest share what's left
        low = {k for k, v in w.items() if k not in floored and v < SMART_FLOOR}
        if not low or len(floored | low) == len(w):
            break
        floored |= low
        rest = {k: v for k, v in w.items() if k not in floored}
        share = 1 - SMART_FLOOR * len(floored)
        total = sum(rest.values())
        w = {k: (SMART_FLOOR if k in floored else rest[k] / total * share) for k in w}
    return w


def choose(hist: History, cfg: dict, rng: random.Random, index: int = 0,
           taken: set[str] | frozenset = frozenset(), mults: dict[str, float] | None = None) -> Store:
    """The store for the day's post number `index` (0-based) from [store_rotation] plan.

    A fixed id gives that store. "smart": the [store_rotation] anchor store (Aldi) for its
    anchor_share of posts and never 3 posts in a row without it; the rest picked by results (`mults`: store id -> view multiplier
    from tuning): better stores more often, every store at least SMART_FLOOR of the time, never
    the store this account used last. "rotate" gives the next store in turn: the one whose last
    post is oldest, never-used first, from the stores the plan doesn't fix. `taken`: stores
    another account already posted about today, used only if nothing else is left.
    """
    stores = load(cfg)
    plan = cfg.get("store_rotation", {}).get("plan") or []
    entry = plan[index % len(plan)] if plan else "smart"
    if entry not in ("rotate", "smart"):
        return by_id(cfg, entry)
    fixed = {e for e in plan if e not in ("rotate", "smart")}
    stores = [s for s in stores if s.id not in fixed] or stores
    # scheduled posts only: test drafts never shift the rotation
    posts = sorted((p for p in hist.accepted() if not p.get("extra")),
                   key=lambda p: (p["date"], p.get("sent_at", "")))
    if entry == "smart":
        rot = cfg.get("store_rotation", {})
        anchor, share = rot.get("anchor"), float(rot.get("anchor_share", 0) or 0)
        if anchor and share > 0 and any(s.id == anchor for s in stores):
            # the anchor store (Aldi): its fixed share of posts, and never 3 posts in a row without it
            # (it may repeat, and other accounts posting it the same day doesn't matter)
            recent = [p.get("store", "aldi") for p in posts[-2:]]
            if rng.random() < share or (len(recent) == 2 and anchor not in recent):
                return by_id(cfg, anchor)
            stores = [s for s in stores if s.id != anchor] or stores
        pool = [s for s in stores if s.id not in taken] or stores
        if len(pool) > 2 and posts:
            pool = [s for s in pool if s.id != posts[-1].get("store")] or pool
        w = smart_weights(pool, mults or {})
        return rng.choices(pool, weights=[w[s.id] for s in pool])[0]
    last = {}
    for i, p in enumerate(posts):
        last[p.get("store", "aldi")] = i
    # the store used longest ago; ties go in config order, so the rotation is always the same
    return min(stores, key=lambda s: (s.id in taken, last.get(s.id, -1)))


def all_words(cfg: dict) -> set[str]:
    return {w for s in load(cfg) for w in s.words}
