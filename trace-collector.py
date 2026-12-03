
#!/usr/bin/env python3

import json, os, signal, sys, time



ts = sys.argv[1] if len(sys.argv) > 1 else time.strftime("%Y-%m-%d %H:%M:%S")

pts = []

t0 = time.time()

stop = False

live_path = "/tmp/keepalive-live-trace.json"

log_path = "/var/log/keepalive-traces.jsonl"



def on_term(*_):

    global stop

    stop = True



signal.signal(signal.SIGTERM, on_term)

signal.signal(signal.SIGINT, on_term)



def read_stat():

    with open("/proc/stat") as f:

        v = [int(x) for x in f.readline().split()[1:8]]

    return sum(v), v[3] + v[4]



def flush_live():

    tmp = live_path + ".tmp"

    with open(tmp, "w", encoding="utf-8") as f:

        json.dump({"ts": ts, "pts": pts}, f, ensure_ascii=False)

    os.replace(tmp, live_path)



p_tot, p_idl = read_stat()

flush_live()

while not stop:

    time.sleep(2)

    if stop:

        break

    c_tot, c_idl = read_stat()

    dt = max(1, c_tot - p_tot)

    cpu = round(100.0 * (dt - (c_idl - p_idl)) / dt, 1)

    pts.append([round(time.time() - t0, 1), max(0.0, min(100.0, cpu))])

    p_tot, p_idl = c_tot, c_idl

    flush_live()



lines = []

if os.path.exists(log_path):

    try:

        with open(log_path, encoding="utf-8") as f:

            lines = f.read().splitlines()[-199:]

    except Exception:

        lines = []

lines.append(json.dumps({"ts": ts, "pts": pts}, ensure_ascii=False))

with open(log_path, "w", encoding="utf-8") as f:

    f.write("\n".join(lines) + "\n")

try:

    os.remove(live_path)

except Exception:

    pass

