"""
AquaSync AI -- laptop server for the merged dashboard.

    python server.py                 # auto: real pumps if the ESP32 answers, else laptop demo
    python server.py --mode hil      # hardware-in-the-loop (recommended for the symposium)
    python server.py --mode demo     # laptop only, no hardware
    python server.py --mode live     # real ESP32 data (when the pH sensor works)
Then open  http://localhost:8000

MODES
  demo : the tank and its pH are simulated on the laptop (tanksim.py).
  hil  : hardware-in-the-loop. pH is simulated (the probe is broken) but every dose
         the controller decides on is sent to the ESP32 as a manual command, so the
         REAL acid/base pumps pulse and the REAL aerator follows the simulated
         turbidity. Emergency stop is forwarded to the ESP32. The ESP32's own safety
         (90 s/h dose limit, e-stop) still has the final say over the hardware.
  live : the dashboard shows the ESP32's own data; the AI analyses it.

The server speaks the SAME API as the ESP32 (/api/state, /api/log, /api/history,
/api/cmd), so your dashboard works unchanged, plus /api/ai for the AI panels.
No extra packages: Python standard library + numpy/scikit-learn for the AI.
"""
import argparse
import json
import os
import queue
import socket
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import config
from ai_engine import AIEngine
from tanksim import TankSim

HERE = os.path.dirname(os.path.abspath(__file__))
DASHBOARD = os.path.join(HERE, "web", "dashboard.html")
EVIDENCE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "evidence")


SETTINGS_FILE = os.path.join(HERE, "local_settings.json")   # stays on this laptop (git-ignored)


