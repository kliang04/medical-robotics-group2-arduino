"""Offline KEATS2 host transport and state machine tests."""

from dataclasses import FrozenInstanceError
from pathlib import Path
import tempfile
import unittest

from kinematics import Segment
from protocol import Session, parse_state
from travel_profile import build_profile, save

BOOT = "A" * 32
UID = "B" * 32
ID = "00000000000000AB"
CFG = f"CFG,{BOOT},1,2,10,REUSE,{ID},100,200,PEN,1,1,183260,1000000,-,-,-20,20,-24,24,0,0,3,3,12,12"
ACK = f"OK,CFG,{BOOT},1,2,{ID},100,200,PEN,1,1,183260,1000000,-,-,-20,20,-24,24,0,0,3,3,12,12"
READY = f"STATE,{BOOT},1,42,2100,READY,10,100,200,-,-,0,0,0,0,0,0,-,{ID},0,-"


def state(g=1, n=41, t=2050, mode="IDLE", e=10, *, raw=(100, 200), job=0, op=0,
          revision="-", fault="-"):
    return (f"STATE,{BOOT},{g},{n},{t},{mode},{e},{raw[0]},{raw[1]},-,-,0,0,0,0,"
            f"{job},{op},-,{revision},0,{fault}")


class Port:
    def __init__(self):
        self.rx = bytearray()
        self.tx = []
        self.calls = [0, 0, 0]
        self.fail = None

    @property
    def in_waiting(self):
        self.calls[0] += 1
        if self.fail == "waiting":
            raise OSError
        return len(self.rx) or int(self.fail in ("read", "empty"))

    def read(self, size):
        self.calls[1] += 1
        if self.fail == "read":
            raise OSError
        chunk = self.rx[:size]
        del self.rx[:size]
        return chunk

    def write(self, data):
        self.calls[2] += 1
        self.tx.append(data)
        if self.fail == "write":
            raise OSError
        if self.fail == "short" and data.startswith(b"MARK,"):
            return len(data) - 3
        return len(data)


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        self.port = Port()
        self.session = Session(self.port, 0)
        self.session.poll(0)

    def receive(self, *lines, now=.1):
        self.port.rx.extend(("\n".join(lines) + "\n").encode())
        return self.session.poll(now)

    def connect(self, *, n=41, t=2050):
        self.receive(f"HELLO,5,120,KEATS2,{UID},{BOOT}", now=.01)
        self.assertEqual(self.port.tx, [b"HELLO\n"])
        self.receive(state(0, n-1, t), now=.02)
        self.assertEqual(self.port.tx[-1], b"STOP\n")
        self.receive(state(n=n, t=t), now=.03)
        self.assertEqual(self.port.tx[-1], b"STOP\n")
        self.receive(f"OK,STOP,{BOOT},1,IDLE", now=.04)
        self.assertEqual(self.port.tx, [b"HELLO\n", b"STOP\n"])

    def send_cfg(self):
        self.session.mark("ZERO", .05, epoch=10)
        self.receive(f"OK,MARK,{BOOT},1,1,ZERO,10,100,200,16", now=.06)
        profile = build_profile(UID, "plotter", "PEN", (-20, 20, -24, 24), revision=ID)
        self.session.configure("REUSE", profile, (100, 200), .07, epoch=10)
        self.assertEqual(self.port.tx[-1], (CFG + "\n").encode())
        return profile

    def test_cfg_vector_replay_and_disk_latch(self):
        self.connect()
        profile = self.send_cfg()
        events = self.receive(ACK, READY, ACK)
        self.assertEqual([e.kind for e in events], ["cfg", "state"])
        self.assertFalse(self.session.ready(.1))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "profile.json"
            save(profile, path)
            self.session.confirm_profile(path, .1)
            self.assertTrue(self.session.ready(.1))
            path.write_bytes(path.read_bytes() + b"\n")
            with self.assertRaises(ValueError):
                self.session.run([Segment((0, 0), 50)], .11)
            self.assertEqual(self.port.tx[-1], b"STOP\n")

    def test_each_cfg_echo_field_is_checked(self):
        expected = ACK.split(",")
        for index in range(5, 25):
            with self.subTest(index=index):
                self.setUp()
                self.connect()
                self.send_cfg()
                changed = expected.copy()
                changed[index] += "1"
                events = self.receive(",".join(changed), READY)
                self.assertEqual([e.kind for e in events], ["error"])
                self.assertFalse(self.session.ready(.1))
                self.assertEqual(self.port.tx.count(b"STOP\n"), 2)

    def test_queue_and_done_pairing_both_orders(self):
        for done_first in (True, False):
            with self.subTest(done_first=done_first), tempfile.TemporaryDirectory() as directory:
                self.setUp()
                self.connect()
                profile = self.send_cfg()
                self.receive(READY, ACK)
                path = Path(directory) / "profile.json"
                save(profile, path)
                self.session.confirm_profile(path, .1)
                self.session.run([Segment((0, 0), 50), Segment((-2, 0), 55)], .11)
                self.assertEqual(self.port.tx[-1], f"CLEAR,{BOOT},1,3,10,{ID},2\n".encode())
                self.receive(f"OK,CLEAR,{BOOT},1,3,3,2", now=.12)
                self.assertEqual(self.port.tx[-1], f"ADD,{BOOT},1,4,3,0,0,0,50,1\n".encode())
                self.receive(f"OK,ADD,{BOOT},1,4,3,0", now=.13)
                self.assertEqual(self.port.tx[-1], f"ADD,{BOOT},1,5,3,1,-2000,0,55,1\n".encode())
                self.receive(f"OK,ADD,{BOOT},1,5,3,1", now=.14)
                self.assertEqual(self.port.tx[-1], f"RUN,{BOOT},1,6,3,2,10,{ID}\n".encode())
                events = self.receive(f"OK,RUN,{BOOT},1,6,3", now=.15)
                self.assertEqual(events[0].kind, "run_accepted")
                final = f"STATE,{BOOT},1,43,2150,READY,11,99,200,-2000,0,-2000,0,0,0,3,6,1,{ID},0,-"
                done = f"DONE,{BOOT},1,6,3,43,2150"
                newer_state = state(n=44, t=2200, mode="IDLE", e=12)
                lines = (done, final) if done_first else (final, done)
                events = self.receive(newer_state, *lines, now=.16)
                result = next(event.data for event in events if event.kind == "done")
                samples = [event.data for event in events if event.kind == "state"]
                self.assertEqual([sample.n for sample in samples], [44, 43])
                self.assertIs(result.sample, samples[1])
                self.assertEqual(result.sample.raw, (99, 200))
                self.assertIs(self.session.last_state, samples[0])
                self.assertEqual(self.session.last_state.mode, "IDLE")

    def test_calibration_ack_needs_a_new_stationary_state_in_either_order(self):
        for state_first in (False, True):
            self.setUp()
            self.connect()
            self.session.edge_raw["AMAX"] = (100,200)
            self.session.begin_calibration(.05)
            ack = f"OK,CALBEGIN,{BOOT},1,1,10,100,200,42"
            self.receive(state(n=42))
            if state_first:
                self.receive(state(n=43))
            else:
                self.receive(ack, ack)
            self.assertTrue(self.session.motion_pending)
            self.assertIn("AMAX",self.session.edge_raw)
            events = self.receive(ack if state_first else state(n=43))
            self.assertEqual(sum(e.kind=="calibration_started" for e in events),1)
            self.assertFalse(self.session.edge_raw)
            self.assertFalse(self.session.motion_pending)
            self.assertFalse(self.session.ready(.1))

    def test_calibration_lost_stale_or_mismatched_evidence_never_authorizes(self):
        for answer in ("timeout","watermark","raw","STOP"):
            self.setUp()
            self.connect()
            self.session.edge_raw["AMAX"] = (100,200)
            self.session.begin_calibration(.05)
            ack = f"OK,CALBEGIN,{BOOT},1,1,10,100,200,41"
            if answer == "timeout":
                self.receive(ack)
                events = self.session.poll(2.2)
            elif answer == "watermark":
                events = self.receive(ack[:-2] + "40")
            elif answer == "raw":
                events = self.receive(ack, state(n=42,e=11,raw=(99,200)))
            else:
                self.session.stop(.08)
                events = self.receive(ack)
            self.assertFalse(any(e.kind=="calibration_started" for e in events))
            self.assertEqual(self.port.tx[-1],b"STOP\n")
            self.assertIn("AMAX",self.session.edge_raw)

    def test_positive_clearance_is_limited_per_axis(self):
        for axis, pwm, span in (("A",80,440),("B",50,500)):
            for sign in (-1,1):
                self.setUp()
                self.connect()
                with self.assertRaises(ValueError):
                    self.session.jog(axis,sign,pwm,55,2,.05,epoch=10,proof=span+1)
                self.assertFalse(any(frame.startswith(b"JOG,") for frame in self.port.tx))
                self.session.jog(axis,sign,pwm,55,2,.05,epoch=10,proof=span)
                self.assertTrue(self.port.tx[-1].endswith(f",{span}\n".encode()))

    def test_jog_with_split_reply(self):
        self.connect(n=41)
        self.session.jog("A", 1, 80, 55, 2, .05, epoch=10, proof=19)
        self.assertEqual(self.port.tx[-1], f"JOG,{BOOT},1,1,10,A,1,80,55,2,19\n".encode())
        frame = f"OK,JOG,{BOOT},1,1,11,99,200,1,1,1,1,35000,TIMER\r\n".encode()
        for byte in frame[:-1]:
            self.port.rx.append(byte)
            self.assertFalse(self.session.poll(.2))
        self.port.rx.extend(frame[-1:])
        event, = self.session.poll(.2)
        self.assertEqual((event.kind, event.data.off_us), ("jog_done", 35000))
        with self.assertRaises(FrozenInstanceError):
            event.data.peak = 0

    def test_idle_and_standalone_jog_never_need_or_send_pings(self):
        self.connect()
        for i in range(1, 1001):
            self.receive(state(n=41+i, t=2050+200*i), now=.04 + .2*i)
        self.assertEqual(self.port.tx, [b"HELLO\n", b"STOP\n"])
        for axis,pwm,ms in (("A",80,55),("B",50,55)):
            now = 200.04
            proof = 19 if axis=="A" else 0
            wire_proof = ",19" if proof else ""
            q = self.session.jog(axis,-1,pwm,ms,2,now,epoch=10,proof=proof)
            self.assertEqual(self.port.tx[-1],f"JOG,{BOOT},1,{q},10,{axis},-1,{pwm},{ms},2{wire_proof}\n".encode())
            self.receive(f"OK,JOG,{BOOT},1,{q},10,100,200,2,2,2,2,4020,STEP",now=now)
        for axis, pwm, ms, step in (("A", 80, 10, 1), ("B", 50, 35, 1), ("B", 40, 30, 1),
                                    ("A", 70, 10, 2), ("A", 80, 20, 2), ("B", 50, 45, 2)):
            with self.assertRaises(ValueError):
                self.session.jog(axis, 1, pwm, ms, step, now, epoch=10)
        self.assertFalse(any(w.startswith(b"PING,") for w in self.port.tx))

    def test_two_count_wire_whitelist_and_rebounded_step_ack(self):
        self.connect()
        for sign in (-1, 1):
            for axis, pwm, ms in (("A",70,10), ("A",80,20), ("A",20,10),
                                  ("B",50,45), ("B",20,10)):
                with self.assertRaises(ValueError):
                    self.session.jog(axis, sign, pwm, ms, 2, .05, epoch=10)
        self.assertEqual(self.port.tx, [b"HELLO\n", b"STOP\n"])
        q = self.session.jog("A", -1, 80, 55, 2, .05, epoch=10, proof=19)
        self.assertEqual(self.port.tx[-1], f"JOG,{BOOT},1,{q},10,A,-1,80,55,2,19\n".encode())
        result, = self.receive(f"OK,JOG,{BOOT},1,{q},13,101,200,2,2,2,1,34000,STEP", now=.1)
        self.assertEqual((result.data.trip, result.data.peak, result.data.final), (2,2,1))
        self.receive(state(n=42, t=2100, e=13, raw=(101,200)), now=.12)
        q = self.session.jog("A", 1, 80, 55, 2, .13, epoch=13, proof=19)
        self.assertEqual(self.port.tx[-1], f"JOG,{BOOT},1,{q},13,A,1,80,55,2,19\n".encode())
        result, = self.receive(f"OK,JOG,{BOOT},1,{q},16,100,200,2,2,2,1,34000,STEP", now=.15)
        self.assertEqual((result.data.trip, result.data.peak, result.data.final), (2,2,1))

    def test_removed_presets_and_unproved_navigation_emit_nothing(self):
        self.connect()
        original = list(self.port.tx)
        for sign in (-1,1):
            for axis,pulses in (("A",((70,10,1),(70,20,1),(80,20,1),(80,35,1),(20,10,1))),
                                ("B",((40,10,1),(40,20,1),(50,20,1),(50,45,6),(50,45,1),(20,10,1)))):
                for pulse in pulses:
                    with self.assertRaises(ValueError):
                        self.session.jog(axis,sign,*pulse,.05,epoch=10)
                pwm,ms = (80,70) if axis=="A" else (50,65)
                for proof in (-2,-1,14 if axis=="A" else 16):
                    with self.assertRaises(ValueError):
                        self.session.jog(axis,sign,pwm,ms,5,.05,epoch=10,proof=proof)
        self.assertEqual(self.port.tx,original)

    def test_first_manual_long_jog_checks_known_room_without_a_warmup(self):
        for axis, pwm, duration, count, needed in (("A",80,110,10,35),("B",50,120,20,54)):
            for direction in (-1,1):
                for gap in (needed-1,needed,None):
                    with self.subTest(axis=axis,direction=direction,gap=gap):
                        self.setUp()
                        self.connect()
                        if gap is not None:
                            edge = list(self.session.last_state.raw)
                            edge["AB".index(axis)] += gap*direction
                            self.session.edge_raw[axis+("MAX" if direction==1 else "MIN")] = tuple(edge)
                        before = list(self.port.tx)
                        if gap == needed-1:
                            with self.assertRaises(ValueError):
                                self.session.jog(axis,direction,pwm,duration,count,.05,epoch=10)
                            self.assertEqual(before,self.port.tx)
                        else:
                            q = self.session.jog(axis,direction,pwm,duration,count,.05,epoch=10)
                            self.assertEqual(self.port.tx[-1],
                                f"JOG,{BOOT},1,{q},10,{axis},{direction},{pwm},{duration},{count}\n".encode())

    def test_a_coast_limit_and_directional_learning_from_trip(self):
        for direction in (-1, 1):
            for trip, extra in ((5, 9), (5, 15), (5, 16), (1, 15), (1, 16)):
                with self.subTest(direction=direction, trip=trip, extra=extra):
                    self.setUp()
                    self.connect()
                    q = self.session.jog("A", direction, 80, 70, 5, .05, epoch=10, proof=22)
                    peak = trip + extra
                    raw = 100 + direction * peak
                    why = "STEP" if trip == 5 else "TIMER"
                    events = self.receive(f"OK,JOG,{BOOT},1,{q},{10+peak},{raw},200,"
                                          f"{trip},{trip},{peak},{peak},70000,{why}", now=.15)
                    expected = [3, 3, 12, 12]
                    if extra > 15:
                        self.assertTrue(any(event.kind == "error" for event in events))
                        self.assertEqual(self.port.tx[-1], b"STOP\n")
                    else:
                        self.assertEqual([event.kind for event in events], ["jog_done"])
                        self.assertEqual(events[0].reason, "GUARD_LEARNED")
                        expected[int(direction > 0)] = extra + 2
                    self.assertEqual(self.session.observed_guards, tuple(expected))

    def test_b20_validates_coast_from_trip_and_learns_only_the_moved_direction(self):
        for direction in (-1,1):
            for trip in (20,4):
                for extra in (11,20,21):
                    self.setUp()
                    self.connect()
                    self.assertEqual(self.session.jog_distance("B",direction,20),54)
                    self.assertEqual(self.session.jog_distance("B",direction,5),17)
                    q = self.session.jog("B",direction,50,120,20,.05,epoch=10)
                    peak = trip + extra
                    raw = 200 + direction*peak
                    why = "STEP" if trip == 20 else "TIMER"
                    events = self.receive(f"OK,JOG,{BOOT},1,{q},{10+peak},100,{raw},"
                                          f"{trip},{trip},{peak},{peak},120000,{why}",now=.20)
                    if extra == 21:
                        self.assertTrue(any(e.kind == "error" for e in events))
                        self.assertEqual(self.port.tx[-1],b"STOP\n")
                    else:
                        self.assertEqual([(e.kind,e.reason) for e in events],[("jog_done","GUARD_LEARNED")])
                        expected = [3,3,12,12]
                        expected[2+int(direction>0)] = extra+2
                        self.assertEqual(self.session.observed_guards,tuple(expected))
                        self.assertEqual(self.session.jog_distance("B",direction,2),2+extra+2)
                        self.assertEqual(self.session.jog_distance("B",-direction,2),14)

    def test_unknown_a_manual_jog_and_invalid_optional_room(self):
        for direction in (-1, 1):
            self.setUp()
            self.connect()
            before = list(self.port.tx)
            for proof in (-1, -2, 18):
                with self.assertRaises(ValueError):
                    self.session.jog("A", direction, 80, 55, 2, .05, epoch=10, proof=proof)
                self.assertEqual(self.port.tx, before)
            self.session.jog("A", direction, 80, 55, 2, .05, epoch=10)
            self.assertEqual(self.port.tx[-1], f"JOG,{BOOT},1,1,10,A,{direction},80,55,2\n".encode())

    def test_wide_destination_guard_restored_by_stop(self):
        for reserve,required in ((3,19),(14,19),(17,19),(21,23)):
            with self.subTest(reserve=reserve):
                self.setUp()
                self.connect()
                self.session.stop(.05)
                self.receive(f"OK,STOP,{BOOT},2,IDLE,120,{reserve},-,3,-,12,-,12",
                             state(g=2,n=42,e=11,raw=(120+required-1,200)), now=.09)
                self.assertEqual(self.session.jog_distance("A",-1,2), required)
                before=list(self.port.tx)
                with self.assertRaises(ValueError):
                    self.session.jog("A",-1,80,55,2,.10,epoch=11)
                self.assertEqual(self.port.tx,before)
                self.receive(state(g=2,n=43,e=12,raw=(120+required,200)),now=.11)
                q=self.session.jog("A",-1,80,55,2,.12,epoch=12)
                self.assertEqual(self.port.tx[-1],f"JOG,{BOOT},2,{q},12,A,-1,80,55,2\n".encode())

    def start_run(self, *, acknowledge=True):
        self.connect()
        doc = self.send_cfg()
        self.receive(ACK, READY)
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "profile.json"
        save(doc, path)
        self.session.confirm_profile(path, .11)
        self.session.run([Segment((0, 0), 500)], .12)
        self.receive(f"OK,CLEAR,{BOOT},1,3,3,1", now=.13)
        self.receive(f"OK,ADD,{BOOT},1,4,3,0", now=.14)
        if acknowledge:
            self.receive(f"OK,RUN,{BOOT},1,5,3", now=.15)

    def test_lease_needs_matching_run_and_advancing_telemetry(self):
        self.start_run(acknowledge=False)
        def running(n, job=3, op=5):
            return state(n=n, t=n*50, mode="RUN", job=job, op=op, revision=ID)
        self.receive(running(43), now=.21)
        self.assertFalse(any(w.startswith(b"PING,") for w in self.port.tx))
        self.receive(f"OK,RUN,{BOOT},1,5,3", now=.22)
        self.assertEqual(self.port.tx[-1], f"PING,{BOOT},1,1,43\n".encode())
        self.receive(running(43), running(42), now=.43)
        self.receive(running(44, op=4), running(45, job=2), now=.44)
        self.receive(state(n=46, mode="READY", revision=ID), now=.48)
        self.assertEqual(sum(w.startswith(b"PING,") for w in self.port.tx), 1)
        self.receive(running(47), now=.51)
        self.assertEqual(self.port.tx[-1], f"PING,{BOOT},1,2,47\n".encode())
        self.receive(running(48), now=.52)
        self.session.poll(.85)  # n=48 is now too old even though it was never echoed.
        self.assertEqual(sum(w.startswith(b"PING,") for w in self.port.tx), 2)
        self.session.poll(1.51)
        self.assertEqual(self.port.tx[-1], b"STOP\n")
        self.assertFalse(self.session.running)

    def test_run_lease_expires_without_first_matching_telemetry(self):
        self.start_run()
        self.receive(state(n=44, mode="READY", revision=ID), now=1.0)
        self.session.poll(1.141)
        self.assertFalse(self.session.running)
        self.assertEqual(self.port.tx[-1], b"STOP\n")
        self.assertFalse(any(w.startswith(b"PING,") for w in self.port.tx))

    def test_diagnostic_matches_original_probe_even_after_stop(self):
        self.connect()
        self.session.jog("B", -1, 50, 55, 2, .05, epoch=10)
        self.receive(f"OK,JOG,{BOOT},1,1,10,100,199,1,1,2,1,35000,TIMER")
        self.session.jog("A", 1, 80, 55, 2, .11, epoch=10, proof=19)
        self.receive(f"FAULT,{BOOT},1,2,NO_FEEDBACK", now=.12)
        self.receive(f"OK,STOP,{BOOT},2,FAULT",
                     state(2,42,2100,"FAULT",fault="NO_FEEDBACK"), now=.13)
        before = self.port.tx.copy()
        diag = f"DIAG,{BOOT},1,2,A,11011,10000,2,1"
        valid = f"DIAG,{BOOT},1,1,B,4000,4250,-2,-1"
        for wrong in (diag.replace(BOOT, "C"*32), diag.replace(",1,2,A", ",2,2,A"),
                      diag.replace(",2,A", ",3,A"), diag.replace(",A,", ",B,"),
                      diag.replace("11011", "-2")):
            self.assertEqual(self.receive(wrong, now=.14), ())
        events = self.receive(diag, valid, diag, now=.15)
        self.assertEqual([(e.kind, e.gen, e.q, e.data.axis, e.data.first_us, e.data.off_us,
                           e.data.peak_delta, e.data.final_delta) for e in events],
                         [("diagnostic", 1, 2, "A", 11011, 10000, 2, 1),
                          ("diagnostic", 1, 1, "B", 4000, 4250, -2, -1)])
        self.assertEqual(self.port.tx, before)
        self.assertFalse(self.session.ready(.15))

    def test_fault_clear_requires_stop_stability_ack_and_new_idle(self):
        for ack_first in (True, False):
            with self.subTest(ack_first=ack_first):
                self.setUp()
                self.connect()
                self.session.jog("A", -1, 80, 55, 2, .05, epoch=10, proof=19)
                self.receive(f"FAULT,{BOOT},1,1,NO_FEEDBACK", now=.06)
                def fault(n, t, e=10):
                    return state(2, n, t, "FAULT", e, fault="NO_FEEDBACK")
                self.receive(fault(42, 2100), now=.07)
                with self.assertRaises(ValueError):
                    self.session.clear_fault(.07)
                self.receive(f"OK,STOP,{BOOT},2,FAULT", now=.08)
                self.receive(fault(43, 2350, 11), now=.30)  # Coast resets the quiet interval.
                self.receive(fault(44, 2649, 11), now=.59)
                self.assertFalse(self.session.can_clear_fault(.59))
                self.receive(fault(45, 2650, 11), f"FAULT,{BOOT},2,0,NO_FEEDBACK", now=.60)
                self.assertTrue(self.session.can_clear_fault(.60))
                self.session.clear_fault(.60)
                self.assertEqual(self.port.tx[-1], f"UNFAULT,{BOOT},2,1,11\n".encode())
                self.receive(fault(46, 2670, 11), now=.62)
                ack = f"OK,UNFAULT,{BOOT},2,1"
                idle = state(2, 47, 2700, "IDLE", 11)
                first, second = (ack, idle) if ack_first else (idle, ack)
                first_events = self.receive(first, now=.63)
                self.assertNotIn("fault_cleared", [e.kind for e in first_events])
                with self.assertRaises(ValueError):
                    self.session.mark("ZERO", .63, epoch=11)
                writes = self.port.tx.copy()
                events = self.receive(second, now=.64)
                self.assertIn("fault_cleared", [e.kind for e in events])
                self.assertEqual(self.port.tx, writes)
                self.assertEqual(self.port.tx.count(b"STOP\n"), 2)
                self.assertFalse(self.session.ready(.64))
                doc = build_profile(UID, "plotter", "PEN", (-20, 20, -24, 24))
                with self.assertRaisesRegex(ValueError, "VERIFY_A"):
                    self.session.configure("REUSE", doc, (100, 200), .65, epoch=11)
                self.session.jog("A", -1, 80, 55, 2, .65, epoch=11, proof=19)
                self.receive(f"OK,JOG,{BOOT},2,2,12,101,200,1,1,1,1,35000,TIMER",
                             state(2,48,2750,"IDLE",12,raw=(101,200)), now=.66)
                self.session.configure("REUSE", doc, (101, 200), .67, epoch=12)

    def test_reconnected_fault_and_second_failure_require_board_evidence(self):
        for reason in ("NO_FEEDBACK", "ENCODER", "REVERSE", "OTHER_AXIS", "LINK_TIMEOUT"):
            with self.subTest(reason=reason):
                self.setUp()
                self.receive(f"HELLO,5,120,KEATS2,{UID},{BOOT}", now=.01)
                self.receive(state(8,88,0,"FAULT",fault=reason),now=.02)
                self.receive(f"OK,STOP,{BOOT},9,FAULT",state(9,89,50,"FAULT",fault=reason),now=.03)
                self.receive(state(9,90,350,"FAULT",fault=reason), now=.33)
                self.assertEqual(self.session.can_clear_fault(.33), reason == "NO_FEEDBACK")
                if reason == "NO_FEEDBACK":
                    self.session.clear_fault(.33)
                    event, = self.receive(f"ERR,{BOOT},9,1,UNFAULT,RESET_REQUIRED", now=.34)
                    self.assertEqual(event.reason, "RESET_REQUIRED")
                    self.receive(state(9,91,400,"FAULT",fault=reason), now=.38)
                with self.assertRaises(ValueError):
                    self.session.clear_fault(.38)
                self.assertEqual(self.port.tx.count(b"STOP\n"), 1)

    def test_no_edge_diagnostic_or_unexpected_idle_cannot_clear_a_fault(self):
        self.connect()
        self.session.jog("B", 1, 50, 55, 2, .05, epoch=10)
        self.receive(f"FAULT,{BOOT},1,1,NO_FEEDBACK", now=.06)
        events = self.receive(f"DIAG,{BOOT},1,1,B,-1,10000,0,0",
                              f"OK,STOP,{BOOT},2,IDLE", state(2,42,2100), now=.07)
        diag, = [event for event in events if event.kind == "diagnostic"]
        self.assertEqual((diag.data.first_us, diag.data.final_delta), (-1, 0))
        self.assertIn("stopped", [e.kind for e in events])
        self.assertFalse(self.session.can_clear_fault(.08))
        with self.assertRaises(ValueError):
            self.session.jog("B", 1, 50, 55, 2, .08, epoch=10)

    def test_unfault_stale_restarts_quiet_observation_and_extra_ack_is_invalid(self):
        self.connect()
        def fault(n, t):
            return state(2, n, t, "FAULT", fault="NO_FEEDBACK")
        self.receive(state(1,42,2100,"FAULT",fault="NO_FEEDBACK"), now=.05)
        self.assertEqual(self.port.tx[-1], b"STOP\n")
        self.receive(f"OK,STOP,{BOOT},2,FAULT", fault(43,2150), now=.1)
        self.receive(fault(44,2450), now=.4)
        self.session.clear_fault(.4)
        self.receive(f"ERR,{BOOT},2,1,UNFAULT,STALE", now=.41)
        self.assertFalse(self.session.can_clear_fault(.41))
        self.receive(fault(45,2750), now=.70)
        self.session.clear_fault(.70)
        events = self.receive(f"OK,UNFAULT,{BOOT},2,2,10", now=.71)
        self.assertEqual([e.kind for e in events], ["error"])
        self.assertEqual(self.port.tx[-1], b"STOP\n")

    def test_reconnected_cfg_verification_rejection_requires_that_axis_jog(self):
        self.connect()
        doc = build_profile(UID, "plotter", "PEN", (-20, 20, -24, 24))
        self.session.configure("REUSE", doc, (100,200), .05, epoch=10)
        self.receive(f"ERR,{BOOT},1,1,CFG,VERIFY_B", now=.06)
        self.receive(f"OK,STOP,{BOOT},2,IDLE", state(2,42,2100), now=.07)
        self.session.jog("A", 1, 80, 55, 2, .08, epoch=10, proof=19)
        self.receive(f"OK,JOG,{BOOT},2,1,11,99,200,1,1,1,1,35000,TIMER",
                     state(2,43,2150,e=11,raw=(99,200)), now=.09)
        with self.assertRaisesRegex(ValueError, "VERIFY_B"):
            self.session.configure("REUSE", doc, (99,200), .10, epoch=11)
        self.session.jog("B", 1, 50, 55, 2, .11, epoch=11)
        self.receive(f"OK,JOG,{BOOT},2,2,12,99,201,1,1,1,1,35000,TIMER",
                     state(2,44,2200,e=12,raw=(99,201)), now=.12)
        self.session.configure("REUSE", doc, (99,201), .13, epoch=12)

    def test_width_wrap_and_out_of_order(self):
        frame = f"STATE,{BOOT},4294967295,4294967295,4294967295,RUN,4294967295,4294967295,4294967295,-65490,12000,-9223372036854775808,9223372036854775807,-255,255,4294967295,4294967295,119,{ID},31,-"
        self.assertLessEqual(len(frame), 255)
        self.assertEqual(parse_state(frame.split(","), .1).aa, -2**63)
        with self.assertRaises(ValueError):
            parse_state(frame.replace("9223372036854775807", "9223372036854775808").split(","), .1)
        self.connect(n=4294967295, t=4294967295)
        self.receive(state(n=0, t=0), state(n=4294967294, t=4294967294))
        self.assertEqual(self.session.last_state.n, 0)

    def test_unknown_protocol_has_no_stop_side_effect(self):
        for protocol in ("TRAVEL1", "KEATS1", "KEATS2"):
            with self.subTest(protocol=protocol):
                self.setUp()
                self.receive(f"HELLO,4,120,{protocol},{UID},{BOOT}")
                self.assertEqual(self.port.tx, [b"HELLO\n"])
                self.assertTrue(self.session.link_terminated)

    def test_partial_business_frame_is_invalidated(self):
        self.connect()
        self.port.fail = "short"
        self.session.mark("ZERO", .05, epoch=10)
        self.assertEqual(self.port.tx[-2:], [b"!\n", b"STOP\n"])
        self.session.poll(2.05)
        self.assertTrue(self.session.link_terminated)

    def test_g2_deadline_is_fixed_for_all_handle_failures(self):
        for failure in ("waiting", "read", "empty", "write"):
            with self.subTest(failure=failure):
                self.setUp()
                self.connect()
                self.port.fail = failure
                first = 2.05 if failure == "empty" else .25
                if failure == "write":
                    self.session.mark("ZERO", first, epoch=10)
                self.session.poll(first)
                self.assertEqual(self.port.tx.count(b"STOP\n"), 2)
                self.session.poll(first + 1.99)
                self.assertFalse(self.session.link_terminated)
                self.session.poll(first + 2)
                counts = self.port.calls.copy()
                for round_ in range(6):
                    self.session.poll(first + 2.05 * (round_ + 1))
                self.assertTrue(self.session.link_terminated)
                self.assertEqual(self.port.calls, counts)


    def test_late_stop_confirmation_cannot_rearm_terminal(self):
        self.connect()
        self.session.revoke(.11, "lost")
        self.receive(f"OK,STOP,{BOOT},2,IDLE", now=2.10)
        self.receive(state(g=2, n=42), now=2.11)
        self.assertTrue(self.session.link_terminated)
        self.assertEqual(self.session.generation, 1)

    def test_stale_epoch_and_foreign_identity(self):
        self.connect()
        with self.assertRaises(ValueError):
            self.session.jog("A", 1, 80, 55, 2, .05, epoch=9)
        self.assertFalse(any(data.startswith(b"JOG,") for data in self.port.tx))
        self.receive(state(n=42).replace(BOOT, "C" * 32))
        self.assertEqual(self.port.tx[-1], b"STOP\n")

    def test_cfg_profile_must_have_state_and_ack(self):
        self.connect()
        self.send_cfg()
        self.receive(READY)
        self.assertFalse(self.session.ready(.1))
        with self.assertRaises(ValueError):
            self.session.confirm_profile(None, .1)
        self.session.poll(2.08)
        self.assertEqual(self.port.tx[-1], b"STOP\n")

    def test_faults_cancel_pending_jog(self):
        self.connect()
        self.session.jog("B", -1, 50, 55, 2, .05, epoch=10)
        events = self.receive(f"FAULT,{BOOT},1,1,NO_FEEDBACK", now=.06)
        self.assertEqual((events[0].kind, events[0].q, events[0].reason), ("fault", 1, "NO_FEEDBACK"))
        self.assertIsNone(self.session.pending)
        self.assertEqual(self.port.tx[-1], b"STOP\n")

    def test_state_events_and_callback_include_reordered_samples_once(self):
        for repeat in (False, True):
            with self.subTest(repeat=repeat):
                self.setUp()
                self.connect(n=40)
                latest = state(n=43, t=2150, mode="READY", e=12)
                late = state(n=42, t=2100, mode="IDLE", e=11)
                final = state(n=44, t=2200, mode="READY", e=13)
                frames = [latest, late, late, final] if repeat else [latest, late, final]
                seen = []
                self.port.rx.extend(("\n".join(frames) + "\n").encode())
                events = self.session.poll(.1, seen.append)
                samples = [event.data for event in events if event.kind == "state"]
                self.assertEqual([sample.n for sample in samples], [43, 42, 44])
                self.assertEqual([sample.t for sample in samples], [2150, 2100, 2200])
                self.assertEqual(seen, samples)
                self.assertIs(self.session.last_state, samples[-1])
                self.assertEqual(self.session.last_state.mode, "READY")

    def test_late_state_keeps_control_snapshot_and_freshness(self):
        self.connect(n=41)
        self.receive(state(n=107, t=5350, mode="READY", e=20), now=.10)
        latest = self.session.last_state
        oldest_allowed = state(n=44, t=2200, mode="IDLE", e=10)
        rejected = state(n=43, t=2150, mode="IDLE", e=9)
        events = self.receive(oldest_allowed, rejected, now=.34)
        self.assertEqual([event.data.n for event in events], [44])
        self.assertIs(self.session.last_state, latest)
        self.assertEqual((latest.mode, latest.e, latest.now), ("READY", 20, .10))
        with self.assertRaises(ValueError):
            self.session.mark("ZERO", .35, epoch=10)
        with self.assertRaises(ValueError):
            self.session.mark("ZERO", .46, epoch=20)

    def test_state_window_deduplicates_across_uint32_wrap(self):
        self.connect(n=0xFFFFFFFD, t=0xFFFFFFFD)
        sequence = (0xFFFFFFFE, 0xFFFFFFFF, 0, 0xFFFFFFFF, 1)
        events = self.receive(*(state(n=n, t=n) for n in sequence))
        self.assertEqual([event.data.n for event in events], [0xFFFFFFFE, 0xFFFFFFFF, 0, 1])
        self.assertEqual(self.session.last_state.n, 1)


    def test_old_generation_frames_and_fault_during_and_after_stop(self):
        self.connect()
        old_frames = (
            f"DONE,{BOOT},1,6,3,45,2250", ACK, state(n=99, e=30),
            f"ERR,{BOOT},1,1,MARK,FAULT", f"FAULT,{BOOT},1,1,LINK_TIMEOUT",
            f"OK,STOP,{BOOT},1,IDLE",
        )
        self.session.stop(.05)
        previous = self.session.last_state
        self.assertEqual(self.receive(*old_frames, now=.06), ())
        self.assertIs(self.session.last_state, previous)
        self.receive(f"OK,STOP,{BOOT},2,IDLE", state(g=2, n=42), now=.07)
        self.session.mark("ZERO", .08, epoch=10)
        pending = self.session.pending
        writes = self.port.tx.copy()
        self.assertEqual(self.receive(*old_frames), ())
        self.assertEqual(self.session.last_state.n, 42)
        self.assertIs(self.session.pending, pending)
        self.assertEqual(self.port.tx, writes)
        events = self.receive(f"FAULT,{BOOT},2,0,LINK_TIMEOUT", now=.11)
        self.assertEqual(events[0].kind, "fault")
        self.assertIsNone(self.session.pending)
        self.assertEqual(self.port.tx.count(b"STOP\n"), 3)

    def test_foreign_future_malformed_and_wrong_request_revoke(self):
        frames = (
            f"DONE,{'C'*32},1,6,3,45,2250",
            f"DONE,{BOOT},3,6,3,45,2250",
            f"DONE,{BOOT},1,6,3,NaN,2250",
            f"DONE,{BOOT},2,6,3,45,2250",
            f"OK,JOG,{BOOT},1,1,11,99,200,1,1,1,1,4250,ARG",
            f"OK,MARK,{BOOT},2,7,ZERO,10,100,200,16",
            state(g=3, n=99),
            f"ERR,{'C'*32},1,1,MARK,FAULT",
        )
        for frame in frames:
            with self.subTest(frame=frame):
                self.setUp()
                self.connect()
                self.session.stop(.05)
                self.receive(f"OK,STOP,{BOOT},2,IDLE", state(g=2, n=42), now=.07)
                self.session.mark("ZERO", .08, epoch=10)
                self.assertEqual([event.kind for event in self.receive(frame)], ["error"])
                self.assertEqual(self.port.tx.count(b"STOP\n"), 3)

    def test_new_uses_jog_guards_and_allows_reteaching_from_ready(self):
        self.connect()
        previous = self.send_cfg()
        self.receive(ACK, READY)
        self.session.jog("A", 1, 80, 55, 2, .11, epoch=10)
        self.receive(f"OK,JOG,{BOOT},1,3,11,97,200,1,1,3,3,35000,TIMER", now=.12)
        self.assertEqual(self.session.observed_guards, (3, 4, 12, 12))
        inherited = build_profile(UID, "plotter", "PEN", (-20, 20, -24, 24),
                                  guards=(5, 3, 13, 12))
        self.assertEqual(self.session.guards_for_new(inherited), (5, 4, 13, 12))
        self.assertIn(("A", 1), self.session.observed_guard_directions)
        marks = (("AMIN", 80, 200), ("AMAX", 120, 200), ("BMIN", 100, 176),
                 ("BMAX", 100, 224), ("ZERO", 100, 200))
        for index, (kind, ra, rb) in enumerate(marks):
            epoch = 11 + index
            mode = "READY" if not index else "IDLE"
            telemetry = f"STATE,{BOOT},1,{43+index},2150,{mode},{epoch},{ra},{rb},-,-,0,0,0,0,0,0,-,{ID},0,-"
            self.receive(telemetry, now=.13)
            self.session.mark(kind, .13, epoch=epoch)
            self.receive(f"OK,MARK,{BOOT},1,{4+index},{kind},{epoch},{ra},{rb},{(2 << index)-1}", now=.14)
        with self.assertRaisesRegex(ValueError, "measured reserves"):
            self.session.configure("NEW", previous, (100, 200), .15, epoch=15)
        profile = build_profile(UID, "plotter", "PEN", (-20, 20, -24, 24),
                                guards=self.session.guards_for_new(inherited))
        self.session.configure("NEW", profile, (100, 200), .15, epoch=15)
        self.assertTrue(self.port.tx[-1].endswith(b",0,0,5,4,13,12\n"))
        self.session.stop(.16)
        self.assertEqual(self.session.observed_guards, (3, 4, 12, 12))

    def test_paper_uses_permanent_mark_for_b_tolerance(self):
        for captured, allowed in ((2, True), (-2, True), (25, False), (-3, False), (4, False)):
            with self.subTest(captured=captured):
                self.setUp()
                self.connect()
                old = build_profile(UID, "plotter", "PEN", (-20, 20, -50, 50),
                                    zero=(0, 2), revision=ID)
                self.session.configure("REUSE", old, (100, 200), .05, epoch=10)
                payload = self.port.tx[-1].decode().strip().split(",")[6:]
                echo = ",".join(["OK", "CFG", BOOT, "1", "1", *payload])
                self.receive(echo, READY, now=.06)
                raw_b = 200 + captured
                self.receive(f"STATE,{BOOT},1,43,2150,READY,11,100,{raw_b},-,-,0,0,0,0,0,0,-,{ID},0,-")
                self.session.mark("ZERO", .11, epoch=11)
                self.receive(f"OK,MARK,{BOOT},1,2,ZERO,11,100,{raw_b},16", now=.12)
                proposed = build_profile(UID, "plotter", "PEN", (-20, 20, -50, 50),
                                         zero=(0, captured if allowed else 2))
                if allowed:
                    self.session.configure("PAPER", proposed, (100, 200), .13, epoch=11)
                    self.assertIn(b",PAPER,", self.port.tx[-1])
                else:
                    writes = self.port.tx.copy()
                    with self.assertRaisesRegex(ValueError, "B is off its neutral witness mark"):
                        self.session.configure("PAPER", proposed, (100, 200), .13, epoch=11)
                    self.assertEqual(self.port.tx, writes)

    def test_edit_accepts_only_independently_captured_fields_on_the_bound_anchor(self):
        self.connect()
        self.send_cfg()
        self.receive(ACK, READY)
        self.receive(state(n=43, mode="READY", e=11, raw=(85, 205), revision=ID), now=.11)
        self.session.mark("AMIN", .11, epoch=11)
        self.receive(f"OK,MARK,{BOOT},1,3,AMIN,11,85,205,1", now=.12)
        self.receive(state(n=44, e=12, raw=(102, 201)), now=.13)
        self.session.mark("ZERO", .13, epoch=12)
        self.receive(f"OK,MARK,{BOOT},1,4,ZERO,12,102,201,17", now=.14)
        good_bounds = (-15, 20, -24, 24)
        good_zero = (2, 1)
        writes = self.port.tx.copy()
        for bounds, zero, anchor, extra in (
            ((-14, 20, -24, 24), good_zero, (100,200), {}),
            ((-15, 19, -24, 24), good_zero, (100,200), {}),
            ((-15, 20, -23, 24), good_zero, (100,200), {}),
            (good_bounds, (2, 0), (100,200), {}),
            (good_bounds, good_zero, (102,201), {}),
            (good_bounds, good_zero, (100,200), {"revision": ID}),
            (good_bounds, good_zero, (100,200), {"paper_sign": (-1, 1)}),
        ):
            with self.subTest(bounds=bounds, zero=zero, anchor=anchor, extra=extra):
                with self.assertRaises(ValueError):
                    proposed = build_profile(UID, "plotter", "PEN", bounds, zero=zero, **extra)
                    self.session.configure("EDIT", proposed, anchor, .15, epoch=12)
                self.assertEqual(self.port.tx, writes)
        good = build_profile(UID, "plotter", "PEN", good_bounds, zero=good_zero, guards=(4,4,12,12))
        self.session.configure("EDIT", good, (100,200), .15, epoch=12)
        self.assertTrue(self.port.tx[-1].endswith(b",-15,20,-24,24,2,1,4,4,12,12\n"))
        self.assertIn(b",EDIT,", self.port.tx[-1])

    def test_guard_only_edit_replaces_undersized_profile_after_echo_state_and_disk(self):
        self.connect()
        old = self.send_cfg()
        self.receive(ACK, READY)
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "profile.json"
        save(old, path)
        self.session.confirm_profile(path, .10)
        self.session.jog("A", 1, 80, 55, 2, .11, epoch=10)
        self.receive(f"OK,JOG,{BOOT},1,3,11,99,200,1,1,3,1,35000,TIMER",
                     state(n=43,e=11,raw=(99,200)), now=.12)
        new = build_profile(UID, "plotter", "PEN", old["bounds"], guards=(3,4,12,12))
        for wrong in (build_profile(UID, "plotter", "PEN", old["bounds"]),
                      build_profile(UID, "plotter", "PEN", (-19,20,-24,24), guards=new["guards"])):
            with self.assertRaises(ValueError):
                self.session.configure("EDIT", wrong, (100,200), .12, epoch=11)
        q = self.session.configure("EDIT", new, (100,200), .13, epoch=11)
        fields = self.port.tx[-1].decode().strip().split(",")[6:]
        ready = state(n=44,mode="READY",e=11,raw=(99,200),revision=new["revision"])
        self.receive(ready, ",".join(["OK","CFG",BOOT,"1",str(q),*fields]), now=.14)
        self.assertFalse(self.session.ready(.14))
        self.assertEqual(self.session.exceeded_guard_directions, {("A",1)})
        save(new, path, expected_revision=old["revision"], expected_sha256=old["sha256"])
        self.session.confirm_profile(path, .15)
        self.assertTrue(self.session.ready(.15))
        with self.assertRaisesRegex(ValueError, "measured reserves"):
            self.session.configure("EDIT", old, (100,200), .16, epoch=11)

    def test_mark_echo_must_match_the_requested_raw_position(self):
        self.connect()
        self.session.mark("AMAX", .05, epoch=10)
        events = self.receive(f"OK,MARK,{BOOT},1,1,AMAX,10,99,200,2")
        self.assertEqual([e.kind for e in events], ["error"])
        self.assertEqual(self.port.tx[-1], b"STOP\n")

    def test_ready_jog_guard_growth_requires_persisted_new_and_shrinks_run(self):
        cases = (
            ("A", 1, 3, (12, 0), (10, 0)),
            ("A", -1, 3, (-54, 0), (-52, 0)),
            ("B", 1, 12, (0, 37.5 * 360 / 1494), (0, 36.5 * 360 / 1494)),
        )
        for axis, direction, peak, old_target, new_target in cases:
            with self.subTest(axis=axis, direction=direction), tempfile.TemporaryDirectory() as directory:
                self.setUp()
                self.connect()
                path = Path(directory) / "profile.json"
                bounds = (-30, 9, -50, 50)
                old = build_profile(UID, "plotter", "PEN", bounds, revision=ID)
                save(old, path)
                self.session.configure("REUSE", old, (100, 200), .05, epoch=10)
                payload = self.port.tx[-1].decode().strip().split(",")[6:]
                self.receive(",".join(["OK", "CFG", BOOT, "1", "1", *payload]), READY, now=.06)
                self.session.confirm_profile(path, .06)
                self.assertTrue(self.session.ready(.06))
                disk_before = path.read_bytes()

                self.receive(state(n=43,t=2110,mode="READY",revision=ID,raw=(90,200)),now=.065)
                self.session.jog(axis, direction, *((80,55,2) if axis=="A" else (50,55,2)), .07, epoch=10)
                events = self.receive(f"OK,JOG,{BOOT},1,2,11,100,200,1,1,{peak},{peak},35000,TIMER", now=.08)
                self.assertEqual(events[0].reason, "GUARD_EXCEEDED")
                self.assertEqual(self.session.last_state.mode, "READY")
                self.assertFalse(self.session.ready(.08))
                self.assertEqual(self.session.exceeded_guard_directions, {(axis, direction)})
                self.assertEqual(self.session.observed_guards[2 * (axis == "B") + (direction == 1)], peak + 1)
                writes = self.port.tx.copy()
                with self.assertRaisesRegex(ValueError, "jog reserves increased"):
                    self.session.run([Segment(old_target, 50)], .08)
                with self.assertRaisesRegex(ValueError, "configuration"):
                    self.session.confirm_profile(path, .08)
                self.assertEqual(self.port.tx, writes)

                self.receive(READY.replace(",42,2100,READY,10,", ",44,2150,READY,11,"), now=.09)
                self.assertFalse(self.session.ready(.09))
                with self.assertRaisesRegex(ValueError, "configuration"):
                    self.session.confirm_profile(path, .09)
                self.receive(state(n=45, e=11), now=.09)
                with self.assertRaisesRegex(ValueError, "jog reserves increased"):
                    self.session.configure("REUSE", old, (100, 200), .09, epoch=11)
                self.assertEqual(self.port.tx, writes)
                self.assertEqual(path.read_bytes(), disk_before)

                marks = (("AMIN", 70, 200), ("AMAX", 109, 200), ("BMIN", 100, 150),
                         ("BMAX", 100, 250), ("ZERO", 100, 200))
                for offset, (kind, ra, rb) in enumerate(marks):
                    frame = f"STATE,{BOOT},1,{46+offset},2200,IDLE,{12+offset},{ra},{rb},-,-,0,0,0,0,0,0,-,-,0,-"
                    self.receive(frame, now=.10)
                    self.session.mark(kind, .10, epoch=12+offset)
                    self.receive(f"OK,MARK,{BOOT},1,{3+offset},{kind},{12+offset},{ra},{rb},{(2 << offset)-1}", now=.11)
                profile = build_profile(UID, "plotter", "PEN", bounds, guards=self.session.guards_for_new(old))
                self.session.configure("NEW", profile, (100, 200), .12, epoch=16)
                payload = self.port.tx[-1].decode().strip().split(",")[6:]
                ready = f"STATE,{BOOT},1,51,2250,READY,16,100,200,-,-,0,0,0,0,0,0,-,{profile['revision']},0,-"
                self.receive(",".join(["OK", "CFG", BOOT, "1", "8", *payload]), ready, now=.13)
                self.assertFalse(self.session.ready(.13))
                self.assertEqual(path.read_bytes(), disk_before)
                save(profile, path, expected_revision=old["revision"], expected_sha256=old["sha256"])
                self.session.confirm_profile(path, .14)
                self.assertTrue(self.session.ready(.14))
                self.assertFalse(self.session.exceeded_guard_directions)
                writes = self.port.tx.copy()
                with self.assertRaisesRegex(ValueError, "outside inner bounds"):
                    self.session.run([Segment(old_target, 50)], .14)
                self.assertEqual(self.port.tx, writes)
                self.session.run([Segment(new_target, 50)], .14)
                self.assertTrue(self.port.tx[-1].startswith(b"CLEAR,"))
