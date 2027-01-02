# backend/app/execution/kill_switch.py
#
# PER-STRATEGY KILL SWITCH (locked with Anbu 2026-07-26)
# ============================================================================
# One button per strategy on the Dashboard: close every live position,
# cancel every GTT, verify FLAT against the strategy's own source of truth,
# and ONLY THEN flip trade_execution_mode → PAPER. Locked rules:
#
#   * KILL OVERRIDES EVERYTHING — IC's first-candle rule, TMA's positional
#     carry no-op, any session-time gating. A human pressing KILL means NOW.
#   * LIVE-ONLY — eligible when trade_execution_mode == "LIVE", plus the
#     IC special case: a live group still riding after the config was
#     already flipped (group mode is captured at entry).
#   * MODE FLIP LAST — PAPER is written only after the strategy verifies
#     flat. A partial kill NEVER leaves live positions under a PAPER label;
#     it reports stuck legs and keeps the mode as-is for a retry.
#   * NO NEW EXIT-REASON STRINGS — every adapter composes each strategy's
#     EXISTING close primitives with their existing reason vocabulary
#     (several tables carry CHECK constraints on exit_reason; "KILL" would
#     trip them). Kill identity lives in the audit log + alerts.
#
# PER-STRATEGY ADAPTERS (surveyed 2026-07-26 against each family's exit/GTT
# topology — a generic loop would close someone's position wrong):
#
#   SCALP_V1  slots in TradeStateManager._REGISTRY; NO GTTs; direction-aware
#             flatten already encoded in jobs/scalp_live_eod
#             _squareoff_live_trades() → reuse it verbatim. Verify: trades
#             table open rows for SCALP_V1.
#   BB_V1     SACRED — ZERO BB file edits. BB_ENGINE_REGISTRY engines
#             (BBOptionsTickEngine, V2 is a separate class, not a subclass);
#             engine.eod_squareoff() → BBTradeManager._exit() which already
#             cancel-verifies GTTs before flattening with FLAT_GUARD.
#             Verify: trades table.
#   BB_V2     same registry filtered on BBOptionsTickEngineV2; same
#             eod_squareoff contract. Verify: trades table.
#   HA_V1     HA_ENGINE_REGISTRY; eod_squareoff(); its exit path
#             cancel-verifies GTTs (falls back to plain cancel). Verify:
#             trades table.
#   SCALP_V3  manager.eod_squareoff() → close_hedge_trade per row (cancel →
#             verify → sell for live incl. the hedge SL-GTT). NOTE: closes
#             paper rows too — full-stop semantics, acceptable for a kill.
#             Verify: scalp_v3_repo open rows.
#   SCALP_V5  manager.eod_squareoff() → close_trade per row (GTT handled
#             inside). Also closes paper rows. Verify: scalpv5_repo.
#   IC_V1 / IC_V2  (IC_SPLIT: per-instance adapter, same doctrine)
#             gm.kill_all(): drops pending MTC/ADJ, sweeps EVERY leg's GTTs
#             cancel-VERIFIED with ABORT-before-flatten on any survivor
#             (never market-out against an armed GTT), then
#             force_square_off_all("MANUAL") — carried legs close too (kill
#             overrides the 09:16 wait); carry snapshot cleared by
#             housekeeping. Eligible also when a LIVE group rides under a
#             non-LIVE config. Verify: gm.has_open_group() + trades table.
#   TMA_V1    manager.kill_close(now) — ADDITIVE method (force_eod
#             deliberately no-ops positional non-expiry carry; kill
#             overrides). Forced exit path cancel-verifies the sell-leg GTT
#             first; unverified → its own retry semantics keep the group
#             open (reported as stuck, mode NOT flipped). Verify:
#             manager.group is None.
#
#   SCALP_V2 / SCALP_V4: NOT in this tree (no backend references in the
#   public repo). Per the never-reconstruct-from-memory rule there is no
#   adapter here — send me their manager files, or add a local adapter via
#   register_adapter() (template at the bottom).
#
# Concurrency: one lock per strategy; a kill already in flight returns
# {"ok": False, "error": "IN_FLIGHT"} instead of double-firing exits.
#
# ── KILL_PAPER_FLIP_20261123 (DEF-095, DEF-096, TD-081) ──
#   * SETTLE: an exit can still be filling when the adapter returns (IC_V2
#     on 20 Nov: L4 closing, remaining=1, flat 12 s later — mode stayed
#     LIVE). When "remaining" is not 0, kill() re-reads the strategy's own
#     flat test (a VERIFIER: reads only, never fires an exit) every
#     SETTLE_POLL s for up to SETTLE_SECS, and flips to PAPER the moment it
#     reads 0. Still open after that → the INCOMPLETE report as before, plus
#     a background WATCH that flips once it reads flat (WATCH_SECS max; it
#     stops if someone changes the mode or presses KILL again).
#   * CONTRACT: every adapter result goes through _normalise(). BRK_V1 /
#     ORB_V1 kill_all() return an int, TSG_V1 {ok, flat, closed:[ids]},
#     GC_V1 {ok, flattened_legs} — all four used to crash kill() or read as
#     "unverified", so their mode never flipped. A result that does not say
#     what is left open is checked with the verifier instead.
#   * Mode flip is still LAST and still only on a verified 0.
#
# ── ACCOUNT_GUARD_20261224 ── "flat" is what the trade book says
#   * A strategy whose manager is not running (TMA_V1, TMA_V2, VET_V1: after a
#     restart, after the loop has ended) used to read as flat, and was switched to
#     PAPER with its legs still open. Now the open LIVE rows speak. The app cannot
#     close them then, and says so: close it in Kite.
#   * The same for a manager that is up but has not taken its position over yet.
#   * The others (IC, BB, HA, SCALP_V3/V5) read their rows already; only the text
#     changed: "close it in Kite" instead of "retry KILL", which could not help.
#   * An entry order on its way (sent, but no row yet) is not flat either.
#   With a running manager that closed its position nothing is different.
#   * kill_check.py (DEF-265, DEF-266) looks before and after: what the strategy still
#     has on its way at the broker comes to an end first, and once it is flat (and on
#     PAPER) the broker says what is left. Something left is "left" in the report, with
#     ok False, and nothing is ever sent for it.
#
# ── SETTINGS_KEPT_20270102 ── (DEF-466; decided by Anbu on 2 Jan 2027) the settings file is there and cannot be read: too many open files, a
# disk fault, a damaged file. The loader gives the app's built-in settings then (10 lots for most, every switch on).
#   * Nothing is saved from them. WAS: they went over the user's own, with the mode on PAPER, and the next switch to LIVE began with 10 lots.
#   * KILL closes all the same when the settings said LIVE at the last reading that came through, or when the app has a real position or
#     order of the strategy. WAS: refused, "not in LIVE mode". A watch goes on too. WAS: it stopped after one reading that failed.
#   * Everything closed, and they still cannot be read: the switch to PAPER waits ("mode_waits" in the report, _hold). Until it is done the
#     strategy opens no new real trade, also after a restart of the app. As soon as they can be read it goes to PAPER, and that is said.
# ============================================================================

