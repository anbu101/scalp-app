#!/usr/bin/env python3
# apply_stuck_stop.py — fence STUCK_STOP_20270101
# (TD-452; DEF-462). Goes on top of SAME_STRIKE_20270101 and ENTRY_ON_TIME_20270101.
# LIVE, Icarus and Icefield: a leg is closed although its stop order (GTT) could not be taken off at Zerodha; the user is told to delete it. That stop order stays armed, and when it fires it closes the trade of
# whoever is in that option then. The account guard learnt of it only when the whole condor was done, half a minute and more on a morning on which Zerodha's stop-order service is down, and Tigris 2 enters at 09:16.
# - The guard now asks the condor itself, before every opening order of another strategy: which of your stop orders would outlive their leg? That is every one that a forced close had to leave, from that moment on,
#   and on the morning after every one that is still on record of a leg carried overnight (they are taken off from 09:14 on). A refused option means the next strike, as for any other one that is not free.
# - The exit path of real orders gets one line, a note in memory. Exit orders, their times, the retries, the messages, the list of left-over stop orders and the bookings are as before; on an ordinary day nothing changes.
# - Not done the other way round (the stop order put on that list at once): the list's own retries then hold up the condor's next exits by up to four seconds, and a stop order of a leg that stays open would be taken off.
# - Left as it is: in a forced close during the day the guard knows from the failed try on, about five seconds after it starts, not before. And when the app is started again between 09:14 and 09:16 it cannot tell which stop
#   orders are off until the close has looked at each: if that takes more than ten seconds, Tigris 2 takes the next strike instead of the second short's, although there is no stop order any more.
# - Tests: ic/test_ic_stuck_stop.py (the guard asked at every step of the close), and the outage beside the real engine of Tigris 2 in test_entry_on_time.py.
# Run: python3 apply_stuck_stop.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import base64, hashlib, os, shutil, signal, subprocess, sys, tempfile, zlib
FENCE = 'STUCK_STOP_20270101'
PARENTS = {'backend/app/engine/ic/ic_group_manager.py': 'ENTRY_ON_TIME_20270101', 'backend/app/execution/broker_truth.py': 'SAME_STRIKE_20270101', 'backend/app/engine/test_entry_on_time.py': 'ENTRY_ON_TIME_20270101', 'backend/app/engine/ic/test_ic_same_strike.py': 'SAME_STRIKE_20270101'}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_stuck_stop.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ['backend/app/engine/test_entry_on_time.py',
 'backend/app/engine/ic/test_ic_same_strike.py',
 'backend/app/engine/ic/test_ic_stuck_stop.py',
 'backend/app/engine/test_fleet_live.py',
 'backend/app/engine/test_fleet_adversarial.py',
 'backend/app/engine/test_same_strike_exits.py',
 'backend/app/execution/test_same_strike_ledger.py',
 'backend/app/execution/test_open_guard.py',
 'backend/app/execution/test_broker_truth.py',
 'backend/app/engine/ic/test_ic_group_manager.py',
 'backend/app/engine/ic/test_ic_engine_monitor_eod.py',
 'backend/app/engine/ic/test_ic_gtt_strict.py',
 'backend/app/engine/ic/test_ic_open_guard.py',
 'backend/app/engine/ic/test_ic4_icefield.py',
 'backend/app/engine/test_safety_layers.py']
GENERATORS = [['scripts/gen_repo_map.py'], ['scripts/regression/master_suite.py', 'refresh']]
GONE = {}

