#!/usr/bin/env python3
# backend/app/engine/emc/test_ember_day_note.py — ── ONE_READ_MORE_20270102 ── (TD-454, DEF-473) TC-ONEREAD-0084…0088
#
# Ember writes down which index it trades today, and that it has given a day up. The app is started again and that note is there, but it cannot be read: it is not taken
# for "there is none". Ember's market of test_ember_engine.py; throw-away HOME, no network, no broker, never a real order.
#
#   python3 backend/app/engine/emc/test_ember_day_note.py
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import app.engine.emc.test_ember_one_read as O                                   # noqa: E402  (it sets the throw-away HOME first)
from app.engine.emc.test_ember_one_read import ALERTS, CLOCK, E, FRI, THU, at, check, day, rows, sold, units      # noqa: E402
import app.engine.emc.ember_manager as EMM                                       # noqa: E402

REAL = EMM.EmberManager._note_file
FAULT = [lambda t: False]                                                        # can today's note not be read at this moment?


class Note(type(Path())):
    def read_text(self, *a, **k):
        if FAULT[0](CLOCK.t):
            raise OSError(24, "Too many open files", str(self))
        return super().read_text(*a, **k)


EMM.EmberManager._note_file = classmethod(lambda cls, what="buy": Note(REAL.__func__(cls, what)) if what == "day" else REAL.__func__(cls, what))
NOTE = EMM.EmberManager._note_file("day")
no_sensex = lambda a, b: type("Quiet", (), {"__contains__": lambda _, ix: ix == "S" and at(THU, a) <= CLOCK.t < at(THU, b)})()      # noqa: E731


def faulty(fn=lambda t: False):
    FAULT[0] = fn


def stands():
    faulty()
    return json.loads(NOTE.read_text())


def main():
    print("Ember's note of the day cannot be read")
    said = lambda eng: str(eng.refused).split(":")[0]                            # noqa: E731
    # Sensex's prices stop on its expiry day: Ember gives the day up. The put of 09:20 stays open until its stop, 10:50. Without the silence the signal of 11:54 is bought
    faulty()
    m = day(THU, "09:10", "09:50", mute=no_sensex("09:30", "09:45"))[0]
    faulty(lambda t: True)
    m, eng, _ = day(THU, "09:50", "10:55", ex=m.executor)
    got = said(eng), sold(), len(rows()), [a[0] for a in ALERTS], eng.ix
    check("TC-ONEREAD-0084", "Ember has given the day up. Started again with its trade still open, and its note can never be read: after ten seconds the day is set up to sell that trade (at its stop, 10:50), nothing new is bought, and that is said once",
          got == ("CFG_REFUSED", [("morning", "09:20", "SL", "10:50")], 1, ["CFG_REFUSED"], "S") and "notes of today" in str(ALERTS), (got, ALERTS))
    check("TC-ONEREAD-0084", "…and what stands in the note is not written over: the next start still knows that the day is given up", str(stands()["stopped"]).startswith("DAY_REFUSED"), stands())
    faulty(lambda t: t < at(THU, "11:45", 30))
    m, eng, _ = day(THU, "11:45", "11:45", ex=m.executor)
    O.run(eng, at(THU, "11:45"), at(THU, "11:45", 25))
    waits = eng.ready, eng.refused
    O.run(eng, at(THU, "11:45", 25), at(THU, "11:57"))
    check("TC-ONEREAD-0085", "…started again at 11:45 with nothing open, and the note cannot be read for 30 seconds: it waits, reads it, and the day stays given up: the signal of 11:54 is not bought",
          waits == (False, None) and said(eng) == "DAY_REFUSED" and len(rows()) == 1, (waits, eng.refused, rows()))

    faulty()
    m, eng, _ = day(FRI, "09:10", "09:20")
    check("TC-ONEREAD-0086", "the note is written in one go: a whole one stands there, and nothing else is left beside it", stands()["index"] == "N" and not NOTE.with_suffix(".tmp").exists(), list(NOTE.parent.glob("emc*")))
    NOTE.write_text('{"day": "2027-')
    m, eng, _ = day(FRI, "09:55", "10:12", ex=m.executor)
    check("TC-ONEREAD-0087", "a note of today of which only half is there: nobody knows what it said, so nothing is bought at 10:10, and that is said once", not eng.ready and not units(m) and not rows() and [a[0] for a in ALERTS] == ["MODE_DEGRADED"]
          and "wrote down about today" in ALERTS[0][1], (eng.ready, units(m), ALERTS))
    for name, text, fault in (("half a note", '{"day": "2026-', lambda t: False), ("one that cannot be read at all", "{}", lambda t: t < at(FRI, "09:15"))):
        E.wipe()
        faulty()
        m, eng, _ = day(FRI, "09:04", "09:05")
        NOTE.parent.mkdir(parents=True, exist_ok=True)
        NOTE.write_text(text)
        os.utime(NOTE, (at(FRI, "09:00") - 86400,) * 2)
        faulty(fault)
        m, eng, _ = day(FRI, "09:05", "10:12", ex=m.executor)
        check("TC-ONEREAD-0088", f"{name}, but it was written yesterday: it says nothing about today, and the day goes as any other", eng.ready and len(units(m)) == 1 and not ALERTS, (eng.ready, units(m), ALERTS))
    print("FAILED: " + ", ".join(E.FAILS) if E.FAILS else "ALL PASSED")
    return 1 if E.FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
