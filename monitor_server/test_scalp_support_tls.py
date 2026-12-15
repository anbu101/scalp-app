# monitor_server/test_scalp_support_tls.py — ── SUPPORT_CLI_TLS_20261215 ── (DEF-176) TC-LOGAG-0011
# scalp-support must verify the portal's HTTPS certificate on a Mac whose python3 is the
# python.org build (no root certificates until "Install Certificates" is run): it takes
# certifi's bundle, else macOS's /etc/ssl/cert.pem, else Python's default — and never
# turns verification off. No network: the context is inspected.
#   python3 monitor_server/test_scalp_support_tls.py
import importlib.machinery
import importlib.util
import ssl
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
loader = importlib.machinery.SourceFileLoader("scalp_support", str(REPO / "scalp-support"))
spec = importlib.util.spec_from_loader("scalp_support", loader)
S = importlib.util.module_from_spec(spec)
loader.exec_module(S)

ctx = S._tls()
cas = ctx.cert_store_stats().get("x509_ca", 0)
src = (REPO / "scalp-support").read_text()
ok = (isinstance(ctx, ssl.SSLContext) and ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname
      and cas > 0 and "context=_tls()" in src and "CERT_NONE" not in src and "_create_unverified_context" not in src)
print(("  PASS" if ok else "  FAIL") + "  TC-LOGAG-0011 scalp-support verifies the portal's certificate with a CA bundle that "
      "has roots even on python.org Python (certifi, else macOS's), hostname checked, verification never off"
      + ("" if ok else f"  [cas={cas} verify={ctx.verify_mode} host={ctx.check_hostname}]"))
print(f"\n{int(ok)} passed, {int(not ok)} failed")
sys.exit(0 if ok else 1)
