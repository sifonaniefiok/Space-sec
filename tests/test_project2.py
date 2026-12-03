import random

import pytest
from skyfield.api import load, wgs84

import project1_iss_gps as p1
import project2_spoof_detector as p2
from tests.fixtures import load_gps

ts = load.timescale()


@pytest.fixture(scope="module")
def world():
    _, sats, epoch = load_gps(ts)
    station = wgs84.latlon(p1.LAT, p1.LON, elevation_m=p1.ELEV_M)
    vis = p1.gps_visibility(list(sats.items()), station, epoch)
    baseline = p1.build_baseline(vis, epoch)
    truth = p2.expected_truth(baseline, sats, ts)
    return baseline, truth


def test_replay_delay_constant_is_1_5_ms_of_light_travel():
    assert p2.REPLAY_DELAY_KM == pytest.approx(449.688, abs=1e-3)


def test_parse_utc_handles_skyfield_z_suffix_and_is_timezone_aware():
    dt = p2.parse_utc("2026-12-02T12:00:00Z")
    assert dt.tzinfo is not None and dt.utcoffset().total_seconds() == 0


def test_truth_matches_baseline_geometry(world):
    baseline, truth = world
    assert set(truth) == {v["name"] for v in baseline["visible"]}
    for v in baseline["visible"]:
        # The baseline pseudorange is rounded to 1 m, so truth must agree to that precision.
        assert truth[v["name"]]["range_km"] == pytest.approx(v["pseudorange_km"], abs=0.002)
        assert abs(truth[v["name"]]["doppler_hz"]) < 5_000  # GPS L1 Doppler never exceeds ~5 kHz


def test_clean_receiver_never_false_alarms(world):
    baseline, truth = world
    for seed in range(200):
        clean = p2.simulate_clean(baseline, truth, random.Random(seed))
        assert p2.check(clean, truth) == [], f"false alarm with seed {seed}"


def test_meaconing_replay_is_flagged_on_every_sv_and_as_common_mode(world):
    baseline, truth = world
    clean = p2.simulate_clean(baseline, truth, random.Random(1))
    alerts = p2.check(p2.simulate_replay(clean), truth)
    flagged = {a.split(":")[0] for a in alerts if "Range anomaly" in a}
    assert flagged == set(truth)
    assert any(a.startswith("COMMON-MODE REPLAY") for a in alerts)
    assert any("+449688." in a or "+449687." in a for a in alerts)


def test_static_ground_spoofer_is_flagged_by_doppler_only(world):
    baseline, truth = world
    clean = p2.simulate_clean(baseline, truth, random.Random(2))
    alerts = p2.check(p2.simulate_static_spoofer(clean), truth)
    assert any("Doppler mismatch" in a for a in alerts)
    assert not any("Range anomaly" in a for a in alerts)
    # Only satellites whose true Doppler exceeds the threshold can be flagged.
    expected = {n for n, t in truth.items() if abs(t["doppler_hz"]) > p2.DOPPLER_ERR_HZ}
    assert {a.split(":")[0] for a in alerts} == expected


def test_moderate_common_mode_shift_is_caught_without_per_sv_range_alerts(world):
    baseline, truth = world
    clean = p2.simulate_clean(baseline, truth, random.Random(3))
    alerts = p2.check(p2.simulate_replay(clean, delay_km=0.100), truth)  # +100 m on every SV
    assert [a for a in alerts if "Range anomaly" in a] == []
    assert any(a.startswith("COMMON-MODE REPLAY") for a in alerts)


def test_known_limit_shift_below_thresholds_goes_undetected(world):
    """Documents the detector's blind spot: a 10 m uniform shift is inside the noise/clock budget."""
    baseline, truth = world
    clean = p2.simulate_clean(baseline, truth, random.Random(4))
    assert p2.check(p2.simulate_replay(clean, delay_km=0.010), truth) == []


def test_single_satellite_spoof_is_flagged_individually(world):
    baseline, truth = world
    clean = p2.simulate_clean(baseline, truth, random.Random(5))
    clean[0]["range_km"] += 5.0  # +5 km on one SV only
    alerts = p2.check(clean, truth)
    assert len(alerts) == 1 and clean[0]["name"] in alerts[0] and "Range anomaly" in alerts[0]


def test_check_handles_empty_input(world):
    _, truth = world
    assert p2.check([], truth) == []
