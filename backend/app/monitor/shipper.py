# backend/app/monitor/shipper.py — ── FLEET_MONITOR_20261127 ── (TD-110)
#
# Sends the outbox and the LIVE snapshot to the Fleet Monitor on the license
# droplet. Supervised by api_server like the liveness ping.
#
# TRANSPORT. HTTPS to the droplet's bare IP with SNI + Host set to the free
# sslip.io name, verified against the normal public CA bundle for that name:
# encrypted and authenticated, with no DNS lookup at all, so the free name
# service being down never stops the data. (No paid domain: TD-110.)
#
# CADENCE. Every TICK_S: unsent events, in seq order, up to BATCH per POST.
# The snapshot rides along every SNAP_OPEN_S while the market is open or the
# clock is in 09:10–15:45 IST on a weekday, and every SNAP_CLOSED_S otherwise; it doubles as the heartbeat the portal's
# online/offline badge reads. ── FLEET_LIVE_5S_20261127 ── SNAP_OPEN_S is 5 s (every tick: the portal is as fresh
# as the app's own Dashboard, which polls the same numbers every 5 s). The leg list goes only when a leg opened,
# closed or changed, or LEGS_FULL_S after the last one; otherwise "legs_same": true (the server keeps its legs). The server acks the highest seq it stored; only
# those rows are marked sent, so a lost reply resends (the server de-dups).
# ── FLEET_LEDGER_20261215 ── (TD-244) LEDGER. Every closed LIVE leg, read as the app's Analytics page reads it (monitor/ledger.py),
# rides along: new or changed rows after a scan every 5 min, 300 per POST; the whole history after a start (the
# droplet keeps rows by machine + trade id). Marked sent only when the droplet answers "ledger_acked".
#
# FAILURE. Never raises into the app. Transport errors back off 5 s → 5 min;
# a refused key/machine waits REFUSED_WAIT_S. One audit line per state change.
# Without a license key the loop idles. The server can pause an install
# ("enabled": false) without a release; events keep queueing meanwhile.
from __future__ import annotations

import asyncio
import os
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Tuple

from app.event_bus.audit_logger import write_audit_log
from app.monitor import outbox, snapshot, support   # ── SUPPORT_DOOR_20261214 ──
from app.monitor import ledger as ledger_mod   # ── FLEET_LEDGER_20261215 ──
from app.monitor import book_guard   # ── FLEET_BOOK_GUARD_20261218 ── a LIVE trade nobody announced

MONITOR_IP = "139.59.8.202"
MONITOR_HOST = "139-59-8-202.sslip.io"
INGEST_PATH = "/api/v1/ingest"
TICK_S = 5
BATCH = 200
SNAP_OPEN_S = 5            # ── FLEET_LIVE_5S_20261127 ── was 60
LEGS_FULL_S = 60
SNAP_CLOSED_S = 300
# ── FLEET_OPEN_CADENCE_20261127 ── (TD-119) every minute from 09:10 to 15:45 IST on weekdays, whatever
# the last snapshot said: the 09:1x pre-open snapshot said "closed", so the next
# one came 5 min later and the portal showed pre-market numbers until ~09:20.
# Fixed +05:30 offset (no DST; no tz database needed on Windows).
FAST_FROM_MIN = 9 * 60 + 10
FAST_TO_MIN = 15 * 60 + 45
_IST = timezone(timedelta(hours=5, minutes=30))


def fast_window(now: float) -> bool:
    d = datetime.fromtimestamp(now, _IST)
    m = d.hour * 60 + d.minute
    return d.weekday() < 5 and FAST_FROM_MIN <= m <= FAST_TO_MIN
BACKOFF_MAX_S = 300
REFUSED_WAIT_S = 1800
PAUSED_WAIT_S = 600
PRUNE_EVERY_S = 3600
GUARD_EVERY_S = 30         # ── FLEET_BOOK_GUARD_20261218 ── the trade book is checked against the alerts this often
TIMEOUT_S = 10.0
# ── SUPPORT_DOOR_20261214 ── (TD-176 piece 5) the droplet's reply carries waiting support requests, so the app
# must call even when it has nothing to send: a light poll (no snapshot) every SUPPORT_POLL_S when idle, and every
# tick for SUPPORT_FAST_S after a request arrived (an admin is working on this machine).
SUPPORT_POLL_S = 30
SUPPORT_FAST_S = 600


def endpoint() -> Tuple[str, str, Any]:
    """(url, sni/host name, verify). Env overrides are for tests only."""
    url = os.environ.get("SCALP_MONITOR_URL") or f"https://{MONITOR_IP}"
    host = os.environ.get("SCALP_MONITOR_SNI") or MONITOR_HOST
    verify: Any = os.environ.get("SCALP_MONITOR_CA") or True
    return url.rstrip("/") + INGEST_PATH, host, verify


