#!/usr/bin/env python3
import concurrent.futures, hashlib, http.cookies, http.server, json, os, shutil, socket, subprocess, threading, time, urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
CFG = json.load(open(os.path.join(BASE, "config.json"), encoding="utf-8"))
AUTH_KEY = CFG["auth_key"]
TOKEN = hashlib.sha256((AUTH_KEY + "_roy_vps_2026").encode()).hexdigest()
METRICS_LOG = "/var/log/keepalive-metrics.jsonl"
EVENTS_LOG = "/var/log/keepalive-events.jsonl"
HEALTH_JSON = "/var/log/keepalive-health.json"
HEALTH_LOG = "/var/log/keepalive-health.log"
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

def fetch_geo():
    global GEO
    apis = [
        ("https://ipwho.is/", lambda d: (d.get("ip"), f"{d.get('country','')} {d.get('city','')}".strip())),
        ("https://ipapi.co/json/", lambda d: (d.get("ip"), f"{d.get('country_name','')} {d.get('city','')}".strip())),
        ("https://api.ip.sb/geoip", lambda d: (d.get("ip"), f"{d.get('country','')} {d.get('city','')}".strip())),
    ]
    for url, fn in apis:
        try:
            raw = urllib.request.urlopen(url, timeout=4).read().decode()
            ip, loc = fn(json.loads(raw))
            if ip:
                with LOCK:
                    GEO = {"ip": ip, "loc": loc or "ORACLE CLOUD"}
                return
        except Exception:
            pass
    try:
        ip = urllib.request.urlopen("https://api4.ipify.org", timeout=3).read().decode().strip()
        if ip:
            with LOCK:
                GEO = {"ip": ip, "loc": "ORACLE CLOUD"}
    except Exception:
        pass

def read_cpu_sample():
    with open("/proc/stat") as f:
        for line in f:
            if line.startswith("cpu "):
                parts = [float(x) for x in line.split()[1:]]
                idle = parts[3] + (parts[4] if len(parts) > 4 else 0.0)
                return sum(parts), idle
    return 0.0, 0.0

def read_per_core():
    def snap():
        res = {}
        with open("/proc/stat") as f:
            for line in f:
                if line.startswith("cpu") and not line.startswith("cpu "):
                    p = line.split()
                    vals = [float(x) for x in p[1:]]
                    res[p[0]] = (sum(vals), vals[3] + (vals[4] if len(vals) > 4 else 0.0))
        return res
    s1 = snap()
    time.sleep(0.15)
    s2 = snap()
    out = []
    for k in sorted(s1.keys(), key=lambda x: int(x[3:]) if x[3:].isdigit() else 999):
        dt = s2[k][0] - s1[k][0]
        di = s2[k][1] - s1[k][1]
        out.append(round(max(0.0, min(100.0, (dt - di) / dt * 100.0)) if dt > 0 else 0.0, 1))
    return out

def read_net_totals():
    rx_b = tx_b = 0
    with open("/proc/net/dev") as f:
        for line in f.readlines()[2:]:
            if ":" not in line: continue
            iface, data = line.split(":", 1)
            iface = iface.strip()
            if iface == "lo" or iface.startswith(("docker", "veth", "br-", "virbr")): continue
            vals = data.split()
            rx_b += int(vals[0]); tx_b += int(vals[8])
    return rx_b, tx_b

ALL_PROCS = []

_PREV_PROC_TOT = 0

_PREV_PROC_MAP = {}

_MEM_TOTAL_BYTES = 1

_PAGE_SIZE = os.sysconf("SC_PAGE_SIZE")

try:

    with open("/proc/meminfo") as _f:

        for _ln in _f:

            if _ln.startswith("MemTotal:"):

                _MEM_TOTAL_BYTES = max(1, int(_ln.split()[1]) * 1024)

                break

except Exception:

    pass



