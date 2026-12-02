# Space-Sec: GNSS Ephemeris Analysis, Spoofing Detection & Cryptographic Verification

A three-part aerospace cybersecurity and orbital mechanics engineering suite exploring satellite ephemeris propagation, GNSS spoofing detection, and memory-safe cryptographic navigation message authentication.

## Projects

1. **Satellite Pass & RF Doppler Tracker (`project1_iss_gps.py`)**
   - Propagates NORAD Two-Line Element (TLE) sets via SGP4 for Kyrenia (35.34 N, 33.32 E).
   - Calculates real-time VHF downlink Doppler shifts and exports visible GPS constellation baselines (`gps_baseline.json`).

2. **Physics-Based GNSS Spoofing Simulator & Detector (`project2_spoof_detector.py`)**
   - Simulates and detects meaconing/replay delays (+1.5 ms) and stationary SDR Doppler spoofing via SGP4 kinematic residual checks.

3. **Memory-Safe RINEX v3 Ephemeris Parser & OSNMA Verifier (`ephemeris_guard/`)**
   - Written in safe Rust (`sha2`, `ed25519-dalek`) with zero `unsafe` blocks.
   - Parses real IGS RINEX v3 broadcast ephemeris files (`BRDC00IGS...rnx`), hashes orbital parameters with SHA-256, and verifies Ed25519 signatures to block injected orbital tampering.

## Quick Start

- **Python Suite:** `source venv/bin/activate && python3 project1_iss_gps.py && python3 project2_spoof_detector.py`
- **Rust Verifier:** `cd ephemeris_guard && cargo run --release -- ../BRDC00IGS_R_20250010000_01D_MN.rnx`
