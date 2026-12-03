# Space-Sec: GNSS Ephemeris Analysis, Spoofing Detection & Cryptographic Verification

[![CI](https://github.com/sifonaniefiok/Space-sec/actions/workflows/ci.yml/badge.svg)](https://github.com/sifonaniefiok/Space-sec/actions/workflows/ci.yml)

A small aerospace-cybersecurity toolkit in Python and Rust. It predicts where GPS satellites and the ISS
are (SGP4), simulates GNSS spoofing and replay attacks, detects them with physics-based consistency
checks, scans real RINEX observation files for interference, and shows how signed ephemeris data blocks
orbital tampering.

It is a **defensive research / portfolio project**: simulations and detectors, no transmit capability.
Read [Threat model & limits](#threat-model--limits) before drawing conclusions from any output.

## How the pieces fit

```mermaid
flowchart LR
    CT[CelesTrak TLEs] --> P1[project1_iss_gps.py<br/>SGP4 passes, Doppler,<br/>GPS visibility]
    P1 -->|gps_baseline.json + gps-ops.tle| P2[project2_spoof_detector.py<br/>expected range + Doppler<br/>vs simulated receivers]
    RX[RINEX observation file] --> RM[rinex_monitor.py<br/>C/N0, code-Doppler,<br/>common-mode jump]
    IGS[RINEX v3 nav file] --> EG[ephemeris_guard<br/>Rust parser + SHA-256<br/>+ Ed25519 verify]
    P2 --> OUT[ALERT / CLEAN report]
    RM --> OUT
    EG --> OUT
```

| Component | What it does | Tests |
|---|---|---|
| `project1_iss_gps.py` | SGP4 propagation for a ground station (default Kyrenia, 35.34 N 33.32 E). ISS passes with Doppler on the 145.800 MHz downlink; GPS satellites above 15 deg with range; writes `gps_baseline.json`. | `tests/test_project1.py` |
| `project2_spoof_detector.py` | Computes the *physically expected* range and L1 Doppler per satellite and flags a normal receiver, a +1.5 ms meaconing/replay receiver and a static ground-SDR spoofer. | `tests/test_project2.py`, `tests/test_pipeline.py` |
| `rinex_monitor.py` | Scans real RINEX observation files for C/N0 surges, code-Doppler divergence and common-mode pseudorange jumps. `--inject` adds a synthetic attack so you can measure detection and false alarms on real data. | `tests/test_rinex_monitor.py` |
| `ephemeris_guard/` (Rust, no `unsafe`) | Fixed-width RINEX v3 broadcast-ephemeris parser (GPS + Galileo), SHA-256 digest of the orbital parameters, Ed25519 sign/verify, and a tamper test. | 14 unit tests |

## Quick start

```bash
git clone https://github.com/sifonaniefiok/Space-sec.git && cd Space-sec
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt

python project1_iss_gps.py           # downloads TLEs, prints passes, writes gps_baseline.json
python project2_spoof_detector.py    # needs the files from the previous step
```

Rust verifier (needs [rustup](https://rustup.rs)):

```bash
cd ephemeris_guard
cargo run --release -- tests/fixtures/synthetic_nav.rnx     # synthetic fixture, works offline
cargo run --release -- path/to/BRDC00IGS_R_<yyyyddd>0000_01D_MN.rnx   # a real IGS file
```

RINEX observation monitor (see [docs/real-data-validation.md](docs/real-data-validation.md) for data sources):

```bash
python rinex_monitor.py --obs station.rnx --epochs 120
python rinex_monitor.py --obs station.rnx --epochs 120 --inject jump   # prove it fires
```

## Tests

Everything runs offline; CI does exactly this on Python 3.10 / 3.12 / 3.13 and stable Rust.

```bash
pip install -r requirements-dev.txt && python -m pytest -q && ruff check . && ruff format --check .
cd ephemeris_guard && cargo fmt --check && cargo clippy --all-targets -- -D warnings && cargo test
```

The tests use a frozen ISS TLE, a deterministic GPS-like constellation and an in-memory RINEX-style dataset
(`tests/fixtures.py`, `ephemeris_guard/tests/fixtures/synthetic_nav.rnx`). **These fixtures are synthetic**
and exist to test the code, not to represent real satellites.

## Example output

Project 2 on the offline test constellation (your run uses the live GPS constellation):

```text
=== 1. Normal Receiver (Kyrenia) ===
  [CLEAN] Physics & Doppler verified.

=== 2. Meaconing / Replay Attack ===
  [ALERT] TESTGPS PRN 21: Range anomaly +449688.3 m
  ...
  [ALERT] COMMON-MODE REPLAY: Uniform +449688.6 m shift across all SVs!

=== 3. Static Ground SDR Spoofer ===
  [ALERT] TESTGPS PRN 13: Doppler mismatch 2566.5 Hz
  ...
```

`ephemeris_guard` on the synthetic fixture:

```text
SV: G01  | Epoch: 2025 01 01 00 00 00 | a = 26560.11 km | e = 0.012346 | Auth: VERIFIED (Ed25519)
         SHA-256: 425ddf6c...
[SECURITY TEST] Injecting +50 m orbital tamper into G01...
[RESULT] Signature check: FAILED / TAMPER DETECTED -> Spoofed ephemeris blocked before navigation filter!
```

## Threat model & limits

What each detector can catch, and where it stops:

| Attack | Detector | Signal used | Known limits |
|---|---|---|---|
| Meaconing / replay (all signals delayed) | `project2`, `rinex_monitor` | Pseudorange residual on every SV; common-mode jump | A *uniform* delay is indistinguishable from receiver clock bias unless you have an independent time source. Shifts under ~30 m are not flagged (`test_known_limit_shift_below_thresholds_goes_undetected`). Receiver clock steps (ms jumps) can trigger false positives in the jump check. |
| Static / mis-modelled SDR spoofer | `project2` | L1 Doppler vs SGP4-predicted Doppler (threshold 150 Hz) | A spoofer that synthesises orbit-consistent Doppler defeats it. Only satellites with large true Doppler can be flagged. |
| Overpowered signals | `rinex_monitor` | C/N0 > 52 dB-Hz on >= 3 SVs in one epoch | Threshold is antenna/receiver dependent; tune it on clean data first. |
| Code/carrier pull-off | `rinex_monitor` | d(pseudorange)/dt vs Doppler-derived range rate (25 m/s) | Slow pull-offs below the threshold are missed. |
| Orbital data tampering | `ephemeris_guard` | Ed25519 signature over the canonical ephemeris | See below. |

Honest scope notes:

- **Project 2 is a simulation.** Its "truth" and its "baseline" both come from the same TLEs and time, so
  the clean case is clean by construction. Real GPS TLEs are only accurate to roughly kilometres, so a
  real receiver cannot use a 1 km range threshold with TLE-derived truth. Project 2 demonstrates the
  detection *logic*; `rinex_monitor.py` on real data is the realistic test.
- **`ephemeris_guard` is not OSNMA.** It demonstrates tamper-evidence for ephemeris parameters with a
  throw-away Ed25519 key generated at start-up. Real Galileo OSNMA authenticates the navigation message
  in-band using TESLA keys anchored to a root public key. This tool does not implement TESLA, key
  chains or in-band message handling, and RINEX files from IGS are not signed. Treat it as a memory-safe
  parser plus a signature demo, not an authentication system.
- Detection thresholds are first estimates, not tuned on a labelled dataset. See the
  [real-data validation protocol](docs/real-data-validation.md) for how to measure false-alarm rate and
  detection latency.

## Repository layout

```text
project1_iss_gps.py          SGP4 passes, Doppler, GPS baseline
project2_spoof_detector.py   physics-based spoof / replay detection (simulation)
rinex_monitor.py             RINEX observation scanner with attack injection
ephemeris_guard/             Rust RINEX v3 nav parser + SHA-256 + Ed25519
tests/                       pytest suite (offline) and fixtures
docs/real-data-validation.md how to validate on real IGS / CORS data
.github/workflows/ci.yml     lint + tests on Python 3.10/3.12/3.13 and Rust stable
CHANGELOG.md
```

## Roadmap

- Run the validation protocol on real IGS/CORS data and publish false-alarm and latency numbers.
- Add a clock-bias estimator so the common-mode check separates clock steps from replay.
- Replace the demo key with a TESLA-style key chain to move from "signature demo" toward OSNMA concepts.

## Data sources & credits

TLEs from [CelesTrak](https://celestrak.org); SGP4 via [Skyfield](https://rhodesmills.com/skyfield/);
RINEX parsing in Python via [georinex](https://github.com/geospace-code/georinex); Rust crypto via the
`sha2` and `ed25519-dalek` crates.