def read_top_procs():

    global _PREV_PROC_TOT, _PREV_PROC_MAP

    try:

        with open("/proc/stat") as f:

            cur_tot = sum(int(x) for x in f.readline().split()[1:8])

        dt_tot = max(1, cur_tot - _PREV_PROC_TOT) if _PREV_PROC_TOT else 1

        cur_map = {}

        rows = []

        for name in os.listdir("/proc"):

            if not name.isdigit():

                continue

            try:

                with open(f"/proc/{name}/stat", "r") as f:

                    st = f.read()

                lpar = st.find("(")

                rpar = st.rfind(")")

                if lpar == -1 or rpar == -1:

                    continue

                comm = st[lpar+1:rpar]

                rest = st[rpar+2:].split()

                if len(rest) < 22:

                    continue

                ticks = int(rest[11]) + int(rest[12])

                rss = int(rest[21])

                cur_map[name] = ticks

                prev_ticks = _PREV_PROC_MAP.get(name)

                if _PREV_PROC_TOT and prev_ticks is not None and ticks >= prev_ticks:

                    cpu = 100.0 * (ticks - prev_ticks) / dt_tot

                else:

                    cpu = 0.0

                mem = 100.0 * (rss * _PAGE_SIZE) / _MEM_TOTAL_BYTES

                rows.append((cpu, mem, int(name), comm))

            except Exception:

                continue

        _PREV_PROC_TOT = cur_tot

        _PREV_PROC_MAP = cur_map

        rows.sort(key=lambda x: (x[0], x[1]), reverse=True)

        full = [

            {"pid": pid, "name": comm[:24], "cpu": f"{cpu:.1f}", "mem": f"{mem:.1f}"}

            for cpu, mem, pid, comm in rows

        ]

        with LOCK:

            ALL_PROCS[:] = full

        return [{"name": x["name"][:18], "cpu": x["cpu"], "mem": x["mem"]} for x in full[:5]]

    except Exception:

        return []


def check_services():
    names = ["sing-box", "xray", "v2ray", "caddy", "nginx"]
    found = {}
    for n in names:
        has_unit = os.path.exists(f"/etc/systemd/system/{n}.service") or os.path.exists(f"/lib/systemd/system/{n}.service")
        active = subprocess.call(f"systemctl is-active --quiet {n} || pgrep -f {n} >/dev/null 2>&1", shell=True) == 0
        if has_unit or active:
            found[n] = active
    if not found:
        found["ssh"] = subprocess.call("systemctl is-active --quiet ssh || systemctl is-active --quiet sshd", shell=True) == 0
    return found

