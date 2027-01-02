# backend/app/event_bus/test_alert_words.py
#
# ── UI_SAY_IT_20261225 ── (TD-356) the words of the bell. An admin reads a plain sentence and the raw text under it; a
# standard licence reads a plain sentence with the strategy's code name, and nothing else is in the answer: no strategy id,
# no reason code, no order number, no raw text, no rule of a strategy. The alerts themselves (log, Telegram, Fleet Monitor)
# are not touched. The first part reads the source: every alert the app can raise must have words.
#   python3 scripts/run_suites.py backend/app/event_bus/test_alert_words.py        TC-UIAL-0060 … 0091, 0147 … 0153
import ast
import asyncio
import json
import re
import sys
import time
import types
from itertools import product
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.api import app_settings_api as API                  # noqa: E402
from app.config.strategy_display import STRATEGY_DISPLAY     # noqa: E402
from app.engine.scalp_common.live_exit import NOTHING_LEFT_WHY, ONLY_SO_MANY_WHY   # noqa: E402
from app.event_bus import alert_words as AW                  # noqa: E402
from app.event_bus import inapp_events as IE                 # noqa: E402
from app.execution.kill_switch import NOT_KEPT, PAPER_LATER    # noqa: E402   (── SETTINGS_KEPT_20270102 ──)
from app.license import license_state as LIC                 # noqa: E402

FAILS = []
SYM, SHOWN = "NIFTY26N1724500PE", "NIFTY 24500 PE 17 Nov"


def check(name, cond, detail=""):
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else f"  [{str(detail)[:1500]}]"))
    if not cond:
        FAILS.append(name)


def alert(code, text, sid="", severity="warning", ts=1000.0, id=1, **kw):
    return {"id": id, "ts": ts, "event_type": "ALERT", "strategy_id": sid, "symbol": "", "side": None, "mode": "live", "entry_price": None,
            "exit_price": None, "pnl": None, "severity": severity, "code": code, "message": text, **kw}


def one(evt, admin=True):
    said = AW._said([evt], admin)
    return said[0] if said else None


# ───────────────────────────── every alert in the source ─────────────────────────────
APP = Path(AW.__file__).resolve().parents[1]
RAISE = {"record_alert", "record_alert_once", "_alert", "_alert_once", "alert_once", "_bell", "_refuse", "_close_failed", "_tell", "_page", "_wk_page",
         "_blind",                                            # ── SNX_V1_20261228 ── Sphinx: what the day needs is not there yet
         "notify_channel_report"}                             # ── SLIP_REPORT_20261229 ── the evening report (its text is in BY_HAND)
CODE = re.compile(r"(?!LIVE$|PAPER$)[A-Z][A-Z0-9]*(_[A-Z0-9]+)+|WARMUP|FROZEN")
is_code = lambda t: bool(CODE.fullmatch(t)) and t not in STRATEGY_DISPLAY
called = lambda c: c.func.id if isinstance(c.func, ast.Name) else getattr(c.func, "attr", "")
FUNC = (ast.FunctionDef, ast.AsyncFunctionDef)


class Source:
    """One file: which texts can stand in an argument of a call. A text with a value in it gets a made-up value."""

    def __init__(self, path):
        self.calls, self.inside, self.sets, self.outer, self.funcs, self.back = [], {}, {}, {}, {}, {}
        self._walk(ast.parse(path.read_text(encoding="utf-8")), None)

    def _walk(self, node, func):
        for c in ast.iter_child_nodes(node):
            f = func
            if isinstance(c, FUNC):
                f = c
                self.outer[c] = func
                self.funcs[c.name] = c
            elif isinstance(c, ast.Call):
                self.calls.append(c)
                self.inside[c] = func
            elif isinstance(c, ast.Return) and c.value is not None:
                self.back.setdefault(func, []).append(c.value)
            for t in (c.targets if isinstance(c, ast.Assign) else [c.target] if isinstance(c, ast.AugAssign) else []):
                if isinstance(t, ast.Name):
                    self.sets.setdefault((func, t.id), []).append(c)
            self._walk(c, f)

    def arg(self, call, func, name):
        """What a call of func puts into the parameter `name`."""
        names = [x.arg for x in func.args.posonlyargs + func.args.args if x.arg not in ("self", "cls")]
        for k in call.keywords:
            if k.arg == name:
                return k.value
        return call.args[names.index(name)] if name in names and names.index(name) < len(call.args) else None

    def texts(self, n, func, deep=0):
        if isinstance(n, ast.Constant):
            return [str(n.value)]
        if isinstance(n, ast.IfExp):
            return self.texts(n.body, func, deep) + self.texts(n.orelse, func, deep)
        if isinstance(n, ast.JoinedStr):
            return self._glue([self.texts(v.value if isinstance(v, ast.FormattedValue) else v, func, deep) for v in n.values])
        if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
            return self._glue([self.texts(n.left, func, deep), self.texts(n.right, func, deep)])
        if isinstance(n, ast.Call) and called(n) == "str" and n.args:
            return self.texts(n.args[0], func, deep)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and self.funcs.get(n.func.id) in self.back and deep < 3 and "name" not in n.func.id:
            g = self.funcs[n.func.id]
            return list(dict.fromkeys(t for r in self.back[g] for t in self.texts(r, g, deep + 1)))[:60]
        if isinstance(n, ast.Name) and deep < 4:
            out, f = [], func
            while not out:
                here = self.sets.get((f, n.id), [])
                out = [t for a in here if isinstance(a, ast.Assign) for t in self.texts(a.value, f, deep + 1)]
                for a in here:
                    if isinstance(a, ast.AugAssign):
                        out = [o + t for o in out or [""] for t in self.texts(a.value, f, deep + 1)][:40] + out
                if not here and f is not None:
                    out = [t for c in self.calls if called(c) == f.name and self.inside[c] is not f and self.arg(c, f, n.id) is not None
                           for t in self.texts(self.arg(c, f, n.id), self.inside[c], deep + 1)]
                if f is None:
                    break
                f = self.outer[f]
            if out:
                return list(dict.fromkeys(out))[:60]
        said = ast.unparse(n).lower()
        return [SYM if "sym" in said else "TSG_V1" if re.search(r"\bsid|_sid|strategy_id|_name\(", said) else "2"]

    @staticmethod
    def _glue(parts):
        return ["".join(p) for p in list(product(*(p[:6] for p in parts)))[:80]]


found, unread, wrappers = [], set(), set()                    # (file, function, code, text)
for path in sorted(APP.rglob("*.py")):
    if path.name.startswith(("test_", "testkit", "e2e_")) or path.name in ("inapp_events.py", "alert_words.py") or "tests" in path.parts:
        continue
    if not re.search(r"record_alert|notify_critical|_alert\(", path.read_text(encoding="utf-8")):
        continue
    src = Source(path)
    for c in src.calls:
        name, f = called(c), src.inside[c]
        where = (path.name, f.name if f else "")
        # ── OWN_STOP_20270102 ── what an exit has to say is collected (say.append, _tell_in_turn) and sent when it is through: read where the text is made
        later = name in ("append", "_tell_in_turn") and c.args and isinstance(c.args[-1], ast.Dict) and "message" in [getattr(k, "value", "") for k in c.args[-1].keys]
        if later or name == "notify_critical" and c.args:
            d = c.args[-1] if later else c.args[0]
            if isinstance(d, ast.Name):
                d = next((a.value for a in src.sets.get((f, d.id), []) if isinstance(a.value, ast.Dict)), d)
            m = next((v for k, v in zip(d.keys, d.values) if getattr(k, "value", "") == "message"), None) if isinstance(d, ast.Dict) else None
            texts = [t for t in src.texts(m, f) if " " in t] if m is not None else []
            found += [(*where, "CRITICAL", t) for t in texts]
            if not texts:
                unread.add(where)
        elif name in RAISE:
            args = list(c.args) + [k.value for k in c.keywords if k.arg in ("code", "message", "msg")]
            if f is not None and any(isinstance(a, ast.Name) and a.id in [x.arg for x in f.args.args] and a.id == "code" for a in args[:2]):
                wrappers.add(where)                                         # inside a helper: its callers are read instead
                continue
            codes = [[t for t in src.texts(a, f, 2) if is_code(t)] for a in args[:2]]
            i = next((i for i, x in enumerate(codes) if x), None)
            if i is None:
                if name.startswith("record_alert"):
                    wrappers.add(where)
                continue
            texts = src.texts(args[i + 1], f) if len(args) > i + 1 else [""]
            found += [(*where, code, t) for code in codes[i] for t in texts]
        elif name == "_say" and len(c.args) == 3 and path.parent.name == "bb_options":   # (half, kind, text): _page puts the name before it
            found += [(*where, "CRITICAL", "Bobbin: " + t) for t in src.texts(c.args[2], f)]
        elif name == "_page" and path.name == "broker_truth.py":         # its helper is given by the strategies: these two codes
            found += [(*where, code, t) for t in src.texts(c.args[0], f) for code in ("IC_ORPHAN_GTT", "TMA_ORPHAN_GTT", "CRITICAL")]

