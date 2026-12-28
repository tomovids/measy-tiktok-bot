"""Builds one day's post, and sends a built post to TikTok drafts."""
from __future__ import annotations

import random
import time
from datetime import date, datetime, timezone
from pathlib import Path

from . import briefs, catalogue, cover, fresh, stage, stats, stores, tags, themes, tokens, tuning, writer
from .history import History
from .openai_api import OpenAI, OpenAIError
from .picker import pick
from .tiktok import TikTok, TikTokError, wait_for_urls


class HeldPost(Exception):
    """The post can't be made from new pictures, so it isn't made at all. Reused library photos and
    covers are what TikTok marks "unoriginal" and ineligible for the For You feed (Nov and Dec 2026)."""
    def __init__(self, reason: str, no_credit: bool = False):
        super().__init__(reason)
        self.no_credit = no_credit


def _held(what: str, e: Exception) -> HeldPost:
    return HeldPost(f"{what} failed ({type(e).__name__}: {str(e)[:300]})", getattr(e, "no_credit", False))


def build_post(day: date, cfg: dict, hist: History, folder: Path, ai: OpenAI | None,
               ai_image: bool = True, keep_spares: bool = True, save_background: bool = False,
               log=print, extra: bool = False, slot: str = "morning", index: int = 0,
               others: list[History] | None = None) -> dict:
    """`others`: the other accounts' histories, so this account avoids the dishes they posted
    today or yesterday and anything close to their recent hooks.

    With [cards] fresh_dishes on, raises HeldPost when the new dishes, their photos or the cover can't
    be made: a post never falls back to pictures that were posted before."""
    acct = cfg.get("account", {})
    seed = f"{day}/{slot}" + ("" if acct.get("primary", True) else f"/{acct.get('id')}") + ("/extra" if extra else "")
    avoid: dict[str, int] = {}          # dish -> days since another account posted it
    other_hooks = []
    taken = set()                        # stores another account posted about today
    for h in others or []:
        for p in h.accepted():
            ago = (day - date.fromisoformat(p["date"])).days
            if ago == 0 and not acct.get("primary", True) and p.get("store"):
                taken.add(p["store"])
            if 0 <= ago <= 1:
                for g in p.get("groups") or []:
                    avoid[g] = min(ago, avoid.get(g, ago))
        other_hooks += h.recent_hooks(30)
    store = stores.choose(hist, cfg, random.Random(f"{seed}/store"), index, taken, tuning.store_mults())
    brief = briefs.pick(acct.get("id", "measy"), day, briefs.used(hist), cfg, log=log)
    if brief:
        log(f"Following brief {brief.id}" + (f": {brief.theme}" if brief.theme else ""))
        if brief.store:
            named = briefs.store_for(brief, stores.load(cfg))
            if named:
                store = named
            else:
                log(f"  The brief's store '{brief.store}' isn't one of this account's; keeping {store.name}.")
    dish_tags = tags.all_tags()
    boost = tuning.for_post(random.Random(f"{seed}/tune"))
    theme = themes.choose(day, slot, hist, dish_tags, cfg, random.Random(f"{seed}/theme"), boost=boost,
                          avoid=avoid, price_ok=store.price_claims and cfg["region"]["id"] == "uk")
    log(f"Store: {store.name}. Theme: 5 {theme.label} / {theme.angle_text.replace('{store}', store.name)}")
    lead_mult = boost.get("lead", {})
    lead = {g: tags.crave_score(t) + 4 * (lead_mult.get(g, 1.0) - 1) for g, t in dish_tags.items()}
    log("Tuning: " + ("on (doubling down on what performs)" if boost else "off / exploring this post"))
    recipes = None
    if cfg["cards"].get("fresh_dishes") and ai is not None and ai_image:
        try:
            loved = [d for w in stats.winners(stats.load(), skip_stores=stores.foreign()) for d in w["dishes"]]
            recipes = fresh.make(ai, cfg, f"5 {store.name} {theme.label}", store,
                                 fresh.posted_dishes([hist, *(others or [])]), seed, log, loved=loved,
                                 brief=brief.for_dishes() if brief else "")
        except Exception as e:      # the library's photos have been posted before: hold the post
            raise _held("Making new dishes", e) from e
    if recipes is None:
        recipes = pick(catalogue.load_recipes(), hist, day, cfg, random.Random(f"{seed}/picker"),
                       allowed=theme.groups, caps_off=theme.caps_off, lead=lead, avoid=avoid)
    log("Recipes: " + "; ".join(r.dish for r in recipes))

    used = {p["hook"] for p in hist.accepted() if p.get("hook")} | set(other_hooks)
    words = writer.write(recipes, hist.recent_hooks(60) + other_hooks, cfg, ai, random.Random(f"{seed}/words"),
                         log, day=day, theme=theme, used=used, slot=slot, store=store,
                         brief=brief.for_hook() if brief else "")
    log(f"Hook ({words.source}{f', score {words.score}' if words.score else ''}): {words.hook}"
        + (f"  /  {words.subline}" if words.subline else ""))
    caption = writer.caption(words, recipes, cfg, theme, random.Random(f"{seed}/caption"), store)
    words.scene = cover.pick_scene(cfg, random.Random(f"{seed}/scene"))

    background, model, source = _background(day, words.scene, cfg, ai if ai_image else None, log, store,
                                            reuse=not cfg["cards"].get("fresh_dishes"))
    if source == "generated" and keep_spares:
        cover.keep_background(background, day, store=store.id)
    sign = cover.find_sign(background, store.id) if source != "placeholder" else None
    slide = cover.render(background, words.hook, words.subline, cfg, random.Random(f"{seed}/cover"),
                         avoid=sign)

    shop = _shop_slide(recipes, store, log)
    promo = hist.next_promo(catalogue.promo_files())          # the app promo is always the last slide
    meta = {"scene": words.scene, "background": source, "image_model": model, "sign": sign, "extra": extra,
            "slot": slot, "store": store.id, "brief": brief.id if brief else None,
            "theme": theme.record(), "question": words.question,
            "tuned": bool(boost), "fresh_dishes": recipes[0].group.startswith("new-"),
            "hook_score": words.score,
            "hook_candidates": words.candidates,
            "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    post = stage.stage(folder, day, slide, recipes, promo, words, caption, meta, shop=shop)
    if all(r.file.startswith("card:") for r in recipes):
        problem = stage.size_problem([folder / Path(s).name for s in post["slides"]])
        if problem:          # a slide of another shape shows with bars or cut off
            raise RuntimeError(f"Built a post whose slides aren't all full screen: {problem}")
    problem = stage.slide_problem(folder / Path(post["slides"][-1]).name, catalogue.promo_files())
    if problem:          # every post must end with the app promo
        raise RuntimeError(f"Built a post without the app promo at the end: {problem}")
    if save_background:
        background.save(folder / "background.jpg", "JPEG", quality=90)
    log(f"Built {len(post['slides'])} slides in {folder}")
    return post


def _shop_slide(recipes, store, log):
    """The "this week's shop" slide before the promo, drawn from this post's dishes (None: skip it)."""
    if not all(r.file.startswith("card:") for r in recipes):
        return None
    from .card import load_card, render_shop
    try:
        return render_shop([load_card(r.file) for r in recipes], store.name)
    except (OSError, KeyError, ValueError) as e:
        log(f"Couldn't draw the shop slide ({e}); leaving it out.")
        return None


def _background(day: date, scene: str, cfg: dict, ai: OpenAI | None, log, store=None, reuse: bool = True):
    if ai is None:
        return cover.placeholder_background(day.isoformat()), "", "placeholder"
    try:
        img, model = cover.generate_background(ai, scene, cfg, store, log=log)
        log(f"Cover background generated with {model}")
        return img, model, "generated"
    except OpenAIError as e:
        if not reuse:
            raise _held("Making a new cover", e) from e
        spare = cover.spare_background(random.Random(f"{day}/spare"), store=store.id if store else "aldi")
        if spare is None:
            raise
        log(f"Image generation failed ({e}); reusing a saved background.")
        return spare, "", "spare"


# TikTok's own hiccups: it says the draft was NOT made, and the same slides work a minute later
TRY_AGAIN = {"photo_pull_failed", "internal", "internal_error"}
SEND_WAITS = (45, 120)          # seconds before the second and third try


def send_post(post: dict, cfg: dict, hist: History, tt: TikTok, token_key: str, log=print,
              wait_pages=wait_for_urls, sleep=time.sleep) -> str:
    t = cfg["tiktok"]
    urls = [t["pages_base_url"].rstrip("/") + "/" + s for s in post["slides"]]
    record = {k: v for k, v in post.items() if k != "slides"}
    record["urls"] = urls
    problem = stage.promo_problem(post)
    if problem:          # never send a post that doesn't end with the app promo
        raise TikTokError(f"Not sent: every post must end with the app promo, but {problem}.")
    try:
        wait_pages(urls, log=log)
        login = tokens.load(token_key)
        login = tt.refresh(login)
        tokens.save(login, token_key)
        days_left = (login["refresh_expires_at"] - time.time()) / 86400
        if days_left < 30:
            log(f"Heads up: the TikTok login runs out in {days_left:.0f} days. "
                f"Run `python -m measybot authorize` again soon.")
        for wait in (*SEND_WAITS, None):
            try:
                publish_id = tt.send_photo_draft(login["access_token"], urls, post["title"], post["caption"],
                                                 t.get("ai_generated", True), log)
                record["publish_id"] = publish_id
                log(f"Sent to TikTok (publish id {publish_id}); waiting for it to reach your inbox...")
                record["status"] = tt.wait_until_sent(login["access_token"], publish_id, log=log)
                break
            except TikTokError as e:
                if e.code not in TRY_AGAIN or wait is None:
                    raise
                log(f"TikTok couldn't make the draft ({e.code}); trying again in {wait} seconds.")
                sleep(wait)
    except (TikTokError, tokens.TokenError) as e:
        record["status"] = "FAILED"
        record["error"] = str(e)
        raise
    finally:
        record["sent_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        hist.add(record)
        hist.save()
    log("Done: the slideshow is in your TikTok inbox. Open the notification, add a sound and post.")
    return record["status"]
