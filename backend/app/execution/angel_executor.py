# backend/app/execution/angel_executor.py
# ============================================================
# ACC2 BEGIN — Angel One order executor (secondary account)
#
# W1 SCOPE (probe-verified endpoints ONLY are implemented):
#   place_gtt_oco (LONG + SHORT), place_gtt_sl_only_long/short,
#   place_gtt_tp_only_long, cancel_gtt, cancel_gtt_verified,
#   get_gtts, resolve_symbol, LTP sanity read.
#
# Regular-order endpoints (place/modify/cancel order, order book,
# positions) are NOT yet live-verified (design doc §3.2). They raise
# AngelUnverifiedEndpointError — fail closed, no silent stubs. They
# get implemented in Wave 2 after the order-path probe.
#
# Probe-verified facts encoded here (2026-08-07):
#   - createRule: gttType "OCO" (camelCase); primary leg =
#     triggerprice/price, SL leg = stoplosstriggerprice/stoplossprice;
#     single transactiontype covers both legs (SELL = long protection,
#     BUY = short protection). Single-leg rules omit gttType and echo
#     back gttType "GENERIC".
#   - Success schema: status true + errorcode (lower). Failure schema:
#     success false + errorCode (camel). AG7002 = unregistered IP
#     (fatal config error, never retried).
#   - cancelRule requires {id, symboltoken, exchange}; ruleDetails
#     echoes full rule; statuses observed NEW / CANCELLED (~250ms).
#   - GTT expirydate is capped at CONTRACT expiry regardless of
#     timeperiod.
# ============================================================

import re
import time
from typing import Dict, List, Optional, Tuple

import requests

from app.brokers.angel_manager import AngelManager
from app.config.trading_config import MAX_QTY_PER_ORDER
from app.event_bus.audit_logger import write_audit_log
from app.execution.base_executor import BaseOrderExecutor
from app.execution.fill_pick import order_ts                             # ── NO_ANSWER_20261228 ──
from app.execution.zerodha_executor import ZerodhaOrderExecutor   # ── UI_SAY_IT_20261225 ── the one Trading switch check
from app.execution.zerodha_executor import _NOT_SENT_MARKS, _maybe_sent   # ── NO_ANSWER_20261228 ──
from app.marketdata.angel_instrument_resolver import AngelInstrumentResolver
from app.marketdata.angel_instrument_resolver import get_shared_resolver   # ── ANGEL_SCRIP_SYNC_20261030 ──
from app.marketdata.ltp_store import LTPStore

# ============================================================
# ACC2_W3 BEGIN — order-path implementation (2026-08-07)
# Payload shapes mirror the W2 probe (placeOrder body was accepted
# up to the IP gate) + SmartAPI docs. Facts already OBSERVED live:
#   - getRMS returns decimals as STRINGS ("0.0000") with nulls for
#     span/exposure fields -> parse with _f() coercion, never cast.
#   - getPosition returns data: null when flat -> null-guard to [].
#   - Failure schema on order path = success:false + camel errorCode
#     (same dual schema as GTT) -> shared parser holds.
# ORDER WRITES stay HARD-GATED behind ANGEL_ORDER_SCHEMA_VERIFIED
# until the Monday order-path probe confirms fill/order-book shapes.
# Flipping wiring live before that confirmation is forbidden.
# ============================================================
ANGEL_ORDER_SCHEMA_VERIFIED = True   # VERIFIED 2026-08-17 by W2 probe

ANGEL_BASE = "https://apiconnect.angelone.in"
EP_GTT_CREATE = ANGEL_BASE + "/rest/secure/angelbroking/gtt/v1/createRule"
EP_GTT_CANCEL = ANGEL_BASE + "/rest/secure/angelbroking/gtt/v1/cancelRule"
EP_GTT_DETAILS = ANGEL_BASE + "/rest/secure/angelbroking/gtt/v1/ruleDetails"
EP_GTT_LIST = ANGEL_BASE + "/rest/secure/angelbroking/gtt/v1/ruleList"
EP_LTP = ANGEL_BASE + "/rest/secure/angelbroking/order/v1/getLtpData"
# ACC2_W3 order-path endpoints
EP_PLACE = ANGEL_BASE + "/rest/secure/angelbroking/order/v1/placeOrder"
EP_CANCEL_ORDER = ANGEL_BASE + "/rest/secure/angelbroking/order/v1/cancelOrder"
EP_ORDERBOOK = ANGEL_BASE + "/rest/secure/angelbroking/order/v1/getOrderBook"
EP_POSITION = ANGEL_BASE + "/rest/secure/angelbroking/order/v1/getPosition"
EP_RMS = ANGEL_BASE + "/rest/secure/angelbroking/user/v1/getRMS"

_ONCE = (EP_PLACE, EP_GTT_CREATE)       # ── NO_ANSWER_20261228 ── sent twice, these are there twice

