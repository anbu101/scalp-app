#!/usr/bin/env python3
"""LICENSE_EDIT_USER_20261226 — (TD-371, DEF-324, DEF-325) License Admin: a user set up earlier can be corrected.

Edit now saves a changed name (licence, setup record and welcome sheet) and, for a user with a VPS, the Tailscale email
the server is shared with: the old invite is withdrawn first (that person loses access), then the new address is invited.
If the old one cannot be withdrawn nothing changes. Refused while a setup run is in progress. The server name stays: it
is part of the user's Kite redirect URL. The welcome sheet gives the app's full Tailscale address, because a server
shared from another tailnet does not open by its short name (DEF-325).
Reaches the droplet only with license_server/deploy-license-server.command.
Tests: license_server/test_onboard.py TC-LICONB-0022…0025, test_admin_form_buttons.py TC-LICADM-0010…0011.
Usage: python3 apply_license_edit_user.py [--repo PATH] [--skip-tests] | --rollback
"""
import os
import shutil
import subprocess
import sys
import tempfile

FENCE = 'LICENSE_EDIT_USER_20261226'
PARENT = 'ONBOARD_NAMES_20261215'
PARENT_FILE = 'license_server/onboard.py'
TESTS = [
    [".", ["python3", "license_server/test_onboard.py"]],
    [".", ["python3", "license_server/test_admin_form_buttons.py"]],
]          # (cwd, [cmd...]) run with a throw-away HOME
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}

SPANS = {}