# the texts a program cannot read there (made far from the call, or from parts): written down as they are
BY_HAND = [
    ("BROKER_SESSION", "Kite session ready at 09:27 — strategies can price and trade again.", "signed_in"),
    ("BROKER_SESSION", "Kite logged in at 08:41 — session ready for the open.", "signed_in"),
    ("BROKER_SESSION", "Kite is logged in but TRADING IS DISABLED (Connections) — LIVE strategies cannot place orders. LIVE strategies affected: IC_V2.", "paused"),
    ("CRITICAL", "Kite session LOST at 09:21 — strategies have no prices and cannot place orders. Log in to Kite again now. LIVE strategies affected: IC_V2, VET_V1.", "signed_out"),
    ("BROKER_SESSION", "Good morning — Kite is not logged in yet (08:30). Log in before 09:15; the app picks the session up by itself.", "login_first"),
    ("BROKER_SESSION", "Kite not logged in yet (08:46) — log in before 09:15. LIVE strategies affected: IC_V2.", "login_first"),
    ("CRITICAL", "Kite STILL NOT LOGGED IN at 09:10 — the market opens 09:15. Carried positions cannot be closed or marked until you log in.", "login_late"),
    ("CRITICAL", "ANOTHER SCALP TERMINAL (pc-2) is placing orders on this Zerodha account — new entries refused on this one (pc-1); exits continue. "
                 "Two instances double every order. Close the app on one machine NOW and check Kite positions.", "two_pcs"),
    ("CRITICAL", "ANOTHER SCALP TERMINAL (pc-2) is LIVE on this Zerodha account — new entries refused here; exits continue. Two engines on one account double every order.", "two_pcs"),
    ("CRITICAL", f"IC_V2 LIVE entry failed — L2 SELL {SYM} was REJECTED by Zerodha: \"Insufficient funds. Required margin is 1,43,000\".\nThe 2 leg(s) already filled were "
                 f"closed at once:\n  L3 BUY {SYM} 4.10 → 4.00\n  Unwind result ₹-13 before charges.\nNo live position is open.\nNo further live entry today.", "undone"),
    ("CRITICAL", f"IC_V2 LIVE entry failed — L2 SELL {SYM} was REJECTED by Zerodha.\n⚠ NOT confirmed closed — check Kite Positions NOW: L3 BUY {SYM}\nNo further live entry today.", "undone_open"),
    ("CRITICAL", "🔎 Backtest trust · VPS · to 17 Nov\nIcarus: ₹0.31 a unit (24 fills)", "report"),
    ("CRITICAL", "📊 Real trades against the backtest\n16 to 28 Dec 2026. All amounts are for 1 lot.\n\nVelvet\nNo order to compare: only orders at a planned time count, not a stop", "report"),   # ── SLIP_REPORT_20261229 ──
    ("CRITICAL", "🧪 Parity · 17 Nov\nVelvet 4 of 4", "report"),
    ("CRITICAL", f"🔎 Broker check — ORPHAN\nBroker holds -65 of {SYM}; no strategy holds it.\nCheck Kite.", "recon_orphan"),
    ("CRITICAL", f"🔎 Broker check — GHOST\nIcarus hold -65 of {SYM}, but the broker is flat.\nIt may have been closed outside the app.", "recon_ghost"),
    ("CRITICAL", f"🔎 Broker check — QTY\nBroker holds -65 of {SYM}; the app expects -130 (Icarus).\nLikely a partial fill or a partial exit.", "recon_qty"),
    ("CRITICAL", f"🔎 Broker check — FILLS\n{SYM}: today's fills differ — bought today: app 65 / Kite 130.\nStrategies: Icarus", "recon_fills"),
    ("CRITICAL", f"🔎 Broker check — PRICE\n{SYM}: the app booked a price Kite did not fill — SELL avg app 101.00 vs Kite 99.00.\nStrategies: Icarus", "recon_price"),
    ("NO_NEW_TRADES", f"Velvet: SELL {SYM} not opened, no new trades today (the account loss limit was reached at 11:02).", "no_new"),
    ("EXPIRED_SETTLE", "TMA_V2: carried LIVE position expired on 2026-11-17 while the app was not running — settled at NIFTY close 24,512.10 · no orders placed", "expired"),
    ("EXPIRED_SETTLE", f"TMA_V2: carried LIVE position {SYM} expired on 2026-11-17 while the app was not running. NIFTY settlement price unavailable — legs marked STALE.", "expired_no"),
    ("STILL_WORKING", "The app's timed jobs have stopped since 10:42: the end-of-day closes do not run. Restart the app.", "jobs_down"),
    ("STILL_WORKING_OK", "The app's timed jobs are running again (10:51). They had stopped at 10:42.", "jobs_ok"),
    ("STILL_WORKING", "The check of open orders has failed 5 times in a row. The app will not notice a missing order until it works again.", "check_down"),
    ("STILL_WORKING", "The 15:40 end-of-day close of Velvet did not run. A live position is still open. Check Kite.", "close_missed"),
    ("STILL_WORKING", "Velvet cannot see prices since 10:42. Its stop loss cannot act until they are back. Check Kite.", "no_view"),
    ("DISK_LOW", "Storage running low: 1.7 GB free on the app data volume (under 2 GB). No impact yet.", "disk"),
    # ── SNX_V1_20261228 ── Sphinx: one code with two meanings, told apart by the text
    ("SNX_PART_FILL", "SENSEX26D3185000CE: only 120 units were bought, the rest of the order was cancelled. The app goes on with these.", "part_bought"),
    ("SNX_PART_FILL", "SENSEX26D3185000CE: Zerodha shows 120 units, the app 200. It sells the 120 that are there; the others were closed outside the app. At what price is not known: ₹70.00 is counted for them, compare the result with Kite.", "part_there"),
    ("SNX_GAUGE_SHORT", "The range break is judged without NIFTY today: of the 8 earlier days needed, 0 are stored. A backtest can show other trades.", "one_short"),      # ── THIN_HISTORY_20261229 ──
    # ── SNX_LIVE_SAFE_20261228 ── a buy that is not settled is followed
    ("FILL_TIMEOUT", "SENSEX26D3185000CE: order 1 is not settled (status OPEN). The app asks Zerodha again until it is settled, cancels its rest, and watches and sells what it has "
                     "bought. No other buy before that.", "buy_open"),
    ("SNX_ORDER_OPEN", "SENSEX26D3185000CE: the buy order is still not settled after 5 minutes. The app asks Zerodha on, but a late fill would be a position the app does not know while it "
                     "gets no answer. Look at Orders and Positions in Kite, and cancel what is open of it.", "unsure"),
    ("NO_NEW_TRADES", "Sphinx: the order for SENSEX26D3185000CE is not settled at Zerodha yet, so BUY SENSEX26D3185100CE was not sent.", "buy_open"),
    ("NO_NEW_TRADES", "Sphinx: KILL is not finished, so BUY SENSEX26D3185100CE was not sent.", "kill_left"),
    ("NO_NEW_TRADES", "Sphinx: the order 261228000123 for SENSEX26D3185000CE from before the restart still works at Zerodha, so BUY SENSEX26D3185100CE was not sent. Look at Orders "
                      "and Positions in Kite.", "unsure"),
    ("NO_NEW_TRADES", "Sphinx: SENSEX26D3185000CE was bought before the restart and is in no trade of the app, so BUY SENSEX26D3185100CE was not sent. Look at Orders and Positions "
                      "in Kite.", "untracked"),
    ("NO_NEW_TRADES", "Sphinx: Zerodha's list of today's orders cannot be read, so BUY SENSEX26D3185100CE was not sent. Look at Orders and Positions in Kite.", "guard"),
    ("NO_NEW_TRADES", "Sphinx: the trade book cannot be read (OperationalError('database is locked')), so BUY SENSEX26D3185100CE was not sent. Look at Orders and Positions in "
                      "Kite.", "guard"),
    ("SNX_ORDER_SETTLED", "SENSEX26D3185000CE: the order is settled at Zerodha, 200 of 200 units were bought. The app goes on with these.", "order_known"),
    ("SNX_ORDER_SETTLED", "SENSEX26D3185000CE: the order is settled at Zerodha, 200 of 200 units were bought. The app sells them now.", "order_sold"),
    ("SNX_ORDER_SETTLED", "SENSEX26D3185000CE: the order is settled at Zerodha, 200 of 200 units were bought. They are sold again.", "order_sold"),
    ("SNX_ORDER_SETTLED", "SENSEX26D3185000CE: the order is settled at Zerodha, 200 of 200 units were bought. They are from an earlier day: the app sells them at 09:16.", "order_later"),
    ("SNX_ORDER_SETTLED", "SENSEX26D3185000CE: the order is settled at Zerodha, nothing was bought. The app buys again at the next signal.", "order_none"),
    ("SNX_ORDER_SETTLED", "SENSEX26D3185000CE: the order is settled at Zerodha, nothing was bought. The account holds 200 units of it that the app did not buy and does not watch. "
                          "The app buys again at the next signal.", "not_ours"),
    ("SNX_PART_FILL", "SENSEX26D3185000CE: Zerodha shows 100 units, the app 200. It sells the 100 that are there; the others were probably sold by the app's sale that Zerodha does "
                      "not list yet. At what price is not known: ₹70.00 is counted for them, compare the result with Kite.", "part_there"),
    ("SNX_OLD_SALE", "SENSEX26D3185000CE: 200 units were sold by an order of an earlier day, and the app does not know at what price. It counts them at ₹99.00: take the result of "
                     "this trade from Kite.", "no_price_exit"),
    ("SNX_SALE_OUT", "SENSEX26D3185000CE: no clear answer to the sale (ReadTimeout('read timed out')). It may be at Zerodha: the app looks for it there, and sends no second one "
                     "before it knows. Do not sell it in Kite meanwhile.", "sale_out"),
    ("SNX_SALE_OUT", "SENSEX26D3185000CE: the sale 261228000123 is not confirmed (status OPEN). It may still work at Zerodha: no second order is sent, asked again in 30 s. Do not sell "
                     "it in Kite meanwhile.", "sale_out"),
    ("SNX_EXIT_STUCK", "SENSEX26D3185000CE: the sale did not go through (OrderException('Insufficient funds')); tried again in 5 s", "stuck"),
    ("SNX_EXIT_STUCK", "SENSEX26D3185000CE: the sale 261228000123 ended CANCELLED with 40 of 200 units sold; the rest is tried again in 5 s. ", "stuck"),
    ("SNX_SHORT", "SENSEX26D3185000CE: the account is SHORT 200 units of it now, it was probably sold in Kite as well. Look at Positions in Kite and buy them back there.", "short_now"),
    ("SNX_UNSOLD", "SENSEX26D3185000CE: 200 units could not be sold before trading ended. The app sends no more orders today and sells them on the next trading day, right after the "
                   "market opens. Look at Positions in Kite.", "unsold"),
    ("SNX_UNSOLD", "SENSEX26D3185000CE: 200 units could not be sold before trading ended. It expires today: the exchange settles it at its closing price.", "unsold_last"),
    ("SNX_NOT_THERE", "SENSEX26D3185000CE: Zerodha shows no holding of it, but no sale explains that. No order is sent. The app looks again in 10 s, and books it as closed when "
                      "that stays so for 2 minutes.", "mismatch"),
    ("SNX_SOLD_TWICE", "SENSEX26D3185000CE: the account is SHORT 200 units of it now, a sale that Zerodha had not shown for a minute was filled after all. Look at Positions in "
                       "Kite and buy them back there.", "sold_twice"),
    ("SNX_SOLD_TWICE", "SENSEX26D3185000CE: a sale that Zerodha had not shown for a minute was filled after all, so 200 units were sold twice. The account may be SHORT 200 units of "
                       "it now: look at Positions in Kite and buy them back there.", "sold_twice"),
    ("SNX_SECOND_SALE", "SENSEX26D3185000CE: its units are sold, but a second sale 261228000123 is still open at Zerodha (status OPEN). Cancel it in Kite if you see it open there. "
                        "The app also takes it back, asked again in 5 s", "open_order"),
    ("SNX_NOTE_BAD", "the app's own note about its last real buy cannot be read (KeyError('lot_size')). Compare Sphinx's trade in the app with Orders and Positions in Kite.", "unsure"),
    # ── EMBER_F_20270101 ── Ember: which index it trades today, what it waits for, a day it gives up in the middle
    ("EMC_NIFTY_DAY", "Sensex's weekly contract ends today, but the app cannot read Sensex: its options are not in the broker's list of contracts. Ember trades NIFTY today instead.", "other_index"),
    ("EMC_NO_HISTORY", "No new trades: NIFTY: the option prices of only 12 of its last 30 sessions are stored on this computer, Ember needs 20. It starts by itself when they are there.", "no_history"),
    ("EMC_LOT_SIZE", "Settings say 70 units a lot for NIFTY, but a contract has 65: lots of 65 are traded today", "lot_size"),
    ("SPOT_MISSING", "No option prices of NIFTY since 11:05: Pause and Trend wait for them. They come back by themselves when the prices do.", "some_wait"),
    ("SPOT_MISSING", "no Sensex candle for 10:31 after 45 s — decisions wait for it (the stop and the last sale of an open trade still work)", "feed_down"),
    ("DAY_REFUSED", "day refused — no option prices of Sensex since 11:05: Ember buys nothing more today, its open trade is still sold by its rules and at its own price", "day_over"),
    ("DAY_REFUSED", "day refused — no BankNifty warm-up by 15:00 — not trading today", "no_prices_day"),
    ("DAY_REFUSED", "day refused — NIFTY: its options are not in the broker's list of contracts by 15:00 — not trading today", "no_prices_day"),
    ("NO_CHAIN", "NIFTY: its options are not in the broker's list of contracts: Ember buys nothing until it is there", "list_wait"),
    ("NO_CHAIN", "no Sensex weekly options listed: Sphinx buys nothing until it is there", "list_wait"),
    ("NO_CHAIN", "no BankNifty monthly options listed — Beacon waits for the list", "list_wait"),
    ("NO_CHAIN", "S1 chain snapshot failed — session skipped", "no_prices"),
    ("SNX_NO_PRICES", "Kite gives no option prices of Sensex since 10:31: the range break waits for them. The morning and the evening trade are still tried, option by option.", "opt_silent"),
    ("SNX_SHORT", "SENSEX26D3185000CE: the account is SHORT 200 units of it now, more of it was sold than bought, by the app or in Kite. Look at Positions in Kite and buy them back there.", "short_now"),
    # ── SAME_STRIKE_20270101 ── Timberwolf, where another strategy holds the same contract
    ("IC_EXIT_STUCK", f"IC_V2 overnight: {SYM} (L2, SHORT x195) — Zerodha has refused its exit until now. It stays open overnight without a stop order. "
                      "The app closes it at the next open. Check it in Kite", "open_night"),      # ── EXIT_AGAIN_20270102 ──
    ("TMA_EXIT_STUCK", f"TMA_V2 EOD: exit of {SYM} NOT CONFIRMED — {NOTHING_LEFT_WHY}. Hedge NIFTY26N1724300PE is being KEPT (not sold). The app looks again every minute.", "none_left"),
    ("TMA_EXIT_STUCK", f"TMA_V2 EOD: exit of {SYM} NOT CONFIRMED — {ONLY_SO_MANY_WHY.format(65)}. The app looks again every minute.", "none_left"),
    ("TMA2_KICKER_STUCK", f"TMA_V2: weekend kicker {SYM} x65: sale NOT CONFIRMED — {NOTHING_LEFT_WHY}. The app looks again every minute.", "none_left"),
    ("TMA_EXIT_STUCK", f"TMA_V2 EOD: buy-back of {SYM} x130 NOT FILLED — SHORT IS STILL OPEN. Hedge NIFTY26N1724300PE is being KEPT (not sold). App retries every minute. Broker: order REJECTED: "
                       "margin is short, KILL is closing it", "stuck"),
    ("KILL_SWITCH", "SNX_V1: KILL waits for the sale of SENSEX26D3185000CE: Zerodha has not said yet how it ended. The app asks again and sells what is left. Do not sell it in Kite "
                    "meanwhile. You need not press KILL again.", "kill_waits"),
    ("CRITICAL", "SNX_V1: KILL waits for the buy order of SENSEX26D3185000CE: Zerodha has not said yet how it ended. No trade is open. You need not press KILL again.", "kill_waits"),
    # ── SETTINGS_KEPT_20270102 ── (TD-455, DEF-466) KILL has closed it, and its settings cannot be read
    ("KILL_SWITCH", f"VET_V1 KILL: now flat. {PAPER_LATER}", "kill_later"),
    ("CRITICAL", f"SNX_V1 KILL: flat. {PAPER_LATER}{NOT_KEPT}", "kill_later"),
    ("KILL_SWITCH", "VET_V1 KILL: it was closed before, but its settings could not be read then. They can be read again: mode → PAPER.", "kill_ok"),
    ("CRITICAL", "VET_V1 KILL: its settings can be read again, but MODE FLIP FAILED. Set it to PAPER in Settings; it opens no new LIVE trade before that.", "kill_mode"),
    ("ENTRY_FAILED", f"VET_V1: KILL: SELL {SYM} refused — KILL has closed this strategy, and it is not on PAPER yet", "killed_hold"),
    ("NO_EXECUTOR", "SENSEX26D3185000CE cannot be sold: the app has no order connection. Sell it in Kite.", "sell_yourself"),
    ("NO_EXECUTOR", "SENSEX26D3185000CE: Live is on, but the app has no order connection — nothing bought", "cannot"),
    ("EOD_BACKSTOP", "SENSEX26D3185000CE: the 15:23 check could NOT sell it yet, the engine tries again; look at Positions in Kite — the engine's own sale did not run; investigate", "stuck"),
    # ── NO_ANSWER_20261228 ── an entry order that nobody can say anything about: not told as "no position is open"
    ("IC_UNWOUND", "IC_V2 LIVE entry failed at L2 (NOT CONFIRMED: NetworkException: Order request timed out) · 1 filled leg(s) closed, ₹-13", "unsure"),
    ("CRITICAL", f"IC_V2 LIVE entry failed — L2 SELL {SYM} was NOT CONFIRMED by Zerodha: \"NetworkException: Order request timed out\".\nThe 1 leg(s) already filled were closed at "
                 f"once:\n  L3 BUY {SYM} 4.10 → 4.00\n  Unwind result ₹-13 before charges.\nNobody can say yet whether that one order arrived: look at Orders and Positions in "
                 "Kite.\nNo further live entry today.", "unsure"),
    ("IC_HEDGE_KEPT", f"IC_V2: {SYM} (L3, LONG x65) is KEPT on purpose: nobody can say yet whether the short NIFTY26N1725000CE is open, and this leg covers it. Look in Kite under Orders "
                 f"and under Positions: buy back NIFTY26N1725000CE first if it is there, then sell {SYM}. The app does neither.", "hedge_kept"),
    ("TSG_HEDGE_KEPT", f"TSG_V1 LIVE entry failed at L2 (SELL {SYM} x65) — PLACE_FAIL: Order request timed out · unwound: L1, L3 · L4 NIFTY26N1722500PE kept: nobody can say yet whether "
                       f"{SYM} was sold. The app sells it once {SYM} is not open at the broker", "hedge_waits"),
    ("CRITICAL", f"VET_V1: nobody can say whether the main entry order on {SYM} reached Zerodha — the position may EXIST. Check Kite NOW. Entries FROZEN.", "unsure"),
]