def _identity() -> Optional[Dict[str, Any]]:
    try:
        from app.license.license_client import KEY_FILE, _read_text
        from app.license.machine_id import device_ids
        key = (_read_text(KEY_FILE) or "").strip()
        if not key:
            return None
        try:
            from app.license.version_check import _read_current_version
            ver = _read_current_version()
        except Exception:
            ver = None
        return {"key": key, **device_ids(), "app_version": ver}
    except Exception:
        return None


def post(body: Dict[str, Any]):
    import ssl

    import httpx
    url, host, ca = endpoint()
    verify: Any = ssl.create_default_context(cafile=ca) if isinstance(ca, str) else True
    with httpx.Client(verify=verify, timeout=TIMEOUT_S) as c:
        return c.post(url, json=body, headers={"Host": host}, extensions={"sni_hostname": host})


def _legs_hash(legs: Any) -> Optional[str]:
    """── FLEET_LIVE_5S_20261127 ── what identifies the leg list for the server: each leg's id, open/closed, qty,
    prices, times, reason and (closed) net. An open leg's live P&L is left out (it moves every tick; the portal
    shows open P&L from the totals and rows, not from legs). None = no list to compare."""
    if not isinstance(legs, list):
        return None
    import hashlib
    import json
    key = [(lg.get("id"), bool(lg.get("open")), lg.get("qty"), lg.get("entry"), lg.get("exit"), lg.get("entry_ts"),
            lg.get("exit_ts"), lg.get("reason"), None if lg.get("open") else lg.get("net"),
            lg.get("sl"), lg.get("tp"))   # ── FLEET_STRAT_DETAIL_20261221 ── a moved stop or target resends the list
           for lg in legs if isinstance(lg, dict)]
    return hashlib.sha1(json.dumps(key, default=str).encode()).hexdigest()