import errno
import shutil
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Callable, Dict, Optional

from app.event_bus.audit_logger import write_audit_log
from app.event_bus.inapp_events import record_alert
from app.config.strategy_loader import last_mode, load_strategy_config_ex, save_strategy_config   # ── SETTINGS_KEPT_20270102 ──

IST = timezone(timedelta(minutes=330))

KILL_STRATEGIES = [
    "SCALP_V1", "BB_V1", "BB_V2", "HA_V1", "SCALP_V3", "SCALP_V5",
    "IC_V1", "IC_V2", "IC_V4", "TMA_V1", "TMA_V2",   # ── IC4_ICEFIELD_20261211 ── ── PST_REMOVAL_20260909 ── PST_SELL/PST_HEDGE retired
    "VET_V1",   # static adapter below (works even if the loop never armed)
    "ORB_V1",   # ── ORB_V1 ── dynamic adapter registered by orb_runtime at boot
    "EMC_V1",   # ── EMC_V1_LIVE_20261011 ── adapter registered by emc_runtime at boot
    "BRK_V1",   # ── BRK_V1 ── adapter registered by brk_runtime at boot
    "TSG_V1",   # LD7: adapter registered by tsg_runtime at boot,
    "TSG_V2",   # ── TSG_V2_20261216 ── adapter registered by tsg_v2_runtime at boot
    "BB_V3",    # ── BB3_PAPER_20261226 ── adapter registered by beacon_runtime at boot
    "SNX_V1",   # ── SNX_V1_20261228 ── adapter registered by sphinx_runtime at boot
]

_LOCKS: Dict[str, threading.Lock] = {sid: threading.Lock() for sid in KILL_STRATEGIES}


# ============================================================================
# helpers
# ============================================================================

UNREAD = "UNREAD"                   # ── SETTINGS_KEPT_20270102 ── no mode: the settings cannot be read at this moment
FLIP_TRIES, FLIP_PAUSE = 5, 0.5     # they are asked for so often before the switch to PAPER has to wait


def _mode(sid: str) -> str:
    """OFF, PAPER, LIVE … as the settings say it now, or UNREAD."""
    try:
        cfg, unread = load_strategy_config_ex(sid)
        return UNREAD if unread else str((cfg or {}).get("trade_execution_mode") or "OFF").upper()
    except Exception as e:                          # what stands in the file is no settings
        write_audit_log(f"[KILL][{sid}][CFG_READ_ERR] {e!r}")
        return UNREAD                               # WAS: "OFF"


def _mode_said(sid: str) -> str:
    """For a page: the mode now, or the one they said last while they cannot be read."""
    mode = _mode(sid)
    return mode if mode != UNREAD else last_mode(sid) or "UNKNOWN"


def _flip_to_paper(sid: str, tries: int = FLIP_TRIES) -> Optional[bool]:
    """Atomic mode flip (same tempfile+fsync+replace path Settings uses).
    Called ONLY after the adapter verified flat.
    ── SETTINGS_KEPT_20270102 ── True = on PAPER, False = it could not be saved, None = the settings cannot be read: nothing was saved."""
    for n in range(tries):
        if n:
            _sleep(FLIP_PAUSE)
        try:
            cfg, unread = load_strategy_config_ex(sid)
        except Exception as e:
            write_audit_log(f"[KILL][{sid}][CFG_READ_ERR] {e!r}")
            unread = True
        if unread:
            if n == 0 and tries > 1:
                _keep_note(sid, say=False)          # the app may be closed while this waits; a try that works takes it away again
            continue
        try:
            cfg = cfg or {}
            prev = cfg.get("trade_execution_mode")
            cfg["trade_execution_mode"] = "PAPER"
            save_strategy_config(sid, cfg)
        except Exception as e:
            if getattr(e, "errno", None) in (errno.EMFILE, errno.ENFILE):
                continue                            # too many open files, a moment after the reading: the same fault
            write_audit_log(f"[KILL][{sid}][MODE_FLIP_FAIL] {e!r}")
            with _HOLD_LOCK:
                if sid not in _HOLD:
                    _drop_note(sid)
            return False
        write_audit_log(f"[KILL][{sid}] mode {prev} → PAPER")
        _hold_over(sid)
        return True
    write_audit_log(f"[KILL][{sid}] its settings cannot be read: nothing is saved over them, the switch to PAPER waits")
    return None


def _open_trades_rows(sid: str) -> int:
    """Open LIVE rows in the shared trades table (SCALP_V1/BB/HA/IC)."""
    try:
        from app.db.trades_repo import get_open_trades_for_strategy
        return len(get_open_trades_for_strategy(sid) or [])
    except Exception as e:
        write_audit_log(f"[KILL][{sid}][DB_CHECK_ERR] {e!r}")
        return -1   # unknown → treated as NOT verifiably flat


def _book_left(sid: str) -> int:
    """── ACCOUNT_GUARD_20261224 ── the strategy's open LIVE rows in every table a
    strategy writes to; -1 = the book cannot be read."""
    try:
        from app.execution.strategy_executor import open_live_rows
        n = open_live_rows(sid)
        return -1 if n is None else int(n)
    except Exception as e:
        write_audit_log(f"[KILL][{sid}][DB_CHECK_ERR] {e!r}")
        return -1


NOT_RUNNING = ("The strategy is not running, so the app cannot close it: close it in Kite. Delete its stop order (GTT) there "
               "too, if it has one: left behind, it opens a new position when it fires.")      # its end is kill_check.STOP_TOO


def _off(running, left: int) -> dict:
    """── ACCOUNT_GUARD_20261224 ── added to an adapter's answer when nothing of the
    strategy runs and legs are open (left; LIVE rows only): only the text changes."""
    return {} if running or not left else {"not_running": True}


def _not_running(sid: str) -> dict:
    """── ACCOUNT_GUARD_20261224 ── an adapter's answer without a manager: nothing was
    sent, and what is open is what the book says (no fill to wait for)."""
    left = _book_left(sid)
    return {"closed": 0, "remaining": left, "no_settle": left > 0,
            "detail": ["manager not running"], **_off(None, left)}


def _checked(name: str, sid: str, default):
    """── ACCOUNT_GUARD_20261224 ── one of the looks of kill_check.py. A fault in there never stops a KILL."""
    try:
        from app.execution import kill_check as KC
        return getattr(KC, name)(sid)
    except Exception as e:
        write_audit_log(f"[KILL][{sid}][CHECK_ERR] {name}: {e!r}")
        return default