# ── CLOSE_WORDS_20261225 (with HA_RESTART_20261225) ── Scenic and Scribe put their texts together from parts: the real class says each of them here
def closing_texts():
    """{(trouble, "bell" / "page", the state of the stop order): text}; the sale's trouble quotes a broker answer full of words of other kinds."""
    from app.engine.scalp_common import live_exit as LE
    out, now = {}, []
    real_alert, LE.record_alert = LE.record_alert, lambda code, text, **k: now.append(("bell", text))
    try:
        for stop in ("none", "fired", "off", "unsure"):
            row = {"open": True, "paper": False, "symbol": SYM, "qty": 65, "gtt": None if stop == "none" else "41230019", "order_id": "1", "entry_ts": 0, "legs": ()}
            for what, why in [("sale", "order REJECTED: broker not connected, no NIFTY spot candle, margin is short"), ("work", "251225000000001"),
                              ("check", "Kite's list of orders cannot be read"), ("gone", ""), ("blind", "Kite cannot be reached"),
                              ("wait", "its entry order is still open at Kite"), ("wait", "KILL is closing it"), ("book", "database is locked"),
                              ("over", "the market is closed"), ("over", "this contract expires today and stopped trading at 15:30"), ("fault", ""),
                              ("angel", "order REJECTED: margin is short, KILL is closing it"), ("maybe", "the market is closed"), ("maybe", "this contract expires today")]:
                x = LE.LiveExit("SCALP_V3", lambda: None, lambda: time, lambda tid: row, lambda *a: "", lambda *a: None)
                x._log, x._page = (lambda m: None), (lambda m: now.append(("page", m)))
                st = LE._Closing("t1", "SL", None)
                st.stop, st.stop_off = "fired" if stop == "fired" else None, "41230019" if stop == "off" else None
                if what in ("over", "maybe"):
                    st.last = "gone" if what == "maybe" else ""
                    x._tell_over(st, why)
                elif what == "angel":
                    x._unconfirmed(st, why)
                elif what == "fault":
                    st.first, x._go = True, lambda st: 1 / 0
                    x._keep(st, True)
                else:
                    for _ in range(15):
                        x._tell(st, what, why)
                for how, text in now:
                    out[(what + (" " + why[:4] if what in ("wait", "over", "maybe") else ""), how, stop)] = text
                now.clear()
    finally:
        LE.record_alert = real_alert
    return out


