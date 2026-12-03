"""Offline fixtures: no network, fully deterministic."""

from skyfield.api import EarthSatellite, load

# Classic ISS TLE (epoch 2014-01-20). Used only because SGP4 is accurate near a TLE's own epoch.
ISS_TLE = (
    "ISS (ZARYA)",
    "1 25544U 98067A   14020.93268519  .00009878  00000-0  18200-3 0  5082",
    "2 25544  51.6498 109.4756 0003572  55.9686 274.8005 15.49815350868473",
)

# Fixed epoch of the synthetic GPS constellation: 2026-12-02 12:00:00 UTC (day-of-year 336).
GPS_EPOCH_YYDDD = "26336.50000000"


def tle_checksum(line):
    total = 0
    for ch in line[:68]:
        if ch.isdigit():
            total += int(ch)
        elif ch == "-":
            total += 1
    return total % 10


def synthetic_gps_tles(n_planes=6, per_plane=5):
    """GPS-like constellation (55 deg inclination, ~12 h period, e = 0.005).

    These are NOT real satellites; they only give the tests realistic MEO geometry.
    """
    out, prn = [], 0
    for p in range(n_planes):
        for k in range(per_plane):
            prn += 1
            sat = 40000 + prn
            raan = p * 60.0
            ma = (k * 360.0 / per_plane + p * 15.0) % 360
            l1 = f"1 {sat:05d}U 20001A   {GPS_EPOCH_YYDDD}  .00000000  00000-0  00000-0 0  999"
            l2 = f"2 {sat:05d} {55.0:8.4f} {raan:8.4f} 0050000 {0.0:8.4f} {ma:8.4f} {2.00563:11.8f}{1:5d}"
            assert len(l1) == 68 and len(l2) == 68, (len(l1), len(l2))
            out.append((f"TESTGPS PRN {prn:02d}", l1 + str(tle_checksum(l1)), l2 + str(tle_checksum(l2))))
    return out


def load_iss(ts=None):
    ts = ts or load.timescale()
    name, l1, l2 = ISS_TLE
    return EarthSatellite(l1, l2, name, ts)


def load_gps(ts=None):
    """Return (ts, {name: EarthSatellite}, epoch_time)."""
    ts = ts or load.timescale()
    sats = {n: EarthSatellite(a, b, n, ts) for n, a, b in synthetic_gps_tles()}
    epoch = next(iter(sats.values())).epoch
    return ts, sats, epoch