def load_settings():
    """Private per-laptop settings, e.g. {"ntfy_topic": "..."}; missing file = defaults."""
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def load_evidence():
    """Offline results on public real-world datasets (made by analysis/*.py). Read-only."""
    def rd(name):
        try:
            with open(os.path.join(EVIDENCE_DIR, name), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return None
    g9, g2, ism = rd("gecco_results.json"), rd("gecco2_results.json"), rd("ismailia_results.json")
    if not (g9 and g2 and ism):
        return {"available": False}
    pick = lambda r: {k: r["test"][k] for k in ("events_detected", "events", "false_alarms_per_day", "f1")}
    b = ism["final_BOD5_eff_over_50_pct"]
    return {
        "available": True,
        "gecco": {"days": g9["AquaSync AI"]["test"]["days"],
                  "rows": [dict(label="AI, 9 sensors", **pick(g9["AquaSync AI"])),
                           dict(label="AI, pH + turbidity (prototype sensors)", **pick(g2["AquaSync AI"])),
                           dict(label="Fixed pH alarm (no AI)", **pick(g9["Fixed limits, pH only"]))]},
        "ismailia": {"days": ism["days"], "unusual": ism["anomalous_days"],
                     "bod_unusual_pct": b["anomalous_days"], "bod_normal_pct": b["normal_days"], "bod_p": ism.get("bod_fisher_p"),
                     "drivers": ism["drivers_of_anomalous_days"]},
        "charts": sorted(os.listdir(os.path.join(EVIDENCE_DIR, "charts"))),
    }


# ====================================================================== ESP32 link
class ESP32Link:
    """Talks to the real ESP32 over its existing HTTP API (no firmware changes)."""

    def __init__(self, base_url, hil):
        self.url = base_url.rstrip("/")
        # where to look if the ESP32 is not at the configured address (e.g. both on the phone hotspot)
        extra = load_settings().get("esp32_url")
        self.candidates = list(dict.fromkeys(u.rstrip("/") for u in
                                             [self.url, extra or self.url, "http://aquasync.local", "http://192.168.4.1"]))
        self.misses = 0
        self.hil = hil
        self.q = queue.Queue()
        self.last_log_id = 0
        self.status = {"enabled": True, "reachable": False, "url": self.url, "mode": "",
                       "acid": False, "base": False, "aerPct": 0, "pumpS": 0, "pumpLimit": 90,
                       "estop": False, "sensorFault": False, "cmds_sent": 0, "refused": 0,
                       "last_cmd": "", "last_msg": "", "last_seen": None}
        threading.Thread(target=self._sender, daemon=True).start()
        threading.Thread(target=self._poller, daemon=True).start()

    def get(self, path, params=None, timeout=3):
        url = self.url + path + ("?" + urllib.parse.urlencode(params) if params else "")
        try:
            with urllib.request.urlopen(url, timeout=timeout) as r:
                return json.loads(r.read().decode())
        except Exception:
            return None

    def _find(self):
        """Try the known addresses, then scan this laptop's own network (phone hotspots are small)."""
        tried = [u for u in self.candidates if u != self.url]
        for u in tried:
            if esp32_answers(u):
                return self._use(u)
        for ip in lan_ips():
            parts = ip.split(".")
            if len(parts) != 4 or ip.startswith("127."):
                continue
            base = ".".join(parts[:3])
            hosts = [f"http://{base}.{i}" for i in range(1, 255) if f"{base}.{i}" != ip]
            found = []
            def probe(u):
                if not found and esp32_answers(u, timeout=0.6):
                    found.append(u)
            ts = [threading.Thread(target=probe, args=(u,), daemon=True) for u in hosts]
            for i in range(0, len(ts), 64):                  # 64 at a time, about 3 s per batch
                for t in ts[i:i + 64]: t.start()
                for t in ts[i:i + 64]: t.join()
                if found:
                    return self._use(found[0])

    def _use(self, url):
        # name lookups of aquasync.local can take seconds on Windows: resolve once, then use the IP
        try:
            host = urllib.parse.urlparse(url).hostname
            ip = socket.gethostbyname(host)
            if ip != host:
                url = url.replace(host, ip, 1)
        except OSError:
            pass
        print(f"ESP32 found at {url}", flush=True)
        self.url = url; self.status["url"] = url; self.misses = 0

    def send(self, params, note):
        self.q.put((params, note))

    def _sender(self):
        while True:
            params, note = self.q.get()
            ok = self.get("/api/cmd", params) is not None
            self.status["cmds_sent"] += 1
            self.status["last_cmd"] = note + ("" if ok else "  (no reply)")

    def _poller(self):
        while True:
            st = self.get("/api/state", timeout=2)
            if st:
                s = self.status
                s.update(reachable=True, last_seen=time.time(), mode="auto" if st.get("auto") else "manual",
                         acid=st.get("acid", False), base=st.get("base", False),
                         aerPct=st.get("aerPct", 0), pumpS=st.get("pumpS", 0),
                         pumpLimit=st.get("pumpLimit", 90), estop=st.get("estop", False),
                         sensorFault=st.get("sensorFault", False))
                if self.hil and st.get("auto"):
                    self.send({"mode": "manual"}, "switch ESP32 to manual (laptop drives the pumps)")
                logs = self.get("/api/log", {"since": self.last_log_id}) or []
                for l in logs:
                    self.last_log_id = max(self.last_log_id, l.get("id", 0))
                    m = l.get("m", "")
                    if "refused" in m:
                        s["refused"] += 1
                        s["last_msg"] = "ESP32: " + m
                    elif "FAULT" in m or "EMERGENCY" in m or "Manual" in m:
                        s["last_msg"] = "ESP32: " + m
            else:
                self.status["reachable"] = False
                self.misses += 1
                if self.misses in (2, 10) or self.misses % 30 == 0:   # look elsewhere now and then
                    self._find()
            time.sleep(2)


# ====================================================================== data sources
class SimSource:
    """Laptop tank (demo), optionally driving the real pumps (hil)."""

    def __init__(self, link=None, pulse_scale=1.0):
        self.sim = TankSim()
        self.pulse_scale = pulse_scale
        self.lock = threading.Lock()
        self.link = link
        self.last_aer = -100
        self.last_estop = False
        if link:
            link.send({"mode": "manual"}, "switch ESP32 to manual (laptop drives the pumps)")

    def step(self, dt):
        with self.lock:
            self.sim.step(dt)
            events, self.sim.events = self.sim.events, []
            aer, estop = self.sim.aer_pct, self.sim.estop
        if self.link:
            for kind, (pump, secs) in events:
                # pulse_scale < 1 shortens the REAL pulse (still clearly visible) to save
                # reagent and the ESP32's own 90 s/hour dose budget during long demos
                real = max(0.4, round(secs * self.pulse_scale, 1))
                note = f"{pump} pump {real:.1f} s" + ("" if real == secs else f" (simulated {secs:.1f} s)")
                self.link.send({"dose": pump, "s": real}, note)
            if estop != self.last_estop:
                self.link.send({"estop": 1 if estop else 0},
                               "EMERGENCY STOP" if estop else "release emergency stop")
                self.last_estop = estop
            if abs(aer - self.last_aer) >= 5:
                self.link.send({"aer": aer}, f"aerator {aer}%")
                self.last_aer = aer

    def state(self):
        with self.lock:
            return self.sim.state_json()

    def log(self, since):
        with self.lock:
            return self.sim.log_since(since)

    def cmd(self, q):
        with self.lock:
            self.sim.cmd(q)
            return self.sim.state_json()


class LiveSource:
    """Real ESP32 data; commands and logs are passed straight through."""

    def __init__(self, link):
        self.link = link
        self.cache = {}

    def step(self, dt):
        pass

    def state(self):
        st = self.link.get("/api/state", timeout=2)
        if st:
            self.cache = st
        return dict(self.cache)

    def log(self, since):
        return self.link.get("/api/log", {"since": since}) or []

    def cmd(self, q):
        return self.link.get("/api/cmd", q) or self.cache


# ====================================================================== app
class App:
    def __init__(self, mode, esp32_url, pulse_scale=1.0):
        self.mode = mode
        self.ai = AIEngine()
        print("Training the AI on normal operation ...", flush=True)
        t0 = time.time()
        self.ai.fit_on_simulation()
        print(f"  done in {time.time() - t0:.1f}s ({self.ai.trained_on})")
        self.link = ESP32Link(esp32_url, hil=(mode == "hil")) if mode in ("hil", "live") else None
        self.src = LiveSource(self.link) if mode == "live" else SimSource(self.link, pulse_scale)
        if self.link:
            self.link.status["pulse_scale"] = pulse_scale
        self.hist = deque(maxlen=300)
        self.started = time.time()
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        nxt = time.time()
        tick = 0
        while True:
            self.src.step(0.2)
            tick += 1
            if tick % 5 == 0:                       # once per second
                st = self.src.state()
                if st:
                    self.ai.update(st, time.time())
                    self.hist.append(0.0 if st.get("sensorFault") else st.get("ph", 0.0))
            nxt += 0.2
            time.sleep(max(0.0, nxt - time.time()))

    def state(self):
        st = self.src.state()
        st["source"] = self.mode
        st["hw"] = self.link.status if self.link else {"enabled": False}
        if self.mode in ("demo", "hil"):
            st["test"] = True
        return st


APP = None


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):          # keep the console quiet
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _route(self):
        u = urllib.parse.urlparse(self.path)
        q = {k: v[-1] for k, v in urllib.parse.parse_qs(u.query).items()}
        p = u.path
        if p in ("/", "/index.html"):
            with open(DASHBOARD, "rb") as f:
                body = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif p == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
        elif p == "/api/state":
            self._json(APP.state())
        elif p == "/api/log":
            self._json(APP.src.log(int(q.get("since", 0) or 0)))
        elif p == "/api/history":
            self._json({"ph": list(APP.hist)})
        elif p == "/api/cmd":
            APP.src.cmd(q)
            self._json(APP.state())
        elif p == "/api/ai":
            snap = APP.ai.snapshot()
            snap["mode"] = APP.mode
            self._json(snap)
        elif p == "/api/ai/learn":
            ok, msg = APP.ai.learn_normal()
            self._json({"ok": ok, "msg": msg})
        elif p == "/api/settings":
            st = load_settings()
            self._json({"ntfy_topic": st.get("ntfy_topic") or None,
                        "push_default": bool(st.get("push_default", True))})
        elif p == "/api/evidence":
            self._json(load_evidence())
        elif p.startswith("/evidence/") and p.endswith(".png"):
            name = os.path.basename(p)                       # no paths: only files in evidence/charts
            fp = os.path.join(EVIDENCE_DIR, "charts", name)
            if os.path.isfile(fp):
                with open(fp, "rb") as f:
                    body = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                self._json({"error": "not found"}, 404)
        elif p == "/api/ai/reset":
            APP.ai.reset_history()
            self._json({"ok": True})
        else:
            self._json({"error": "not found"}, 404)

    do_GET = _route
    do_POST = _route


