# license_server/test_admin_form_buttons.py
# ── ADMIN_SAVE_BTN_20261208 ── (DEF-137) TC-LICADM-0006…0009
# License Admin form: after a licence is created, the Create button is hidden
# (only the new key shows). Opening Edit afterwards without reloading the page
# left it hidden, so there was no Save button and strategy changes (unticking
# SCALP_V1) could not be saved. openCreate() and openEdit() now show it again.
# The behaviour cases run the page's own functions in node against a stub DOM.
# ── LICENSE_EDIT_USER_20261226 ── (DEF-324) Edit saves the name and the Tailscale share email: TC-LICADM-0010…0011
#   python3 license_server/test_admin_form_buttons.py      (from the repo root)
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
HTML = (HERE / "admin_ui.html").read_text(encoding="utf-8")
OK, FAILS = [0], []


def check(n, c, d=""):
    if c:
        OK[0] += 1
        print(f"  PASS  {n}")
    else:
        FAILS.append(n)
        print(f"  FAIL  {n}  [{str(d)[:400]}]")


def fn(name):
    """Source of a top-level function in the page script, up to its closing brace at column 0."""
    m = re.search(r"^(async )?function " + name + r"\s*\(.*?^\}", HTML, re.S | re.M)
    return m.group(0) if m else ""


SHOW = 'document.getElementById("formGo").style.display = ""'
oc, oe, sf = fn("openCreate"), fn("openEdit"), fn("submitForm")
sh = [fn("shareOf"), fn("shareChange")]   # LICENSE_EDIT_USER_20261226
check("TC-LICADM-0006 opening New License and opening Edit both show the Create/Save button again",
      SHOW in oc and SHOW in oe and 'getElementById("formGo").style.display = "none"' in sf,
      (SHOW in oc, SHOW in oe))

HARNESS = r"""
const els = {};
const el = id => els[id] || (els[id] = {id, style: {}, textContent: "", value: ""});
globalThis.document = {getElementById: el, querySelectorAll: () => []};
let licenses = [{key: "SCLP-TEST-0001", label: "Test VPS", tier: "ADMIN", expires_at: "2027-12-08",
                 entitlements: {strategies: ["SCALP_V1", "TSG_V1"], ui_level: "standard"}}];
let editingKey = null;
let chips = [];
const buildChips = sel => { chips = sel.slice(); };
const chipValues = () => chips;
const loadLicenses = () => {};
const toast = () => {};
const calls = [];
let failShare = false;
async function call(path, body) {
  calls.push([path, body]);
  if (path.endsWith("/share_email")) { if (failShare) throw new Error("HTTP 502"); return {facts: {invite: {id: "i2"}}}; }
  return {license: {key: "SCLP-NEW-0002"}};
}
let editShare = null, onbJobs = {}, asked = [], yes = true;   // ── LICENSE_EDIT_USER_20261226 ──
globalThis.confirm = m => { asked.push(m); return yes; };
const onbReset = () => {}, onbHide = () => {}, onbVpsBody = () => null, onbAfterCreate = () => {};   // ── VPS_ONBOARD_20261215 ──
__FUNCS__
(async () => {
  const out = {};
  openCreate();
  document.getElementById("fLabel").value = "New user";
  document.getElementById("fContact").value = "Anbu";   // ── ONBOARD_NAMES_20261215 ── the welcome sheet contact
  await submitForm();
  out.afterCreate = {go: el("formGo").style.display, key: el("keyResult").style.display};
  openEdit("SCLP-TEST-0001");
  out.afterEdit = {go: el("formGo").style.display, text: el("formGo").textContent};
  chips = ["TSG_V1"];                      // untick SCALP_V1
  await submitForm();
  out.saved = calls[calls.length - 1];
  out.formAfterSave = el("form").style.display;
  openCreate();
  out.createAgain = {go: el("formGo").style.display, text: el("formGo").textContent};
  // ── LICENSE_EDIT_USER_20261226 ── the name and the share email
  const K = "SCLP-TEST-0001", save = async () => { calls.length = 0; asked.length = 0; await submitForm();
    return {calls: calls.map(c => [c[0], c[1].label, c[1].value]), asked: asked.length, err: el("formErr").textContent, form: el("form").style.display}; };
  out.shareHiddenCreate = el("fShareWrap").style.display;
  openEdit(K); out.shareNoVps = el("fShareWrap").style.display;
  el("fLabel").value = " Ravi Kumar "; out.renamed = await save();
  openEdit(K); el("fLabel").value = " "; out.noName = await save();
  onbJobs[K] = {vps: true, removed: false, share_email: "old@x.io"};
  openEdit(K); out.shareShown = [el("fShareWrap").style.display, el("fShareEmail").value];
  out.same = await save();
  openEdit(K); el("fShareEmail").value = "new@x.io"; yes = false; out.declined = await save();
  yes = true; out.changed = await save();
  openEdit(K); el("fShareEmail").value = ""; out.emptied = await save();
  openEdit(K); el("fShareEmail").value = "new@x.io"; failShare = true; out.failed = await save();
  console.log(JSON.stringify(out));
})();
"""

