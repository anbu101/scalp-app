# UI checks (tracker T5)

Headless Chrome on the BUILT frontend, against the real backend routes for the
alert bell (in-app event feed) and the Dashboard live chart (replay rule).
Nothing touches the live app: a throw-away HOME, its own port 47321 (close the
app first), no broker.

    cd frontend && CI=false npm run build          # or use the build from build-scalp.sh
    pip3 install playwright fastapi uvicorn        # once; no browser download needed
    PYTHONPATH=../backend python3 uitest/test_ui_fleet.py

Uses Google Chrome from its usual place (set CHROME=/path to override).
`UITEST_OLD_OPEN_RULE=1` runs it against the pre-11-Nov open-position rule:
check C2 must then fail (proves the check can see the 11 Nov symptom).

## The redesigned Dashboard (DASH_CALM_20261117)

    PYTHONPATH=../backend python3 uitest/test_ui_calm.py        # 23 checks, layout "modern"
    PYTHONPATH=../backend python3 uitest/shot_calm.py /tmp/calm # screenshots of 5 scenes

Scenes come from `calm_fixture.py` (Live + Paper day, Paper-only day, before the open).
The suites written for the previous page (`test_ui_dash_system.py`, `test_ui_live_chart.py`,
`test_ui_phone_meter.py`, `shot_dashboard.py`) now set the layout to "classic", which is
that page.

## NIFTY / BANKNIFTY behind the MTM chart (INDEX_PATH_20261117)

    PYTHONPATH=../backend python3 uitest/test_ui_index.py       # 11 checks, layout "modern"

## Debug tools on Settings, admin only (DASH_TIDY_20261126)

    PYTHONPATH=../backend python3 uitest/test_ui_debug_menu.py  # 6 checks: no pill on any Dashboard layout; admin Settings has it; user Settings does not

## The question before LIVE or more lots (LIVE_CONFIRM_20261224)

    PYTHONPATH=../backend python3 uitest/test_ui_live_confirm.py [--shots FOLDER]   # 16 checks; its own port, so it may run while Scalp is open

It saves through the real settings routes (config_routes, setup_routes) into a throw-away HOME. A page that gains a way to
save a mode or lots calls `useLiveConfirm()` (src/components/LiveConfirm.jsx) before its save; `scripts/test_live_confirm.mjs`
(TC-LCONF-0016) fails when a file saves them without it.

## Car display, about 280 x 240 points (CAR_SCREEN_20261223)

    PYTHONPATH=../backend python3 uitest/test_ui_car.py         # 35 checks; its own port, so it may run while Scalp is open

## The Backup card on Connections (BACKUPS_20261224)

    PYTHONPATH=../backend python3 uitest/test_ui_backup.py      # 10 checks, real backup routes on made-up trades; its own port, so it may run while Scalp is open

## Settings that could not be loaded (AUDIT_FIXES_20261224)

    PYTHONPATH=../backend python3 uitest/test_ui_settings_load.py  # 16 checks; its own port, so it may run while Scalp is open

## The Payoff card at the end of the Dashboard (PAYOFF_20261224)

    PYTHONPATH=../backend python3 uitest/test_ui_payoff.py      # 38 checks; its own port, so it may run while Scalp is open
                                                                # --shots FOLDER saves the card's pictures

Answers come from `payoff_fixture.py`: made-up positions put through the real maths (`backend/app/risk/payoff.py`).

## The Fibonacci breakout on the Backtest page (FIB_V1_20261224)

    PYTHONPATH=../backend python3 uitest/test_ui_fib.py         # 23 checks; its own port, so it may run while Scalp is open

## Stop button and account loss limit (ACCOUNT_GUARD_20261224)

    PYTHONPATH=../backend python3 uitest/test_ui_stop_trading.py  # 125 checks: three layouts, two themes, 1440 and 390 px; its own port, so it may run while Scalp is open