def _entry_on_way(sid: str) -> bool:
    """── ACCOUNT_GUARD_20261224 ── an entry order was sent, and nobody has seen how it ended."""
    return bool(_checked("entry_running", sid, False))


_REPORTS: Dict[str, tuple] = {}


def report(sid: str, since: float = 0.0) -> Optional[dict]:
    """── ACCOUNT_GUARD_20261224 ── what the strategy's last KILL said, if it ended after `since` (time.monotonic());
    None while one is running."""
    ended, res = _REPORTS.get(sid) or (-1.0, None)
    return res if ended >= since and not _LOCKS[sid].locked() else None


def last(sid: str) -> Optional[dict]:
    """── ACCOUNT_GUARD_20261224 ── the same for a page that did not get the answer itself, with a number that tells one KILL from the next."""
    res = report(sid)
    return {**res, "id": _REPORTS[sid][0]} if res else None


def _at_the_broker(sid: str) -> dict:
    """── ACCOUNT_GUARD_20261224 ── the strategy is flat and on PAPER: is anything of it left at the broker?
    → {"left": [...], "checked": bool}, and the alerts for it."""
    r = _checked("left", sid, {"left": [], "known": False})
    if r["left"]:
        text = f"{sid} KILL: its trades are closed, but look in Kite now. {' '.join(r['left'])}"
        _notify_critical(text)
        record_alert("KILL_SWITCH", text, severity="error", strategy_id=sid)
    return {"left": r["left"], "checked": r["known"]}


def _notify_critical(msg: str):
    _phone(msg, "error")


def _phone(msg: str, severity: str, sid: Optional[str] = None) -> None:      # ── SETTINGS_KEPT_20270102 ── (what is no emergency gets no siren)
    """sid: what stands in the bell already is not put there once more. It is on PAPER by then, and goes to the phone all the same."""
    try:
        from app.api.telegram_api import notify_critical
        notify_critical({"message": msg, "severity": severity, **({"strategy_id": sid, "mode": "LIVE"} if sid else {})})
    except Exception:
        pass


# ── SETTINGS_KEPT_20270102 BEGIN ── (DEF-466) closed by KILL, and its settings cannot be read: the switch to PAPER waits
PAPER_LATER = ("Its settings cannot be read now, so nothing was changed in them. It opens no new LIVE trade, and the app sets it to PAPER "
               "as soon as they can be read.")
NOT_KEPT = " If the app is restarted before that, set it to PAPER in Settings."
HOLD_LATER = 30.0                       # they are looked at so often once the switch has waited for WATCH_SECS
_HOLD: Dict[str, Optional[object]] = {}      # the strategies whose switch waits -> the mark of the thread that will do it, None = there is none
_HOLD_LOCK = threading.Lock()


def _hold_note(sid: str):
    """For a restart of the app. A folder, not a file: with too many open files no file can be written, and an empty folder can be made."""
    from app.utils.app_paths import STATE_DIR
    return STATE_DIR / f"kill_waits_{sid}"


def _keep_note(sid: str, say: bool = True) -> bool:
    try:
        _hold_note(sid).mkdir(parents=True, exist_ok=True)
        return True
    except Exception as e:
        if say:
            write_audit_log(f"[KILL][{sid}][HOLD] no note on disk, a restart would forget it: {e!r}")
        return False


def _drop_note(sid: str) -> None:
    """Without a file slot, like the note itself: one that stayed would take the strategy off LIVE at some later start of the app."""
    try:
        note = _hold_note(sid)
        try:
            note.rmdir()
        except FileNotFoundError:
            pass
        except OSError:                             # Finder leaves a file of its own in a folder that was looked at
            gone = note.with_name(f"kill_waited_{sid}_{time.time_ns()}")
            note.rename(gone)
            shutil.rmtree(gone, ignore_errors=True)
    except Exception as e:
        write_audit_log(f"[KILL][{sid}][HOLD] its note is still on disk: {e!r}")


def _hold(sid: str) -> bool:
    """No new real trade of this strategy before it is on PAPER. → is it on disk too?"""
    from app.execution import order_notes as ON
    with _HOLD_LOCK:
        ON.kill_holds(sid, True)
        kept = _keep_note(sid)
        running, me = _HOLD.get(sid), object()
        _HOLD[sid] = running or me
    if not running:
        try:
            _spawn(lambda: _switch_later(sid, me))
        except Exception as e:                      # no thread to be had: the next KILL tries again, or the next start of the app
            _HOLD[sid] = None
            write_audit_log(f"[KILL][{sid}][HOLD] nobody can switch it later: {e!r}")
    return kept


def _hold_over(sid: str) -> None:
    """It is on PAPER, or the user has set another mode himself."""
    with _HOLD_LOCK:
        if sid in _HOLD:
            from app.execution import order_notes as ON
            del _HOLD[sid]
            ON.kill_holds(sid, False)
        _drop_note(sid)


def _switch_later(sid: str, me: object) -> None:
    """Background: to PAPER as soon as the settings can be read, however long that takes."""
    t0, told = _clock(), False
    try:
        while True:
            _sleep(WATCH_POLL if _clock() - t0 < WATCH_SECS else HOLD_LATER)
            if _HOLD.get(sid) is not me:            # done meanwhile: by the next KILL, or by Sphinx itself after a restart (and a later KILL may wait again)
                return
            mode = _mode(sid)
            if mode == UNREAD:
                with _HOLD_LOCK:
                    if _HOLD.get(sid) is me:
                        _keep_note(sid, say=False)
                continue
            if mode not in LIVE_MODES:
                write_audit_log(f"[KILL][{sid}][HOLD] mode is {mode} already — nothing to switch")
                _hold_over(sid)
                return
            flipped = _flip_to_paper(sid, tries=1)
            if flipped:
                if sid in _SNX_LIKE:
                    _snx(sid, lambda m: m.kill_pressed(False))
                _say_paper(sid)
                return
            if flipped is False and not told:       # they can be read, and not be saved (a full disk): it goes on trying, and opens nothing
                told = True
                text = f"{sid} KILL: its settings can be read again, but MODE FLIP FAILED. Set it to PAPER in Settings; it opens no new LIVE trade before that."
                record_alert("KILL_SWITCH", text, severity="error", strategy_id=sid)
                _phone(text, "error", sid)
    except Exception as e:
        write_audit_log(f"[KILL][{sid}][HOLD] {e!r}")
    finally:
        with _HOLD_LOCK:
            if _HOLD.get(sid) is me:
                _HOLD[sid] = None


def _say_paper(sid: str) -> None:
    """The whole story once more: with too many open files the first message may never have reached the phone."""
    text = f"{sid} KILL: it was closed before, but its settings could not be read then. They can be read again: mode → PAPER."
    record_alert("KILL_SWITCH", text, severity="info", strategy_id=sid)
    _phone(text, "info", sid)


