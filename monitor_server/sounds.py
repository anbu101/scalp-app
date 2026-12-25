"""
monitor_server/sounds.py — ── FLEET_SOUNDS_20261217 ── (TD-265)

Alert sounds for the Fleet Monitor, on the website and on the app's Fleet page (Anbu 17 Dec: "Different sounds for
Positive Exits, Negative Exits, Entries, Critical alerts. No sound alert needed for wings as mostly they will be
closed negative").

Four sounds, one per kind of event, from what the fleet's machines send (LIVE only, as everything here):

  entry     a TRADE_ENTRY or GROUP_ENTRY (a basket is one entry, one sound)
  win       a TRADE_EXIT or GROUP_EXIT whose P&L is above zero (a basket's own P&L, else its legs' sum)
  loss      an exit whose P&L is zero, below zero, or not known
  critical  a CRITICAL or ORDER_REJECTED (not the "info" ones, such as the 15:51 parity report), a SYSTEM_ALERT of
            severity error, and a machine going offline in market hours (the watcher's offline notice)

  No sound for a wing: an Iron Condor's (IC_*) legs L3 / L4 and their re-entries (L3A …), entered or closed on
  their own, or a basket of only those legs. Velvet's and Timberwolf's wings close inside the main exit (one
  event with the spread's P&L), so they never sound on their own. Only machines in the fleet; no sound for an event
  that happened more than STALE_S before it is read (a machine catching up after being offline).

feed(after, t, now) is what both doors answer (GET /api/v1/sounds with the website's session, GET /api/v1/app/sounds
with the app's Bearer token): the events after event id `after` and the offline notices after time `t`. Without a
cursor (a page just opened) it gives the cursor only, so opening a page never replays the day.

The tones are Web Audio oscillators: no audio file to fetch, nothing the page's CSP must allow. TONES is the one
recipe; WEB_JS (the website) and the app's frontend/src/pages/fleetSoundKit.js play it the same way (a
test checks the app's copy is the same). The choice of sounds is kept per browser (localStorage "fleetSounds").
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional

import store
import strategies

STALE_S = 180          # an event older than this when read makes no sound
MAX_ROWS = 200         # events read per ask; the next ask goes on from the last one read
ENTRY_KINDS = ("TRADE_ENTRY", "GROUP_ENTRY")
EXIT_KINDS = ("TRADE_EXIT", "GROUP_EXIT")
ALERT_KINDS = ("CRITICAL", "ORDER_REJECTED", "SYSTEM_ALERT")
SOUND_KINDS = ENTRY_KINDS + EXIT_KINDS + ALERT_KINDS
ORDER = ("critical", "loss", "win", "entry")     # when several kinds arrive together, played in this order
NAMES = {"entry": "Entries", "win": "Positive exits", "loss": "Negative exits", "critical": "Critical alerts"}

# [frequency Hz, length s, wave, start ms, loudness]
TONES: Dict[str, List[list]] = {
    "entry": [[587.33, 0.11, "triangle", 0, 0.32], [880, 0.18, "triangle", 120, 0.32]],
    "win": [[523.25, 0.09, "sine", 0, 0.3], [659.25, 0.09, "sine", 90, 0.3], [783.99, 0.09, "sine", 180, 0.3],
            [1046.5, 0.32, "sine", 270, 0.32]],
    "loss": [[392, 0.2, "triangle", 0, 0.34], [329.63, 0.2, "triangle", 210, 0.34], [261.63, 0.42, "triangle", 420, 0.34]],
    "critical": [[880, 0.15, "square", 0, 0.16], [660, 0.15, "square", 170, 0.16], [880, 0.15, "square", 340, 0.16],
                 [660, 0.15, "square", 510, 0.16], [880, 0.15, "square", 680, 0.16], [660, 0.22, "square", 850, 0.16]],
}

_WING = re.compile(r"^L[34][A-Z]*$")


def _f(v: Any) -> Optional[float]:
    try:
        return None if v is None or v == "" else float(v)
    except Exception:
        return None


def is_wing(kind: str, strategy_id: Any, data: Dict[str, Any]) -> bool:
    """An Iron Condor's wing leg (L3 / L4, or its re-entry), or a basket of nothing but wings."""
    if not str(strategy_id or "").upper().startswith("IC_"):
        return False
    d = data if isinstance(data, dict) else {}
    if kind in ("TRADE_ENTRY", "TRADE_EXIT"):
        return bool(_WING.match(str(d.get("side") or "").strip().upper()))
    legs = [lg for lg in (d.get("legs") or []) if isinstance(lg, dict)]
    return bool(legs) and all(_WING.match(str(lg.get("leg_id") or "").strip().upper()) for lg in legs)