def telemetry_loop():
    global HISTORY
    fetch_geo()
    geo_tick = 0
    prev_t1, prev_i1 = read_cpu_sample()
    prev_rx, prev_tx = read_net_totals()
    prev_ts = time.time()
    hist_tick = 0

    if os.path.exists(METRICS_LOG):
        try:
            with open(METRICS_LOG) as f:
                for line in f.readlines()[-360:]:
                    try: HISTORY.append(json.loads(line))
                    except Exception: pass
        except Exception: pass

    while True:
        time.sleep(2)
        now = time.time()
        dt_wall = max(0.5, now - prev_ts)
        t2, i2 = read_cpu_sample()
        dt_cpu = t2 - prev_t1
        cpu_pct = round(max(0.0, min(100.0, (dt_cpu - (i2 - prev_i1)) / dt_cpu * 100.0)) if dt_cpu > 0 else 0.0, 1)
        prev_t1, prev_i1 = t2, i2

        rx2, tx2 = read_net_totals()
        rx_kbs = round(max(0.0, (rx2 - prev_rx) / 1024.0 / dt_wall), 1)
        tx_kbs = round(max(0.0, (tx2 - prev_tx) / 1024.0 / dt_wall), 1)
        prev_rx, prev_tx, prev_ts = rx2, tx2, now

        mem = {}
        with open("/proc/meminfo") as f:
            for line in f:
                k, v = line.split(":", 1)
                mem[k.strip()] = int(v.strip().split()[0])
        mem_total = mem.get("MemTotal", 1) // 1024
        mem_avail = mem.get("MemAvailable", mem.get("MemFree", 0)) // 1024
        mem_used = max(0, mem_total - mem_avail)
        mem_pct = round(mem_used / max(1, mem_total) * 100.0, 1)
        swap_total = mem.get("SwapTotal", 0) // 1024
        swap_free = mem.get("SwapFree", 0) // 1024
        swap_used = max(0, swap_total - swap_free)
        swap_pct = round(swap_used / swap_total * 100.0, 1) if swap_total > 0 else 0.0

        du = shutil.disk_usage("/")
        disk_total = round(du.total / (1024**3), 1)
        disk_used = round(du.used / (1024**3), 1)
        disk_free = round(du.free / (1024**3), 1)
        disk_pct = round(du.used / max(1, du.total) * 100.0, 1)

        with open("/proc/uptime") as f:
            up_sec = int(float(f.read().split()[0]))
        up_days = up_sec // 86400
        up_h = (up_sec % 86400) // 3600
        up_m = (up_sec % 3600) // 60
        uptime_str = f"{up_days}天 {up_h}时 {up_m}分" if up_days else f"{up_h}时 {up_m}分"

        load1, load5, load15 = os.getloadavg()
        try:
            tcp_cnt = sum(1 for _ in open("/proc/net/tcp")) - 1 + sum(1 for _ in open("/proc/net/tcp6")) - 1
            tcp_cnt = max(0, tcp_cnt)
        except Exception: tcp_cnt = 0

        cores = read_per_core()
        procs = read_top_procs()
        svcs = check_services()

        geo_tick += 1
        if geo_tick >= 900:
            geo_tick = 0
            threading.Thread(target=fetch_geo, daemon=True).start()

        with LOCK:
            c60 = list(LIVE["cpu_60s"]) + [cpu_pct]
            LIVE.update({
                "cpu": cpu_pct, "cores": cores,
                "load": f"{load1:.2f}, {load5:.2f}, {load15:.2f}", "load1": round(load1, 2),
                "uptime": uptime_str, "up_days": up_days, "tcp": tcp_cnt,
                "services": svcs, "procs": procs,
                "mem_used": mem_used, "mem_total": mem_total, "mem_free": mem_avail, "mem_pct": mem_pct,
                "swap_used": swap_used, "swap_total": swap_total, "swap_pct": swap_pct,
                "disk_used": disk_used, "disk_total": disk_total, "disk_free": disk_free, "disk_pct": disk_pct,
                "net_rx_kbs": rx_kbs, "net_tx_kbs": tx_kbs,
                "net_rx_gb": round(rx2 / (1024**3), 2), "net_tx_gb": round(tx2 / (1024**3), 2),
                "cpu_60s": c60[-30:]
            })
            hist_tick += 1
            if hist_tick >= 30:
                hist_tick = 0
                pt = {"t": time.strftime("%H:%M"), "cpu": cpu_pct, "mem": mem_pct, "rx": rx_kbs, "tx": tx_kbs}
                HISTORY.append(pt)
                HISTORY = HISTORY[-360:]
                try:
                    with open(METRICS_LOG, "a") as mf:
                        mf.write(json.dumps(pt) + "\n")
                except Exception: pass

threading.Thread(target=telemetry_loop, daemon=True).start()

LOGIN_HTML = open(os.path.join(BASE, "login.html"), encoding="utf-8").read()
HTML = open(os.path.join(BASE, "index.html"), encoding="utf-8").read()



OCI_CONFIG_PATH = os.path.join(BASE, "oci", "oci_config.json")

_OCI_CACHE = {"ts": 0.0, "data": {"value": None, "timestamp": None, "status": "unconfigured", "error": None}}

_OCI_CACHE_LOCK = threading.Lock()