def _paper_later(sid: str) -> str:
    """KILL got it flat, and its settings cannot be read. → what is to be said about it."""
    return PAPER_LATER if _hold(sid) else PAPER_LATER + NOT_KEPT


def take_up() -> None:
    """At the start of the app, before any strategy runs: a switch that still had to wait when the app was closed goes on waiting."""
    for sid in list(KILL_STRATEGIES):
        if _hold_note(sid).exists():
            write_audit_log(f"[KILL][{sid}][HOLD] from before the restart: no new LIVE trade before it is on PAPER")
            _hold(sid)
# ── SETTINGS_KEPT_20270102 END ──


# ── KILL_PAPER_FLIP_20261123 BEGIN ── settle, verifiers, result contract ──
SETTLE_SECS = 30.0      # in the request: wait this long for in-flight exits
SETTLE_POLL = 2.0
WATCH_SECS = 1800.0     # after that, a background watch flips once flat
WATCH_POLL = 5.0
LIVE_MODES = ("LIVE", "PAPER_LIVE")

_sleep = time.sleep     # test-injectable
_clock = time.monotonic


def _spawn(fn: Callable[[], None]) -> None:
    threading.Thread(target=fn, daemon=True, name="kill-watch").start()


_WATCH_GEN: Dict[str, int] = {}


def _runtime_mgr(module: str, attr: str = "_MANAGER"):
    import importlib
    return getattr(importlib.import_module(module), attr, None)


def _v_trades(sid: str) -> Callable[[], int]:
    return lambda: _open_trades_rows(sid)


def _v_scalp_v3() -> int:
    from app.db.scalp_v3_repo import get_all_open_v3_trades
    return len(get_all_open_v3_trades() or [])


def _v_scalp_v5() -> int:
    from app.db.scalpv5_repo import get_all_open_v5_trades
    return len(get_all_open_v5_trades() or [])


def _v_ic(sid: str) -> Callable[[], int]:
    def _f() -> int:
        from app.engine.ic.ic_runtime import get_ic_manager
        gm = get_ic_manager(sid)
        legs = 0
        if gm is not None:
            core = getattr(gm, "_core", None)
            if core is not None and hasattr(core, "open_legs"):
                legs = len(core.open_legs())
            elif gm.has_open_group():
                legs = 1
            legs += len(getattr(gm, "_adj_open", None) or ())      # ── ADJ_PART_FILL_20270102 ── a buy whose end nobody knows is not "flat"
        db = _open_trades_rows(sid)
        return -1 if db < 0 else max(legs, db)
    return _f


def _v_selection(module: str, attr: str, sid: str) -> Callable[[], int]:
    def _f() -> int:
        import importlib
        m = importlib.import_module(module).get_manager()
        return 1 if (m is not None and getattr(m, attr, None)) else _book_left(sid)   # ── ACCOUNT_GUARD_20261224 ── WAS: 0
    return _f


def _v_tma2() -> int:
    # ── KILL_KICKER_20261220 ── (DEF-229) the weekend kicker's long is open exposure too:
    # reading only `group` let a KILL whose kicker sell had not filled settle as flat and
    # flip TMA_V2 to PAPER with the kicker still held in Kite
    from app.engine.tma2.tma2_selection_loop import get_manager
    m = get_manager()
    n = (1 if getattr(m, "group", None) else 0) + (1 if getattr(m, "kick", None) else 0)
    return n or _book_left("TMA_V2")   # ── ACCOUNT_GUARD_20261224 ── WAS: 0 without a manager


def _v_pos(module: str, sid: str) -> Callable[[], int]:   # ── ACCOUNT_GUARD_20261224 ── the book when the manager holds nothing
    return lambda: _book_left(sid) if getattr(_runtime_mgr(module), "pos", None) is None else 1


# ── SNX_LIVE_SAFE_20261228 ── Sphinx, and ── BB3_LIVE_20261229 ── (TD-409) Beacon, and ── EMBER_F_20270101 ── (TD-438) Ember: one manager class, the same questions
_SNX_LIKE = {"SNX_V1": "app.engine.snx_v1.sphinx_runtime", "BB_V3": "app.engine.bb_v3.beacon_runtime", "EMC_V1": "app.engine.emc.emc_runtime"}


def _snx(sid: str, do: Callable, say: bool = True):   # asks its manager; None when it does not run or cannot answer
    try:
        m = _runtime_mgr(_SNX_LIKE[sid])
        return do(m) if m is not None else None
    except Exception as e:                       # (the KILL of every strategy asks here: nothing of these two may stop it)
        if say:
            write_audit_log(f"[KILL][{sid}] {e!r}")
        return None


def _snx_kills(sid: str) -> int:   # how many of its trades KILL has sold today
    return _snx(sid, lambda m: int(m.day_stats["exits"].get("KILL", 0))) or 0


def _v_snx(sid: str) -> Callable[[], int]:   # (DEF-343) a real buy that is not settled can still fill: not flat before it is
    def _f() -> int:
        m = _runtime_mgr(_SNX_LIKE[sid])
        return (m.open_left() if m is not None else 0) or _book_left(sid)
    return _f


def _v_tsg_mgr(m, sid: str) -> int:
    # ── TSG_CRASH_20261224 ── (DEF-245) WAS: the manager's memory alone, so after a restart
    # that lost the entry a KILL settled as flat with the legs still at the broker. Now the
    # manager also asks the trade book and the broker (open_exposure); without a manager the
    # open LIVE rows speak.
    if hasattr(m, "open_exposure"):
        return m.open_exposure()[0]
    core = getattr(m, "_core", None)
    rows = _open_trades_rows(sid)
    return -1 if rows < 0 else max(rows, len(core.open_ids()) if core is not None else 0)


def _v_tsg() -> int:
    return _v_tsg_mgr(_runtime_mgr("app.engine.tsg.tsg_runtime"), "TSG_V1")


def _v_tsg2() -> int:   # ── TSG_V2_20261216 ──
    return _v_tsg_mgr(_runtime_mgr("app.engine.tsg.tsg_runtime", "_MANAGER2"), "TSG_V2")


