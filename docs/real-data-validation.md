# Validating on real data

The unit tests prove the code does what it claims on synthetic input. This protocol measures how the
detectors behave on **real** GNSS data. It was written without network access to the data servers, so the
download commands below are the standard public locations but have not been run by the author's tooling;
if a URL has moved, search for the file name on the same site.

## 1. Broadcast ephemeris (for `ephemeris_guard`)

IGS publishes a merged daily broadcast ephemeris file, no login needed on the BKG mirror:

```bash
curl -O https://igs.bkg.bund.de/root_ftp/IGS/BRDC/2025/001/BRDC00IGS_R_20250010000_01D_MN.rnx.gz
gunzip BRDC00IGS_R_20250010000_01D_MN.rnx.gz
cd ephemeris_guard
cargo run --release -- ../BRDC00IGS_R_20250010000_01D_MN.rnx
```

Sanity checks on real data: GPS `a` should be about 26,560 km, Galileo about 29,600 km, GPS eccentricity
below ~0.02, and every record should print `VERIFIED` (the signature is made by the tool's own key, so a
`REJECTED` here means a parsing bug, not an attack). To test a bad parse, compare a few records by hand
against the file: the SV id is columns 1-3, the epoch columns 5-23, and `sqrt(A)` is the fourth field
of the third line of each record.

## 2. Observation file (for `rinex_monitor.py`)

Pick a static reference station from the [NOAA NGS CORS network](https://geodesy.noaa.gov/CORS/) or an
IGS station and download one day of 30 s observations. Requirements: GPS L1 code (`C1C`/`C1`), ideally
Doppler (`D1C`) and C/N0 (`S1C`). Without Doppler only the SNR check can run.

Many archives ship Hatanaka-compressed files (`.d`, `.crx`, `.Z`, `.gz`). Decompress to plain RINEX first
(`pip install hatanaka` or use `CRX2RNX` from RNXCMP).

```bash
pip install -r requirements.txt
python rinex_monitor.py --obs station.rnx --epochs 2880      # 24 h at 30 s
```

## 3. Measure, don't guess

1. **False-alarm rate.** Run the untouched file. Every alert is a false positive for a quiet station.
   Record alerts per hour per check. Typical causes: receiver clock steps (common-mode jump), antenna
   or receiver C/N0 above 52 dB-Hz (SNR threshold), low-elevation multipath (code-Doppler).
2. **Detection latency.** Run each injected attack at several start epochs:
   ```bash
   for k in snr jump ramp; do
     for at in 100 800 1600; do
       python rinex_monitor.py --obs station.rnx --epochs 2880 --inject $k --inject-at $at | tail -1
     done
   done
   ```
   `snr` and `jump` should alert at the injection epoch; `ramp` one epoch later (it needs a reference
   point).
3. **Tune.** Adjust `SNR_SPIKE_DBHZ`, `CODE_DOPPLER_MAX_ERR_MS` and `COMMON_MODE_JUMP_M` at the top of
   `rinex_monitor.py` until the clean file is quiet and the injected attacks still fire, then record the
   final values and the results below.

## 4. Results

Fill this in after running the protocol (station, date, epochs, receiver type):

| Check | False alarms / hour (clean file) | Injected attack | Detected at epoch | Latency |
|---|---|---|---|---|
| C/N0 surge | | `--inject snr` | | |
| Common-mode jump | | `--inject jump` | | |
| Code/Doppler | | `--inject ramp` | | |

## Caveats

- Injected attacks are crude (constant offsets and a linear ramp). They test the detector's mechanics, not
  a skilled adversary.
- A static station has an easy kinematic model. Moving receivers (cars, aircraft) need receiver motion in
  the residual.
- Results from one station and one day do not generalise; repeat across stations and conditions.