CLOSING = closing_texts()
found += [("live_exit.py", "closing_texts", "RECONCILE_NEEDED" if how == "bell" else "CRITICAL", t) for (_, how, _), t in CLOSING.items()]


# ── NO_ANSWER_20261228 ── an order without an answer: the real class says each of its texts here
def no_answer_texts():
    """[(kind it must be told as, text)]"""
    from app.execution import no_answer as NA
    out, now = [], []
    clock, sleep, NA._clock, NA._sleep = NA._clock, NA._sleep, lambda: 1000.0, lambda s: None
    left_, hand = NA._left, NA._closed_by_hand
    try:
        def one_of(op, at="Zerodha", qty=65, line=None, **kw):
            x = NA.Unanswered(types.SimpleNamespace(cancel_order=lambda i: None), op, SYM, lambda: (line, True), "T1", at)
            x.sid, x.qty = "TMA_V2", 0 if x.waiting else qty
            x._page, page = (lambda kind, text, severity: now.append(f"Timberwolf: {text}")), None
            for k, v in kw.items():
                setattr(x, k, v)
            return x

        def said(kind, x, do):
            do(x)
            out.extend((kind, t) for t in now)
            now.clear()

        def still_open(x):
            try:
                NA._still_open(x, types.SimpleNamespace(qty=65, text=lambda: ""))
            except NA.NotKnownYet:
                pass

        line = lambda st, done=0: {"order_id": "1", "status": st, "quantity": 65, "filled_quantity": done}
        for at in ("Zerodha", "Angel One"):
            for op, kind in (("BUY", "no_answer"), ("SELL_ENTRY", "no_answer"), ("SELL", "no_answer_exit"), ("BUY_EXIT", "no_answer_exit"),
                             ("LIMIT_BUY", "no_answer"), ("GTT_OCO", "no_answer_gtt")):
                said(kind, one_of(op, at), lambda x: x.say_unknown())
            said("no_answer", one_of("SELL_ENTRY", at, never=True), lambda x: x.say_unknown())
            for st, done in (("COMPLETE", 65), ("OPEN", 0), ("CANCELLED", 25)):
                said("answer_there", one_of("SELL", at, line=line(st, done)), lambda x: (x.look(), x.say_there()))
            for op, st, done, kind in (("BUY", "COMPLETE", 65, "late_there"), ("SELL_ENTRY", "OPEN", 25, "late_there"), ("BUY", "OPEN", 0, "late_there"),
                                       ("SELL", "COMPLETE", 65, "extra_pos"), ("SELL", "OPEN", 0, "extra_pos")):
                said(kind, one_of(op, at, line=line(st, done)), lambda x: (x.look(), x.take_back()))
            said("answer_refused", one_of("SELL", at, line=line("REJECTED"), said={"not known"}), lambda x: (setattr(x, "find", lambda: (setattr(x, "over", bool(now)) or line("REJECTED"), True)), x._watch()))
            said("answer_open", one_of("SELL", at, line=line("REJECTED"), said={"not known"}, last=True), lambda x: x._watch())
            said("late_taken", one_of("BUY", at, line=line("REJECTED"), said={"not known"}), lambda x: (x.look(), x.take_back()))
            for op in ("BUY", "SELL"):
                gone = iter([line("OPEN"), line("CANCELLED")])
                said("late_taken", one_of(op, at, find=lambda: (next(gone, line("CANCELLED")), True)), lambda x: (x.look(), x.take_back()))
            said("answer_again", one_of("SELL", at, never=True), lambda x: NA._before_exit(x, types.SimpleNamespace(text=lambda: "")))
            said("answer_open", one_of("SELL", at, never=True, t=0.0, said={"not known"}), lambda x: x._watch())
            for left, kind in ((0, "answer_gone"), (-65, "answer_gone"), (25, "answer_open"), (None, "answer_open")):
                NA._left, NA._closed_by_hand = (lambda rec, left=left: left), (lambda rec: 65)
                said(kind, one_of("SELL", at, never=True), lambda x: still_open(x))
            said("answer_never", one_of("BUY", at, never=True, t=0.0, said={"not known"}), lambda x: x._watch())
            said("no_answer", one_of("BUY", at, t=600.0, said={"not known"}), lambda x: (setattr(x, "find", lambda: (setattr(x, "over", True), False)), x._watch()))
    finally:
        NA._clock, NA._sleep, NA._left, NA._closed_by_hand = clock, sleep, left_, hand
    return out