def _oci_sign_request(method, path_and_query, host, body_bytes, cfg):

    from cryptography.hazmat.primitives import hashes, serialization

    from cryptography.hazmat.primitives.asymmetric import padding

    import base64, datetime



    now_str = datetime.datetime.now(datetime.timezone.utc).strftime("%a, %d %b %Y %H:%M:%S GMT")

    body_hash = base64.b64encode(hashlib.sha256(body_bytes).digest()).decode("ascii")

    headers = {

        "date": now_str,

        "host": host,

        "x-content-sha256": body_hash,

        "content-type": "application/json",

        "content-length": str(len(body_bytes)),

    }

    signing_string = "\n".join([

        f"(request-target): {method.lower()} {path_and_query}",

        f"host: {host}",

        f"date: {now_str}",

        f"x-content-sha256: {body_hash}",

        f"content-type: application/json",

        f"content-length: {len(body_bytes)}",

    ])

    with open(cfg["private_key_path"], "rb") as kf:

        priv_key = serialization.load_pem_private_key(kf.read(), password=cfg.get("private_key_passphrase") or None)

    sig = priv_key.sign(signing_string.encode("utf-8"), padding.PKCS1v15(), hashes.SHA256())

    sig_b64 = base64.b64encode(sig).decode("ascii")

    key_id = f"{cfg['tenancy_ocid']}/{cfg['user_ocid']}/{cfg['fingerprint']}"

    auth_header = (

        f'Signature version="1",keyId="{key_id}",algorithm="rsa-sha256",'

        f'headers="(request-target) host date x-content-sha256 content-type content-length",'

        f'signature="{sig_b64}"'

    )

    headers["Authorization"] = auth_header

    return headers



def fetch_oci_p95():

    import datetime

    now_ts = time.time()

    ttl = 900

    cfg = {}

    if os.path.exists(OCI_CONFIG_PATH):

        try:

            with open(OCI_CONFIG_PATH, "r", encoding="utf-8") as cf:

                cfg = json.load(cf) or {}

            ttl = int(cfg.get("cache_ttl_sec", 900))

        except Exception as e:

            return {"value": None, "timestamp": None, "status": "config_error", "error": str(e)}



    with _OCI_CACHE_LOCK:

        if _OCI_CACHE["data"].get("value") is not None and (now_ts - _OCI_CACHE["ts"]) < ttl:

            return dict(_OCI_CACHE["data"])



    req_fields = ["tenancy_ocid", "user_ocid", "fingerprint", "private_key_path", "compartment_ocid", "region", "resource_id"]

    if not all(str(cfg.get(k, "")).strip() for k in req_fields) or not os.path.exists(cfg["private_key_path"]):

        res = {"value": None, "timestamp": None, "status": "unconfigured", "error": "OCI credentials or private key not ready"}

        with _OCI_CACHE_LOCK:

            _OCI_CACHE["ts"] = now_ts

            _OCI_CACHE["data"] = res

        return dict(res)



    try:

        region = cfg["region"].strip()

        host = f"telemetry.{region}.oraclecloud.com"

        path_q = "/20180401/metrics/actions/summarizeMetricsData"

        end_dt = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)

        start_dt = end_dt - datetime.timedelta(hours=12)

        query = f'CPUUtilization[60m]{{resourceId = "{cfg["resource_id"].strip()}"}}.percentile(.95)'

        payload = {

            "namespace": "oci_computeagent",

            "compartmentId": cfg["compartment_ocid"].strip(),

            "query": query,

            "startTime": start_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),

            "endTime": end_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),

        }

        body_bytes = json.dumps(payload).encode("utf-8")

        headers = _oci_sign_request("POST", path_q, host, body_bytes, cfg)

        req = urllib.request.Request(f"https://{host}{path_q}", data=body_bytes, headers=headers, method="POST")

        with urllib.request.urlopen(req, timeout=10) as resp:

            raw = json.loads(resp.read().decode("utf-8"))



        latest_val = None

        latest_ts = None

        for item in raw if isinstance(raw, list) else []:

            for dp in item.get("aggregated-datapoints") or []:

                if dp.get("value") is not None:

                    latest_val = round(float(dp["value"]), 2)

                    latest_ts = dp.get("timestamp")



        res = {

            "value": latest_val,

            "timestamp": latest_ts,

            "status": "ok" if latest_val is not None else "empty",

            "error": None,

        }

        with _OCI_CACHE_LOCK:

            _OCI_CACHE["ts"] = now_ts

            _OCI_CACHE["data"] = res

        return dict(res)

    except Exception as e:

        with _OCI_CACHE_LOCK:

            prev = dict(_OCI_CACHE["data"])

            prev["status"] = "error"

            prev["error"] = str(e)

            return prev



