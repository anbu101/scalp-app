# backend/app/execution/test_execution_router_contract.py
#
# ── ROUTER_GTT_FORWARDS_20261026 ── ExecutionRouter forwards EXPLICITLY (no
# __getattr__, by design). Twice now an executor method was added to
# ZerodhaOrderExecutor and called by a strategy, but never forwarded:
#   2026-08-25 TSG  — modify_order / cancel_order(symbol=) → orphan order
#   2026-10-26 TMA_V2 — place_gtt_sl_only_short → live short with NO GTT,
#                        get_basket_margin → margin guard silently skipped
# Unit tests never caught it because each manager's tests use a fake
# executor that HAS the method. This test scans the real call sites instead:
# every `executor.<name>` / `self.executor.<name>` attribute access and every
# getattr/hasattr(executor, "<name>") probe in strategy code must resolve on
# ExecutionRouter. Run standalone:  python3 test_execution_router_contract.py
#
# ── EXEC_PUBLIC_ONLY_20261217 ── (DEF-207, TD-269) a name that starts with "_"
# is refused EVEN WHEN THE ROUTER HAS IT. A strategy never holds the router:
# it holds the StrategyExecutor facade (ACCT_SWITCH_20261030), which refuses
# every "_" name (AttributeError; getattr(…, default) quietly gives the
# default) and passes the rest on to the router. So executor._call_supported
# or executor._require passed this test and would fail live, the way HA_V1's
# executor._relay_call made every Harbor LIVE order fail with nothing to catch
# it. A known gap that strategy code no longer reaches must leave KNOWN_GAPS,
# so a fixed one cannot come back unseen. The commit gate's CL-28
# (scripts/checklist/items.py) fails a commit that ADDS such a line.
#   TC-EXEC-0044  every name strategy code reaches is a public router name or a known gap
#   TC-EXEC-0045  every known gap is still reached, and still not forwarded
#   TC-EXEC-0328  a probe file: "_" names (the router's own ones too) are refused;
#                 a public forwarded call and the known gaps pass
#   TC-EXEC-0329  a known gap nothing reaches, or a public one the router forwards
#                 now, must leave the list ("_" names never count as forwarded)
#   TC-EXEC-0330  every known gap names the To-Do (TD-NNN) that tracks its fix:
#                 HA_V1's two gaps waited in this list from 26 Oct with none
from __future__ import annotations

import ast
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND))

SCAN_DIRS = ["app/engine", "app/risk", "app/trading", "app/jobs"]
EXEC_NAMES = {"executor", "_executor", "ex"}

# Known, deliberately-unfixed gaps — each one is a REAL live bug in another
# strategy, listed so it cannot be forgotten. Forwarding them changes that
# strategy's live behaviour (e.g. HA_V1 live entries would START placing
# orders), so each needs its owner's decision + a paper run first.
# ── EXEC_PUBLIC_ONLY_20261217 ── and each names the To-Do (TD-NNN, QA Register)
# that tracks its fix, open until the gap leaves this list (TC-EXEC-0330).
KNOWN_GAPS = {
    # ── HA_LIVE_ORDERS_20261217 ── HA_V1 no longer reaches executor internals
    # (its buy / exit go through place_buy / place_market_sell, its prices
    # through resolve_ltp): "_relay_call" left this list, so any new
    # executor._relay_call in strategy code fails here. The two LTP fallbacks
    # below still read broker_manager (absent under the router → skipped).
    "broker_manager": "BB_V1 / risk_mtm_guard LTP fallbacks — TD-271 (DEF-212)",
    # get_gtts_or_none: forwarded since GTT_VERIFY_STRICT_20261112 (IC premarket probe + closing sweep, HA reconcile)
    # BB GTTMonitor reads executor._kite() → raises under the router →
    # logged as FETCH_FAIL every sweep: BB GTT fills are never detected.
    "_kite": "BB_V1/BB_V2 GTTMonitor — TD-270 (DEF-211)",
}
TD_REF = re.compile(r"\bTD-\d{3,}\b")


def _router_methods():
    from app.execution.execution_router import ExecutionRouter
    from app.execution.strategy_executor import StrategyExecutor
    # ── SCALP_EXIT_FILL_20261225 ── (ANGEL_ONE_TRY_20261226) and what the facade itself has for everybody: its public property `broker`
    own = {n for n in vars(StrategyExecutor) if not n.startswith("_")}
    return {n for n in dir(ExecutionRouter) if not n.startswith("__")} | own


def _is_exec(node) -> bool:
    if isinstance(node, ast.Name):
        return node.id in EXEC_NAMES
    return (isinstance(node, ast.Attribute) and node.attr in EXEC_NAMES
            and isinstance(node.value, ast.Name) and node.value.id == "self")


def _uses(root=BACKEND):
    """{name: {"file:line", …}} for every executor.<name> / self.executor.<name>
    (also _executor, ex) attribute access and getattr/hasattr(executor,
    "<name>") probe in strategy code under root (EXEC_PUBLIC_ONLY_20261217:
    root and line numbers)."""
    root = Path(root)
    out = {}
    for d in SCAN_DIRS:
        for dp, _, files in os.walk(root / d):
            for f in files:
                if not f.endswith(".py") or f.startswith("test_") \
                        or "/tests" in dp or ".bak" in f:
                    continue
                p = Path(dp) / f
                try:
                    tree = ast.parse(p.read_text())
                except Exception:
                    continue
                rel = str(p.relative_to(root))
                for n in ast.walk(tree):
                    if isinstance(n, ast.Attribute) and _is_exec(n.value):
                        out.setdefault(n.attr, set()).add(f"{rel}:{n.lineno}")
                    if (isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                            and n.func.id in ("getattr", "hasattr")
                            and len(n.args) >= 2 and _is_exec(n.args[0])
                            and isinstance(n.args[1], ast.Constant)
                            and isinstance(n.args[1].value, str)):
                        out.setdefault(n.args[1].value, set()).add(f"{rel}:{n.lineno}")
    return out


