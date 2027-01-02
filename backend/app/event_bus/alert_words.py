"""
THE WORDS OF THE BELL — app/event_bus/alert_words.py
── UI_SAY_IT_20261225 ── (TD-356)

The strategies raise their alerts as before, with their own raw text (inapp_events.record_alert): that text goes to the
log, to Telegram and to the Fleet Monitor unchanged. What the app's own bell and pop-ups say is made here, in one place and
only when a page asks, by the licence of this app:

  admin      a plain sentence, and the raw text as a small second line
  standard   a plain sentence, with the strategy's code name. No strategy id, no reason code, no order number, no raw text
             and no rule of a strategy (its stop, target, protection leg, times) is in the answer at all.

One alert -> its kind: by its code where the code has one meaning (CODES), else by its text (TEXTS, the first match counts),
else by its code again (MIXED). The words of a kind stand in KINDS. An alert nobody wrote words for says "something needs a
look"; test_alert_words.py reads every alert in the source and fails when one is like that.
"""

import re
import sys
import time
from functools import lru_cache
from typing import Dict, List, Optional

from app.config.strategy_display import STRATEGY_DISPLAY

CARD, LOGIN, CONN, SET = "strategy", "login", "connections", "settings"
_DO = {LOGIN: "Log in to Zerodha", CONN: "Open Connections", SET: "Open Settings"}

KINDS: Dict[str, tuple] = {}


def _k(kind: str, severity: Optional[str], title: str, text: str, action: Optional[str] = CARD, std: tuple = ()) -> None:
    """severity None = as raised. std = (title, text) for a standard licence where the words above name a rule; None = the same."""
    s_title, s_text = std or (None, None)
    KINDS[kind] = (severity, title, text, action, s_title or title, s_text or text)


# {N} the strategy · {sym} the contract or "a position" · {for_sym} " for <contract>" or nothing · {in_sym} the same with "in"
# {raw} the alert's own text, tidied up · {margin} {account} {free} {year} {sizes} {whose} taken out of it

# ── a trade that did not start ──
_k("margin", None, "{N}: not enough margin", "{margin} No order was sent.")
_k("rejected", "error", "{N}: order rejected", "Zerodha did not take the order. No position was opened.")
_k("not_filled", "warning", "{N}: order not filled", "It was cancelled. No position was opened.")
# the app books no trade, but a cancelled order can have filled in part, and an order without an answer can have arrived
_k("no_trade", "warning", "{N}: order not filled", "The app has no trade from it. Look in Kite that no order or position{for_sym} is open.")
_k("extra_not", "warning", "{N}: extra order not filled", "The order was not filled as planned. The rest of the trade goes on.")
_k("gave_up", "error", "{N}: order not filled", "The app stopped waiting{for_sym}. Look in Kite that no order or position of it is left.")
_k("fill_late", "warning", "{N}: fill not confirmed yet", "{sym} may be open. The app corrects it when Zerodha answers.")
_k("no_leg", None, "{N}: trade skipped", "No protection leg was available near the wanted price, so nothing was sold.",
   std=(None, "One part of the trade was not available, so nothing was sent."))
_k("fewer", "error", "{N}: opened without all its legs", "A protection leg was not available. Look at the open position.",
   std=("{N}: look at the open position", "One part of the trade was not available."))
_k("skipped", "warning", "{N}: trade skipped", "The conditions for a trade were not met. No order was sent.")
_k("skipped_day", "warning", "{N}: no trade today", "The conditions for a trade were not met. No order was sent.")
_k("no_prices", "warning", "{N}: trade skipped", "Prices could not be read in time. No order was sent.")
_k("no_prices_day", "warning", "{N}: no trade today", "Prices could not be read in time. No order was sent.")
_k("no_link", "error", "{N}: trade skipped", "There was no connection to Zerodha, so no order was sent.", CONN)
_k("too_late", "warning", "{N}: trade skipped", "The app was not ready in time. No order was sent.")
_k("guard", None, "{N}: trade skipped", "Zerodha already has a position{in_sym}, or the app could not check it. No order was sent.")
_k("double", "warning", "{N}: trade skipped", "An earlier trade is still open in the app, so no second order was sent.")
_k("killed_wait", "info", "{N}: waits after KILL", "It does not take this trade. It starts again on its own.")
_k("killed_hold", "warning", "{N}: no new live trade after KILL", "Its settings could not be read, so it is not on Paper yet. The app sets it to Paper as soon as they can be read.")      # ── SETTINGS_KEPT_20270102 ──
_k("no_new", "warning", "{N}: trade skipped", "New trades are stopped for today.")
_k("retry", "warning", "{N}: trying again", "Prices or the connection were not ready. The app tries again.")
_k("undone", "error", "{N}: trade stopped halfway", "One order was not taken. What was already filled has been closed again. No position is open.")
_k("undone_look", "error", "{N}: trade stopped halfway", "One order was not taken. The app closes what was already filled. Look at Positions in Kite.")      # raised before these closes are confirmed
_k("undone_second", "error", "{N}: extra trade stopped halfway", "One order of an extra trade was not taken. What was filled of it has been closed again. Other open positions of today are still watched by the app.")
_k("undone_open", "error", "{N}: check your positions in Kite", "The trade stopped halfway, and a part of it may still be open. Close it in Kite.")
_k("undone_restart", "error", "{N}: restarted during the entry", "The trade was not completed. What was found open has been closed again. No new trade today.")
_k("order_restart", "error", "{N}: restarted during an order", "The order was not completed. The app closes what was filled of it. The rest of the trade goes on.")

# ── look in Kite ──
_k("untracked", "error", "{N}: check your position in Kite", "{sym} may be open and the app does not watch it. Close it in Kite if you do not want it.")
_k("untracked_more", "error", "{N}: check your positions in Kite", "Some positions may be open and the app does not watch them. Close them in Kite if you do not want them.")
_k("unsure", "error", "{N}: check your orders in Kite", "An order{for_sym} is not confirmed. Look at Orders and Positions in Kite.")
_k("mismatch", "error", "{N}: check your position in Kite", "The app cannot match its trade in {sym} with Zerodha. Compare it with Positions in Kite.")
_k("recon_stop", "error", "{N} has stopped", "Its open trade in the app is not what Zerodha shows, so it does not trade. Look at Positions in Kite.")
_k("partial", "error", "{N}: only part of the order filled", "{sym} has no stop order at Zerodha. Close it in Kite or set a stop there.",
   std=(None, "{sym} is not protected at Zerodha. Close it in Kite."))
_k("more_groups", "error", "{N}: check your positions in Kite", "The app found more than one open trade and watches one of them. Close the others in Kite, and delete their GTT orders there if they have any.")
_k("row_unsaved", "error", "{N}: check your position in Kite", "{sym} is open at Zerodha, but the app could not save it. Keep the app running today and check the position in Kite.")
_k("sell_yourself", "error", "{N}: close a position in Kite", "The app does not sell {sym} right now. Sell it in Kite, and delete its GTT order there if it has one. If Zerodha is signed out, log in.")
_k("close_yourself", "error", "{N}: close a position in Kite", "The close of {sym} is not confirmed. If it is still open in Kite and no order for it waits there, close it and then delete its GTT order if it has one.")
# ── ANGEL_ONE_TRY_20261226 ── Scenic or Scribe on Account 2
_k("angel_unsure", "error", "{N}: check your position at Angel One", "The sale of {sym} is not confirmed. The app sends no second one and counts the trade as closed. Look at Orders and Positions at Angel One. Cancel a sale that still waits, close the position there if it is still open, and delete its GTT order if it has one.")
_k("extra_pos", "error", "{N}: check your position in Kite", "There was more than one closing order for {sym}. Cancel in Kite what still waits. If Kite shows a new position in it, close that there.")
_k("old_row", None, "{N}: an old trade has no result", "The app had lost track of a trade of an earlier day. If it is still open in Kite, close it there.")
_k("eod_dead", "error", "{N}: close your positions in Kite", "They are still open and the strategy is not running. Close them now.")

# ── the stops at Zerodha ──
_k("no_stop", "error", "{N}: stop not at Zerodha", "{sym} has no stop order at Zerodha. The app closes it by its own rules while it runs, so keep it running.",
   std=("{N}: keep the app running", "{sym} is not protected at Zerodha right now. The app closes it by its own rules while it runs."))
_k("stop_back", "info", "{N}: GTT order is in place again", "The waiting order (GTT) for {sym} is at Zerodha again.")      # a stop, or only a target
_k("old_stop", "error", "{N}: delete a GTT order in Kite", "The stop or target order (GTT) for {sym} could not be removed. If Kite still shows it, delete it there, otherwise it can open a new position.",
   std=(None, "A waiting order (GTT) for {sym} could not be removed. If Kite still shows it, delete it there, otherwise it can open a new position."))
_k("two_stops", "error", "{N}: one GTT order too many", "There are two stop orders (GTT) for {sym}, and the app could not remove one. If both are active in Kite, delete the older one. If the position is gone, delete both.",
   std=(None, "There are two waiting orders (GTT) for {sym}, and the app could not remove one. If both are active in Kite, delete the older one. If the position is gone, delete both."))
_k("old_stop_gone", "warning", "{N}: old stop order removed", "It was still active after the position was closed. Look in Kite that nothing new is open.",
   std=("{N}: old GTT order removed", None))
_k("open_order", "error", "{N}: cancel an order in Kite", "An order for {sym} is still open although the position is closed. Cancel it in Kite (Orders, Open), otherwise it can open a new position.")
_k("wait_stop", "warning", "{N}: closing takes longer", "The stop order could not be removed yet. The app tries again and then closes the position.",
   std=(None, "The app tries again and then closes the position."))
