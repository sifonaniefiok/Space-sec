# Changelog

## [0.1.0] - 2026-12-03

First tagged release.

### Added
- Offline pytest suite (30 tests): Doppler physics, GPS visibility, detection logic with 200-seed
  false-alarm check, the full Project 1 -> Project 2 pipeline, and RINEX monitor attack injection.
- 14 Rust unit tests: parser column layout, GLONASS skipping, truncated records, canonical form,
  hashing, and Ed25519 tamper / wrong-key rejection. Synthetic RINEX v3 nav fixture.
- GitHub Actions CI (Python 3.10 / 3.12 / 3.13 and Rust stable: ruff, rustfmt, clippy `-D warnings`,
  tests, no-`unsafe` check) and Dependabot.
- `rinex_monitor.py --inject {snr,jump,ramp}` to validate detection on real files.
- Common-mode pseudorange jump check in `rinex_monitor.py` (documented but previously not implemented).
- `docs/real-data-validation.md`, threat model and limits in the README.

### Fixed
- `project1_iss_gps.py`: `ISS_URL` / `GPS_URL` had lost their query strings and pointed at the CelesTrak
  home page, so live runs could not download TLEs. Added a clear error on download failure.
- `project2_spoof_detector.py`: no longer runs at import time; timestamp parsing works on Python < 3.11.
- `rinex_monitor.py`: Doppler/code rate check used the previous epoch's `dt` even when a satellite had
  dropped out in between, producing false alarms. `dt` is now tracked per satellite.
- `.gitignore`: `_pycache_/` typo; added generated data files.

### Changed
- README: architecture diagram, honest scope (simulation vs real data; `ephemeris_guard` is a signature
  demo, not OSNMA), threat model, quick start for Windows/macOS/Linux.

### Known limitations
- Detection thresholds are not yet tuned on real labelled data (see the validation guide).
- `ephemeris_guard` signs with a locally generated key; it does not implement OSNMA / TESLA.
