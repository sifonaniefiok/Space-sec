use ed25519_dalek::{Signature, Signer, SigningKey, Verifier, VerifyingKey};
use rand::rngs::OsRng;
use sha2::{Digest, Sha256};
use std::env;
use std::fs::File;
use std::io::{BufRead, BufReader};

#[derive(Debug, Clone)]
struct BroadcastEphemeris {
    sv: String,
    epoch: String,
    clock_bias_s: f64,
    eccentricity: f64,
    sqrt_a: f64,
    inclination_rad: f64,
}

impl BroadcastEphemeris {
    fn canonical_bytes(&self) -> Vec<u8> {
        format!(
            "{}|{}|{:.12e}|{:.12e}|{:.12e}|{:.12e}",
            self.sv,
            self.epoch,
            self.clock_bias_s,
            self.eccentricity,
            self.sqrt_a,
            self.inclination_rad
        )
        .into_bytes()
    }

    fn sha256_hex(&self) -> String {
        let mut hasher = Sha256::new();
        hasher.update(self.canonical_bytes());
        format!("{:x}", hasher.finalize())
    }
}

fn parse_rinex_float(slice: &str) -> Result<f64, String> {
    let cleaned = slice.trim().replace(['D', 'd'], "e");
    cleaned
        .parse::<f64>()
        .map_err(|e| format!("Invalid float '{}': {}", slice.trim(), e))
}

fn parse_rinex3_nav(path: &str, max_records: usize) -> Result<Vec<BroadcastEphemeris>, String> {
    let file = File::open(path).map_err(|e| format!("Failed to open {}: {}", path, e))?;
    let reader = BufReader::new(file);
    let mut lines = reader.lines();

    for line_res in &mut lines {
        let line = line_res.map_err(|e| e.to_string())?;
        if line.contains("END OF HEADER") {
            break;
        }
    }

    let mut records = Vec::new();

    while let Some(Ok(header_line)) = lines.next() {
        if records.len() >= max_records {
            break;
        }
        let sys = header_line.chars().next().unwrap_or(' ');
        if sys != 'G' && sys != 'E' {
            continue;
        }

        let sv = header_line.get(0..3).unwrap_or("???").trim().to_string();
        let epoch = header_line.get(4..23).unwrap_or("").trim().to_string();
        let clock_bias_s = parse_rinex_float(header_line.get(23..42).unwrap_or("0"))?;

        let mut orbit_lines = Vec::with_capacity(7);
        for _ in 0..7 {
            if let Some(Ok(l)) = lines.next() {
                orbit_lines.push(l);
            }
        }
        if orbit_lines.len() < 7 {
            break;
        }

        let eccentricity = parse_rinex_float(orbit_lines[1].get(23..42).unwrap_or("0"))?;
        let sqrt_a = parse_rinex_float(orbit_lines[1].get(61..80).unwrap_or("0"))?;
        let inclination_rad = parse_rinex_float(orbit_lines[3].get(4..23).unwrap_or("0"))?;

        records.push(BroadcastEphemeris {
            sv,
            epoch,
            clock_bias_s,
            eccentricity,
            sqrt_a,
            inclination_rad,
        });
    }

    Ok(records)
}

fn verify_navigation_message(
    eph: &BroadcastEphemeris,
    sig: &Signature,
    pubkey: &VerifyingKey,
) -> bool {
    pubkey.verify(&eph.canonical_bytes(), sig).is_ok()
}

