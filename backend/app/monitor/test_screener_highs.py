# backend/app/monitor/test_screener_highs.py — ── STOCK_SCREENER_20261231 ── (TD-434) TC-SCREEN-0029…0034, 0037…0041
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


def at(h, m=30, day=31):
    return datetime(2026, 12, day, h, m, tzinfo=IST).timestamp()


def test_tc_screen_0034_the_mac_is_the_backup_from_20(monkeypatch):
    from app.engine.snx_v1 import sphinx_share
    monkeypatch.setattr(H, "run", lambda *a, **k: 1 / 0)
    monkeypatch.setattr(sphinx_share, "sends", lambda: True)
    assert H.evening(at(17)) == {"state": "off"} and H.evening(at(19, 59)) == {"state": "off"}
    monkeypatch.setattr(sphinx_share, "sends", lambda: False)
    assert H.evening(at(20)) == {"state": "off"}
    monkeypatch.setattr(sphinx_share, "sends", lambda: True)
    monkeypatch.setattr("app.recon.recon_core.trade_kite", lambda: None)
    assert H.evening(at(20)) == {"state": "no Kite login"}


def test_tc_screen_0037_the_portal_is_away_for_a_minute():
    good, got = portal(["AAA"])
    n = iter(range(100))

    def post(body):
        return None if next(n) in (0, 1, 4) else good(body)
    waits = []
    assert H.run(Kite(), T, post=post, sleep=waits.append) == {"state": "done", "sent": 1, "left": 0}
    assert waits.count(H.TRY_AGAIN_S) == 3
    waits.clear()
    assert H.run(Kite(), T, post=lambda b: None, sleep=waits.append)["state"] == "no answer" and len(waits) == H.TRIES - 1


def _vps(monkeypatch, vps=True, admin=True):
    from app.trust import trust_job
    monkeypatch.setattr(trust_job, "on_vps", lambda: vps)
    monkeypatch.setattr(trust_job, "is_admin", lambda: admin)


def test_tc_screen_0038_only_an_admins_vps_after_four_on_a_trading_day(monkeypatch):
    monkeypatch.setattr(H, "_work", lambda *a: 1 / 0)
    _vps(monkeypatch, vps=False)
    assert H.vps_job(at(17)) == {"state": "off"}
    _vps(monkeypatch, admin=False)
    assert H.vps_job(at(17)) == {"state": "off"}
    _vps(monkeypatch)
    assert H.vps_job(at(15, 59)) == {"state": "off"}
    assert H.vps_job(at(17, day=27)) == {"state": "off"}             # a Sunday
    assert all(h >= H.VPS_FROM_HOUR for h, _ in H.VPS_TIMES)


def test_tc_screen_0039_one_run_at_a_time_and_nobody_waits_for_it(monkeypatch):
    import threading
    _vps(monkeypatch)
    go_on, seen, done = threading.Event(), [], threading.Event()

    def work(when, budget):
        seen.append((when.hour, budget, threading.current_thread().daemon))
        go_on.wait(20)
        done.set()
        raise RuntimeError("Kite is away")
    monkeypatch.setattr(H, "_work", work)
    assert H.vps_job(at(17)) == {"state": "started"}
    assert H.vps_job(at(19)) == {"state": "running"}
    go_on.set()
    assert done.wait(20) and H._running.acquire(timeout=20)          # free again, also after a failure
    H._running.release()
    assert seen == [(17, H.VPS_BUDGET_S, True)]


def test_tc_screen_0040_the_time_limit_is_the_callers():
    post, _ = portal(["AAA"] * 30)
    t = iter(range(0, 10 ** 7, 100))
    assert go(Kite(), post, clock=lambda: next(t), budget_s=H.VPS_BUDGET_S)["state"] == "done"


def test_tc_screen_0041_the_job_is_on_the_apps_schedule():
    from pathlib import Path
    src = (Path(H.__file__).resolve().parents[1] / "api_server.py").read_text(encoding="utf-8")
    assert "from app.monitor.screener_highs import vps_job as _highs_job, VPS_TIMES as _HIGHS_TIMES" in src
    assert 'id=f"screener_highs_{_hh}{_mm:02d}"' in src
