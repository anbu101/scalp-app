# backend/app/execution/execution_router.py

from app.execution.base_executor import BaseOrderExecutor


# ── GTT_MONITOR_PROOF_20261115 ── every order placed through the router is
# noted as "placed by this app" (broker_truth.note_app_order), so a GTT fill
# or a manual exit can be told apart from another strategy's order on the
# same contract. Pure bookkeeping: the return value is passed through.
def _noted(ret):
    try:
        from app.execution import broker_truth as _bt
        _bt.note_app_order(ret)
    except Exception:
        pass
    return ret


class ExecutionRouter(BaseOrderExecutor):
    """
    Broker-agnostic execution router.
    Currently wraps Zerodha executor.

    ADDITIVE CHANGES (SCALP_V3 enablement — back-compatible):
      - place_gtt_oco() : now forwards optional last_price + direction params.
            Defaults (last_price=None, direction="LONG") are EXACTLY what the
            underlying executor already used, so existing BB/HA/SCALP_V1 callers
            (which pass only symbol/qty/sl_price/tp_price) are byte-for-byte
            unchanged. SCALP_V3 uses direction="LONG" + tp_price=None for an
            SL-only GTT, and passes a fresh last_price to avoid stale-LTP
            rejections.
      - NEW forwards (purely additive — nothing called these through the router
        before, so no existing path changes):
          * place_market_sell  [V3-REQUIRED] exit the long hedge
          * cancel_gtt          [V3-REQUIRED] cancel hedge SL-GTT before selling
          * get_order_fill      [V3-REQUIRED] two-phase fill confirmation
          * resolve_ltp         [V3-REQUIRED] exit-price resolution (REST primary)
          * place_sell_entry    [completeness] SCALP_V1 short entry
          * place_buy_exit      [completeness] SCALP_V1 short exit
    """

    def __init__(self, underlying_executor: BaseOrderExecutor):
        self._executor = underlying_executor

    # --------------------------------------------------
    # BUY
    # --------------------------------------------------

    def place_buy(self, symbol, token, qty, price=None):
        # ── HA_LIVE_ORDERS_20261217 ── price: the caller's own LIMIT (HA_V1: its
        # LTP × 1.03). None (every other caller) = the exact call as before; an
        # executor without a price parameter sends at its own limit (audited).
        if price is None:
            return _noted(self._executor.place_buy(symbol, token, qty))
        return _noted(self._call_supported(
            "place_buy", dict(symbol=symbol, token=token, qty=qty), dict(price=price)))

    # ── ACC2_PST ── LIMIT BUY forward (PST resting TP). Pure passthrough,
    # same shape as the other forwards above.
    def place_limit_buy(self, symbol, qty, price, product="MIS", tag=""):
        return _noted(self._executor.place_limit_buy(symbol, qty, price,
                                                     product=product, tag=tag))

    def get_last_avg_price(self, order_id):
        return self._executor.get_last_avg_price(order_id)

    # --------------------------------------------------
    # GTT
    # --------------------------------------------------

    def place_gtt_oco(self, symbol, qty, sl_price, tp_price,
                      last_price=None, direction="LONG", limit_buffer=None):
        # BACK-COMPAT: existing callers pass 4 args; last_price/direction then
        # take the defaults the underlying executor already applied, so behaviour
        # is identical for BB / HA / SCALP_V1. SCALP_V3 passes direction="LONG"
        # with tp_price=None (SL-only) and a fresh last_price.
        if limit_buffer:      # ── OCO_STOP_BUFFER_20261116 ── Zerodha only; others as before
            try:
                return self._executor.place_gtt_oco(
                    symbol=symbol, qty=qty, sl_price=sl_price, tp_price=tp_price,
                    last_price=last_price, direction=direction, limit_buffer=limit_buffer)
            except TypeError as e:
                if "limit_buffer" not in str(e):
                    raise
        return self._executor.place_gtt_oco(
            symbol=symbol,
            qty=qty,
            sl_price=sl_price,
            tp_price=tp_price,
            last_price=last_price,
            direction=direction,
        )

    def cancel_gtt(self, gtt_id):
        # [V3-REQUIRED] cancel the hedge SL-only GTT before a signal-driven sell.
        return self._executor.cancel_gtt(gtt_id)
    
    def cancel_gtt_verified(self, gtt_id, retries: int = 2) -> bool:
        # Forward the verify-after-cancel when the underlying executor
        # provides it. If it doesn't (older executor build), degrade to the
        # plain cancel and return True — "True" here means "not confirmed
        # still-armed", matching the old behaviour and avoiding a false
        # GTT_ORPHAN alert when we simply couldn't verify.
        fn = getattr(self._executor, "cancel_gtt_verified", None)
        if callable(fn):
            return fn(gtt_id, retries=retries)
        try:
            self._executor.cancel_gtt(gtt_id)
        except Exception:
            pass
        return True

    def get_gtts(self):
        return self._executor.get_gtts()

    # ── GTT_VERIFY_STRICT_20261112 ── strict read: None = list unreadable
    # (never confuse "couldn't read" with "no GTTs"). Executors without it
    # report None, so callers that need broker truth stay fail-closed.
    def get_gtts_or_none(self):
        fn = getattr(self._executor, "get_gtts_or_none", None)
        return fn() if callable(fn) else None

    # ── EXIT_LATENCY_20261115 ── what the last verified cancel saw (no broker call)
    def gtt_last_state(self, gtt_id):
        fn = getattr(self._executor, "gtt_last_state", None)
        return fn(gtt_id) if callable(fn) else None

    # ── SNX_BROKER_STOP_20261229 ── a GTT whose answer was lost was found, and the strategy goes on with it
    def keep_gtt(self, gtt_id) -> None:
        fn = getattr(self._executor, "keep_gtt", None)
        if callable(fn):
            fn(gtt_id)

    # ── ROUTER_GTT_FORWARDS_20261026 BEGIN ── (2026-10-26 TMA_V2 incident:
    # "'ExecutionRouter' object has no attribute 'place_gtt_sl_only_short'"
    # — the live short ran with NO broker-side SL.) Same bug class as
    # TSG_ROUTER_CONTRACT_20260825: ACC2_W31 (2026-08-18) moved every
    # strategy onto get_executor_for_strategy(), i.e. onto THIS router, but
    # these executor methods were never forwarded. Every live caller since
    # has silently fallen back:
    #   place_gtt_sl_only_short  TMA_V1 / TMA_V2 / IC — short SL GTT never placed
    #   place_gtt_sl_only_long   IC ·ADJ long legs   — SL GTT never placed
    #   place_gtt_tp_only_long   IC ·ADJ / HA_V1     — TP GTT never placed
    #   get_basket_margin        TMA_V1 / TMA_V2 / IC — margin guard skipped
    #                            ("unavailable — proceeding (fail open)")
    # GTT placement keeps its RAISE contract (every caller catches, alerts
    # and falls back), so an executor without the method raises a clear
    # error instead of AttributeError. test_execution_router_contract.py
    # now fails the build if any engine calls an un-forwarded method.

    def _require(self, name: str):
        fn = getattr(self._executor, name, None)
        if not callable(fn):
            raise RuntimeError(
                f"{name} not supported by {type(self._executor).__name__}")
        return fn

    def _call_supported(self, name: str, required: dict, optional: dict):
        """Call executor.<name>(**required, **optional-it-accepts). Brokers
        differ: AngelOneExecutor's GTT methods take no last_price /
        limit_buffer. Passing them would TypeError and drop the GTT
        entirely; dropping an unsupported OPTIONAL arg still places the
        GTT (with the broker's own default) — strictly better protection.
        Optional args left at None are never sent."""
        import inspect
        fn = self._require(name)
        opts = {k: v for k, v in optional.items() if v is not None}
        try:
            params = inspect.signature(fn).parameters
            takes_kw = any(p.kind == p.VAR_KEYWORD for p in params.values())
            if not takes_kw:
                dropped = [k for k in opts if k not in params]
                if dropped:
                    try:
                        from app.event_bus.audit_logger import write_audit_log
                        write_audit_log(
                            f"[ROUTER] {name}: {type(self._executor).__name__} "
                            f"does not accept {dropped} — sent without them")
                    except Exception:
                        pass
                opts = {k: v for k, v in opts.items() if k in params}
        except (TypeError, ValueError):
            pass
        return fn(**required, **opts)

    def place_gtt_sl_only_short(self, symbol, qty, sl_price,
                                last_price=None, limit_buffer=None):
        return self._call_supported(
            "place_gtt_sl_only_short",
            dict(symbol=symbol, qty=qty, sl_price=sl_price),
            dict(last_price=last_price, limit_buffer=limit_buffer))

    def place_gtt_sl_only_long(self, symbol, qty, sl_price,
                               last_price=None, limit_buffer=None):
        return self._call_supported(
            "place_gtt_sl_only_long",
            dict(symbol=symbol, qty=qty, sl_price=sl_price),
            dict(last_price=last_price, limit_buffer=limit_buffer))

    def place_gtt_tp_only_long(self, symbol, qty, tp_price, last_price=None):
        return self._call_supported(
            "place_gtt_tp_only_long",
            dict(symbol=symbol, qty=qty, tp_price=tp_price),
            dict(last_price=last_price))

    def get_basket_margin(self, basket):
        # Callers treat an exception as advisory-fail-open (cannot-compute
        # != shortfall), so raising on an unsupported executor is exact.
        return self._require("get_basket_margin")(basket)
    # ── ROUTER_GTT_FORWARDS_20261026 END ──

    # ── GTT_RACE_STRICT_20260814 BEGIN ── forward the broker-truth reads
    # (2026-08-14 TMA/IC double-exit incidents). None = "could not read /
    # not supported" in both protocols, so degrading to None when the
    # underlying executor lacks the method keeps caller semantics exact.
    def get_gtt_status(self, gtt_id):
        fn = getattr(self._executor, "get_gtt_status", None)
        return fn(gtt_id) if callable(fn) else None

    def get_open_positions_or_none(self):
        fn = getattr(self._executor, "get_open_positions_or_none", None)
        return fn() if callable(fn) else None
    # ── GTT_RACE_STRICT_20260814 END ──

    @property
    def IS_ANGEL(self) -> bool:                      # ── ANGEL_STRICT_20261229 ── so the account facade can tell too
        return bool(getattr(self._executor, "IS_ANGEL", False))

    def get_positions_raw_or_none(self):            # ── ACCOUNT_GUARD_20261224 ── with today's flows (kill_check.py)
        fn = getattr(self._executor, "get_positions_raw_or_none", None)
        return fn() if callable(fn) else None

    # --------------------------------------------------
    # SL (legacy safety)
    # --------------------------------------------------

    def place_sl(self, symbol, qty, sl_price):
        return self._executor.place_sl(symbol, qty, sl_price)

    # --------------------------------------------------
    # EXIT
    # --------------------------------------------------

    def place_exit(self, symbol, qty, reason):
        return _noted(self._executor.place_exit(
            symbol=symbol,
            qty=qty,
            reason=reason,
        ))

    def place_market_sell(self, symbol, qty, price=None):
        # [V3-REQUIRED] exit a LONG hedge (sell the bought option). Reuses the
        # same protected-limit sell the BB/HA EOD square-off path uses.
        # ── HA_LIVE_ORDERS_20261217 ── price: the caller's own LIMIT (HA_V1: its
        # LTP × 0.97); None = the exact call as before.
        if price is None:
            return _noted(self._executor.place_market_sell(symbol=symbol, qty=qty))
        return _noted(self._call_supported(
            "place_market_sell", dict(symbol=symbol, qty=qty), dict(price=price)))

    # --------------------------------------------------
    # SHORT side (completeness — SCALP_V1 short entry/exit)
    # --------------------------------------------------

    def place_sell_entry(self, symbol, token, qty):
        # [completeness] not used by SCALP_V3 (V3 is option-buying).
        return _noted(self._executor.place_sell_entry(symbol=symbol, token=token, qty=qty))

    def place_buy_exit(self, symbol, qty, reason):
        # [completeness] not used by SCALP_V3.
        return _noted(self._executor.place_buy_exit(symbol=symbol, qty=qty, reason=reason))

    # --------------------------------------------------
    # POSITIONS / ORDERS
    # --------------------------------------------------

    def get_open_positions(self):
        return self._executor.get_open_positions()

    def get_order_fill(self, order_id):
        # [V3-REQUIRED] single-call status/avg_price/filled_qty for two-phase
        # fill confirmation (distinguishes pending / COMPLETE / dead).
        return self._executor.get_order_fill(order_id)

    # ── TSG_ROUTER_CONTRACT_20260825 BEGIN ── (2026-08-25 TSG L4 orphan
    # incident: TSG_ENTRY_REPEG added fresh_{sell,buy}_entry_limit /
    # modify_order / cancel_order(symbol=) to ZerodhaOrderExecutor only.
    # Live runs wrap the executor in this router, which forwards explicitly
    # — no __getattr__ — so the first L4 re-peg raised AttributeError, the
    # working order was never cancelled, and it filled 10s after the day
    # closed: an untracked naked long. Forwards below use the same
    # degrade-to-None contract as GTT_RACE_STRICT_20260814: None means
    # "not supported / no fresh quote / MODIFY failed", which every caller
    # already treats as "keep the current limit".)

    def cancel_order(self, order_id: str, symbol: str = ""):
        # symbol is log-cosmetics only (TSG_ENTRY_REPEG D4). Forward it when
        # the underlying executor accepts it; degrade to the positional call
        # so no pre-existing executor or call site can break.
        try:
            return self._executor.cancel_order(order_id, symbol=symbol)
        except TypeError:
            return self._executor.cancel_order(order_id)

    def modify_order(self, order_id: str, price: float, symbol: str = ""):
        # Re-peg MODIFY (TSG_ENTRY_REPEG D1). None = "MODIFY failed" —
        # the caller keeps waiting on the old price.
        fn = getattr(self._executor, "modify_order", None)
        if not callable(fn):
            return None
        return fn(order_id, price=price, symbol=symbol)

    # ── WING_FAST_FILL_20261111 ── hedge-wing BUY. Executors without the
    # wide-limit wing pricing (Angel, Dhan, test fakes) degrade to place_buy.
    def place_wing_buy(self, symbol, token, qty):
        fn = getattr(self._executor, "place_wing_buy", None)
        if callable(fn):
            return _noted(fn(symbol=symbol, token=token, qty=qty))
        return _noted(self._executor.place_buy(symbol=symbol, token=token, qty=qty))

    def fresh_wing_buy_limit(self, symbol: str):
        fn = getattr(self._executor, "fresh_wing_buy_limit", None)
        if not callable(fn):
            fn = getattr(self._executor, "fresh_buy_entry_limit", None)
        return fn(symbol) if callable(fn) else None

    def fresh_sell_entry_limit(self, symbol: str):
        # Re-peg price for a working SELL entry. None = "no fresh quote".
        fn = getattr(self._executor, "fresh_sell_entry_limit", None)
        return fn(symbol) if callable(fn) else None

    def fresh_buy_entry_limit(self, symbol: str):
        # Re-peg price for a working BUY entry. None = "no fresh quote".
        fn = getattr(self._executor, "fresh_buy_entry_limit", None)
        return fn(symbol) if callable(fn) else None

    # ── EXIT_REPEG_FAST_20261116 ── exit re-peg quotes (time-capped on
    # Zerodha); other executors degrade to the entry quote.
    def fresh_sell_exit_limit(self, symbol: str):
        fn = getattr(self._executor, "fresh_sell_exit_limit", None) or \
            getattr(self._executor, "fresh_sell_entry_limit", None)
        return fn(symbol) if callable(fn) else None

    def fresh_buy_exit_limit(self, symbol: str):
        fn = getattr(self._executor, "fresh_buy_exit_limit", None) or \
            getattr(self._executor, "fresh_buy_entry_limit", None)
        return fn(symbol) if callable(fn) else None
    # ── TSG_ROUTER_CONTRACT_20260825 END ──

    def get_orders(self):
        return self._executor.get_orders()

    # --------------------------------------------------
    # SYMBOL / PRICE RESOLUTION
    # --------------------------------------------------

    def resolve_symbol(self, symbol: str) -> str:
        return self._executor.resolve_symbol(symbol)

    def resolve_ltp(self, symbol: str):
        # [V3-REQUIRED] REST-primary LTP (LTPStore fallback) for exit pricing.
        # Public passthrough to the executor's internal _resolve_ltp so callers
        # never reach a private attribute.
        return self._executor._resolve_ltp(symbol)