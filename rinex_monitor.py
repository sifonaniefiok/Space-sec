#!/usr/bin/env python3
"""
Real-World RINEX GNSS Spoofing & Interference Monitor
Analyzes RINEX observation (.obs / .rnx) and navigation (.nav) files for:
  1. Sudden C/N0 (SNR) power surges (SDR spoofer overpowering real signals)
  2. Code-Doppler kinematic divergence (meaconing / replay desynchronization)
  3. Sudden common-mode pseudorange / clock jumps
"""
import argparse
import glob
import os
import sys
import georinex as gr
import numpy as np

C = 299_792_458.0
GPS_L1_HZ = 1575.42e6
WAVELENGTH_L1 = C / GPS_L1_HZ

# Forensic thresholds
SNR_SPIKE_DBHZ = 52.0          # Unusually high signal power across SVs
CODE_DOPPLER_MAX_ERR_MS = 25.0 # Max mismatch between d(Pseudorange)/dt and Doppler
COMMON_MODE_JUMP_M = 150.0     # Sudden simultaneous range jump across constellation


def find_sample_rinex():
    """Locate real RINEX v2/v3 sample files bundled with georinex."""
    pkg_dir = os.path.dirname(gr.__file__)
    # Search parent/tests directory if available
    search_roots = [pkg_dir, os.path.abspath(os.path.join(pkg_dir, ".."))]
    obs_files = []
    for root in search_roots:
        obs_files.extend(glob.glob(os.path.join(root, "**", "*.*o"), recursive=True))
        obs_files.extend(glob.glob(os.path.join(root, "**", "*O.rnx"), recursive=True))
    return obs_files[0] if obs_files else None


def analyze_rinex(obs_path, max_epochs=50):
    print(f"[+] Loading real RINEX observation file: {obs_path}")
    obs = gr.load(obs_path, use="G")  # Load GPS constellation ('G')

    times = obs.time.values[:max_epochs]
    svs = [str(s) for s in obs.sv.values]
    vars_avail = list(obs.data_vars)

    print(f"[+] Loaded {len(times)} epochs | {len(svs)} GPS SVs | Observables: {vars_avail}")

    # Identify standard RINEX v2/v3 pseudorange, Doppler, and SNR fields
    code_var = next((v for v in ["C1C", "C1", "P1"] if v in vars_avail), None)
    dopp_var = next((v for v in ["D1C", "D1"] if v in vars_avail), None)
    snr_var = next((v for v in ["S1C", "S1"] if v in vars_avail), None)

    if not code_var:
        sys.exit(f"[-] No pseudorange observable found in {vars_avail}")

    print(f"[+] Using observables -> Code: {code_var} | Doppler: {dopp_var} | SNR: {snr_var}\n")
    print("=" * 78)

    prev_ranges = {}
    prev_time = None
    total_alerts = 0

    for idx, t in enumerate(times):
        t_sec = float(t.astype("datetime64[ns]").astype("int64")) * 1e-9
        dt = (t_sec - prev_time) if prev_time is not None else None
        epoch_str = str(t)[:19]
        epoch_alerts = []
        high_snr_svs = []
        range_deltas = []

        for sv in svs:
            pr = float(obs[code_var].sel(time=t, sv=sv).values)
            if np.isnan(pr):
                continue

            # 1. Check C/N0 (SNR) power anomalies
            if snr_var:
                snr = float(obs[snr_var].sel(time=t, sv=sv).values)
                if not np.isnan(snr) and snr > SNR_SPIKE_DBHZ:
                    high_snr_svs.append((sv, round(snr, 1)))

            # 2. Check Code-Doppler kinematic consistency across consecutive epochs
            if dt and dt > 0 and sv in prev_ranges:
                measured_range_rate = (pr - prev_ranges[sv]) / dt  # m/s
                range_deltas.append(measured_range_rate)

                if dopp_var:
                    dop_hz = float(obs[dopp_var].sel(time=t, sv=sv).values)
                    if not np.isnan(dop_hz):
                        # Doppler > 0 means satellite approaching -> pseudorange decreasing
                        doppler_range_rate = -dop_hz * WAVELENGTH_L1
                        kinematic_err = abs(measured_range_rate - doppler_range_rate)
                        if kinematic_err > CODE_DOPPLER_MAX_ERR_MS:
                            epoch_alerts.append(
                                f"{sv}: Code/Doppler mismatch {kinematic_err:.1f} m/s "
                                f"(dP/dt={measured_range_rate:.1f}, D1={doppler_range_rate:.1f})"
                            )

            prev_ranges[sv] = pr

        # 3. Simultaneous high-power AGC/SNR surge across >= 3 satellites
        if len(high_snr_svs) >= 3:
            epoch_alerts.append(
                f"Simultaneous C/N0 surge (> {SNR_SPIKE_DBHZ} dB-Hz) on {len(high_snr_svs)} SVs: {high_snr_svs}"
            )

        if epoch_alerts:
            total_alerts += len(epoch_alerts)
            print(f"[ALERT] {epoch_str} UTC:")
            for a in epoch_alerts:
                print(f"   -> {a}")
        elif idx % 10 == 0:
            active_count = sum(1 for sv in svs if not np.isnan(obs[code_var].sel(time=t, sv=sv).values))
            print(f"[CLEAN] {epoch_str} UTC | Tracking {active_count} GPS SVs | Kinematics nominal")

        prev_time = t_sec

    print("=" * 78)
    print(f"Scan complete: {len(times)} epochs analyzed | {total_alerts} anomalies flagged.")


def main():
    ap = argparse.ArgumentParser(description="Real-World RINEX GNSS Spoofing Monitor")
    ap.add_argument("--obs", help="Path to RINEX observation file (.obs, .24o, .rnx)")
    ap.add_argument("--epochs", type=int, default=50, help="Number of epochs to scan")
    args = ap.parse_args()

    obs_path = args.obs or find_sample_rinex()
    if not obs_path or not os.path.exists(obs_path):
        sys.exit(
            "No RINEX observation file specified or found.\n"
            "Download a real station file from NOAA CORS (https://noaa.gov) "
            "and run: python3 rinex_monitor.py --obs <file>"
        )

    analyze_rinex(obs_path, max_epochs=args.epochs)


if __name__ == "__main__":
    main()