node = shutil.which("node")
if not node:
    print("  SKIP  TC-LICADM-0007…0009 (node not installed; TC-LICADM-0006 covers the code)")
else:
    js = HARNESS.replace("__FUNCS__", "\n".join([oc, oe, sf] + sh))
    f = Path(tempfile.mkdtemp(prefix="licadm_form_")) / "h.js"
    f.write_text(js, encoding="utf-8")
    r = subprocess.run([node, str(f)], capture_output=True, text=True, timeout=60)
    try:
        out = json.loads(r.stdout.strip().splitlines()[-1])
    except Exception:
        out = {}
    check("TC-LICADM-0007 after a create the new key shows and the Create button is hidden (unchanged)",
          out.get("afterCreate") == {"go": "none", "key": ""}, (out, r.stderr[-300:]))
    check("TC-LICADM-0008 after a create, Edit on a licence shows a visible Save button, and Save sends the "
          "unticked strategy list (SCALP_V1 removed) and closes the form",
          out.get("afterEdit") == {"go": "", "text": "Save"}
          and out.get("saved", [None])[0] == "/admin/update"
          and out.get("saved", [None, {}])[1].get("strategies") == ["TSG_V1"]
          and out.get("formAfterSave") == "none", (out, r.stderr[-300:]))
    check("TC-LICADM-0009 after a create, New License shows a visible Create button again",
          out.get("createAgain") == {"go": "", "text": "Create"}, (out, r.stderr[-300:]))
    U = "/admin/update"
    check("TC-LICADM-0010 Edit saves a changed name (trimmed) with the rest; an unchanged name is not sent; an empty name is "
          "refused in the form and nothing is sent",
          out.get("renamed", {}).get("calls") == [[U, "Ravi Kumar", None]] and out["renamed"]["form"] == "none"
          and out["noName"]["calls"] == [] and out["noName"]["err"] and out["same"]["calls"] == [[U, None, None]],
          (out, r.stderr[-300:]))
    S = "/admin/onboard/SCLP-TEST-0001/share_email"
    check("TC-LICADM-0011 the Tailscale email shows in Edit only for a user with a VPS, filled with the address in use; a new "
          "address asks first and is then sent; saying no, or emptying it, sends nothing; when the invite fails the form stays "
          "open and says the rest is saved",
          out.get("shareHiddenCreate") == "none" and out["shareNoVps"] == "none" and out["shareShown"] == ["", "old@x.io"]
          and out["same"]["asked"] == 0 and out["declined"]["calls"] == [] and out["declined"]["asked"] == 1
          and out["changed"]["calls"] == [[U, None, None], [S, None, "new@x.io"]] and out["changed"]["form"] == "none"
          and out["emptied"]["calls"] == [] and "Remove VPS" in out["emptied"]["err"]
          and out["failed"]["form"] == "flex" and "The rest is saved" in out["failed"]["err"], (out, r.stderr[-300:]))

print(f"\n{OK[0]} passed, {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