def _build_event_sessions(events_log):

    sessions = []

    if not os.path.exists(events_log):

        return sessions

    raw_items = []

    with open(events_log, encoding="utf-8") as ef:

        for ln in ef.readlines()[-200:]:

            try:

                obj = json.loads(ln)

                if isinstance(obj, dict):

                    raw_items.append(obj)

            except Exception:

                pass

    grouped = {}

    order = []

    cur_legacy_rid = None

    for idx, it in enumerate(raw_items):

        act = it.get("action", "")

        rid = it.get("run_id")

        if not rid:

            if act == "trigger" or cur_legacy_rid is None:

                cur_legacy_rid = f"leg_{it.get('time','')}_{idx}"

            rid = cur_legacy_rid

            if act in ("done", "stop", "skip", "heartbeat"):

                cur_legacy_rid = None

        if rid not in grouped:

            grouped[rid] = {"run_id": rid, "start_time": it.get("time", ""), "items": []}

            order.append(rid)

        grouped[rid]["items"].append(it)

    for rid in reversed(order[-25:]):

        g = grouped[rid]

        acts = [x.get("action", "") for x in g["items"]]

        st = (

            "done" if "done" in acts

            else "stop" if "stop" in acts

            else "run" if "run" in acts

            else "skip" if "skip" in acts

            else "trigger" if "trigger" in acts

            else "heartbeat"

        )

        last_it = g["items"][-1]

        first_it = g["items"][0]

        sessions.append({

            "run_id": rid,

            "time": g["start_time"],

            "end_time": last_it.get("time", ""),

            "status": st,

            "p95": last_it.get("p95", 0),

            "target": last_it.get("target", 0),

            "summary": first_it.get("detail") or last_it.get("detail", ""),

            "count": len(g["items"]),

            "items": g["items"]

        })

    return sessions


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
                except Exception: pass

    health = {}
    if os.path.exists(HEALTH_JSON):
        try:
            with open(HEALTH_JSON, encoding="utf-8") as hf:
                health = json.load(hf) or {}
        except Exception:
            health = {}
    if not health.get("last_alert") and os.path.exists(HEALTH_LOG):
        try:
            with open(HEALTH_LOG, encoding="utf-8") as hl:
                lines = [ln.strip() for ln in hl.readlines() if ln.strip()]
                if lines:
                    health["last_alert"] = lines[-1]
        except Exception:
            pass

    fuse_events = [e for e in events if "熔断" in str(e.get("detail", ""))]
    with LOCK:
        event_sessions = _build_event_sessions(EVENTS_LOG)
        return {"p95": p95, "samples": len(vals), "recent": vals[-30:], "running": running, "events": events, "event_sessions": event_sessions, "fuse_events": fuse_events, "health": health, "live": dict(LIVE), "history": list(HISTORY), "geo": dict(GEO), "oci_p95": fetch_oci_p95()}