TICK = 0.05


class AngelNotReadyError(RuntimeError):
    """Session not trade-ready. Callers degrade to PAPER (fail closed)."""


class AngelIPNotRegisteredError(RuntimeError):
    """AG7002 — machine IP not registered on the SmartAPI app.
    Fatal configuration error. NEVER retried."""


class AngelUnverifiedEndpointError(NotImplementedError):
    """Endpoint not yet live-verified (Wave 2). Fail closed."""


# ── NO_ANSWER_20261228 BEGIN ── (TD-396, DEF-381) WAS: an order or a GTT whose answer was lost went out again through the next relay, and
# once more directly: up to three of them at Angel One, and the app knew one. Now it is looked for in Angel One's own list, by what is in it
# (Angel One gives no tag back), and never sent again blind: no_answer.py. What certainly never left, and every refusal, is as before.
class AngelNoAnswer(RuntimeError):
    """Angel One said neither yes nor no."""


_NOT_SAID = ("AB1004", "AB2000", "AB2001")      # "something went wrong", "error not specified", "internal error": no refusal of this order


def _may_be_there(e=None, status: Optional[int] = None, text: str = "") -> bool:
    """Can the order have reached Angel One? e: the call to the relay or to Angel One failed. status, text: what a relay answered."""
    if e is not None:
        return _maybe_sent(e)
    if status is not None and 400 <= status < 500:
        return False                            # the relay itself refused
    return not re.search(r"HTTP Error 4\d\d", text) and not any(m in text for m in _NOT_SENT_MARKS)     # (the relay's words for Angel One's answer)
# ── NO_ANSWER_20261228 END ──


def _tick(px: float) -> float:
    return max(TICK, round(round(px / TICK) * TICK, 2))