_k("login_stops", "error", "{N}: log in to Zerodha now", "The app must remove last night's stop orders before the market opens. It keeps trying.", LOGIN,
   std=(None, "The app must remove waiting orders (GTT) from last night before the market opens. It keeps trying."))
_k("stop_noleft", "warning", "{N}: stop order left as it was", "The stop could not be moved. Look in Kite that the old stop order is still there.")
_k("stop_fired_open", "error", "{N}: close not confirmed", "The stop of {sym} was triggered, but the close is not confirmed. Look at Orders and Positions in Kite.",
   std=(None, "The close of {sym} is not confirmed. Look at Orders and Positions in Kite."))
_k("stop_cancel", "error", "{N}: cancel an order in Kite", "The stop of {sym} was triggered but did not fill, and its order could not be cancelled. Cancel it in Kite (Orders, Open). The app then closes the position.",
   std=(None, "An open order for {sym} could not be cancelled. Cancel it in Kite (Orders, Open). The app then closes the position."))
_k("entry_open", "error", "{N}: cancel an order in Kite", "The app wants to close {sym}, but its buy order still waits and could not be cancelled. Cancel it in Kite (Orders, Open). The app tries again.")
_k("stop_chasing", "warning", "{N}: stop is being filled", "The stop of {sym} was triggered. The app is closing it at the current price.",
   std=("{N}: closing now", "The app is closing {sym} at the current price."))

# ── closing ──
# ── ── BB3_PAPER_20261226 ── ── Beacon: a sale that was due while the app was closed; a mode it does not have yet
_k("late_exit", "warning", "{N}: late sale after the restart", "The exit of {sym} came while the app was not running. The app sells it now.")
_k("paper_only", "warning", "{N}: Paper only for now", "It does not trade live yet, so it opens nothing. Set its mode to Paper in Settings.", SET)
# ── SNX_V1_20261228 ── Sphinx: one of its trades has no prices to read; live: a part of the buy, a buy that nobody confirmed but that stands in the account
_k("one_off", "warning", "{N}: one of its trades is off today", "The option prices it needs are not complete. The other trades go on, and it comes back by itself.",
   std=("{N}: some prices are missing", "One part of the strategy waits for prices. The rest goes on."))
_k("one_short", "warning", "{N}: range break with less data", "{raw}", std=("{N}: some history is missing", "One part of the strategy has less data than usual. The rest goes on."))   # ── THIN_HISTORY_20261229 ──
# ── EMBER_F_20270101 ── Ember: which index it trades today, what it waits for, a day it gives up in the middle
_k("other_index", "warning", "{N}: trades NIFTY today", "Sensex's weekly contract ends today, but the app cannot read Sensex, so it takes NIFTY instead.",
   std=(None, "The app cannot read Sensex today."))
_k("no_history", "error", "{N}: no new trades yet", "Option prices of its last days are missing on this computer. It starts by itself when they are there.")
_k("lot_size", "warning", "{N}: units per lot do not fit", "{raw}", SET, std=("{N}: lot size corrected", "The app uses the contract's own lot size today."))
_k("list_wait", "error", "{N}: no new trades yet", "Its options are missing in today's contract list. It starts by itself when they are there.")
_k("some_wait", "error", "{N}: some of its trades wait", "The option prices of NIFTY have stopped. Pause and Trend wait for them, the others go on.",
   std=("{N}: some prices are missing", "One part of the strategy waits for prices. The rest goes on."))
_k("day_over", "error", "{N}: no more new trades today", "The prices it needs have stopped. An open trade is still sold by its rules.",
   std=(None, "Its prices have stopped. An open trade is still closed by the app."))
_k("part_bought", "warning", "{N}: only part of the order filled", "The rest was cancelled. The app goes on with the part of {sym} that it has.")
# ── SNX_LIVE_SAFE_20261228 ── (DEF-343) WAS "taken_over", which ended Sphinx's live day: now the order is followed until it is settled
_k("buy_open", "error", "{N}: a buy is not confirmed yet", "Zerodha has not said how the order{for_sym} ended. The app asks again until it knows, sells what was bought when its time comes, and buys nothing else before that.")
# ── ADJ_PART_FILL_20270102 ── (DEF-446) Icarus, Icefield: the extra buy after a stop
_k("adj_part", "warning", "{N}: smaller extra buy", "Only part of the order{for_sym} was filled, the rest is over. The app watches what was bought and sells it by its rules.")
_k("adj_open", "error", "{N}: a buy is not confirmed yet", "Zerodha has not said how the order{for_sym} ended. The app asks again until it knows, and takes care of what was bought. Look at Orders in Kite.",
   std=(None, "Zerodha has not said how the order{for_sym} ended. The app asks again until it knows, then it watches what was bought. Look at Orders in Kite."))
_k("adj_lost", "error", "{N}: check your position in Kite", "The app never learned how its order{for_sym} ended. If Kite shows more of it than the app, sell that there.")
_k("adj_hand", "warning", "{N}: you sold a part in Kite", "What you have sold of {sym} in Kite, the app does not count. Take the result of that part from Kite.")
_k("expired_kite", "error", "{N}: result only in Kite", "What the app bought of {sym} could not be sold before the option ended. The exchange settles it. Take the result from Kite.")
_k("order_known", "info", "{N}: order confirmed", "Zerodha has now said what was bought. The app goes on.")
_k("order_none", "info", "{N}: nothing was bought", "The order{for_sym} is over and bought nothing. The app goes on.")
_k("order_sold", "info", "{N}: order confirmed, sold now", "Zerodha has now said what was bought. The app sells it right away.")
_k("order_later", "warning", "{N}: an order of an earlier day was filled", "{sym} is in the account. The app watches it and sells it as soon as it may.")
_k("not_ours", "warning", "{N}: check your position in Kite", "The app's order{for_sym} bought nothing, but the account holds some of it. The app does not watch that position.")
_k("sale_out", "error", "{N}: a sale is not confirmed yet", "The app has sent the sale of {sym} and asks Zerodha what became of it. What is left it sells by itself. Do not sell it in Kite meanwhile, or it may be sold twice.")
_k("short_now", "error", "{N}: buy back in Kite", "After the app's sale the account has a minus quantity of {sym}. It was probably sold in Kite as well. Look at Positions in Kite and buy that many back.")
_k("unsold", "error", "{N}: a position is still open", "{sym} could not be sold before trading ended. The app sells it on the next trading day, right after the market opens. Look at Positions in Kite.")
_k("unsold_last", "error", "{N}: a position was not sold", "{sym} could not be sold before trading ended. It expires today: the exchange settles it, and the money comes to your account. Take the result from Kite.")
_k("sold_twice", "error", "{N}: a position was sold twice", "A sale of {sym} that Zerodha had not shown was filled after all. Look at Positions in Kite now: if it shows a minus quantity, buy that many back.")
# ── NO_ANSWER_20261228 ── (DEF-369) the broker said neither yes nor no to an order
_k("no_answer", "error", "{N}: an order is not confirmed", "There was no answer to an order{for_sym}. The app does not send it again and goes on looking for it. Look at Orders and Positions at your broker.")
_k("no_answer_exit", "error", "{N}: a close is not confirmed", "There was no answer to the closing order{for_sym}. The app goes on looking for it, and sends a new one only when it is sure that the first one did not arrive. Look at Orders at your broker before you close anything by hand.")
_k("no_answer_gtt", "error", "{N}: check a GTT order", "There was no answer to a waiting order (GTT){for_sym}. Look at your broker under GTT whether it is there. If there are two, delete one.")
_k("answer_there", "warning", "{N}: the closing order has arrived", "The app sends no second one. Look at Positions at your broker that nothing of {sym} is left.")
_k("answer_again", "warning", "{N}: closing order sent again", "The first one{for_sym} has not arrived, so the app sends a new one now.")
_k("answer_open", "error", "{N}: a position may still be open", "The closing order{for_sym} did not go through, and the app sends no new one. Look at Positions at your broker now, and close there what is open.")
_k("answer_refused", "warning", "{N}: closing order was not accepted", "The closing order{for_sym} closed nothing. The app tries again by itself.")
_k("answer_gone", "warning", "{N}: already closed at your broker", "{sym} is not open there any more. The app sends no new order. Look at Positions at your broker.")
_k("hedge_kept", "error", "{N}: one position is kept", "{sym} stays open, because nobody can say whether another order of this trade was filled. Look at Orders and Positions in Kite: buy back first what was sold, then sell this one.")
_k("hedge_waits", "error", "{N}: trade stopped halfway", "One order was not confirmed, so the app keeps one position until it is sure that this order was not filled. Look at Orders and Positions in Kite.")
_k("answer_never", "info", "{N}: an order has not arrived", "The order{for_sym} was not placed. Nothing has to be done.")
_k("late_taken", "warning", "{N}: an order arrived late", "It was cancelled before anything was filled. Nothing has to be done.")
_k("late_there", "error", "{N}: an order arrived late", "The app had given it up and does not follow it. Look at Orders and Positions at your broker now. Cancel what still waits for {sym}, and close what has filled.")
_k("closed_there", "warning", "{N}: already closed at Zerodha", "{sym} was already closed there. The app sent no second order.")
_k("part_there", "warning", "{N}: partly closed at Zerodha", "A part of {sym} was already closed there. The app closes only the rest.")
_k("fired_there", "warning", "{N}: closing at Zerodha", "The waiting order (GTT) for {sym} was triggered first, so the app sent no second order. It takes the result from Zerodha.")
_k("odd_price", "warning", "{N}: check a result in Kite", "{sym} is closed, but its price looks wrong. Compare it with Orders in Kite.")
_k("stuck", "error", "{N}: close not confirmed", "{sym} may still be open. The app tries again. Check Orders and Positions in Kite.")
# ── EXIT_AGAIN_20270102 ── (DEF-493) Icarus, Icefield: Zerodha refused the exit until the market closed
_k("open_night", "error", "{N}: a position stays open overnight", "{sym} has no stop order tonight, because Zerodha did not accept the order that closes it. The app closes it right after the market opens. Look at Positions in Kite.",
   std=(None, "Zerodha did not accept the order that closes {sym}. The app closes it right after the market opens. Look at Positions in Kite."))
