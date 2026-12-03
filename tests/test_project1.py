import json
from datetime import timedelta

import numpy as np
import pytest
from skyfield.api import load, wgs84

import project1_iss_gps as p1
from tests.fixtures import load_gps, load_iss

ts = load.timescale()
STATION = wgs84.latlon(p1.LAT, p1.LON, elevation_m=p1.ELEV_M)


@pytest.fixture(scope="module")
def iss_events():
    iss = load_iss(ts)
    t0 = iss.epoch
    t1 = ts.from_datetime(t0.utc_datetime().replace(microsecond=0) + timedelta(hours=24))
    times, events = iss.find_events(STATION, t0, t1, altitude_degrees=p1.PASS_MIN_ELEV)
    return iss, times, events


def test_constants_point_at_real_celestrak_queries():
    # Regression: both URLs once lost their query string and fetched the CelesTrak home page.
    assert "CATNR=25544" in p1.ISS_URL and "FORMAT=tle" in p1.ISS_URL
    assert "GROUP=gps-ops" in p1.GPS_URL and "FORMAT=tle" in p1.GPS_URL


def test_iss_has_passes_with_complete_rise_peak_set_sequences(iss_events):
    _, _, events = iss_events
    assert len(events) >= 3
    assert {0, 1, 2} <= set(int(e) for e in events)


def test_doppler_sign_and_magnitude_over_a_pass(iss_events):
    iss, times, events = iss_events
    seen = {0: [], 1: [], 2: []}
    for t, ev in zip(times, events, strict=True):
        seen[int(ev)].append(p1.doppler_hz(iss, STATION, t))
    # Approaching at rise -> frequency above nominal; receding at set -> below; ~0 at closest approach.
    assert all(1_500 < d < 4_000 for d in seen[0]), seen[0]
    assert all(-4_000 < d < -1_500 for d in seen[2]), seen[2]
    assert all(abs(d) < 400 for d in seen[1]), seen[1]


def test_doppler_is_minus_f0_over_c_times_range_rate(iss_events):
    iss, times, _ = iss_events
    t = times[0]
    rr = p1.range_rate_m_s(iss, STATION, t)
    assert p1.doppler_hz(iss, STATION, t) == pytest.approx(-p1.F0_HZ * rr / p1.C)
    # Doubling the carrier doubles the shift.
    assert p1.doppler_hz(iss, STATION, t, f0_hz=2 * p1.F0_HZ) == pytest.approx(2 * p1.doppler_hz(iss, STATION, t))


def test_range_rate_matches_central_finite_difference(iss_events):
    iss, times, _ = iss_events
    t = times[0]  # rise: large, well-conditioned range rate
    half = timedelta(seconds=0.5)
    r_before = (iss - STATION).at(ts.from_datetime(t.utc_datetime() - half)).distance().m
    r_after = (iss - STATION).at(ts.from_datetime(t.utc_datetime() + half)).distance().m
    assert p1.range_rate_m_s(iss, STATION, t) == pytest.approx(r_after - r_before, rel=0.01)
    assert p1.range_rate_m_s(iss, STATION, t) < -1_000  # approaching at several km/s


def test_gps_visibility_filters_sorts_and_reports_meo_ranges():
    _, sats, epoch = load_gps(ts)
    vis = p1.gps_visibility(list(sats.items()), STATION, epoch)
    assert len(vis) >= 4  # enough for a position fix
    elevs = [v["elevation_deg"] for v in vis]
    assert elevs == sorted(elevs, reverse=True)
    assert all(e > p1.GPS_MIN_ELEV for e in elevs)
    for v in vis:
        assert 20_000 < v["pseudorange_km"] < 26_500  # GPS orbit radius ~26,560 km
        assert 0 <= v["azimuth_deg"] < 360


def test_gps_visibility_respects_threshold():
    _, sats, epoch = load_gps(ts)
    low = p1.gps_visibility(list(sats.items()), STATION, epoch, min_elev=5.0)
    high = p1.gps_visibility(list(sats.items()), STATION, epoch, min_elev=45.0)
    assert len(low) > len(high)
    assert {v["name"] for v in high} <= {v["name"] for v in low}


def test_baseline_is_json_serialisable_and_has_what_project2_needs():
    _, sats, epoch = load_gps(ts)
    vis = p1.gps_visibility(list(sats.items()), STATION, epoch)
    baseline = json.loads(json.dumps(p1.build_baseline(vis, epoch)))
    assert set(baseline) == {"station", "time_utc", "min_elevation_deg", "visible"}
    assert baseline["station"]["name"] == "Kyrenia"
    assert baseline["time_utc"].endswith("Z")
    assert all({"name", "pseudorange_km", "elevation_deg", "azimuth_deg"} <= set(v) for v in baseline["visible"])
    assert np.isclose(baseline["station"]["lat"], 35.3364)
