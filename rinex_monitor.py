#!/usr/bin/env python3
"""
Real-World RINEX GNSS Spoofing & Interference Monitor

Analyzes RINEX observation (.obs / .rnx) files for:
  1. Sudden C/N0 (SNR) power surges (SDR spoofer overpowering real signals)
  2. Code-Doppler kinematic divergence (meaconing / replay desynchronisation)
  3. Sudden common-mode pseudorange jumps across the constellation

Validation by injection: ``--inject snr|jump|ramp`` adds a synthetic attack to the loaded data
so you can check that the detector fires on an attack and stays quiet on the untouched file.

    python rinex_monitor.py --obs station.rnx --epochs 120
    python rinex_monitor.py --obs station.rnx --epochs 120 --inject jump
"""

import argparse
import glob
import os
import sys

import numpy as np

C = 299_792_458.0
GPS_L1_HZ = 1575.42e6
WAVELENGTH_L1 = C / GPS_L1_HZ

# Forensic thresholds
SNR_SPIKE_DBHZ = 52.0  # unusually high signal power ...
SNR_MIN_SVS = 3  # ... on at least this many SVs in the same epoch
CODE_DOPPLER_MAX_ERR_MS = 25.0  # max mismatch between d(pseudorange)/dt and Doppler (m/s)
COMMON_MODE_JUMP_M = 150.0  # simultaneous range jump across the constellation (m)
COMMON_MODE_MIN_SVS = 4
INJECT_KINDS = ("snr", "jump", "ramp")


def find_sample_rinex():
    """Locate a RINEX observation file bundled with georinex (if any)."""
    import georinex as gr

    pkg_dir = os.path.dirname(gr.__file__)
    search_roots = [pkg_dir, os.path.abspath(os.path.join(pkg_dir, ".."))]
    obs_files = []
    for root in search_roots:
        obs_files.extend(glob.glob(os.path.join(root, "**", "*.*o"), recursive=True))
        obs_files.extend(glob.glob(os.path.join(root, "**", "*O.rnx"), recursive=True))
    return obs_files[0] if obs_files else None


def pick_observables(obs):
    """Return (code, doppler, snr) variable names present in the dataset (None if absent)."""
    have = list(obs.data_vars)
    code = next((v for v in ("C1C", "C1", "P1") if v in have), None)
    dopp = next((v for v in ("D1C", "D1") if v in have), None)
    snr = next((v for v in ("S1C", "S1") if v in have), None)
    return code, dopp, snr


def inject_attack(obs, kind, start_idx):
    """Return a deep copy of ``obs`` with a synthetic attack starting at epoch ``start_idx``.

    snr  : C/N0 forced to 55 dB-Hz on every SV (overpowering SDR spoofer)
    jump : +300 m pseudorange step on every SV at one epoch (clock/replay jump)
    ramp : pseudorange pulled away at 60 m/s while Doppler is untouched (pull-off attack)
    """
    code, _, snr = pick_observables(obs)
    out = obs.copy(deep=True)
    n = out.sizes["time"]
    if kind == "snr":
        if snr is None:
            raise ValueError("dataset has no SNR observable to inject into")
        arr = out[snr].values
        arr[start_idx:, :] = np.where(np.isnan(arr[start_idx:, :]), np.nan, 55.0)
        out[snr].values = arr
    elif kind == "jump":
        arr = out[code].values
        arr[start_idx:, :] += 300.0
        out[code].values = arr
    elif kind == "ramp":
        t = out.time.values.astype("datetime64[ns]").astype("int64") * 1e-9
        arr = out[code].values
        for i in range(start_idx, n):
            arr[i, :] += 60.0 * (t[i] - t[start_idx])
        out[code].values = arr
    else:
        raise ValueError(f"unknown attack kind {kind!r}; choose from {INJECT_KINDS}")
    return out