NO_ANSWER = no_answer_texts()
found += [("no_answer.py", "_page", "CRITICAL", t) for _, t in NO_ANSWER]
STATIC = {("no_answer.py", "send"), ("broker_session_watch.py", "_emit"), ("engine_lease.py", "_maybe_page"), ("instance_guard.py", "_maybe_page"), ("trust_job.py", "_notify"),
          ("ic_group_manager.py", "_page"), ("ic_group_manager.py", "_tell_in_turn"), ("ic_group_manager.py", "_send_unwind_report"), ("tma2_trade_manager.py", "_page"),
          ("recon_core.py", "page"), ("gtt_monitor.py", "_page"), ("live_exit.py", "_page"), ("live_exit.py", "_tell"), ("live_exit.py", "_unconfirmed")}      # read at _say, by closing_texts(), and (recon_core.py: old stop orders of closed trades) at _page of broker_truth.py

print("── every alert of the source")
codes, known = {f[2] for f in found} - {"CRITICAL"}, set(AW.CODES) | set(AW.MIXED)
check("TC-UIAL-0060 every reason code in the source has words", len(codes) > 150 and codes <= known and not set(AW.CODES) & set(AW.MIXED), sorted(codes - known) or len(codes))
fallen = sorted({(f, n, c, t[:120]) for f, n, c, t in found if AW.kind_of(c, t) == "other" and (f, n) not in STATIC and t != "None"})     # (None: that call raises nothing)
check("TC-UIAL-0061 every alert text in the source has words of its own: a new one is added to alert_words.py", len(found) > 1000 and not fallen, fallen or len(found))
check("TC-UIAL-0062 this test sees every place that raises an alert: a new helper is added to RAISE, a text made elsewhere to BY_HAND",
      unread <= STATIC and {w[1] for w in wrappers} <= RAISE | {"notify_critical"}, (sorted(unread - STATIC), sorted(w for w in wrappers if w[1] not in RAISE)))
wrong = [(k, AW.kind_of("CRITICAL", t), t) for k, t in NO_ANSWER if AW.kind_of("CRITICAL", t) != k]
check("TC-UIAL-0156 an order to which the broker gave no answer: each text of it gets its own words, at Zerodha and at Angel One",
      len(NO_ANSWER) == 58 and sum("still not known" in t for _, t in NO_ANSWER) == 2 and not wrong, wrong or len(NO_ANSWER))
wrong = [(c, t[:70], AW.kind_of(c, t), k) for c, t, k in BY_HAND if AW.kind_of(c, t) != k]
check("TC-UIAL-0063 the login, two computers, broker check, half an entry and still-working texts each get their own words", not wrong, wrong)
texts = {(c, t) for _, _, c, t in found if " " in t} | {(c, t) for c, t, _ in BY_HAND}
coded = {}
for c, t in texts:
    if c != "CRITICAL":
        coded.setdefault(t, set()).add(AW.kind_of(c, t))
twice = [(t, AW.kind_of(c, t)) for c, t in texts if c == "CRITICAL" and t in coded]
differ = [(t[:120], k, coded[t]) for t, k in twice if k not in coded[t]]
check("TC-UIAL-0064 an alert that comes twice, once under its code and once as critical, is told in the same words both times",
      len(twice) > 40 and not differ, differ[:6] or len(twice))

print("── what a standard licence gets")
real, code = {r for r, _ in STRATEGY_DISPLAY.values()}, {c for _, c in STRATEGY_DISPLAY.values()}
BAD = re.compile("|".join(sorted(map(re.escape, set(STRATEGY_DISPLAY) | real), key=len, reverse=True))
                 + r"|[A-Z0-9]+_[A-Z0-9_]+|\d{9,}|(?i:\b(SL|TP|MTC|DTE|MTM|wings?|hedges?|targets?|condor|kicker|adjustment|premium|fail closed)\b)|\b(stops?|stop[- ]loss)\b|NIFTY\d")
bad, raw_seen, none = [], [], []
for c, t in sorted(texts):
    e = one(alert(c, t, sid="TSG_V1", symbol=SYM), admin=False)
    if e is None:
        none.append(AW.kind_of(c, t))
        continue
    sent = json.dumps({k: v for k, v in e.items() if k != "event_type"}, ensure_ascii=False)
    m = BAD.search(sent)
    if m:
        bad.append((c, m[0], sent[:200]))
    if set(e) != {"id", "ts", "event_type", "mode", "severity", "title", "text", "message", "action", "kind"} or e["message"] != e["text"] or e["kind"] not in ("", "signed_out", "signed_in"):
        raw_seen.append((c, sorted(e)))
check("TC-UIAL-0065 a standard licence never gets an id, a real name, a code, an order number or a rule, in no field of the answer", not bad, bad[:5])
check("TC-UIAL-0066 … and its answer has no field that could hold one", not raw_seen, raw_seen[:4])
check("TC-UIAL-0067 it does not get how a strategy works (adjustments, a moved stop, the evening reports) at all", set(none) == AW.NOT_FOR_STANDARD, sorted(set(none)))
lazy = [(c, e["title"], e["text"]) for c, t in sorted(texts) for a in (True, False) for e in [one(alert(c, t, sid="VET_V1", symbol=SYM), a)]
        if e and (not e["title"] or not e["text"] or "{" in e["title"] + e["text"] or len(e["title"]) > 62 or e["title"][-1] in ".:" or not re.match(r"[A-Z0-9₹]", e["text"]))]
check("TC-UIAL-0068 every alert has a short title and a text that begins like a sentence, for both licences", not lazy, lazy[:5])