EDITS = {
 "license_server/db.py": [
  [
   "    email: str | None = None,    # ── CONTACT_INFO ── None = untouched\n) -> dict | None:\n",
   "    email: str | None = None,    # ── CONTACT_INFO ── None = untouched\n    label: str | None = None,    # ── LICENSE_EDIT_USER_20261226 ── (DEF-324) the user's name; None = untouched\n) -> dict | None:\n",
   1
  ],
  [
   "    new_email = lic.get(\"email\") if email is None else email      # ── CONTACT_INFO ──\n\n",
   "    new_email = lic.get(\"email\") if email is None else email      # ── CONTACT_INFO ──\n    new_label = lic[\"label\"] if label is None else label\n\n",
   1
  ],
  [
   "               SET tier = ?, entitlements_json = ?, expires_at = ?, notes = ?,\n                   phone = ?, email = ?\n             WHERE key = ?\n",
   "               SET tier = ?, entitlements_json = ?, expires_at = ?, notes = ?,\n                   phone = ?, email = ?, label = ?\n             WHERE key = ?\n",
   1
  ],
  [
   "            (new_tier, json.dumps(ent), new_expires, new_notes,\n             new_phone or \"\", new_email or \"\", key),\n        )\n",
   "            (new_tier, json.dumps(ent), new_expires, new_notes,\n             new_phone or \"\", new_email or \"\", new_label, key),\n        )\n",
   1
  ]
 ],
 "license_server/onboard.py": [
  [
   "# Later, per licence: check (the checks again), reinvite (a new share invite), remove_vps (delete the invite,\n# take the machine out of the fleet). Test hooks: LICSRV_SSH_BIN, LICSRV_TS_API, LICSRV_INSTALLER_URL and the\n# module-level _tcp_open / _http_status / _sleep.\n",
   "# Later, per licence: check (the checks again), reinvite (a new share invite), remove_vps (delete the invite,\n# take the machine out of the fleet).\n# ── LICENSE_EDIT_USER_20261226 ── (DEF-324) Edit can correct the user's name (rename) and the share email (set_share_email: the old\n# invite is withdrawn, a new one goes out). The server name stays: it is part of the user's Kite redirect URL.\n# Test hooks: LICSRV_SSH_BIN, LICSRV_TS_API, LICSRV_INSTALLER_URL and the\n# module-level _tcp_open / _http_status / _sleep.\n",
   1
  ],
  [
   "                          \"removed\": bool(st.get(\"removed\")), \"updated\": st.get(\"updated\"),\n                          \"invite\": bool((st.get(\"facts\") or {}).get(\"invite\"))}\n",
   "                          \"removed\": bool(st.get(\"removed\")), \"updated\": st.get(\"updated\"),\n                          \"share_email\": (st.get(\"vps\") or {}).get(\"share_email\") or \"\",   # ── LICENSE_EDIT_USER_20261226 ──\n                          \"invite\": bool((st.get(\"facts\") or {}).get(\"invite\"))}\n",
   1
  ],
  [
   "        lines += [\"YOUR SERVER\",\n                  f\"- App: http://{host}:{APP_PORT}\" + (f\"  (full name http://{dns}:{APP_PORT})\" if dns else \"\"),\n                  \"- Install Tailscale on your phone and laptop (tailscale.com/download), sign in with the same email as below,\",\n",
   "        lines += [\"YOUR SERVER\",\n                  f\"- App: http://{dns or host}:{APP_PORT}\",   # ── LICENSE_EDIT_USER_20261226 ── (DEF-325) a shared machine opens only by its full name\n                  \"- Install Tailscale on your phone and laptop (tailscale.com/download), sign in with the same email as below,\",\n",
   1
  ],
  [
   "    if v:\n        body += (f\"<h2>Your server</h2><table><tr><th>App</th><td><code>http://{esc(host)}:{APP_PORT}</code>\"\n                 + (f\"<br><small>full name <code>http://{esc(dns)}:{APP_PORT}</code></small>\" if dns else \"\") + \"</td></tr>\"\n                 f\"<tr><th>Tailscale</th><td>Install it on your phone and laptop (tailscale.com/download), sign in, and accept the share invite sent to \"\n",
   "    if v:\n        body += (f\"<h2>Your server</h2><table><tr><th>App</th><td><code>http://{esc(dns or host)}:{APP_PORT}</code></td></tr>\"\n                 f\"<tr><th>Tailscale</th><td>Install it on your phone and laptop (tailscale.com/download), sign in, and accept the share invite sent to \"\n",
   1
  ],
  [
   "\ndef action(key: str, what: str) -> Dict[str, Any]:\n",
   "\n# ── LICENSE_EDIT_USER_20261226 BEGIN ── (DEF-324) corrections after the setup\ndef check_idle(key: str) -> None:\n    \"\"\"A running setup holds the job in memory and would write the old values back: wait for it.\"\"\"\n    with _lock:\n        if key in _threads:\n            raise ValueError(\"a setup run is in progress — wait for it\")\n\n\ndef rename(key: str, label: str) -> None:\n    \"\"\"The user's new name on the setup and its welcome sheet (the licence row is the caller's).\"\"\"\n    st = job(key)\n    if not st or st.get(\"label\") == label:\n        return\n    st[\"label\"] = label\n    if st.get(\"welcome\"):\n        st[\"welcome\"] = welcome_sheet(st)\n    _save(st)\n\n\ndef set_share_email(key: str, email: str) -> Dict[str, Any]:\n    \"\"\"Share the server with another address. Tailscale takes access away when an invite is withdrawn, accepted or\n    not, so the old one goes first; if that fails nothing changes and the page says so. Before the setup has\n    reached Tailscale settings the address is only stored: that step sends the invite.\"\"\"\n    email = (email or \"\").strip()\n    if not EMAIL_RE.match(email):\n        raise ValueError(\"the share email does not look like an email address\")\n    check_idle(key)\n    st = job(key)\n    if not st:\n        raise ValueError(\"no setup for this licence\")\n    if not st.get(\"vps\"):\n        raise ValueError(\"this user has no VPS\")\n    if st.get(\"removed\"):\n        raise ValueError(\"this VPS was removed\")\n    sent = st[\"steps\"][\"ts_settings\"][\"status\"] != \"done\" or (st[\"facts\"].get(\"invite\") or {}).get(\"id\")\n    if sent and email.lower() == str(st[\"vps\"].get(\"share_email\") or \"\").lower():\n        return st\n    old = (st[\"facts\"].get(\"invite\") or {}).get(\"id\")\n    if old:\n        try:\n            ts_delete_invite(old)\n        except RuntimeError as e:\n            if \"HTTP 404\" not in str(e):   # 404 = already withdrawn in the Tailscale console\n                raise RuntimeError(f\"the old invite could not be withdrawn, so nothing was changed ({e})\")\n        st[\"facts\"].pop(\"invite\", None)\n    st[\"vps\"][\"share_email\"] = email\n    failed = None\n    if st[\"steps\"][\"ts_settings\"][\"status\"] == \"done\":\n        try:\n            st[\"facts\"][\"invite\"] = ts_invite(st[\"facts\"][\"device_id\"], email)\n            st[\"steps\"][\"ts_settings\"][\"note\"] = f\"key expiry off; shared with {email} (invite emailed)\"\n        except RuntimeError as e:\n            failed = str(e)\n            st[\"steps\"][\"ts_settings\"][\"note\"] = f\"key expiry off; NOT shared with {email} yet — press Re-send invite\"\n    if st.get(\"welcome\"):\n        st[\"welcome\"] = welcome_sheet(st)\n    _save(st)\n    if failed:\n        raise RuntimeError(f\"the email is saved but the new invite was not sent — press Re-send invite ({failed})\")\n    return st\n# ── LICENSE_EDIT_USER_20261226 END ──\n\n\ndef action(key: str, what: str) -> Dict[str, Any]:\n",
   1
  ]
 ],
 "license_server/server.py": [
  [
   "    email: str | None = Field(default=None, max_length=128)   # ── CONTACT_INFO ── None = untouched\n    # config_overrides removed — role-level now (see /admin/global_overrides)\n",
   "    email: str | None = Field(default=None, max_length=128)   # ── CONTACT_INFO ── None = untouched\n    label: str | None = Field(default=None, max_length=120)   # ── LICENSE_EDIT_USER_20261226 ── (DEF-324) the user's name; None = untouched\n    # config_overrides removed — role-level now (see /admin/global_overrides)\n",
   1
  ],
  [
   "    _validate_contact(req.phone, req.email)   # ── CONTACT_INFO ──\n    patch = {}\n",
   "    _validate_contact(req.phone, req.email)   # ── CONTACT_INFO ──\n    label = None   # ── LICENSE_EDIT_USER_20261226 ── checked before anything is written\n    if req.label is not None:\n        label = req.label.strip()\n        if not label:\n            raise HTTPException(status_code=400, detail=\"the name cannot be empty\")\n        try:\n            onboard.check_idle(_onb_key(req.key))\n        except ValueError as e:\n            raise HTTPException(status_code=400, detail=str(e))\n    patch = {}\n",
   1
  ],
  [
   "            email=req.email.strip() if req.email is not None else None,   # ── CONTACT_INFO ──\n        )\n",
   "            email=req.email.strip() if req.email is not None else None,   # ── CONTACT_INFO ──\n            label=label,\n        )\n",
   1
  ],
  [
   "    if lic is None:\n        raise HTTPException(status_code=404, detail=\"key not found\")\n    return {\"status\": \"ok\", \"license\": lic}\n\n",
   "    if lic is None:\n        raise HTTPException(status_code=404, detail=\"key not found\")\n    if label is not None:\n        onboard.rename(lic[\"key\"], label)\n    return {\"status\": \"ok\", \"license\": lic}\n\n",
   1
  ],
  [
   "        raise HTTPException(502, str(e))\n# ── VPS_ONBOARD_20261215 END ──\n",
   "        raise HTTPException(502, str(e))\n\n\n# ── LICENSE_EDIT_USER_20261226 ── (DEF-324) the Tailscale email of a server already set up\n@app.post(\"/admin/onboard/{key}/share_email\")\ndef admin_onboard_share_email(key: str, req: OnboardText, x_admin_secret: str | None = Header(default=None)):\n    _require_admin(x_admin_secret)\n    try:\n        return onboard.set_share_email(_onb_key(key), req.value)\n    except ValueError as e:\n        raise HTTPException(400, str(e))\n    except RuntimeError as e:\n        raise HTTPException(502, str(e))\n# ── VPS_ONBOARD_20261215 END ──\n",
   1
  ]
 ],
 "license_server/admin_ui.html": [
  [
   "        <select id=\"fUi\" style=\"width:100%\"><option>standard</option><option>admin</option></select>\n      </div>\n    </div>\n    <label>Notes</label>\n",
   "        <select id=\"fUi\" style=\"width:100%\"><option>standard</option><option>admin</option></select>\n      </div>\n    </div>\n    <!-- ── LICENSE_EDIT_USER_20261226 ── (DEF-324) shown in Edit for a user with a VPS -->\n    <div id=\"fShareWrap\" style=\"display:none\">\n      <label>Tailscale email the server is shared with</label>\n      <input id=\"fShareEmail\" type=\"email\" style=\"width:100%\" placeholder=\"the email they sign in to Tailscale with\">\n      <div class=\"vpsNote\" style=\"margin-top:2px\">A new address gets its own invite. The old one loses access.</div>\n    </div>\n    <label>Notes</label>\n",
   1
  ],
  [
   "  document.getElementById(\"fUiWrap\").style.display = \"none\";\n  document.getElementById(\"keyResult\").style.display = \"none\";\n",
   "  document.getElementById(\"fUiWrap\").style.display = \"none\";\n  document.getElementById(\"fShareWrap\").style.display = \"none\";   /* ── LICENSE_EDIT_USER_20261226 ── */\n  document.getElementById(\"keyResult\").style.display = \"none\";\n",
   1
  ],
  [
   "\nfunction openEdit(key) {\n",
   "\n/* ── LICENSE_EDIT_USER_20261226 BEGIN ── (DEF-324) the name and the Tailscale share email can be corrected in Edit */\nlet editShare = null;\nfunction shareOf(key) {\n  const j = onbJobs[key];\n  return j && j.vps && !j.removed ? (j.share_email || \"\") : null;\n}\n/* the changed share email, \"\" when it is as it was; undefined = stop here (the message is in errEl, or it was not confirmed) */\nfunction shareChange(errEl) {\n  if (editShare === null) return \"\";\n  const v = document.getElementById(\"fShareEmail\").value.trim();\n  if (v.toLowerCase() === editShare.toLowerCase()) return \"\";\n  if (!v) { errEl.textContent = \"The Tailscale email cannot be emptied. To take access away, use Remove VPS.\"; return undefined; }\n  if (editShare && !confirm(`Share the server with ${v} instead of ${editShare}?\\n\\n${editShare} loses access now, and ${v} is sent an invite.`)) return undefined;\n  return v;\n}\n/* ── LICENSE_EDIT_USER_20261226 END ── */\nfunction openEdit(key) {\n",
   1
  ],
  [
   "  onbHide();   /* ── VPS_ONBOARD_20261215 ── the VPS box is for new users only */\n  document.getElementById(\"form\").style.display = \"flex\";\n",
   "  onbHide();   /* ── VPS_ONBOARD_20261215 ── the VPS box is for new users only */\n  editShare = shareOf(key);   /* ── LICENSE_EDIT_USER_20261226 ── null = no VPS to share */\n  document.getElementById(\"fShareWrap\").style.display = editShare === null ? \"none\" : \"\";\n  document.getElementById(\"fShareEmail\").value = editShare || \"\";\n  document.getElementById(\"form\").style.display = \"flex\";\n",
   1
  ],
  [
   "    } else {\n      const editMaxLots = document.getElementById(\"fMaxLots\").value.trim();   /* ── MAX_LOTS ── */\n",
   "    } else {\n      const label = document.getElementById(\"fLabel\").value.trim();   /* ── LICENSE_EDIT_USER_20261226 ── */\n      if (!label) { errEl.textContent = \"Label is required.\"; return; }\n      const share = shareChange(errEl);\n      if (share === undefined) return;\n      const editMaxLots = document.getElementById(\"fMaxLots\").value.trim();   /* ── MAX_LOTS ── */\n",
   1
  ],
  [
   "        ...(editMaxLots ? { max_lots: Number(editMaxLots) } : {}),\n      };\n      await call(\"/admin/update\", body);\n      toast(\"Saved ✓\");\n      document.getElementById(\"form\").style.display = \"none\";\n",
   "        ...(editMaxLots ? { max_lots: Number(editMaxLots) } : {}),\n        ...(label !== (licenses.find(x => x.key === editingKey) || {}).label ? { label } : {}),\n      };\n      await call(\"/admin/update\", body);\n      let invited = \"\";\n      if (share) {\n        try { const st = await call(\"/admin/onboard/\" + encodeURIComponent(editingKey) + \"/share_email\", { value: share }); if (((st || {}).facts || {}).invite) invited = share; }\n        catch (e) { errEl.textContent = \"The rest is saved. Tailscale email: \" + e.message; loadLicenses(); return; }\n      }\n      toast(invited ? \"Saved ✓ Invite sent to \" + invited : \"Saved ✓\");\n      document.getElementById(\"form\").style.display = \"none\";\n",
   1
  ]
 ],
 "license_server/test_onboard.py": [
  [
   "# ── ONBOARD_NAMES_20261215 ── server names never clash, support contact typed once: TC-LICONB-0018…0021\n# \"+ New user\" on the License Admin page: the licence plus, optionally, a VPS the droplet sets up step by step\n",
   "# ── ONBOARD_NAMES_20261215 ── server names never clash, support contact typed once: TC-LICONB-0018…0021\n# ── LICENSE_EDIT_USER_20261226 ── (DEF-324, DEF-325) name and share email corrected later: TC-LICONB-0022…0025\n# \"+ New user\" on the License Admin page: the licence plus, optionally, a VPS the droplet sets up step by step\n",
   1
  ],
  [
   "INV = [0]\n\n",
   "INV = [0]\nTS_FAIL = {}   # LICENSE_EDIT_USER_20261226: method → status the invite calls answer with\n\n",
   1
  ],
  [
   "            return _reply(self, 200, {})\n        if method == \"POST\" and p == \"/api/v2/device/n1/device-invites\":\n",
   "            return _reply(self, 200, {})\n        if TS_FAIL.get(method) and \"device-invites\" in p:   # LICENSE_EDIT_USER_20261226\n            return _reply(self, TS_FAIL[method], {\"message\": \"refused\"})\n        if method == \"POST\" and p == \"/api/v2/device/n1/device-invites\":\n",
   1
  ],
  [
   "      \"internet, the Kite callback answers, backup timer on, a first backup reached the droplet); the welcome sheet names \"\n      \"the app address, the Kite redirect URL and IP to whitelist, the invite, the strategies as set and the support contact\",\n      all(chk.values()) and len(chk) == 8 and \"http://scalp-ravi:47321\" in w\n      and \"Redirect URL: https://scalp-ravi.tail1234.ts.net/zerodha/callback\" in w and \"IP whitelist: 203.0.113.10\" in w\n",
   "      \"internet, the Kite callback answers, backup timer on, a first backup reached the droplet); the welcome sheet names \"\n      \"the app address (its full name: a shared machine does not open by the short one), the Kite redirect URL and IP to whitelist, the invite, the strategies as set and the support contact\",\n      all(chk.values()) and len(chk) == 8 and \"- App: http://scalp-ravi.tail1234.ts.net:47321\\n\" in w and \"http://scalp-ravi:47321\" not in w\n      and \"Redirect URL: https://scalp-ravi.tail1234.ts.net/zerodha/callback\" in w and \"IP whitelist: 203.0.113.10\" in w\n",
   1
  ],
  [
   "\n# ── 0014 Re-send invite, Remove VPS, the jobs list ───────────────────\nTS_SEEN.clear()\n",
   "\n# ── 0022…0025 LICENSE_EDIT_USER_20261226: the name and the share email, corrected after the setup ──\ndef upd(**kw):\n    return status_of(lambda: server.admin_update(server.UpdateRequest(key=KEY, **kw), A))\n\n\ndef share(key, email):\n    return status_of(lambda: server.admin_onboard_share_email(key, server.OnboardText(value=email), A))\n\n\nu1 = upd(label=\"  Arjun Rao \")\nj1 = db.onboard_get(KEY)\nu2 = upd(notes=\"moved\")\nu3, u4 = upd(label=\"   \"), upd(label=\"\")\ncheck(\"TC-LICONB-0022 Edit changes the user's name on the licence, the setup and the welcome sheet; saving without a name \"\n      \"leaves it as it is; an empty name → 400; the server name and Kite redirect URL stay\",\n      u1[0] == 200 and db.get_license(KEY)[\"label\"] == \"Arjun Rao\" and j1[\"label\"] == \"Arjun Rao\"\n      and j1[\"welcome\"][\"text\"].startswith(\"Hi Arjun Rao,\") and \"for Arjun Rao\" in j1[\"welcome\"][\"html\"]\n      and u2[0] == 200 and db.get_license(KEY)[\"notes\"] == \"moved\" and u3[0] == u4[0] == 400\n      and j1[\"vps\"][\"hostname\"] == \"scalp-ravi\" and \"https://scalp-ravi.tail1234.ts.net/zerodha/callback\" in j1[\"welcome\"][\"text\"],\n      (u1, u3, j1[\"welcome\"][\"text\"]))\nwith onboard._lock:\n    onboard._threads[KEY] = threading.current_thread()\nbusy = [upd(label=\"Someone\", notes=\"lost?\"), share(KEY, \"b@example.com\"), upd(notes=\"fine\")]\nwith onboard._lock:\n    onboard._threads.pop(KEY)\ncheck(\"TC-LICONB-0023 while a setup run is in progress a new name or share email is refused (400, 'in progress') and nothing \"\n      \"is saved; an edit without them still goes through\",\n      [b[0] for b in busy] == [400, 400, 200] and \"in progress\" in busy[0][1] and db.get_license(KEY)[\"label\"] == \"Arjun Rao\"\n      and db.get_license(KEY)[\"notes\"] == \"fine\" and db.onboard_get(KEY)[\"vps\"][\"share_email\"] == \"ravi@example.com\", busy)\nTS_SEEN.clear()\ns_same = share(KEY, \"Ravi@example.com\")\nn_same = len(TS_SEEN)\nTS_FAIL[\"DELETE\"] = 500\ns_del = share(KEY, \"arjun@example.com\")\nkept = db.onboard_get(KEY)\nTS_FAIL.clear()\nTS_FAIL[\"POST\"] = 500\ns_post = share(KEY, \"arjun@example.com\")\nhalf = db.onboard_get(KEY)\nTS_FAIL.clear()\nTS_SEEN.clear()\ns_again = share(KEY, \"arjun@example.com\")\nfull = db.onboard_get(KEY)\nTS_SEEN2 = list(TS_SEEN)\nTS_FAIL[\"DELETE\"] = 404\ns_gone = share(KEY, \"third@example.com\")\nTS_FAIL.clear()\ns_bad, s_novps = share(KEY, \"not-an-email\"), share(o2[\"license\"][\"key\"], \"a@example.com\")\ns_noauth = status_of(lambda: server.admin_onboard_share_email(KEY, server.OnboardText(value=\"a@example.com\"), None))\ncheck(\"TC-LICONB-0024 a new share email withdraws the old invite and then sends one to the new address, which the welcome \"\n      \"sheet and the jobs list show; the same address does nothing; an invite already gone (404) is no obstacle; a bad \"\n      \"address or a user without a VPS → 400, no secret → 401\",\n      s_same[0] == 200 and n_same == 0 and s_again[0] == 200 and full[\"vps\"][\"share_email\"] == \"arjun@example.com\"\n      and [s[\"body\"] for s in TS_SEEN2] == [[{\"multiUse\": False, \"allowExitNode\": False, \"email\": \"arjun@example.com\"}]]\n      and \"arjun@example.com\" in full[\"welcome\"][\"text\"] and \"ravi@example.com\" not in full[\"welcome\"][\"text\"]\n      and s_gone[0] == 200 and server.admin_onboard_jobs(A)[\"jobs\"][KEY][\"share_email\"] == \"third@example.com\"\n      and s_bad[0] == s_novps[0] == 400 and s_noauth[0] == 401, (s_same, n_same, s_again, s_gone, s_bad, s_novps, s_noauth))\ncheck(\"TC-LICONB-0025 when the old invite cannot be withdrawn nothing changes and no new one is sent (502); when only the new \"\n      \"invite fails the address is saved, the answer says to press Re-send invite, and saving it again sends the invite\",\n      s_del[0] == 502 and \"nothing was changed\" in s_del[1] and kept[\"vps\"][\"share_email\"] == \"ravi@example.com\"\n      and kept[\"facts\"][\"invite\"][\"id\"] == \"inv1\" and s_post[0] == 502 and \"Re-send invite\" in s_post[1]\n      and half[\"vps\"][\"share_email\"] == \"arjun@example.com\" and not half[\"facts\"].get(\"invite\")\n      and \"NOT shared\" in half[\"steps\"][\"ts_settings\"][\"note\"] and full[\"facts\"][\"invite\"][\"id\"], (s_del, s_post, half[\"facts\"]))\n\n# ── 0014 Re-send invite, Remove VPS, the jobs list ───────────────────\ncur = db.onboard_get(KEY)[\"facts\"][\"invite\"][\"id\"]\nTS_SEEN.clear()\n",
   1
  ],
  [
   "      \"licence's run; an unknown action → 400 and a removed VPS cannot be retried\",\n      [s[\"path\"] for s in TS_SEEN[:2]] == [\"/api/v2/device-invites/inv1\", \"/api/v2/device/n1/device-invites\"]\n      and after_inv[\"id\"] == \"inv2\" and any(s[\"method\"] == \"DELETE\" and s[\"path\"].endswith(\"/inv2\") for s in TS_SEEN)\n      and any(m[\"body\"] == {\"membership\": \"out\"} for m in MON_SEEN) and st6[\"status\"] == \"removed\"\n",
   "      \"licence's run; an unknown action → 400 and a removed VPS cannot be retried\",\n      [s[\"path\"] for s in TS_SEEN[:2]] == [f\"/api/v2/device-invites/{cur}\", \"/api/v2/device/n1/device-invites\"]\n      and after_inv[\"id\"] != cur and any(s[\"method\"] == \"DELETE\" and s[\"path\"].endswith(\"/\" + after_inv[\"id\"]) for s in TS_SEEN)\n      and any(m[\"body\"] == {\"membership\": \"out\"} for m in MON_SEEN) and st6[\"status\"] == \"removed\"\n",
   1
  ]
 ],
 "license_server/test_admin_form_buttons.py": [
  [
   "# The behaviour cases run the page's own functions in node against a stub DOM.\n#   python3 license_server/test_admin_form_buttons.py      (from the repo root)\n",
   "# The behaviour cases run the page's own functions in node against a stub DOM.\n# ── LICENSE_EDIT_USER_20261226 ── (DEF-324) Edit saves the name and the Tailscale share email: TC-LICADM-0010…0011\n#   python3 license_server/test_admin_form_buttons.py      (from the repo root)\n",
   1
  ],
  [
   "oc, oe, sf = fn(\"openCreate\"), fn(\"openEdit\"), fn(\"submitForm\")\ncheck(\"TC-LICADM-0006 opening New License and opening Edit both show the Create/Save button again\",\n",
   "oc, oe, sf = fn(\"openCreate\"), fn(\"openEdit\"), fn(\"submitForm\")\nsh = [fn(\"shareOf\"), fn(\"shareChange\")]   # LICENSE_EDIT_USER_20261226\ncheck(\"TC-LICADM-0006 opening New License and opening Edit both show the Create/Save button again\",\n",
   1
  ],
  [
   "const calls = [];\nasync function call(path, body) { calls.push([path, body]); return {license: {key: \"SCLP-NEW-0002\"}}; }\nconst onbReset = () => {}, onbHide = () => {}, onbVpsBody = () => null, onbAfterCreate = () => {};   // ── VPS_ONBOARD_20261215 ──\n",
   "const calls = [];\nlet failShare = false;\nasync function call(path, body) {\n  calls.push([path, body]);\n  if (path.endsWith(\"/share_email\")) { if (failShare) throw new Error(\"HTTP 502\"); return {facts: {invite: {id: \"i2\"}}}; }\n  return {license: {key: \"SCLP-NEW-0002\"}};\n}\nlet editShare = null, onbJobs = {}, asked = [], yes = true;   // ── LICENSE_EDIT_USER_20261226 ──\nglobalThis.confirm = m => { asked.push(m); return yes; };\nconst onbReset = () => {}, onbHide = () => {}, onbVpsBody = () => null, onbAfterCreate = () => {};   // ── VPS_ONBOARD_20261215 ──\n",
   1
  ],
  [
   "  out.createAgain = {go: el(\"formGo\").style.display, text: el(\"formGo\").textContent};\n  console.log(JSON.stringify(out));\n",
   "  out.createAgain = {go: el(\"formGo\").style.display, text: el(\"formGo\").textContent};\n  // ── LICENSE_EDIT_USER_20261226 ── the name and the share email\n  const K = \"SCLP-TEST-0001\", save = async () => { calls.length = 0; asked.length = 0; await submitForm();\n    return {calls: calls.map(c => [c[0], c[1].label, c[1].value]), asked: asked.length, err: el(\"formErr\").textContent, form: el(\"form\").style.display}; };\n  out.shareHiddenCreate = el(\"fShareWrap\").style.display;\n  openEdit(K); out.shareNoVps = el(\"fShareWrap\").style.display;\n  el(\"fLabel\").value = \" Ravi Kumar \"; out.renamed = await save();\n  openEdit(K); el(\"fLabel\").value = \" \"; out.noName = await save();\n  onbJobs[K] = {vps: true, removed: false, share_email: \"old@x.io\"};\n  openEdit(K); out.shareShown = [el(\"fShareWrap\").style.display, el(\"fShareEmail\").value];\n  out.same = await save();\n  openEdit(K); el(\"fShareEmail\").value = \"new@x.io\"; yes = false; out.declined = await save();\n  yes = true; out.changed = await save();\n  openEdit(K); el(\"fShareEmail\").value = \"\"; out.emptied = await save();\n  openEdit(K); el(\"fShareEmail\").value = \"new@x.io\"; failShare = true; out.failed = await save();\n  console.log(JSON.stringify(out));\n",
   1
  ],
  [
   "else:\n    js = HARNESS.replace(\"__FUNCS__\", \"\\n\".join([oc, oe, sf]))\n    f = Path(tempfile.mkdtemp(prefix=\"licadm_form_\")) / \"h.js\"\n",
   "else:\n    js = HARNESS.replace(\"__FUNCS__\", \"\\n\".join([oc, oe, sf] + sh))\n    f = Path(tempfile.mkdtemp(prefix=\"licadm_form_\")) / \"h.js\"\n",
   1
  ],
  [
   "          out.get(\"createAgain\") == {\"go\": \"\", \"text\": \"Create\"}, (out, r.stderr[-300:]))\n\n",
   "          out.get(\"createAgain\") == {\"go\": \"\", \"text\": \"Create\"}, (out, r.stderr[-300:]))\n    U = \"/admin/update\"\n    check(\"TC-LICADM-0010 Edit saves a changed name (trimmed) with the rest; an unchanged name is not sent; an empty name is \"\n          \"refused in the form and nothing is sent\",\n          out.get(\"renamed\", {}).get(\"calls\") == [[U, \"Ravi Kumar\", None]] and out[\"renamed\"][\"form\"] == \"none\"\n          and out[\"noName\"][\"calls\"] == [] and out[\"noName\"][\"err\"] and out[\"same\"][\"calls\"] == [[U, None, None]],\n          (out, r.stderr[-300:]))\n    S = \"/admin/onboard/SCLP-TEST-0001/share_email\"\n    check(\"TC-LICADM-0011 the Tailscale email shows in Edit only for a user with a VPS, filled with the address in use; a new \"\n          \"address asks first and is then sent; saying no, or emptying it, sends nothing; when the invite fails the form stays \"\n          \"open and says the rest is saved\",\n          out.get(\"shareHiddenCreate\") == \"none\" and out[\"shareNoVps\"] == \"none\" and out[\"shareShown\"] == [\"\", \"old@x.io\"]\n          and out[\"same\"][\"asked\"] == 0 and out[\"declined\"][\"calls\"] == [] and out[\"declined\"][\"asked\"] == 1\n          and out[\"changed\"][\"calls\"] == [[U, None, None], [S, None, \"new@x.io\"]] and out[\"changed\"][\"form\"] == \"none\"\n          and out[\"emptied\"][\"calls\"] == [] and \"Remove VPS\" in out[\"emptied\"][\"err\"]\n          and out[\"failed\"][\"form\"] == \"flex\" and \"The rest is saved\" in out[\"failed\"][\"err\"], (out, r.stderr[-300:]))\n\n",
   1
  ]
 ]
}