def exit_pnl(kind: str, data: Dict[str, Any]) -> Optional[float]:
    """The exit's P&L as the machine sent it; a basket without one: the sum of its legs' (None when none has one)."""
    d = data if isinstance(data, dict) else {}
    p = _f(d.get("pnl"))
    if p is None and kind == "GROUP_EXIT":
        vals = [_f(lg.get("pnl")) for lg in (d.get("legs") or []) if isinstance(lg, dict)]
        vals = [v for v in vals if v is not None]
        p = sum(vals) if vals else None
    return p


def classify(kind: str, strategy_id: Any, severity: Any, data: Dict[str, Any]) -> Optional[str]:
    """'entry' | 'win' | 'loss' | 'critical', or None (no sound)."""
    sev = str(severity or "").strip().lower()
    if kind in ("CRITICAL", "ORDER_REJECTED"):
        return None if sev == "info" else "critical"
    if kind == "SYSTEM_ALERT":
        return "critical" if sev in ("error", "critical") else None
    if kind in ENTRY_KINDS + EXIT_KINDS:
        if is_wing(kind, strategy_id, data):
            return None
        if kind in ENTRY_KINDS:
            return "entry"
        p = exit_pnl(kind, data)
        return "win" if p is not None and p > 0 else "loss"
    return None


def _int(v: Any) -> Optional[int]:
    try:
        n = int(str(v).strip())
        return n if n >= 0 else None
    except Exception:
        return None


def _num(v: Any) -> Optional[float]:
    try:
        x = float(str(v).strip())
        return x if x == x and x >= 0 else None
    except Exception:
        return None


def _text(s: Any) -> str:
    t = str(s or "").strip().splitlines()
    return (t[0] if t else "")[:160]


def feed(after: Any, t: Any, now: float) -> Dict[str, Any]:
    """{"ok", "after", "t", "sounds": [{"id", "sound", "ts", "key", "machine", "text"}]}; no cursor → the cursor only."""
    with store.conn() as c:
        last = int(c.execute("SELECT COALESCE(MAX(id), 0) FROM events").fetchone()[0] or 0)
    a, since = _int(after), _num(t)
    if a is None or since is None:
        return {"ok": True, "after": last, "t": now, "sounds": []}
    if a > last:                                     # a cursor from before the database was replaced
        return {"ok": True, "after": last, "t": now, "sounds": []}
    labels = {d["key"]: str(d.get("label") or d["key"]) for d in store.devices()}
    marks = ",".join("?" * len(SOUND_KINDS))
    rows = store._rows(f"SELECT id, device_key, ts, kind, strategy_id, severity, summary, data FROM events"
                       f" WHERE id>? AND kind IN ({marks}) AND {store.IN_FLEET} ORDER BY id LIMIT ?",
                       (a, *SOUND_KINDS, MAX_ROWS))
    out: List[Dict[str, Any]] = []
    for r in rows:
        if now - float(r["ts"] or 0) > STALE_S:
            continue
        try:
            data = json.loads(r["data"] or "{}")
        except Exception:
            data = {}
        snd = classify(r["kind"], r["strategy_id"], r["severity"], data)
        if snd:
            out.append({"id": f"e{r['id']}", "sound": snd, "ts": r["ts"], "key": r["device_key"],
                        "machine": labels.get(r["device_key"], r["device_key"]), "text": strategies.say(_text(r["summary"]))})   # ── UI_FLEET_20261225 ── (TD-358) shown in the ♪ panel
    nxt = rows[-1]["id"] if len(rows) >= MAX_ROWS else last
    try:
        with store.conn() as c:
            offl = c.execute("SELECT key, ts FROM notices WHERE key LIKE 'offline:%' AND ts>? AND ts>=? ORDER BY ts",
                             (since, now - STALE_S)).fetchall()
    except Exception:
        offl = []
    for k, ts in offl:
        dk = str(k)[len("offline:"):]
        if dk not in labels:
            continue
        out.append({"id": f"o{dk}:{int(ts)}", "sound": "critical", "ts": ts, "key": dk, "machine": labels[dk],
                    "text": "Offline: no check-in for 3 minutes in market hours"})
    return {"ok": True, "after": max(a, int(nxt)), "t": now, "sounds": out}


