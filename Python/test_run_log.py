"""Compatibility tests for recorded runs and the desktop module's public imports."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import plotter
import run_log
from kinematics import Segment
from protocol import State
from travel_profile import build_profile


class RunLogTests(unittest.TestCase):
    def test_plotter_exports_the_same_recording_api(self):
        for name in ("CSV_COLUMNS", "RunRecord", "SaveCsvDialog", "read_record",
                     "replay_times", "trajectory", "degrees", "unwrap"):
            with self.subTest(name=name):
                self.assertIs(getattr(plotter, name), getattr(run_log, name))

    def test_record_then_replay_batched_samples_across_rollover_and_gap(self):
        profile = build_profile("A" * 32, "plotter", "PEN", (-30, 30, -50, 50))
        sample = State(b="B" * 32, g=1, n=2**32 - 1, t=1000, mode="RUN", e=0,
                       rA=0, rB=0, ta=0, tb=0, aa=0, ab=0, pa=0, pb=0, job=7,
                       op=9, seg=0, id=profile["revision"], mask=0, fault=None, now=5)
        record = run_log.RunRecord(sample, "Exp 1", (0, 0), [Segment((2, 0), 150)],
                                   profile, (0, 0), now=4)
        with TemporaryDirectory() as tmp:
            record.open(Path(tmp))
            try:
                record.identify_plan(sample.job)
                record.add("EVENT", 4, event="START")
                for n, board in ((2**32 - 1, 1000), (0, 1050), (0, 1050), (2, 1150)):
                    record.sample(replace(sample, n=n, t=board), board)
                record.add("EVENT", 6, event="DONE")
                path = record.finish(6)
            finally:
                record.abandon_stream()
            self.assertEqual(list(Path(tmp).iterdir()), [path])
            rows = run_log.read_record(path)
            self.assertEqual(plotter.read_record(path), rows)
        self.assertEqual(len(rows[0]), 30)
        self.assertEqual([row["job"] for row in rows], ["7"] * len(rows))
        self.assertEqual([row["event"] for row in rows if row["row_kind"] == "EVENT"],
                         ["START", "DONE", "GAP"])
        self.assertEqual((rows[-1]["sample_n"], rows[-1]["reason"]), ("1", "1 missing samples"))
        samples = [r for r in rows if r["row_kind"] == "SAMPLE"]
        self.assertEqual([r["sample_n"] for r in samples], [str(2**32 - 1), "0", "2"])
        times = run_log.replay_times(samples)
        self.assertAlmostEqual(times[1] - times[0], 0.05)
        self.assertAlmostEqual(times[2] - times[1], 0.10)
        self.assertEqual(run_log.trajectory(rows), [[(0, 0), (0, 0)], [(0, 0)]])
