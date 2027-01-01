"""
test_emc_edition_f.py — ── EMBER_F_20270101 ── (TD-438) TC-EMF-0540…0554, 0556…0558

Ember's Settings under its new rules (Edition F): the defaults, what becomes of a file saved before them, and that whoever saves
(the Settings page, an old page still open, the lots-only page, the Setup screen, KILL, Fleet Support, the licence) writes a file of
the new edition. LIVE has no limit of its own; only a file from before the new rules is read as PAPER until Settings are saved once.
Route functions are called directly with a throw-away HOME.

    python3 scripts/run_suites.py backend/app/config/test_emc_edition_f.py
"""
import asyncio
import json
import os
import shutil
import sys
import tempfile
from types import SimpleNamespace

TMP = tempfile.mkdtemp(prefix="emc_edition_f_")
os.environ["HOME"] = os.environ["USERPROFILE"] = TMP
os.environ.setdefault("SCALP_TEST_MODE", "1")

from fastapi import HTTPException                            # noqa: E402

import app.api.setup_routes as S                             # noqa: E402
import app.config.strategy_loader as L                       # noqa: E402
from app.config.fixture_emc_e import EDITION_E               # noqa: E402
import app.license.config_override_applier as OV             # noqa: E402
import app.routes.config_routes as CR                        # noqa: E402
from app.engine.emc import ember_core as core                # noqa: E402
from app.license import license_state as LS                  # noqa: E402
from app.license.license_state import LicenseStatus          # noqa: E402

SID = "EMC_V1"
PATH = L._get_strategy_path(SID)
assert str(PATH).startswith(TMP), PATH

fails, N = [], [0]


def check(tc, cond, msg, detail=""):
    N[0] += 1
    print(("  PASS  " if cond else "  FAIL  ") + f"{tc} {msg}" + ("" if cond else f"  [{str(detail)[:900]}]"))
    if not cond:
        fails.append(tc)


def user(level, max_lots=0, live=True, **more):
    LS.LICENSE_STATUS = LicenseStatus.VALID
    LS.ENTITLEMENTS = {"strategies": ["*"], "max_lots": max_lots, "live_trading": live, "ui_level": level, **more}


def put(cfg):
    """A file on the disk as an older app left it."""
    PATH.parent.mkdir(parents=True, exist_ok=True)
    PATH.write_text(cfg if isinstance(cfg, str) else json.dumps(cfg, indent=2))
    return PATH.read_text()


def on_disk():
    return json.loads(PATH.read_text())


def load():
    return L.load_strategy_config(SID)


FROM = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"))


def save(cfg):
    """(status code, answer) of the Settings page's save."""
    try:
        return 200, CR.save_config(CR.SaveConfigRequest(strategy_id=SID, config=cfg), FROM)
    except HTTPException as e:
        return e.status_code, e.detail


# the settings of the edition before, as the app of 1 January 2027 wrote them
OLD = EDITION_E
WAYS = {"pause_on": True, "trend_on": True, "turn_on": True, "trap_on": True, "morning_on": True}
NEW = {"edition": "F", "trade_execution_mode": "PAPER", "lots": 1, "lot_size_n": 0, "lot_size_s": 0, "dte_lot_mult": {}, "sensex_expiry_on": True, **WAYS}

user("admin")

print("── the defaults, and a file from before the new rules")
first = load()
check("TC-EMF-0540", first == NEW == on_disk() == L.DEFAULT_STRATEGY_CONFIGS[SID] and all(core.FLAT_DEFAULTS[k] == v for k, v in NEW.items() if k in core.LIVE_KEYS + ("edition",) and k != "lots"),
      "a machine without a file starts on PAPER with one lot, all five ways in and Sensex's expiry day on; what the rules themselves start with is the same", (first, on_disk()))

raw = put({**OLD, "lots": 10})
check("TC-EMF-0541", load() == {**NEW, "lots": 10} and PATH.read_text() == raw,
      "an untouched file of the edition before reads as the new edition with its lots; reading does not write", load())

raw = put({**OLD, "lots": 4, "sl_pts": 25, "tp_pts": 60, "entry_cutoff": "12:30", "expiry_sl_pts": 0, "dte_lot_mult": {"0": 0, "4": 1.5}, "paper_lots": {"lots": 2}})
check("TC-EMF-0542", load() == {**NEW, "lots": 4, "dte_lot_mult": {"0": 0, "4": 1.5}, "paper_lots": {"lots": 2}} and PATH.read_text() == raw,
      "a file edited by hand keeps its lots, its days × lots and the paper lots; the old rules' values are gone", load())

got = {}
for m in ("LIVE", "PAPER_LIVE", "live", "PAPER", "OFF"):
    raw = put({**OLD, "lots": 3, "trade_execution_mode": m})
    got[m] = (load()["trade_execution_mode"], load()["lots"], PATH.read_text() == raw)