def _missing(uses, have, gaps=None):
    """Names strategy code reaches that the facade cannot hand it: any name
    that starts with "_" (refused, whatever the router has) and any name the
    router lacks, less the documented gaps."""
    gaps = KNOWN_GAPS if gaps is None else gaps
    return {k: sorted(v) for k, v in uses.items()
            if (k.startswith("_") or k not in have) and k not in gaps}


def _stale_gaps(uses, have, gaps=None):
    """Gaps to delete from the list: no strategy code reaches it any more, or
    the router forwards it now (a public name; a "_" name never counts)."""
    gaps = KNOWN_GAPS if gaps is None else gaps
    return sorted(k for k in gaps
                  if k not in uses or (not k.startswith("_") and k in have))


def _untracked_gaps(gaps=None):
    """Known gaps whose entry names no To-Do (TD-NNN) to fix them."""
    gaps = KNOWN_GAPS if gaps is None else gaps
    return sorted(k for k, v in gaps.items() if not TD_REF.search(str(v)))


def test_router_forwards_every_called_method():          # TC-EXEC-0044
    have = _router_methods()
    missing = _missing(_uses(), have)
    assert not missing, (
        "Strategy code reaches executor names the StrategyExecutor facade "
        "cannot hand it (live runs get AttributeError or a silent fallback). "
        "A name that starts with '_' is refused even when ExecutionRouter has "
        "it: use a public call. Any other name needs a forward on "
        "ExecutionRouter:\n"
        + "\n".join(f"  {k}: {v}" for k, v in sorted(missing.items())))
    for must in ("place_gtt_sl_only_short", "place_gtt_sl_only_long",
                 "place_gtt_tp_only_long", "get_basket_margin"):
        assert must in have, must


def test_known_gaps_still_real():                        # TC-EXEC-0045
    # When someone fixes a known gap, force them to delete it here too.
    stale = _stale_gaps(_uses(), _router_methods())
    assert not stale, ("KNOWN_GAPS forwarded now, or no longer reached by "
                       f"strategy code — remove from the list: {stale}")


def _probe(names):
    """A strategy file that reaches the executor every way this test reads."""
    lines = ["class Probe:",
             "    def go(self, executor, ex):",
             '        self.executor.place_buy("S", 0, 65)',             # public, forwarded
             '        self._executor._executor.place_buy("S", 0, 65)',  # the router's holder
             '        getattr(self.executor, "_relay_call", None)',     # HA_V1's DEF-207 call
             '        hasattr(ex, "_kite_now")',
             "        ex.broker_manager.get_data_kite()",               # a known gap
             "        executor._kite()"]                                # a known gap
    lines += [f"        executor.{n}" for n in names]                  # names the router HAS
    return "\n".join(lines) + "\n"


def test_private_names_refused():                        # TC-EXEC-0328
    have = _router_methods()
    own = sorted(n for n in have if n.startswith("_"))   # _call_supported, _require, …
    root = Path(tempfile.mkdtemp(prefix="router_contract_"))
    try:
        p = root / "app" / "engine" / "probe_x" / "probe_x.py"
        p.parent.mkdir(parents=True)
        p.write_text(_probe(own))
        uses = _uses(root)
    finally:
        shutil.rmtree(root, ignore_errors=True)
    miss = _missing(uses, have)
    want = {"_executor", "_relay_call", "_kite_now"} | set(own)
    assert set(miss) == want, (sorted(miss), sorted(want))
    assert miss["_relay_call"] == ["app/engine/probe_x/probe_x.py:5"], miss["_relay_call"]
    old = {k for k in uses if k not in have and k not in KNOWN_GAPS}   # the rule before
    assert not set(own) & old, (own, sorted(old))      # …let the router's own "_" names pass


def test_unreached_gap_must_leave():                     # TC-EXEC-0329
    gaps = {"broker_manager": "t", "_kite": "t"}
    uses = {"broker_manager": {"app/risk/r.py:1"}, "_kite": {"app/engine/g.py:2"}}
    assert _stale_gaps(uses, set(), gaps) == []
    assert _stale_gaps({"broker_manager": uses["broker_manager"]}, set(), gaps) == ["_kite"]
    assert _stale_gaps(uses, {"broker_manager"}, gaps) == ["broker_manager"]
    assert _stale_gaps(uses, {"_kite"}, gaps) == []
    assert _missing({"_kite": {"app/engine/g.py:2"}}, {"_kite"}, {}) == {"_kite": ["app/engine/g.py:2"]}


def test_every_gap_names_its_td():                       # TC-EXEC-0330
    bad = _untracked_gaps()
    assert not bad, ("KNOWN_GAPS: each entry names the To-Do (TD-NNN) that tracks its fix, "
                     f"open on the QA Register until the gap leaves this list; none in: {bad}")
    assert _untracked_gaps({"_x": "BB GTTMonitor", "y": "LTP fallbacks — TD-271", "z": "see TD-12"}) == ["_x", "z"]


if __name__ == "__main__":
    test_router_forwards_every_called_method()
    test_known_gaps_still_real()
    test_private_names_refused()
    test_unreached_gap_must_leave()
    test_every_gap_names_its_td()
    print("ROUTER CONTRACT OK — every executor name strategy code reaches is "
          f"public and forwarded ({len(KNOWN_GAPS)} documented known gaps, each with its TD)")
