/**
 * STRATEGY REGISTRY
 *
 * Intended path: src/strategies/registry.js
 *
 * Single source of truth for known strategies.
 * Hardcoded for now — no dynamic loading, no backend contract.
 */

export const STRATEGY_REGISTRY = [
  {
    id: "SCALP_V1",
    label: "Scalp",
    capabilities: {
      hasSelection: true,
      hasSlots: true,
      hasCEPE: true,
    },
  },

  {
    id: "BB_V1",
    label: "NIFTY BB Options",
    broker: "ZERODHA",
    timeframe: "3m",
    modeSupported: ["PAPER", "LIVE"],
    capabilities: {
      hasSelection: false,
      hasSlots: true,
      hasCEPE: false,
    },
  },

  {
    id: "BB_V2",
    label: "BB Options V2",
    broker: "ZERODHA",
    timeframe: "3m",
    modeSupported: ["PAPER", "LIVE"],
    capabilities: {
      hasSelection: false,
      hasSlots:     true,
      hasCEPE:      false,
    },
  },

  {
    id: "HA_V1",
    label: "Heikin Ashi",
    broker: "ZERODHA",
    timeframe: "1m",
    modeSupported: ["PAPER", "LIVE"],
    capabilities: {
      hasSelection: true,   // uses NIFTY weekly options (1 CE + 1 PE)
      hasSlots: false,      // state managed internally by HATradeManager
      hasCEPE: true,        // has CE/PE side mode toggle
    },
  },

  // ── PST_REMOVAL_20260909 ── PST_SELL / PST_HEDGE retired.
  {
    id: "SCALP_V3",
    label: "Scalp V3",
    broker: "ZERODHA",
    timeframe: "1m",
    modeSupported: ["PAPER", "LIVE"],
    capabilities: {
      hasSelection: true,   // 2 CE + 2 PE surveillance (signal + hedge candidates)
      hasSlots:     false,  // single DB-backed trade, no slot model (scalp_v3_trades)
      hasCEPE:      true,   // trade_side_mode gates which side may SIGNAL
    },
  },
  {
    id: "SCALP_V5",
    label: "Scalp V5",
    broker: "ZERODHA",
    timeframe: "3m",                    // V5 is 3-minute candles (V1–V4 are 1m)
    modeSupported: ["PAPER", "LIVE"],
    capabilities: {
      hasSelection: true,   // 2 CE + 2 PE premium-band surveillance
      hasSlots:     false,  // single DB-backed trade (scalpv5_trades), no slot model
      hasCEPE:      true,   // option-buying LONG; CE/PE surveillance both sides
    },
  },
  // ── IC BEGIN (IC_SPLIT: shared V1/V2) ──
  {
    id: "IC_V1",
    label: "Iron Condor V1",
    broker: "ZERODHA",
    timeframe: "1m",                    // nominal — time-entry, no candle pipeline
    modeSupported: ["OFF", "PAPER", "LIVE"],
    capabilities: {
      hasSelection: false,  // strikes picked once at entry_time (premium ≤ cap)
      hasSlots:     false,  // ICGroupManager owns all 4-leg state (L1..L4)
      hasCEPE:      false,  // fixed 2-short + 2-wing template, no side toggle
    },
  },
  {
    id: "IC_V2",
    label: "Iron Condor V2",
    broker: "ZERODHA",
    timeframe: "1m",                    // nominal — time-entry, no candle pipeline
    modeSupported: ["OFF", "PAPER", "LIVE"],
    capabilities: {
      hasSelection: false,  // strikes picked once at entry_time (premium ≤ cap)
      hasSlots:     false,  // ICGroupManager owns all 4-leg state (L1..L4 + ·ADJ)
      hasCEPE:      false,  // fixed 2-short + 2-wing template, no side toggle
    },
  },
  {
    id: "IC_V4",                        // ── IC4_ICEFIELD_20261211 ── Icefield
    label: "Iron Condor V4",
    broker: "ZERODHA",
    timeframe: "1m",
    modeSupported: ["OFF", "PAPER", "LIVE"],
    capabilities: {
      hasSelection: false,
      hasSlots:     false,  // ICGroupManager owns L1..L4, ·ADJ and the second condor L1N..L4N
      hasCEPE:      false,
    },
  },
  // ── IC END ──
  // ── TMA_V1 BEGIN ──
  {
    id: "TMA_V1",
    label: "TMA V1",
    broker: "ZERODHA",
    timeframe: "1m",                    // signals on 5m spot bars; fills on 1m
    modeSupported: ["PAPER", "LIVE"],
    capabilities: {
      hasSelection: true,   // premium≤cap scan at ts-60 (SELL + hedge ladder)
      hasSlots:     false,  // TMATradeManager owns all state (tma_trades)
      hasCEPE:      false,  // fixed template: SELL opposite the trend + hedge
    },
  },
  // ── TMA_V1 END ──
  // ── TMA_V2 BEGIN ──
  {
    id: "TMA_V2",
    label: "TMA V2",
    broker: "ZERODHA",
    timeframe: "1m",                    // signals on 5m spot bars; fills on 1m
    modeSupported: ["PAPER", "LIVE"],
    capabilities: {
      hasSelection: true,   // premium≤cap scan at ts-60 (SELL + hedge ladder)
      hasSlots:     false,  // TMA2TradeManager owns all state (tma2_trades)
      hasCEPE:      false,  // fixed template: SELL opposite the trend + hedge
    },
  },
  // ── TMA_V2 END ──
  // ── ORB_V1 BEGIN ──
  {
    id: "ORB_V1",
    label: "ORB V1",
    broker: "ZERODHA",
    timeframe: "1m",                    // static 15m ORB; decisions at 1m closes
    modeSupported: ["PAPER", "LIVE"],
    capabilities: {
      hasSelection: true,   // premium band ₹150–200, weekly expiry
      hasSlots:     false,  // OrbManager owns all state (paper_trades)
      hasCEPE:      true,   // side = breakout direction
    },
  },
  // ── ORB_V1 END ──
  // ── EMBER_F_20270101 ── BEGIN — EMC_V1 "Ember", Edition F (TD-438): NIFTY weekly options, and Sensex's on the day Sensex's own weekly contract ends
  {
    id: "EMC_V1",
    label: "EMC V1",
    broker: "ZERODHA",
    timeframe: "1m",                    // 1-minute index and option chain; 3 and 5-minute candles are made from them
    modeSupported: ["PAPER", "LIVE"],
    capabilities: {
      hasSelection: true,   // weekly contract, from 10 strikes in the money outward, under a price ceiling
      hasSlots:     false,  // the manager of engine/emc owns all state (paper_trades, trades)
      hasCEPE:      true,   // pause, trend and turn buy calls or puts; trap and morning put buy puts
    },
  },
  // ── EMBER_F_20270101 ── END
  // ── BB3_PAPER_20261226 ── BEGIN — BB_V3 "Beacon": BankNifty monthly options on BankNifty index signals   ── BB3_LIVE_20261229 ── PAPER and LIVE
  {
    id: "BB_V3",
    label: "BB V3",
    broker: "ZERODHA",
    timeframe: "1m",                    // 2-minute BankNifty candles made from 1m closes
    modeSupported: ["PAPER", "LIVE"],
    capabilities: {
      hasSelection: true,   // monthly contract, from 10 strikes in the money outward, under a price ceiling
      hasSlots:     false,  // BeaconManager owns all state (paper_trades)
      hasCEPE:      true,   // calls on breakouts up, puts down, the weekend call
    },
  },
  // ── BB3_PAPER_20261226 ── END
  // ── SNX_V1_20261228 ── BEGIN — SNX_V1 "Sphinx" (TD-390): Sensex weekly options, bought, one position at a time
  {
    id: "SNX_V1",
    label: "SNX V1",
    broker: "ZERODHA",
    timeframe: "1m",                    // 1-minute Sensex, NIFTY and BankNifty; 3 to 6-minute charts are made from the closes
    modeSupported: ["PAPER", "LIVE"],
    capabilities: {
      hasSelection: true,   // weekly contract, from 10 strikes in the money outward, under a price ceiling
      hasSlots:     false,  // SphinxManager owns all state (paper_trades / trades)
      hasCEPE:      true,   // calls and puts: weekend trade, evening trade, morning breakout, range break   ── SNX_WEEKEND_20261229 ──
    },
  },
  // ── SNX_V1_20261228 ── END
  // ── VET_V1 BEGIN ──
  {
    id: "VET_V1",
    label: "VET V1",
    broker: "ZERODHA",
    timeframe: "1m",                    // signals on 5m spot bars; fills on 1m
    modeSupported: ["PAPER", "LIVE"],
    capabilities: {
      hasSelection: true,   // ATM±offset on the live chain (+ wing when SELL)
      hasSlots:     false,  // VetManager owns all state (vet_trades)
      hasCEPE:      false,  // side comes from the trend + leg_action config
    },
  },
  // ── VET_V1 END ──
  // ── BRK_V1 BEGIN ──
  {
    id: "BRK_V1",
    label: "BRK V1",
    broker: "ZERODHA",
    timeframe: "1m",                    // decisions ONLY at 1m closes
    modeSupported: ["PAPER", "LIVE"],
    capabilities: {
      hasSelection: true,   // 09:25 nearest-below ₹180, both sides watched
      hasSlots:     false,  // BrkManager owns all state (paper_trades)
      hasCEPE:      true,   // the bought side is CE or PE by the break
    },
  },
  // ── BRK_V1 END ──
  // ── TSG_V1 BEGIN ──
  {
    id: "TSG_V1",
    label: "TSG V1",
    broker: "ZERODHA",
    timeframe: "1m",                    // basket evaluated at 1m closes
    modeSupported: ["PAPER", "LIVE"],
    capabilities: {
      hasSelection: false,  // one scheduled 09:16 entry, no scan loop
      hasSlots:     false,  // TsgManager owns all state (session JSON)
      hasCEPE:      false,  // fixed 2-short + 2-wing template
    },
  },
  // ── TSG_V1 END ──
  // ── TSG_V2_20261216 ── TSG_V2 "Tigris 2": TSG_V1 + bank re-strike + CE adjustment buys
  {
    id: "TSG_V2",
    label: "TSG V2",
    broker: "ZERODHA",
    timeframe: "1m",
    modeSupported: ["PAPER", "LIVE"],
    capabilities: {
      hasSelection: false,
      hasSlots:     false,
      hasCEPE:      false,
    },
  },

];

/**
 * Lookup a strategy definition by id.
 * Returns undefined if not found — callers should handle that.
 */
export function getStrategyById(id) {
  return STRATEGY_REGISTRY.find((s) => s.id === id);
}