# ── the website: the header's ♪ button, its panel and the player (pages.layout draws the button and panel) ──────────
def panel_html() -> str:
    rows = "".join(
        f'<label class="sndr"><input type="checkbox" data-snd="{k}"><span>{NAMES[k]}</span>'
        f'<button type="button" class="sndtest" data-test="{k}">▶ Test</button></label>' for k in ("entry", "win", "loss", "critical"))
    return ('<div class="sndw"><button type="button" class="snd" id="snd" aria-haspopup="true" aria-expanded="false"'
            ' title="Sounds">♪</button><div class="sndp" id="sndp" hidden><b>Sounds in this browser</b>'
            '<label class="sndr all"><input type="checkbox" id="sndon"><span>Play sounds</span></label>'
            f'{rows}<p class="sndn" id="sndn"></p><p class="sndn">Wings make no sound. LIVE trades of the fleet\'s machines '
            'only. Kept in this browser.</p></div></div><div class="sndt" id="sndt" aria-live="polite"></div>')


WEB_CSS = (
    ".sndw{position:relative;margin-left:12px}.top:not(:has(.live)) .sndw{margin-left:auto}"
    ".top:not(:has(.live)) .who{margin-left:12px}"
    ".snd{width:34px;height:30px;padding:0;margin:0;font-size:16px;line-height:1;border-radius:6px}"
    ".snd.off{color:var(--dim);text-decoration:line-through}.snd.need{color:var(--amb);border-color:var(--amb)}"
    ".sndp{position:absolute;right:0;top:calc(100% + 8px);width:290px;z-index:20;background:var(--panel);"
    "border:1px solid var(--line);border-radius:8px;padding:12px 14px;box-shadow:0 8px 24px rgba(0,0,0,.45);font-size:13px}"
    ".sndp>b{display:block;font-size:11px;letter-spacing:.08em;text-transform:uppercase;color:var(--dim);margin-bottom:8px}"
    ".sndr{display:flex;align-items:center;gap:8px;padding:5px 0;color:var(--fg);cursor:pointer}"
    ".sndr span{flex:1}.sndr.all{border-bottom:1px solid var(--line);padding-bottom:8px;margin-bottom:4px;font-weight:600}"
    ".sndr .sndtest{width:auto;margin:0;padding:3px 8px;font-size:11px}"
    ".sndn{margin:8px 0 0;font-size:11px;color:var(--dim);line-height:1.4}.sndn:empty{display:none}#sndn{color:var(--amb)}"
    ".sndt{position:fixed;right:16px;bottom:16px;z-index:30;display:flex;flex-direction:column;gap:6px;max-width:360px}"
    ".sndt div{background:var(--panel);border:1px solid var(--line);border-left:4px solid var(--dim);border-radius:6px;"
    "padding:8px 12px;font-size:12.5px;color:var(--fg);box-shadow:0 6px 18px rgba(0,0,0,.45)}"
    ".sndt div b{display:block;font-size:11px;color:var(--dim);font-weight:600}"
    ".sndt .entry{border-left-color:var(--cyan)}.sndt .win{border-left-color:var(--up)}"
    ".sndt .loss{border-left-color:var(--dn)}.sndt .critical{border-left-color:var(--amb)}"
    "@media (max-width:700px){.sndw{margin-left:8px}.sndt{left:12px;right:12px;bottom:84px;max-width:none}}"
)


