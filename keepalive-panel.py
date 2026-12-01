#!/usr/bin/env python3
import concurrent.futures, hashlib, http.cookies, http.server, json, os, shutil, socket, subprocess, threading, time, urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
CFG = json.load(open(os.path.join(BASE, "config.json"), encoding="utf-8"))
AUTH_KEY = CFG["auth_key"]
TOKEN = hashlib.sha256((AUTH_KEY + "_roy_vps_2026").encode()).hexdigest()
METRICS_LOG = "/var/log/keepalive-metrics.jsonl"
EVENTS_LOG = "/var/log/keepalive-events.jsonl"
LOCK = threading.Lock()
GEO = {"ip": "获取中...", "loc": "ORACLE CLOUD"}
LIVE = {
    "host": socket.gethostname(), "cpu": 0.0, "cores": [], "load": "0.00, 0.00, 0.00", "load1": 0.0,
    "uptime": "--", "up_days": 0, "tcp": 0, "services": {}, "procs": [],
    "mem_used": 0, "mem_total": 0, "mem_free": 0, "mem_pct": 0.0,
    "swap_used": 0, "swap_total": 0, "swap_pct": 0.0,
    "disk_used": 0.0, "disk_total": 0.0, "disk_free": 0.0, "disk_pct": 0.0,
    "net_rx_kbs": 0.0, "net_tx_kbs": 0.0, "net_rx_gb": 0.0, "net_tx_gb": 0.0,
    "cpu_60s": [0.0]*30
}
HISTORY = []

PING_NODES = [
    ("北京", "oss-cn-beijing.aliyuncs.com"), ("上海", "oss-cn-shanghai.aliyuncs.com"),
    ("广州", "oss-cn-guangzhou.aliyuncs.com"), ("香港", "s3.ap-east-1.amazonaws.com"),
    ("台北", "www.hinet.net"), ("东京", "s3.ap-northeast-1.amazonaws.com"),
    ("大阪", "s3.ap-northeast-3.amazonaws.com"), ("首尔", "s3.ap-northeast-2.amazonaws.com"),
    ("新加坡", "s3.ap-southeast-1.amazonaws.com"), ("雅加达", "s3.ap-southeast-3.amazonaws.com"),
    ("孟买", "s3.ap-south-1.amazonaws.com"), ("悉尼", "s3.ap-southeast-2.amazonaws.com"),
    ("硅谷", "s3.us-west-1.amazonaws.com"), ("俄勒冈", "s3.us-west-2.amazonaws.com"),
    ("纽约", "s3.us-east-1.amazonaws.com"), ("多伦多", "s3.ca-central-1.amazonaws.com"),
    ("圣保罗", "s3.sa-east-1.amazonaws.com"), ("伦敦", "s3.eu-west-2.amazonaws.com"),
    ("法兰克福", "s3.eu-central-1.amazonaws.com"), ("巴黎", "s3.eu-west-3.amazonaws.com"),
    ("都柏林", "s3.eu-west-1.amazonaws.com"), ("斯德哥尔摩", "s3.eu-north-1.amazonaws.com"),
    ("米兰", "s3.eu-south-1.amazonaws.com"), ("迪拜", "s3.me-central-1.amazonaws.com"),
]

def fetch_geo():
    try:
        req = urllib.request.Request("http://ip-api.com/json/?fields=query,country,city", headers={"User-Agent": "curl/7.81"})
        with urllib.request.urlopen(req, timeout=4) as r:
            d = json.loads(r.read().decode())
            GEO["ip"] = d.get("query", "Unknown")
            GEO["loc"] = f"{d.get('country','')} · {d.get('city','')}".strip(" ·").upper()
    except:
        GEO["ip"] = "公网 IP"

def read_cpus():
    res = {}
    with open("/proc/stat") as f:
        for line in f:
            if not line.startswith("cpu"): break
            p = line.split()
            v = [int(x) for x in p[1:]]
            res[p[0]] = (v[3] + v[4], sum(v))
    return res

def read_net():
    rx = tx = 0
    with open("/proc/net/dev") as f:
        for line in f.readlines()[2:]:
            if ":" not in line: continue
            iface, data = line.split(":", 1)
            if iface.strip() == "lo": continue
            c = data.split()
            rx += int(c[0]); tx += int(c[8])
    return rx, tx