# ── SAME_STRIKE_20270101 ── (DEF-437, DEF-439) Timberwolf and another strategy hold the same contract, and a part of it was closed in Kite
_k("none_left", "error", "{N}: check your position in Kite", "Kite shows nothing of {sym} any more, and the app does not know why. Send no order for it: that could open a new position. The app looks again every minute.")
_k("stop_unnamed", "error", "{N}: check your orders in Kite", "The stop of {sym} was triggered, but Kite does not show its order, so the app sent its own. Look at Orders in Kite: if it was bought back twice, sell it again once.",
   std=(None, "The app sent an order for {sym}, but an earlier one may have filled too. Look at Orders in Kite: if it was bought back twice, sell it again once."))
_k("closing_slow", "error", "{N}: closing takes longer", "Zerodha could not be read. The app tries again and then closes {sym}.")
_k("stuck_halt", "error", "{N}: close failed", "The app has stopped trying. Close {sym} in Kite, and delete its GTT order there if it has one.")
_k("over", "error", "{N}: a position may still be open", "The close of {sym} was not confirmed before trading ended, and the app sends no more orders today. Look in Kite. If it is still open on the next trading day, close it there and delete its GTT order if it has one.")
_k("close_book", "error", "{N}: result not saved", "The app could not save the result of {sym}. Look in Kite that the position is closed.")
_k("booked_wrong", "error", "{N}: a result is booked wrongly", "The app had already saved another price for this trade. Compare it with Kite.")
_k("inexact", "warning", "{N}: take the result from Kite", "The app watches {sym}, but its result in the app will not be exact. Use the one in Kite.")
_k("closed_now", "info", "{N}: now closed", "The close of {sym} is confirmed.")
_k("went_on", "info", "{N}: goes on after the restart", "The open trade is watched again.")
# the code counts the closes it started, not the ones Zerodha confirmed: these three only say that the closing has run
_k("eod", "info", "{N}: end-of-day closing", "The closing at the end of the day has run.")
_k("eod_expiry", "info", "{N}: end-of-day closing", "The closing of the positions that expire today has run.")
_k("eod_late", "warning", "{N}: end-of-day closing was late", "The closing at the end of the day did not start on its own. The app's second check has run it now. Look in Kite that the position is closed.")
_k("carry_done", "info", "{N}: last night's position is closed", "The app closed it after the market opened.")

# ── KILL ──
_k("kill_on", "warning", "{N}: KILL pressed", "All its live positions are being closed.")
_k("kill_ok", "info", "{N}: KILL complete", "The app has no open position of it any more. The mode is now Paper.")
_k("kill_closed", "info", "{N}: KILL complete", "Its positions are closed.")
_k("kill_later", "warning", "{N}: closed, Paper follows", "Its settings cannot be read now, so nothing was changed in them. It opens no new live trade, and the app sets it to Paper as soon as they can be read.")      # ── SETTINGS_KEPT_20270102 ──
_k("kill_mode", "error", "{N}: set the mode to Paper", "The app has no open position of it any more, but the mode could not be changed. Set it to Paper in Settings.", SET)
_k("kill_left", "error", "{N}: KILL not finished", "Look at Positions in Kite now. If something is still open, press KILL again.")
_k("kill_waits", "error", "{N}: KILL waits for one order", "Zerodha has not said yet how it ended. The app asks again and closes what is left by itself. Look at Orders in Kite, and close nothing by hand meanwhile. No need to press KILL again.")      # ── SNX_LIVE_SAFE_20261228 ──
_k("kill_off", "error", "{N}: KILL not finished", "The strategy is not running, so the app cannot close it. Close its positions in Kite, and delete its GTT order there if it has one: left behind, it can open a new position.")
_k("kill_look", "error", "{N}: look in Kite after KILL", "Its trades are closed, but something is left at Zerodha. Look at Orders, Positions and GTT.")
_k("kill_stop", "error", "{N}: KILL stopped", "A stop order (GTT) could not be removed. Delete it in Kite, then press KILL again.",
   std=(None, "A waiting order (GTT) could not be removed. Delete it in Kite, then press KILL again."))

# ── the day's limits ──
_k("loss_day", "warning", "{N}: daily loss limit reached", "No new trades today.", std=("{N}: done for today", "It makes no new trades today."))
_k("loss_close", "warning", "{N}: daily loss limit reached", "Its open positions are being closed. No new trades today.", std=("{N}: done for today", None))
_k("gain_day", "info", "{N}: daily profit target reached", "No new trades today.", std=("{N}: done for today", "It makes no new trades today."))
_k("gain_close", "info", "{N}: daily profit target reached", "Its open positions are being closed. No new trades today.", std=("{N}: done for today", None))

# ── settings, mode, account ──
_k("cfg", "error", "{N}: settings could not be read", "It sends no real orders until they can be read.", SET)
_k("cfg_back", "warning", "{N}: settings can be read again", "They could not be read for a time, so it may have left out a trade. It goes on at the next signal.")      # ── ONE_READ_20270101 ──
_k("cfg_day", "error", "{N}: no trade today", "Its settings could not be read or used. Check them in Settings.", SET)
_k("mode_live", "warning", "{N} is now Live", "The next trade sends a real order.")
_k("mode_now", "info", "{N}: mode changed", "It applies from the next trade.")
_k("on_now", "info", "{N}: switched on", "It is starting now and is ready in about a minute.")      # ── OFF_REST_20261228 ──
_k("on_next", "info", "{N}: switched on", "It starts on the next trading morning at 08:30.")
_k("paper_twin", "warning", "{N}: a paper trade is still open", "The app closes it as soon as it has a price. No real order is involved.")
_k("paper_twin_ok", "info", "{N}: old paper trade closed", "Paper only. No real order was sent.")
_k("account_now", "info", "{N}: account changed", "New trades go to {account}.")
_k("account_wait", "info", "{N}: account changes later", "The open position stays on its account until it closes.")
_k("naked", "warning", "{N}: no protection leg", "The protection leg is switched off in Settings.", SET,
   std=("{N}: look at its settings", "One protection is switched off."))
_k("cannot", "error", "{N} cannot trade right now", "It is set to Live, but the app cannot send its orders. Log in to Zerodha and check Connections.", CONN)
_k("no_exit", "error", "{N}: check your position in Kite", "The app cannot close its open position right now. Look in Kite that its stop order is there, and watch the position.",
   std=(None, "The app cannot close its open position right now. Watch it in Kite."))

# ── overnight, restart ──
_k("carry_note", "info", "{N}: position held overnight", "It is closed on the next trading day.", std=(None, "The position stays open tonight."))
_k("carry_old", "error", "{N}: old position will be closed", "It is still open from an earlier day. The app closes it as soon as the market is open. Check it in Kite.")
_k("carry_lost", "error", "{N}: check your position in Kite", "The app could not read last night's position. If one is open, close it in Kite.")
_k("carry_save", "error", "{N}: do not close the app tonight", "The open position could not be saved. After a restart the app would not know it.")
_k("sess_lost", "error", "{N}: check your position in Kite", "The app could not read today's open trade after the restart. If a position is open, close it in Kite.")
_k("budget", "error", "{N}: today's trades could not be read", "After the restart its earlier trades of today could not be read, so its daily limits start again.",
   std=(None, "After the restart its earlier trades of today could not be read. Look at its positions in Kite."))
_k("expired", "warning", "{N}: a position has expired", "The result was worked out from the settlement price. No order was sent.")
_k("expired_no", "error", "{N}: a position has expired", "The app has no result for it. Look in Kite.")

# ── prices, the strategy itself ──
# ── SNX_LIVE_SAFE_20261228 ──
_k("opt_silent", "error", "{N}: no option prices", "Zerodha sends no prices of the Sensex options. The range break waits for them. The other two trades are still tried.",
   std=(None, "Zerodha sends no prices of its options. The app goes on asking and still trades where it can."))
_k("feed_down", None, "{N}: no prices", "It gets no prices, so it makes no decisions. It tries again on its own.")
_k("feed_up", "info", "{N}: prices are back", "It goes on as usual.")
_k("one_feed", "warning", "{N}: one price source is silent", "The app watches the open trade with its other price source.")
_k("paper_gap", "warning", "{N}: prices are missing", "A stop or target of the paper trade in that time is not counted.",
   std=(None, "The paper trade may miss what happened in that time."))
_k("old_price", "warning", "{N}: paper trade closed at an old price", "The app corrects it when prices are back.")
_k("no_price_exit", "warning", "{N}: closed without a price", "The result of {sym} is not right. Look in Kite.")
_k("frozen", "error", "{N} has stopped for today", "It makes no new trades today. An open position is still closed by the app.")
_k("died", "error", "{N} has stopped", "It does not trade until the app is restarted. Check open positions in Kite.")
_k("gate_err", "error", "{N} cannot trade right now", "A check inside the app does not work, so no order is sent.")
_k("no_save", "error", "{N} cannot trade right now", "Trades cannot be saved on this computer, so no order was sent. Check the free space on the disk.", None)
_k("paper_unsaved", "error", "{N}: paper trade not saved", "Check the free space on the disk.", None)
_k("expiry_day", "info", "{N}: no new trades today", "Open positions are still managed.")
_k("expiry_unread", "warning", "{N}: expiry dates not readable", "It trades today as on a normal day.")
_k("expiry_differs", "warning", "{N}: expiry date differs", "The listed expiry is not the one in the calendar. The app uses the listed one.")

