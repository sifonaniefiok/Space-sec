import numpy as np
import pytest

xr = pytest.importorskip("xarray")

import rinex_monitor as rm  # noqa: E402

N_EPOCHS, N_SV, DT = 60, 8, 30.0


def make_obs(seed=0, dropout=None):
    """Synthetic but self-consistent GPS observations: P(t) = P0 + rate*t, D1 = -rate/lambda."""
    rng = np.random.default_rng(seed)
    t = np.datetime64("2025-01-01T00:00:00", "ns") + (np.arange(N_EPOCHS) * DT * 1e9).astype("timedelta64[ns]")
    secs = np.arange(N_EPOCHS) * DT
    rate = rng.uniform(-600, 600, N_SV)  # m/s, typical GPS range-rate span
    p0 = rng.uniform(20_500e3, 25_000e3, N_SV)
    P = p0[None, :] + secs[:, None] * rate[None, :] + rng.normal(0, 0.3, (N_EPOCHS, N_SV))
    D = np.tile(-rate / rm.WAVELENGTH_L1, (N_EPOCHS, 1)) + rng.normal(0, 0.05, (N_EPOCHS, N_SV))
    S = rng.uniform(38, 46, (N_EPOCHS, N_SV))
    if dropout:
        sv_idx, a, b = dropout
        P[a:b, sv_idx] = np.nan
        D[a:b, sv_idx] = np.nan
        S[a:b, sv_idx] = np.nan
    return xr.Dataset(
        {"C1C": (("time", "sv"), P), "D1C": (("time", "sv"), D), "S1C": (("time", "sv"), S)},
        coords={"time": t, "sv": [f"G{i + 1:02d}" for i in range(N_SV)]},
    )


def alerts_of(results):
    return [(i, a) for i, r in enumerate(results) for a in r["alerts"]]


def test_clean_data_raises_no_alerts():
    assert alerts_of(rm.scan(make_obs(), N_EPOCHS)) == []


def test_clean_data_no_false_alarms_across_seeds():
    for seed in range(25):
        assert alerts_of(rm.scan(make_obs(seed), N_EPOCHS)) == [], seed


def test_snr_surge_is_detected_from_the_injection_epoch():
    attacked = rm.inject_attack(make_obs(), "snr", 30)
    found = alerts_of(rm.scan(attacked, N_EPOCHS))
    assert found and all("C/N0 surge" in a for _, a in found)
    assert min(i for i, _ in found) == 30 and max(i for i, _ in found) == N_EPOCHS - 1


def test_common_mode_jump_is_detected_exactly_once_at_the_step():
    attacked = rm.inject_attack(make_obs(), "jump", 30)
    found = alerts_of(rm.scan(attacked, N_EPOCHS))
    assert [i for i, _ in found] == [30]
    assert "Common-mode pseudorange jump" in found[0][1] and "across 8 SVs" in found[0][1]
    jump_m = float(found[0][1].split("jump ")[1].split(" m")[0])
    assert jump_m == pytest.approx(300.0, abs=5.0)


def test_pull_off_ramp_is_caught_by_code_doppler_check():
    attacked = rm.inject_attack(make_obs(), "ramp", 30)
    found = alerts_of(rm.scan(attacked, N_EPOCHS))
    assert any("Code/Doppler mismatch" in a for _, a in found)
    assert min(i for i, _ in found) > 30  # first ramped epoch is the reference point


def test_satellite_dropout_does_not_cause_false_alarms():
    """Regression: dt must be measured per SV, not from the previous epoch of any SV."""
    obs = make_obs(dropout=(2, 20, 25))
    assert alerts_of(rm.scan(obs, N_EPOCHS)) == []


def test_injection_does_not_modify_the_original_dataset():
    obs = make_obs()
    before = obs["C1C"].values.copy()
    rm.inject_attack(obs, "jump", 10)
    assert np.array_equal(obs["C1C"].values, before)


def test_max_epochs_limits_the_scan():
    assert len(rm.scan(make_obs(), 12)) == 12


def test_unknown_attack_and_missing_observables_are_reported():
    with pytest.raises(ValueError):
        rm.inject_attack(make_obs(), "teleport", 5)
    with pytest.raises(ValueError):
        rm.scan(make_obs().drop_vars(["C1C"]), 5)


def test_works_without_doppler_or_snr_columns():
    obs = make_obs().drop_vars(["D1C", "S1C"])
    assert alerts_of(rm.scan(obs, N_EPOCHS)) == []


def test_report_counts_alerts(capsys):
    attacked = rm.inject_attack(make_obs(), "snr", 30)
    total = rm.print_report(rm.scan(attacked, N_EPOCHS))
    out = capsys.readouterr().out
    assert total == 30 and "30 anomalies flagged" in out