def read_mem():
    m = {}
    with open("/proc/meminfo") as f:
        for line in f:
            k, v = line.split(":", 1)
            m[k] = int(v.split()[0])
    mt = m.get("MemTotal", 1); ma = m.get("MemAvailable", 0); mu = mt - ma
    st = m.get("SwapTotal", 0); sf = m.get("SwapFree", 0); su = st - sf
    return round(mu/1024), round(mt/1024), round(ma/1024), round(mu/mt*100, 1), round(su/1024), round(st/1024), (round(su/st*100, 1) if st else 0.0)

def read_uptime():
    with open("/proc/uptime") as f:
        sec = int(float(f.readline().split()[0]))
    d, r = divmod(sec, 86400); h, r = divmod(r, 3600); m, _ = divmod(r, 60)
    return (f"{d}天 {h}小时" if d else f"{h}小时 {m}分"), d

def check_extras():
    svcs = {}
    for s in ["sing-box", "sysstat", "cron"]:
        ok = subprocess.call(f"systemctl is-active --quiet {s} || pgrep -f {s} >/dev/null 2>&1", shell=True) == 0
        svcs[s] = ok
    try:
        tcp = int(subprocess.check_output("ss -t state established 2>/dev/null | wc -l", shell=True, text=True).strip()) - 1
        tcp = max(0, tcp)
    except: tcp = 0
    procs = []
    try:
        out = subprocess.check_output("ps -eo comm,%cpu,%mem --sort=-%cpu | head -n 6 | tail -n 5", shell=True, text=True).strip().splitlines()
        for line in out:
            p = line.split()
            if len(p) >= 3: procs.append({"name": p[0], "cpu": p[1], "mem": p[2]})
    except: pass
    return svcs, tcp, procs

def load_history():
    if os.path.exists(METRICS_LOG):
        with open(METRICS_LOG) as f:
            for line in f.readlines()[-360:]:
                try: HISTORY.append(json.loads(line))
                except: pass

def collector():
    load_history()
    prev_cpus = read_cpus()
    prev_rx, prev_tx = read_net()
    prev_t = time.time()
    last_save = 0
    tick = 0
    svcs, tcp, procs = check_extras()
    while True:
        time.sleep(2)
        tick += 1
        now = time.time()
        dt = max(now - prev_t, 0.1)
        cur_cpus = read_cpus()
        rx, tx = read_net()

        def calc(k):
            pi, pt = prev_cpus.get(k, (0, 1)); ci, ct = cur_cpus.get(k, (0, 1))
            return round((1.0 - (ci - pi) / max(ct - pt, 1)) * 100.0, 1)

        cpu = calc("cpu")
        cores = [calc(k) for k in sorted(cur_cpus.keys()) if k != "cpu"]
        rx_kbs = round(max(rx - prev_rx, 0) / 1024.0 / dt, 1)
        tx_kbs = round(max(tx - prev_tx, 0) / 1024.0 / dt, 1)
        prev_cpus, prev_rx, prev_tx, prev_t = cur_cpus, rx, tx, now

        if tick % 3 == 0:
            svcs, tcp, procs = check_extras()

        mu, mt, ma, mp, su, st, sp = read_mem()
        du = shutil.disk_usage("/")
        up_str, up_days = read_uptime()
        with open("/proc/loadavg") as f:
            lp = f.readline().split()[:3]
            la = " / ".join(lp); la1 = float(lp[0])

        with LOCK:
            c60 = (LIVE["cpu_60s"] + [cpu])[-30:]
            LIVE.update({
                "cpu": cpu, "cores": cores, "load": la, "load1": la1, "uptime": up_str, "up_days": up_days,
                "tcp": tcp, "services": svcs, "procs": procs,
                "mem_used": mu, "mem_total": mt, "mem_free": ma, "mem_pct": mp,
                "swap_used": su, "swap_total": st, "swap_pct": sp,
                "disk_used": round(du.used/1e9, 1), "disk_total": round(du.total/1e9, 1),
                "disk_free": round(du.free/1e9, 1), "disk_pct": round(du.used/du.total*100, 1),
                "net_rx_kbs": rx_kbs, "net_tx_kbs": tx_kbs,
                "net_rx_gb": round(rx/1073741824.0, 2), "net_tx_gb": round(tx/1073741824.0, 2),
                "cpu_60s": c60
            })
            if now - last_save >= 60 or not HISTORY:
                last_save = now
                HISTORY.append({"t": time.strftime("%H:%M"), "cpu": cpu, "mem": mp, "rx": rx_kbs, "tx": tx_kbs})
                if len(HISTORY) > 360: HISTORY.pop(0)
                try:
                    with open(METRICS_LOG, "w") as f:
                        for item in HISTORY: f.write(json.dumps(item) + "\n")
                except: pass