EDITS = {
    'backend/app/engine/ic/ic_group_manager.py': [
        ('        self._stop_inflight = 0\n',
         '        self._stop_inflight = 0\n'
         '        self._stuck: set = set()           # ── STUCK_STOP_20270101 ── ids of stop orders that a forced close had to leave at the broker (_stuck_stops)\n'),
        ('            self._gtt_kill = _bt().GttKillList(self.strategy_id)\n',
         '            self._gtt_kill = _bt().GttKillList(self.strategy_id)\n'
         '            _bt().LEDGER.register_stops(self.strategy_id, self._stuck_stops)     # ── STUCK_STOP_20270101 ── …and those of legs that are being closed\n'),
        ('            out[leg.symbol] = out.get(leg.symbol, 0) + (-q if leg.is_short else q)\n',
         '            out[leg.symbol] = out.get(leg.symbol, 0) + (-q if leg.is_short else q)\n'
         '        return out\n'
         '\n'
         '    # ── STUCK_STOP_20270101 ── (DEF-462)\n'
         '    def _stuck_stops(self) -> Dict[str, str]:\n'
         '        """{GTT id: contract} of the stop orders at the broker that would outlive their leg. The account guard asks for them before another\n'
         '        strategy opens a trade (broker_truth.leftover_stops): when such a stop order fires, it closes that trade. They are\n'
         '          * those that a forced close had to leave (_flatten_live), from that moment on. They go on the list (_gtt_kill) only when the whole\n'
         "            condor is done, which takes half a minute and more when Zerodha's stop-order service is down;\n"
         '          * on the morning after, all that are still on record of a leg carried overnight: they are taken off from 09:14 on, so what is there\n'
         '            now could not be taken off, or nobody can tell, and its leg is about to be closed.\n'
         '        One that is off, or is on the list, is not on record any more. Only reads: no lock, no order, no call to the broker."""\n'
         '        core = self._core\n'
         '        if core is None or self._paper:\n'
         '            return {}\n'
         '        out, day = {}, self._carry_entry_date\n'
         '        due = not day or day < _now_ist().strftime("%Y-%m-%d")      # (no date: the morning close is due too, as in the engine)\n'
         '        for lid, leg in list(core.legs.items()):\n'
         '            for gid in list((self._rt.get(lid) or {}).get("gtt_ids") or []):\n'
         '                if str(gid) in self._stuck or (due and leg.carried and leg.state == L_OPEN):\n'
         '                    out[str(gid)] = leg.symbol\n'),
        ('                return ("DEFER", None)\n'
         '            # ── BLIND_STOP_20261115 ── O1: the GTT could not be read, so it may\n',
         '                return ("DEFER", None)\n'
         '            self._stuck.add(str(gid))     # ── STUCK_STOP_20270101 ── (DEF-462) a note in memory for the account guard (_stuck_stops), nothing else\n'
         '            # ── BLIND_STOP_20261115 ── O1: the GTT could not be read, so it may\n'),
    ],
    'backend/app/engine/test_entry_on_time.py': [
        ('# ── ENTRY_ON_TIME_20270101 ── (TD-298, DEF-444, DEF-459, DEF-460) TC-ONTIME-0001…0104 (0110…0116: ic/test_ic_later_orders.py)\n',
         '# ── ENTRY_ON_TIME_20270101 ── (TD-298, DEF-444, DEF-459, DEF-460) TC-ONTIME-0001…0104, 0117, 0118 (0110…0116: ic/test_ic_later_orders.py)\n'),
        ('            l.carried = True\n',
         '            l.carried = True\n'
         '        ic.premarket_cancel_gtts()                                   # ── STUCK_STOP_20270101 ── its old stop orders are off since 09:14, as on every ordinary morning\n'),
        ('\n'
         '# ── two baskets of one account ──\n',
         '\n'
         "# ── STUCK_STOP_20270101 ── (DEF-462) Zerodha takes off NONE of the condor's old stop orders. Each failed try takes its 4.5 seconds, so the condor\n"
         '# closes its legs one after the other, and Tigris 2 goes ahead after ten seconds, in the middle of it.\n'
         'CALL_UP, CALL_UP2, PUT_DOWN = sym(25450, "CE"), sym(25600, "CE"), sym(24800, "PE")\n'
         'OWN = {"L1": ("SELL", CALL_UP), "L2": ("SELL", PE_RULE), "L3": ("BUY", CE_RULE), "L4": ("BUY", sym(24050, "PE"))}     # L2: the very put Tigris 2 sells\n'
         'SLOWLY = {"L1": 4.9, "L2": 10.9, "L3": 15.4, "L4": 16.0}             # when each leg is closed, in an outage\n'
         '\n'
         '\n'
         'def outage(closes, back=99.0, mode="LIVE"):\n'
         '    """back: so many seconds after 09:16:00 the service works again."""\n'
         '    w = World(mode=mode, night=OWN).closes(closes)\n'
         '    k, ic = w.k, w.f.ic\n'
         '    ic._carry_entry_date = "2026-11-12"\n'
         '    w.armed = {}\n'
         '    for lid, s_, txn in (("L1", CALL_UP, "BUY"), ("L2", PE_RULE, "BUY"), ("L3", CE_RULE, "SELL")):\n'
         '        w.armed[lid] = str(k._gtt(s_, 195, k.px[s_] * (1.42 if txn == "BUY" else 0.7), txn, 1.05))\n'
         '        ic._rt[lid]["gtt_ids"] = [w.armed[lid]]\n'
         '    off = k.cancel_gtt_verified\n'
         '    k.cancel_gtt_verified = lambda gid, *a, **kw: w.t >= at("09:16:0") + back and off(gid, *a, **kw)\n'
         '    w.on(max(closes.values()) + 0.1, lambda: quiet(ic._after_close_housekeeping))      # the condor is done: what is left goes on its list\n'
         '    w.run("09:16:45")\n'
         '    sold = {o["tradingsymbol"] for o in k.orders if o["quantity"] == 130 and o["status"] == "COMPLETE"}\n'
         '    w.beside = sorted(lid for lid, g in w.armed.items() if k.gtts[g]["status"] == "active" and k.gtts[g]["symbol"] in sold)\n'
         '    for f_ in BT._kill_dir().glob("*_gtt_kill.json"):                # not for the next morning\n'
         '        f_.unlink()\n'
         '    BT._KILL_NOW.clear()\n'
         '    return w\n'
         '\n'
         '\n'
         'w = outage(SLOWLY)\n'
         'check("TC-ONTIME-0117", "LIVE, and Zerodha takes off none of the condor\'s old stop orders: when Tigris 2 goes ahead, one short is closed beside its armed stop order and the other, in the very put Tigris 2 sells, is still to be "\n'
         '      "closed. It takes the next strike for both, keeps its day, and none of its legs stands beside such a stop order", w.legs() == {"L1": CALL_UP2, "L2": PUT_DOWN, "L3": CE_WING, "L4": PE_WING}\n'
         '      and w.beside == [] and w.others() == {} and 10.0 <= w.first_order() <= 11.0, (w.legs(), w.beside, w.orders, [m for _t, m in w.logs if "ENTRY" in m][-3:]))\n'
         'w = outage(SLOWLY, back=3.0)\n'
         'check("TC-ONTIME-0117", "…the service works again before the first short is closed, its stop order comes off: its strike is free, and only the one whose stop order has not been tried yet is left out",\n'
         '      w.legs() == {"L1": CALL_UP, "L2": PUT_DOWN, "L3": CE_WING, "L4": PE_WING} and w.beside == [] and w.others() == {}, (w.legs(), w.beside, w.orders))\n'
         'w = outage({"L1": 1.0, "L2": 1.6, "L3": 2.2, "L4": 3.0}, back=0.5)\n'
         'check("TC-ONTIME-0117", "…it works again at once, and the condor is done in three seconds: the strikes of the rule, as on every ordinary morning", entered_right(w) and w.beside == [] and w.first_order() < 3.0,\n'
         '      (w.legs(), w.beside, w.orders))\n'
         'w = outage(SLOWLY, mode="PAPER")\n'
         'check("TC-ONTIME-0118", "the outage with Tigris 2 on Paper: the strikes of the rule at once, and no real order", w.legs() == RULE and w.first_order() is None, (w.legs(), w.orders))\n'
         '\n'
         '# ── two baskets of one account ──\n'),
    ],
    'backend/app/execution/broker_truth.py': [
        ('        self._claims: Dict[str, Dict[str, tuple]] = {}\n',
         '        self._claims: Dict[str, Dict[str, tuple]] = {}\n'
         '        self._stops: Dict[str, list] = {}             # ── STUCK_STOP_20270101 ── sid -> who answers for its stop orders (stuck_stops)\n'),
        ('\n'
         '    def unregister(self, sid: str) -> None:\n',
         '\n'
         '    # ── STUCK_STOP_20270101 BEGIN ── (DEF-462)\n'
         '    def register_stops(self, sid: str, provider: Callable[[], Dict[str, str]]) -> None:\n'
         '        """`provider` (a bound method; the manager is not kept alive) answers {GTT id: contract}: the stop orders of `sid` at the broker that\n'
         '        would outlive their leg and are not on its list (GttKillList) yet. It only reads what it has in memory."""\n'
         '        with self._lock:\n'
         '            self._stops.setdefault(str(sid), []).append(weakref.WeakMethod(provider))\n'
         '\n'
         '    def stuck_stops(self) -> List[tuple]:\n'
         '        """[(strategy, GTT id, contract)] as the strategies answer now. One that cannot answer does not hide the others."""\n'
         '        out = []\n'
         '        for sid, refs in list(self._stops.items()):\n'
         '            for ref in list(refs):\n'
         '                try:\n'
         '                    fn = ref()\n'
         '                    out += [(sid, str(g), str(s)) for g, s in (fn() if fn is not None else {}).items()]\n'
         '                except Exception:\n'
         '                    continue\n'
         '        return out\n'
         '    # ── STUCK_STOP_20270101 END ──\n'
         '\n'
         '    def unregister(self, sid: str) -> None:\n'),
        ('            self._claims.pop(str(sid), None)          # ── OPEN_GUARD_20261217 ──\n',
         '            self._claims.pop(str(sid), None)          # ── OPEN_GUARD_20261217 ──\n'
         '            self._stops.pop(str(sid), None)           # ── STUCK_STOP_20270101 ──\n'),
        ('            self._claims.clear()                      # ── OPEN_GUARD_20261217 ──\n',
         '            self._claims.clear()                      # ── OPEN_GUARD_20261217 ──\n'
         '            self._stops.clear()                       # ── STUCK_STOP_20270101 ──\n'),
        ('        home, out = _kill_dir(), []\n',
         '        home, out = _kill_dir(), []\n'
         '        # ── STUCK_STOP_20270101 ── (DEF-462) a condor puts its stop orders on its list only when all its legs are closed: until then it is\n'
         '        # asked itself. Asked first: one that goes from there to the list in this very moment is then found on the list.\n'
         '        stuck = LEDGER.stuck_stops()\n'),
        ('                out += [(sid, g) for g, sym in gtts.items() if sym == symbol]\n',
         '                out += [(sid, g) for g, sym in gtts.items() if sym == symbol]\n'
         '        for sid, g, sym in stuck:                         # ── STUCK_STOP_20270101 ──\n'
         '            if sym == symbol and sid != me and (me is None or _same_account(me, sid)) and (sid, g) not in out:\n'
         '                out.append((sid, g))\n'),
    ],
}

