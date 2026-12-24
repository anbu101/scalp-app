# backend/app/jobs/calendar_watch.py
# ── MARKET_CLOCK_20261224 ── (DEF-244)
# ============================================================================
# The NSE publishes next year's trading holidays in the second half of
# December. Until they are in the app, every weekday of the new year counts as
# a trading day, and a weekly expiry that falls on a holiday is worked out one
# session too late: the strategies look for a contract that does not exist.
# For 2027 nothing said so; the first such week was Republic Day (26 Jan).
#
#   * from 10 December, no holiday known for NEXT year → a reminder, at most
#     once a week
#   * no holiday known for THIS year                   → an alert, once a day
#
# "Known" = market_hours.holiday_dates(): the built-in list and the dates added
# in ~/.scalp-app/state/nse_holidays.json.
#
# Admin machines only (the licence decides): bell + the Telegram chats that take
# Personal Alerts. No scheduler of its own: broker_session_watch_job, which runs
# every 2 min from 08:30 on every trading day, calls tick(). The last alert is
# kept in state/calendar_watch.json, so a restart does not repeat it.
# ============================================================================
from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Optional, Tuple

REMIND_FROM = (12, 10)                       # month, day
EVERY_DAYS = {"next_year": 7, "this_year": 1}
_CHECKED = [None]                            # the day this run of the app has already looked at


def _audit(msg: str) -> None:
    try:
        from app.event_bus.audit_logger import write_audit_log
        write_audit_log(f"[CALENDAR] {msg}")
    except Exception:
        pass


def is_admin() -> bool:
    """The licence decides, and an unreadable licence is not an admin."""
    try:
        from app.license import license_state
        return license_state.ui_level() == "admin"
    except Exception:
        return False


def _state_file() -> Path:
    from app.utils.app_paths import STATE_DIR
    return Path(STATE_DIR) / "calendar_watch.json"


def missing(today: date, holidays) -> Optional[Tuple[str, int]]:
    """("this_year", 2027), ("next_year", 2028) or None when the list covers what it must on `today`."""
    years = {d.year for d in holidays}
    if today.year not in years:
        return "this_year", today.year
    if (today.month, today.day) >= REMIND_FROM and today.year + 1 not in years:
        return "next_year", today.year + 1
    return None


def message(kind: str, year: int) -> str:
    wrong = ("a weekly expiry that falls on a holiday is worked out wrongly, and the strategies then look for a contract "
             "that does not exist")
    todo = (f"What to do: Update the app to a version that has the {year} holidays, or add the dates to "
            f"~/.scalp-app/state/nse_holidays.json, written as " + '{"holidays": ["' + f"{year}-01-26" + '"]}.')
    if kind == "this_year":
        return (f"The app has no market holidays for {year}. It treats every weekday as a trading day: {wrong}. {todo} "
                "This alert comes once a day until the dates are there.")
    return (f"The app has no market holidays for {year} yet. From 1 January it would treat every weekday as a trading day: "
            f"{wrong}. {todo} This reminder comes once a week until the dates are there.")


def _due(kind: str, year: int, today: date) -> bool:
    """Not yet said within its period. A missing or damaged note, or one from the future, counts as not said."""
    try:
        last = json.loads(_state_file().read_text(encoding="utf-8"))
        if (last["kind"], last["year"]) != (kind, year):
            return True
        return not 0 <= (today - date.fromisoformat(last["day"])).days < EVERY_DAYS[kind]
    except Exception:
        return True


def _note(kind: str, year: int, today: date) -> None:
    try:
        p = _state_file()
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps({"kind": kind, "year": year, "day": today.isoformat()}), encoding="utf-8")
        tmp.replace(p)
    except Exception as e:
        _audit(f"[WARN] could not note today's reminder: {e!r}")


def tick(today: date) -> Optional[str]:
    """One look a day, on an admin machine. -> the message sent, or None. Never raises."""
    try:
        if _CHECKED[0] == today or not is_admin():     # not an admin (yet): the licence may still be loading
            return None
        _CHECKED[0] = today
        from app.utils.market_hours import holiday_dates
        gap = missing(today, holiday_dates())
        if gap is None or not _due(*gap, today):
            return None
        text = message(*gap)
        _audit(f"[WARN] {text}")
        _note(*gap, today)
        try:
            from app.event_bus.inapp_events import record_alert
            record_alert("MARKET_CALENDAR", text, severity="warning")
        except Exception:
            pass
        from app.api.telegram_api import notify_system_alert
        notify_system_alert({"title": "MARKET HOLIDAYS", "emoji": "📅", "severity": "warning", "message": text,
                             "personal": True})
        return text
    except Exception as e:
        _audit(f"[ERROR] holiday check: {e!r}")
        return None
