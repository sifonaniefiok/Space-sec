Defensive GNSS research toolkit: physics-based spoofing/replay detection (Python) and a memory-safe RINEX v3 ephemeris parser with Ed25519 tamper detection (Rust, no `unsafe`).

### Downloads
`ephemeris_guard` binaries for Linux (x86_64), Windows (x86_64) and macOS (Apple Silicon). Each archive contains the binary, the README, the changelog and a synthetic RINEX example.

```bash
# verify, then run on the bundled synthetic example
sha256sum -c SHA256SUMS.txt --ignore-missing
./ephemeris_guard examples/synthetic_nav.rnx
# or on a real IGS broadcast file
./ephemeris_guard path/to/BRDC00IGS_R_<yyyyddd>0000_01D_MN.rnx
```

The Python tools (`project1_iss_gps.py`, `project2_spoof_detector.py`, `rinex_monitor.py`) run from source; see the Quick start in the README.

> **Scope:** `ephemeris_guard` signs with a locally generated key to demonstrate tamper detection. It is **not** an OSNMA implementation. Detection thresholds are untuned until validated on real data (docs/real-data-validation.md). Binaries are built by CI from the tag and are not code-signed, so your OS may show a warning.

## What's in this release