NEW = {                                                                      # path: (hash, may be run, packed text); the files stand in plain text in the repo
    'backend/app/engine/ic/test_ic_stuck_stop.py': ('12b3d02c90a0c9d1', False,
    ('c-qxm>vG#hmj17&=wW^sNMJ;yB+I6YQ{@ZoQCYSXiAg4_Rbe2qNg@IP4gi|ss$4Y>vCl9MHcztW(%ooWNXd@3rpA@n1kl&h=klG?r~5l`9gc5gGWjuFE`OBCEK1~$(fG$g=0y;VgS=RcZ{Y8A=`S~X-|c-T{`J5Afd9nB=;v4Of{W3|v!J)%'
     'JKpc^cl9S{^!oAPQO^^vhi@JqKIysQWE^IzT!hI4e#&Vi<B1r@X)Z-5VmT9GT+GweY%ZcA7ucCdvx&^aI9)->BrU|X6h#Q*6zOy-!UD$eUouN4^UxQgd05z$@*><oU)e%VJnC{ihk8*Vrcowy{6SskqL@RYSvZl<C=^QNC#W4ki3C1Do9VKM'
     'Qv59wUtFYOnxzZ+0=+NNg-oDG0;3Zt6v2M8u#mHjScDs>3w?&FdHgJKpi-O<U!20Ul1Z9Dxg?xHMeakqiKQ$a<?txQyQq+l^Le<G6A_Mq4A7T@h2}C|$_xrkVGw4K!i9u2%Ay+ytK>eX=5)2$D$FK0tuVjA)(SEFWqAG@3|B63;#igl(ibuu'
     '&qbWhL=0R2w2Ng{c#5h>$Yr?7r4JnoF?#j*Vs!rQ@&3V+gMa<wpYYF90rQ=v*;wkeovgAbnNbIma8s}LjH(?U2`aEivjhu=(?Vt*EH|_ysZ*<!{b&8|6K?!DbOx(ggjrE*`1lDm{B&Qyni6LaJJ7<f!@SQErWHV9uM;6}Bba7r^AN5794aBt'
     '5F6o#C<(I-74yUytWAa=c<~jrYh!uZ<*^*$SW;^d6jy5gL}p7Q_c{&}WcV=2*U;`HmHG2l`GKN16I^>yL<<RBkMy&q<~l0oR4S8UELgg6%}3EJgTeHG&UwTPsz}nu(SQ6fI(a{Qyx;8}djkG`iX!3rtQ3IlvrUjD0d@-PhWv28O8P=9Hz38y'
     'fyl>Mv@G%;vsDu0E8yfDihYrui5AN=1J)huU->52KZ`j`29{!GUf|?OHYXr|_$1U9{mfsNVKI-RYyI&I9{2X3VIM#EQIZ3<JNq8Wv4bC-Aect63<B2&PD|rY(s7||1_W^3J=1$r29eoD;sJlY1Lg7eurG#(`#m9?To$a9n5A%7xyxe*qWMfT'
     'KN{;9K(D|Tuoyr#5SEAav%9@nmadk8R!lIDlUMJ*xIOqUh@($37~`;1<8OmkrynnduRU>U{rY$|{IIpXTRC2l23Ad6XX%a1f+AZ1SHsv|jvg}Ky*DpTPA|kjjC}gFH=fJ!jVJ!TiX@2r1&FdIexmQ{%g9&XM*ao<b%uZaw0AK)JsqB7OP5aP'
     'm*FV*rQ7jD2VZwwPdJ^?`xn74z1q8rx0QESdW0mWBz$3BRZ00ACJTBhjN^0-$^r;rs~=RQA4h-Tk?1k~fMXiIf2GFs^5@^6tG$zp5zpI)Uwd!PPdxGd;|F-91;YW;{lpX9F8qJsiD#bZfdCZ$6D8Ah0CivrZAG6@(e9Ba4y(oY_Vy-n3Wicj'
     'C*LgG{vJ-Y)9L&Q+OJ_2$<BfrQg${;*FF@bDw!-+St2e|v?wCQqH5036xQ9xc7p3T9p7L-p7=g>QM-NsEqbK}!3vZ==Mt%#501(aX<do-jp{K>z?EQ&iJDhfnixk5bm*fU!Kti6gcMLYNw3q%#teN1Re(jV=mCEkh2@Xvmjgy?CW}EFF0LoQ'
     'rBJ~Keh1y?7{U?Z<swZ6qiiKzZp$Zg=jf;3(<pJ&%v_sl(BS3%6;cYvB4aScI6+01>s7vSka8t0E&$Bn9JuT}jVC#;3>Fh$)}ojQ0{{sC1-u7MW#$Wr1Po**V;Mqad%8m`?!Z(UulA@Wjs`n()JX6TSuE_fe5E__p;t9|{YUlc<61aR_7!Ee'
     '&>Op|lC?t6Fh>KxJyCl{6{4!H6cJfi9gyEa=j0Vj`1jx6tgHN`a2`WSr~B*(Z7+i?IdjRJhcU9ALVyZH_^@0+ez4!T1ab=C0FkMJpHjqOjxYh{t=E9q5ETmc(+S?4oSp_BKK_cTfFA&MzAm3e=O@G09gFHfp0EJ3_j2S>JFY*5*=A0K0waHl'
     '2o)y{OG*f0@FoO~QBzl>nE<46rU2mpL{4;pG>JC@WWtg_3co*M!2eibcbR>P#<CQ?b(-Du5o1@pf`!b<5pb~GzS1JlxX-=z$&ZMm+@Pszf<O}?BQ&jsZZ{qyqk)+EHvm*%UYn(K_yLFzCSw@~v!W;&Hj`5T!4qc|O)LU}tl?0!4nm!RFaisS'
     '!GM0_cel#bQy=gGpd%&yx<-x1!wBT+9Hnp}hgk+}*ZIq6bS91fG`xg4y#)=u4mX{$nqk>6c3_Iw=APA`CvL2%k+Smiy!O;=n2x5!8y{E%OXoqF1qn`ZAhZG_<<ck#s3a@^wCZv=jJ~aiR!e892vX(Wa%{-5^^UD~stcQwdFlKhm_*|u2>fNb'
     'bP`hY#C@vkby$q&$fVzcvdv4Le39Q+761@7x`dmmt3)#Gi^qQkle=a&0hbS`ddG&WPgvhrJ97R$dnoeA>QNlid(ZHwd!^Yim-rr53@{n5ie}3xV5*V_<21dYzHJeP8UVe<s|*1u1361uV$+(>h|#F}Wxw0ohi>iwZm{ifX)Q=$A!%UTm$45+'
     '526WuiSf&f?Jv&AaiKcS!hz0dO>SU@el&qEu3J&`FlJB<=rr+yfN0wyqy$l`BCDusMYl8tVB~xsRur!OLzJ0z?y&98;x1HnFl5Viv;N$v8<0{`Op_MT8e{ROdoDs#0)Pw*xz1pjf^ap7iU1sF<Wc;mQ7!{>olOGrtg+CwjN@i0&{)xQ6M!34'
     'M9>`;1dW#iCU2G{Z#W=8MGe9iIkAgHW7PXOsO}{eARk_RXLULNnGF)T4(O5fqV=K_U|{j$78q0$sxKTxZ!UNTUxDcPXN11=%Bfdz-OH{*Mxco%)OVYf<##nD3w~$6ZS|-r$7nfH1Avv|c+<)p+_t!b3Yr~i`j8)N+lS%<x&xy(0lGv3aR+j)'
     'd6iZoVbMughqW+7eeGLT*<MWdv(}Rdt1DYqdg2rIqsQYzXN%m%QF&!(P+Y6NJc7A7tZ6I>REPyhl$S_j8f7_$CQ=m>%Q2XO_SV?Y2#Ar$+rn`o8e8OvTO6BARtt#{G3v}kF~t7x(=CXlt2MF>_eoeIV?{}5vG!%u*RUROK#)#RdB=u33_?Le'
     'p+7+<st&@ZB$~~ODqsVLV*vh89l5>9BJi;Qmz3}g-E3r6!eL05wUijlAT#hDiiI1GqEkox!+itFkdq8fv~`Pun&f3VsM>viGz;Jqa_4~$PEURrcC^igVIqmswR(o)u)50iC;VLc2#OF>n7E15?u^Q*LjT79XoZS^$7nM-5zU|i$1Gciqhah{'
     '<I6*S$#JocYome661dOBje&Zl;RKI%))NDpvpT0;Y`*fQXPFKao*b~zynv$g<E$*fD7b2Wp}YYe7<MSXTAV<12=c!J0+G=76!b+5-M=5bxB53K!MsT^U|XzHoQEahmbUAHvb*f|!CY@C&{G9Wn-mTKg=xonLGQted{ziM%@M*Z%8)wYCH7s='
     'yHOaQLidc=D@eX?X__#Kfki>Z!&JN)^eR2jQY0rdWA?pSQMAVwqz*4A{MOm4#)>+u<0$BY{zN_2!a-Ir(-?J!F5HfZP6M!aQ~<`)kr?*sVwpIo+{B+n_lVwbAYtR&g8jR^xFQB8HHpQ5k-16F)CAmhTPcK^QB}UW>>pfNUP4$HOHGQ{sz_`{'
     'H3100c(tj1`SWk$?!rbxEsK3<7TfpzJOy7B{!()%cXhe6BIpWDkO`n5LAok9zOB}QBD2@BSWBsl2>?h`v%C=m1)0>i#=IVn06tJuMlG|BOqewViejuAkWXz@HAxh;2Z*Mr3zTdekSWmP_x9S<O5@Uz(dy}!y^eWNTSwjOPP!i1bZwt^8QLca'
     'L19BWSEQuF+yX+6eD<`-W@py$uvC?&P+4f6I#WEgYt&E7sH=iV%Lkg8;u@BhPA+-rh!Z2^q|Y&=IhN0PX{#y%nqHuu02xb*xmsr2%#);H8|%!*v+DC;RHq>6)G=r3oQl>w6k2LF0KB#@M?MBz(9Y9lL=MWG3b6^Fb=_^{&MM`4?p2*5q1LR6'
     'gs+A#L3K2O$z~~e%;nxlUW<QmvkrOEo^3_Sc>*FpNI`EoqMm{)Lso`^V2H?Z==)41HfZ=l1zgSBGwW@A9h^4mdadO29zX!EZRVaHoOUax6x<Fczpubb0Ccd;`-660oDkS-1-KA3QNO<Vj7nbxR>4(h0E8DxdD@n~ZskY*U-`rR27dVQwQ8_x'
     '+|>ZLnsstwjM-+nwZ-<B#8tJzw4$ABn6am1S6pwHA@p`&l@NWce$l{QuQn9i0@_qI$=eNiMP5-^@i?~VE1;I8v2;-^hHNw|>0U~BxtC<CHZ@zV-LPGy-|E2pOL>O*hA2v#Q7UZ4`kJg@n1gc=$6MK^g=<C_m<e=X@dmJjhW_XqRzk5~0u)Kc'
     'NJL8FRcS}NZ%kk9I8hl^i_zq&t`d}4#Ca*J*e3Vv--E5jAl8DGWx-`}KDaEMWtvC4wWkdTnbd`89v`k$I3R8dP-OCVIj$0i)S&j~QMdSo_+cOp_UoiuX6abwc`#W4;);^Op{;D%<#Ju|gLtNP5}MNV)Yz-W!mGrAGzEa2a-3eyRQ3TbMMaG2'
     'IF$@MNs?DrLlFnU)fNHSQh>5baw(|jC@=>8HKxm;B}E8^aQj*U7N01{1YI)XvN3Q6_vMM~Ie}f3R?u7^l~#fXlcZZA{z!p53zbDV@r<CXhH=$sGgE5OCnl*2c$<9huua&`jUSE++;Jv0Mm$aZc+>%^VQSFw?Cv)~Xk<zsx{;#t@AsR(z_(T-'
     '|9^0<E0GnBsJuBp0pVQ6Ay}(<y2=K)PrQhdRUrpQ`<B~+yNO889bU8!e!Tzqq0LubW^xf`Hxvxf;k$e%h<#>2Ebu7@ddxVga+ibb#3=?!QYD=%J~^{HROh%4vc`tCq?EuJ_lSkQ=00l6sn9(qj9{C&s@j0KhD=+%O-n9xK0pn$*{`?YN?32z'
     'lh;@e*NVU+^U&rHF^<~aBOqDZ+p2R%d-UaNBQT{6RXdH<PY-7jB5|0-n-)H#VWAgITcftdID_%jQ#-0{?hg1c9-1PqvxchV)H3ST8qKgzJDVTxD>nB`aPpo=%-th)(Au|6ADJCNj<h^_^m(T>D{TRGC0>HIR#`2WRERBZY(cTo`Y7k_TFzEU'
     'Lk_Hk0!hHlG5nu6&*KmGlBKK20<(2!nm9)sPIw(lw{@1vLk|n4S1n}{!xIs>y*O%Yi_}1oHXM4fkwuwb!V#wu`LxZHnL~SJ2%R~K{%6tKZw)9R_N_bpTt$aBz95)E6<bDS^oP<omFF{l&SAa)W7~is?}hVs?RKN$!O2z;d>OZ@&yIk+*NQuB'
     'zpzw2O}%4d?}sUhb(ojxp@ualyczzmh8l?SxM#5h!YcHiaM!HlAWVVCJ+*bL#D+vh85cGoCPqR;w5^VTVLT0k;%VStWItf3pb1aKUR%8JT~xo<8B$pyW*_fsDSE)E7&to%Mw^ThZL0e!W5XbClt|@-b-Wg@r<EStOeHP?Zn1-Enjl1u!-8|j'
     '0Bd33j(1d-eX;Ze8BqdUo&uK<Cm$<6mJoW$C8Sa6ZLl8P+wHkJ9SnKo;V1AMFtwGkt<qINM8HHp<|vgXYyiIIAh*&fCRjMoGv@<iZBFpf^Vy0NtxXFA=kON*)P$G?_p0%4c;32`vJBBwBUPPh0<0gW;e=mkJZsrxP$skn{T7@6L+}IMd!?`l'
     'awcU4<!LhLd>H<9M6Pnjj+;@QFp$7X&@)<+xAz!mQ94Q@3)Es9hBR-^DDL+7C!<Cw_>W`JdaZ01;K%9k_1odO_ISmE|9l6g8N6qqyk67ff?@+I*Vm@7vg}ob*VwmQU{*BJU9ADE3od|%3$zP^A0O(?1Ii@C3_Q$;pM_DPvBM&oOkzq@&sShw'
     'L+yIqp+tdE2GPh<4FBh~STssXOX%20bxl6>L@WN}!g$=uH{GcT5Q8|}j@N=87rvrSDJ2ikmk*CZk=L)l2PGPztfFx^M1aN{aSW-X%9B7SvbP(cJ{*`<0qKk_VKq?Mw%^p$*+*uyI2#_QZR*MxgYBUiuglugwvV#Z;t>tQShA7cV2KDD*TR-I'
     '5~FN{{j0`K(M%gtOit3M1=YPV70hC8iE(DML--{@_co+7tL_bIfY<0(ZyH)bjke=4;y)mq5#|B&h6!lg2R**f!L&`z)KB&?1qxL2jn90yH9Ff6sRodFm>?;39&CZcy{j$3{^KX@hnvhXpLJT1ABy%((grM&)?ThoSN4<##~|c++jbv|Eg}WA'
     '3!HOBW!^}<$+My?RARU}q7Xg<80qZDN_3K3OUFb$nOo&zS!^)MiUAr*;K#nWRgQt;PBCEgGGd8jK>Pw;{0i1WZPw922~vGO5&q)GGyO<@J=XcP@#c;HYXBJIY=~d%y*{?_G?vSL@2auGsMfaX!W~$?7Z-3VB{~<Qlhaf2;{5&abw_7VHLAb>'
     '_4K?l*VpDD)j4s|0lHE>okx%ps%nqc^S0$;E7M)0myDDKBb#AToV9(e@)q+lz{L!v!py{-&P2wtpqMrEgGV1-&pHQ%Tx)#iY63`Oe+i~ROMAf1?d##`a5NO40ma+VNW6dX;pZ2pr@s*ip(qlO%30*Co<-fVPl0v2sxF^V{qS+5(gsa|9=WMV'
     '#Ba6ll<RXExlATG;v%MQdCrf71p3E>_&E%Zg>MA(on_$yU(NECUCYEA^K3o8@xc60D=!qA<ntOj6SSEDS{@mpBPlhHKA<Bi4?aZmz>TqckJUtcuF+EmH3vi-eICTqhl(y-dj{6Q6m=@6w`~LI__(r*gXa7(B^BCg8G$TN1bsEVz~ME!X}p4N'
     'zrO7>L+=)ggjRI91WhWRod%z`?#rloGlb!(8*D@1(vNZ=WQ2zx%XEr+GcQ0TRVnIKT2jiV%|Emmw3Sm9t3uxDd`e!c`&OrAIj(htFUK%HM+w*}+1jQ6$T-#OLMOnW%UqrQ;!{#&qj)jWsW}#G&V(Ze<pzQBK+zsqv{nz_$~`#ks-rdKIc61I'
     ';6zn}c}x4Pc#1Jo1246qqld+4ZYW`Od5aru-GgWT{x^VDf7n~e=c{51#JV?9y3G_m-ExZj&B-}fmMGVl2v&xZ1xUI|HBfVHIYrJ+vZ_X_&_nPnc2zv5Qpgx9Dc|=w#jiP_NQ2X`3^YcVEtG=MG5iVyqj4x#c^xJNg~zI1k%AqFcrCp_1{tV~'
     'QR{<-b5wP9bnKdImn%ZmcV=eYmyl()Hfu>)TC;7*P*?#A6<}sfW&)JyjLuKqz8#(`5Vp879+^deS|A&_%yQ5EWM<tG(k86%t-yl0@Phe618@*dy{&U!Sax~al06cOAH=?Y)R61t?L9(WJr`KoUp}z{Rqz~xbpV1s*4|lIgK-8|b_iH_9F)hr'
     '|B?#-`o}-D5!4%7<}e_~oD8(2TnY>qaiiZN1*bWDyKUfr0C^+>n=YLLD`5I{nS9%nlELSM$n|X~rBzrZr1+fjL?)BUzI=rVR)Ti7#eUG?RY_?8=J=`#VHfLYOzGNHb(4rv%vkkoOD3s+m3DQ*i6B;}^+8D`e^dqR2;kh4CS}jaa@=SNS{pnx'
     'Q{|hbwJkF|ejDZHdJ($pM6U^FeB&V@bqJS&0biEuRzw&O)<O1m_0rwO%g-7&v0(JIP$yhmJb9Vlx9!7ei*?XrrC>Zap;h*?=(wv%jkH3Mt!W+R3J}U3Q6Xw&#&IRvIN4_7Kb)?ogAd)St$BP8%Li$uO_`v=?!CYApi;2JYjV(xfP!M9qF!uE'
     'ZLU_Mt)xBccqoViU$vqy+)<k&m6xTN0H^aBKo!pUdarSY5Q9-`ikc7F@I@(WYH0OCg)RN!Fxz?eDL^IdP=H>e`-4>CfX%Q<?l`^lIpIm=LeP1K%56h>r(%rmT$UipYxP<<&4F+r=K5;I?HG=CD@>_~KM;4Hi9;+h?Z8_$xpov$8*^swWXbm^'
     'nLfPT_39C9>r$ovh>W~?M0*^Ec`iolv^;}et~hBb?X~NWsud}CF8;<}|Hir57)rgt{1v=r0&fbSLz?DLZ4g9BR0M&8eBp5lpz=iRgQM}(S67~BkGf?SGLtjF2xf(-Evib-*12!>9X?gBONjC)0rkRLMW#!>fT5O3#y22XrJN1|3HsT*^}s5p'
     'j(-*b@QJ-wpsl3sKf=`B7R5WT&Zl^qU0>!?mhr>M#Ob{4a=f^M_dcnw*SPCBOH(v}u#!&a<@r0d(Dtnjpg!s2iMpicuJg9n>0?{R$9-}3d5g(=+EtkhiYF@9gY_F*Vk$d{)I_dL71~5Ae;D6`FyADo1nhtjs+(lBxMs@;+JPn&Vx+N<w?#!s'
     'Y(FVu-GlVDTPBhcVu2~U4|3S3^zpGS4J6iz>;omAI9rdFG+K4_?qoVC8Cz5Tvo;`=#pe;YYRP-eB_}*viypL6#5#MYTD?+UPcc_kP<+Lo?}WpNx_zM~vDEEqOW(GqWM^qQb%drOG{g%7QF_aba@(f3S5*wFL=VU$Ven~$>GW&p)l>A^wnCFE'
     'UD6V{=CA-RG_N?Gs|JWRHZetXV*bFQ(ZxH1Qj8B-j1M}c{LZO|Ha6UAP2<=i^u0>HKWFeE=SsSTqhC2j7uF2MoCFtz1mP`Tnz^C?Kkc+lW;!xOac{g;P_F5U9VHyChbk4rSLL&mW~EEW^i1s>GorY8oU11*wH&B-pGHtB03`;!K@=GZFNJwg'
     'Qwqw>q|tbMju1!SVaKke$`#ijuxmF8JG_~?K$(0sZNV1lCyHk@5H4n{mWC0EaZdi%NPlxHj4$Y16|}EvAH38#HGE+y1w1fimCxuBa<a`b5|buSHNo^s-yhR;_Znv~OW#(}q@glPm#5;qR0P2?<I2+4#fB+)sdWQNv)%$?f^G@TK0Rm&&C;%k'
     'Ik{%G&H17Zo%l~gl(*ryh&NWOmA6#rzKp&i<`ghF#zuFTMiYw!reU^L+yY;_S6j^*6>@F<Gvp>#CLU}H0(gRRa_oDAc5_zSRipFp695F<QZH{DrBnjSJXHoUt)`PH$bQ(_a^(ePM1hTB?V+PKm=4zy-wRHOQ^|RWY`-4EDg(Vg;0g_Wio~RY'
     'VADZXTp}Z0U3QSB(IkhTcqbCJx#eRsNkm7F9DNT%Bbc|?wLt<PEKnz?2U`x!Iy>E>U0&0nHuBXp+upYs`aF!MTL;~qF<q|Nm*n+6J#6L8ly65+9<e79zT&O*zPLUc5d^<vKp7ts*-K@r9c6U4m78sY>PO&pVTV?uoVH>%TCk6PYsOi{qT-s@'
     'wL-UY><Tw5$`R73hw4YKR{6?RRyLk)DSox>#1QmbGNDIJJSfUTnx5}vXiKl6d&`<Jz%uFdtFUiqcCxPV5U5@seWHr6kjF_8CKSyU5yS6W*z1UN7`I4%RK@LbLKPOVVu9vjWs;mUEAMc|z_-M1b6Ei6yDA@18(fNz3p|Rg5|q|xCcn^dFwqtM'
     'q15SnyfciPL>L7?-VccPIzg}qqa+AA<;lP)-(aP0<nhY$gPxsx=doLDDT`%>M`@=W6`Q%6Ccf^=zG$Rzi`O)<tiQY+%Vi;k^iRYap|V<DU%Z@!V~GjBm5=7FPs0hIz1ndpx&+u<xZ0@<lS2&?aVP(j*<)_KPOQ3}43wpooAmha<PLYk=&Spg'
     'N)2E4#T~t{d%?S?F%+!<7B>L(U!0!uefy8`zJ2lPFT+>wF2vc3iwnHQbMOBE^Zmxw')),
}