# ── how a strategy works: a standard licence never gets the first four (a trade has its own pop-up), and not what the last is about ──
_k("note", None, "{N}: note", "{raw}")
_k("opened", "info", "{N}: trade opened", "{raw}")
_k("leg_closed", "info", "{N}: position closed", "{raw}")
_k("day_closed", "info", "{N}: closed for the day", "{raw}")
_k("other_way", "warning", "{N}: not placed as planned", "{raw}", std=(None, "One part of the trade was not placed as planned."))

# ── not about one strategy ──
_k("signed_out", "error", "Zerodha signed out", "Live orders cannot be placed or closed until you log in.", LOGIN)
_k("signed_in", "info", "Zerodha connected again", "Live orders can be placed again.", None)
_k("login_first", None, "Zerodha is not logged in yet", "Log in before 09:15, otherwise no live trades are placed.", LOGIN)
_k("login_late", "error", "Zerodha is still not logged in", "The market opens at 09:15. Open positions cannot be closed until you log in.", LOGIN)
_k("paused", "warning", "Trading is paused", "New live trades are not placed. Turn trading on in Connections.", CONN)
_k("relay_down", "error", "Orders cannot reach Zerodha", "The static IP server did not answer twice in a row. The app keeps checking and tries to repair it if it stays silent. Check your open positions in Kite.", CONN)
_k("relay_net", "error", "Orders cannot reach Zerodha", "This computer cannot reach the static IP server. Check the Wi-Fi, VPN or antivirus, and your open positions in Kite.", CONN)
_k("relay_up", "info", "Orders reach Zerodha again", "The static IP server answers.", None)
_k("two_pcs", "error", "Scalp runs on two computers", "Both use the same Zerodha account. This one opens no new trades and still closes its own. Close the app on one of them.", None)
_k("late_gone", "warning", "An order arrived late at Zerodha", "It was cancelled. Look in Kite that nothing of {sym} is left.", None)
_k("late_open", "error", "An order arrived late at Zerodha", "It could not be cancelled and may have filled. Look at Orders, Positions and GTT for {sym} in Kite now.", None)
_k("disk", None, "The disk is nearly full", "{free} left. Free some space, otherwise trades cannot be saved.", None)
_k("disk_ok", "info", "The disk has space again", "{free} left.", None)
_k("backup", "warning", "Backup needs a look", "{raw}", CONN, std=(None, "The backup of your trade history does not work. Open Connections."))
_k("angel_list", "error", "Angel One: contract list missing", "Live orders on Angel One do not work today. Check the internet connection.", CONN)
_k("contract_list", "warning", "Today's contract list is missing", "The app trades with the last list it has and goes on trying. A strike that is new today is not in it.", CONN)   # ── CONTRACT_LIST_20261229 ──
_k("sizer", "info", "Lot sizes: a change is suggested", "{sizes}. Nothing changes until you do it in Settings.", SET)
_k("holidays", "warning", "Market holidays are missing", "The app does not know the holidays of {year}. Update the app.", None)
_k("support", "info", "Settings changed by support", "{raw}", SET, std=(None, "Support changed a setting{whose}."))
_k("paper_late", "warning", "Paper trades closed late", "Some paper trades were still open after the market closed. The app has closed them now.", None)
_k("paper_left", "error", "Paper trades still open", "Some paper trades are still open after the market closed, and the app could not close them.", None)
_k("stop_check", None, "Check a stop at Zerodha", "{raw}", None,
   std=("Check a position in Kite", "The app's own check found that {sym} is not protected at Zerodha as it should be. Look at the position and its GTT in Kite."))
_k("stop_loose", "error", "Check a stop at Zerodha", "{raw}", None,
   std=("Delete a GTT order in Kite", "A waiting order (GTT) for {sym} is still active, and there is no position for it. If it is triggered, it opens a new position."))
_k("stop_foreign", None, "A GTT without a position", "{raw}", None,
   std=(None, "A GTT that the app did not place is active for {sym}, and there is no position. If it is triggered, it opens one. The app leaves it alone."))
_k("stop_fixed", "info", "Stop at Zerodha is in order", "{raw}", None, std=("Position is in order again", "{sym} is in order again."))
_k("recon_orphan", "error", "Zerodha has a position the app does not know", "Zerodha holds {sym}, and no strategy of the app does. Look at Positions in Kite. If it is your own trade, mark it so in the app.", None)
_k("recon_ghost", "error", "Zerodha does not show a position", "The app counts {sym} as open. It may have been closed outside the app. Check Positions in Kite.", None)
_k("recon_qty", "error", "Zerodha and the app differ", "The size of {sym} is not the same. Check Positions in Kite.", None)
_k("recon_net", "error", "Two strategies hold opposite sides", "Zerodha counts {sym} together. Closing one opens a new position for the other. Close one side in Kite on purpose.", None)
_k("recon_fills", "error", "Zerodha and the app differ", "Today's orders for {sym} are not the same. Check Orders in Kite.", None)
_k("recon_price", "error", "Zerodha and the app booked different prices", "The result of {sym} in the app is not the one in Kite. Compare it with Orders in Kite.", None)
_k("recon_ok", "info", "Zerodha and the app match again", "{sym} is in order.", None)
_k("account", None, "Account loss limit", "{raw}", None, std=(None, "The account loss limit needs a look. Open the Dashboard."))
_k("account_stop", "warning", "New trades are stopped", "No new live trades today. Open trades keep their stops and exits.", None,
   std=(None, "No new live trades today. Open trades are still closed by the app."))
_k("account_go", "info", "New trades are allowed again", "Live trades are placed again.", None)
_k("close_all", None, "Close everything", "{raw}", None, std=(None, "Look at the Dashboard and at Positions in Kite."))
_k("working", None, "{N}: not checking the market", "{raw}", std=(None, "Look at its positions in Kite, then restart the app."))
_k("no_view", None, "{N}: cannot see prices", "{raw}", std=(None, "It cannot act until prices are back. Look at its positions in Kite."))
_k("close_missed", "error", "{N}: a closing did not run", "{raw}", std=(None, "A live position may still be open. Check Kite and close it there."))
_k("jobs_down", None, "The app's timed jobs have stopped", "{raw}", None, std=(None, "Restart the app."))
_k("check_down", None, "A check of the app does not work", "{raw}", None, std=(None, "Check your login and your positions in Kite."))
_k("working_ok", "info", "{N}: working again", "{raw}", std=(None, "The app checks the market for it again."))
_k("jobs_ok", "info", "The app's timed jobs run again", "{raw}", None, std=(None, "All is well again."))
_k("report", "info", "Evening report", "{raw}", None)
_k("test", None, "Test alert", "This is only a test.", None)
_k("other", None, "{N}: something needs a look", "{raw}", std=(None, "Look at your positions in Kite."))

NOT_FOR_STANDARD = {"note", "opened", "leg_closed", "day_closed", "stop_noleft", "report"}      # see above; the evening reports are the admin's
NEUTRAL = {"signed_out", "signed_in"}                       # the kinds a page needs to know: it notices these two itself as well
# their raw texts are written for the user, not for the log: a standard licence gets them too, after _for_standard()
FOR_USERS = {"account", "close_all", "backup", "working", "no_view", "close_missed", "jobs_down", "check_down", "working_ok", "jobs_ok"}

