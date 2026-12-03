"""Offline end-to-end: Project 1 writes gps_baseline.json, Project 2 consumes it."""

import json

from skyfield.api import load

import project1_iss_gps as p1
import project2_spoof_detector as p2
from tests.fixtures import ISS_TLE, load_gps, load_iss, synthetic_gps_tles


class FrozenTimescale:
    """Real Skyfield timescale whose now() is pinned, so SGP4 stays near the fixture TLE epochs."""

    def __init__(self, ts, now):
        self._ts, self._now = ts, now

    def now(self):
        return self._now

    def __getattr__(self, name):
        return getattr(self._ts, name)


def test_project1_then_project2_end_to_end(tmp_path, monkeypatch, capsys):
    real_ts = load.timescale()
    _, gps_sats, gps_epoch = load_gps(real_ts)
    iss = load_iss(real_ts)

    class FakeLoad:
        @staticmethod
        def timescale():
            return FrozenTimescale(real_ts, gps_epoch)

        tle_file = staticmethod(load.tle_file)

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(p1, "load", FakeLoad)
    monkeypatch.setattr(p1, "fetch_tle_text", lambda url, fn: [iss] if url == p1.ISS_URL else list(gps_sats.values()))
    # Project 2 reads the TLEs back from disk, exactly as it does after a real Project 1 run.
    (tmp_path / "gps-ops.tle").write_text("".join(f"{n}\n{a}\n{b}\n" for n, a, b in synthetic_gps_tles()))
    assert ISS_TLE[0] == iss.name

    p1.main()
    out1 = capsys.readouterr().out
    assert "Upcoming ISS passes over Kyrenia" in out1 and "Baseline saved" in out1

    baseline = json.loads((tmp_path / "gps_baseline.json").read_text())
    assert len(baseline["visible"]) >= 4

    monkeypatch.setattr(p2, "load", load)
    p2.main()
    out2 = capsys.readouterr().out
    sections = out2.split("=== ")[1:]
    assert len(sections) == 3
    assert "[CLEAN]" in sections[0] and "[ALERT]" not in sections[0]
    assert "COMMON-MODE REPLAY" in sections[1]
    assert "Doppler mismatch" in sections[2]