sha = lambda b: hashlib.sha256(b).hexdigest()[:16]
def body_of(rel):
    h, _, t = NEW[rel]; b = zlib.decompress(base64.b85decode(t))
    if sha(b) != h: die(f"the packed text of {rel} is damaged")
    return b
def copies(rel):
    yield os.path.join(repo, rel)
    for a, b in BUILD.items():
        if rel.startswith(a) and os.path.isdir(os.path.join(repo, b)):
            yield os.path.join(repo, b + rel[len(a):])
def rd(p):
    with open(p, "rb") as f: return f.read()
def wr(p, b):
    with open(p, "wb") as f: f.write(b)
name = lambda p: os.path.relpath(p, repo)
def generate():
    for cmd in GENERATORS:
        g = os.path.join(repo, cmd[0])
        if os.path.exists(g):
            r = subprocess.run([sys.executable, g] + cmd[1:], cwd=repo, capture_output=True, text=True)
            if r.returncode: print(f"  !! {' '.join(cmd)} failed - pre-commit will refresh it")
def applied(cur, rel): return all(nw.encode() in cur for _, nw in EDITS[rel])
def tidy(d):
    while os.path.isdir(d) and d != repo:
        if [x for x in os.listdir(d) if x != "__pycache__"]: return
        shutil.rmtree(d, ignore_errors=True); d = os.path.dirname(d)