CODES: Dict[str, str] = {}
for _kind, _codes in {
    "margin": "TMA_MARGIN_BLOCK IC_MARGIN_BLOCK VET_MARGIN_SHORT TSG_MARGIN_SHORT",
    "rejected": "ORDER_REJECTED",
    "not_filled": "TMA_ENTRY_FAIL TMA2_ENTRY_FAIL", "no_trade": "ENTRY_TIMEOUT",
    "extra_not": "TMA2_KICKER_FAIL TSG_LANDING_FAIL",
    "no_leg": "TMA2_HEDGE_MISSING VET_WING_MISSING IC_WING_ABSENT",
    "skipped": "NO_CANDIDATE", "skipped_day": "IC_NO_ENTRY TSG_SKIP",
    "no_prices": "NO_QUOTE NO_ENTRY_QUOTE",      # Breaker gives up one session: the second one can still trade
    "no_prices_day": "TSG_NO_CHAIN NO_WARMUP", "other_index": "EMC_NIFTY_DAY", "no_history": "EMC_NO_HISTORY", "lot_size": "EMC_LOT_SIZE",      # ── EMBER_F_20270101 ──
    "too_late": "IC_LATE_SKIP TSG_LATE_SKIP SELECT_MISSED LATE_DECISION", "retry": "IC_ENTRY_RETRY TSG_ENTRY_RETRY OPT_FETCH",
    "guard": "OPEN_GUARD_UNKNOWN OPEN_GUARD_BLOCKED", "double": "DOUBLE_ENTRY TMA2_KICKER_BLOCK",
    "undone": "TMA_UNWOUND",
    "untracked": "TMA_UNWIND_FAIL", "untracked_more": "TSG_ORPHAN_POSITION TSG_UNKNOWN_ROWS IC_ORPHAN_LIVE",
    "unsure": "TMA_ENTRY_UNRESOLVED TMA2_ENTRY_UNRESOLVED TMA2_KICKER_UNRESOLVED TMA2_KICKER_ERR TSG_ENTRY_ORDER_UNRESOLVED "
              "TSG_ENTRY_UNKNOWN IC_EXIT_FILL_REFUSED SNX_ORDER_OPEN SNX_NOTE_BAD",
    "mismatch": "TMA_RECON_MISMATCH SNX_NOT_THERE", "sold_twice": "SNX_SOLD_TWICE", "open_order": "SNX_SECOND_SALE SNX_STOP_OPEN", "sale_out": "SNX_SALE_OUT", "on_now": "STRATEGY_ON", "on_next": "STRATEGY_ON_NEXT",      # ── SNX_LIVE_SAFE_20261228 ──
    "short_now": "SNX_SHORT",
    "partial": "PARTIAL_FILL V3_PARTIAL_FILL V5_PARTIAL_FILL",
    "more_groups": "TMA_MULTI_GROUP RESUME_DOUBLE", "row_unsaved": "LIVE_ROW_FAIL TMA2_KICKER_DB", "paper_unsaved": "PAPER_ROW_FAIL",
    "old_row": "STALE_ROW STALE_FAIL TSG_STALE_SWEEP", "eod_dead": "EOD_JOB",
    "no_stop": "GTT_FAIL IC_GTT_FAIL TMA_GTT_FAIL V3_GTT_FAIL V5_GTT_FAIL", "stop_back": "IC_GTT_RETRY_OK SNX_STOP_BACK", "old_stop_gone": "SNX_STOP_GONE", "extra_pos": "SNX_STOP_LATE",      # ── SNX_BROKER_STOP_20261229 ──
    "old_stop": "GTT_CANCEL_FAIL", "wait_stop": "TMA_GTT_STUCK", "login_stops": "IC_PREMARKET_GTT",
    "closed_there": "TMA_BUYBACK_SKIPPED IC_FLATTEN_SKIPPED BROKER_FLAT",
    "fired_there": "TMA_GTT_ALREADY_FIRED IC_GTT_ALREADY_FIRED",
    "stuck": "VET_EXIT_STUCK TSG_EXIT_STUCK IC_MORNING_STUCK SNX_EXIT_STUCK",   # ── SNX_V1_20261228 ── SNX_EXIT_STUCK
    "closing_slow": "GTT_STATUS_UNREADABLE BROKER_UNREADABLE", "close_book": "CLOSE_ROW_FAIL",
    "closed_now": "VET_EXIT_RECOVERED TSG_EXIT_RECOVERED", "went_on": "IC_SESSION_RESTORED",
    "kill_stop": "IC_KILL_ABORT",
    "loss_day": "MAX_LOSS TSG_MAX_LOSS", "loss_close": "MAX_LOSS_SQUAREOFF V5_MAX_LOSS",
    "gain_day": "MAX_PROFIT", "gain_close": "MAX_PROFIT_SQUAREOFF V5_MAX_PROFIT",
    "cfg": "MODE_DEGRADED TSG_MODE_DEGRADED", "cfg_day": "CFG_MISSING CFG_REFUSED", "cfg_back": "SETTINGS_BACK",
    "account_now": "ACCOUNT_SWITCHED", "account_wait": "ACCOUNT_SWITCH_PENDING", "naked": "VET_HEDGE_OFF",
    "cannot": "TSG_NO_EXECUTOR TSG_EXEC_CONTRACT",
    "carry_note": "IC_CARRY", "carry_old": "IC_CARRY_OVERDUE IC_CARRY_NOT_SQUARED_OFF IC_CARRY_RECONCILED IC_SESSION_ADOPTED",
    "carry_lost": "IC_CARRY_UNREADABLE IC_CARRY_STALE IC_CARRY_RESTORE_FAIL", "carry_save": "IC_CARRY_FAIL",
    "sess_lost": "IC_SESSION_UNREADABLE IC_SESSION_STALE IC_SESSION_RESTORE_FAIL",
    "feed_down": "WARMUP REPLAY_WAIT", "opt_silent": "SNX_NO_PRICES", "one_feed": "TMA_CANDLE_GAP", "paper_gap": "TMA_GAP_UNCHECKED",
    "old_price": "TSG_OLD_PRICE", "no_price_exit": "IC_NOPRICE_EXIT SNX_OLD_SALE",
    "frozen": "FROZEN PREFIX_FROZEN", "died": "IC_RUNTIME_DOWN", "gate_err": "SKEW_GATE_ERROR",
    "no_save": "PERSIST_DOWN PERSISTENCE_DOWN",
    "expiry_day": "DTE_SKIP EXPIRY_SKIP", "expiry_unread": "EXPIRY_CAL", "expiry_differs": "EXPIRY_MISMATCH",
    "note": "IC_ADJ_ONLY IC_ADJ_TRAIL IC_RSI_HOLD IC_MTC IC_SECOND_SCHEDULED IC_SECOND_SKIPPED IC_SECOND_OPENED IC_ADJUST "
            "IC_OPEN_DROP IC_OPEN_DROP_UNREAD IC_HEDGE_FLAT IC_ORPHAN_RECONCILE",
    "other_way": "IC_ADJ_DROPPED IC_ADJ_NO_STRIKE IC_WING_FALLBACK TMA2_HEDGE_FALLBACK TSG_LANDING_SKIP TSG_NOON_NO_SPOT",
    "relay_down": "RELAY_DOWN", "relay_net": "RELAY_NETWORK", "relay_up": "RELAY_UP",
    "disk": "DISK_LOW DISK_CRITICAL", "disk_ok": "DISK_OK", "backup": "BACKUP_PROBLEM", "angel_list": "ANGEL_SCRIP_STALE", "contract_list": "CONTRACT_LIST_OLD",
    "sizer": "LIVE_SIZER", "holidays": "MARKET_CALENDAR", "support": "SUPPORT_CHANGE", "paper_late": "STALE_EOD_SWEEP",
    "stop_check": "STOP_MISSING", "stop_loose": "GTT_LOOSE", "stop_foreign": "GTT_NOT_OURS", "stop_fixed": "STOP_FIXED",
    "close_all": "CLOSE_ALL", "one_short": "SNX_GAUGE_SHORT",
    "adj_part": "IC_ADJ_PART", "adj_open": "IC_ADJ_OPEN", "adj_lost": "IC_ADJ_UNKNOWN", "adj_hand": "IC_ADJ_BY_HAND", "expired_kite": "IC_ADJ_EXPIRED",      # ── ADJ_PART_FILL_20270102 ──
}.items():
    CODES.update(dict.fromkeys(_codes.split(), _kind))

# a code with more than one meaning: its text decides, this is what it means when no text below fits
MIXED = {
    "DEAD_ENTRY": "no_trade", "V3_DEAD_ENTRY": "no_trade", "V5_DEAD_ENTRY": "no_trade", "BUY_DEAD": "no_trade", "BUY_FAIL": "no_trade", "FILL_TIMEOUT": "gave_up", "CHAIN_FAIL": "no_prices",
    "TSG_WING_MISSING": "no_leg", "TSG_WING_FALLBACK": "fewer", "NO_NEW_TRADES": "no_new",
    "IC_UNWOUND": "undone", "TSG_ENTRY_UNWIND": "undone_look", "TSG_ENTRY_RECOVERED": "went_on",
    "TSG_HEDGE_KEPT": "hedge_waits", "IC_HEDGE_KEPT": "hedge_kept",      # ── NO_ANSWER_20261228 ──
    "TSG_PARTIAL_STUCK": "untracked", "VET_LIVE_ORDER": "unsure", "ROW_FAIL": "paper_unsaved", "RECONCILE_NEEDED": "other",
    "IC_ORPHAN_GTT": "old_stop", "TMA_ORPHAN_GTT": "old_stop", "IC_EXIT_STUCK": "stuck", "TMA_EXIT_STUCK": "stuck", "TMA2_KICKER_STUCK": "stuck", "SELL_FAIL": "untracked",
    "EOD_SQUAREOFF": "eod", "EOD_BACKSTOP": "eod_late", "EOD_WATCHDOG": "paper_late", "IC_KILL": "kill_left", "TMA_CLOSED_IN_KITE": "closed_there", "KILL_SWITCH": "kill_left",
    "LATE_EXIT": "late_exit", "WEEKEND_EXIT": "carry_done", "LIVE_REFUSED": "paper_only",
    "SNX_ORDER_SETTLED": "order_known", "SNX_UNSOLD": "unsold",      # ── SNX_LIVE_SAFE_20261228 ──
    "SNX_PART_FILL": "part_bought", "SNX_GAUGE_OFF": "one_off", "NO_EXECUTOR": "cannot",      # ── SNX_V1_20261228 ──
    "RISK_DAY_BLOCK": "loss_day", "IC_MODE_DEGRADED": "cfg", "VET_MODE": "mode_now", "EXEC_CONTRACT": "cannot",
    "TMA_NO_EXECUTOR": "cannot", "EXPIRED_SETTLE": "expired", "RESUME_FAIL": "sess_lost", "TSG_EVENT": "note",
    "STILL_WORKING": "working", "STILL_WORKING_OK": "working_ok",
    "SPOT_MISSING": "feed_down", "DAY_REFUSED": "no_prices_day", "NO_CHAIN": "no_prices",      # ── EMBER_F_20270101 ──
    "BROKER_SESSION": "other", "CRITICAL": "other", "SYSTEM_ALERT": "other",
}