# Each returns the strategy's still-open live exposure from its OWN source of
# truth, reading only. -1 = could not tell (treated as not flat).
_VERIFIERS: Dict[str, Callable[[], int]] = {
    "SCALP_V1": _v_trades("SCALP_V1"),
    "BB_V1":    _v_trades("BB_V1"),
    "BB_V2":    _v_trades("BB_V2"),
    "HA_V1":    _v_trades("HA_V1"),
    "SCALP_V3": _v_scalp_v3,
    "SCALP_V5": _v_scalp_v5,
    "IC_V1":    _v_ic("IC_V1"),
    "IC_V2":    _v_ic("IC_V2"),
    "IC_V4":    _v_ic("IC_V4"),
    "TMA_V1":   _v_selection("app.engine.tma.tma_selection_loop", "group", "TMA_V1"),
    "TMA_V2":   _v_tma2,   # ── KILL_KICKER_20261220 ── group + weekend kicker (DEF-229)
    "VET_V1":   _v_selection("app.engine.vet.vet_selection_loop", "pos", "VET_V1"),
    "BRK_V1":   _v_pos("app.engine.brk.brk_runtime", "BRK_V1"),
    "ORB_V1":   _v_pos("app.engine.orb.orb_runtime", "ORB_V1"),
    "EMC_V1":   _v_snx("EMC_V1"),   # ── EMBER_F_20270101 ──
    "TSG_V1":   _v_tsg,
    "TSG_V2":   _v_tsg2,   # ── TSG_V2_20261216 ──
    "BB_V3":    _v_snx("BB_V3"),   # ── BB3_PAPER_20261226 ── ── BB3_LIVE_20261229 ──
    "SNX_V1":   _v_snx("SNX_V1"),   # ── SNX_V1_20261228 ── ── SNX_LIVE_SAFE_20261228 ──
    # ── STRAT_PRUNE_20261216 ── LVB_V1 and GC_V1 verifiers gone with the strategies
}


def _verify(sid: str) -> int:
    fn = _VERIFIERS.get(sid)
    if fn is None:
        return -1
    try:
        coming = _entry_on_way(sid)                 # ── ACCOUNT_GUARD_20261224 ── asked first: a row written meanwhile is in n
        n = int(fn())
        if n == 0 and coming:                       # it may fill any second: not flat
            return -1
        return n if n >= 0 else -1
    except Exception as e:
        write_audit_log(f"[KILL][{sid}][VERIFY_ERR] {e!r}")
        return -1


def _normalise(res) -> dict:
    """Any adapter's result → {closed, remaining (None = not said), detail,
    no_settle}. Never raises."""
    if isinstance(res, (bool, int)):               # BRK_V1 / ORB_V1 kill_all()
        return {"closed": int(res), "remaining": None, "detail": [],
                "no_settle": False}
    if not isinstance(res, dict):
        return {"closed": 0, "remaining": None, "no_settle": False,
                "detail": [f"adapter returned {type(res).__name__}"]}
    closed = res.get("closed")
    if isinstance(closed, (list, tuple, set)):     # TSG_V1: ids closed
        closed = len(closed)
    if closed is None:
        closed = res.get("flattened_legs")         # legacy {ok, flattened_legs} shape (GC_V1, removed)
    try:
        closed = int(closed or 0)
    except (TypeError, ValueError):
        closed = 0
    rem = res.get("remaining")
    if rem is None and "flat" in res:              # TSG_V1
        rem = 0 if res.get("flat") else None
    if rem is not None:
        try:
            rem = int(rem)
        except (TypeError, ValueError):
            rem = None
    detail = res.get("detail") or []
    detail = [detail] if isinstance(detail, str) else [str(d) for d in detail]
    return {"closed": closed, "remaining": rem, "detail": detail,
            "no_settle": bool(res.get("no_settle"))}


def _settle(sid: str, remaining: int):
    """Re-read the verifier until it reads 0 or SETTLE_SECS pass.
    → (remaining, seconds waited)."""
    if sid not in _VERIFIERS:
        return remaining, 0.0
    t0 = _clock()
    while True:
        n = _verify(sid)
        waited = _clock() - t0
        if n == 0 or waited >= SETTLE_SECS:
            return n, waited
        _checked("push", sid, None)                 # ── ACCOUNT_GUARD_20261224 ── a closing order that rests gets a fresh price
        _sleep(SETTLE_POLL)


def _watch_and_flip(sid: str, gen: int) -> None:
    try:
        _watch(sid, gen)
    finally:                                        # ── ACCOUNT_GUARD_20261224 ── no new entry until here
        if _WATCH_GEN.get(sid) == gen:
            _checked("unwatched", sid, None)


def now_flat(sid: str) -> None:
    """It is flat now: the mode goes to PAPER, and that is said. (── SNX_LIVE_SAFE_20261228 ── a function of its own: Sphinx calls it for a KILL
    that was not through when the app was closed.)"""
    waited = sid in _HOLD                           # ── SETTINGS_KEPT_20270102 ──
    flipped = _flip_to_paper(sid)
    if flipped and sid in _SNX_LIKE:
        _snx(sid, lambda m: m.kill_pressed(False))
    write_audit_log(f"[KILL][{sid}][WATCH] flat now — "
                    f"mode_flipped={bool(flipped)}")
    if flipped is None:                             # ── SETTINGS_KEPT_20270102 ──
        text = f"{sid} KILL: now flat. {_paper_later(sid)}"
        if sid in _SNX_LIKE:                        # after a restart it has just let go of the KILL itself
            _snx(sid, lambda m: m.kill_pressed())
        if not waited:                              # else that has been said
            record_alert("KILL_SWITCH", text, severity="warning", strategy_id=sid)
            _phone(text, "warning", sid)
    elif flipped and waited:
        _say_paper(sid)
    else:
        record_alert("KILL_SWITCH",
                     f"{sid}: now flat — "
                     + ("mode → PAPER" if flipped else
                        "MODE FLIP FAILED, set PAPER in Settings"),
                     severity="info" if flipped else "error",
                     strategy_id=sid)
    if flipped is False:
        _notify_critical(f"{sid} KILL: flat, but the PAPER mode "
                         f"flip failed — set it manually.")
    _at_the_broker(sid)                             # ── ACCOUNT_GUARD_20261224 ──


def _watch(sid: str, gen: int) -> None:
    """Background: flip to PAPER once the strategy reads flat. Stops when a
    newer KILL starts, when the mode is no longer live, or after WATCH_SECS."""
    deadline = _clock() + WATCH_SECS
    while _clock() < deadline:
        _sleep(WATCH_POLL)
        if _WATCH_GEN.get(sid) != gen:
            return
        mode = _mode(sid)
        if mode not in LIVE_MODES and mode != UNREAD:      # ── SETTINGS_KEPT_20270102 ── WAS: one reading that failed counted as PAPER
            write_audit_log(f"[KILL][{sid}][WATCH] mode is now {mode} — "
                            f"stopped watching")
            return
        if _verify(sid) == 0:
            now_flat(sid)
            return
    write_audit_log(f"[KILL][{sid}][WATCH] still not flat after "
                    f"{int(WATCH_SECS // 60)} min — mode left as it is")
    _notify_critical(f"{sid} KILL: still not flat after "
                     f"{int(WATCH_SECS // 60)} min — check Kite, then retry KILL.")
# ── KILL_PAPER_FLIP_20261123 END ──


# ============================================================================
# adapters — each returns {"closed": int, "remaining": int, "detail": [...]}
# "remaining" is the strategy's OWN verified count of still-open live
# exposure; -1 means it could not be verified (treated as stuck).
# ============================================================================