def tcp_ping(node):
    name, host = node
    t0 = time.perf_counter()
    try:
        s = socket.create_connection((host, 443), timeout=2.0)
        ms = round((time.perf_counter() - t0) * 1000)
        s.close()
        return {"name": name, "ms": ms}
    except:
        return {"name": name, "ms": -1}

def run_pings():
    with concurrent.futures.ThreadPoolExecutor(max_workers=24) as ex:
        return list(ex.map(tcp_ping, PING_NODES))

LOGIN_HTML = open(os.path.join(BASE, "login.html"), encoding="utf-8").read()
HTML = open(os.path.join(BASE, "index.html"), encoding="utf-8").read()

def get_data():
    cmd = "for f in /var/log/sysstat/sa[0-9]*; do [ -f \"$f\" ] && LC_ALL=C sar -u -f \"$f\" 2>/dev/null; done | awk '($2==\"all\" || $3==\"all\") && $1!=\"Average:\" {print 100 - $NF}'"
    out = subprocess.check_output(cmd, shell=True, text=True).strip().splitlines()
    vals = [float(x) for x in out if x.strip()]
    sv = sorted(vals)
    p95 = sv[min(len(sv)-1, int(len(sv)*0.95))] if sv else 0.0
    running = subprocess.call("pgrep -x stress-ng >/dev/null 2>&1", shell=True) == 0
    events = []
    if os.path.exists(EVENTS_LOG):
        with open(EVENTS_LOG) as f:
            for line in f.readlines()[-50:][::-1]:
                try: events.append(json.loads(line))
                except: pass
    with LOCK:
        return {"p95": p95, "samples": len(vals), "recent": vals[-30:], "running": running, "events": events, "live": dict(LIVE), "history": list(HISTORY), "geo": dict(GEO)}

class H(http.server.BaseHTTPRequestHandler):
    def authed(self):
        c = http.cookies.SimpleCookie(self.headers.get("Cookie", ""))
        return "roy_token" in c and c["roy_token"].value == TOKEN

    def send_json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type","application/json"); self.end_headers(); self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/api/"):
            if not self.authed(): return self.send_json(401, {"error": "unauthorized"})
            if self.path == "/api/data": return self.send_json(200, get_data())
            if self.path == "/api/ping": return self.send_json(200, run_pings())
            return self.send_json(404, {})
        body = (HTML if self.authed() else LOGIN_HTML).encode()
        self.send_response(200); self.send_header("Content-Type","text/html; charset=utf-8"); self.end_headers(); self.wfile.write(body)

    def do_POST(self):
        if self.path == "/api/login":
            n = int(self.headers.get("Content-Length", 0))
            data = json.loads(self.rfile.read(n) or b"{}")
            if data.get("key") == AUTH_KEY:
                self.send_response(200)
                self.send_header("Set-Cookie", f"roy_token={TOKEN}; Path=/; HttpOnly; Max-Age=2592000; SameSite=Lax")
                self.send_header("Content-Type", "application/json"); self.end_headers()
                self.wfile.write(b'{"ok":true}')
            else:
                self.send_json(403, {"ok": False})
        elif self.path == "/api/logout":
            self.send_response(200)
            self.send_header("Set-Cookie", "roy_token=; Path=/; HttpOnly; Max-Age=0")
            self.end_headers(); self.wfile.write(b'{"ok":true}')
        elif self.path == "/api/boost":
            if not self.authed(): return self.send_json(401, {"error": "unauthorized"})
            subprocess.Popen(["/usr/bin/stress-ng", "--cpu", "1", "--cpu-load", "45", "--timeout", "10s"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.send_json(200, {"ok": True})
    def log_message(self, *args): pass

threading.Thread(target=fetch_geo, daemon=True).start()
threading.Thread(target=collector, daemon=True).start()
http.server.HTTPServer(("0.0.0.0", CFG.get("port", 11100)), H).serve_forever()