class Shipper:
    """One instance per process. step() does one cycle synchronously and
    returns the seconds to wait before the next; tests drive it directly."""

    def __init__(self, clock=time.time, poster=None, snap=None, ident=None, broker=None, ledger=None,   # ── FLEET_LEDGER_20261215 ── ledger
                 guard=None):                                                                          # ── FLEET_BOOK_GUARD_20261218 ──
        self.clock = clock
        self.poster = poster or post
        self.snap = snap or snapshot.build
        self.ident = ident or _identity
        # ── KITE_CHANGE_NOW_20261130 ── (TD-141) the Kite status the server last got; a change sends a snapshot now
        self.ready_now = broker or snapshot.trade_ready_now
        self.ready_sent: Optional[bool] = None
        self.next_snap = 0.0
        self.market_open = False
        self.legs_hash: Optional[str] = None      # ── FLEET_LIVE_5S_20261127 ── last leg list the server stored
        self.legs_sent_at = 0.0
        self.backoff = TICK_S
        self.next_prune = 0.0
        self.state: Optional[str] = None
        self.results: list = []                   # ── SUPPORT_DOOR_20261214 ── answers not yet taken by the droplet
        self.next_poll = 0.0
        self.support_fast_until = 0.0
        self.ledger = ledger or ledger_mod.Ledger()   # ── FLEET_LEDGER_20261215 ── (TD-244) the trade ledger
        self.guard = guard or book_guard.scan         # ── FLEET_BOOK_GUARD_20261218 ── (TD-295)
        self.next_guard = 0.0

    def _log_state(self, state: str, msg: str) -> None:
        if state != self.state:
            self.state = state
            write_audit_log(f"[MONITOR] {msg}")

    def step(self) -> float:
        now = self.clock()
        ident = self.ident()
        if ident is None:
            self._log_state("nokey", "no license key — fleet monitor idle")
            return 60.0
        if now >= self.next_prune:
            self.next_prune = now + PRUNE_EVERY_S
            try:
                outbox.prune(now)
            except Exception:
                pass
        events = outbox.pending(BATCH)
        snap_due = now >= self.next_snap
        if not snap_due and self.ready_sent is not None:
            # ── KITE_CHANGE_NOW_20261130 ── (TD-141) Anbu 30 Nov: logged in to Kite at 07:53, the portal showed it at 07:58
            # (before 09:10 a snapshot goes every 5 min). A Kite login / logout now goes at the next tick, at any hour.
            # Local and cheap: the broker watch's answer or the trade-ready flag; never a call to Kite.
            try:
                r = self.ready_now(now)
                if r is not None and bool(r) != self.ready_sent:
                    snap_due = True
                    snapshot._CHIP.clear()   # the snapshot re-reads the header chip, not its 30-s-old answer
            except Exception:
                pass
        poll_due = now >= self.next_poll or bool(self.results)   # ── SUPPORT_DOOR_20261214 ──
        try:                                                   # ── FLEET_LEDGER_20261215 ── rows the droplet still needs
            lrows = self.ledger.take(now)
        except Exception:
            lrows = []
        if not events and not snap_due and not poll_due and not lrows:
            return TICK_S
        body: Dict[str, Any] = {**ident, "epoch": outbox.epoch(), "events": events,
                                "dropped": outbox.dropped_total(), "client_ts": now}
        try:                                                   # ── SUPPORT_DOOR_20261214 ──
            body["support_on"] = support.enabled()
        except Exception:
            body["support_on"] = True
        if self.results:
            body["support_results"] = list(self.results[:20])
        if lrows:
            body["ledger"] = lrows                             # ── FLEET_LEDGER_20261215 ──
        legs_hash = None
        if snap_due:
            snap = self.snap()
            # ── FLEET_BOOK_GUARD_20261218 ── a LIVE leg in the trade book that no strategy announced gets its
            # event here (it rides the next tick). Before the legs are dropped as "same as last time".
            if now >= self.next_guard:
                self.next_guard = now + GUARD_EVERY_S
                try:
                    self.guard(snap.get("legs") if isinstance(snap, dict) else None, now)
                except Exception:
                    pass
            legs_hash = _legs_hash(snap.get("legs")) if isinstance(snap, dict) else None
            if (legs_hash is not None and legs_hash == self.legs_hash
                    and now - self.legs_sent_at < LEGS_FULL_S):   # ── FLEET_LIVE_5S_20261127 ──
                snap = {k: v for k, v in snap.items() if k != "legs"}
                snap["legs_same"] = True
                legs_hash = None
            body["snapshot"] = snap
        try:
            r = self.poster(body)
            code = int(getattr(r, "status_code", 0))
            data = r.json() if code == 200 else {}
        except Exception as e:
            self.backoff = min(BACKOFF_MAX_S, max(TICK_S, self.backoff * 2))
            self._log_state("down", f"monitor unreachable ({type(e).__name__}) — events kept, retrying")
            return float(self.backoff)
        if code in (401, 403):
            self._log_state("refused", f"monitor refused this install (HTTP {code}) — retry in 30 min")
            return float(REFUSED_WAIT_S)
        if code != 200 or not data.get("ok"):
            self.backoff = min(BACKOFF_MAX_S, max(TICK_S, self.backoff * 2))
            self._log_state("down", f"monitor answered HTTP {code} — events kept, retrying")
            return float(self.backoff)
        self.backoff = TICK_S
        acked = data.get("acked")
        if acked is not None:
            outbox.mark_sent(int(acked))
        if lrows:                                              # ── FLEET_LEDGER_20261215 ── only what the droplet stored
            n = data.get("ledger_acked")
            if isinstance(n, int) and not isinstance(n, bool) and n > 0:
                self.ledger.acked(lrows[:n])
            else:
                self.ledger.refused(now)               # an older droplet: again at the next scan, not every tick
        # ── SUPPORT_DOOR_20261214 ── the droplet has the answers it was sent; run the requests it carries
        if body.get("support_results"):
            del self.results[:len(body["support_results"])]
        reqs = data.get("support")
        if isinstance(reqs, list) and reqs:
            self.support_fast_until = now + SUPPORT_FAST_S
            try:
                self.results.extend(support.handle_all(reqs, ident.get("key") or "", now))
            except Exception as e:
                write_audit_log(f"[SUPPORT] request handling failed: {e!r}")
        self.next_poll = now + (TICK_S if now < self.support_fast_until else SUPPORT_POLL_S)
        if legs_hash is not None:          # ── FLEET_LIVE_5S_20261127 ── the server has this leg list now
            self.legs_hash, self.legs_sent_at = legs_hash, now
        if snap_due:
            s = body.get("snapshot") or {}
            self.market_open = bool(s.get("market_open"))
            b = s.get("broker")   # ── KITE_CHANGE_NOW_20261130 ──
            self.ready_sent = bool(b.get("trade_ready")) if isinstance(b, dict) else None
            fast = self.market_open or fast_window(now)          # ── FLEET_OPEN_CADENCE_20261127 ──
            self.next_snap = now + (SNAP_OPEN_S if fast else SNAP_CLOSED_S)
        if data.get("enabled") is False:
            self._log_state("paused", "monitor paused this install from the server")
            return float(PAUSED_WAIT_S)
        self._log_state("up", "connected to the fleet monitor")
        if self.results:
            return 0.5                       # ── SUPPORT_DOOR_20261214 ── answers go now, not at the next tick
        if lrows and self.ledger.pending:
            return 2.0                       # ── FLEET_LEDGER_20261215 ── the rest of the backfill, inside the droplet's 60 / min
        return 0.5 if len(events) >= BATCH else TICK_S


async def monitor_ship_loop() -> None:
    """Perpetual. Supervised by api_server."""
    write_audit_log("[MONITOR] ship loop started")
    sh = Shipper()
    loop = asyncio.get_event_loop()
    while True:
        try:
            wait = await loop.run_in_executor(None, sh.step)
        except Exception as e:                      # belt: never die
            write_audit_log(f"[MONITOR] loop error swallowed: {e!r}")
            wait = 60.0
        await asyncio.sleep(wait)
