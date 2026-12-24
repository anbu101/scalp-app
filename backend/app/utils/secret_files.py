# backend/app/utils/secret_files.py
#
# ── BACKUPS_20261224 ── (TD-344, DEF-255) the one list of files under ~/.scalp-app that hold a login, a token
# or an API key. A backup that leaves the app folder never carries one, whatever folder it sits in.
#
# Found by reading every place in the app (and its history) that writes a file under ~/.scalp-app. A new file that
# holds a credential goes in here in the same change; test_secret_files.py fails when one is missing.
#
# Used by the desktop backup (app/services/data_backup.py). Two programs run without this package and carry a copy
# of the block between the markers below; the test holds them to this one:
#   vps/scalp_vps_backup.py        what a VPS sends to the licence server
#   license_server/vps_backups.py  what the licence server keeps
#
# The licence itself (license/: key, token) is not in the list: the off-site copy of a VPS carries it on purpose
# (TD-175) so that a lost server can be brought back. The desktop backup leaves the whole license/ folder out.
#
# Who writes what:
#   zerodha/                       config/zerodha_credentials_store.py (API key + secret), brokers/zerodha_auth.py (tokens)
#   angelone/                      config/angel_credentials_store.py (API key, PIN, TOTP secret; session.json: token)
#   relay_config*                  services/relay_deployer.py (relay secret, SSH key)
#   telegram_config*               api/telegram_api.py (bot token)
#   dhan_creds*                    api/backtest_routes.py (Dhan client id + access token), in state/
#   ai_settings*                   api/backtest_ai_routes.py (address of the AI server), in state/
#   fleet_view_session*            monitor/fleet_view.py (Fleet Monitor portal session token), in state/
#   tvx_v1*                        the TV Alerts page, removed 16 Dec 2026 (its relay's read token), in config/
#   zerodha_token*, zerodha_auth*  old token files of early versions
#   credentials*, access_token*    the same content saved outside its own folder
#
# Stdlib only.

# >>> SECRET-LIST
SECRET_DIRS = ("zerodha", "angelone")
SECRET_STEMS = ("relay_config", "telegram_config", "dhan_creds", "ai_settings", "fleet_view_session", "tvx_v1",
                "zerodha_token", "zerodha_auth", "credentials", "access_token")
SECRET_SUFFIXES = (".pem", ".key", ".p12", ".pfx")


def secret_part(name: str) -> str:
    """The part of a path that makes it a secret file ('' when none does). Any depth, any upper / lower case;
    a copy of the file counts too (relay_config.json.bak-1, "telegram_config copy.json", .dhan_creds.json.x1)."""
    parts = [p for p in str(name).replace("\\", "/").split("/") if p not in ("", ".")]
    for p in parts:
        if any(p.lower() == d or p.lower().startswith(d + ".") for d in SECRET_DIRS):
            return p
    leaf = parts[-1].lower().lstrip(".") if parts else ""
    if leaf.startswith(SECRET_STEMS) or leaf.endswith(SECRET_SUFFIXES):
        return parts[-1]
    return ""
# <<< SECRET-LIST
