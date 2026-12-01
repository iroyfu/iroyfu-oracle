
#!/usr/bin/env python3

import concurrent.futures, hashlib, http.cookies, http.server, json, os, shutil, socket, subprocess, threading, time, urllib.request



AUTH_KEY = "roy123456"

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

    ("东京", "s3.ap-northeast-1.amazonaws.com"), ("大阪", "s3.ap-northeast-3.amazonaws.com"),

    ("首尔", "s3.ap-northeast-2.amazonaws.com"), ("香港", "s3.ap-east-1.amazonaws.com"),

    ("新加坡", "s3.ap-southeast-1.amazonaws.com"), ("悉尼", "s3.ap-southeast-2.amazonaws.com"),

    ("硅谷", "s3.us-west-1.amazonaws.com"), ("洛杉矶", "s3.us-west-2.amazonaws.com"),

    ("纽约", "s3.us-east-1.amazonaws.com"), ("多伦多", "s3.ca-central-1.amazonaws.com"),

    ("法兰克福", "s3.eu-central-1.amazonaws.com"), ("伦敦", "s3.eu-west-2.amazonaws.com"),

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

    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as ex:

        return list(ex.map(tcp_ping, PING_NODES))



LOGIN_HTML = r"""<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>roy的小鸡 · 访问验证</title>

<style>

*{box-sizing:border-box}

body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:#05070e;background-image:radial-gradient(circle at 20% 20%,rgba(56,189,248,.12),transparent 40%),radial-gradient(circle at 80% 80%,rgba(167,139,250,.12),transparent 40%);color:#f8fafc;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}

.box{width:90%;max-width:360px;background:rgba(15,23,42,.72);backdrop-filter:blur(16px);border:1px solid rgba(255,255,255,.08);border-radius:20px;padding:32px 28px;text-align:center;box-shadow:0 24px 48px rgba(0,0,0,.5)}

.ico{font-size:40px;margin-bottom:10px}

h1{font-size:20px;margin:0 0 6px;font-weight:700;letter-spacing:.5px}

p{font-size:13px;color:#94a3b8;margin:0 0 22px}

input{width:100%;padding:12px 14px;border-radius:12px;border:1px solid rgba(255,255,255,.12);background:rgba(2,6,23,.8);color:#fff;font-size:15px;outline:none;text-align:center;letter-spacing:2px;transition:border .2s}

input:focus{border-color:#38bdf8}

button{width:100%;margin-top:14px;padding:12px;border-radius:12px;border:none;background:linear-gradient(135deg,#38bdf8,#6366f1);color:#fff;font-size:14px;font-weight:600;cursor:pointer;transition:opacity .2s}

button:hover{opacity:.9}

.err{color:#fb7185;font-size:12px;margin-top:12px;min-height:16px}

</style></head><body>

<div class="box">

  <div class="ico">🐣</div>

  <h1>roy的小鸡</h1>

  <p>请输入访问密钥以解锁控制面板</p>

  <form onsubmit="go(event)">

    <input id="k" type="password" placeholder="输入密钥" autofocus required>

    <button type="submit">解锁面板</button>

  </form>

  <div id="e" class="err"></div>

</div>

<script>

async function go(ev){

  ev.preventDefault();

  const r = await fetch('/api/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({key:document.getElementById('k').value})});

  if(r.ok){location.reload();} else {document.getElementById('e').textContent='密钥错误，请重试';document.getElementById('k').select();}

}

</script></body></html>"""