def esp32_answers(url, timeout=2):
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/api/state", timeout=timeout) as r:
            return "ph" in json.loads(r.read().decode())
    except Exception:
        return False


def lan_ips():
    ips = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("192.168.4.1", 80))          # no packet is sent; just picks the interface
        ips.add(s.getsockname()[0])
        s.close()
    except Exception:
        pass
    return sorted(ip for ip in ips if not ip.startswith("127."))


def main():
    global APP
    ap = argparse.ArgumentParser(description="AquaSync AI laptop server")
    ap.add_argument("--mode", choices=["auto", "demo", "hil", "live"], default="auto")
    ap.add_argument("--esp32", default=config.ESP32_BASE_URL)
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--open", action="store_true",
                    help="open the dashboard in the browser once the server is ready")
    ap.add_argument("--pulse-scale", type=float, default=1.0,
                    help="hil only: real pulse = simulated pulse x this (e.g. 0.3 for long demos)")
    a = ap.parse_args()

    mode = a.mode
    if mode == "auto":
        probe = esp32_answers(a.esp32)
        mode = "hil" if probe else "demo"
        print(f"ESP32 at {a.esp32}: {'found -> hardware-in-the-loop' if probe else 'not found -> laptop demo'}")
    APP = App(mode, a.esp32, max(0.1, min(1.0, a.pulse_scale)))

    srv = ThreadingHTTPServer(("0.0.0.0", a.port), Handler)
    print(f"\nAquaSync AI dashboard running in {mode.upper()} mode")
    print(f"  on this laptop : http://localhost:{a.port}")
    for ip in lan_ips():
        print(f"  on a phone     : http://{ip}:{a.port}   (same Wi-Fi)")
    print("Press Ctrl+C to stop.\n")
    if a.open:      # only now: the server is already listening, so the page loads first time
        threading.Timer(0.5, webbrowser.open, args=(f"http://localhost:{a.port}",)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        if APP.link and mode == "hil":
            APP.link.get("/api/cmd", {"aer": 0})        # leave the hardware quiet
        print("Stopped.")


if __name__ == "__main__":
    main()