check("TC-EMF-0543", got["LIVE"] == got["PAPER_LIVE"] == got["live"] == got["PAPER"] == ("PAPER", 3, True),
      "a file that was LIVE under the old rules is read as PAPER, with its lots: nobody chose real money for the new rules yet", got)
check("TC-EMF-0544", got["OFF"] == ("OFF", 3, True), "OFF stays OFF", got)

print("── from the first save on the mode is what was chosen")
put({**OLD, "lots": 3, "trade_execution_mode": "LIVE"})
shown = load()                                               # what the Settings page gets, and sends back with the mode changed
code, ans = save({**shown, "trade_execution_mode": "LIVE"})
check("TC-EMF-0545", code == 200 and ans["saved"] == on_disk() == load() == {**NEW, "lots": 3, "trade_execution_mode": "LIVE"},
      "LIVE saved in the new Settings is LIVE from then on, with no other condition", (code, ans, on_disk()))
again = load()
code, ans = save({**again, "pause_on": False, "sensex_expiry_on": False, "lots": 12, "lot_size_n": 65, "lot_size_s": 25, "dte_lot_mult": {"0": 2, "3": 0}, "paper_lots": {"lots": 1}})
want = {**NEW, "trade_execution_mode": "LIVE", "lots": 12, "lot_size_n": 65, "lot_size_s": 25, "dte_lot_mult": {"0": 2, "3": 0}, "pause_on": False, "sensex_expiry_on": False, "paper_lots": {"lots": 1}}
check("TC-EMF-0546", code == 200 and load() == want == on_disk(), "a file of the new edition is read as it is: LIVE, the switches, the units in a lot, the days × lots", (code, ans, load()))
put({**want, "sl_pts": 31, "ema_slow": 20, "nonsense": 1})
check("TC-EMF-0547", load() == want, "settings Ember does not know are left out", load())
put({**want, "edition": "Z"})
check("TC-EMF-0548", load() == {**NEW, "lots": 12, "dte_lot_mult": {"0": 2, "3": 0}, "paper_lots": {"lots": 1}},
      "a file of an edition this app does not know is taken like one from before: PAPER, with the lots and the days × lots", load())

put(want)
code, ans = save({**OLD, "lots": 2, "trade_execution_mode": "LIVE"})
check("TC-EMF-0549", code == 200 and ans["saved"] == on_disk() == {**NEW, "lots": 2} and ans["saved"]["trade_execution_mode"] == "PAPER",
      "a Settings page still open from before the update cannot put the new rules on real money: it is saved as PAPER, and the answer says so", (code, ans, on_disk()))

print("── the others who save")


class Req:
    client = FROM.client

    def __init__(self, body):
        self._b = body

    async def json(self):
        return self._b


got = {}
put({**OLD, "lots": 3, "trade_execution_mode": "LIVE"})
r = asyncio.run(S.setup_strategy(Req({"strategy_id": SID, "mode": "LIVE", "lots": 2, "confirm_live": True})))
got["the Setup screen"] = (r.get("mode"), on_disk())
user("standard", max_lots=5)
put({**OLD, "lots": 3, "trade_execution_mode": "LIVE"})
code, ans = save({"lots": 4, "trade_execution_mode": "LIVE"})
got["the lots-only page"] = (ans["saved"].get("trade_execution_mode"), on_disk())
check("TC-EMF-0550", got["the Setup screen"] == ("LIVE", {**NEW, "lots": 2, "trade_execution_mode": "LIVE"}) and got["the lots-only page"] == ("LIVE", {**NEW, "lots": 4, "trade_execution_mode": "LIVE"}),
      "LIVE chosen on the Setup screen or on a standard user's page is LIVE too, in a whole file of the new edition", got)
user("standard", max_lots=5, live=False)
put({**OLD, "lots": 3})
save({"lots": 4, "trade_execution_mode": "LIVE"})
check("TC-EMF-0551", on_disk()["trade_execution_mode"] == "PAPER", "a licence without LIVE trading still cannot", on_disk())

from app.execution import kill_switch as KS                  # noqa: E402
from app.monitor import support as SUP                       # noqa: E402

got = {}
user("admin")
put({**OLD, "lots": 3, "trade_execution_mode": "LIVE"})
seen = SUP.do_settings({"strategy": SID})["strategies"][SID]
got["Fleet Support sees"] = seen
SUP._announce = lambda *a, **k: None
SUP.do_set({"strategy": SID, "path": "lots", "value": 6}, "test")
got["Fleet Support"] = on_disk()
put(want)
KS._flip_to_paper(SID)
got["KILL"] = on_disk()
user("standard", max_lots=5, config_overrides={SID: {"sl_pts": 20, "trend_on": False}})
put({**OLD, "lots": 3, "trade_execution_mode": "LIVE"})
OV.apply_config_overrides()
got["the licence"] = on_disk()
check("TC-EMF-0552", got == {"Fleet Support sees": {**NEW, "lots": 3}, "Fleet Support": {**NEW, "lots": 6}, "KILL": {**want, "trade_execution_mode": "PAPER"},
                             "the licence": {**NEW, "lots": 3, "trend_on": False}},
      "Fleet Support, KILL and a licence's change write a file of the new edition without the old rules' keys; Fleet Support is shown what the app runs", got)

