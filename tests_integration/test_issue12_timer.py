import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "client_python"))
from turn_clock import TurnClock


class TurnClockTests(unittest.TestCase):
    def test_pause_resume_preserves_remaining(self):
        now = [100.0]
        clock = TurnClock(now=lambda: now[0])
        clock.reset(30)
        now[0] = 110.25
        clock.freeze()
        now[0] = 160.25
        self.assertEqual(clock.remaining_seconds(), 20)
        clock.resume()
        now[0] = 161.25
        self.assertEqual(clock.remaining_seconds(), 19)
        now[0] = 200.0
        self.assertEqual(clock.remaining_seconds(), 0)

    def test_unlimited(self):
        now = [0.0]
        clock = TurnClock(now=lambda: now[0])
        clock.reset(0)
        now[0] = 1000.0
        clock.freeze()
        clock.resume()
        self.assertIsNone(clock.remaining_seconds())

    def test_duplicate_freeze_and_resume(self):
        now = [0.0]
        clock = TurnClock(now=lambda: now[0])
        clock.reset(5)
        now[0] = 1.5
        clock.freeze()
        clock.freeze()
        now[0] = 9.0
        clock.resume()
        clock.resume()
        self.assertEqual(clock.remaining_seconds(), 4)