class AngelOneExecutor(BaseOrderExecutor):

    def __init__(self, manager: AngelManager,
                 resolver: Optional[AngelInstrumentResolver] = None):
        self._mgr = manager
        # ── ANGEL_SCRIP_SYNC_20261030 ── the process-wide resolver, so the
        # daily/boot download is seen here without re-reading the file.
        self._resolver = resolver or get_shared_resolver()
        self._relogin_attempted_at: float = 0.0
        self._sending: List[tuple] = []         # ── NO_ANSWER_20261228 ── (contract, side) of the orders that are on their way
        self._known_ids: set = set()            # … and the orders and GTTs whose number a caller already has

    # --------------------------------------------------
    # HTTP CORE
    # --------------------------------------------------

    # ── ACC2_RELAY ── order/GTT WRITES must egress from the registered
    # static IP or Angel returns AG7002. Desktops have rotating residential
    # IPs, so writes go through the SAME relay hosts the Zerodha executor
    # uses (relay_config.json), primary-first with failover and direct as
    # last resort — mirroring _relay_call. Reads stay direct (not IP-gated).
    _RELAY_PATHS = {
        EP_PLACE: "/rest/secure/angelbroking/order/v1/placeOrder",
        EP_CANCEL_ORDER: "/rest/secure/angelbroking/order/v1/cancelOrder",
        EP_GTT_CREATE: "/rest/secure/angelbroking/gtt/v1/createRule",
        EP_GTT_CANCEL: "/rest/secure/angelbroking/gtt/v1/cancelRule",
    }

    def _via_relay(self, url: str, payload: dict, op: str):
        """Response dict, or None when no relay handled it."""
        angel_path = self._RELAY_PATHS.get(url)
        if not angel_path:
            return None
        try:
            from app.execution.zerodha_executor import _load_relay_config
            cfg = _load_relay_config()
        except Exception:
            cfg = None
        if not cfg or not cfg.get("relays"):
            return None
        jwt = self._mgr.get_jwt()
        try:
            from app.config.angel_credentials_store import load_credentials
            creds = load_credentials()
        except Exception:
            creds = None
        if not jwt or not creds:
            return None

        relays = cfg["relays"]
        ordered = ([r for r in relays if r.get("is_primary")]
                   + [r for r in relays if not r.get("is_primary")])
        for entry in ordered:
            host = entry.get("host", entry.get("url", ""))
            rurl, secret = entry.get("url", ""), entry.get("secret", "")
            if not rurl or not secret:
                continue
            try:
                r = requests.post(
                    rurl.rstrip("/") + "/relay/angel",
                    headers={"Authorization": f"Bearer {secret}"},
                    json={"api_key": creds["api_key"],
                          "access_token": "angel",
                          "angel_path": angel_path,
                          "angel_jwt": jwt,
                          "angel_api_key": creds["api_key"],
                          "angel_payload": payload},
                    timeout=15,
                )
                if not r.ok:
                    if url in _ONCE and _may_be_there(status=r.status_code, text=str(getattr(r, "text", ""))):      # ── NO_ANSWER_20261228 ──
                        raise AngelNoAnswer(f"[{op}] no answer from Angel One via {host}: HTTP {r.status_code}")
                    write_audit_log(f"[ANGEL_RELAY][{op}] {host} "
                                    f"HTTP {r.status_code} - next relay")
                    continue
                write_audit_log(f"[ANGEL_RELAY][{op}] SUCCESS via {host}")
                return r.json()
            except AngelNoAnswer:                # ── NO_ANSWER_20261228 ──
                raise
            except Exception as e:
                if url in _ONCE and _may_be_there(e):     # ── NO_ANSWER_20261228 ──
                    raise AngelNoAnswer(f"[{op}] no answer from Angel One via {host} ({type(e).__name__})") from e
                write_audit_log(f"[ANGEL_RELAY][{op}] {host} err: {e} - next")
                continue
        write_audit_log(f"[ANGEL_RELAY][{op}][ALL_FAILED] direct fallback")
        return None

    def _post(self, url: str, payload: dict, op: str) -> dict:
        headers = self._mgr.auth_headers()
        if headers is None:
            raise AngelNotReadyError(f"[{op}] Angel session not trade-ready")

        relayed = self._via_relay(url, payload, op)   # ── ACC2_RELAY ──
        if relayed is not None:
            if relayed.get("status") is True:
                return relayed
            code = str(relayed.get("errorCode") or relayed.get("errorcode") or "")
            if code == "AG7002":
                raise AngelIPNotRegisteredError(
                    "Angel rejected the relayed call: the RELAY's IP is not "
                    "registered on the SmartAPI app.")
            if url in _ONCE and code in _NOT_SAID:         # ── NO_ANSWER_20261228 ──
                raise AngelNoAnswer(f"[{op}] Angel One via relay: {code} {relayed.get('message')}")
            raise RuntimeError(f"[{op}] Angel rejected via relay: "
                               f"{code} {relayed.get('message')}")
        r = None
        try:
            r = requests.post(url, headers=headers, json=payload, timeout=15)
            body = r.json()
        except Exception as e:
            write_audit_log(f"[ANGEL_EXEC][WARN] {op} network ERR={e}")
            if url in _ONCE and (_may_be_there(e) if r is None else _may_be_there(status=r.status_code)):      # ── NO_ANSWER_20261228 ──
                raise AngelNoAnswer(f"[{op}] no answer from Angel One ({type(e).__name__})") from e
            raise

        if body.get("status") is True:
            return body

        code = str(body.get("errorCode") or body.get("errorcode") or "")
        msg = body.get("message")

        if code == "AG7002":
            write_audit_log(
                f"[ANGEL_EXEC][FATAL] {op} AG7002 unregistered IP")
            raise AngelIPNotRegisteredError(
                "Angel rejected the call: this machine's IP is not the one "
                "registered on the SmartAPI app.")

        # One intraday auto re-login on auth-class errors (D3), rate-limited
        # to once per 60s so error storms cannot loop logins.
        if code.startswith("AG8") or "token" in str(msg).lower():
            now = time.time()
            if now - self._relogin_attempted_at > 60:
                self._relogin_attempted_at = now
                if self._mgr.relogin_once():
                    headers = self._mgr.auth_headers()
                    if headers is not None:
                        r = None
                        try:
                            r = requests.post(url, headers=headers,
                                              json=payload, timeout=15)
                            body = r.json()
                        except Exception as e:             # ── NO_ANSWER_20261228 ──
                            if url in _ONCE and (_may_be_there(e) if r is None else _may_be_there(status=r.status_code)):
                                raise AngelNoAnswer(f"[{op}] no answer from Angel One ({type(e).__name__})") from e
                            raise
                        if body.get("status") is True:
                            return body
                        code = str(body.get("errorCode") or body.get("errorcode") or "")
                        msg = body.get("message")

        write_audit_log(f"[ANGEL_EXEC][WARN] {op} rejected code={code} msg={msg}")
        if url in _ONCE and code in _NOT_SAID:             # ── NO_ANSWER_20261228 ──
            raise AngelNoAnswer(f"[{op}] Angel One: {code} {msg}")
        raise RuntimeError(f"[{op}] Angel rejected: {code} {msg}")

    # ── NO_ANSWER_20261228 BEGIN ── (TD-396, DEF-381)
    def _order_like(self, want: dict, mine: list, since: float):
        """(the order with this content that no caller has the number of, or None; could the list be read?) An order that was
        settled before `since` is an older one: from before a restart, or placed by hand."""
        body = self._get(EP_ORDERBOOK, "ORDER_BOOK")
        if body.get("status") is not True:
            return None, False
        from app.execution import broker_truth as _BT
        if (want["tradingsymbol"], want["transactiontype"]) in self._sending:
            return None, False                  # one just like it is on its way: whose this is cannot be told before it is over
        taken = (self._known_ids | _BT.app_order_ids()) - set(mine)
        for o in body.get("data") or []:
            oid = str(o.get("orderid") or "")
            if (oid and oid not in taken and o.get("tradingsymbol") == want["tradingsymbol"]
                    and str(o.get("transactiontype") or "").upper() == want["transactiontype"]
                    and int(self._f(o.get("quantity"))) == int(want["quantity"])
                    and (oid in mine or (abs(self._f(o.get("price")) - float(want["price"])) < 0.001
                                         and (order_ts(o) or since) >= since))):
                mine[:] = [oid]
                self._known_ids.add(oid)
                return o, True
        return None, True

    def _rule_like(self, want: dict):
        """The id of the GTT with this content that no caller has the number of, or None."""
        for g in self.get_gtts():
            gid = str(g.get("id") or "")
            if (gid and gid not in self._known_ids and g.get("tradingsymbol") == want["tradingsymbol"]
                    and str(g.get("transactiontype") or "").upper() == want["transactiontype"]
                    and "CANCEL" not in str(g.get("status") or "").upper()
                    and all(abs(self._f(g.get(k)) - float(want.get(k) or 0)) < 0.001 for k in ("qty", "triggerprice", "stoplosstriggerprice"))):
                return gid
        return None

    def _unanswered(self, e, op: str, symbol: str, want: dict) -> str:
        """Angel One said neither yes nor no. → the number of the order or GTT when it is there; else e, which then says so."""
        from app.execution import no_answer as NA
        since = NA._clock() - 120.0             # (its two calls can take 40 s together; the rest is for clocks that differ)
        write_audit_log(f"[NO_ANSWER][ANGEL-{op}] {symbol}: {e} — looking for it at Angel One, not sent again")
        mine: list = []
        rec = NA.Unanswered(self, op, symbol, lambda: self._order_like(want, mine, since), at="Angel One", there_as=want["tradingsymbol"])
        if op.startswith("GTT"):
            for gap in NA.FIRST_GAPS:
                NA._sleep(gap)
                try:
                    got = self._rule_like(want)
                except Exception as le:
                    write_audit_log(f"[NO_ANSWER][ANGEL-{op}] {symbol}: the list of GTTs cannot be read: {le!r}")
                    continue
                if got:
                    return got
        else:
            got = rec.wait(max(sum(NA.FIRST_GAPS), NA.OPENS.get(op, 0)))
            if got:
                return got
        NA.give_up(rec, e)
        raise e

    def _send(self, payload: dict, op: str, symbol: str) -> str:
        """One new order. → its number."""
        mark = (payload["tradingsymbol"], payload["transactiontype"])
        self._sending.append(mark)
        try:
            body = self._post(EP_PLACE, payload, op)
            oid = str((body.get("data") or {}).get("orderid") or "")
            if not oid:
                raise AngelNoAnswer(f"[{op}] placeOrder returned no orderid")
            self._known_ids.add(oid)            # (before it leaves _sending: _order_like)
        except AngelNoAnswer as e:
            no = e
        else:
            return oid
        finally:
            self._sending.remove(mark)
        return self._unanswered(no, op, symbol, payload)
    # ── NO_ANSWER_20261228 END ──

    # --------------------------------------------------
    # SYMBOLS / LTP
    # --------------------------------------------------

    def resolve_symbol(self, symbol: str) -> str:
        """── ACC2_DATA_KITE ── callers use this for display/lookup, not for
        Angel order payloads (those call _resolve_symbol_token, which DOES
        need the scrip master). Returning the Kite canonical symbol keeps
        paper/UI paths working with no Angel cache — matching
        ZerodhaOrderExecutor.resolve_symbol, which is the identity."""
        return symbol

    def _resolve_symbol_token(self, symbol: str) -> Tuple[str, str]:
        return self._resolver.resolve_from_kite_symbol(symbol)

    def _resolve_ltp(self, symbol: str) -> Optional[float]:
        """── ACC2_DATA_KITE 20260819 ── MARKET DATA ALWAYS COMES FROM KITE.

        D5 says Kite is the sole data source and Angel is execution-only,
        but this method previously priced off Angel's own LTP endpoint,
        which needs the Angel scrip master to map the symbol. NOTHING EVER
        CALLS AngelInstrumentResolver.sync(), so assert_fresh_for_live()
        raised on every call and this returned None — silently.

        Consequences observed 2026-08-19 with strategies bound to Account 2
        in PAPER mode:
          * SCALP_V3 hedge selection needs a REST premium for candidates
            outside the WS subscription; premium None -> no hedge -> NO
            TRADES ALL DAY on a strategy that always trades.
          * SCALP_V5 / IC_V2 exit pricing returned None, so paper exits
            recorded no exit price and the Trades page showed blank
            Gross/Net P&L.
        Paper mode must never depend on the ORDER broker for prices. Same
        REST-primary + LTPStore fallback the Zerodha executor uses.
        """
        ltp = None
        # ── ORDER_LTP_RETRY_20260911 ── up to 3 REST attempts, rate-limit
        # aware, every failure audited. One silent one-shot cost a whole
        # TSG day on 2026-09-09 (wing outside the ticker universe + a 09:16
        # REST burst).
        for attempt in range(1, 4):
            try:
                data_kite = self.broker_manager.get_data_kite()
                if not data_kite:
                    break
                quote = data_kite.ltp(f"NFO:{symbol}")
                rest_ltp = (quote or {}).get(f"NFO:{symbol}", {}).get("last_price")
                if rest_ltp and rest_ltp > 0:
                    ltp = float(rest_ltp)
                    break
                write_audit_log(f"[ANGEL][LTP_RETRY] {symbol} attempt {attempt}/3: "
                                f"empty quote")
            except Exception as e:
                write_audit_log(f"[ANGEL][LTP_RETRY] {symbol} attempt {attempt}/3: {e!r}")
                if attempt < 3:
                    time.sleep(1.1 if "too many requests" in repr(e).lower() else 0.4)
                continue
            if attempt < 3:
                time.sleep(0.4)
        if not ltp or ltp <= 0:
            try:
                ltp = LTPStore.get(symbol)
            except Exception:
                ltp = None
        return ltp

    def _resolve_ltp_angel(self, symbol: str) -> Optional[float]:
        """Angel-side LTP — trigger-band sanity ONLY, never for pricing
        paper fills. Requires a synced scrip master."""
        try:
            sym, tok = self._resolve_symbol_token(symbol)
            body = self._post(EP_LTP, {
                "exchange": "NFO", "tradingsymbol": sym, "symboltoken": tok,
            }, "LTP")
            return float(body["data"]["ltp"])
        except Exception:
            return None

    # --------------------------------------------------
    # GTT — VERIFIED SURFACE
    # --------------------------------------------------

    def _create_rule(self, payload: dict, op: str) -> str:
        try:
            body = self._post(EP_GTT_CREATE, payload, op)
        except AngelNoAnswer as e:                         # ── NO_ANSWER_20261228 ──
            body = {"data": {"id": self._unanswered(e, op, payload["tradingsymbol"], payload)}}
        rule_id = str((body.get("data") or {}).get("id"))
        if not rule_id or rule_id == "None":
            raise RuntimeError(f"[{op}] createRule returned no id: {body}")
        self._known_ids.add(rule_id)                       # ── NO_ANSWER_20261228 ──
        write_audit_log(f"[ANGEL_EXEC] {op} rule_id={rule_id} "
                        f"sym={payload['tradingsymbol']} qty={payload['qty']}")
        return rule_id

    def place_gtt_oco(self, symbol: str, qty: int, sl_price: float,
                      tp_price: Optional[float], last_price: Optional[float] = None,
                      direction: str = "LONG") -> str:
        """
        direction LONG  -> protecting a long  -> SELL rule
                           (target leg above, SL leg below)
        direction SHORT -> protecting a short -> BUY rule
                           (buy-back target below, SL leg above)
        tp_price None   -> SL-only single-leg rule (GENERIC).
        """
        sym, tok = self._resolve_symbol_token(symbol)

        if tp_price is None:
            if direction == "LONG":
                return self.place_gtt_sl_only_long(symbol, qty, sl_price)
            return self.place_gtt_sl_only_short(symbol, qty, sl_price)

        sl = _tick(sl_price)
        tp = _tick(tp_price)

        if direction == "LONG":
            txn = "SELL"
            primary_trigger, primary_limit = tp, _tick(tp * 0.997)
            sl_trigger, sl_limit = sl, _tick(sl * 0.995)
        else:  # SHORT
            txn = "BUY"
            primary_trigger, primary_limit = tp, _tick(tp * 1.003)
            sl_trigger, sl_limit = sl, _tick(sl * 1.005)

        return self._create_rule({
            "tradingsymbol": sym, "symboltoken": tok, "exchange": "NFO",
            "producttype": "CARRYFORWARD", "transactiontype": txn,
            "qty": qty, "disclosedqty": 0, "timeperiod": 1,
            "triggerprice": primary_trigger, "price": primary_limit,
            "gttType": "OCO",
            "stoplosstriggerprice": sl_trigger, "stoplossprice": sl_limit,
        }, f"GTT_OCO_{direction}")

    def _single_leg(self, symbol: str, qty: int, trigger: float,
                    txn: str, op: str) -> str:
        sym, tok = self._resolve_symbol_token(symbol)
        t = _tick(trigger)
        limit = _tick(t * (0.997 if txn == "SELL" else 1.003))
        return self._create_rule({
            "tradingsymbol": sym, "symboltoken": tok, "exchange": "NFO",
            "producttype": "CARRYFORWARD", "transactiontype": txn,
            "qty": qty, "disclosedqty": 0, "timeperiod": 1,
            "triggerprice": t, "price": limit,
        }, op)

    def place_gtt_sl_only_long(self, symbol: str, qty: int,
                               sl_price: float) -> str:
        return self._single_leg(symbol, qty, sl_price, "SELL", "GTT_SL_LONG")

    def place_gtt_sl_only_short(self, symbol: str, qty: int,
                                sl_price: float) -> str:
        return self._single_leg(symbol, qty, sl_price, "BUY", "GTT_SL_SHORT")

    def place_gtt_tp_only_long(self, symbol: str, qty: int,
                               tp_price: float) -> str:
        return self._single_leg(symbol, qty, tp_price, "SELL", "GTT_TP_LONG")

    # ---------------- cancel + verify ----------------

    def _rule_details(self, rule_id: str) -> dict:
        body = self._post(EP_GTT_DETAILS, {"id": rule_id}, "GTT_DETAILS")
        return body.get("data") or {}

    def cancel_gtt(self, gtt_id: str):
        det = self._rule_details(str(gtt_id))
        self._post(EP_GTT_CANCEL, {
            "id": str(gtt_id),
            "symboltoken": det.get("symboltoken"),
            "exchange": det.get("exchange", "NFO"),
        }, "GTT_CANCEL")

    def cancel_gtt_verified(self, gtt_id: str, retries: int = 4) -> bool:
        try:
            self.cancel_gtt(gtt_id)
        except AngelIPNotRegisteredError:
            raise
        except Exception as e:
            write_audit_log(f"[ANGEL_EXEC][WARN] cancel_gtt failed ERR={e}")
        for _ in range(max(1, retries)):
            try:
                status = str(self._rule_details(str(gtt_id))
                             .get("status", "")).upper()
                if "CANCEL" in status:
                    return True
            except Exception:
                pass
            time.sleep(0.5)
        write_audit_log(
            f"[ANGEL_EXEC][WARN] GTT {gtt_id} cancel NOT verified")
        return False

    def get_gtts(self) -> List[Dict]:
        body = self._post(EP_GTT_LIST, {
            # Status vocabulary beyond NEW/CANCELLED to be confirmed in W2;
            # over-asking is harmless (unknown statuses ignored server-side).
            "status": ["NEW", "ACTIVE", "SENTTOEXCHANGE", "FORALL"],
            "page": 1, "count": 100,
        }, "GTT_LIST")
        data = body.get("data") or []
        return data if isinstance(data, list) else []

    # --------------------------------------------------
    # ACC2_W3 — REGULAR ORDERS (probe-shaped; writes gated)
    # --------------------------------------------------

    def _get(self, url: str, op: str) -> dict:
        headers = self._mgr.auth_headers()
        if headers is None:
            raise AngelNotReadyError(f"[{op}] Angel session not trade-ready")
        r = requests.get(url, headers=headers, timeout=15)
        try:
            body = r.json()
        except Exception as e:
            write_audit_log(f"[ANGEL_EXEC][WARN] {op} bad response ERR={e}")
            raise
        return body

    def _gate_order_write(self, op: str):
        if not ANGEL_ORDER_SCHEMA_VERIFIED:
            raise AngelUnverifiedEndpointError(
                f"AngelOneExecutor.{op}: order path not yet live-verified "
                f"(W2 probe pending). Refusing write — fail closed.")

    @staticmethod
    def _f(v) -> float:
        """getRMS/positions return decimals as strings, sometimes null."""
        try:
            return float(v)
        except (TypeError, ValueError):
            return 0.0

    def _order_ltp(self, symbol: str) -> float:
        # D5: Kite ticks first; Angel LTP as fallback sanity source.
        try:
            ltp = LTPStore.get(symbol)
        except Exception:
            ltp = None
        if not ltp or ltp <= 0:
            ltp = self._resolve_ltp(symbol)
        if not ltp or ltp <= 0:
            raise RuntimeError(f"LTP unavailable for {symbol}")
        return float(ltp)

    def _place(self, txn: str, symbol: str, qty: int, limit_px: float,
               op: str) -> str:
        self._gate_order_write(op)
        if qty <= 0 or qty > MAX_QTY_PER_ORDER:
            raise RuntimeError(f"INVALID_QTY qty={qty} SYMBOL={symbol}")
        sym, tok = self._resolve_symbol_token(symbol)
        order_id = self._send({                            # ── NO_ANSWER_20261228 ──
            "variety": "NORMAL", "tradingsymbol": sym, "symboltoken": tok,
            "transactiontype": txn, "exchange": "NFO",
            "ordertype": "LIMIT", "producttype": "CARRYFORWARD",
            "duration": "DAY", "price": limit_px,
            "squareoff": "0", "stoploss": "0", "quantity": str(qty),
        }, op, symbol)
        if not order_id:
            raise RuntimeError(f"[{op}] placeOrder returned no orderid")
        write_audit_log(f"[ANGEL-{op}] ORDER_ID={order_id} SYMBOL={sym} "
                        f"QTY={qty} LIMIT={limit_px}")
        return order_id

    # ---- entries / exits (contracts mirror ZerodhaOrderExecutor) ----

    # ── UI_SAY_IT_20261225 ── (DEF-258) as on Zerodha, called ONLY where a position is OPENED (place_buy, which
    # also buys the hedges, and place_sell_entry): paused, this account went on opening LIVE trades. Exits,
    # stops, targets and cancels are never refused (DEF-243), so it must not move into _place, which they share.
    _ensure_trading_enabled = ZerodhaOrderExecutor._ensure_trading_enabled

    # ── ACC2_PST ── LIMIT BUY at a caller-supplied price (PST resting TP).
    # Angel product mapping: MIS -> INTRADAY, NRML -> CARRYFORWARD.
    def place_limit_buy(self, symbol: str, qty: int, price: float,
                        product: str = "MIS", tag: str = "") -> Optional[str]:
        self._gate_order_write("place_limit_buy")
        if qty <= 0 or qty > MAX_QTY_PER_ORDER:
            raise RuntimeError(f"INVALID_QTY qty={qty} SYMBOL={symbol}")
        sym, tok = self._resolve_symbol_token(symbol)
        oid = self._send({                                 # ── NO_ANSWER_20261228 ──
            "variety": "NORMAL", "tradingsymbol": sym, "symboltoken": tok,
            "transactiontype": "BUY", "exchange": "NFO",
            "ordertype": "LIMIT",
            "producttype": ("INTRADAY" if product == "MIS" else "CARRYFORWARD"),
            "duration": "DAY", "price": _tick(price),
            "squareoff": "0", "stoploss": "0", "quantity": str(qty),
        }, "LIMIT_BUY", symbol)
        if not oid:
            raise RuntimeError("[LIMIT_BUY] placeOrder returned no orderid")
        write_audit_log(f"[ANGEL-LIMIT-BUY] {sym} x{qty} @{price} "
                        f"product={product} ORDER_ID={oid}")
        return oid

    def place_buy(self, symbol: str, token: int, qty: int):
        self._ensure_trading_enabled()   # ── UI_SAY_IT_20261225 ──
        ltp = self._order_ltp(symbol)
        return (self._place("BUY", symbol, qty, _tick(ltp * 1.05), "BUY"),
                0.0, qty)

    def place_sell_entry(self, symbol: str, token: int, qty: int):
        self._ensure_trading_enabled()   # ── UI_SAY_IT_20261225 ──
        ltp = self._order_ltp(symbol)
        return (self._place("SELL", symbol, qty, _tick(ltp * 0.95),
                            "SELL_ENTRY"), 0.0, qty)

    def place_buy_exit(self, symbol: str, qty: int, reason: str) -> str:
        ltp = self._order_ltp(symbol)
        write_audit_log(f"[ANGEL-BUY-EXIT] {symbol} reason={reason}")
        return self._place("BUY", symbol, qty, _tick(ltp * 1.05), "BUY_EXIT")

    def place_market_sell(self, symbol: str, qty: int) -> str:
        ltp = self._order_ltp(symbol)
        return self._place("SELL", symbol, qty, _tick(ltp * 0.95),
                           "MARKET_SELL")

    # ---- order status (reads; always allowed) ----

    # ── ANGEL_STRICT_20261229 ── (TD-414, DEF-399) a refusal ({"status": false, "data": null}) is no answer. WAS: an empty
    # list, "no orders" and "nothing held". data null with status true is what a flat account looks like.
    def _read_ok(self, url: str, op: str) -> list:
        body = self._get(url, op)
        data = body.get("data")
        if body.get("status") is not True or not (data is None or data == "" or isinstance(data, list)):
            raise RuntimeError(f"[{op}] Angel One could not be read: {body.get('errorcode') or body.get('errorCode') or ''} "
                               f"{body.get('message') or ''}".strip())
        return data or []

    def get_orders(self) -> List[Dict]:
        return self._read_ok(EP_ORDERBOOK, "ORDER_BOOK")

    def get_order_fill(self, order_id: str) -> Dict:
        """Contract-identical to ZerodhaOrderExecutor.get_order_fill:
        status is normalized to UPPER (Angel returns lowercase) so
        callers' Kite-style comparisons (COMPLETE/REJECTED/...) hold.
        found=False must be treated as pending, never rejected."""
        empty = {"status": None, "avg_price": 0.0,
                 "filled_qty": 0, "pending_qty": 0, "found": False,
                 "status_message": ""}   # ── FLEET_EOD_ALERT_FIX_20260908 ──
        try:
            for o in self.get_orders():
                if str(o.get("orderid")) == str(order_id):
                    filled = int(self._f(o.get("filledshares")
                                         or o.get("filledquantity")))
                    total = int(self._f(o.get("quantity")))
                    return {
                        "status": str(o.get("status") or "").upper() or None,
                        "avg_price": self._f(o.get("averageprice")),
                        "filled_qty": filled,
                        "pending_qty": max(0, total - filled),
                        "found": True,
                        # ── FLEET_EOD_ALERT_FIX_20260908 ── Angel puts the
                        # rejection text in `text`.
                        "status_message": str(o.get("text") or ""),
                    }
        except Exception as e:
            write_audit_log(f"[ANGEL_EXEC][WARN] order fill fetch ERR={e}")
        return empty

    def get_last_avg_price(self, order_id: str) -> float:
        return self.get_order_fill(order_id)["avg_price"]

    def cancel_order(self, order_id: str):
        self._gate_order_write("CANCEL_ORDER")
        self._post(EP_CANCEL_ORDER,
                   {"variety": "NORMAL", "orderid": str(order_id)},
                   "CANCEL_ORDER")

    # ---- positions / funds (reads; dashboard + recovery) ----

    def get_open_positions(self) -> List[Dict]:
        """Angel One's own rows (netqty, its contract names): for the pages. Whatever decides about orders reads the strict
        one below. Raises when it cannot be read."""
        return self._read_ok(EP_POSITION, "POSITIONS")

    # ── ANGEL_STRICT_20261229 BEGIN ── (TD-414, DEF-399) the same promise as Zerodha's: None = not read, a list = what is
    # held. The rows come in the form every check of the app reads: its own contract name, `quantity`, NRML / MIS. Passed
    # through as Angel One sends them (netqty, NIFTY05JAN27...), a held position is "not there" to all of them.
    _PRODUCT = {"CARRYFORWARD": "NRML", "INTRADAY": "MIS"}
    # the order book and the stop list are NOT in the app's form (no tag, Angel One's names): callers ask is_angel()
    IS_ANGEL = True

    def get_open_positions_or_none(self) -> Optional[List[Dict]]:
        try:
            return [p for p in (self._app_row(r) for r in self.get_open_positions()) if p is not None]
        except Exception as e:
            write_audit_log(f"[ANGEL_EXEC][WARN] positions not read ERR={e}")
            return None

    def _app_row(self, r: dict) -> Optional[dict]:
        """One row in the app's form; None = closed (quantity 0). Raises when it cannot be said what it is."""
        qty = int(float(r["netqty"] if "netqty" in r else r["netquantity"]))
        if not qty:
            return None
        symbol = str(r.get("tradingsymbol") or "")
        # an option of an index the app trades MUST get the app's name; anything else cannot be a contract of the app
        if re.match(r"(NIFTY|BANKNIFTY)\d.*(CE|PE)$", symbol):
            symbol = self._resolver.kite_name(symbol)
        if not symbol:
            raise RuntimeError(f"position in {r.get('tradingsymbol')!r}: its name in the app cannot be told")
        product = str(r.get("producttype") or "").upper()
        return {"tradingsymbol": symbol, "quantity": qty, "product": self._PRODUCT.get(product, product),
                "exchange": r.get("exchange"), "average_price": self._f(r.get("netprice") or r.get("avgnetprice")),
                "last_price": self._f(r.get("ltp"))}
    # ── ANGEL_STRICT_20261229 END ──

    # ── ANGEL_SLOW_20261229 ── for pages: a refusal ({"status": false, "data": null}) is not "no positions" and not ₹0
    def _get_ok(self, url: str, op: str) -> dict:
        body = self._get(url, op)
        if body.get("status") is not True:
            raise RuntimeError(f"[{op}] Angel One said no: {body.get('errorcode') or body.get('errorCode') or ''} {body.get('message') or ''}".strip())
        return body

    def positions_for_page(self) -> List[Dict]:
        data = self._get_ok(EP_POSITION, "POSITIONS").get("data")
        return data if isinstance(data, list) else []

    def get_funds(self) -> Optional[Dict]:
        """For the D9 balance pill. OBSERVED: string decimals + nulls."""
        try:
            body = self._get_ok(EP_RMS, "RMS")
            d = body.get("data") or {}
            return {
                "net": self._f(d.get("net")),
                "available_cash": self._f(d.get("availablecash")),
                "utilised_debits": self._f(d.get("utiliseddebits")),
            }
        except Exception as e:
            write_audit_log(f"[ANGEL_EXEC][WARN] getRMS ERR={e}")
            return None

    # ---- legacy ABC surface ----

    def place_sl(self, symbol: str, qty: int, sl_price: float) -> str:
        # Legacy path unused by current managers; GTT flow supersedes it.
        return self.place_gtt_sl_only_long(symbol, qty, sl_price)

    def place_exit(self, symbol: str, qty: int, reason: str):
        return self.place_market_sell(symbol, qty)

# ACC2_W3 END
# ACC2 END