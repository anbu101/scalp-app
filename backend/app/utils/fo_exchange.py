# backend/app/utils/fo_exchange.py
#
# ── SNX_V1_20261228 ── (TD-390) which exchange an option belongs to, read from its trading symbol. SENSEX and BANKEX
# options trade on BSE (Kite calls that segment BFO), every other contract of this app on NSE (NFO). Used by every place
# that asks Kite for a price by name or works out charges. Imports nothing.
#
# The order path keeps its own copy (execution/zerodha_executor._fo_exchange, since LVB_V1_20261023) and so does the
# margin log (_exchange); test_snx_places checks that the three always agree.
from __future__ import annotations

BSE_NAMES = ("SENSEX", "BANKEX")


def fo_exchange(symbol) -> str:
    """"BFO" for a BSE contract, "NFO" for any other."""
    return "BFO" if str(symbol or "").upper().startswith(BSE_NAMES) else "NFO"


def quote_key(symbol) -> str:
    """The name Kite's quote and ltp want: 'NFO:NIFTY26D2926000CE', 'BFO:SENSEX26D3185000CE'."""
    return f"{fo_exchange(symbol)}:{symbol}"


def charge_kw(symbol) -> dict:
    """What a charges function needs besides the prices: nothing for an NSE contract (the default rate), the exchange for
    a BSE one (0.0325 % of the premium instead of 0.03553 %)."""
    return {"exchange": "BSE"} if fo_exchange(symbol) == "BFO" else {}
