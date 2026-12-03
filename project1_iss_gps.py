#!/usr/bin/env python3
"""Project 1: satellite pass prediction, RF Doppler and GPS visibility baseline.

Propagates NORAD TLEs with SGP4 (Skyfield) for a ground station (default: Kyrenia),
prints ISS passes with the Doppler shift of the 145.800 MHz amateur downlink, lists the
GPS satellites above a minimum elevation with their geometric range, and writes that
list to ``gps_baseline.json`` so Project 2 can use it as a clean reference.

Usage:
    python project1_iss_gps.py
"""

import json
import os
import sys
import time
from datetime import timedelta, timezone

import numpy as np
from skyfield.api import load, wgs84

STATION_NAME = "Kyrenia"
LAT, LON, ELEV_M = 35.3364, 33.3173, 10.0
ISS_URL = "https://celestrak.org/NORAD/elements/gp.php?CATNR=25544&FORMAT=tle"
GPS_URL = "https://celestrak.org/NORAD/elements/gp.php?GROUP=gps-ops&FORMAT=tle"
F0_HZ = 145.800e6  # ISS amateur-radio downlink
C = 299_792_458.0  # speed of light, m/s
PASS_MIN_ELEV = 10.0  # deg, ISS pass threshold
GPS_MIN_ELEV = 15.0  # deg, GPS visibility threshold
EVENT_NAMES = ["Rise (AOS)", "Max Elevation (TCA)", "Set (LOS)"]
LOCAL_TZ = timezone(timedelta(hours=2))  # Cyprus winter time (EET); display only


def _fresh(filename, max_age_h=2.0):
    return os.path.exists(filename) and (time.time() - os.path.getmtime(filename)) < max_age_h * 3600


def fetch_tle_text(url, filename):
    """Download TLEs via Skyfield's loader, re-using the cached file for up to 2 hours."""
    return load.tle_file(url, filename=filename, reload=not _fresh(filename))


def range_rate_m_s(sat, station, t):
    """Radial velocity of ``sat`` as seen from ``station`` (m/s, positive = receding)."""
    topo = (sat - station).at(t)
    pos = topo.position.km
    vel = topo.velocity.km_per_s
    return float(np.dot(pos, vel) / np.linalg.norm(pos)) * 1000.0


def doppler_hz(sat, station, t, f0_hz=F0_HZ):
    """Doppler shift in Hz of a ``f0_hz`` downlink (positive = approaching, frequency up)."""
    return -f0_hz * range_rate_m_s(sat, station, t) / C


def iss_passes(iss, station, ts, t0, hours=24):
    t1 = ts.from_datetime(t0.utc_datetime() + timedelta(hours=hours))
    times, events = iss.find_events(station, t0, t1, altitude_degrees=PASS_MIN_ELEV)
    print(f"Upcoming ISS passes over {STATION_NAME} (next {hours} h, > {PASS_MIN_ELEV:.0f} deg):")
    print("-" * 92)
    for t, ev in zip(times, events, strict=True):
        alt, az, _ = (iss - station).at(t).altaz()
        dop = doppler_hz(iss, station, t)
        local = t.astimezone(LOCAL_TZ).strftime("%H:%M:%S")
        print(
            f"{t.utc_strftime('%Y-%m-%d %H:%M:%S UTC')} ({local} local) | "
            f"{EVENT_NAMES[ev]:<19} | Alt {alt.degrees:5.1f} | Az {az.degrees:6.1f} | "
            f"Doppler {dop:+8.1f} Hz"
        )
    return times, events


def gps_visibility(sats, station, t, min_elev=GPS_MIN_ELEV):
    """Return the satellites above ``min_elev`` as a list of dicts, highest first."""
    vis = []
    for name, sat in sats:
        alt, az, dist = (sat - station).at(t).altaz()
        if alt.degrees > min_elev:
            vis.append(
                {
                    "name": name,
                    "elevation_deg": round(float(alt.degrees), 2),
                    "azimuth_deg": round(float(az.degrees), 2),
                    "pseudorange_km": round(float(dist.km), 3),
                }
            )
    vis.sort(key=lambda r: -r["elevation_deg"])
    return vis


def build_baseline(vis, t, station_name=STATION_NAME, lat=LAT, lon=LON, elev_m=ELEV_M):
    return {
        "station": {"name": station_name, "lat": lat, "lon": lon, "elev_m": elev_m},
        "time_utc": t.utc_iso(),
        "min_elevation_deg": GPS_MIN_ELEV,
        "visible": vis,
    }


def main():
    ts = load.timescale()
    station = wgs84.latlon(LAT, LON, elevation_m=ELEV_M)
    try:
        iss = fetch_tle_text(ISS_URL, "iss.tle")[0]
        gps = [(s.name, s) for s in fetch_tle_text(GPS_URL, "gps-ops.tle")]
    except Exception as exc:  # network down, CelesTrak rate limit, bad cache, ...
        sys.exit(f"Could not download TLEs from CelesTrak: {exc}\nCheck your connection and retry.")
    if not gps:
        sys.exit("CelesTrak returned no GPS satellites (rate-limited?). Wait a few minutes and retry.")

    t0 = ts.now()
    age_days = t0 - iss.epoch
    print(f"ISS TLE epoch: {iss.epoch.utc_strftime('%Y-%m-%d %H:%M UTC')} (age {age_days:.1f} days)\n")

    iss_passes(iss, station, ts, t0)
    vis = gps_visibility(gps, station, t0)

    print(f"\nGPS satellites above {GPS_MIN_ELEV:.0f} deg over {STATION_NAME} ({len(vis)} of {len(gps)}):")
    print("-" * 70)
    print(f"{'Satellite':<24}{'Elev':>8}{'Azim':>9}{'Range (km)':>16}")
    for r in vis:
        print(f"{r['name']:<24}{r['elevation_deg']:>8.1f}{r['azimuth_deg']:>9.1f}{r['pseudorange_km']:>16,.1f}")

    with open("gps_baseline.json", "w") as f:
        json.dump(build_baseline(vis, t0), f, indent=2)
    print("\nBaseline saved -> gps_baseline.json")


if __name__ == "__main__":
    main()