def _kill_scalp_v1() -> dict:
    from app.jobs.scalp_live_eod import _squareoff_live_trades
    closed = _squareoff_live_trades()
    remaining = _open_trades_rows("SCALP_V1")
    return {"closed": closed, "remaining": remaining, "detail": []}


def _bb_registry():
    from app.core.engine_registry import BB_ENGINE_REGISTRY
    return BB_ENGINE_REGISTRY


def _kill_bb(sid: str) -> dict:
    """BB_V1 / BB_V2 — additive orchestration ONLY: existing registry +
    existing eod_squareoff. No BB file is modified by the kill switch."""
    from app.engine.bb_options.bb_tick_engine import BBOptionsTickEngine
    try:
        from app.engine.bb_v2.bb_tick_engine_v2 import BBOptionsTickEngineV2
    except Exception:
        BBOptionsTickEngineV2 = ()   # V2 not deployed → V1-only filter
    want_v2 = (sid == "BB_V2")
    engines = [
        e for e in _bb_registry()
        if (isinstance(e, BBOptionsTickEngineV2) if want_v2
            else isinstance(e, BBOptionsTickEngine))
    ]
    detail = []
    for e in engines:
        try:
            e.eod_squareoff()
            detail.append(f"engine id={id(e)} squareoff ok")
        except Exception as ex:
            write_audit_log(f"[KILL][{sid}][ENGINE_ERR] id={id(e)} {ex!r}")
            detail.append(f"engine id={id(e)} ERROR {ex!r}")
    remaining = _open_trades_rows(sid)
    return {"closed": len(engines), "remaining": remaining, "detail": detail,
            **_off(engines, remaining)}


def _kill_ha() -> dict:
    from app.core.ha_engine_registry import HA_ENGINE_REGISTRY
    detail = []
    for e in HA_ENGINE_REGISTRY:
        try:
            e.eod_squareoff()
            detail.append(f"engine id={id(e)} squareoff ok")
        except Exception as ex:
            write_audit_log(f"[KILL][HA_V1][ENGINE_ERR] id={id(e)} {ex!r}")
            detail.append(f"engine id={id(e)} ERROR {ex!r}")
    remaining = _open_trades_rows("HA_V1")
    return {"closed": len(HA_ENGINE_REGISTRY), "remaining": remaining, "detail": detail,
            **_off(HA_ENGINE_REGISTRY, remaining)}


def _kill_scalp_v3() -> dict:
    from app.engine.scalp_v3.scalp_v3_selection_loop import get_manager
    from app.db.scalp_v3_repo import get_all_open_v3_trades
    m = get_manager()
    if m is None:
        # engine not running: nothing this process can close — verify via DB
        remaining = len(get_all_open_v3_trades() or [])
        return {"closed": 0, "remaining": remaining,
                "detail": ["manager not running"], **_off(None, _book_left("SCALP_V3"))}
    closed = m.eod_squareoff()   # closes paper rows too — full stop
    remaining = len(get_all_open_v3_trades() or [])
    return {"closed": closed, "remaining": remaining, "detail": []}


def _kill_scalp_v5() -> dict:
    from app.engine.scalpv5.scalpv5_selection_loop import get_manager
    from app.db.scalpv5_repo import get_all_open_v5_trades
    m = get_manager()
    if m is None:
        remaining = len(get_all_open_v5_trades() or [])
        return {"closed": 0, "remaining": remaining,
                "detail": ["manager not running"], **_off(None, _book_left("SCALP_V5"))}
    closed = m.eod_squareoff()
    remaining = len(get_all_open_v5_trades() or [])
    return {"closed": closed, "remaining": remaining, "detail": []}


def _kill_ic(sid: str) -> dict:
    # ── IC_SPLIT ── per-instance kill: sid scopes the manager lookup AND
    # the trades-table secondary verification. Doctrine unchanged.
    from app.engine.ic.ic_runtime import get_ic_manager
    gm = get_ic_manager(sid)
    if gm is None:
        remaining = _open_trades_rows(sid)
        return {"closed": 0, "remaining": remaining,
                "detail": ["manager not running"], **_off(None, remaining)}
    res = gm.kill_all()
    detail = [f"GTT {s['gtt_id']} on {s['symbol']} ({s['leg_id']}) STILL "
              f"ARMED — delete in Kite, then retry"
              for s in (res.get("stuck_gtts") or [])]
    remaining = res.get("remaining", -1)
    # KILL_PAPER_FLIP_20261123: aborted on armed GTTs → nothing was sent, so
    # there is nothing to wait for
    no_settle = bool(res.get("stuck_gtts"))
    # secondary verification against the live trades table
    db_open = _open_trades_rows(sid)
    if db_open > 0:
        remaining = max(remaining, db_open)
        detail.append(f"{db_open} open IC row(s) still in trades DB")
    return {"closed": res.get("closed", 0), "remaining": remaining,
            "detail": detail, "no_settle": no_settle}


def _kill_tma() -> dict:
    from app.engine.tma.tma_selection_loop import get_manager
    m = get_manager()
    if m is None:
        return _not_running("TMA_V1")   # ── ACCOUNT_GUARD_20261224 ── WAS: remaining 0
    had = 1 if getattr(m, "group", None) else 0
    try:
        m.kill_close(int(time.time()))
    except Exception as ex:
        write_audit_log(f"[KILL][TMA_V1][MGR_ERR] {ex!r}")
        return {"closed": 0, "remaining": had,
                "detail": [f"kill_close ERROR {ex!r}"]}
    still = 1 if getattr(m, "group", None) else 0
    detail = []
    if still:
        detail.append("group still open — forced exit is retrying its GTT "
                      "cancel (armed-GTT double-fire guard); retry KILL")
    return {"closed": had - still, "remaining": still, "detail": detail}


def _kill_tma2() -> dict:
    # ── TMA_V2 ── same single-group contract as TMA_V1 (SELL leg + hedge)
    from app.engine.tma2.tma2_selection_loop import get_manager
    m = get_manager()
    if m is None:
        return _not_running("TMA_V2")   # ── ACCOUNT_GUARD_20261224 ── WAS: remaining 0
    # ── TMA2_WEEKEND_KICKER_20261214 ── the weekend kicker's long counts too
    had = (1 if getattr(m, "group", None) else 0) + (1 if getattr(m, "kick", None) else 0)
    try:
        m.kill_close(int(time.time()))
    except Exception as ex:
        write_audit_log(f"[KILL][TMA_V2][MGR_ERR] {ex!r}")
        return {"closed": 0, "remaining": had,
                "detail": [f"kill_close ERROR {ex!r}"]}
    _grp = 1 if getattr(m, "group", None) else 0
    _kick = 1 if getattr(m, "kick", None) else 0
    still = _grp + _kick
    detail = []
    if _kick:
        detail.append("weekend kicker still open — its sell is being retried; "
                      "retry KILL or sell it in Kite")
    if _grp:
        detail.append("group still open — forced exit is retrying its GTT "
                      "cancel (armed-GTT double-fire guard); retry KILL")
    return {"closed": had - still, "remaining": still, "detail": detail}


