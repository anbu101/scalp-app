# Shared WebSocket engine registry
_WS_ENGINE_REGISTRY = []

def register_ws_engine(engine):
    if engine not in _WS_ENGINE_REGISTRY:
        _WS_ENGINE_REGISTRY.append(engine)

def get_ws_engines():
    return _WS_ENGINE_REGISTRY


# ── OFF_REST_20261228 BEGIN ── two shared engines can run side by side for the rest of a day: the feed, and SCALP_V1's own when it
# is switched on later. BB and HA take everything from the first one, so only the first passes prices on to them.
def unregister_ws_engine(engine):
    if engine in _WS_ENGINE_REGISTRY:
        _WS_ENGINE_REGISTRY.remove(engine)


def feeds_others(engine) -> bool:
    return not any(e is not engine for e in _WS_ENGINE_REGISTRY[:1])
# ── OFF_REST_20261228 END ──