_TEST = re.compile(r"^TEST[: ]|TEST CRITICAL ALERT|\(test send\)|\(simulated\)")
TEXTS = [(re.compile(_rx), _kind) for _rx, _kind in (
    (r"Parity ·|Backtest trust|Real trades against the backtest", "report"),   # ── SLIP_REPORT_20261229 ──
    (r"(day budget|losing-trade count) starts at 0", "budget"),      # ── SNX_V1_20261228 ── (DEF-342) Ember, Beacon, Sphinx: today's closed trades, not an open one
    # ── CLOSE_WORDS_20261225 (with HA_RESTART_20261225) ── (DEF-267, 295, 296, 300, 302) a LIVE trade that is being closed or watched again. First, because
    # these texts quote what the broker answered, and that can hold any word of the lines below.
    # Scenic and Scribe (scalp_common/live_exit.py)
    (r"could not be confirmed at Angel One \(", "angel_unsure"),      # ── ANGEL_ONE_TRY_20261226 ──
    (r"could not be sold yet \(", "stuck"), (r"sales in a row did not go through", "stuck_halt"), (r"neither filled nor cancelled at Kite", "unsure"),
    (r"is not closed yet: .*sends no sale until it knows", "stuck"), (r"is still not closed in the app: ", "close_yourself"),
    (r"Kite (still )?does not show its ", "mismatch"), (r"not sold yet: Kite cannot be reached", "closing_slow"), (r"STILL OPEN and Kite cannot be reached", "sell_yourself"),
    (r"is still open: (KILL is closing it|its entry order is)", "stuck"), (r"the trade book could not be written", "close_book"),
    (r"closing its open trade has stopped because of a fault", "close_yourself"),
    (r"sends no more orders for it today|the market has closed, and the exit of|Trading in it has ended for today", "over"),
    # Bobbin and Baobab (bb_options/gtt_monitor.py)
    (r"there are two stop orders \(GTT\)", "two_stops"), (r"both stop orders \(GTT\)|target order \S+ has fired too", "extra_pos"),
    (r"no stop order protects this position", "no_stop"), (r"the stop order of this trade has fired, but", "stop_fired_open"),
    (r"the app cannot tell whether the position|no longer in Kite's positions|Kite shows only \S+ of the", "mismatch"), (r"could not sell the second half", "stuck"),
    # Harbor (ha_options/ha_trade_manager.py)
    (r"Harbor did not buy\. An older", "double"), (r"but its buy order .* still working and could not be cancelled", "entry_open"),
    (r"but the app has no broker session|so it will not close it today", "sell_yourself"),
    (r"^Harbor wants .*(positions|orders) cannot be read", "closing_slow"), (r"may have sent that sell already|cannot read what became of it", "unsure"),
    (r"no sell order explains it|does not show its lots", "mismatch"), (r"^Harbor was asked to close .*tries again", "stuck"),
    (r"but its target order .* could not be cancelled|could not read the target orders", "old_stop"), (r"target order .* could not be placed", "no_stop"),
    (r"HA_V1 .* exit .*(FAILED|failed) \d+x and is (now )?HALTED", "stuck_halt"),        # it quotes the broker's last answer too
    (r"has placed it again at", "stop_back"), (r"watches its open trade in .* again after the restart", "went_on"), (r"has two open \S+ trades in the app", "more_groups"),
    (r"^Harbor's trade .*booked it at that settlement", "expired"), (r"but the contract has expired", "expired_no"),
    (r"^Harbor's buy of .* bought\. The app watches|its fill was never read", "inexact"), (r"^Harbor's buy order .* is not confirmed filled", "fill_late"),
    # Timberwolf
    (r"The app closes only the other \d+", "part_there"),
    (r"(: exit of \S+|: sale) NOT CONFIRMED —", "none_left"), (r"has fired, but Kite does not show which order it placed", "stop_unnamed"),      # ── SAME_STRIKE_20270101 ──
    (r"Kite showed too few ", "mismatch"), (r"NOT FILLED — SHORT IS STILL OPEN|, but the hedge sell of|the sell did NOT fill; the long", "stuck"),      # (they quote the broker too)
    # ── CLOSE_WORDS_20261225 END ──
    # ── SNX_V1_20261228 ── Sphinx, live
    (r"cannot be sold: the app has no order connection", "sell_yourself"), (r"units, the app \S+ It sells the ", "part_there"),
    # ── SNX_LIVE_SAFE_20261228 ── an order without a clear answer; why a buy was not sent
    (r"The app asks Zerodha again until it is settled|is not settled at Zerodha yet, so BUY", "buy_open"),
    (r"the order is settled at Zerodha, nothing was bought\. The account holds", "not_ours"), (r"the order is settled at Zerodha, nothing was bought", "order_none"),
    (r"the order is settled at Zerodha, .*from an earlier day", "order_later"), (r"the order is settled at Zerodha, .*(sells them now|are sold again)", "order_sold"),
    (r"could not be sold before trading ended\. It expires today", "unsold_last"),
    (r"KILL is not finished, so BUY", "kill_left"), (r"still works at Zerodha, so BUY", "unsure"), (r"is in no trade of the app, so BUY", "untracked"),
    (r"cannot be read.*, so BUY", "guard"),
    (r"could NOT sell it yet, the engine tries", "stuck"), (r"^Range break is off today", "one_off"),
    (r"^No option prices of NIFTY since .* wait for them", "some_wait"), (r"Ember buys nothing more today", "day_over"),      # ── EMBER_F_20270101 ──
    (r"(list of contracts|options listed): \w+ buys nothing until|waits for the list$", "list_wait"),
    # Zerodha, the computers, the account
    (r"overnight GTT", "login_stops"), (r"Kite session LOST", "signed_out"), (r"STILL NOT LOGGED IN", "login_late"), (r"[Nn]ot logged in yet", "login_first"),
    (r"Kite session ready|Kite logged in at", "signed_in"), (r"TRADING IS DISABLED", "paused"),
    (r"ANOTHER SCALP TERMINAL", "two_pcs"),
    # ── NO_ANSWER_20261228 ── (execution/no_answer.py)
    (r"had given no answer, has arrived late\. The app has cancelled it", "late_taken"), (r"the first closing order .* had given no answer, has arrived late", "extra_pos"),
    (r"had given no answer, has arrived late", "late_there"),
    (r"gave no answer to the closing order", "no_answer_exit"), (r"gave no answer to the stop or target order", "no_answer_gtt"),
    (r"gave no answer to the (waiting )?order|still not known whether the order", "no_answer"),
    (r"the closing order .* after all\. ", "answer_there"), (r"the closing order .* has not arrived at .* sends a new one now", "answer_again"),
    (r"the closing order .* has not arrived at .*: 0 of \d+ are left", "answer_gone"), (r"the closing order .* has not arrived at ", "answer_open"),
    (r"the closing order .* was not carried out at .* the app tries again", "answer_refused"), (r"the closing order .* was not carried out at ", "answer_open"),
    (r"and nothing of it was filled\. Nothing has to be done", "late_taken"), (r"sell there only what is still open|close there only what is still open", "untracked"),
    (r"the order .* has not arrived at .*Nothing has to be done", "answer_never"), (r"KEPT on purpose", "hedge_kept"),
    (r"LIVE entry failed at .* kept: nobody can say yet", "hedge_waits"),
    (r"nobody can say whether the main entry order on ", "unsure"),
    (r"nobody can say yet how the order .* ended", "adj_open"), (r"nobody could say how the order .* ended", "adj_lost"),
    (r"were already sold in Kite, not by the app\. The app does not count them", "adj_hand"), (r"learnt of it only after the option had stopped trading", "expired_kite"),      # ── ADJ_PART_FILL_20270102 ──
    (r"has refused its exit until now\. It stays open overnight", "open_night"),      # ── EXIT_AGAIN_20270102 ──
    (r"arrived at Zerodha LATE.*has been CANCELLED", "late_gone"), (r"arrived at Zerodha LATE", "late_open"),
    (r"^New LIVE trades are allowed again", "account_go"), (r"^No new LIVE trades today\.", "account_stop"),
    (r"^Close everything", "close_all"), (r"^(The )?[Aa]ccount (loss )?limit", "account"),
    # the app's own checks
    (r"timed jobs have stopped", "jobs_down"), (r"timed jobs are running again", "jobs_ok"),
    (r"^The .*close of .* (failed|did not run)", "close_missed"), (r"has failed \d+ times in a row", "check_down"),
    (r"cannot see prices since", "no_view"),
    (r"Broker check — ORPHAN", "recon_orphan"), (r"Broker check — GHOST", "recon_ghost"), (r"held on BOTH sides", "recon_net"),
    (r"Broker check — resolved", "recon_ok"), (r"Broker check — QTY", "recon_qty"), (r"Broker check — FILLS", "recon_fills"), (r"Broker check —", "recon_price"),
    (r"Stop check: fixed", "stop_fixed"), (r"Stop check:", "stop_check"),
    (r"contract list could not be downloaded", "angel_list"), (r"no market holidays for", "holidays"),
    (r"[Bb]oot sweep closed", "paper_late"), (r"EOD WATCHDOG.* [1-9]\d* could not be closed", "paper_left"), (r"EOD WATCHDOG", "paper_late"),
    (r"DB NOT UPDATED", "booked_wrong"),
    # an entry that stopped halfway, a restart in the middle of one
    (r"NOT confirmed closed — check Kite|legs still open", "undone_open"),
    (r"unwind did NOT fill|wing unwind .* NOT confirmed", "untracked"),
    (r"LIVE entry failed.*NOT CONFIRMED", "unsure"),               # ── NO_ANSWER_20261228 ──
    (r"second condor entry failed", "undone_second"), (r"LIVE entry failed at .*unwound: ", "undone_look"),      # these two before the next line
    (r"LIVE entry failed|SELL entry FAILED after|SELL leg rejected after", "undone"),
    (r"in the middle of today's entry\. All ", "went_on"), (r"in the middle of today's entry and the market is closed", "unsure"),
    (r"in the middle of today's entry.*NOT closed yet", "stuck"), (r"in the middle of today's entry", "undone_restart"),
    (r"restarted while an order was on its way", "unsure"),
    (r"restarted while (BUY|SELL) .*The leg is open and managed", "went_on"), (r"restarted while (BUY|SELL) ", "order_restart"),
    (r"does not know after the restart|orphaned LIVE row|NO owning group|UNTRACKED by the app", "untracked_more"),
    # KILL
    (r"it is not on PAPER yet", "killed_hold"), (r"KILL.* Its settings cannot be read", "kill_later"),      # ── SETTINGS_KEPT_20270102 ──
    (r"KILL: (BUY|SELL) .*refused|it was killed on that side", "killed_wait"),
    (r"KILL waits for ", "kill_waits"), (r"KILL pressed", "kill_on"), (r"KILL ABORTED|kill aborted", "kill_stop"), (r"MODE FLIP FAILED|mode flip failed", "kill_mode"),
    (r"look in Kite now", "kill_look"), (r"KILL.* is not running", "kill_off"), (r"now flat — mode|KILL.*mode → PAPER", "kill_ok"),
    (r"KILL.*(STILL OPEN|INCOMPLETE|FAILED|still not flat)", "kill_left"), (r"KILL: \d+ leg\(s\) closed", "kill_closed"),
    # an entry that was not sent, or not taken
    (r"[Mm]argin (is short|shortfall)|available margin below|blocked on margin", "margin"),
    (r"no new trades today \(|ACCOUNT_GUARD: .*refused", "no_new"),
    (r"cannot be sold — broker executor missing", "sell_yourself"), (r"resumed LIVE position", "no_exit"),
    (r"live path not armed|broker/trade session not ready|executor (is )?(missing|not available)", "cannot"),
    (r"broker not connected|not logged in", "no_link"),
    (r"config unreadable at entry time", "cfg_day"), (r"config (could not be read|unreadable)|its settings cannot be read", "cfg"), (r"its settings could not be read.* can be read again", "cfg_back"),      # ── ONE_READ_20270101 ──
    (r"weekend kicker .*sell did NOT fill", "stuck"), (r"weekend kicker .*NOT bought", "extra_not"), (r"weekend kicker .*SOLD @", "closed_now"), (r"weekend kicker .*could not be saved", "row_unsaved"),
    (r"weekend kicker .*(could not be|step ')", "unsure"), (r"open (weekend-kicker rows|groups) in", "more_groups"),
    (r"entering (\d+)/\1 legs", "other_way"), (r"entering \d+/", "fewer"), (r"no wing <= cap|no hedge <= ", "other_way"),
    (r"entry SKIPPED — no real|NO ENTRY today: hedge wing", "no_leg"), (r"max-loss guard active", "loss_day"),
    (r"skipped today: |NO ENTRY( today)?: ", "skipped_day"),
    (r"no fresh prices, so", "old_price"), (r"chain snapshot unavailable", "no_prices_day"),
    (r"OPEN_GUARD: |not opened|live entry refused", "guard"),
    (r"^SCALP entry PARTIAL_FILL", "partial"), (r"(entry|[Oo]rder) (REJECTED|rejected)(?!/)|: REJECTED — no position", "rejected"),
    (r"^SCALP entry|entry order CANCELLED \(unfilled\)|[Ee]ntry order .*(DEAD|no position opened)", "no_trade"),
    (r"fill not confirmed in", "fill_late"),
    # the stops at Zerodha
    (r"resting order .*could not be cancelled\. Cancel it", "stop_cancel"), (r"TRIGGERED but its fill cannot be confirmed", "stop_fired_open"),
    (r"triggered but (its limit )?did NOT fill|taken it over and is re-pricing", "stop_chasing"),
    (r"(is|are) GONE from Kite|NOT at the broker|GTT (FAILED|failed)|TP backstop GTT", "no_stop"),
    (r"reads as gone at the broker", "mismatch"), (r"GTT exit booked at", "odd_price"),
    (r"CANCEL IT IN KITE", "open_order"), (r"No trade resulted|now CANCELLED|all cancelled\.", "old_stop_gone"),
    (r"was closed — has TRIGGERED|fired as well|old stop order \(GTT\) have both filled", "extra_pos"), (r"Then delete its GTT|Its stop is GTT|It has no stop GTT", "close_yourself"),      # ── LATE_STOPS_20270102 ──
    (r"MTC: could not cancel", "stop_noleft"),
    (r"DELETE (THIS|THESE|THE|THEM|IT)\b|could (not|NOT) be cancelled( and|\. DELETE| \()", "old_stop"),
    # closing
    (r"HALTED", "stuck_halt"), (r"UNCONFIRMED after", "unsure"), (r"now CONFIRMED|exit COMPLETED after", "closed_now"),
    (r"already flat", "closed_there"), (r"overnight carry closed", "carry_done"), (r"expiry-day square-off", "eod_expiry"),
    (r"retries (automatically|every minute)|retrying\. Check|backing off|filled or cancelled|stay open: the app|nothing filled|backstop closed 0", "stuck"),
    (r"filled OR cancelled|NOT confirmed cancelled", "unsure"),
    (r"does not show HA_V1's|shows none of|did not show the rest|broker net qty", "mismatch"), (r"RECON MISMATCH", "recon_stop"),
    (r"STILL OPEN at the broker|CHECK KITE POSITIONS NOW", "untracked"), (r"POSITION OPEN AT BROKER", "row_unsaved"),
    # overnight, the mode, the strategy itself
    (r"CARRY ASSERT|CARRY SNAPSHOT SAVE FAILED", "carry_save"), (r"carry snapshot unreadable|refusing to restore", "carry_lost"),
    (r"carry is \d+ days old|adopted an uncommitted|CARRY NOT SQUARED OFF", "carry_old"),
    (r"expired on .*(unavailable|unreadable)", "expired_no"), (r"max-profit", "gain_day"), (r"day budget starts", "budget"),
    (r"switched to LIVE|switched \S+ → LIVE", "mode_live"), (r"effective mode is now|switched \S+ → |Settings say \S+; the open", "mode_now"),
    (r"PAPER position .*could not be closed", "paper_twin"), (r"closed the PAPER position", "paper_twin_ok"),
    (r" ENTERED \((LIVE|paper)\)", "opened"), (r"^\S+ EXIT \S+", "leg_closed"), (r"DAY CLOSED — ", "day_closed"),
    (r"signal engine FROZE", "frozen"), (r"data connection back", "feed_up"), (r"data connection is not up|no NIFTY spot candle", "feed_down"),
    (r"ATM skew gate", "gate_err"), (r"flip guard|strike setting changed|rebuilt candles say", "note"),
    (r"(loop|runtime) (DIED|died|crashed)", "died"), (r"MANUAL SQUARE-OFF|square off (manually|MANUALLY)", "eod_dead"),
)]