def scan(obs, max_epochs=50):
    """Scan a RINEX observation dataset (georinex/xarray layout: dims time, sv).

    Returns a list of ``{"epoch": str, "tracked": int, "alerts": [str, ...]}``, one per epoch.
    """
    code_var, dopp_var, snr_var = pick_observables(obs)
    if not code_var:
        raise ValueError(f"No pseudorange observable found in {list(obs.data_vars)}")

    times = obs.time.values[:max_epochs]
    svs = [str(s) for s in obs.sv.values]
    P = obs[code_var].transpose("time", "sv").values[:max_epochs]
    D = obs[dopp_var].transpose("time", "sv").values[:max_epochs] if dopp_var else None
    S = obs[snr_var].transpose("time", "sv").values[:max_epochs] if snr_var else None
    secs = times.astype("datetime64[ns]").astype("int64") * 1e-9

    prev = {}  # sv -> (time_s, pseudorange_m) of the last epoch this SV was seen
    results = []
    for i in range(len(times)):
        alerts = []
        high_snr = []
        residuals = []  # (pseudorange change) - (Doppler-predicted change), metres
        tracked = 0

        for j, sv in enumerate(svs):
            pr = P[i, j]
            if np.isnan(pr):
                continue
            tracked += 1

            if S is not None and not np.isnan(S[i, j]) and S[i, j] > SNR_SPIKE_DBHZ:
                high_snr.append((sv, round(float(S[i, j]), 1)))

            if sv in prev and D is not None and not np.isnan(D[i, j]):
                t_prev, pr_prev = prev[sv]
                dt = secs[i] - t_prev  # per-SV dt: safe when an SV drops out for a few epochs
                if dt > 0:
                    measured = (pr - pr_prev) / dt  # m/s
                    doppler_rate = -D[i, j] * WAVELENGTH_L1  # Doppler > 0 => range decreasing
                    err = abs(measured - doppler_rate)
                    residuals.append((pr - pr_prev) - doppler_rate * dt)
                    if err > CODE_DOPPLER_MAX_ERR_MS:
                        alerts.append(
                            f"{sv}: Code/Doppler mismatch {err:.1f} m/s (dP/dt={measured:.1f}, D1={doppler_rate:.1f})"
                        )
            prev[sv] = (secs[i], pr)

        if len(high_snr) >= SNR_MIN_SVS:
            alerts.append(f"Simultaneous C/N0 surge (> {SNR_SPIKE_DBHZ} dB-Hz) on {len(high_snr)} SVs: {high_snr}")

        if len(residuals) >= COMMON_MODE_MIN_SVS:
            med = float(np.median(residuals))
            spread = float(np.std(residuals))
            if abs(med) > COMMON_MODE_JUMP_M and spread < abs(med) / 2:
                alerts.append(f"Common-mode pseudorange jump {med:+.1f} m across {len(residuals)} SVs")

        results.append({"epoch": str(times[i])[:19], "tracked": tracked, "alerts": alerts})
    return results


def print_report(results, label=""):
    print("=" * 78)
    total = 0
    for idx, r in enumerate(results):
        if r["alerts"]:
            total += len(r["alerts"])
            print(f"[ALERT] {r['epoch']} UTC:")
            for a in r["alerts"]:
                print(f"   -> {a}")
        elif idx % 10 == 0:
            print(f"[CLEAN] {r['epoch']} UTC | Tracking {r['tracked']} GPS SVs | Kinematics nominal")
    print("=" * 78)
    print(f"{label}Scan complete: {len(results)} epochs analyzed | {total} anomalies flagged.")
    return total


def analyze_rinex(obs_path, max_epochs=50, inject=None, inject_at=None):
    import georinex as gr

    print(f"[+] Loading RINEX observation file: {obs_path}")
    obs = gr.load(obs_path, use="G")  # GPS only
    code_var, dopp_var, snr_var = pick_observables(obs)
    if not code_var:
        sys.exit(f"[-] No pseudorange observable found in {list(obs.data_vars)}")
    n = min(max_epochs, obs.sizes["time"])
    print(f"[+] {n} epochs | {obs.sizes['sv']} GPS SVs | Code: {code_var} | Doppler: {dopp_var} | SNR: {snr_var}\n")

    if inject:
        start = inject_at if inject_at is not None else n // 2
        obs = inject_attack(obs, inject, start)
        print(f"[!] Injected synthetic '{inject}' attack from epoch index {start}\n")
    return print_report(scan(obs, max_epochs))


def main():
    ap = argparse.ArgumentParser(description="Real-World RINEX GNSS Spoofing Monitor")
    ap.add_argument("--obs", help="Path to RINEX observation file (.obs, .24o, .rnx)")
    ap.add_argument("--epochs", type=int, default=50, help="Number of epochs to scan")
    ap.add_argument("--inject", choices=INJECT_KINDS, help="Add a synthetic attack to test detection")
    ap.add_argument("--inject-at", type=int, help="Epoch index where the injected attack starts")
    args = ap.parse_args()

    obs_path = args.obs or find_sample_rinex()
    if not obs_path or not os.path.exists(obs_path):
        sys.exit(
            "No RINEX observation file specified or found.\n"
            "Download a real station file (e.g. from NOAA NGS CORS, https://geodesy.noaa.gov/CORS/) "
            "and run: python3 rinex_monitor.py --obs <file>"
        )
    analyze_rinex(obs_path, args.epochs, args.inject, args.inject_at)


if __name__ == "__main__":
    main()