print("── the words themselves")
said = lambda c, t, admin=True, **k: (lambda e: e and (e["title"], e["text"]))(one(alert(c, t, **k), admin))
TABLE = [
    ("DEAD_ENTRY", f"{SYM} (x): buy order rejected/cancelled/lapsed — no position taken.", "BB_V1",
     ("Bobbin BB V1: order not filled", f"The app has no trade from it. Look in Kite that no order or position for {SHOWN} is open."), "Bobbin: order not filled"),
    ("IC_MARGIN_BLOCK", "IC_V2 entry blocked: margin shortfall (required ₹1,12,000 + 10% headroom = ₹1,23,200, available ₹98,500)", "IC_V2",
     ("Icarus IC V2: not enough margin", "₹1,23,200 needed, ₹98,500 available. No order was sent."), "Icarus: not enough margin"),
    ("IC_GTT_FAIL", f"{SYM} SL GTT failed — tick-monitor only, retrying every 60s", "IC_V2",
     ("Icarus IC V2: stop not at Zerodha", f"{SHOWN} has no stop order at Zerodha. The app closes it by its own rules while it runs, so keep it running."),
     ("Icarus: keep the app running", f"{SHOWN} is not protected at Zerodha right now. The app closes it by its own rules while it runs.")),
    ("TMA_EXIT_STUCK", f"TMA_V2 EOD: short {SYM} is closed @4.10, but the hedge sell of NIFTY26N1724300PE x65 did NOT fill — long hedge still open. App retries every minute.", "TMA_V2",
     ("Timberwolf TMA V2: close not confirmed", "NIFTY 24300 PE 17 Nov may still be open. The app tries again. Check Orders and Positions in Kite."), "Timberwolf: close not confirmed"),
    ("MAX_LOSS", "VET_V1 hit its daily max-loss (P&L ₹-5,100, limit −₹5,000) — new entries paused for the rest of the session.", "VET_V1",
     ("Velvet VET V1: daily loss limit reached", "No new trades today."), ("Velvet: done for today", "It makes no new trades today.")),
    ("IC_ADJUST", f"IC_V2 adjustment CE: BUY {SYM} @ 12.5", "IC_V2", ("Icarus IC V2: note", f"Adjustment CE: BUY {SHOWN} @ 12.5"), None),
    ("TSG_EVENT", f"TSG_V1 ENTERED (LIVE) lots=1: L1 SELL {SYM}", "TSG_V1", ("Tigris TSG V1: trade opened", f"ENTERED (LIVE) lots=1: L1 SELL {SHOWN}"), None),
    ("EMC_NIFTY_DAY", "Sensex's weekly contract ends today, but the app cannot read Sensex: its options are not in the broker's list of contracts. Ember trades NIFTY today instead.", "EMC_V1",
     ("Ember EMC V1: trades NIFTY today", "Sensex's weekly contract ends today, but the app cannot read Sensex, so it takes NIFTY instead."), ("Ember: trades NIFTY today", "The app cannot read Sensex today.")),   # ── EMBER_F_20270101 ──
    ("EMC_NO_HISTORY", "No new trades: NIFTY: the option prices of only 12 of its last 30 sessions are stored on this computer, Ember needs 20. It starts by itself when they are there.", "EMC_V1",
     ("Ember EMC V1: no new trades yet", "Option prices of its last days are missing on this computer. It starts by itself when they are there."), "Ember: no new trades yet"),
    ("EMC_LOT_SIZE", "Settings say 70 units a lot for NIFTY, but a contract has 65: lots of 65 are traded today", "EMC_V1",
     ("Ember EMC V1: units per lot do not fit", "Settings say 70 units a lot for NIFTY, but a contract has 65: lots of 65 are traded today"),
     ("Ember: lot size corrected", "The app uses the contract's own lot size today.")),
    ("DAY_REFUSED", "day refused — no Sensex prices since 11:05: Ember buys nothing more today", "EMC_V1",
     ("Ember EMC V1: no more new trades today", "The prices it needs have stopped. An open trade is still sold by its rules."), ("Ember: no more new trades today", "Its prices have stopped. An open trade is still closed by the app.")),
    ("SUPPORT_CHANGE", "Changed by support (support): VET_V1 lots 2 → 3", "",
     ("Settings changed by support", "Changed by support (support): Velvet VET V1 lots 2 → 3"), ("Settings changed by support", "Support changed a setting of Velvet.")),
    ("LIVE_SIZER", "Live sizer suggests: IC_V2 2 → 3 lots (account ₹5,00,000). Suggest-only — change lots in Settings if you agree.", "",
     ("Lot sizes: a change is suggested", "Icarus IC V2 2 → 3 lots. Nothing changes until you do it in Settings."), ("Lot sizes: a change is suggested", "Icarus 2 → 3 lots. Nothing changes until you do it in Settings.")),
    ("DISK_LOW", "Storage running low: 1.7 GB free on the app data volume (under 2 GB). No impact yet.", "",
     ("The disk is nearly full", "1.7 GB left. Free some space, otherwise trades cannot be saved."), "The disk is nearly full"),
    ("CLOSE_ALL", "Close everything: closed Icarus, Velvet. No LIVE position is left open.", "",
     ("Close everything", "Closed Icarus IC V2, Velvet VET V1. No LIVE position is left open."), ("Close everything", "Closed Icarus, Velvet. No LIVE position is left open.")),
    ("CRITICAL", "Account loss limit: LIVE trades are down ₹62,300 today. No new LIVE trades today (your limit is ₹60,000). Open trades keep their stops and exits. You can allow new trades again on the Dashboard.", "",
     ("Account loss limit", "LIVE trades are down ₹62,300 today. No new LIVE trades today (your limit is ₹60,000). Open trades keep their stops and exits. You can allow new trades again on the Dashboard."),
     ("Account loss limit", "LIVE trades are down ₹62,300 today. No new LIVE trades today (your limit is ₹60,000). Open trades are still closed by the app. You can allow new trades again on the Dashboard.")),
    ("STILL_WORKING", "Velvet cannot see prices since 10:42. Its stop loss cannot act until they are back. Check Kite.", "VET_V1",
     ("Velvet VET V1: cannot see prices", "Velvet VET V1 cannot see prices since 10:42. Its stop loss cannot act until they are back. Check Kite."),
     ("Velvet: cannot see prices", "Velvet cannot see prices since 10:42. The protection cannot act until they are back. Check Kite.")),
    ("STILL_WORKING", "The 15:40 end-of-day close of Velvet did not run. A live position may still be open. Check Kite, and close it there.", "VET_V1",
     ("Velvet VET V1: a closing did not run", "The 15:40 end-of-day close of Velvet VET V1 did not run. A live position may still be open. Check Kite, and close it there."),
     ("Velvet: a closing did not run", "The end-of-day close of Velvet did not run. A live position may still be open. Check Kite, and close it there.")),
    ("STOP_MISSING", f"Stop check: {SYM}\n65 sold, and there is no active stop at Zerodha.\nCheck it in Kite: place a stop or close the position.", "",
     ("Check a stop at Zerodha", f"{SHOWN}\n65 sold, and there is no active stop at Zerodha.\nCheck it in Kite: place a stop or close the position."),
     ("Check a position in Kite", f"The app's own check found that {SHOWN} is not protected at Zerodha as it should be. Look at the position and its GTT in Kite.")),
]
for title, admin in (("TC-UIAL-0069 what an admin reads: the code name with its id, the contract in words, a plain sentence", True), ("TC-UIAL-0070 what a standard licence reads for the same alerts", False)):
    out = []
    for c, t, sid, a, b in TABLE:
        want, got = a if admin else b, said(c, t, admin, sid=sid)
        if (got[0] if isinstance(want, str) else got) != want:
            out.append((c, got, want))
    check(title, not out, out)
shown = [AW._CONTRACT.sub(AW._contract, x) for x in (SYM, "NIFTY26NOV24500CE", "NIFTY17NOV2624500PE", "BANKNIFTY26DEC52000CE", "NIFTY2710524500CE",
                                                     "ABC26NOV1400CE", "ABC26NOV262.5PE", "NIFTY26NOVFUT", "TMA_V2 KILL")]
check("TC-UIAL-0071 a contract is written the way it is spoken: weekly, monthly, as Angel One writes it, and the user's own ones",
      shown == [SHOWN, "NIFTY 24500 CE Nov", SHOWN, "BANKNIFTY 52000 CE Dec", "NIFTY 24500 CE 5 Jan", "ABC 1400 CE Nov", "ABC 262.5 PE Nov", "NIFTY future Nov", "TMA_V2 KILL"], shown)
e = one(alert("IC_GTT_FAIL", f"{SYM} SL GTT failed", sid="IC_V2", severity="critical"))
check("TC-UIAL-0072 an admin keeps the alert as it was raised, with its raw text as a second line",
      e["message"] == e["raw"] == f"{SYM} SL GTT failed" and e["code"] == "IC_GTT_FAIL" and e["severity"] == "error" and e["strategy_id"] == "IC_V2"
      and one(alert("IC_MTC", f"{SYM} SL moved to cost 40", sid="IC_V2"))["raw"] == "", e)

print("── the words say no more than the app knows (the review of 25 Dec 2026)")
kind_text = lambda c, t: (lambda k: (k, AW.KINDS[k][2]))(AW.kind_of(c, t))
half = ["TSG_V1 LIVE entry failed at L2 (SELL %s x65) — Insufficient funds · partial 25/65 flattened · unwound: L3, L4" % SYM,
        "TSG_V2 LIVE entry failed at L3 (BUY %s x65) — no broker reason · unwound: nothing open" % SYM]
got = [kind_text(c, t) for t in half for c in ("TSG_ENTRY_UNWIND", "CRITICAL")]
check("TC-UIAL-0086 Tigris stopped halfway: its closing orders are not confirmed when the alert is raised, so the words do not say that nothing is open",
      {k for k, _ in got} == {"undone_look"} and all("Look at Positions in Kite" in x and not re.search(r"No position|has been closed", x) for _, x in got)
      and "Nothing was opened" not in kind_text("TSG_LANDING_FAIL", "x")[1] and AW.kind_of("CRITICAL", next(t for _, t, k in BY_HAND if k == "undone")) == "undone", got)
second = "IC_V4: second condor entry failed at H2 — 1 filled leg(s) closed"
got = [kind_text(c, second) for c in ("IC_UNWOUND", "CRITICAL")]
check("TC-UIAL-0087 an extra trade that stopped halfway leaves the first one open: the words say so, and do not say what the extra trade is",
      {k for k, _ in got} == {"undone_second"} and all("No position is open" not in x and "still watched" in x and "condor" not in x for _, x in got)
      and all(AW.kind_of(c, second + " · ⚠ legs still open — check Kite") == "undone_open" for c in ("IC_UNWOUND", "CRITICAL")), got)
unknown = [("ENTRY_TIMEOUT", f"{SYM} (x): sell not filled in 50s — cancelled, no position."), ("BUY_DEAD", f"{SYM} order CANCELLED"), ("BUY_FAIL", f"{SYM}: ReadTimeout('no answer')"),
           ("DEAD_ENTRY", f"{SYM} (CE): buy order placement failed (no answer). No position opened."), ("DEAD_ENTRY", f"{SYM} (x): CANCELLED — no position opened"),
           ("CRITICAL", f"SCALP entry CANCELLED for {SYM} (x)\nno position opened"), ("V3_DEAD_ENTRY", f"{SYM}: entry LAPSED — no position opened."),
           ("DEAD_ENTRY", f"{SYM} (CE): buy order rejected/cancelled/lapsed — no position taken."), ("CRITICAL", f"SCALP_V3: entry order CANCELLED (unfilled) — {SYM}. The earlier TRADE ENTRY did NOT become a position.")]
sure = [("BUY_DEAD", f"{SYM} order REJECTED"), ("V5_DEAD_ENTRY", f"{SYM}: entry REJECTED — no position opened."), ("DEAD_ENTRY", f"{SYM} (x): REJECTED — no position opened"),
        ("CRITICAL", f"SCALP entry REJECTED for {SYM} (x)\nno position opened"), ("DEAD_ENTRY", f"{SYM} (CE): buy order rejected — phantom removed, monitoring rolled back. No position opened."),
        ("CRITICAL", f"HA_V1 entry order REJECTED for {SYM} (CE)\ntrade_id=1 — no position opened.")]
check("TC-UIAL-0088 only an order that Zerodha rejected is told as 'no position was opened'; after a cancel or a lost answer the user is asked to look in Kite",
      all(AW.kind_of(c, t) == "no_trade" for c, t in unknown) and all(AW.kind_of(c, t) == "rejected" for c, t in sure)
      and "Look in Kite" in AW.KINDS["no_trade"][2] and "No position" not in AW.KINDS["no_trade"][2], [(c, t[-40:], AW.kind_of(c, t)) for c, t in unknown + sure])