class H(http.server.BaseHTTPRequestHandler):
    def authed(self):
        c = http.cookies.SimpleCookie(self.headers.get("Cookie", ""))
        return "roy_token" in c and c["roy_token"].value == TOKEN

    def send_json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_html(self, html_str):
        body = html_str.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/api/keepalive/config":

            if not self.authed(): return self.send_json(401, {"error": "unauthorized"})

            try:

                with open("/opt/roy-panel/keepalive-config.json", "r", encoding="utf-8") as f:

                    cfg = json.load(f)

            except Exception:

                cfg = {}

            return self.send_json(200, {"ok": True, "config": cfg})

        if self.path.startswith("/api/keepalive/trace"):

            if not self.authed(): return self.send_json(401, {"error": "unauthorized"})

            from urllib.parse import urlparse, parse_qs

            from datetime import datetime

            q = parse_qs(urlparse(self.path).query)

            req_ts = (q.get("ts") or [""])[0].strip()

            pts, live = [], False

            try:

                req_dt = datetime.strptime(req_ts, "%Y-%m-%d %H:%M:%S")

                live_path = "/tmp/keepalive-live-trace.json"

                if os.path.exists(live_path):

                    with open(live_path, encoding="utf-8") as f:

                        obj = json.load(f)

                    dt = datetime.strptime(obj.get("ts", ""), "%Y-%m-%d %H:%M:%S")

                    if abs((dt - req_dt).total_seconds()) <= 15:

                        return self.send_json(200, {"ok": True, "pts": obj.get("pts", []), "live": True})

                best_diff = 15

                if os.path.exists("/var/log/keepalive-traces.jsonl"):

                    with open("/var/log/keepalive-traces.jsonl", encoding="utf-8") as f:

                        for line in f:

                            if not line.strip(): continue

                            obj = json.loads(line)

                            dt = datetime.strptime(obj.get("ts", ""), "%Y-%m-%d %H:%M:%S")

                            diff = abs((dt - req_dt).total_seconds())

                            if diff <= best_diff:

                                best_diff = diff

                                pts = obj.get("pts", [])

            except Exception:

                pass

            return self.send_json(200, {"ok": True, "pts": pts, "live": live})

        if self.path == "/api/keepalive/active":

            if not self.authed(): return self.send_json(401, {"error": "unauthorized"})

            active = []

            run_dir = "/tmp/keepalive-runs"

            if os.path.isdir(run_dir):

                for fn in os.listdir(run_dir):

                    fp = os.path.join(run_dir, fn)

                    try:

                        obj = json.load(open(fp, encoding="utf-8"))

                        os.kill(int(obj["pid"]), 0)

                        active.append(obj)

                    except Exception:

                        try: os.remove(fp)

                        except Exception: pass

            if not active and os.path.exists("/tmp/keepalive-live-trace.json"):

                try:

                    if subprocess.call("pgrep -f auto-keepalive.sh >/dev/null 2>&1", shell=True) == 0:

                        obj = json.load(open("/tmp/keepalive-live-trace.json", encoding="utf-8"))

                        if obj.get("ts"):

                            active.append({"ts": obj["ts"], "pid": 0, "trace_pid": 0})

                except Exception:

                    pass

            return self.send_json(200, {"ok": True, "active": active})

        if self.path.startswith("/api/procs"):

            if not self.authed(): return self.send_json(401, {"error": "unauthorized"})

            from urllib.parse import urlparse, parse_qs

            q = parse_qs(urlparse(self.path).query)

            lim = (q.get("limit") or ["20"])[0].strip().lower()

            with LOCK:

                total = len(ALL_PROCS)

                if lim == "all":

                    res = list(ALL_PROCS)

                else:

                    try: n = max(1, int(lim))

                    except Exception: n = 20

                    res = ALL_PROCS[:n]

            return self.send_json(200, {"ok": True, "total": total, "procs": res})

        if self.path.startswith("/api/metrics/history"):

            if not self.authed(): return self.send_json(401, {"error": "unauthorized"})

            from urllib.parse import urlparse, parse_qs

            q = parse_qs(urlparse(self.path).query)

            try: mins = max(15, min(10080, int((q.get("mins") or ["60"])[0])))

            except Exception: mins = 60

            pts = []

            if os.path.exists(METRICS_LOG):

                try:

                    with open(METRICS_LOG, encoding="utf-8") as f:

                        lines = f.read().splitlines()[-mins:]

                    for ln in lines:

                        try: pts.append(json.loads(ln))

                        except Exception: pass

                except Exception: pass

            if len(pts) > 80:

                step = len(pts) / 80.0

                ds = []

                for i in range(80):

                    chunk = pts[int(i*step):max(int(i*step)+1, int((i+1)*step))]

                    if not chunk: continue

                    ds.append({

                        "t": chunk[-1].get("t", ""),

                        "cpu": round(sum(x.get("cpu", 0) for x in chunk)/len(chunk), 1),

                        "mem": round(sum(x.get("mem", 0) for x in chunk)/len(chunk), 1),

                        "rx": round(sum(x.get("rx", 0) for x in chunk)/len(chunk), 1),

                        "tx": round(sum(x.get("tx", 0) for x in chunk)/len(chunk), 1),

                    })

                pts = ds

            return self.send_json(200, {"ok": True, "points": pts})

        if self.path.startswith("/api/p95"):

            if not self.authed(): return self.send_json(401, {"error": "unauthorized"})

            import glob, re as _re

            from urllib.parse import urlparse, parse_qs

            q = parse_qs(urlparse(self.path).query)

            try: days = int((q.get("days") or ["7"])[0])

            except Exception: days = 7

            days = 1 if days <= 1 else (3 if days <= 3 else 7)

            vals = []

            try:

                files = sorted(glob.glob("/var/log/sysstat/sa[0-9][0-9]"), key=os.path.getmtime)

                cutoff = time.time() - (days + 1) * 86400

                files = [fp for fp in files if os.path.getmtime(fp) >= cutoff]

                for fp in files:

                    out = subprocess.check_output(f"LC_ALL=C sar -u -f {fp} 2>/dev/null || true", shell=True, text=True)

                    for ln in out.splitlines():

                        if _re.match(r"^\d{2}:\d{2}:\d{2}\s+", ln) and "all" in ln:

                            parts = ln.split()

                            try:

                                idle = float(parts[-1])

                                vals.append(round(max(0.0, min(100.0, 100.0 - idle)), 2))

                            except Exception: pass

            except Exception: pass

            max_pts = days * 144

            if len(vals) > max_pts:

                vals = vals[-max_pts:]

            if vals:

                sv = sorted(vals)

                p95 = sv[min(len(sv)-1, int(len(sv) * 0.95))]

            else:

                p95 = 0.0

            bars = vals

            step_mins = 10

            if len(vals) > 72:

                step = len(vals) / 72.0

                bars = [round(sum(vals[int(i*step):max(int(i*step)+1, int((i+1)*step))])/max(1, len(vals[int(i*step):max(int(i*step)+1, int((i+1)*step))])), 2) for i in range(72)]

                step_mins = round(10 * step)

            return self.send_json(200, {"ok": True, "days": days, "p95": p95, "samples": len(vals), "bars": bars, "step_mins": step_mins})

        if self.path == "/api/data":
            if not self.authed(): return self.send_json(401, {"error": "unauthorized"})
            return self.send_json(200, get_data())
        if self.path == "/api/ping":
            if not self.authed(): return self.send_json(401, {"error": "unauthorized"})
            targets = [
                ("北京","110.242.68.66"),("上海","180.101.50.188"),("广州","14.215.177.39"),
                ("香港","103.224.222.208"),("台北","168.95.192.1"),
                ("东京","1.1.1.1"),("大阪","157.240.192.35"),("首尔","168.126.63.1"),
                ("新加坡","8.8.8.8"),("雅加达","202.134.1.10"),("孟买","4.2.2.1"),("悉尼","139.130.4.5"),
                ("硅谷","8.8.4.4"),("俄勒冈","4.2.2.2"),("洛杉矶","198.51.100.1"),("纽约","9.9.9.9"),
                ("多伦多","142.103.1.1"),("圣保罗","200.160.2.3"),("伦敦","158.152.1.58"),
                ("法兰克福","194.0.25.35"),("巴黎","193.110.59.1"),("都柏林","159.134.237.6"),
                ("斯德哥尔摩","192.36.148.17"),("米兰","193.204.114.232"),("迪拜","5.195.224.1")
            ]
            def probe(item):
                name, host = item
                t0 = time.time()
                try:
                    s = socket.create_connection((host, 443), timeout=1.5)
                    s.close()
                    return {"name": name, "ms": round((time.time() - t0) * 1000)}
                except Exception:
                    return {"name": name, "ms": -1}
            with concurrent.futures.ThreadPoolExecutor(max_workers=12) as ex:
                res = list(ex.map(probe, targets))
            return self.send_json(200, res)
        if not self.authed():
            return self.send_html(LOGIN_HTML)
        return self.send_html(HTML)

    def do_POST(self):

        if self.path == "/api/keepalive/stop":

            if not self.authed(): return self.send_json(401, {"error": "unauthorized"})

            from datetime import datetime, timezone, timedelta

            ln = int(self.headers.get("Content-Length", 0) or 0)

            body = json.loads(self.rfile.read(ln).decode("utf-8") or "{}") if ln else {}

            req_ts = str(body.get("ts", "")).strip()

            killed = False

            run_dir = "/tmp/keepalive-runs"

            try:

                req_dt = datetime.strptime(req_ts, "%Y-%m-%d %H:%M:%S")

                if os.path.isdir(run_dir):

                    for fn in os.listdir(run_dir):

                        fp = os.path.join(run_dir, fn)

                        try:

                            obj = json.load(open(fp, encoding="utf-8"))

                            dt = datetime.strptime(obj.get("ts", ""), "%Y-%m-%d %H:%M:%S")

                            if abs((dt - req_dt).total_seconds()) <= 15:

                                pid = int(obj.get("pid", 0))

                                tpid = int(obj.get("trace_pid", 0))

                                if pid > 0:

                                    subprocess.call(f"pkill -TERM -P {pid} 2>/dev/null; kill -TERM {pid} 2>/dev/null", shell=True)

                                if tpid > 0:

                                    subprocess.call(f"kill -TERM {tpid} 2>/dev/null", shell=True)

                                try: os.remove(fp)

                                except Exception: pass

                                killed = True

                        except Exception:

                            pass

            except Exception:

                pass

            if not killed:

                subprocess.call("pkill -TERM -f auto-keepalive.sh 2>/dev/null; pkill -TERM -x stress-ng 2>/dev/null; pkill -TERM -f trace-collector.py 2>/dev/null", shell=True)

                try: os.remove("/tmp/keepalive-live-trace.json")

                except Exception: pass

                killed = True

            now_s = datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")

            try:

                with open("/var/log/keepalive-events.jsonl", "a", encoding="utf-8") as ef:

                    ef.write(json.dumps({"time": now_s, "p95": 0, "p95_3d": 0, "p95_7d": 0, "target": 0, "action": "stop", "detail": f"[手动中断] 已终止 {req_ts or '当前'} 的保活压测任务"}, ensure_ascii=False, separators=(",", ":")) + "\n")

            except Exception:

                pass

            return self.send_json(200, {"ok": True, "killed": killed})

        if self.path == "/api/login":
            length = int(self.headers.get("Content-Length", 0))
            data = json.loads(self.rfile.read(length) or b"{}")
            if data.get("key") == AUTH_KEY:
                self.send_response(200)
                self.send_header("Set-Cookie", f"roy_token={TOKEN}; HttpOnly; Path=/; Max-Age=2592000; SameSite=Lax")
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"ok":true}')
            else:
                self.send_json(403, {"ok": False, "msg": "暗号错误"})
            return
        if self.path == "/api/logout":
            self.send_response(200)
            self.send_header("Set-Cookie", "roy_token=; HttpOnly; Path=/; Max-Age=0")
            self.end_headers()
            return
        if self.path == "/api/boost":
            if not self.authed(): return self.send_json(401, {"error": "unauthorized"})
            subprocess.Popen("stress-ng --cpu 1 --timeout 10s >/dev/null 2>&1", shell=True)
            return self.send_json(200, {"ok": True})
        if self.path == "/api/keepalive-now":
            if not self.authed(): return self.send_json(401, {"error": "unauthorized"})
            subprocess.Popen(
                "sleep $((RANDOM % 31)); /usr/local/bin/auto-keepalive.sh --manual >/dev/null 2>&1",
                shell=True, executable="/bin/bash"
            )
            return self.send_json(200, {"ok": True})
        if self.path == "/api/health-check":
            if not self.authed(): return self.send_json(401, {"error": "unauthorized"})
            subprocess.call("/usr/local/bin/keepalive-check.sh --cron >/dev/null 2>&1", shell=True)
            return self.send_json(200, get_data().get("health", {}))
        if self.path == "/api/keepalive/config":

            if not self.authed(): return self.send_json(401, {"error": "unauthorized"})

            length = int(self.headers.get("Content-Length", 0))

            data = json.loads(self.rfile.read(length) or b"{}")

            with open("/opt/roy-panel/keepalive-config.json", "w", encoding="utf-8") as f:

                json.dump(data, f, indent=2, ensure_ascii=False)

            return self.send_json(200, {"ok": True})

        self.send_response(404); self.end_headers()

    def log_message(self, *args): pass

port = CFG.get("port", 8899)
print(f"Panel listening on :{port}", flush=True)
http.server.ThreadingHTTPServer(("0.0.0.0", port), H).serve_forever()
