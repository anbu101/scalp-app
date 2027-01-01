#!/usr/bin/env python3
# apply_icefield_form.py — fence IC4_FORM_SETTINGS_20270101 (DEF-436, TD-442)
# Backtest page: Icefield (IC V4) gets a form of its own, filled from its Settings every time the page opens. It shared one leg table in the browser with
# Indica and Icarus, so a run could go out with a cap of 800 and no stop typed for another condor. A typed change is named above the form, one button undoes it.
# Only the Backtest page changes: no engine, no Settings, no Paper or Live.
# Run: python3 apply_icefield_form.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import base64, hashlib, os, shutil, signal, subprocess, sys, tempfile, zlib
FENCE = 'IC4_FORM_SETTINGS_20270101'
PARENTS = {'frontend/src/pages/Backtest.jsx': 'EMBER_F_20270101', 'frontend/src/api.js': 'AUDIT_FIXES_20261224'}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_icefield_form.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ['frontend/scripts/test_icefield_form.mjs', 'frontend/scripts/test_ember_config.mjs', 'frontend/scripts/test_snx_config.mjs']
GENERATORS = [['scripts/gen_repo_map.py'], ['scripts/regression/master_suite.py', 'refresh']]
GONE = {}

EDITS = {
    'frontend/src/pages/Backtest.jsx': [
        ('import { fmtIcSl } from "./backtest/paramFormat";\n',
         'import { fmtIcSl } from "./backtest/paramFormat";\n'
          'import { IC4_ED2, ic4Edition2, ic4FromSettings, ic4Notice } from "./backtest/icefieldForm";   // ── IC4_FORM_SETTINGS_20270101 ── (DEF-436)\n'
          'import { loadStrategySettings } from "../api";\n'),
        ('import { Money } from "../components/kit/ui";\n',
         'import { Button, Money, Notice } from "../components/kit/ui";\n'),
        ('// ── IC4_ICEFIELD_20261211 ── Icefield defaults (= loader IC4_FEATURES)\n'
         'const IC4_SECOND_DEFAULT = { enabled: true, delay_min: 30, cutoff: "14:30" };   // ── IC4_ED2_20261213 ── S\n'
         '// ── IC4_ED2_20261213 ── Edition 2 adjustment buys: call cap ₹120, put ₹88, trailing target 75 / 25, fixed TP off\n'
         'const IC4_ADJ_ED2 = { L1: { premium_max: 120, tp_val: 0, trail_arm: 75, trail_pct: 25 }, L2: { premium_max: 88, tp_val: 0, trail_arm: 75, trail_pct: 25 } };\n'
         'const IC4_RSI_DEFAULT = { enabled: true, rsi_level: 70, backstop_pct: 55, from_time: "09:30", restore: true };\n',
         '// ── IC4_FORM_SETTINGS_20270101 ── the form Indica and Icarus share, as this browser kept it\n'
          'const icSharedForm = (k) => ({\n'
          '  entryTime: k.entryTime ?? "09:18", exitTime: k.exitTime ?? "15:28", legs: Array.isArray(k.legs) && k.legs.length === 4 ? k.legs : DEFAULT_IC_LEGS,\n'
          '  wingMode: k.wingMode ?? "real_fallback", skewMult: k.skewMult ?? 1.0, nextOpenTime: k.nextOpenTime ?? "09:16", expiryExitTime: k.expiryExitTime ?? "15:28",\n'
          '  adjustOn: k.adjustOn ?? true, adjustOnly: k.adjustOnly ?? false /* ── ADJ_ONLY ── */, adjustDelay: k.adjustDelay ?? 60,\n'
          '  workers: k.workers ?? 1,                                     // ── IC_PARALLEL ── 1 = serial; the runner forces serial in NEXT_OPEN mode (a carried position crosses '
          'chunk bounds)\n'
          '  minEntryIv: k.minEntryIv ?? 0,                               // ── IC_MIN_ENTRY_IV ── DECIMAL (0.10 = 10%), 0 = off\n'
          '  shortTpSkipExp: k.shortTpSkipExp ?? false,                   // ── IC2_SHORT_TP_SKIP_EXP_20261015 ──\n'
          '  adjFill: k.adjFill === "close" ? "close" : "open",           // ── IC_ADJ_FILL_OPEN_20261101 ── open (live) | close (older runs)\n'
          '  expiryContract: k.expiryContract === "next" ? "next" : "current",   // ── IC2_EXPIRY_NEXT_20261103 ──\n'
          '  hedgeFlat: k.hedgeFlat !== false,                            // ── IC2_HEDGE_FLAT_20261117 ──\n'
          '  adjust: k.adjust && k.adjust.L1 && k.adjust.L2 ? k.adjust : DEFAULT_IC_ADJUST,\n'
          '});\n'),
        ('  const [icEntryTime, setIcEntryTime] = useState(icSaved.entryTime ?? "09:18");\n'
         '  const [icExitTime, setIcExitTime] = useState(icSaved.exitTime ?? "15:28");\n'
         '  const [icLegs, setIcLegs] = useState(\n'
         '    Array.isArray(icSaved.legs) && icSaved.legs.length === 4 ? icSaved.legs : DEFAULT_IC_LEGS);\n'
         '  const [icWingMode, setIcWingMode] = useState(icSaved.wingMode ?? "real_fallback");\n'
         '  const [icSkewMult, setIcSkewMult] = useState(icSaved.skewMult ?? 1.0);\n'
         '  // ── IC_V2 BEGIN ── carry timings + adjustment legs\n'
         '  const [icNextOpenTime, setIcNextOpenTime] = useState(icSaved.nextOpenTime ?? "09:16");\n'
         '  const [icExpiryExitTime, setIcExpiryExitTime] = useState(icSaved.expiryExitTime ?? "15:28");\n'
         '  const [icAdjustOn, setIcAdjustOn] = useState(icSaved.adjustOn ?? true);\n'
         '  // ── ADJ_ONLY ── signal-track L1–L4, execute only the ·ADJ legs\n'
         '  const [icAdjustOnly, setIcAdjustOnly] = useState(icSaved.adjustOnly ?? false);\n'
         '  const [icAdjustDelay, setIcAdjustDelay] = useState(icSaved.adjustDelay ?? 60);\n'
         '  // ── IC_PARALLEL ── 1 = serial. Ignored (forced serial) by the runner in\n'
         '  // IC_V2/NEXT_OPEN mode, because a carried position crosses chunk bounds.\n'
         '  const [icWorkers, setIcWorkers] = useState(icSaved.workers ?? 1);\n'
         '  // ── IC_MIN_ENTRY_IV ── DECIMAL (0.10 = 10%), 0 = off. Works with ANY\n'
         "  // SL mode, unlike TSG's equivalent which is inert without delta mode.\n"
         '  const [icMinEntryIv, setIcMinEntryIv] = useState(icSaved.minEntryIv ?? 0);\n'
         "  // ── IC2_SHORT_TP_SKIP_EXP_20261015 ── SELL-leg TP off on the contract's expiry day\n"
         '  const [icShortTpSkipExp, setIcShortTpSkipExp] = useState(icSaved.shortTpSkipExp ?? false);\n'
         '  // ── IC_ADJ_FILL_OPEN_20261101 ── adjustment buy price: OPEN of the activation minute (live) | its CLOSE (older runs)\n'
         '  const [icAdjFill, setIcAdjFill] = useState(icSaved.adjFill === "close" ? "close" : "open");\n'
         "  // ── IC2_EXPIRY_NEXT_20261103 ── expiry day: this week's contract (squared off that day) | next week's (carried)\n"
         '  const [icExpiryContract, setIcExpiryContract] = useState(icSaved.expiryContract === "next" ? "next" : "current");\n'
         '  // ── IC2_HEDGE_FLAT_20261117 ── sell the L3/L4 wings once every other leg is closed (default ON, as live)\n'
         '  const [icHedgeFlat, setIcHedgeFlat] = useState(icSaved.hedgeFlat !== false);\n'
         '  const [icAdjust, setIcAdjust] = useState(\n'
         '    icSaved.adjust && icSaved.adjust.L1 && icSaved.adjust.L2 ? icSaved.adjust : DEFAULT_IC_ADJUST);\n'
         '  const setIcAdj = useCallback((legId, key, val) => {\n'
         '    setIcAdjust((prev) => ({ ...prev, [legId]: { ...prev[legId], [key]: val } }));\n'
         '  }, []);\n'
         '  // ── IC_V2 END ──\n'
         "  // ── IC4_ICEFIELD_20261211 ── Icefield's own rules (sent only for IC_V4)\n"
         '  const [icOpenDrop, setIcOpenDrop] = useState(icSaved.openDrop ?? 0.2);\n'
         '  const [icSecond, setIcSecond] = useState({ ...IC4_SECOND_DEFAULT, ...(icSaved.second || {}) });\n'
         '  const [icRsi, setIcRsi] = useState({ ...IC4_RSI_DEFAULT, ...(icSaved.rsi || {}) });\n'
         '  useEffect(() => {\n'
         '    try { localStorage.setItem(IC_LS_KEY, JSON.stringify({ entryTime: icEntryTime, exitTime: icExitTime, legs: icLegs, wingMode: icWingMode, skewMult: icSkewMult, '
         'nextOpenTime: icNextOpenTime, expiryExitTime: icExpiryExitTime, adjustOn: icAdjustOn, adjustDelay: icAdjustDelay, adjust: icAdjust, adjustOnly: icAdjustOnly, workers: '
         'icWorkers, minEntryIv: icMinEntryIv, shortTpSkipExp: icShortTpSkipExp, adjFill: icAdjFill, expiryContract: icExpiryContract, hedgeFlat: icHedgeFlat, openDrop: '
         'icOpenDrop, second: icSecond, rsi: icRsi })); } catch { /* ignore */ }   // ── IC_ADJ_FILL_OPEN_20261101 / IC2_EXPIRY_NEXT_20261103 / IC2_HEDGE_FLAT_20261117 ──\n'
         '  }, [icEntryTime, icExitTime, icLegs, icWingMode, icSkewMult, icNextOpenTime, icExpiryExitTime, icAdjustOn, icAdjustDelay, icAdjust, icAdjustOnly, icWorkers, '
         'icMinEntryIv, icShortTpSkipExp, icAdjFill, icExpiryContract, icHedgeFlat, icOpenDrop, icSecond, icRsi]);\n'
         '  const setIcLeg = useCallback((idx, key, val) => {\n'
         '    setIcLegs((prev) => prev.map((l, i) => (i === idx ? { ...l, [key]: val } : l)));\n'
         '  }, []);\n',
         '  // ── IC4_FORM_SETTINGS_20270101 ── BEGIN (DEF-436) Indica and Icarus share one form, kept in the browser; Icefield has its own, read from its Settings\n'
          '  // every time the page opens, so what was typed for another condor never reaches an Icefield run.\n'
          '  const [icShared, setIcShared] = useState(() => icSharedForm(icSaved));\n'
          '  const [ic4Form, setIc4Form] = useState(IC4_ED2);\n'
          '  const [ic4Base, setIc4Base] = useState({ form: IC4_ED2, from: null });   // from: null = being read | "settings" | "edition2" (could not be read)\n'
          '  const readIc4Settings = useCallback(async () => {\n'
          '    setIc4Base({ form: IC4_ED2, from: null });\n'
          '    let own = null;\n'
          '    try { own = ic4FromSettings(await loadStrategySettings("IC_V4")); } catch { /* the form says it could not be read */ }\n'
          '    setIc4Form(own || IC4_ED2);\n'
          '    setIc4Base({ form: own || IC4_ED2, from: own ? "settings" : "edition2" });\n'
          '  }, []);\n'
          '  useEffect(() => { readIc4Settings(); }, [readIc4Settings]);\n'
          '  const ic4Wait = isICV4 && !ic4Base.from;                                 // no run and no typing before the values are there\n'
          '  const ic4Says = isICV4 ? ic4Notice(ic4Form, ic4Base.form, ic4Base.from) : null;\n'
          '  const { entryTime: icEntryTime, exitTime: icExitTime, legs: icLegs, wingMode: icWingMode, skewMult: icSkewMult, nextOpenTime: icNextOpenTime, expiryExitTime: '
          'icExpiryExitTime,\n'
          '    adjustOn: icAdjustOn, adjustOnly: icAdjustOnly, adjustDelay: icAdjustDelay, workers: icWorkers, minEntryIv: icMinEntryIv, shortTpSkipExp: icShortTpSkipExp, '
          'adjFill: icAdjFill,\n'
          '    expiryContract: icExpiryContract, hedgeFlat: icHedgeFlat, adjust: icAdjust, openDrop: icOpenDrop, second: icSecond, rsi: icRsi } = isICV4 ? ic4Form : icShared;\n'
          '  const setIc = useCallback((key, v) => (isICV4 ? setIc4Form : setIcShared)((p) => ({ ...p, [key]: typeof v === "function" ? v(p[key]) : v })), [isICV4]);\n'
          '  const setIcAdj = useCallback((legId, key, val) => setIc("adjust", (prev) => ({ ...prev, [legId]: { ...prev[legId], [key]: val } })), [setIc]);\n'
          '  useEffect(() => {\n'
          '    try { localStorage.setItem(IC_LS_KEY, JSON.stringify(icShared)); } catch { /* ignore */ }\n'
          '  }, [icShared]);\n'
          '  // ── IC4_FORM_SETTINGS_20270101 ── END\n'
          '  const setIcLeg = useCallback((idx, key, val) => {\n'
          '    setIc("legs", (prev) => prev.map((l, i) => (i === idx ? { ...l, [key]: val } : l)));\n'
          '  }, [setIc]);\n'),
        ('      // ── IC_V1 ── legs carry everything; shared form fields are not read\n',
         '      // ── IC_V1 ── legs carry everything; shared form fields are not read\n'
          '      // ── IC4_FORM_SETTINGS_20270101 ── by the strategy asked for, not the one on screen: the Portfolio tab builds Icefield while another one is picked\n'
          '      const { entryTime: icEntryTime, exitTime: icExitTime, legs: icLegs, wingMode: icWingMode, skewMult: icSkewMult, nextOpenTime: icNextOpenTime, expiryExitTime: '
          'icExpiryExitTime,\n'
          '        adjustOn: icAdjustOn, adjustOnly: icAdjustOnly, adjustDelay: icAdjustDelay, workers: icWorkers, minEntryIv: icMinEntryIv, shortTpSkipExp: icShortTpSkipExp, '
          'adjFill: icAdjFill,\n'
          '        expiryContract: icExpiryContract, hedgeFlat: icHedgeFlat, adjust: icAdjust, openDrop: icOpenDrop, second: icSecond, rsi: icRsi } = sid === "IC_V4" ? ic4Form : '
          'icShared;\n'),
        ('      icEntryTime, icExitTime, icLegs, icWingMode, icSkewMult,\n',
         '      icShared, ic4Form,   // ── IC4_FORM_SETTINGS_20270101 ── stale-closure rule\n'),
        ('      ember,   // ── EMBER_F_20270101 ──\n'
         '      icNextOpenTime, icExpiryExitTime, icAdjustOn, icAdjustDelay, icAdjust, icAdjustOnly,   // ── IC_V2 ──\n'
         '      icWorkers, icMinEntryIv, icShortTpSkipExp, icAdjFill, icExpiryContract, icHedgeFlat, icOpenDrop, icSecond, icRsi,   // ── IC4_ICEFIELD_20261211 ──  ── '
         'IC2_HEDGE_FLAT_20261117 ── ── IC2_EXPIRY_NEXT_20261103 ── ── IC_PARALLEL / IC_MIN_ENTRY_IV / IC2_SHORT_TP_SKIP_EXP_20261015 / IC_ADJ_FILL_OPEN_20261101 ── '
         'stale-closure rule: buildConfig reads them, so they land here\n',
         '      ember,   // ── EMBER_F_20270101 ──\n'),
        ('            <div style={{ gridColumn: "1 / -1", marginTop: 8 }}>\n'
         '              <div style={{ display: "flex", gap: spacing.md, marginBottom: spacing.md }}>\n'
         '                <Field label="Entry time (fills at prev-candle close)"><input type="text" style={inputStyle} value={icEntryTime} onChange={(e) => '
         'setIcEntryTime(e.target.value)} /></Field>\n'
         '                {!isICV2 && (\n'
         '                  <Field label="Exit (EOD) time"><input type="text" style={inputStyle} value={icExitTime} onChange={(e) => setIcExitTime(e.target.value)} /></Field>\n'
         '                )}\n'
         '                <Field label="Wings when no strike ≤ cap">\n'
         '                  <select style={inputStyle} value={icWingMode} onChange={(e) => setIcWingMode(e.target.value)}\n',
         '            <div style={{ gridColumn: "1 / -1", marginTop: 8 }} data-ic-form={strategyId} inert={ic4Wait ? "" : undefined}>\n'
          '              {ic4Says && (   /* ── IC4_FORM_SETTINGS_20270101 ── */\n'
          '                <Notice tone={ic4Says.tone} title={ic4Says.title} text={ic4Says.text} action={ic4Says.action} style={{ marginBottom: spacing.md }}\n'
          '                  onAction={() => (ic4Says.changed ? setIc4Form(ic4Base.form) : readIc4Settings())} />\n'
          '              )}\n'
          '              <div style={{ display: "flex", flexWrap: "wrap", gap: spacing.md, marginBottom: spacing.md }}>\n'
          '                <Field label="Entry time (fills at prev-candle close)"><input type="text" style={inputStyle} value={icEntryTime} onChange={(e) => setIc("entryTime", '
          'e.target.value)} /></Field>\n'
          '                {!isICV2 && (\n'
          '                  <Field label="Exit (EOD) time"><input type="text" style={inputStyle} value={icExitTime} onChange={(e) => setIc("exitTime", e.target.value)} '
          '/></Field>\n'
          '                )}\n'
          '                <Field label="Wings when no strike ≤ cap">\n'
          '                  <select style={inputStyle} value={icWingMode} onChange={(e) => setIc("wingMode", e.target.value)}\n'),
        ('                <Field label="Min entry IV (decimal, 0 = off)"><input type="number" step="0.01" min="0" max="3" style={inputStyle} value={icMinEntryIv} onChange={(e) '
         '=> setIcMinEntryIv(Number(e.target.value))}\n',
         '                <Field label="Min entry IV (decimal, 0 = off)"><input type="number" step="0.01" min="0" max="3" style={inputStyle} value={icMinEntryIv} onChange={(e) '
          '=> setIc("minEntryIv", Number(e.target.value))}\n'),
        ('                  <Field label="Parallel workers (1 = off)"><input type="number" step="1" min="1" max="8" style={inputStyle} value={icWorkers} onChange={(e) => '
         'setIcWorkers(Number(e.target.value))}\n'
         '                    title="Shards the date range across N processes. Days are independent in EOD mode, so results are IDENTICAL to serial (verified by fingerprint). '
         'Each worker pays a few seconds of startup, so this only pays on long ranges (months+). IC_V2 is always serial — a carried position crosses chunk boundaries. Requires '
         'the app rebuilt with the freeze_support guard in main.py; a spawn failure aborts loudly rather than falling back." /></Field>\n'
         '                )}\n'
         '                {icWingMode === "synthetic" && (\n'
         '                  <Field label="Skew mult"><input type="number" step="0.05" style={inputStyle} value={icSkewMult} onChange={(e) => '
         'setIcSkewMult(Number(e.target.value))} title="Flat vol underprices far wings; 1.25 ≈ conservative wing cost" /></Field>\n',
         '                  <Field label="Parallel workers (1 = off)"><input type="number" step="1" min="1" max="8" style={inputStyle} value={icWorkers} onChange={(e) => '
          'setIc("workers", Number(e.target.value))}\n'
          '                    title="Shards the date range across N processes. Days are independent in EOD mode, so results are IDENTICAL to serial (verified by fingerprint). '
          'Each worker pays a few seconds of startup, so this only pays on long ranges (months+). IC_V2 is always serial — a carried position crosses chunk boundaries. Requires '
          'the app rebuilt with the freeze_support guard in main.py; a spawn failure aborts loudly rather than falling back." /></Field>\n'
          '                )}\n'
          '                {icWingMode === "synthetic" && (\n'
          '                  <Field label="Skew mult"><input type="number" step="0.05" style={inputStyle} value={icSkewMult} onChange={(e) => setIc("skewMult", '
          'Number(e.target.value))} title="Flat vol underprices far wings; 1.25 ≈ conservative wing cost" /></Field>\n'),
        ('                <input type="checkbox" checked={!!icShortTpSkipExp} onChange={(e) => setIcShortTpSkipExp(e.target.checked)} />\n',
         '                <input type="checkbox" checked={!!icShortTpSkipExp} onChange={(e) => setIc("shortTpSkipExp", e.target.checked)} />\n'),
        ('                    <Field label="Next-day exit (candle OPEN)"><input type="text" style={{ ...inputStyle, width: 90 }} value={icNextOpenTime} onChange={(e) => '
         'setIcNextOpenTime(e.target.value)} title="Carried legs close at the OPEN of this candle on the next session with data" /></Field>\n'
         '                    <Field label="Expiry-day square-off"><input type="text" style={{ ...inputStyle, width: 90 }} value={icExpiryExitTime} onChange={(e) => '
         'setIcExpiryExitTime(e.target.value)} title="The contract\'s OWN expiry day closes here instead of carrying" disabled={icExpiryContract === "next"} /></Field>\n'
         '                    {/* ── IC2_EXPIRY_NEXT_20261103 ── */}\n'
         '                    <Field label="On expiry day, trade">\n'
         '                      <select style={{ ...inputStyle, width: 290 }} value={icExpiryContract} onChange={(e) => setIcExpiryContract(e.target.value)}\n',
         '                    <Field label="Next-day exit (candle OPEN)"><input type="text" style={{ ...inputStyle, width: 90 }} value={icNextOpenTime} onChange={(e) => '
          'setIc("nextOpenTime", e.target.value)} title="Carried legs close at the OPEN of this candle on the next session with data" /></Field>\n'
          '                    <Field label="Expiry-day square-off"><input type="text" style={{ ...inputStyle, width: 90 }} value={icExpiryExitTime} onChange={(e) => '
          'setIc("expiryExitTime", e.target.value)} title="The contract\'s OWN expiry day closes here instead of carrying" disabled={icExpiryContract === "next"} /></Field>\n'
          '                    {/* ── IC2_EXPIRY_NEXT_20261103 ── */}\n'
          '                    <Field label="On expiry day, trade">\n'
          '                      <select style={{ ...inputStyle, width: 290 }} value={icExpiryContract} onChange={(e) => setIc("expiryContract", e.target.value)}\n'),
        ('                    <input type="checkbox" checked={!!icHedgeFlat} onChange={(e) => setIcHedgeFlat(e.target.checked)} />\n',
         '                    <input type="checkbox" checked={!!icHedgeFlat} onChange={(e) => setIc("hedgeFlat", e.target.checked)} />\n'),
        ('                      <select style={{ ...inputStyle, width: 130 }} value={icAdjustOn ? "ON" : "OFF"} onChange={(e) => setIcAdjustOn(e.target.value === "ON")}>\n'
         '                        <option value="ON">On</option><option value="OFF">Off</option>\n'
         '                      </select>\n'
         '                    </Field>\n'
         '                    <Field label="Delay after SL (s)"><input type="number" step="60" style={{ ...inputStyle, width: 90 }} value={icAdjustDelay} disabled={!icAdjustOn} '
         'onChange={(e) => setIcAdjustDelay(Number(e.target.value))} title="60 = the next 1m candle (Quantman ReExecute delay)" /></Field>\n'
         '                    {/* ── IC_ADJ_FILL_OPEN_20261101 ── */}\n'
         '                    <Field label="ADJ buy price">\n'
         '                      <select style={{ ...inputStyle, width: 250 }} value={icAdjFill} disabled={!icAdjustOn}\n'
         '                        onChange={(e) => setIcAdjFill(e.target.value === "close" ? "close" : "open")}\n',
         '                      <select style={{ ...inputStyle, width: 130 }} value={icAdjustOn ? "ON" : "OFF"} onChange={(e) => setIc("adjustOn", e.target.value === "ON")}>\n'
          '                        <option value="ON">On</option><option value="OFF">Off</option>\n'
          '                      </select>\n'
          '                    </Field>\n'
          '                    <Field label="Delay after SL (s)"><input type="number" step="60" style={{ ...inputStyle, width: 90 }} value={icAdjustDelay} disabled={!icAdjustOn} '
          'onChange={(e) => setIc("adjustDelay", Number(e.target.value))} title="60 = the next 1m candle (Quantman ReExecute delay)" /></Field>\n'
          '                    {/* ── IC_ADJ_FILL_OPEN_20261101 ── */}\n'
          '                    <Field label="ADJ buy price">\n'
          '                      <select style={{ ...inputStyle, width: 250 }} value={icAdjFill} disabled={!icAdjustOn}\n'
          '                        onChange={(e) => setIc("adjFill", e.target.value === "close" ? "close" : "open")}\n'),
        ('                        onChange={(e) => setIcAdjustOnly(e.target.value === "ADJ_ONLY")}\n',
         '                        onChange={(e) => setIc("adjustOnly", e.target.value === "ADJ_ONLY")}\n'),
        ('                    <Field label="No adj if NIFTY opens down (%)"><input type="number" min="0" step="0.05" style={{ ...inputStyle, width: 80 }} value={icOpenDrop} '
         'disabled={!icAdjustOn} onChange={(e) => setIcOpenDrop(Math.max(0, Number(e.target.value) || 0))} title="No adjustment buys and no second condor on a day NIFTY\'s last '
         'close before entry is more than this % below its 09:15 open. 0 = off." /></Field>\n'
         '                    <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12, color: colors.text.secondary }}>\n'
         '                      <input type="checkbox" checked={!!icSecond.enabled} disabled={!icAdjustOn} onChange={(e) => setIcSecond((p) => ({ ...p, enabled: '
         'e.target.checked }))} />\n'
         '                      Second condor\n'
         '                    </label>\n'
         '                    <Field label="after (min)"><input type="number" min="1" style={{ ...inputStyle, width: 60 }} value={icSecond.delay_min} '
         'disabled={!icSecond.enabled} onChange={(e) => setIcSecond((p) => ({ ...p, delay_min: Math.max(1, Number(e.target.value) || 30) }))} /></Field>\n'
         '                    <Field label="latest"><input type="text" style={{ ...inputStyle, width: 64 }} value={icSecond.cutoff} disabled={!icSecond.enabled} onChange={(e) '
         '=> setIcSecond((p) => ({ ...p, cutoff: e.target.value }))} /></Field>\n'
         '                  </div>\n'
         '                  <div style={{ display: "flex", gap: spacing.md, flexWrap: "wrap", alignItems: "flex-end", marginBottom: 8 }}>\n'
         '                    <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12, color: colors.text.secondary }}>\n'
         '                      <input type="checkbox" checked={!!icRsi.enabled} onChange={(e) => setIcRsi((p) => ({ ...p, enabled: e.target.checked }))} />\n'
         '                      RSI hold\n'
         '                    </label>\n'
         '                    <Field label="RSI level"><input type="number" min="50" max="95" style={{ ...inputStyle, width: 60 }} value={icRsi.rsi_level} '
         'disabled={!icRsi.enabled} onChange={(e) => setIcRsi((p) => ({ ...p, rsi_level: Math.min(95, Math.max(50, Number(e.target.value) || 70)) }))} /></Field>\n'
         '                    <Field label="backstop %"><input type="number" min="1" style={{ ...inputStyle, width: 60 }} value={icRsi.backstop_pct} disabled={!icRsi.enabled} '
         'onChange={(e) => setIcRsi((p) => ({ ...p, backstop_pct: Math.max(1, Number(e.target.value) || 55) }))} /></Field>\n'
         '                    <Field label="from"><input type="text" style={{ ...inputStyle, width: 64 }} value={icRsi.from_time} disabled={!icRsi.enabled} onChange={(e) => '
         'setIcRsi((p) => ({ ...p, from_time: e.target.value }))} /></Field>\n'
         '                    <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12, color: colors.text.secondary }}>\n'
         '                      <input type="checkbox" checked={icRsi.restore !== false} disabled={!icRsi.enabled} onChange={(e) => setIcRsi((p) => ({ ...p, restore: '
         'e.target.checked }))} />\n'
         '                      restore stop\n'
         '                    </label>\n'
         '                    <button type="button" style={{ ...inputStyle, width: "auto", cursor: "pointer" }}\n'
         '                      title="Icefield Edition 2: adjustment buys capped at ₹120 (call) / ₹88 (put) on a trailing target (arm +75%, trail 25%, TP off), opening drop '
         '0.2%, second condor 30 min / 14:30, RSI hold 70 / 55% / 09:30 / restore"\n'
         '                      onClick={() => { setIcAdjustOn(true); Object.entries(IC4_ADJ_ED2).forEach(([lid, v]) => Object.entries(v).forEach(([k, x]) => setIcAdj(lid, k, '
         'x))); setIcOpenDrop(0.2);   /* ── IC4_ED2_20261213 ── */ setIcSecond(IC4_SECOND_DEFAULT); setIcRsi(IC4_RSI_DEFAULT); }}>\n'
         '                      Icefield Edition 2 values\n'
         '                    </button>\n',
         '                    <Field label="No adj if NIFTY opens down (%)"><input type="number" min="0" step="0.05" style={{ ...inputStyle, width: 80 }} value={icOpenDrop} '
          'disabled={!icAdjustOn} onChange={(e) => setIc("openDrop", Math.max(0, Number(e.target.value) || 0))} title="No adjustment buys and no second condor on a day NIFTY\'s '
          'last close before entry is more than this % below its 09:15 open. 0 = off." /></Field>\n'
          '                    <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12, color: colors.text.secondary }}>\n'
          '                      <input type="checkbox" checked={!!icSecond.enabled} disabled={!icAdjustOn} onChange={(e) => setIc("second", (p) => ({ ...p, enabled: '
          'e.target.checked }))} />\n'
          '                      Second condor\n'
          '                    </label>\n'
          '                    <Field label="after (min)"><input type="number" min="1" style={{ ...inputStyle, width: 60 }} value={icSecond.delay_min} '
          'disabled={!icSecond.enabled} onChange={(e) => setIc("second", (p) => ({ ...p, delay_min: Math.max(1, Number(e.target.value) || 30) }))} /></Field>\n'
          '                    <Field label="latest"><input type="text" style={{ ...inputStyle, width: 64 }} value={icSecond.cutoff} disabled={!icSecond.enabled} onChange={(e) '
          '=> setIc("second", (p) => ({ ...p, cutoff: e.target.value }))} /></Field>\n'
          '                  </div>\n'
          '                  <div style={{ display: "flex", gap: spacing.md, flexWrap: "wrap", alignItems: "flex-end", marginBottom: 8 }}>\n'
          '                    <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12, color: colors.text.secondary }}>\n'
          '                      <input type="checkbox" checked={!!icRsi.enabled} onChange={(e) => setIc("rsi", (p) => ({ ...p, enabled: e.target.checked }))} />\n'
          '                      RSI hold\n'
          '                    </label>\n'
          '                    <Field label="RSI level"><input type="number" min="50" max="95" style={{ ...inputStyle, width: 60 }} value={icRsi.rsi_level} '
          'disabled={!icRsi.enabled} onChange={(e) => setIc("rsi", (p) => ({ ...p, rsi_level: Math.min(95, Math.max(50, Number(e.target.value) || 70)) }))} /></Field>\n'
          '                    <Field label="backstop %"><input type="number" min="1" style={{ ...inputStyle, width: 60 }} value={icRsi.backstop_pct} disabled={!icRsi.enabled} '
          'onChange={(e) => setIc("rsi", (p) => ({ ...p, backstop_pct: Math.max(1, Number(e.target.value) || 55) }))} /></Field>\n'
          '                    <Field label="from"><input type="text" style={{ ...inputStyle, width: 64 }} value={icRsi.from_time} disabled={!icRsi.enabled} onChange={(e) => '
          'setIc("rsi", (p) => ({ ...p, from_time: e.target.value }))} /></Field>\n'
          '                    <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12, color: colors.text.secondary }}>\n'
          '                      <input type="checkbox" checked={icRsi.restore !== false} disabled={!icRsi.enabled} onChange={(e) => setIc("rsi", (p) => ({ ...p, restore: '
          'e.target.checked }))} />\n'
          '                      restore stop\n'
          '                    </label>\n'
          '                    <Button title="Every rule of Icefield Edition 2, the condor\'s caps and stops included: shorts ₹100 with a 42% stop, wings ₹4, adjustment buys '
          '₹120 (call) and ₹88 (put) with a 30% stop and the 75 / 25 trail, second condor to 14:30, RSI hold. Your lots stay."\n'
          '                      onClick={() => setIc4Form(ic4Edition2)}>Icefield Edition 2 values</Button>\n'),
        ('          <button style={btn("primary")} disabled={runRunning || !dateFrom || !dateTo || (strategyId === "TMA_V2" && tma2GapBad)} onClick={startRun}>\n',
         '          <button style={btn("primary")} disabled={runRunning || !dateFrom || !dateTo || ic4Wait || (strategyId === "TMA_V2" && tma2GapBad)} onClick={startRun}>\n'),
    ],
}