CLAIM = re.compile(r"[Nn]o position (is|was)|[Nn]othing was opened|(is|are|was|were|has been|have been|has|have) (already )?closed", re.I)
CHECKED = {"rejected", "not_filled",                                    # Zerodha said no; cancelled and confirmed with nothing filled
           "undone", "undone_second", "undone_restart",                 # raised after the closing orders were confirmed, otherwise undone_open
           "closed_there", "part_there", "odd_price", "open_order", "old_stop_gone", "carry_done", "kill_closed", "kill_look",  # read at Zerodha or from the confirmed closes
           "carry_note", "account_stop", "carry_old", "account_wait", "paper_late", "recon_ghost"}   # not about a close that has happened
claims = {k for k, v in AW.KINDS.items() if CLAIM.search(re.sub(r"[^.]*[Ll]ook [^.]*Kite that[^.]*\.", "", v[2] + " " + v[5]))}
check("TC-UIAL-0089 words that say something is closed, or that nothing is open, stand only where the code that raises the alert has checked it: a new one is checked and added here",
      claims <= CHECKED, sorted(claims - CHECKED))

check("TC-UIAL-0090 Breaker without prices at its first session: that trade is skipped, not the day (the second session can still trade)",
      all("no trade today" not in str(one(alert(c, "x", sid="BRK_V1"), a)).lower() for c in ("NO_CHAIN", "NO_ENTRY_QUOTE") for a in (True, False))
      and "no trade today" in str(one(alert("TSG_NO_CHAIN", "x", sid="TSG_V1"), True)).lower())
waits = [one(alert("NO_CHAIN", t, sid=sid), admin) for sid, t in (("EMC_V1", "NIFTY: its options are not in the broker's list of contracts: Ember buys nothing until it is there"),
                                                                  ("BB_V3", "no BankNifty monthly options listed — Beacon waits for the list")) for admin in (True, False)]
check("TC-EMF-0555 the contract list is missing and the strategy waits for it: the alert says that it waits, not that a trade was skipped",
      all("no new trades yet" in str(w) and "starts by itself" in str(w) and "skipped" not in str(w) for w in waits), waits)
check("TC-UIAL-0091 a part that was not placed: no sentence claims that the trade goes on (it can be closed already)",
      "goes on" not in str(one(alert("IC_ADJ_DROPPED", "adjustment dropped", sid="IC_V4"), False)))
import app.execution.kill_switch as KS
left = [str(one(alert("KILL_SWITCH", f"VET_V1: KILL INCOMPLETE — 1 still open; mode NOT flipped. {KS.NOT_RUNNING}"), False)),
        str(one(alert("CRITICAL", f"Scala: the exit of {SYM} is not confirmed, so the position may still be open. Check the broker now, and close it there if it is open. Its stop is GTT 41230019: once the position is closed, delete that too if it is still there.", sid="SCALP_V1"), False))]
check("TC-UIAL-0147 whoever is told to close a position in Kite by hand is told to delete its stop order too: left behind, it opens a new position",
      all("in Kite" in t and "GTT order" in t for t in left) and "Close its positions" in left[0], left)

print("── a LIVE trade that is being closed, or watched again after a restart (the four fixes of 25 Dec 2026)")
KIND = {"sale bell": "stuck", "sale page": "stuck_halt", "work bell": "unsure", "work page": "unsure", "check bell": "stuck", "check page": "close_yourself", "gone bell": "mismatch",
        "gone page": "mismatch", "blind bell": "closing_slow", "blind page": "sell_yourself", "wait its  page": "stuck", "wait KILL page": "stuck", "book bell": "close_book",
        "book page": "close_book", "over the  page": "over", "over this page": "over", "maybe the  page": "over", "maybe this page": "over", "angel page": "angel_unsure", "fault page": "close_yourself"}
got = {(f"{w} {h}", s): AW.kind_of("RECONCILE_NEEDED" if h == "bell" else "CRITICAL", t) for (w, h, s), t in CLOSING.items()}
check("TC-UIAL-0148 Scenic and Scribe: every trouble while a trade is closed gets its own words, whatever the broker's answer in it says",
      {k for k, _ in got} == set(KIND) and all(KIND[k] == v for (k, _), v in got.items()), {k: v for k, v in got.items() if KIND.get(k[0]) != v} or set(KIND) ^ {k for k, _ in got})
src_of = lambda file, rx: {t for f, _, _, t in found if f == file and re.search(rx, t)}
HA, BB, TW = "ha_trade_manager.py", ("gtt_monitor.py", "bb_trade_manager.py"), "tma2_trade_manager.py"
WANT = [(HA, rx, k) for rx, k in (
    (r"Harbor did not buy", "double"), (r"no broker session", "sell_yourself"), (r"will not close it today", "sell_yourself"), (r"sent that sell already", "unsure"),
    (r"what became of it", "unsure"), (r"positions cannot be read since", "closing_slow"), (r"orders cannot be read, so", "closing_slow"), (r"its buy order \S+ is still working and", "entry_open"),
    (r"no sell order explains it", "mismatch"), (r"does not show its lots", "mismatch"), (r"tries again every half minute until", "stuck"), (r"has ended for today", "over"),
    (r"target order \S+ could not be cancelled", "old_stop"), (r"could not read the target orders", "old_stop"), (r"has fired too", "extra_pos"), (r"could not be placed after the restart", "no_stop"),
    (r"no longer at Zerodha after the restart", "stop_back"), (r"again after the restart: stop", "went_on"), (r"has two open", "more_groups"), (r"booked it at that settlement", "expired"),
    (r"but the contract has expired", "expired_no"), (r"The app watches and closes the", "inexact"), (r"fill was never read", "inexact"), (r"not confirmed filled", "fill_late"))]
WANT += [(f, rx, k) for f, rx, k in (
    (BB[0], r"cannot tell whether the position", "mismatch"), (BB[0], r"no longer in Kite's positions", "mismatch"), (BB[1], r"Kite shows only", "mismatch"), (BB[0], r"no stop order protects", "no_stop"),
    (BB[0], r"could not sell the second half", "stuck"), (BB[0], r"the market has closed", "over"), (BB[0], r"Kite does not say which order", "stop_fired_open"),
    (BB[0], r"still waits at the exchange", "stop_fired_open"), (BB[0], r"both stop orders", "extra_pos"), (BB[0], r"there are two stop orders", "two_stops"),
    (TW, r"closes only the other", "part_there"), (TW, r"sends no order for them", "closed_there"))]
of = {(f, rx): {AW.kind_of(c, t) for g, _, c, t in found if g == f and re.search(rx, t)} for f, rx, _ in WANT}
wrong = [(f, rx, of[(f, rx)], k) for f, rx, k in WANT if of[(f, rx)] != {k}]
check("TC-UIAL-0149 Harbor after a restart, Bobbin's and Baobab's stop orders, Timberwolf's lots closed in Kite: each text is found in the source and gets its own words", not wrong, wrong)
both = lambda k: AW.KINDS[k][2] + " | " + AW.KINDS[k][5]
hand = ("angel_unsure", "close_yourself", "sell_yourself", "stuck_halt", "over", "more_groups")
check("TC-UIAL-0150 whoever is told to close a position by hand is told to delete its GTT order too, as admin and as standard user; and not to sell beside an order that waits",
      all(x.count("GTT order") == 2 for x in map(both, hand)) and both("close_yourself").count("no order for it waits") == 2, [both(k) for k in hand])
sell = [t for (w, h, s), t in CLOSING.items() if s == "unsure" and h == "page" and re.search(r"[Ss]ell it (in Kite|there)", t)] + [t for t in src_of(HA, r"[Oo]r sell in Kite|sell there and|[Cc]lose the second one there|Sell it in Kite")]
check("TC-UIAL-0151 … and so does the raw text, where the stop or target order can still be there: then it does not say either that nothing protects the position",
      len(sell) >= 8 and all(re.search(r"delete (it there too|its\s+(target|stop) order)", t) for t in sell) and not any("othing protects" in t or "nothing but the app" in t for (_, _, s), t in CLOSING.items() if s == "unsure"),
      [t for t in sell if not re.search(r"delete (it there too|its\s+(target|stop) order)", t)])
check("TC-UIAL-0152 one stop order too many: the words say which of two to delete, so that the one that protects the position stays",
      both("two_stops").count("delete the older one") == 2 and both("two_stops").count("If the position is gone, delete both") == 2, both("two_stops"))
part = one(alert("TMA_CLOSED_IN_KITE", f"Timberwolf: 65 of its 130 {SYM} were already bought back in Kite, not by the app, at ₹4.10. The app closes only the other 65. Another strategy still holds the same contract. "
                 "Please check it in Kite.", sid="TMA_V2"), False)
check("TC-UIAL-0153 a part closed by hand is not told as the whole: the words say that the app closes the rest",
      (part["title"], part["text"]) == ("Timberwolf: partly closed at Zerodha", f"A part of {SHOWN} was already closed there. The app closes only the rest."), part)

