# backend/app/monitor/test_screener_highs.py — ── STOCK_SCREENER_20261231 ── (TD-434) TC-SCREEN-0029…0034
# The evening job that sends the 10-year highs to the Fleet Monitor. No network: Kite and the portal are stand-ins.
from datetime import date, datetime, timedelta, timezone

from app.monitor import screener_highs as H

T = date(2026, 12, 31)
IST = timezone(timedelta(hours=5, minutes=30))


class Kite:
    def __init__(self, first=date(2010, 1, 1), fail=False):
        self.first, self.fail, self.asked = first, fail, []

    def instruments(self, ex):
        return [{"tradingsymbol": s, "segment": g, "instrument_token": i, "name": n} for i, (s, g, n) in enumerate(
            [("AAA", "NSE", "AAA LTD"), ("BBB-BE", "NSE", "BBB LTD"), ("NIFTY 50", "INDICES", "NIFTY 50")], 1)]

    def historical_data(self, token, lo, hi, kind):
        self.asked.append((token, lo, hi, kind))
        if self.fail:
            raise RuntimeError("Too many requests")
        lo, hi = date.fromisoformat(lo), date.fromisoformat(hi)
        out = []
        for d, h in ((date(2015, 1, 5), 999.0), (date(2018, 3, 2), 250.0), (date(2026, 12, 30), 100.0), (T, 777.0)):
            if max(lo, self.first) <= d <= hi:
                out.append({"date": datetime(d.year, d.month, d.day, tzinfo=IST), "high": h})
        return out


def portal(need):
    got = []

    def post(body):
        got.append(body)
        return {"ok": True, "need": need}
    return post, got


def go(kite, post, **kw):
    return H.run(kite, T, post=post, sleep=lambda s: None, **kw)


def test_tc_screen_0029_ten_years_two_requests_today_left_out():
    post, got = portal(["AAA"])
    k = Kite()
    assert go(k, post) == {"state": "done", "sent": 1, "left": 0}
    assert got[-1]["highs"] == [{"symbol": "AAA", "high": 250.0, "day": "2018-03-02", "from": "2018-03-02", "asof": "2026-12-30"}]
    assert len(k.asked) == 2 and all((date.fromisoformat(b) - date.fromisoformat(a)).days < 2000 for _, a, b, _ in k.asked)


def test_tc_screen_0030_trade_to_trade_stock_and_names():
    post, got = portal(["BBB"])
    assert go(Kite(), post)["sent"] == 1
    assert got[1] == {"names": {"AAA": "AAA LTD", "BBB": "BBB LTD"}}


def test_tc_screen_0031_nothing_needed_no_kite_request():
    post, _ = portal([])
    k = Kite()
    assert go(k, post)["state"] == "done" and k.asked == []


def test_tc_screen_0032_kite_refuses_ten_times_stop():
    post, got = portal(["AAA"] * 30)
    k = Kite(fail=True)
    assert go(k, post)["state"] == "part" and len(k.asked) == 10 and not any("highs" in b for b in got)


def test_tc_screen_0033_time_is_up_the_rest_waits():
    post, got = portal(["AAA"] * 30)
    t = iter(range(0, 100000, 100))
    r = go(Kite(), post, clock=lambda: next(t))
    assert r["state"] == "part" and r["sent"] == 9 and r["left"] == 21


def test_tc_screen_0034_off_before_four_and_on_other_machines(monkeypatch):
    from app.engine.snx_v1 import sphinx_share
    monkeypatch.setattr(H, "run", lambda *a, **k: 1 / 0)
    monkeypatch.setattr(sphinx_share, "sends", lambda: True)
    assert H.evening(datetime(2026, 12, 31, 15, 50, tzinfo=IST).timestamp()) == {"state": "off"}
    monkeypatch.setattr(sphinx_share, "sends", lambda: False)
    assert H.evening(datetime(2026, 12, 31, 17, 30, tzinfo=IST).timestamp()) == {"state": "off"}
    monkeypatch.setattr(sphinx_share, "sends", lambda: True)
    monkeypatch.setattr("app.recon.recon_core.trade_kite", lambda: None)
    assert H.evening(datetime(2026, 12, 31, 17, 30, tzinfo=IST).timestamp()) == {"state": "no Kite login"}