def _kill_vet() -> dict:
    # ── VET_V1 ── one position, up to two legs (short + wing). manager.kill
    # closes SHORT FIRST then the wing (never leaves a naked short), and
    # FREEZES the manager against reopening. There is no GTT layer to race —
    # sl/tp are 0 by design — so a single flatten is the whole contract.
    from app.engine.vet.vet_selection_loop import get_manager
    m = get_manager()
    if m is None:
        return _not_running("VET_V1")   # ── ACCOUNT_GUARD_20261224 ── WAS: remaining 0
    had = 1 if getattr(m, "pos", None) else 0
    try:
        m.kill(int(time.time()))
    except Exception as ex:
        write_audit_log(f"[KILL][VET_V1][MGR_ERR] {ex!r}")
        return {"closed": 0, "remaining": had,
                "detail": [f"kill ERROR {ex!r}"]}
    still = 1 if getattr(m, "pos", None) else 0
    detail = ["manager frozen against re-entry"] if had else []
    return {"closed": had - still, "remaining": still, "detail": detail}


_ADAPTERS: Dict[str, Callable[[], dict]] = {
    "SCALP_V1":  _kill_scalp_v1,
    "BB_V1":     lambda: _kill_bb("BB_V1"),
    "BB_V2":     lambda: _kill_bb("BB_V2"),
    "HA_V1":     _kill_ha,
    "SCALP_V3":  _kill_scalp_v3,
    "SCALP_V5":  _kill_scalp_v5,
    "IC_V1":     lambda: _kill_ic("IC_V1"),
    "IC_V2":     lambda: _kill_ic("IC_V2"),
    "IC_V4":     lambda: _kill_ic("IC_V4"),
    "TMA_V1":    _kill_tma,
    "TMA_V2":    _kill_tma2,
    "VET_V1":    _kill_vet,
}


def register_adapter(strategy_id: str, fn: Callable[[], dict],
                     verify: Optional[Callable[[], int]] = None):
    """Local-tree extension point (SCALP_V2 / SCALP_V4): fn should return
    {"closed": int, "remaining": int, "detail": [str, ...]} with "remaining"
    verified against the strategy's own source of truth (other shapes are
    normalised). verify (KILL_PAPER_FLIP_20261123): optional read-only
    still-open count; a built-in verifier for this id is kept otherwise."""
    _ADAPTERS[strategy_id] = fn
    if verify is not None:
        _VERIFIERS[strategy_id] = verify
    if strategy_id not in KILL_STRATEGIES:
        KILL_STRATEGIES.append(strategy_id)
        _LOCKS[strategy_id] = threading.Lock()


# ============================================================================
# eligibility + orchestration
# ============================================================================

def _ic_live_group_open(sid: str) -> bool:
    """IC special: group mode is captured at entry — a LIVE group can ride
    under a non-LIVE config, and killing it must stay possible.
    IC_SPLIT: checked per instance."""
    try:
        from app.engine.ic.ic_runtime import get_ic_manager
        gm = get_ic_manager(sid)
        return bool(gm and (gm.has_open_group() or getattr(gm, "_adj_open", None)) and not gm.is_paper())      # ── ADJ_PART_FILL_20270102 ── + _adj_open
    except Exception:
        return False


def eligibility(only: Optional[str] = None) -> Dict[str, dict]:
    out = {}
    for sid in ([only] if only else KILL_STRATEGIES):
        mode = _mode(sid)
        unread = mode == UNREAD                       # ── SETTINGS_KEPT_20270102 ── (DEF-466) then the mode they said last counts
        if unread:
            mode = last_mode(sid) or "UNKNOWN"
        eligible = (mode in ("LIVE", "PAPER_LIVE"))   # ── FLEET_MODES_20260923 ──
        reason = "LIVE mode" if eligible else ""
        if sid in ("IC_V1", "IC_V2", "IC_V4") and not eligible \
                and _ic_live_group_open(sid):
            eligible = True
            reason = f"LIVE group open (mode {mode})"
        elif sid in _SNX_LIKE and not eligible and _snx(sid, lambda m: m.live_left(), say=False):      # ── SNX_LIVE_SAFE_20261228 ── the same for Sphinx's (and Beacon's) real trade or order
            eligible, reason = True, f"LIVE trade or order open (mode {mode})"
        if unread and not eligible:                   # ── SETTINGS_KEPT_20270102 ──
            left = _book_left(sid)                    # -1 = the book cannot be read either: KILL may look, but not at one that said PAPER or OFF before
            if left > 0 or _entry_on_way(sid) or (left < 0 and mode == "UNKNOWN"):
                eligible, reason = True, "LIVE trade or order open, its settings cannot be read"
        out[sid] = {"eligible": eligible, "mode": mode, "reason": reason,
                    "in_flight": _LOCKS[sid].locked()}
    return out


def kill(strategy_id: str) -> dict:
    """Orchestrate one strategy's kill. Returns the report dict for the UI."""
    res = _kill(strategy_id)
    if res.get("error") not in ("UNKNOWN_STRATEGY", "NOT_LIVE", "IN_FLIGHT"):
        _REPORTS[res["strategy_id"]] = (time.monotonic(), res)          # ── ACCOUNT_GUARD_20261224 ──
    return res


