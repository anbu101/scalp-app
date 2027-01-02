# backend/app/risk/unread_settings.py
#
# ── ONE_READ_20270101 ── (TD-451; DEF-461, DEF-463, DEF-464) A strategy's settings file that is there and cannot be read: too many
# open files, a disk fault, a damaged file.
#
# load_strategy_config() then gives the app's built-in settings without a word: PAPER, 10 lots for most strategies, every switch on.
# That will do for a panel. A new trade goes by ONE reading, for LIVE or Paper and for its size, and by none that failed:
# settings_to_trade(). None = no trade on this signal.
#
# What is said about it (left_out): not at once, but from a thread of its own, as soon as the file can be read again, or after a
# minute. WHY: only the file says whether real money was meant (LIVE goes to the phone, PAPER to the bell, OFF is told nothing), and
# with too many open files the app cannot reach Telegram either. So a short fault is one message, and a long one is two: that the
# settings cannot be read, and that they can be read again.
from __future__ import annotations

import threading
import time
from typing import Dict, List, Optional

from app.risk.execution_modes import LIVE, OFF, PAPER, PAPER_LIVE, normalize

TELL_S, LOOK_S, LATER_S = 60.0, 2.0, 30.0      # said after so long; the file is looked at so often until then, and after it

_sleep, _clock = time.sleep, time.monotonic    # (tests)
_lock = threading.Lock()
_telling: Dict[str, List[str]] = {}            # strategy -> the trades that were left out, while a thread is there that will say it


def _spawn(fn, name: str) -> None:
    threading.Thread(target=fn, name=name, daemon=True).start()


def _read(strategy_id: str) -> Optional[dict]:
    from app.config.strategy_loader import load_strategy_config_ex
    try:
        cfg, unread = load_strategy_config_ex(strategy_id)
        return None if unread else cfg
    except Exception:                          # what stands in the file is no settings
        return None


def settings_now(strategy_id: str) -> Optional[dict]:
    """── SETTINGS_KEPT_20270102 ── (DEF-470) One reading, no waiting, nothing said: for whoever asks again by itself, or must not wait (the
    thread that brings the prices). None = they cannot be read."""
    return _read(strategy_id)


def mode_to_trade(cfg: dict) -> str:
    """LIVE (also for Paper and Live), PAPER or OFF. A word the app does not write itself is never LIVE."""
    raw = str(cfg.get("trade_execution_mode") or PAPER).strip().upper()
    return LIVE if raw in (LIVE, PAPER_LIVE) else OFF if normalize(raw) == OFF else PAPER


def settings_to_trade(strategy_id: str, what: str, tries: int = 3, pause_s: float = 0.3) -> Optional[dict]:
    """The settings a new trade (what: its contract) goes by, mode and size from one reading. None = they cannot be read, also not at
    the next tries: no trade on this signal, and that is said once a day."""
    for n in range(tries):
        if n:
            _sleep(pause_s)
        cfg = _read(strategy_id)
        if cfg is not None:
            return cfg
    left_out(strategy_id, what, daily=True)
    return None


def left_out(strategy_id: str, what: str = "", was: Optional[str] = None, daily: bool = False) -> None:
    """A new trade was not opened because the settings cannot be read (what = its contract; "" = the day is not set up yet, which is
    worth a word only when it lasts). was = the mode they said last, when that is known. daily = at most once a day, but after "cannot be
    read" there always comes "can be read again"."""
    from app.event_bus.audit_logger import write_audit_log
    write_audit_log(f"[{strategy_id}][SETTINGS] cannot be read" + (f": no trade in {what}" if what else ""))
    with _lock:
        new = strategy_id not in _telling
        lost = _telling.setdefault(strategy_id, [])
        if what and what not in lost:
            lost.append(what)
    if new:
        try:
            _spawn(lambda: _tell(strategy_id, was, daily), f"{strategy_id.lower()}_unread")
        except Exception as e:                 # no thread to be had: the next trade that is left out tries again
            with _lock:
                _telling.pop(strategy_id, None)
            write_audit_log(f"[{strategy_id}][SETTINGS] nobody can say it: {e!r}")


def _look(strategy_id: str, for_s: Optional[float]) -> Optional[dict]:
    """The settings as soon as they can be read; None = not in so many seconds."""
    t0 = _clock()
    while for_s is None or _clock() - t0 < for_s:
        _sleep(LATER_S if for_s is None else LOOK_S)
        cfg = _read(strategy_id)
        if cfg is not None:
            return cfg
    return None


def _tell(strategy_id: str, was: Optional[str], daily: bool) -> None:
    told = ""                                  # where it was said that they cannot be read
    try:
        cfg = _look(strategy_id, TELL_S)
        if cfg is None:
            told = _say(strategy_id, was, False, list(_telling.get(strategy_id) or []), daily)
            cfg = _look(strategy_id, None)
    finally:
        with _lock:
            lost = _telling.pop(strategy_id, [])
    if lost or told:
        _say(strategy_id, mode_to_trade(cfg), True, lost, daily, told)


def _say(strategy_id: str, mode: Optional[str], back: bool, lost: List[str], daily: bool, told: str = "") -> str:
    """mode None = nobody knows it: said as for LIVE. told = where it was said that they cannot be read: that they can be read again is
    said there too, whatever was said before on that day. Else the user believes that the strategy stands still, and it trades.
    -> where this was said: "phone" (and the bell), "bell", "" = nowhere."""
    if mode == OFF:
        return ""
    phone = mode != PAPER or told == "phone"
    try:
        from app.api.telegram_api import notify_critical
        from app.config.strategy_display import STRATEGY_DISPLAY
        from app.event_bus.inapp_events import record_alert, record_alert_once
        name = (STRATEGY_DISPLAY.get(strategy_id) or ("", strategy_id))[1]
        left = f", so it did not open {f'a trade in {lost[0]}' if len(lost) == 1 else f'{len(lost)} trades'}" if lost else ""
        text = (f"{name}: its settings could not be read{left}. They can be read again, and it goes on at the next signal." if back else
                f"{name}: its settings cannot be read{left}. It opens nothing until they can be read. If it stays like this, restart the app.")
        code = "SETTINGS_BACK" if back else "MODE_DEGRADED"
        kw = dict(severity="warning" if back else "error", strategy_id=strategy_id, mode="paper" if mode == PAPER else "live")
        first = daily and record_alert_once(f"settings:{strategy_id}:{int(time.time() + 19800) // 86400}:{code}:{kw['mode']}", code, text, **kw)      # (India's day)
        if daily and not first and not told:
            return ""
        if not first:
            record_alert(code, text, **kw)
        if phone:
            notify_critical({"message": text, "severity": kw["severity"], "strategy_id": strategy_id, "mode": "LIVE"})
    except Exception as e:
        from app.event_bus.audit_logger import write_audit_log
        write_audit_log(f"[{strategy_id}][SETTINGS] could not be said: {e!r}")
    return "phone" if phone else "bell"