NEW = {                                                                      # path: (hash, may be run, packed text); the files stand in plain text in the repo
    'frontend/src/pages/backtest/icefieldForm.js': ('c9cc547f2546428c', False,
    ('c-oa&{can_5&vILF*-O2FJMk2Eq|1PD<n2usF3X-QW6A$K&^O7an0i$d$$x#C<KB&L!Y6qQ1stEN}i;@nce#$<rD>E>vnf`cRqhJvpPDW-~aI&e(3D=@%ZhBAKr~GMwgdo@BeZ!9`pt;di`F%r0BdEz5V9+>GO~-XPUlKleyJ}rD>KgD4XJd'
     '@lVGToK5u9=p+uPuqw9&P4jF)<?L4lW$TnKw6!L^E24v=Bl<D5CZRt4Ri(st(pegtiRxmL%2x%cG_LkjF;lsYDN8ja`i`u+O*EO5ELghDvvr~KE)^Lz)qC<)N|S7bue*%0mE}v<#?ELxQ<m1MphQ6syIJC7h=a`;&daeWjWO)}{`Y^s?Dc4('
     'mR(9S2$n6ws6Ic<)-=N@s?vqABIk)eb23xuo%YwPX9g@Yze{xo-a)z4X>?!~%PhC_K+}bN2l+O%b-D|p=m<ZP3<Rl8ZE-X=_K2@iHaIyr0GBwHwegBNChn4&Sd*n)oNLF-K$nut7F}BAdSO<J@j`uqj*{`cN-zl{r8*Dk)t{;JK>zoC{9a_S'
     '9#XKJ*r0nrWS6`$q+XXln~Sutld-6FoTcLeG>3=&ez)ca!;&l7h9_P=6@O&;_BbgS*D1R~JS3a1{)potJ?-sr{YO08T$yC7^2Lx|JS&G-8q(mI@ON<Z_1CpCjAFyuqd`|}T&RU6_{J^5MZ=K`?6>-EGfpxU>m2dm;wIKpwMuM6UmqRlPvQwq'
     'ZjQ^*n*n5hfNo*_d~<0Q%wF$L!~RP!nCegV16-&v{T$Oc#pIjOCu99W|JktrOe_RnDTZ`~U!CB*58B{jbbijiUytyAzsLXZ-!X&;&Idu*B}Y4G(tiI4ZNH{{$~52o_)F{9<1VW>T_s6Hcif=+{t>!s<`~vr74}0~n%9lr=tOOX^t{)t2oj8^'
     'Dk&<OAtLI$KjcwIm>u+R_4%NldHFJ=ZI@;`zSD0LW&Itvl>_rlo-N@Q5yUGr0|Fno<7_eWF<zL|IoD)mv+0yIems2I3;6K7FpuoR>^RZ)8jkk@``AYqTby@2gR^n`k8NdF9EME*-7MGc44e%<foCP6Qk(&3fL}nQdx4pPNoRl)!DGU8`G)RI'
     'VXQdlT5TvXOq#<X3+f1xt~R9HI;2`z{gp$hP{6p{R{1<bDCYt|U58^Qfs8;{W(TMAqrtNfT=K*_7g@z7#Ua*AAWt#Z>vwSdp%9AM-kJm|3HU|^4U>-8?a%HdK8qQG<8pa1H_OqdWo2#W?yoaYDpp@GS>-vx1rEQhKr&q|7)0)2GKU-Y^y<|s'
     '@iY4MS8}6OieNM;M5v~MfWHsluNJpDk4*8_q{ixw8+Y!*kWMM4A=MKlY%!4Wm23_0Zr!~fZa?aYjo7>_n$bnaPia47%4ngMozB%9++NEzMgVs#*b)PuMpyIe6HMpYuJV+am?0ZED0ZBu!cqVR@#Q5S?$F$3S)x_SM4iv-K$PUfJUqPTL+*Jo'
     '#`W897Y5-k;-zuznCv5P9L`%<1=_B3apF#0&vfd16v<tjSNYrv$_|fntzr%xB&A#k;0357Y=&*fpoy92bfUv1d`?%X<S{an<F`<B$w+51y$c(vWH5v_J<divbc!#H^-vPB9ly<UwSfo7Z$9c&cCZ6rAm7l;)pZy_eQ~Gb^3$i&$T(f&P<)0b'
     'rNI*V@=LKy619?*Kp!2}dVioOirAYviSwhKjL8Q#CQv*KW$TILC?YdO@?_bHY@s`yMEE*P;JTg@A+EFny*&~r|JyCPG^&-^a7<x;)NLj()|U(g;rPT+R4wnOH74enF@r*5Lz8Mh=gAc^H`bVJUeuzLTvRZWHd9TOvVkKv;VKr07nKCzP8wn>'
     'Ht1baDC!+T7PeE>?iI<Vc|!v722W)w6ECQ@okr*VdKU&hzwMI^nq-6Btmk==neima3O(k)98a;z8!J-JRGl4nBo`CKxl3fcv!o2`99l8wCdMw@nb=K)K4(^RoGWKp5;F<D!8~xsfzHn}pR1&xW@JFNLYix$5yMVIH;lM9E->Jxw;F&T*n--l'
     '@c0l2#su2caf5(56@<Aag5l>@%eKz~&if3>O?UWK&g-0@_-cnc9Eyi-SVf0LX^*63(rLyur?CkSf508gVndLUncsi=ClkW`hn$|ab?C-sI)!lH;<f8L8f-wVjGM1qXCdHU$z7rZ?+1{jcXqbV;9BKr%^;t3O2H*#u=GB>SLeRz+hnV}ZuJ5n'
     '#OElhqB*K$x_R;-jC{;Y+6m}C|Dqt=MmJ@5Qr*pcDCdF2rn*XQD(9=CakA^f;<9vVz>_=db7r{YDoS#bh*Z@*wQQ9ozV(+Nus{xnNv#O%8q~69=0Jx+wh~9f&uKUK<<Z;r-LP^0rBAUw4EWYc13u|8b*aSQ62+jpQzi`>0d?8hb-S{bX<g-*'
     'uM#InOS!Ju;iikr%#Ba>lF#>B8hEDP$Zd^yXW7LeNjPW4hfgAP!?K^Efybt?HF164&_z3wp*}L#NYTvL=_w`d3-wCfR16=h#;$x{gpTLhT{V|`xW0O5Fy|o;MOf?V5^*tKU%t1+Gjoj`EPbTY&PErKdds{EAJ0;8X*3nwUQN`pCMX{ZI8{GT'
     'VeZnZB9513L5h0iEJfFe(zI2w_HgO|cXyH4jr9rN+oB>Al;|-VDK270JaBM(jA;aFMZ5jth9q?FxAf$pq_YLn1xrM-EgA=ydzt@&&VCa4&VC|Kv%RSb=%4v5io0K`ng)=TU54~SDj7rMgq@P>{+U)w4l-Vl{=z^Jp80KgYyl@_-`lCHGrmcH'
     'Vd~rr<{YWXtSp!wD7%7q32L~l82siMJ7k7O+nbXnfv@O<23Bj=cwvi_`#zy#OMtL^UXd@BwoQ&!?oQk02KR!&8~g)?RDHhgi(I@rwM+jVHcwk1TRN<8?_SIdhxa5a+#T>q9J2Fz6PBfAb`^XpKE2?6tE8XSg%T6BBC68ryj5W<PE2)tc!}p*'
     'AE|tN#g2-6GaWug*0POi+onypYa`XRk*jp}x3%r1DtoD2d$qUi+D%n<Q?=b5-N?^Qr9eL3u%&#P3c0H7ZRv>iRuQIt^`<mfvnJ1A6KSsl07tX_4&Ec9d=n#1xOA4)cCj6dq=puf;%_TJ{WpwIa?DP39Z2m<YHHzKN|YA}PE4D%F`@wZz2Qsz'
     '4pB(51a;e|xHP8VHCL(rr9qlVex2p_f$~|k+P7Q01}q1cR$Ql+yp(n7mf5(FI@I@})j6&@t$c5n&WTu_=ZUN5p)J2<?43>E3V0=o^E=!NlIQe?i!<WNx8eciZ<7IDmsh0nT3)Z7mP8gNDPNbGRLvKsijec5FvAqp3zT2<uTL#r{G4>Fl6y)W'
     '|J*hVQtKSmi2=Y59j;$Zqw-bgntik$vXbU{?U?l*4fXi9B5~;ccHdieU#&zA|DxoXdS_CzSS?&9%BiP)Mg7`TMh%BT<|CK;V&~ihx39gT^(GazV`Jjqq#BV?K2!N88ibW(LjIt&)^kaR^0MJZT$-J<dmSnAW>RNiX7Bm0%YPJECMfJ^o#in<'
     '_X2=Rv?Ko)4S8F^cfZ#Q0nX?tu0Pk&Jkm=v@+KoUQmU)vu<VCI)<7IzY0dSf=-l!XNrGr8vw#BRix1u6BWzY(4h;e1SlBwIpFA+tHsnHKd+=Xi{jT2')),
    'frontend/scripts/test_icefield_form.mjs': ('148e209124d76147', False,
    ('c-pO6-EP}RmcI8>RES`j?2#$ScKSzZccaI4rX4tTV0$`fXfz5%mL$d$$z~O$2p$8Az1!<uU~l$fUt?dVpJcytsz{NRlMZGkNNlox&N+2{zf(;2OCePfr+QzeE0JcA>|o%achD1GcK5nnaei_%d3kmHdUA7idwYKQ=bH&8zwY&Wec_&-z1%-K'
     '{K^x*{o8*Dy^!KhL3pR7(qfhsOOeg6d-C&<aLz+Hi)9iyLg}E;O3aFEDXP&gl*rbpxRF}N>0EV0kVX(iFYqSxCYKS>6X$6Zhk?in7Ap*jQi(za;X*1AYhT<#0K6w659U(DAeze*d*f8RR}uKFW4#aoiI7J77$u@4^%PReG#ZNaBG6b+lqqcw'
     ')E##7rkFWJMr_S|el6*ou@(wjl}|DW)*mfOH3qvXEaF_NE@@;E+rv&sHU9Fw686ufl#$wQA`+8j7L^H(<<j|d$H-5HnU--9d90v(qZe6v=<mhLJS()g7b*|d>CGk$#e<R5A!37YfjyJF$U>=<Gu*CU-bGq2bK21n#d3G&thGFZFj`*Y<Z&U}'
     '3yr+Z#d?`XanW9twa8&Q4VG}X_Ze)_T9^lV(Of!<6Zx0xi`(oCCfZBOBEibNFiT;Lo9h#C%=BDK-ED1k4Ml$`b>L&C=XHeR`wo7pB6RR}efH+6A^~dkG=6$R%cZayIBsji-Px4Gui%RQdzGb*SMR?UuWnASUU$ULaiPl~Il*X_kVcOy+OESE'
     '-|{58>*l<51;_LGH`&g;-xF}|C{739QAiM7$<w$P2o@^If=J>8q(4A9m6Zj#WFj#nQ(bI)GZC^QYBdn=_Q*fw2e!hOhzD_QRquBx##DD|<GovX_e(f8?9tc<L(5rELVE0fLy`ILh)9(*nE#`_R>N7Q>unqo`_N7|OkxQ7cnfBqSW67{OC2Zb'
     'X%=URT!L78r!#yf9y(Y)Ez^h;rHc{{yDnmlmsyY~yyZ!tDW;*uX_2j!ETBXh2sDPm_sXI8{eb77)EP$O5F=1ZoJum3V<Xc?0`@PjPR}N1mp?lL@r4t~l}xgn<Z`}%ATZ(lg2u>VMUjCKWUK57O3<KF8`$wf#jgl)z2Sj8ozp-R=z!vehSX|j'
     'Xqg{A9$E*h<`606q4v$U@XJ)LjaR$Qch90Mq^vC#dYOFx-873f-+$NTUm$ibKmoKCTIYjqH!tKWmTRBA2-B-pObnQCJ5F3rJb3;(PNQr++@l=s8aeK$;EWt_FIi;}JPlUyJkX>m;rw*_`ofx-UN4b8=y#HZL2`pNa7JhBiL2>*8EW4c=uLql'
     'Qs|94PqJx{+%962r#m{uDo9Gm_jYtQ=9rnq^Rfu0Z7<or3)0t?h?O6jdpi`3VYo-QcrBwipsDsN4u1T-aFMrZRI1togD5&%;Zzr~LgdN<3-94Ag<NJUxjXY%l=GX(_1TXnw-fpY-#fp)x_o_hc?*^#d1Yqgc#PcJzyWunG~6Qty)4sE$64w+'
     'wh%zAb{Rd|q=iRLV}4fZywop|deo>lhUq_O&&AFT@$l`&PL=B#dGox(8Kl!l3mw4)@^KI!H%Zm?K?NJi+QyH3MAK00`VWRl=ygz}d=3sY_=VjDd)KzOe;A7T4*&om1IlR@(1d^!S{4L2HW(@OULrLXC<O{VB#9tS=&3rO4)GQ!D#LCJZJ6>n'
     'OARj=V?*g}9RPI9Qr8<YsXzX4Nau3j3Gv(i{HJ(+A4d=PNqZmOVa<aG$z6miJ*uQ&+1l~n?HvO=NYqEAa16Wup_1<v#Cvsfb?GZz0Gh?K4Is&{q>TWkwNl12;l6SMPdq!uYIo{+Pz&-RNAejd(|z~+o>n}F-~Qu&1wBta!>S{)J0iD&Cp5@C'
     'TkX<ViogGzAb@5cb!a!tY;9lxoi#&Me;7j&9_=*19F79VnQta0jp8VV)jssR5kFnMKJ)D97uk|(egia_if@pPOHd*Xj~L!f8r420m#dMP>sZ(Z*BUwdR0-ZyIEP>Y>hebI;h#?!$d6N$6YauRNKMR+5DHk?BZAR`x5p<5^4vFhNLYf8&xQhg'
     'u@`Z+{-E6zD`Z9Rcoh`Nz3_a_X$rm#t;Y(?fs{i@<^b~626i^b{khbx!#XAKv|Z#Ra;_XEJ+kv-Z!d?}XqS%ZN98hCZnT~B-i;}%$~4RXVCE<grJj8Q^`I(JZS#G<Q71cWnE~4bIpLSvpRO)XuP$%jUZ3Bd{ppw6vlG-&(C9nDq&tIdU9+CR'
     'QCJo#Ue(DOstB8zn%pkmz|jMZE`waTN8!U^V=ah;P$t}`7<VGav#vJyYx?}2w?pj(`*tn-hgiFPa#!mg=%If6%f)RKS~*N14eJOQ!$+hoUC&o}f_=_kfg}Aq%UwdQVaC4YW*jPw-LEiI``^{uOU`-u#<i@#9D_cY$j7<Q&_TIwV&g4ATGW)E'
     'z8;by>XoDZ7zU8bxLi(_!3Qk(_Jx@ZqW2}h+eP13$pjvRsl!7vr6gpCCiEjK{1EVGHp8^jKN|FVPILQ&dbLS}YCFk80=hll(qL#h(J=>~)BASN{}u=ifzHhuN4r5?;!fsTWU1(jS3xSMOC5;c{{8>H>Gf<wiGaxRPNSm?sL8}mBcN5-?JsZ6'
     'PEDmF*0<n1V8#b8;Et%<^VigPpk>&k*lpk(TE+Eivb^Z~eX7XsQQipVgh{5T@{tY);@qcp`t0<;Xnz^xmF8V`@q{oQ)z$+fsfM}-0;d2MR`5XdU>c9GpHUvg$3@>p$(BWJnC-@c7nEc#4nDf}puLt>8zT-_AB1P3DrO>?1e?i{+Kod9XUscb'
     '>-Kt%DI9yIoXspi;OdB@D%<Kq&9E_!8i$nlZ8qTgegA-f!x3%eW`l4?J`kgEr=~!;JduGSs8}Wm@gzvRg>-(1>4K_dYZUv>k;h#}VKARmjSSlK$*K=~y>i(PD2^%_f>f>HEEI7aVKc)q{H#|QFuNO6<KKxRHW<HkIJFO|($32{ATvZUp`Z5D'
     'D;{4+%Gm_71hVYF&N;~PNsNjPWp=r*Boo2OQo_ZQ*mPN>2#Z(^ZR!(Ed^wYZ1qfPJPnI)4IjXPKJ7ofHlFY$N4Bv3cr)8e$pD06?C{STiMyMH1H^}3zsXr)6wsI?fYiZ<Ahp>y|SqwwP9Qb+}BW1aT%|FVw_M~Rlq#%2y2CYB*q51Z#rYwH2'
     'MuIVnD1+ugoNTbWfS_`jQVMUQb!6x#&smgdmv6DmF_q6=>F1?dxQ!&7`PA`vTls6ok<>t8ltAo76x;Ac?~u_J1Ia?pN+l!e(mBOZ!RBkJ5SeW%?bQ^gFiLr$WKkb6GRA+{I`AS>lv=9>$!~#X*NNg4;i!6=<oDrkfEg!rh2+wHEP#oqA3tuO'
     'a63i!4?f$rLdXE;Zqv8#KW=-NiE=H9o?CPfKBT$_OLJOkjqGtu7h=44gzQB;{a;I2Y;NE(Ap-lyByk<H*73$Z8o0=H4KOVvx0vpf+l>=*$KhG>VPf)+mDKXMw`!XbfU_dd+z^58P66CdQLJFk?+b&L&FLPWdTKbhUcJJo$u+Q*MBs+GmLLhH'
     '67jhDhz^Zhw4N7MhOwP1(#6#}tvc6JX|5rGncw=<0-vX7zO2y+Q|XL&15z^j1HOPEd?dxhl_bGXNI!}JV397kmvqT?Z+-LZ#6*qT`e`{u{HQvB8s-awoNTvX@fU5Ixz32L753wBpP=(taMLU_c^^m#9Su-s_xTdjJp?pmhL$kucO1&v+jc#o'
     'qHY$B9q)&x{key53@M7PWAT))TK{mnf4jz-s!}}fHdB+y0fBb+`(R;G%LLtbQN)p~jf_b8L}Zw_^2>CYl_~oMpU1TEZmrIzUCeGSzyh(~j%@0gy(fIHP7F|yq+0fgsA9E`$WxAKH8eS<{f+i{6ax~BO%Dz5_0@j=V82JDw0=A6Ib+6iF*O<7'
     'Ww^|G6py`HIO5@&LsgR?+&Fq=k9*V24Mg{E=O^Olqi%->4yu8Ju6P&`vKaH`%2va@3VOpW>C|p$D)J5{8zoK13utB$ZpWfzqPu5g(&+4NPxjAGUhemL=G2t8$)nMQo<%XEp96Diq(o52Pc*94cN0*ld_(@~p8IGoPZmKshxYj8B@$@$(WD0V'
     'oh``3^Jr}S<|#1`_<jRUx<PG0%*ESpF!hI(>J)GuBRob>b7CcsyA^++0fLr<QOx4)S%FE0!eDR0{d5bmechg|_Cjh6cF)B?l|f?FDWnsXH1583+lK*NuAse}EV85xTzL~!+l7qga>C$zvR+{CETQXKJJ0?Cm5*i?7+;|=pZUb(w4fGZ=7T)_'
     'VmdFemtN|AfnE%3woMN_cw`0cbsl4HCbcV~U2j{SPSrJyYvBm*b{M|g+xB8K7W{_3Kavyq0bMTHf<7lv!}8|GH)q!X8)J6z9aWRN7@CiN63>r05#3}s=9?M$t^E!l=9%OxFZ2D39Ao==k6LCP-tEpl+MIz)D_gcY10xsr7StElBb?P;Q?Nt2'
     '4$fH4b)dEg%Bl28*#M~kN*MJCyC0z!`kD;)?Tg0C5nHhJxV1>Q(+oqJ##k$xG$&xNIGF^+l7^q^nzzf_u1@3I4!N;v7AMS{`c<|+Q%09MSt7-d_=krb(LbOQyr`Y4Lw$GC=ZG199&7ZvegEKvIWyGSy+xLgoX|E|S!^AkGI!VDuBuk^%|+v7'
     'Ta=Io-B0)#Wkbh)^}Ul4nVT;F$d+55iM9E79MIisI_H$u_{z**r6cl8duxLZDAu3tTEljYVq8P2JLox$xe6?p5`+m`Y<9e|<#wYU*@U}%{5?3Lyp7pLL(ytq=bvm}J<r_P^u}$M1NkTFXjMK9N0z50sFjU<#l*qqTkVC(4#q;2O%&g3+fVCL'
     'M7b@CbfpF4qsVIfk-bcfIZ;U}q&+RTJT(&vSJ8jgh)|7F`SjL38+{+O&(?wB*$kbzxj$y7uO#u&+j4LE#QuwZb)i$GJ(rvi&&W2O?>q{NhI2e+jBk2R8Kbf%eNh!U6U$94+VkHvZ|@&4?^hMj*;ajPCspAA23cf8O7Dtl1dnoZ<8gX5NsGVT'
     'm@1HEL!RKvNJ0+(8vE{gewD5sL$v3g9l5&&qy6@D#rUjxL8t#%Mc@<;YV9jnvxBnvAwz}FHRRW1$U2}H;)Ov<4m#!kR7013775ZNxT1>*HtHf<H}LIH+yYDn^8gV{yVwPmpKH7Ay<l~jXG(W>d(&>E`Q4)OQBQ}SX$|FAZ)>Wt?I+v!lDqCw'
     'pN`$*UsC=)B5A*kJU-u&-#A;KWB;?&8oje@r%V!9X<!6slt4Tw^&c^ly?3*Qs&7elT4lOIV1R4$h0PN7Itz(WDH%Cdr`He$<bO|fpRm{y-Lbh<eDVqgJfD4@=tgDKzWkGx;}1#vl_*f^fj{IDgXj13f%btv)5_=_7Ph_{@dx7{L|>r8!QB4?'
     'n47o?')),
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
        r = subprocess.run([sys.executable, rs] + TESTS, cwd=repo, env=env, capture_output=True, text=True)
    except BaseException:   # Ctrl-C or a kill mid-test: never leave the change applied but untested
        undo(); shutil.rmtree(home, ignore_errors=True); die("interrupted during the tests - restored")
    shutil.rmtree(home, ignore_errors=True)
    print("  " + ((r.stdout.strip().splitlines() or [""])[-1] or r.stderr.strip()[-300:]))
    if r.returncode or "No such file" in r.stdout:
        print(r.stdout[-3000:]); undo(); die("suites failed - restored")
print('ok IC4_FORM_SETTINGS_20270101 applied: Icefield in Backtest starts from your Settings. The installed app shows it after the next build.')
