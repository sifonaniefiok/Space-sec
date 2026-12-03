#!/usr/bin/env python3
"""Project 2: physics-based GNSS spoofing / replay detector (simulation).

Takes the clean baseline written by Project 1 (``gps_baseline.json`` + ``gps-ops.tle``),
computes the *expected* geometric range and L1 Doppler of every visible satellite from SGP4,
then compares three simulated receivers against that physics:

  1. normal receiver            -> must stay clean
  2. meaconing / replay (+1.5 ms) -> range anomaly on every SV + common-mode shift
  3. static ground SDR spoofer  -> zero Doppler, which contradicts satellite motion

Usage:
    python project1_iss_gps.py        # creates gps_baseline.json and gps-ops.tle
    python project2_spoof_detector.py
"""

import copy
import json
import random
from datetime import datetime

import numpy as np
from skyfield.api import load, wgs84

C = 299_792_458.0
GPS_L1_HZ = 1575.42e6

RANGE_ANOMALY_M = 1000.0  # per-SV range residual that raises an alert
DOPPLER_ERR_HZ = 150.0  # per-SV Doppler residual that raises an alert
COMMON_MODE_MEAN_M = 30.0  # mean residual treated as a constellation-wide shift ...
COMMON_MODE_STD_M = 25.0  # ... if the spread across SVs is this small
REPLAY_DELAY_KM = C * 1.5e-3 / 1000.0  # 1.5 ms replay delay = 449.688 km


def parse_utc(iso):
    """Parse the ``...Z`` timestamp written by Skyfield (works on Python 3.9+)."""
    return datetime.fromisoformat(iso.replace("Z", "+00:00"))


def expected_truth(baseline, sats, ts):
    """Expected range (km) and L1 Doppler (Hz) for each satellite in the baseline.

    ``sats`` maps satellite name -> Skyfield EarthSatellite.
    """
    t = ts.from_datetime(parse_utc(baseline["time_utc"]))
    st = baseline["station"]
    station = wgs84.latlon(st["lat"], st["lon"], elevation_m=st["elev_m"])
    truth = {}
    for entry in baseline["visible"]:
        name = entry["name"]
        topo = (sats[name] - station).at(t)
        _, _, dist = topo.altaz()
        pos = topo.position.km
        rr = float(np.dot(pos, topo.velocity.km_per_s) / np.linalg.norm(pos)) * 1000.0
        truth[name] = {"range_km": float(dist.km), "doppler_hz": round(-GPS_L1_HZ * (rr / C), 2)}
    return truth


def check(rx, truth):
    """Compare receiver measurements ``rx`` with the physics ``truth``; return alert strings."""
    residuals = [(s["range_km"] - truth[s["name"]]["range_km"]) * 1000.0 for s in rx]
    alerts = []
    for s, diff_m in zip(rx, residuals, strict=True):
        dop_err = abs(s["doppler_hz"] - truth[s["name"]]["doppler_hz"])
        if abs(diff_m) > RANGE_ANOMALY_M:
            alerts.append(f"{s['name']}: Range anomaly {diff_m:+.1f} m")
        if dop_err > DOPPLER_ERR_HZ:
            alerts.append(f"{s['name']}: Doppler mismatch {dop_err:.1f} Hz")
    if residuals and abs(np.mean(residuals)) > COMMON_MODE_MEAN_M and np.std(residuals) < COMMON_MODE_STD_M:
        alerts.append(f"COMMON-MODE REPLAY: Uniform {np.mean(residuals):+.1f} m shift across all SVs!")
    return alerts


def simulate_clean(baseline, truth, rng=random, noise_km=0.002):
    """A well-behaved receiver: baseline range + 2 m Gaussian noise, true Doppler."""
    return [
        {
            "name": s["name"],
            "range_km": s["pseudorange_km"] + rng.gauss(0, noise_km),
            "doppler_hz": truth[s["name"]]["doppler_hz"],
        }
        for s in baseline["visible"]
    ]


def simulate_replay(clean, delay_km=REPLAY_DELAY_KM):
    """Meaconing / replay: every pseudorange delayed by the same amount."""
    out = copy.deepcopy(clean)
    for s in out:
        s["range_km"] += delay_km
    return out


def simulate_static_spoofer(clean):
    """Ground SDR spoofer: signals look stationary, so Doppler is zero."""
    out = copy.deepcopy(clean)
    for s in out:
        s["doppler_hz"] = 0.0
    return out


def report(label, alerts):
    print(f"\n=== {label} ===")
    print("\n".join(f"  [ALERT] {a}" for a in alerts) if alerts else "  [CLEAN] Physics & Doppler verified.")


def main():
    with open("gps_baseline.json") as f:
        baseline = json.load(f)
    ts = load.timescale()
    sats = {s.name: s for s in load.tle_file("gps-ops.tle")}
    truth = expected_truth(baseline, sats, ts)

    clean = simulate_clean(baseline, truth)
    report("1. Normal Receiver (Kyrenia)", check(clean, truth))
    report("2. Meaconing / Replay Attack", check(simulate_replay(clean), truth))
    report("3. Static Ground SDR Spoofer", check(simulate_static_spoofer(clean), truth))


if __name__ == "__main__":
    main()