NEW_FILES = {}

args = sys.argv[1:]
_known = {'--repo', '--skip-tests', '--rollback', '--force'}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i and args[i - 1] == '--repo')]
if _bad:
    print("unknown option: " + " ".join(_bad) + "\n" + __doc__)
    sys.exit(2)


def say(m):
    print(m, flush=True)


def die(m):
    say("✗ " + m)
    sys.exit(1)


repo = os.getcwd()
if "--repo" in args:
    repo = os.path.abspath(args[args.index("--repo") + 1])
if not os.path.isdir(os.path.join(repo, "backend")) or not os.path.isdir(os.path.join(repo, "monitor_server")):
    die(f"{repo} is not the scalp-app repo — pass --repo PATH")
say(f"repo: {repo}\nfence: {FENCE}")


def rp(rel):
    return os.path.join(repo, rel)


def read(rel):
    with open(rp(rel), encoding="utf-8") as f:
        return f.read()


def write(rel, s):
    os.makedirs(os.path.dirname(rp(rel)), exist_ok=True)
    with open(rp(rel), "w", encoding="utf-8", newline="\n") as f:
        f.write(s)


def bak(rel):
    return rp(rel) + f".bak-{FENCE}"


def mirror(rel, s):
    """The desktop build copy (git-ignored), when that tree exists."""
    for src, dst in BUILD_COPIES.items():
        if rel.startswith(src) and os.path.isdir(rp(dst)):
            write(dst + rel[len(src):], s)