def web_js() -> str:
    """The website's player: polls /api/v1/sounds every POLL_MS (also in a background tab), plays each new kind once,
    shows what it played. No '%' here: pages.APP_JS is %-formatted before this is added."""
    return ("""
(function(){/* FLEET_SOUNDS_20261217 */
var T=__TONES__,ORDER=__ORDER__,NAMES=__NAMES__,POLL=5000,GAP=1600,KEY='fleetSounds',SEEN='fleetSounds.played';
var b=document.getElementById('snd'),p=document.getElementById('sndp'),tb=document.getElementById('sndt');
if(!b||!p||!window.fetch)return;
var AC=window.AudioContext||window.webkitAudioContext,allowed=false,after=null,t=null,stopped=false;
function prefs(){var j={};try{j=JSON.parse(localStorage.getItem(KEY)||'{}')||{};}catch(e){j={};}
var o={on:j.on!==false};for(var i=0;i<ORDER.length;i++)o[ORDER[i]]=j[ORDER[i]]!==false;return o;}
function save(o){try{localStorage.setItem(KEY,JSON.stringify(o));}catch(e){}}
function probe(){if(!AC)return;try{var c=new AC();allowed=c.state==='running';c.close();}catch(e){}}
function draw(){var o=prefs();b.classList.toggle('off',!o.on);b.classList.toggle('need',o.on&&!allowed);
b.title=!AC?'This browser cannot play sounds':!o.on?'Sounds off':allowed?'Sounds on':'Sounds on: click anywhere on the page once to let this browser play them';
document.getElementById('sndon').checked=o.on;var cb=p.querySelectorAll('input[data-snd]');
for(var i=0;i<cb.length;i++){cb[i].checked=o[cb[i].getAttribute('data-snd')];cb[i].disabled=!o.on;}
document.getElementById('sndn').textContent=!AC?'This browser cannot play sounds.':(o.on&&!allowed)?'Click anywhere on the page once: browsers play sounds only after that.':'';}
function play(k){if(!AC||!T[k])return;try{var c=new AC();var go=function(){var end=0;
for(var i=0;i<T[k].length;i++){var n=T[k][i],s=c.currentTime+n[3]/1000,o=c.createOscillator(),g=c.createGain();
o.type=n[2];o.frequency.value=n[0];g.gain.setValueAtTime(0.0001,s);g.gain.exponentialRampToValueAtTime(n[4],s+0.012);
g.gain.exponentialRampToValueAtTime(0.0001,s+n[1]);o.connect(g);g.connect(c.destination);o.start(s);o.stop(s+n[1]+0.02);
end=Math.max(end,n[3]/1000+n[1]);}setTimeout(function(){try{c.close();}catch(e){}},(end+0.2)*1000);};
if(c.state==='suspended'){c.resume().then(go).catch(function(){try{c.close();}catch(e){}});}else go();}catch(e){}}
function gesture(){if(!allowed){allowed=true;draw();}}
function seen(id){var l=[];try{l=JSON.parse(localStorage.getItem(SEEN)||'[]')||[];}catch(e){l=[];}
if(l.indexOf(id)>=0)return true;l.push(id);try{localStorage.setItem(SEEN,JSON.stringify(l.slice(-80)));}catch(e){}return false;}
function toast(it){if(!tb)return;var d=document.createElement('div'),h=document.createElement('b');d.className=it.sound;
h.textContent=NAMES[it.sound]+' \\u00b7 '+(it.machine||'');d.appendChild(h);d.appendChild(document.createTextNode(it.text||''));
tb.appendChild(d);while(tb.children.length>4)tb.removeChild(tb.firstChild);setTimeout(function(){if(d.parentNode)d.parentNode.removeChild(d);},10000);}
function handle(list){var o=prefs(),kinds=[];for(var i=0;i<list.length;i++){var it=list[i];
if(!o.on||!o[it.sound]||seen(it.id))continue;toast(it);if(kinds.indexOf(it.sound)<0)kinds.push(it.sound);}
var n=0;for(var j=0;j<ORDER.length;j++){if(kinds.indexOf(ORDER[j])>=0){(function(k,w){setTimeout(function(){play(k);},w);})(ORDER[j],n*GAP);n++;}}}
function poll(){if(stopped)return;var u='/api/v1/sounds'+(after===null?'':'?after='+after+'&t='+t);
fetch(u,{credentials:'same-origin',cache:'no-store'}).then(function(r){if(r.status===401){stopped=true;return null;}return r.ok?r.json():null;})
.then(function(j){if(!j||!j.ok)return;var first=after===null;after=j.after;t=j.t;if(!first&&j.sounds&&j.sounds.length)handle(j.sounds);})
.catch(function(){});}
b.addEventListener('click',function(e){e.stopPropagation();p.hidden=!p.hidden;b.setAttribute('aria-expanded',p.hidden?'false':'true');draw();});
p.addEventListener('click',function(e){e.stopPropagation();});
document.addEventListener('click',function(){if(!p.hidden){p.hidden=true;b.setAttribute('aria-expanded','false');}});
document.getElementById('sndon').addEventListener('change',function(){var o=prefs();o.on=this.checked;save(o);draw();});
p.addEventListener('change',function(e){var k=e.target.getAttribute&&e.target.getAttribute('data-snd');if(!k)return;var o=prefs();o[k]=e.target.checked;save(o);draw();});
p.addEventListener('click',function(e){var k=e.target.getAttribute&&e.target.getAttribute('data-test');if(k){e.preventDefault();gesture();play(k);}});
['pointerdown','keydown','touchstart'].forEach(function(ev){window.addEventListener(ev,gesture,true);});
window.addEventListener('storage',function(e){if(e.key===KEY)draw();});
probe();draw();poll();setInterval(poll,POLL);
})();"""
            .replace("__TONES__", json.dumps(TONES, separators=(",", ":")))
            .replace("__ORDER__", json.dumps(list(ORDER)))
            .replace("__NAMES__", json.dumps(NAMES, separators=(",", ":"))))