if "--rollback" in args:
    n = 0
    for rel in EDITS:
        for p in copies(rel):
            if not os.path.exists(p): continue
            cur, bak = rd(p), p + ".bak-" + FENCE
            if not applied(cur, rel):
                if os.path.exists(bak): print("  not applied here, backup left:", name(bak))
                continue
            back = cur                     # take out exactly what was put in: a later edit elsewhere in the file stays
            for old, nw in reversed(EDITS[rel]): back = back.replace(nw.encode(), old.encode())
            wr(p, back); n += 1
            if os.path.exists(bak): os.remove(bak)
    for rel in NEW:
        body = body_of(rel)
        for p in copies(rel):
            if not os.path.exists(p): continue
            if rd(p) != body: print("  changed since apply, left as is:", name(p)); continue
            os.remove(p); n += 1; tidy(os.path.dirname(p))
    for rel in GONE:
        for p in copies(rel):
            bak = p + ".bak-" + FENCE
            if os.path.exists(bak) and not os.path.exists(p):
                os.makedirs(os.path.dirname(p), exist_ok=True); shutil.copy2(bak, p); os.remove(bak); n += 1
            elif not os.path.exists(p): print("  no backup, take it from git:", name(p))
    generate(); print(f"rolled back {n} file(s)"); sys.exit(0)
