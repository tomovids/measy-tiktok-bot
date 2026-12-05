"""Starts the draft check (daily.yml) at the right moments, for .github/workflows/ticker.yml.

GitHub's own schedule runs late or not at all, so the ticker job stays running and starts the bot
itself: [schedule] build_ahead_minutes before every account's post time (the draft is built, then
held until its time and sent), once more a few minutes later in case that start was lost, and
hourly in between to catch anything missed. Uses only the standard library (no pip install).

    python -m measybot.ticker [--minutes 330]
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import config

BACKUP_AFTER_MIN = 22         # second start, this long after the first (18 min before the time if 40 ahead)
CATCH_UP_MIN = 60             # hourly check in between
QUIET_AFTER_START_MIN = 45    # no hourly check this soon after a start at a post time


def build_moments(cfg: dict, start: datetime, end: datetime) -> list[datetime]:
    """UTC moments between start and end at which the bot should start for an upcoming post time."""
    out = set()
    for acct in config.accounts(cfg):
        if acct.overrides.get("paused"):
            continue
        acfg = config.account_cfg(cfg, acct)
        sch = acfg["schedule"]
        tz = ZoneInfo(sch["timezone"])
        ahead = timedelta(minutes=sch.get("build_ahead_minutes", 30))
        times = sch.get("post_times") or [sch["post_time"]]
        first = start.astimezone(tz).date() - timedelta(days=1)
        for d in range((end - start).days + 3):
            day = first + timedelta(days=d)
            for t in times:
                h, m = (int(x) for x in t.split(":"))
                at = datetime(day.year, day.month, day.day, h, m, tzinfo=tz).astimezone(timezone.utc)
                for moment in (at - ahead, at - ahead + timedelta(minutes=BACKUP_AFTER_MIN)):
                    if moment < at and start <= moment <= end:
                        out.add(moment)
    return sorted(out)


def plan(cfg: dict, start: datetime, minutes: int) -> list[tuple[datetime, str]]:
    """Every (moment, why) the ticker starts the bot in the next `minutes`."""
    end = start + timedelta(minutes=minutes)
    builds = build_moments(cfg, start, end)
    out = [(m, "post time") for m in builds]
    t = start
    while t <= end:
        if not any(timedelta(0) <= t - b < timedelta(minutes=QUIET_AFTER_START_MIN) for b in builds):
            out.append((t, "hourly check"))
        t += timedelta(minutes=CATCH_UP_MIN)
    return sorted(out)


def start_daily() -> None:
    r = subprocess.run(["gh", "workflow", "run", "daily.yml"], capture_output=True, text=True)
    print(("started the draft check" if r.returncode == 0 else f"couldn't start it: {r.stderr.strip()}"),
          flush=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=int, default=330)
    ap.add_argument("--dry-run", action="store_true", help="only print the plan")
    args = ap.parse_args(argv)
    cfg = config.load_config()
    now = datetime.now(timezone.utc)
    steps = plan(cfg, now, args.minutes)
    for moment, why in steps:
        print(f"{moment:%Y-%m-%d %H:%M} UTC  {why}", flush=True)
    if args.dry_run:
        return 0
    for moment, why in steps:
        wait = (moment - datetime.now(timezone.utc)).total_seconds()
        if wait > 0:
            time.sleep(wait)
        print(f"{datetime.now(timezone.utc):%H:%M} UTC ({why}): ", end="", flush=True)
        start_daily()
    return 0


if __name__ == "__main__":
    sys.exit(main())