print("── what is left of the time before the new rules")
got = {}
put({**OLD, "lots": 3, "trade_execution_mode": "LIVE"})
for step, more in (("the entry of before", {}), ("another strategy's entry added", {"VET_V1": {"quantity": {"lot_size": 65}}})):
    user("standard", max_lots=5, config_overrides={SID: {"trade_execution_mode": "LIVE", "lots": 9}, **more})
    OV.apply_config_overrides()
    got[step] = (load()["trade_execution_mode"], load()["lots"])
user("standard", max_lots=5, config_overrides={SID: {"edition": "F", "trade_execution_mode": "LIVE"}})
OV.apply_config_overrides()
got["one that names the new rules"] = on_disk()["trade_execution_mode"]
user("standard", max_lots=5, config_overrides={SID: {"trade_execution_mode": "PAPER"}})
OV.apply_config_overrides()
got["PAPER needs no edition"] = on_disk()["trade_execution_mode"]
check("TC-EMF-0556", got == {"the entry of before": ("PAPER", 3), "another strategy's entry added": ("PAPER", 3), "one that names the new rules": "LIVE", "PAPER needs no edition": "PAPER"},
      "LIVE in a licence's settings from before the new rules never starts them on real money, also not when the licence changes for another strategy; one that names Edition F does", got)
user("admin")
got = {}
for raw_, want_ in (("0:2, 3:0", {"0": 2, "3": 0}), ([[0, 1.5]], {"0": 1.5}), ({"0": 2}, {"0": 2}), ("", {}), (None, {})):
    for base in (want, OLD):
        put({**base, "dte_lot_mult": raw_})
        got[f"{raw_} {'F' if base is want else 'E'}"] = load()["dte_lot_mult"] == want_
put({**want, "dte_lot_mult": "0:2, 3:0"})
save({**load(), "lots": 7})
got["saved again"] = on_disk()["dte_lot_mult"] == {"0": 2, "3": 0} and on_disk()["lots"] == 7
check("TC-EMF-0557", all(got.values()), "days × lots written as text or as a list in the file count for the page as they do for the engine, and are saved as the table the page shows", got)
from app.config import account_bindings as AB                # noqa: E402
AB.BINDINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
AB.BINDINGS_PATH.write_text(json.dumps({SID: "ANGELONE", "ORB_V1": "ANGELONE", "SNX_V1": "ANGELONE"}))
from app.api import acc2_routes as A2                        # noqa: E402
seen = A2.get_bindings()
check("TC-EMF-0558", seen["bindings"] == {"ORB_V1": "ANGELONE"} and AB.resolve_broker(SID) == "ZERODHA" and AB.resolve_broker("ORB_V1") == "ANGELONE",
      "an entry of before that puts Ember on Account 2 is not handed to the pages: the question before LIVE names the account the orders go to", seen)

print("── what a save refuses")
user("admin")
put(want)
bad = {"lots 0": {"lots": 0}, "lots 1.5": {"lots": 1.5}, "units 0.5": {"lot_size_n": 0.5}, "units -20": {"lot_size_s": -20}, "units abc": {"lot_size_s": "abc"}, "units true": {"lot_size_n": True},
       "switch 1": {"pause_on": 1}, "switch no": {"sensex_expiry_on": "no"}, "days text": {"dte_lot_mult": "0:2"}, "days x": {"dte_lot_mult": {"0": "x"}}, "days -1": {"dte_lot_mult": {"-1": 2}}, "days minus": {"dte_lot_mult": {"0": -2}},
       "mode": {"trade_execution_mode": "REAL"}}
got = {k: save({**want, **v}) for k, v in bad.items()}
check("TC-EMF-0553", all(c == 400 and isinstance(t, str) and t.endswith(".") for c, t in got.values()) and on_disk() == want,
      "lots, units in a lot, switches, days × lots and the mode are checked; a wrong one is refused in words and nothing is saved", got)
got = {k: save({**want, **v})[0] for k, v in {"days": {"dte_lot_mult": {"0": 1.5, "4": 0}}, "no days": {"dte_lot_mult": {}}, "own lots": {"lot_size_n": 0, "lot_size_s": 0}, "all off": dict.fromkeys(WAYS, False)}.items()}
check("TC-EMF-0554", set(got.values()) == {200}, "what the page can send is taken: days × lots or none, 0 units = the contract's own lot, every way in switched off", got)

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{N[0] - len(fails)} passed, {len(fails)} failed" + (f": {', '.join(fails)}" if fails else ""))
sys.exit(1 if fails else 0)