for _pf, _fence in PARENTS.items():
    if _pf in GONE and not os.path.exists(os.path.join(repo, _pf)): continue      # this change takes it out: it was applied before
    if not os.path.exists(os.path.join(repo, _pf)): die(f"{_pf} missing")
    if _fence.encode() not in rd(os.path.join(repo, _pf)): die(f"parent fence {_fence} missing in {_pf}")
plan, there = [], 0
for rel in EDITS:
    for p in copies(rel):
        if not os.path.exists(p): die(f"{name(p)} missing")
        cur = rd(p)
        if applied(cur, rel): there += 1; continue
        if FENCE.encode() in cur: die(f"{name(p)} carries {FENCE} but not this change: half applied or edited; --rollback first")
        new = cur
        for old, nw in EDITS[rel]:
            if new.count(old.encode()) != 1: die(f"{name(p)}: expected 1 match, found {new.count(old.encode())}: {old[:80]!r}")
            new = new.replace(old.encode(), nw.encode())
        plan.append((p, cur, new))
for rel in NEW:
    body = body_of(rel)
    for p in copies(rel):
        if os.path.exists(p) and rd(p) == body: there += 1; continue
        if os.path.exists(p): die(f"{name(p)} exists with other content")
        plan.append((p, None, body))
for rel, h in GONE.items():
    for p in copies(rel):
        if not os.path.exists(p): there += 1; continue
        if sha(rd(p)) != h: die(f"{name(p)} is to go, but it was changed since: look at it first")
        plan.append((p, rd(p), None))
