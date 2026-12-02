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
            self.sv, self.epoch, self.clock_bias_s, self.eccentricity, self.sqrt_a, self.inclination_rad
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
    let cleaned = slice.trim().replace('D', "e").replace('d', "e");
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

    println!("[+] Parsing real RINEX v3 Broadcast Ephemeris: {}", nav_path);
    let records = parse_rinex3_nav(nav_path, 5).expect("Failed to parse RINEX nav file");
    println!("[+] Safely extracted {} GPS/Galileo ephemeris records\n", records.len());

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
            if is_valid { "VERIFIED (Ed25519)" } else { "REJECTED" }
        );
        println!("         SHA-256: {}", eph.sha256_hex());
    }

    if let Some(first) = records.first() {
        let legit_sig = signing_key.sign(&first.canonical_bytes());
        let mut spoofed = first.clone();
        spoofed.sqrt_a += 0.005;

        let passed = verify_navigation_message(&spoofed, &legit_sig, &verifying_key);
        println!("\n[SECURITY TEST] Injecting +50 m orbital tamper into {}...", spoofed.sv);
        println!(
            "[RESULT] Signature check: {} -> Spoofed ephemeris blocked before navigation filter!",
            if passed { "PASSED (BAD)" } else { "FAILED / TAMPER DETECTED" }
        );
    }
}
