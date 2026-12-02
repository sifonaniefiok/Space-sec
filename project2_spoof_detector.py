#!/usr/bin/env python3
import copy, json, random, sys
import numpy as np
from skyfield.api import load, wgs84

C = 299_792_458.0
GPS_L1_HZ = 1575.42e6

with open("gps_baseline.json") as f:
    baseline = json.load(f)

ts = load.timescale()
t = ts.from_datetime(__import__("datetime").datetime.fromisoformat(baseline["time_utc"]))
st = baseline["station"]
station = wgs84.latlon(st["lat"], st["lon"], elevation_m=st["elev_m"])
sats = {s.name: s for s in load.tle_file("gps-ops.tle")}

truth = {}
for entry in baseline["visible"]:
    name = entry["name"]
    topo = (sats[name] - station).at(t)
    _, _, dist = topo.altaz()
    rr = float(np.dot(topo.position.km, topo.velocity.km_per_s) / np.linalg.norm(topo.position.km)) * 1000.0
    truth[name] = {"range_km": float(dist.km), "doppler_hz": round(-GPS_L1_HZ * (rr / C), 2)}

def check(label, rx):
    print(f"\n=== {label} ===")
    residuals = [(s["range_km"] - truth[s["name"]]["range_km"]) * 1000.0 for s in rx]
    alerts = []
    for s, diff_m in zip(rx, residuals):
        dop_err = abs(s["doppler_hz"] - truth[s["name"]]["doppler_hz"])
        if abs(diff_m) > 1000.0:
            alerts.append(f"{s['name']}: Range anomaly {diff_m:+.1f} m")
        if dop_err > 150.0:
            alerts.append(f"{s['name']}: Doppler mismatch {dop_err:.1f} Hz")
    if abs(np.mean(residuals)) > 30.0 and np.std(residuals) < 25.0:
        alerts.append(f"COMMON-MODE REPLAY: Uniform {np.mean(residuals):+.1f} m shift across all SVs!")
    print("\n".join(f"  [ALERT] {a}" for a in alerts) if alerts else "  [CLEAN] Physics & Doppler verified.")

clean = [{"name": s["name"], "range_km": s["pseudorange_km"] + random.gauss(0, 0.002),
          "doppler_hz": truth[s["name"]]["doppler_hz"]} for s in baseline["visible"]]
check("1. Normal Receiver (Kyrenia)", clean)

replay = copy.deepcopy(clean)
for s in replay: s["range_km"] += 449.688  # 1.5 ms replay delay
check("2. Meaconing / Replay Attack", replay)

static = copy.deepcopy(clean)
for s in static: s["doppler_hz"] = 0.0
check("3. Static Ground SDR Spoofer", static)
