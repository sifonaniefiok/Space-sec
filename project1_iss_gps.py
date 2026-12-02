#!/usr/bin/env python3
import argparse
import json
import os
import sys
import time
from datetime import timedelta, timezone
import numpy as np
from skyfield.api import EarthSatellite, load, wgs84

STATION_NAME = "Kyrenia"
LAT, LON, ELEV_M = 35.3364, 33.3173, 10.0
ISS_URL = "https://celestrak.org"
GPS_URL = "https://celestrak.org"
F0_HZ = 145.800e6
C = 299_792_458.0
PASS_MIN_ELEV = 10.0
GPS_MIN_ELEV = 15.0
EVENT_NAMES = ["Rise (AOS)", "Max Elevation (TCA)", "Set (LOS)"]

def _fresh(filename, max_age_h=2.0):
    return os.path.exists(filename) and (time.time() - os.path.getmtime(filename)) < max_age_h * 3600

def fetch_tle_text(url, filename):
    return load.tle_file(url, filename=filename, reload=not _fresh(filename))

def doppler_hz(sat, station, t):
    topo = (sat - station).at(t)
    pos = topo.position.km
    vel = topo.velocity.km_per_s
    range_rate_m_s = float(np.dot(pos, vel) / np.linalg.norm(pos)) * 1000.0
    return -F0_HZ * range_rate_m_s / C

def iss_passes(iss, station, ts, t0):
    t1 = ts.from_datetime(t0.utc_datetime() + timedelta(hours=24))
    times, events = iss.find_events(station, t0, t1, altitude_degrees=PASS_MIN_ELEV)
    print(f"Upcoming ISS passes over {STATION_NAME} (next 24 h, > {PASS_MIN_ELEV:.0f} deg):")
    print("-" * 92)
    local_tz = timezone(timedelta(hours=2))
    for t, ev in zip(times, events):
        alt, az, _ = (iss - station).at(t).altaz()
        dop = doppler_hz(iss, station, t)
        local = t.astimezone(local_tz).strftime("%H:%M:%S")
        print(f"{t.utc_strftime('%Y-%m-%d %H:%M:%S UTC')} ({local} local) | "
              f"{EVENT_NAMES[ev]:<19} | Alt {alt.degrees:5.1f} | Az {az.degrees:6.1f} | "
              f"Doppler {dop:+8.1f} Hz")

def gps_visibility(sats, station, t):
    vis = []
    for name, sat in sats:
        alt, az, dist = (sat - station).at(t).altaz()
        if alt.degrees > GPS_MIN_ELEV:
            vis.append({
                "name": name,
                "elevation_deg": round(float(alt.degrees), 2),
                "azimuth_deg": round(float(az.degrees), 2),
                "pseudorange_km": round(float(dist.km), 3),
            })
    vis.sort(key=lambda r: -r["elevation_deg"])
    return vis

def main():
    ts = load.timescale()
    station = wgs84.latlon(LAT, LON, elevation_m=ELEV_M)
    iss = {s.name: s for s in fetch_tle_text(ISS_URL, "iss.tle")}["ISS (ZARYA)"]
    gps = [(s.name, s) for s in fetch_tle_text(GPS_URL, "gps-ops.tle")]
    t0 = ts.now()

    iss_passes(iss, station, ts, t0)
    vis = gps_visibility(gps, station, t0)

    print(f"\nGPS satellites above {GPS_MIN_ELEV:.0f} deg over {STATION_NAME} ({len(vis)} of {len(gps)}):")
    print("-" * 70)
    for r in vis:
        print(f"{r['name']:<24}{r['elevation_deg']:>8.1f}{r['azimuth_deg']:>9.1f}{r['pseudorange_km']:>16,.1f}")

    baseline = {
        "station": {"name": STATION_NAME, "lat": LAT, "lon": LON, "elev_m": ELEV_M},
        "time_utc": t0.utc_iso(),
        "min_elevation_deg": GPS_MIN_ELEV,
        "visible": vis,
    }
    with open("gps_baseline.json", "w") as f:
        json.dump(baseline, f, indent=2)
    print("\nBaseline saved -> gps_baseline.json")

if __name__ == "__main__":
    main()