print("── one button, where something can be done")
act = lambda c, t, admin=True, **k: one(alert(c, t, **k), admin)["action"]
# ── SNX_V1_20261228 ── (DEF-342)
ERR = "OperationalError('database is locked')"
check("TC-UIAL-0154 after a restart, today's closed trades that could not be read are told as that (Ember, Beacon, Sphinx), not as a position to close in Kite; an open trade that could not be read still is",
      {AW.kind_of("RESUME_FAIL", t) for t in (f"{ERR} — the day's losing-trade count starts at 0", f"{ERR} — day budget starts at 0")} == {"budget"}
      and {AW.kind_of("RESUME_FAIL", t) for t in (f"open rows could not be read: {ERR}", ERR)} == {"sess_lost"})
# ── SNX_LIVE_SAFE_20261228 ── (DEF-343) said again and again to people who then sell in Kite: these words keep them from selling it a second time
two = [both(k) for k in ("sale_out", "sold_twice", "short_now", "unsold")]
check("TC-UIAL-0155 a real sale without an end: the words ask not to sell it in Kite meanwhile, as admin and as standard user; where the account is short they say to buy that many back; "
      "a position that is left at the end of the day says when it is sold",
      two[0].count("Do not sell it in Kite meanwhile") == 2 and all(t.count("buy that many back") == 2 and "ell it" not in t for t in two[1:3])
      and two[3].count("on the next trading day, right after the market opens") == 2, two)
check("TC-UIAL-0073 the button opens the strategy (an admin's by its id, a standard user's by its code name), the login, Connections or Settings",
      act("BUY_DEAD", "x", sid="VET_V1") == {"do": "strategy", "label": "Open Velvet VET V1", "id": "VET_V1"}
      and act("BUY_DEAD", "x", False, sid="VET_V1") == {"do": "strategy", "label": "Open Velvet", "name": "Velvet"}
      and act("CRITICAL", BY_HAND[3][1], sid="")["do"] == "login" and act("RELAY_DOWN", "x")["do"] == "connections" and act("CFG_MISSING", "x", sid="ORB_V1")["do"] == "settings")
check("TC-UIAL-0074 no button where there is nothing to open: no strategy, or a thing outside the app",
      act("BUY_DEAD", "x") is None and act("DISK_LOW", "Storage running low: 1 GB free") is None and act("CRITICAL", BY_HAND[13][1]) is None)

print("── an alert that names no strategy")
own = alert("BUY_DEAD", f"{SYM} order REJECTED", sid="BRK_V1", id=1, ts=1000.0, mode="paper", symbol=SYM)
crit = alert("CRITICAL", f"Entry order REJECTED for {SYM} order_id=2. No position taken.", id=2, ts=1000.4)
pair = AW._said([own, crit], True)
check("TC-UIAL-0075 it comes in the same moment as the strategy's own alert about the same thing, and gets its name and mode: the page shows one entry",
      [(e["title"], e["text"], e["mode"]) for e in pair] == [("Breaker BRK V1: order rejected", "Zerodha did not take the order. No position was opened.", "paper")] * 2, pair)
late, other = dict(crit, ts=1009.0), alert("RELAY_DOWN", "All order relays are DOWN", sid="BRK_V1", id=1)
check("TC-UIAL-0076 not from one that is about something else or that came earlier: then there is no name, and no word on live or paper",
      all((e["title"], e["mode"], e["action"]) == ("Order rejected", "", None) for e in (AW._said([own, late], True)[1], AW._said([other, crit], True)[1])))
check("TC-UIAL-0077 a text about several strategies is not put on one of them",
      said("STILL_WORKING", "Velvet and Icarus have not checked the market since 10:42. Restart the app.")[0] == "Not checking the market"
      and one(alert("CRITICAL", BY_HAND[3][1]))["mode"] == "")

print("── the broker's name")
sys.modules["app.execution.executor_factory"] = types.SimpleNamespace(_strategy_executors={"VET_V1": types.SimpleNamespace(broker="ANGELONE")})
check("TC-UIAL-0078 a strategy that trades at Angel One is told so, but the login stays the one of Zerodha",
      said("IC_EXIT_FILL_REFUSED", f"VET_V1: {SYM} — not booked. Check Kite.", sid="VET_V1") == ("Velvet VET V1: check your orders at Angel One", f"An order for {SHOWN} is not confirmed. Look at Orders and Positions at Angel One.")
      and "Zerodha" in said("BUY_DEAD", f"{SYM} order REJECTED", sid="IC_V2")[1] and said("CRITICAL", BY_HAND[3][1])[0] == "Zerodha signed out")
del sys.modules["app.execution.executor_factory"]

print("── through the route")
LIC.LICENSE_STATUS = LIC.LicenseStatus.VALID


def ask(level, after=-1):
    LIC.ENTITLEMENTS = {"ui_level": level, "strategies": ["*"]}
    return json.loads(json.dumps(asyncio.run(API.get_events(after))))


IE.record_event("SL", strategy_id="VET_V1", symbol=SYM, side="SELL", mode="live", entry_price=100.0, exit_price=130.0, pnl=-1950.0)
IE.record_event("ENTER", strategy_id="IC_V2", symbol="NIFTY 24500 CE", side="4-LEG", mode="paper", entry_price=80.0)
IE.record_alert("IC_MTC", f"{SYM} SL moved to cost 40", severity="info", strategy_id="IC_V2")
IE.record_alert("BUY_DEAD", f"{SYM} order REJECTED 251117000123456", severity="error", strategy_id="BRK_V1", symbol=SYM)
stored = json.dumps(IE._events[-1] if isinstance(IE._events, list) else list(IE._events)[-1])
a, s_ = ask("admin", 0), ask("standard", 0)
check("TC-UIAL-0079 entries and exits: an admin gets them as before, a standard user is told that a trade closed, not by which rule, and whose by its code name",
      a["events"][0]["event_type"] == "SL" and a["events"][0]["strategy_id"] == "VET_V1"
      and s_["events"][0] == {"id": 1, "ts": a["events"][0]["ts"], "event_type": "EXIT", "name": "Velvet", "symbol": SYM, "mode": "live", "entry_price": 100.0, "exit_price": 130.0, "pnl": -1950.0}
      and (s_["events"][1]["event_type"], s_["events"][1]["name"]) == ("ENTER", "Icarus"), s_["events"][:2])
check("TC-UIAL-0080 what a standard user does not get is left out of the answer, and the page still goes on behind it",
      [e["id"] for e in a["events"]] == [1, 2, 3, 4] and [e["id"] for e in s_["events"]] == [1, 2, 4] and s_["latest_id"] == a["latest_id"] == 4)
check("TC-UIAL-0081 nothing of the raw alert is anywhere in the answer to a standard licence",
      not re.search(r"BRK_V1|BUY_DEAD|251117000123456|REJECTED|strategy_id|\"code\"", json.dumps(s_)) and s_["events"][-1]["title"] == "Breaker: order rejected", s_["events"][-1])
check("TC-UIAL-0082 the stored alert, which also went to the Fleet Monitor and the log, keeps its own text", json.dumps(list(IE._events)[-1]) == stored and "251117000123456" in stored)
real_words, AW.KINDS["rejected"] = AW.KINDS["rejected"], ("error", "x", "{oops}", None, "x", "{oops}")
a, s_ = ask("admin", 3)["events"], ask("standard", 3)["events"]
AW.KINDS["rejected"] = real_words
check("TC-UIAL-0083 a mistake in the words never costs the alert: an admin reads the raw text, a standard user that something needs a look",
      a[0]["text"].endswith("251117000123456") and (s_[0]["title"], s_[0]["text"]) == ("Something needs a look", "Look at your positions in Kite.") and "251117" not in json.dumps(s_), (a, s_))
LIC.LICENSE_STATUS = LIC.LicenseStatus.EXPIRED
check("TC-UIAL-0084 without a valid licence nobody is an admin", ask("admin", 0)["level"] == "standard")
LIC.LICENSE_STATUS = LIC.LicenseStatus.VALID
IE._events.clear()
AW.kind_of.cache_clear()
for c, t in sorted(texts)[::max(1, len(texts) // 100)]:
    IE.record_alert(c, t, severity="error", strategy_id="VET_V1")
t0 = time.perf_counter()
first = ask("admin")
t1 = time.perf_counter()
ask("admin")
t2 = time.perf_counter()
print(f"        {len(first['earlier'])} alerts: {1000 * (t1 - t0):.1f} ms the first time, {1000 * (t2 - t1):.1f} ms after that")
check("TC-UIAL-0085 a full list of 100 alerts is put into words fast enough for the app's own thread (a few ms; the limit here is for a busy Mac)", len(first["earlier"]) == 100 and t2 - t1 < 1, (t1 - t0, t2 - t1))

print(f"\n{len(FAILS)} failed" if FAILS else "\nALL PASSED")
sys.exit(1 if FAILS else 0)