if not plan: print(f"ok already applied ({there} files)"); sys.exit(0)
st = subprocess.run(["git", "status", "--porcelain", "--"] + [name(p) for p, _, _ in plan], cwd=repo, capture_output=True, text=True).stdout
if st.strip() and "--force" not in args: die("uncommitted changes on a target:\n" + st)
def _term(*_): raise KeyboardInterrupt   # a kill (SIGTERM) restores like Ctrl-C
signal.signal(signal.SIGTERM, _term)
done = []
def undo():
    for p, cur in reversed(done):
        bak = p + ".bak-" + FENCE
        if cur is None:
            if os.path.exists(p): os.remove(p)
            tidy(os.path.dirname(p))
        elif os.path.exists(bak): os.makedirs(os.path.dirname(p), exist_ok=True); shutil.copy2(bak, p); os.remove(bak)
        else: wr(p, cur)
    generate()
try:
    for p, cur, new in plan:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if cur is not None: shutil.copy2(p, p + ".bak-" + FENCE)
        done.append((p, cur))
        if new is None: os.remove(p); print("  removed", name(p)); continue
        wr(p, new); rel = name(p)
        if cur is None and NEW.get(rel, NEW.get(rel.replace("desktop/src-tauri/", "", 1), (0, False)))[1]: os.chmod(p, 0o755)
        print("  " + ("wrote" if cur is None else "patched"), rel)