HTML = r"""<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>roy的小鸡</title>

<style>

*{box-sizing:border-box}

:root{--bg:#05070e;--card:rgba(15,23,42,.68);--border:rgba(255,255,255,.07);--text:#f1f5f9;--muted:#94a3b8;--cyan:#38bdf8;--green:#34d399;--purple:#a78bfa;--amber:#fbbf24;--rose:#fb7185}

body{margin:0;padding:20px 16px 40px;background:var(--bg);background-image:radial-gradient(circle at 12% 8%,rgba(56,189,248,.1),transparent 35%),radial-gradient(circle at 88% 12%,rgba(167,139,250,.09),transparent 35%);color:var(--text);font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;font-variant-numeric:tabular-nums}

.wrap{max-width:1120px;margin:0 auto}

.nav{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;margin-bottom:18px;padding:12px 18px;background:var(--card);backdrop-filter:blur(14px);border:1px solid var(--border);border-radius:16px}

.brand{display:flex;align-items:center;gap:10px;font-size:18px;font-weight:700}

.mood{font-size:12px;padding:4px 10px;border-radius:99px;background:rgba(56,189,248,.12);color:var(--cyan);border:1px solid rgba(56,189,248,.25);font-weight:500}

.nav-r{display:flex;align-items:center;gap:8px;flex-wrap:wrap}

.btn{background:rgba(255,255,255,.06);color:var(--text);border:1px solid var(--border);border-radius:10px;padding:6px 12px;font-size:12px;cursor:pointer;transition:all .2s}

.btn:hover{background:rgba(255,255,255,.12);border-color:rgba(255,255,255,.2)}

.btn-accent{background:rgba(56,189,248,.15);color:var(--cyan);border-color:rgba(56,189,248,.3)}

.bento{display:grid;grid-template-columns:330px 1fr;gap:16px;margin-bottom:16px}

@media(max-width:860px){.bento{grid-template-columns:1fr}}

.card{background:var(--card);backdrop-filter:blur(14px);border:1px solid var(--border);border-radius:18px;padding:18px;box-shadow:0 10px 30px rgba(0,0,0,.25)}

.card-title{font-size:12px;color:var(--muted);display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;font-weight:500}

.ip-pill{background:rgba(2,6,23,.75);border:1px solid var(--border);border-radius:14px;padding:14px 16px;margin-bottom:14px}

.ip-num{font-size:21px;font-weight:700;letter-spacing:.5px;margin:4px 0;font-family:ui-monospace,Menlo,monospace}

.radar-wrap{position:relative;width:246px;height:220px;margin:0 auto}

.egg{position:absolute;top:50%;left:50%;transform:translate(-50%,-50%);width:62px;height:76px;border-radius:50% 50% 46% 46%/58% 58% 42% 42%;background:radial-gradient(circle at 35% 28%,#ffffff,#cbd5e1);color:#0f172a;display:flex;flex-direction:column;align-items:center;justify-content:center;box-shadow:0 0 24px rgba(56,189,248,.28),0 8px 18px rgba(0,0,0,.5);font-weight:800}

.egg .d{font-size:24px;line-height:1}.egg .u{font-size:11px;color:#475569;margin-top:2px}

.svc-row{display:flex;gap:8px;flex-wrap:wrap;margin-top:12px}

.svc{flex:1;min-width:85px;background:rgba(2,6,23,.55);border:1px solid var(--border);border-radius:10px;padding:7px 10px;font-size:11px;display:flex;align-items:center;gap:6px}

.led{width:7px;height:7px;border-radius:50%;background:var(--rose);box-shadow:0 0 8px var(--rose)}

.led.on{background:var(--green);box-shadow:0 0 8px var(--green)}

.stat-grid{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin-bottom:14px}

@media(max-width:600px){.stat-grid{grid-template-columns:1fr}}

.mini{background:rgba(2,6,23,.55);border:1px solid var(--border);border-radius:14px;padding:14px}

.mini .v{font-size:24px;font-weight:700;margin:4px 0}

.pbar{height:5px;background:rgba(255,255,255,.08);border-radius:99px;overflow:hidden;margin-top:8px}

.pbar>div{height:100%;border-radius:99px;transition:width .35s ease}

.hw-split{display:grid;grid-template-columns:1.3fr 1fr;gap:14px}

@media(max-width:680px){.hw-split{grid-template-columns:1fr}}

.chart-box{background:rgba(2,6,23,.55);border:1px solid var(--border);border-radius:14px;padding:12px 14px}

.proc-list{display:flex;flex-direction:column;gap:6px;font-size:12px;font-family:ui-monospace,Menlo,monospace}

.proc-row{display:flex;justify-content:space-between;padding:4px 8px;background:rgba(255,255,255,.03);border-radius:6px}

.grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:16px;margin-bottom:16px}

.bars{display:flex;align-items:flex-end;gap:3px;height:68px;padding-top:6px}

.bar{flex:1;border-radius:3px 3px 0 0;min-height:3px;transition:height .2s}

.ping-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(130px,1fr));gap:8px;margin-top:12px}

.ping-item{background:rgba(2,6,23,.55);border:1px solid var(--border);border-radius:10px;padding:8px 12px;display:flex;justify-content:space-between;font-size:12px}

table{width:100%;border-collapse:collapse;font-size:12px}

th,td{text-align:left;padding:10px 8px;border-bottom:1px solid var(--border)}

th{color:var(--muted);font-weight:500}

.tag{padding:2px 8px;border-radius:99px;font-size:11px;font-weight:600}

.t-skip{background:rgba(52,211,153,.15);color:var(--green)}.t-trigger{background:rgba(251,191,36,.15);color:var(--amber)}.t-run{background:rgba(251,113,133,.15);color:var(--rose)}

</style></head><body>

<div class="wrap">

  <div class="nav">

    <div class="brand">🐣 roy的小鸡 <span id="mood" class="mood">状态读取中...</span></div>

    <div class="nav-r">

      <span id="ts" style="font-size:12px;color:var(--muted)">--:--:--</span>

      <button class="btn btn-accent" id="boostBtn" onclick="boost()">⚡ 逗一下小鸡 (10s)</button>

      <button class="btn" onclick="logout()">🔒 锁定</button>

    </div>

  </div>



  <div class="bento">

    <div class="card">

      <div class="ip-pill">

        <div class="card-title" style="margin:0"><span>公网 IPv4</span><span id="loc">--</span></div>

        <div class="ip-num" id="ip">--.--.--.--</div>

        <div style="font-size:12px;color:var(--muted);display:flex;justify-content:space-between">

          <span id="net_spd">↑ 0 KB/s · ↓ 0 KB/s</span>

          <span id="tcp">TCP: 0</span>

        </div>

      </div>

      <div class="radar-wrap">

        <svg id="radar" viewBox="0 0 246 220" width="246" height="220"></svg>

        <div class="egg"><div class="d" id="up_d">0</div><div class="u">天</div></div>

      </div>

      <div style="text-align:center;font-size:11px;color:var(--muted);margin-top:2px" id="net_tot">累计 ↓ 0 GB / ↑ 0 GB</div>

      <div class="svc-row" id="svcs"></div>

    </div>



    <div class="card">

      <div class="card-title">

        <span id="host" style="color:var(--text);font-weight:600">硬件实时遥测</span>

        <span id="up_s">运行 --</span>

      </div>

      <div class="stat-grid">

        <div class="mini">

          <div class="card-title" style="margin:0"><span>CPU 占用</span><span id="load" style="font-size:11px">--</span></div>

          <div class="v" id="cpu_v" style="color:var(--cyan)">0%</div>

          <div class="pbar"><div id="cpu_b" style="width:0%;background:linear-gradient(90deg,var(--cyan),var(--green))"></div></div>

        </div>

        <div class="mini">

          <div class="card-title" style="margin:0"><span>物理内存</span><span id="swap" style="font-size:11px">Swap 0%</span></div>

          <div class="v" id="mem_v" style="color:var(--purple)">0%</div>

          <div class="pbar"><div id="mem_b" style="width:0%;background:var(--purple)"></div></div>

        </div>

        <div class="mini">

          <div class="card-title" style="margin:0"><span>磁盘空间</span><span id="dsk_s" style="font-size:11px">--</span></div>

          <div class="v" id="dsk_v" style="color:var(--green)">0%</div>

          <div class="pbar"><div id="dsk_b" style="width:0%;background:var(--green)"></div></div>

        </div>

      </div>



      <div class="hw-split">

        <div class="chart-box">

          <div class="card-title"><span>CPU 实时波形 (60s)</span><span id="cores">--</span></div>

          <svg id="spark" viewBox="0 0 300 84" width="100%" height="84" preserveAspectRatio="none"></svg>

          <div style="font-size:11px;color:var(--muted);margin-top:6px" id="mem_detail">RAM: -- / -- MB</div>

        </div>

        <div class="chart-box">

          <div class="card-title"><span>Top 5 活跃进程</span><span>CPU / MEM</span></div>

          <div class="proc-list" id="procs"></div>

        </div>

      </div>

    </div>

  </div>



  <div class="grid2">

    <div class="card">

      <div class="card-title"><span>近 7 天真实 CPU P95 (安全线 ≥ 20%)</span><span id="cnt">0 点</span></div>

      <div style="display:flex;align-items:baseline;gap:12px;margin-bottom:6px">

        <div id="p95" style="font-size:28px;font-weight:700">--%</div>

        <div id="st" style="font-size:12px">读取中...</div>

      </div>

      <div id="bars" class="bars"></div>

    </div>

    <div class="card">

      <div class="card-title"><span>近 60 分钟历史趋势 (每分钟落盘)</span><span>蓝 CPU · 紫 RAM</span></div>

      <div id="h_cpu" class="bars" style="height:44px"></div>

      <div id="h_mem" class="bars" style="height:44px"></div>

    </div>

  </div>



  <div class="card" style="margin-bottom:16px">

    <div class="card-title" style="margin:0">

      <span style="color:var(--text);font-size:13px;font-weight:600">🌐 全球节点延迟测速 (TCP 443)</span>

      <button class="btn btn-accent" id="pbtn" onclick="testPing()">开始测速</button>

    </div>

    <div class="ping-grid" id="pings">

      <div style="grid-column:1/-1;text-align:center;font-size:12px;color:var(--muted);padding:6px">点击右上角按钮，实时测试本机到全球 12 个区域的网络延迟</div>

    </div>

  </div>



  <div class="card">

    <div class="card-title"><span style="color:var(--text);font-size:13px;font-weight:600">📜 保活实时干预记录</span><span>/var/log/keepalive-events.jsonl</span></div>

    <div style="overflow-x:auto">

      <table><thead><tr><th>时间</th><th>当时 P95</th><th>动态阈值</th><th>动作</th><th>详情</th></tr></thead><tbody id="logs"></tbody></table>

    </div>

  </div>

</div>



<script>

const fmt = k => k >= 1024 ? (k/1024).toFixed(2)+' MB/s' : k.toFixed(1)+' KB/s';

function drawSpark(arr){

  const w=300, h=80, max=Math.max(40, ...arr);

  const pts = arr.map((v,i)=>`${(i/(arr.length-1))*w},${h-(v/max)*(h-8)-4}`).join(' ');

  const area = `0,${h} ${pts} ${w},${h}`;

  document.getElementById('spark').innerHTML = `

    <defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#38bdf8" stop-opacity="0.38"/><stop offset="100%" stop-color="#38bdf8" stop-opacity="0"/></linearGradient></defs>

    <polygon points="${area}" fill="url(#g)"/>

    <polyline points="${pts}" fill="none" stroke="#38bdf8" stroke-width="2" stroke-linejoin="round"/>`;

}

function drawRadar(vals, labels){

  const cx=123, cy=110, R=74, svg=document.getElementById('radar');

  let html='';

  [0.33,0.66,1].forEach(s=>{

    const pts=labels.map((_,i)=>{const a=-Math.PI/2+i*Math.PI/3; return `${cx+R*s*Math.cos(a)},${cy+R*s*Math.sin(a)}`;}).join(' ');

    html+=`<polygon points="${pts}" fill="none" stroke="rgba(255,255,255,0.08)" stroke-width="1"/>`;

  });

  labels.forEach((lb,i)=>{

    const a=-Math.PI/2+i*Math.PI/3;

    html+=`<line x1="${cx}" y1="${cy}" x2="${cx+R*Math.cos(a)}" y2="${cy+R*Math.sin(a)}" stroke="rgba(255,255,255,0.08)" stroke-width="1"/>`;

    const lx=cx+(R+24)*Math.cos(a), ly=cy+(R+16)*Math.sin(a);

    html+=`<text x="${lx}" y="${ly}" fill="#94a3b8" font-size="10" text-anchor="middle">${lb[0]}</text>`;

    html+=`<text x="${lx}" y="${ly+11}" fill="#e2e8f0" font-size="9" text-anchor="middle">${lb[1]}</text>`;

  });

  const dpts=vals.map((v,i)=>{

    const a=-Math.PI/2+i*Math.PI/3, r=Math.max(0.16,Math.min(1,v/100))*R;

    return `${cx+r*Math.cos(a)},${cy+r*Math.sin(a)}`;

  }).join(' ');

  html+=`<polygon points="${dpts}" fill="rgba(56,189,248,0.22)" stroke="#38bdf8" stroke-width="1.8"/>`;

  svg.innerHTML=html;

}

async function testPing(){

  const b=document.getElementById('pbtn'); b.textContent='测速中...'; b.disabled=true;

  const r=await fetch('/api/ping'); if(r.status===401) return location.reload();

  const list=await r.json();

  document.getElementById('pings').innerHTML=list.map(x=>{

    const c=x.ms<0?'#64748b':(x.ms<60?'#34d399':(x.ms<160?'#fbbf24':'#fb7185'));

    return `<div class="ping-item"><span>${x.name}</span><b style="color:${c}">${x.ms<0?'超时':x.ms+' ms'}</b></div>`;

  }).join('');

  b.textContent='重新测速'; b.disabled=false;

}

async function boost(){

  const b=document.getElementById('boostBtn'); b.disabled=true; b.textContent='🔥 小鸡奔跑中...';

  await fetch('/api/boost',{method:'POST'});

  setTimeout(()=>{b.disabled=false; b.textContent='⚡ 逗一下小鸡 (10s)';}, 10500);

}

async function logout(){

  await fetch('/api/logout',{method:'POST'}); location.reload();

}

async function load(){

  const r=await fetch('/api/data');

  if(r.status===401) return location.reload();

  const d=await r.json(); const L=d.live;

  document.getElementById('ts').textContent=new Date().toLocaleTimeString();

  document.getElementById('ip').textContent=d.geo.ip;

  document.getElementById('loc').textContent=d.geo.loc;

  document.getElementById('host').textContent=`${L.host} · 硬件遥测`;

  document.getElementById('up_d').textContent=L.up_days;

  document.getElementById('up_s').textContent='已运行 '+L.uptime;

  document.getElementById('tcp').textContent='TCP: '+L.tcp;

  document.getElementById('net_spd').textContent=`↑ ${fmt(L.net_tx_kbs)} · ↓ ${fmt(L.net_rx_kbs)}`;

  document.getElementById('net_tot').textContent=`开机累计 ↓ ${L.net_rx_gb} GB / ↑ ${L.net_tx_gb} GB`;



  const mood=document.getElementById('mood');

  if(d.running){mood.textContent='🔥 正在搬砖保活'; mood.style.color='#fb7185';}

  else if(L.cpu>60){mood.textContent='⚡ 火力全开中'; mood.style.color='#fbbf24';}

  else if(L.mem_pct>85){mood.textContent='💦 内存有点撑'; mood.style.color='#fbbf24';}

  else{mood.textContent='💤 摸鱼待机中'; mood.style.color='#34d399';}



  document.getElementById('svcs').innerHTML=Object.entries(L.services).map(([k,v])=>`<div class="svc"><span class="led ${v?'on':''}"></span><span>${k}</span></div>`).join('');

  document.getElementById('cpu_v').textContent=L.cpu.toFixed(1)+'%';

  document.getElementById('cpu_b').style.width=Math.min(100,L.cpu)+'%';

  document.getElementById('load').textContent='Load '+L.load1.toFixed(2);

  document.getElementById('cores').textContent=L.cores.map((c,i)=>`C${i+1}:${c}%`).join(' ');

  document.getElementById('mem_v').textContent=L.mem_pct+'%';

  document.getElementById('mem_b').style.width=Math.min(100,L.mem_pct)+'%';

  document.getElementById('swap').textContent='Swap '+L.swap_pct+'%';

  document.getElementById('mem_detail').textContent=`RAM 已用 ${L.mem_used} MB / 共 ${L.mem_total} MB (空闲 ${L.mem_free} MB)`;

  document.getElementById('dsk_v').textContent=L.disk_pct+'%';

  document.getElementById('dsk_b').style.width=Math.min(100,L.disk_pct)+'%';

  document.getElementById('dsk_s').textContent=`${L.disk_used}/${L.disk_total}G`;



  drawSpark(L.cpu_60s);

  document.getElementById('procs').innerHTML=L.procs.map(p=>`<div class="proc-row"><span>${p.name}</span><span style="color:var(--cyan)">${p.cpu}% / ${p.mem}%</span></div>`).join('');

  drawRadar([L.cpu, Math.min(100,(L.net_rx_kbs+L.net_tx_kbs)/20), L.disk_pct, Math.min(100,L.load1*50), L.mem_pct, L.swap_pct],

    [['CPU',L.cpu+'%'],['NET',fmt(L.net_rx_kbs+L.net_tx_kbs)],['DSK',L.disk_pct+'%'],['LOD',L.load1.toFixed(2)],['MEM',L.mem_pct+'%'],['SWP',L.swap_pct+'%']]);



  const p=document.getElementById('p95');

  p.textContent=d.p95.toFixed(2)+'%'; p.style.color=d.p95>=20?'var(--green)':'var(--amber)';

  document.getElementById('cnt').textContent=d.samples+' 个采样点';

  document.getElementById('st').innerHTML=d.running?'<span style="color:var(--rose)">● 正在补跑保活</span>':'<span style="color:var(--green)">● 静默待机中</span>';

  document.getElementById('bars').innerHTML=d.recent.map(v=>`<div class="bar" style="height:${Math.min(100,Math.max(4,v))}%;background:${v>=20?'var(--green)':'var(--cyan)'}" title="${v.toFixed(1)}%"></div>`).join('');

  const H=d.history.slice(-60);

  document.getElementById('h_cpu').innerHTML=H.map(x=>`<div class="bar" style="height:${Math.min(100,Math.max(4,x.cpu))}%;background:${x.cpu>=70?'var(--rose)':'var(--cyan)'}" title="${x.t} CPU:${x.cpu}%"></div>`).join('');

  document.getElementById('h_mem').innerHTML=H.map(x=>`<div class="bar" style="height:${Math.min(100,Math.max(4,x.mem))}%;background:var(--purple)" title="${x.t} RAM:${x.mem}%"></div>`).join('');

  document.getElementById('logs').innerHTML=d.events.length?d.events.map(e=>`<tr><td>${e.time}</td><td>${e.p95}%</td><td>${e.target}%</td><td><span class="tag t-${e.action}">${e.action}</span></td><td>${e.detail}</td></tr>`).join(''):'<tr><td colspan="5" style="color:var(--muted);text-align:center">暂无记录，等待下一个整点自动触发</td></tr>';

}

load(); setInterval(load, 2500);

</script></body></html>"""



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

http.server.HTTPServer(("0.0.0.0", 11100), H).serve_forever()