def is_admin() -> bool:
    """Who may see the raw texts. A licence that cannot be read counts as a standard one."""
    try:
        from app.license import license_state
        return license_state.ui_level() == "admin"
    except Exception:
        return False


# ───────────────────────────── what an alert is about ─────────────────────────────
@lru_cache(maxsize=2000)
def kind_of(code: str, text: str) -> str:
    flat = " ".join(text.split())
    if _TEST.search(flat):
        return "test"
    if code in CODES:
        return CODES[code]
    return next((kind for rx, kind in TEXTS if rx.search(flat)), MIXED.get(code, "other"))


_ID_OF = {t: sid for sid, (real, code) in STRATEGY_DISPLAY.items() for t in (sid, real, code)}
_NAME = re.compile(r"(?<![A-Za-z0-9_])(" + "|".join(re.escape(t) for t in sorted(_ID_OF, key=len, reverse=True)) + r")(?![A-Za-z0-9])")


def _strategy_in(text: str) -> str:
    """The strategy a text without one is about: the only one it names, or the one it begins with."""
    found = _NAME.findall(text)
    first = _NAME.match(text)
    if first and re.match(r", | and ", text[first.end():]):
        first = None
    return _ID_OF[found[0]] if found and (first or len({_ID_OF[f] for f in found}) == 1) else ""


def _name(sid: str, admin: bool) -> str:
    entry = STRATEGY_DISPLAY.get(sid)
    return (f"{entry[1]} {sid.replace('_', ' ')}" if admin else entry[1]) if entry else (sid if admin else "")   # ── UI_CHECK_20261228 ── as on the pages


_MONTH = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
_CONTRACT = re.compile(r"\b([A-Z][A-Z&-]+)(?:\d\d([1-9OND])(\d\d)(?=\d{5}[CP]E)|(\d\d)(" + "|".join(m.upper() for m in _MONTH)
                       + r")(?:(\d\d)(?=\d{5}[CP]E))?)(?:(\d+(?:\.\d+)?)(CE|PE)|FUT)\b")


def _contract(m) -> str:
    """NIFTY26N1724500PE -> NIFTY 24500 PE 17 Nov (weekly, monthly, as Angel One writes it; a future: NIFTY future Nov)"""
    name, letter, day, two, month, year, strike, side = m.groups()
    when = f"{int(day)} {_MONTH['123456789OND'.index(letter)]}" if letter else f"{int(two)} {month.title()}" if year else month.title()
    return f"{name} {strike} {side} {when}" if strike else f"{name} future {when}"


def _symbol(text: str, symbol: str) -> str:
    m = re.search(r"hedge sell of (\S+)", text)                 # the short is closed already, this one is not
    m = (m and _CONTRACT.match(m[1])) or _CONTRACT.search(text) or _CONTRACT.search(symbol)
    return _contract(m) if m else symbol if symbol.endswith(("CE", "PE")) else ""


def _capital(t: str) -> str:
    return t[:1].upper() + t[1:]


def _names_in(text: str, admin: bool) -> str:
    return _NAME.sub(lambda m: _name(_ID_OF[m[1]], admin), text)