fn main() {
    let args: Vec<String> = env::args().collect();
    let nav_path = args
        .get(1)
        .map(String::as_str)
        .unwrap_or("../BRDC00IGS_R_20250010000_01D_MN.rnx");

    println!(
        "[+] Parsing real RINEX v3 Broadcast Ephemeris: {}",
        nav_path
    );
    let records = parse_rinex3_nav(nav_path, 5).expect("Failed to parse RINEX nav file");
    println!(
        "[+] Safely extracted {} GPS/Galileo ephemeris records\n",
        records.len()
    );

    let mut csprng = OsRng;
    let signing_key = SigningKey::generate(&mut csprng);
    let verifying_key = signing_key.verifying_key();

    for eph in &records {
        let semi_major_km = (eph.sqrt_a * eph.sqrt_a) / 1000.0;
        let signature = signing_key.sign(&eph.canonical_bytes());
        let is_valid = verify_navigation_message(eph, &signature, &verifying_key);

        println!(
            "SV: {:<4} | Epoch: {} | a = {:8.2} km | e = {:.6} | Auth: {}",
            eph.sv,
            eph.epoch,
            semi_major_km,
            eph.eccentricity,
            if is_valid {
                "VERIFIED (Ed25519)"
            } else {
                "REJECTED"
            }
        );
        println!("         SHA-256: {}", eph.sha256_hex());
    }

    if let Some(first) = records.first() {
        let legit_sig = signing_key.sign(&first.canonical_bytes());
        let mut spoofed = first.clone();
        spoofed.sqrt_a += 0.005;

        let passed = verify_navigation_message(&spoofed, &legit_sig, &verifying_key);
        println!(
            "\n[SECURITY TEST] Injecting +50 m orbital tamper into {}...",
            spoofed.sv
        );
        println!(
            "[RESULT] Signature check: {} -> Spoofed ephemeris blocked before navigation filter!",
            if passed {
                "PASSED (BAD)"
            } else {
                "FAILED / TAMPER DETECTED"
            }
        );
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Write;

    const FIXTURE: &str = concat!(
        env!("CARGO_MANIFEST_DIR"),
        "/tests/fixtures/synthetic_nav.rnx"
    );

    fn sample() -> BroadcastEphemeris {
        BroadcastEphemeris {
            sv: "G01".into(),
            epoch: "2025 01 01 00 00 00".into(),
            clock_bias_s: -4.123456789012e-4,
            eccentricity: 0.0123456789012,
            sqrt_a: 5153.650123456,
            inclination_rad: 0.959931088597,
        }
    }

    fn keypair() -> (SigningKey, VerifyingKey) {
        let sk = SigningKey::generate(&mut OsRng);
        let vk = sk.verifying_key();
        (sk, vk)
    }

    // ---- float parsing ------------------------------------------------------------------

    #[test]
    fn rinex_float_accepts_fortran_exponents_and_padding() {
        assert_eq!(parse_rinex_float(" 1.500000000000D+01").unwrap(), 15.0);
        assert_eq!(parse_rinex_float("-4.5d-03").unwrap(), -0.0045);
        assert_eq!(parse_rinex_float("  2.5E+00  ").unwrap(), 2.5);
    }

    #[test]
    fn rinex_float_rejects_garbage() {
        assert!(parse_rinex_float("not a number").is_err());
        assert!(parse_rinex_float("").is_err());
    }

    // ---- RINEX v3 navigation parsing ----------------------------------------------------

    #[test]
    fn parses_fixture_and_skips_glonass() {
        let recs = parse_rinex3_nav(FIXTURE, 100).unwrap();
        let svs: Vec<&str> = recs.iter().map(|r| r.sv.as_str()).collect();
        // R05 (GLONASS, 3 orbit lines) must be skipped without desynchronising the parser.
        assert_eq!(svs, ["G01", "G02", "E05"]);
    }

    #[test]
    fn fixture_fields_land_in_the_right_columns() {
        let recs = parse_rinex3_nav(FIXTURE, 100).unwrap();
        let g01 = &recs[0];
        assert_eq!(g01.epoch, "2025 01 01 00 00 00");
        assert!((g01.clock_bias_s - (-4.123456789012e-4)).abs() < 1e-15);
        assert!((g01.eccentricity - 0.0123456789012).abs() < 1e-12);
        assert!((g01.sqrt_a - 5153.650123456).abs() < 1e-9);
        assert!((g01.inclination_rad - 0.959931088597).abs() < 1e-12);

        let e05 = &recs[2];
        assert!((e05.sqrt_a - 5440.58).abs() < 1e-9);
        // Semi-major axis a = sqrt_a^2 is ~26,560 km for GPS and ~29,600 km for Galileo.
        assert!((recs[0].sqrt_a.powi(2) / 1000.0 - 26_560.0).abs() < 100.0);
        assert!((e05.sqrt_a.powi(2) / 1000.0 - 29_600.0).abs() < 100.0);
    }

    #[test]
    fn honours_max_records() {
        assert_eq!(parse_rinex3_nav(FIXTURE, 1).unwrap().len(), 1);
        assert_eq!(parse_rinex3_nav(FIXTURE, 0).unwrap().len(), 0);
    }

    #[test]
    fn missing_file_is_an_error_not_a_panic() {
        let err = parse_rinex3_nav("/definitely/not/here.rnx", 5).unwrap_err();
        assert!(err.contains("Failed to open"));
    }

    #[test]
    fn truncated_record_is_dropped_without_panicking() {
        let text = std::fs::read_to_string(FIXTURE).unwrap();
        let cut: Vec<&str> = text.lines().take(4 + 4).collect(); // header + half of G01
        let path = std::env::temp_dir().join(format!("eg_truncated_{}.rnx", std::process::id()));
        std::fs::File::create(&path)
            .unwrap()
            .write_all(cut.join("\n").as_bytes())
            .unwrap();
        let recs = parse_rinex3_nav(path.to_str().unwrap(), 5).unwrap();
        std::fs::remove_file(&path).ok();
        assert!(recs.is_empty());
    }

    // ---- canonical form and hashing -----------------------------------------------------

    #[test]
    fn canonical_bytes_are_stable() {
        // Regression guard: signatures are over this exact byte string.
        assert_eq!(
            String::from_utf8(sample().canonical_bytes()).unwrap(),
            "G01|2025 01 01 00 00 00|-4.123456789012e-4|1.234567890120e-2|5.153650123456e3|9.599310885970e-1"
        );
    }

    #[test]
    fn sha256_is_deterministic_and_sensitive_to_every_field() {
        let base = sample();
        assert_eq!(base.sha256_hex(), sample().sha256_hex());
        assert_eq!(base.sha256_hex().len(), 64);

        let mut variants = Vec::new();
        let mut v = sample();
        v.sv = "G02".into();
        variants.push(v);
        let mut v = sample();
        v.epoch = "2025 01 01 02 00 00".into();
        variants.push(v);
        let mut v = sample();
        v.clock_bias_s += 1e-9;
        variants.push(v);
        let mut v = sample();
        v.eccentricity += 1e-9;
        variants.push(v);
        let mut v = sample();
        v.sqrt_a += 1e-6;
        variants.push(v);
        let mut v = sample();
        v.inclination_rad += 1e-9;
        variants.push(v);
        for v in variants {
            assert_ne!(v.sha256_hex(), base.sha256_hex(), "{:?}", v);
        }
    }

    // ---- signature verification ---------------------------------------------------------

    #[test]
    fn genuine_ephemeris_verifies() {
        let (sk, vk) = keypair();
        let eph = sample();
        let sig = sk.sign(&eph.canonical_bytes());
        assert!(verify_navigation_message(&eph, &sig, &vk));
    }

    #[test]
    fn fifty_metre_orbit_tamper_is_rejected() {
        let (sk, vk) = keypair();
        let eph = sample();
        let sig = sk.sign(&eph.canonical_bytes());
        let mut spoofed = eph.clone();
        spoofed.sqrt_a += 0.005; // da = 2 * sqrt_a * 0.005 ~ 51 m
        assert!(!verify_navigation_message(&spoofed, &sig, &vk));
    }

    #[test]
    fn tampering_with_any_field_is_rejected() {
        let (sk, vk) = keypair();
        let eph = sample();
        let sig = sk.sign(&eph.canonical_bytes());

        let mut t = eph.clone();
        t.clock_bias_s += 1e-9;
        assert!(!verify_navigation_message(&t, &sig, &vk));
        let mut t = eph.clone();
        t.eccentricity *= 1.001;
        assert!(!verify_navigation_message(&t, &sig, &vk));
        let mut t = eph.clone();
        t.inclination_rad += 1e-6;
        assert!(!verify_navigation_message(&t, &sig, &vk));
        let mut t = eph.clone();
        t.sv = "G31".into();
        assert!(!verify_navigation_message(&t, &sig, &vk));
        let mut t = eph.clone();
        t.epoch = "2025 01 01 02 00 00".into();
        assert!(!verify_navigation_message(&t, &sig, &vk));
    }

    #[test]
    fn signature_from_a_different_key_is_rejected() {
        let (_, vk) = keypair();
        let (attacker_sk, _) = keypair();
        let eph = sample();
        let forged = attacker_sk.sign(&eph.canonical_bytes());
        assert!(!verify_navigation_message(&eph, &forged, &vk));
    }

    #[test]
    fn end_to_end_on_fixture() {
        let (sk, vk) = keypair();
        for eph in parse_rinex3_nav(FIXTURE, 10).unwrap() {
            let sig = sk.sign(&eph.canonical_bytes());
            assert!(verify_navigation_message(&eph, &sig, &vk), "{}", eph.sv);
        }
    }
}
