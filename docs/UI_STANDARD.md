# The UI standard (mandatory)

<!-- fence: UI_STANDARD_20261225 (TD-366) -->

Anbu made this a mandate on 25 Dec 2026, after the UI review (TD-355 to TD-360, v12.0.123).
Every new or changed screen follows it: the app (Mac, Windows, VPS, phone, car), the Fleet Monitor
website and the iPhone widget. That includes every new strategy. When a rule does not fit, ask Anbu
first, then change this page in the same commit.

## 1. Use the shared parts, do not draw your own

| For | Use |
|---|---|
| Money, prices, percent | `fmtMoney`, `fmtMoneyShort`, `fmtPrice`, `fmtPct`, `<Money>` (`frontend/src/components/kit/format.js`, `ui.jsx`) |
| Days and times | `fmtTime`, `fmtDay`, `fmtWhen`, `fmtStamp`, `fmtUntil` (same file) |
| Buttons, message lines, LIVE / PAPER, choices, cards, empty pages, progress bars | `Button`, `Notice`, `ModeTag`, `Segmented`, `Card`, `Empty`, `ProgressBar`, `MiniBar` (`kit/ui.jsx`) |
| A question before something happens | `useAsk` (`kit/ui.jsx`), never the browser's own box: the Mac app does not show it |
| Colours | `colors` and `alpha(colour, percent)` from `frontend/src/tokens.js`; one colour per strategy from `stratColor` |
| Names | `stratName` (`strategies/displayNames.js`) |
| Fleet Monitor website | `money()`, `money_of()` and the CSS classes in `monitor_server/pages.py` |

## 2. How it reads

- Plain words, short sentences. No code, table or internal id on the screen.
- When something is off, say it in one line with the one button that ends it. Never a silent failure.
- Loading, empty and "cannot be read" are three different texts. A figure that is not known is `—`, never ₹0.
- An old figure is grey and says from when it is.
- A button says what it does ("Close this trade"). One that can cost money asks first and names what it will do.
- Money: `+₹1,307`, `−₹650`. Time: `09:18`, India time. Day: `Mon 16 Nov`.
- Trades are counted whole, not leg by leg.

## 3. How it looks

- Green and red are for money only (red also for a button that closes or stops something). Amber means "needs you".
- LIVE is a solid light chip, PAPER a quiet outline.
- It works in every theme. No fixed colours.
- Smallest letters: 11 px.
- It fits 1100 x 720, 1440 and 1920 wide, and the phone at 375 to 430. Buttons on the phone are at least 44 px high.

## 4. What stays as Anbu decided

- Trades shows PAPER trades only, Analytics LIVE trades only. Two pages, one look.
- Backtest is not shown on the phone.
- A standard licence sees code names only, and no rule, stop, target or reason of a strategy: not on the page and not
  in the app's answer behind it (`backend/app/api/standard_view.py`).
- One panel for every strategy, with the trade progress bar.
- "This week" runs from Wednesday to Tuesday, the weekly expiry; "this month" starts on the 1st. The same everywhere (28 Dec 2026).
- One name beside every trade, figure, position and alert: the code name, and for an admin the id behind it ("Icefield IC V4",
  `tradeName` in `strategies/displayNames.js`). Settings, Connections and Setup keep the real names.
- The bottom line says LIVE, at which broker, and on which computer: two Scalps open side by side must never look the same.
- No change that serves only screen readers. Ask before adding hover effects.

## 5. A new strategy

It gets all of these in the change that adds it to `frontend/src/strategies/registry.js`:

1. names in `strategies/displayNames.js`, `backend/app/config/strategy_display.py` and `monitor_server/strategies.py`;
2. a colour of its own in `STRATEGY_COLOR` (`strategies/displayNames.js`);
3. its adapter in `components/panel/models.js`, so the one panel draws it with the progress bar. No panel file of its own;
4. its state route under `@for_licence` (`standard_view.py`);
5. its rows in the panel tests (`frontend/scripts/test_panel_models.mjs`, `panel_answers.mjs`), as admin and as standard user.

## 6. What checks it

The commit hook `ui-standard` (`scripts/hooks/check_ui_standard.py`) **refuses the commit** when a new line has a fixed
colour, money or a date written by hand, letters under 11 px or a browser question box, and when a strategy lacks 1 to 4 of
section 5. Lines that were there before are not counted; they are put right when their page is next worked on.
`python3 scripts/hooks/check_ui_standard.py --all` counts them.

A line that needs an exception says why at its end: `// ui-ok: <the reason>` (Python: `# ui-ok: <the reason>`).

The hook cannot see the rest (words, layout, the three texts of section 2). For those, look at the page in a browser at
1440, 1100 and 390 px, as admin and as standard user, before it is called done.