def _tidy(text: str, sid: str, admin: bool, named: bool) -> str:
    """The raw text for reading: names instead of ids, contracts in words, no emoji, no error class. named = the title says
    whose alert it is, so the text does not begin with it."""
    t = re.sub(r"^[^\w₹]+", "", text).replace("Stop check: ", "", 1)
    t = re.sub(r" \(\w*(Error|Exception|Expired|Timeout)\)", "", t)
    m = _NAME.match(t)
    if named and m and _ID_OF[m[1]] == sid:
        t = re.sub(r"^:? +", "", t[m.end():])
    return _capital(_CONTRACT.sub(_contract, _names_in(t, admin)))


# what the texts for the user call a rule of the strategy, in other words
_SOFTER = [(re.compile(a), b) for a, b in (
    (r"Open trades keep their stops and exits\.", "Open trades are still closed by the app."), (r"stop-loss orders", "protecting orders"),
    (r"(The|Its|Their) stop loss(es)?", "The protection"), (r"; (its )?other exits wait for prices", ""),
    (r"does not start after 15:00", "does not start any more today"), (r"^The \d\d:\d\d ", "The "),
)]
_NEVER = re.compile(r"[A-Za-z0-9]_[A-Za-z0-9]|\d{9,}|\b(SL|TP|DTE|MTM|stops?|stop[- ]loss|targets?|wings?|hedges?|exits)\b|(Error|Exception)\b|[{}/\\]")


def _for_standard(text: str) -> str:
    """A text for the user without a rule or an internal word in it. "" when one is left: then the kind's own sentence is sent."""
    for rx, soft in _SOFTER:
        text = rx.sub(soft, text)
    return "" if _NEVER.search(text) else text


def _on_angel(sid: str) -> bool:
    """The strategy sends its orders to Angel One. Only looks at what the running app holds already."""
    held = getattr(sys.modules.get("app.execution.executor_factory"), "_strategy_executors", None) or {}
    return getattr(held.get(sid), "broker", "") == "ANGELONE"


def _found(rx: str, text: str, else_: str = "") -> str:
    m = re.search(rx, text)
    return m[1].strip() if m else else_


# ───────────────────────────── the words ─────────────────────────────
def _margin(raw: str) -> str:
    m = re.search(r"required ₹([\d,.]*\d)(?:.*?= ₹([\d,.]*\d))?.*?available ₹([\d,.]*\d)", raw)
    return f"₹{m[2] or m[1]} needed, ₹{m[3]} available." if m else "There is not enough free margin."


def _whose(raw: str, admin: bool) -> str:
    name = _name(_strategy_in(raw), admin)
    return f" of {name}" if name else " on this computer"


# what stands for {…} in KINDS: raw text, its contract, the licence -> words
_FILL = {
    "sym": lambda raw, sym, admin: sym or "a position",
    "for_sym": lambda raw, sym, admin: f" for {sym}" if sym else "",
    "in_sym": lambda raw, sym, admin: f" in {sym}" if sym else "",
    "margin": lambda raw, sym, admin: _margin(raw),
    "account": lambda raw, sym, admin: _found(r"now trades on (.+?) \(was", raw, "the other account"),
    "free": lambda raw, sym, admin: _found(r"([\d.]+ ?[KMGT]?B)\b", raw, "Little space"),
    "year": lambda raw, sym, admin: _found(r"holidays for (\d{4})", raw, "next year"),
    "sizes": lambda raw, sym, admin: _names_in(_found(r"suggests: (.+?) \(account", raw, "Open Settings"), admin),
    "whose": lambda raw, sym, admin: _whose(raw, admin),
}


def words(evt: Dict, admin: bool, sid: str = "", symbol: str = "") -> Optional[Dict]:
    """{kind, severity, title, text, action, raw}, or None when this licence does not get it at all. raw: the second line of an
    admin, empty where the text is the raw one already."""
    raw = str(evt.get("message") or "")
    kind = kind_of(str(evt.get("code") or ""), raw)
    if not admin and kind in NOT_FOR_STANDARD:
        return None
    severity, title, text, do, s_title, s_text = KINDS[kind]
    named, name, own = "{N}" in title, _name(sid, admin), ""
    if text == "{raw}":                                         # it says it itself
        own = _tidy(raw, sid, admin, named and kind not in FOR_USERS)
        if own.startswith(title + ": "):                        # "Close everything: closed …"
            own = _capital(own[len(title) + 2:])
        if not admin:
            own = _for_standard(own) if kind in FOR_USERS else ""
    if not admin:
        title, text = s_title, s_text
    if not name and title.startswith("{N}: "):
        title = _capital(title[5:])
    if own:
        text = own
    else:
        used = set(re.findall(r"{(\w+)}", text))
        sym = _symbol(raw, symbol) if used & {"sym", "for_sym", "in_sym"} else ""
        text = text.format_map({k: _FILL[k](raw, sym, admin) for k in used})
        text = re.sub(r"(^|\. )a position", r"\1A position", text)
    title = title.replace("{N}", name or "A strategy")
    if named and do != LOGIN and _on_angel(sid):
        for a, b in (("in Kite", "at Angel One"), ("Kite", "Angel One"), ("Zerodha", "Angel One")):
            title, text = title.replace(a, b), text.replace(a, b)
    raised = str(evt.get("severity") or "warning").lower()
    action = {"do": do, "label": _DO[do]} if do in _DO else None
    if do == CARD and name:
        action = {"do": CARD, "label": f"Open {name}", **({"id": sid} if admin else {"name": name})}
    return {
        "kind": kind, "severity": severity or {"critical": "error"}.get(raised, raised if raised in ("error", "info") else "warning"),
        "title": title, "text": text, "action": action, "raw": "" if own else raw,
    }


def _about(evt: Dict, near: List[Dict]) -> tuple:
    """(strategy, contract, mode) of an alert. A critical one often names no strategy (telegram_api.notify_critical); it then
    comes in the same moment as the strategy's own alert about the same thing."""
    text, code = str(evt.get("message") or ""), str(evt.get("code") or "")
    sid, symbol = str(evt.get("strategy_id") or "").strip().upper(), str(evt.get("symbol") or "")
    mode = str(evt.get("mode") or "")
    if sid or code != "CRITICAL":
        return sid or _strategy_in(text), symbol, mode
    kind = kind_of(code, text)
    sid = _strategy_in(text)
    for o in near:
        own = str(o.get("strategy_id") or "").strip().upper()
        if own and (not sid or own == sid) and abs(o["ts"] - evt["ts"]) <= 3 and kind_of(str(o.get("code") or ""), str(o.get("message") or "")) == kind:
            return own, symbol or str(o.get("symbol") or ""), str(o.get("mode") or "")
    return sid, symbol, ""                                      # "live" was only the default: nobody said it


def _alert(evt: Dict, near: List[Dict], admin: bool) -> Optional[Dict]:
    sid, symbol, mode = _about(evt, near)
    said = words(evt, admin, sid, symbol)
    if said is None:
        return None
    if "{N}" not in KINDS[said["kind"]][1]:
        mode = ""                                               # about the app or the account, not about a live or paper trade
    if admin:
        return {**evt, "mode": mode, **said}
    return {"id": evt["id"], "ts": evt["ts"], "event_type": "ALERT", "mode": mode, "severity": said["severity"], "title": said["title"],
            "text": said["text"], "message": said["text"], "action": said["action"], "kind": said["kind"] if said["kind"] in NEUTRAL else ""}


def _trade(evt: Dict, admin: bool) -> Dict:
    """An entry or an exit (a pop-up and a sound, not in the bell). A standard licence is not told by which rule a trade closed."""
    if admin:
        return evt
    out = {k: evt.get(k) for k in ("id", "ts", "symbol", "mode", "entry_price", "exit_price", "pnl")}
    return {**out, "event_type": "ENTER" if evt.get("event_type") == "ENTER" else "EXIT", "name": _name(str(evt.get("strategy_id") or "").strip().upper(), False)}


def _said(events: List[Dict], admin: bool) -> List[Dict]:
    out = []
    for i, evt in enumerate(events):
        alert = evt.get("event_type") == "ALERT"
        try:
            one = _alert(evt, events[max(0, i - 4):i + 5], admin) if alert else _trade(evt, admin)
        except Exception:                                       # never the raw text for a standard licence, never no answer
            title, text = "Something needs a look", str(evt.get("message") or "") if admin else "Look at your positions in Kite."
            one = {**(evt if admin else {k: evt.get(k) for k in ("id", "ts")}), "event_type": "ALERT", "severity": "warning", "kind": "", "title": title,
                   "text": text, "message": text, "action": None} if alert else evt if admin else None
        if one is not None:
            out.append(one)
    return out


def _clock(ts: float) -> str:
    return time.strftime("%H:%M", time.gmtime(ts + 19800))          # India time


def _note(feed: Dict, admin: bool, now: float) -> str:
    """The last line of the list: since when it is complete. Nothing to say while it holds the whole day."""
    where = "Earlier alerts are in Telegram and the log." if admin else "Earlier alerts are not kept."
    if feed.get("cut"):
        return where
    started = float(feed.get("started_at") or 0)
    if int((started + 19800) // 86400) == int((now + 19800) // 86400):
        return f"The app was started at {_clock(started)}. {where}"
    return ""


def answer(feed: Dict, admin: bool) -> Dict:
    """What GET /api/app/events sends."""
    from app.event_bus import inapp_events
    return {
        "events": _said(feed["events"], admin),
        "earlier": _said(feed["earlier"], admin),
        "latest_id": feed["latest_id"],
        "start_id": feed["start_id"],
        "started_at": feed["started_at"],
        "level": "admin" if admin else "standard",
        "note": _note(feed, admin, inapp_events.time.time()),
    }