except BaseException as e:
    undo(); die(f"write failed {e!r} - restored")
for p, _, new in plan:
    if new is None: tidy(os.path.dirname(p)) if not [x for x in os.listdir(os.path.dirname(p)) if x != "__pycache__"] else None
generate()
if "--skip-tests" not in args:
    rs = os.path.join(repo, "scripts", "run_suites.py")   # every suite gets a throw-away HOME (DEF-094, DEF-113)
    home = tempfile.mkdtemp(prefix="apply_home_"); env = dict(os.environ, HOME=home, TMPDIR=home)
    try:
        from concurrent.futures import ThreadPoolExecutor
        one = lambda t: subprocess.run([sys.executable, rs, t], cwd=repo, env=env, capture_output=True, text=True)
        with ThreadPoolExecutor(4) as ex: res = list(ex.map(one, TESTS))      # side by side, four at a time
    except BaseException:   # Ctrl-C or a kill mid-test: never leave the change applied but untested
        undo(); shutil.rmtree(home, ignore_errors=True); die("interrupted during the tests - restored")
    shutil.rmtree(home, ignore_errors=True)
    bad = [(t, r) for t, r in zip(TESTS, res) if r.returncode or "no such file" in (r.stdout + r.stderr).lower()]
    idle = [t for t, r in zip(TESTS, res) if "1 not runnable here" in r.stdout]
    print(f"  {len(TESTS) - len(bad) - len(idle)} of {len(TESTS)} suites pass" + (f"; not runnable with this Python: {', '.join(idle)}" if idle else ""))
    if bad:
        for t, r in bad: print(f"--- {t}\n" + (r.stdout + r.stderr)[-2500:])
        undo(); die("suites failed - restored")
print('ok STUCK_STOP_20270101 applied: the account guard knows a stuck stop order of Icarus and Icefield at once. The installed app does it after the next build, a VPS after its update.')
