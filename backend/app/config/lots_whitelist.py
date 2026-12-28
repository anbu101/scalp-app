# backend/app/config/lots_whitelist.py
"""
SINGLE SOURCE for the friend-owned (non-admin editable) config paths.

Consumed by BOTH:
  - app.routes.config_routes   (UI_MASK: GET masking + save whitelist-merge)
  - app.license.config_override_applier  (CFG_OVERRIDE D2: snapshot/reinstate)

Deliberately imports NOTHING — the license applier must be able to load
this without dragging in FastAPI/broker machinery (a config_routes import
here once pulled kiteconnect into the license path; never again).

Dotted paths; list indices are numeric segments ("legs.0.lots").
Frontend mirror: src/pages/LotsOnlySettings.jsx LOTS_FIELDS — verify both
together on any change.
"""

LOTS_PATHS = {
    "SCALP_V1":  ["quantity.lots"],
    "SCALP_V3":  ["quantity.lots"],
    "SCALP_V5":  ["quantity.lots"],
    "HA_V1":     ["quantity.lots"],
    "BB_V1":     ["lots"],                      # leg split derived in config_routes
    "BB_V2":     ["ce_lots", "pe_lots"],
    # ── TSG_EXPIRY_LOTS 20260819 ── expiry_lots is now friend-editable.
    # It is a LOTS path, so _clamp_lots() applies the licence max_lots
    # cap to it exactly like every other entry (non-admin ceiling 5).
    # 0/blank keeps the LD5 meaning: fall back to `lots`.
    "TSG_V1":    ["lots", "expiry_lots"],
    "TSG_V2":    ["lots", "expiry_lots"],   # ── TSG_V2_20261216 ──
    "TMA_V1":    ["c1.sell.lots", "c1.buy.lots"],
    "TMA_V2":    ["s1.main.lots", "s1.hedge.lots"],
    # ── VET_V1 2026-08-29 ── one lots path drives BOTH legs (the wing,
    # when selling, always matches the main leg size).
    "VET_V1":    ["quantity.lots"],
    # ── ORB_V1 2026-09-03 ── sealed strategy: lots is the ONLY sizing
    # knob a non-admin may touch (target A/B stays admin-side).
    "ORB_V1":    ["lots"],
    # ── EMC_V1_LIVE_20261011 ── sealed strategy: lots is the ONLY sizing knob.
    "EMC_V1":    ["lots"],
    "BB_V3":     ["lots"],   # ── BB3_PAPER_20261226 ── fixed rules: lots is the only sizing knob
    "SNX_V1":    ["lots"],   # ── SNX_V1_20261228 ── fixed rules: lots is the only sizing knob
    # ── BRK_V1 BRK_V1_LIVE_20260902 ── single naked long leg; one lots path.
    "BRK_V1":    ["quantity.lots"],
    # ── IC_SPLIT ── IC_V1 is the legacy EOD condor: NO adjustment legs,
    # so no adjust.* lots paths. IC_V2 keeps the full set.
    "IC_V1":     ["legs.0.lots", "legs.1.lots", "legs.2.lots", "legs.3.lots"],
    "IC_V2":     ["legs.0.lots", "legs.1.lots", "legs.2.lots", "legs.3.lots",
                  "adjust.L1.lots", "adjust.L2.lots"],
    # ── IC4_ICEFIELD_20261211 ── Icefield = Icarus + A/D/H/R; the second condor (H) reuses legs.N.lots
    "IC_V4":     ["legs.0.lots", "legs.1.lots", "legs.2.lots", "legs.3.lots",
                  "adjust.L1.lots", "adjust.L2.lots"],
}


# ── PAPER_LOTS_20261030 ── paper-twin lots for PAPER_LIVE mode. One paper
# value per lots path, stored flat under `paper_lots` with '/' in place of
# '.' (so a dotted path never has to reach into a list that doesn't exist):
#     legs.0.lots  →  paper_lots.legs/0/lots
# 0 = same as live. Friend-editable and clamped exactly like live lots
# (config_routes._clamp_lots), and reinstated by the licence override
# applier. Frontend mirror: components/PaperLotsSection.jsx paperKey().
PAPER_LOTS_KEY = "paper_lots"


def paper_path(path):
    return PAPER_LOTS_KEY + "." + str(path).replace(".", "/")


def friend_paths(strategy_id):
    live = list(LOTS_PATHS.get(strategy_id, []))
    return live + [paper_path(p) for p in live]