TARGETS = sorted(set(EDITS) | set(SPANS))

if "--rollback" in args:
    n = 0
    for rel in TARGETS:
        if os.path.exists(bak(rel)):
            shutil.move(bak(rel), rp(rel))
            mirror(rel, read(rel))
            n += 1
    for rel in NEW_FILES:
        if os.path.exists(rp(rel)):
            os.remove(rp(rel))
            n += 1
    say(f"rolled back {n} file(s)")
    sys.exit(0)

if PARENT and PARENT not in read(PARENT_FILE):
    die(f"parent fence {PARENT} not found in {PARENT_FILE}")
if all(FENCE in read(rel) for rel in TARGETS) and all(os.path.exists(rp(rel)) for rel in NEW_FILES):
    say("already applied — nothing to do")
    sys.exit(0)
st = subprocess.run(["git", "status", "--porcelain", "--"] + TARGETS + list(NEW_FILES), cwd=repo, capture_output=True, text=True).stdout
dirty = [ln for ln in st.splitlines() if ln[:2].strip() and ln[:2] != "??"]
if dirty and "--force" not in args:
    die("uncommitted changes in a target file (an M is a stop sign):\n" + "\n".join(dirty) + "\n  commit or stash them, or --force")
for rel, spans in SPANS.items():
    s = read(rel)
    if FENCE in s:
        continue
    for start, end, _new in spans:
        if s.count(start) != 1 or s.count(end) != 1 or s.index(start) > s.index(end):
            die(f"{rel}: the block to replace is not where expected ({s.count(start)} start / {s.count(end)} end markers)")