def _kill(strategy_id: str) -> dict:
    sid = (strategy_id or "").upper()
    if sid not in _ADAPTERS:
        return {"ok": False, "error": "UNKNOWN_STRATEGY", "strategy_id": sid}

    elig = eligibility(sid).get(sid) or {}           # ── SETTINGS_KEPT_20270102 ── WAS: all strategies were asked first
    if not elig.get("eligible"):
        return {"ok": False, "error": "NOT_LIVE", "strategy_id": sid,
                "mode": elig.get("mode")}

    lock = _LOCKS[sid]
    if not lock.acquire(blocking=False):
        return {"ok": False, "error": "IN_FLIGHT", "strategy_id": sid}
    _WATCH_GEN[sid] = _WATCH_GEN.get(sid, 0) + 1    # a new KILL ends an old watch
    _REPORTS.pop(sid, None)
    try:
        write_audit_log(f"[KILL][{sid}] ═══ KILL SWITCH PRESSED ═══")
        record_alert("KILL_SWITCH", f"{sid}: KILL pressed — closing all live "
                     f"exposure and switching to PAPER.",
                     severity="error", strategy_id=sid, mode="live")
        sold = _snx_kills(sid) if sid in _SNX_LIKE else None      # ── SNX_LIVE_SAFE_20261228 ──
        if sold is not None:
            _snx(sid, lambda m: m.kill_pressed())        # before anything is waited for: it buys nothing more, and a restart goes on with this KILL
        pre = _checked("before", sid, {"held": set(), "run": True, "texts": []})      # ── ACCOUNT_GUARD_20261224 ── what is on its way ends first
        try:
            res = _ADAPTERS[sid]() if pre["run"] else {"remaining": -1, "no_settle": True}
        except Exception as e:
            write_audit_log(f"[KILL][{sid}][ADAPTER_ERR] {e!r}")
            _notify_critical(f"{sid} KILL FAILED with {e!r} — verify "
                             f"positions in Kite NOW.")
            return {"ok": False, "error": f"ADAPTER_ERROR: {e!r}",
                    "strategy_id": sid}

        off = isinstance(res, dict) and bool(res.get("not_running"))      # ── ACCOUNT_GUARD_20261224 ──
        # ── KILL_PAPER_FLIP_20261123 ── normalise, then let in-flight exits land
        res = _normalise(res)
        closed = res["closed"]
        detail = res["detail"] + pre["texts"]
        remaining = res["remaining"]
        if remaining is None:                       # adapter did not say
            remaining = _verify(sid)
        elif remaining == 0 and sid in _VERIFIERS and (not closed or _entry_on_way(sid)):
            remaining = _verify(sid)                # ── ACCOUNT_GUARD_20261224 ── it closed nothing, or an entry came in: flat only if the book agrees
        waited = 0.0
        if remaining != 0 and not res["no_settle"]:
            remaining, waited = _settle(sid, remaining)
            if remaining == 0:
                detail.append(f"last exit filled {waited:.0f}s after the "
                              f"close orders — flat")
                write_audit_log(f"[KILL][{sid}] flat after settling "
                                f"{waited:.1f}s")

        if remaining == 0:
            if sold is not None:                    # ── SNX_LIVE_SAFE_20261228 ── its buy and its sale have ended meanwhile: what was said about them is over
                closed = max(closed, _snx_kills(sid) - sold)
                detail = [d for d in detail if d not in pre["texts"] and not d.startswith(("a buy order is not settled", "its sale is not settled", "still open"))]
            flipped = _flip_to_paper(sid)
            if flipped and sold is not None:
                _snx(sid, lambda m: m.kill_pressed(False))      # ── SNX_LIVE_SAFE_20261228 ──
            if flipped is None:                     # ── SETTINGS_KEPT_20270102 ──
                later = _paper_later(sid)
                detail.append(later)
            elif not flipped:
                detail.append("positions flat but MODE FLIP FAILED — "
                              "flip to PAPER manually in Settings")
                _notify_critical(f"{sid} KILL: flat, but the PAPER mode "
                                 f"flip failed — set it manually.")
            write_audit_log(f"[KILL][{sid}] complete closed={closed} "
                            f"mode_flipped={flipped}")
            record_alert("KILL_SWITCH",
                         f"{sid}: KILL complete — {closed} closed, flat"
                         + (", mode → PAPER" if flipped else f". {later}" if flipped is None else
                            ", MODE FLIP FAILED"),
                         severity="info" if flipped else "warning" if flipped is None else "error",
                         strategy_id=sid)
            if flipped is None:                     # ── SETTINGS_KEPT_20270102 ──
                _phone(f"{sid} KILL: flat. {later}", "warning", sid)
            after = _at_the_broker(sid)             # ── ACCOUNT_GUARD_20261224 ──
            return {"ok": not after["left"], "strategy_id": sid, "closed": closed, "held": len(pre["held"]),
                    "remaining": 0, "mode_flipped": bool(flipped), **({"mode_waits": True} if flipped is None else {}), "detail": detail, **after}

        # stuck (or unverifiable): NO mode flip — never label live as PAPER
        names = _checked("open_text", sid, "")      # ── ACCOUNT_GUARD_20261224 ──
        if off:
            names += " (by the app's own records: compare with Kite first)" if names else ""
        opened = [t for t in [f"Still open: {names}." if names else _checked("closed_text", sid, "")] if t]
        detail += opened
        if off:                                     # ── ACCOUNT_GUARD_20261224 ──
            detail.append(NOT_RUNNING)
        watching = sid in _VERIFIERS                # ── KILL_PAPER_FLIP_20261123 ──
        if watching:
            gen = _WATCH_GEN[sid]
            _checked("watched", sid, None)          # ── ACCOUNT_GUARD_20261224 ──
            _spawn(lambda: _watch_and_flip(sid, gen))
            detail.append(f"watching: mode switches to PAPER by itself once "
                          f"flat (up to {int(WATCH_SECS // 60)} min)")
        write_audit_log(f"[KILL][{sid}][STUCK] closed={closed} "
                        f"remaining={remaining} waited={waited:.1f}s "
                        f"watching={watching} detail={detail}")
        waits = (_snx(sid, lambda m: m.kill_waits()) or "") if sold is not None else ""      # ── SNX_LIVE_SAFE_20261228 ── one order without an end: another press would not help
        if waits:
            detail = [d for d in detail if _mode(sid) != "PAPER" or not d.startswith("watching: ")]
            _notify_critical(f"{sid}: KILL waits for {waits}" + "".join(f" {t}" for t in pre["texts"]))
            record_alert("KILL_SWITCH", f"{sid}: KILL waits for {waits}", severity="error", strategy_id=sid)
            return {"ok": False, "strategy_id": sid, "closed": closed, "held": len(pre["held"]), "remaining": remaining, "mode_flipped": False,
                    "detail": detail, "watching": watching, "mode": _mode_said(sid)}
        _notify_critical(f"{sid} KILL INCOMPLETE — "
                         f"{'unverified' if remaining < 0 else remaining} "
                         f"position(s) still open. Mode NOT flipped"
                         + (" yet (it flips by itself once flat)" if watching else "")
                         + (f". {NOT_RUNNING}" if off      # ── ACCOUNT_GUARD_20261224 ── KILL again would not help
                            else ". Check Kite, then retry KILL.") + "".join(f" {t}" for t in pre["texts"] + opened))
        record_alert("KILL_SWITCH",
                     f"{sid}: KILL INCOMPLETE — "
                     f"{'unverified' if remaining < 0 else remaining} still "
                     f"open; mode NOT flipped. {NOT_RUNNING if off else 'Retry after checking Kite.'}",
                     severity="error", strategy_id=sid)
        return {"ok": False, "strategy_id": sid, "closed": closed, "held": len(pre["held"]),
                "remaining": remaining, "mode_flipped": False,
                "detail": detail, "watching": watching, **({"not_running": True} if off else {})}
    finally:
        _checked("ended", sid, None)                # ── ACCOUNT_GUARD_20261224 ──
        lock.release()