for rel, eds in EDITS.items():
    s = read(rel)
    for old, new, count in eds:
        if new in s:
            continue
        if s.count(old) != count:
            die(f"{rel}: expected {count} occurrence(s) of an anchor, found {s.count(old)}:\n{old[:200]}")
say("preflight ok")

for rel in TARGETS:
    s = read(rel)
    if not os.path.exists(bak(rel)):
        shutil.copy2(rp(rel), bak(rel))
    if rel in SPANS and FENCE not in s:
        for start, end, new in SPANS[rel]:
            a, b = s.index(start), s.index(end)
            s = s[:a] + new + s[b:]
    for old, new, count in EDITS.get(rel, []):
        if new not in s:
            s = s.replace(old, new)
    write(rel, s)
    mirror(rel, s)
    say(f"  ✓ {rel}")
for rel, content in NEW_FILES.items():
    write(rel, content)
    mirror(rel, content)
    if rel.startswith("scripts/"):
        os.chmod(rp(rel), 0o755)
    say(f"  ✓ {rel} (new)")

if "--skip-tests" not in args:
    home = tempfile.mkdtemp(prefix="apply_" + FENCE.lower() + "_home_")
    env = dict(os.environ, HOME=home, USERPROFILE=home, SCALP_TEST_MODE="1", TMPDIR=home)
    failed = []
    for cwd, cmd in TESTS:
        say(f"  test {' '.join(cmd)}  (in {cwd})")
        env["PYTHONPATH"] = rp(cwd)
        r = subprocess.run([sys.executable if c == "python3" else c for c in cmd], cwd=rp(cwd), env=env,
                           capture_output=True, text=True, timeout=1200)
        if r.returncode != 0:
            failed.append(" ".join(cmd))
            say(r.stdout[-4000:] + r.stderr[-2000:])
    shutil.rmtree(home, ignore_errors=True)
    if failed:
        die("tests failed: " + ", ".join(failed) + "  (files are patched; --rollback undoes)")
    say("tests passed")

say(f"\n✓ {FENCE} applied.")
