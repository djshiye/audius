"""Quitting lets running fades finish, and the one-time volume notice waits for the page."""
import time
import unittest

from audius import babyface as bf

try:
    from audius import app
except (ImportError, ValueError):       # no GTK 4 / libadwaita / WebKitGTK (CI's build container)
    app = None

VOLUME = bf.volume_ctl("AN1")


class FakeCtl:
    def __init__(self):
        self.log = []
        self.closed = False

    def write(self, name, value):
        self.log.append((name, value))
        return True

    def close(self):
        self.closed = True


class WriterStop(unittest.TestCase):
    def setUp(self):
        self.ctl = FakeCtl()
        names = (VOLUME, "Mic-AN1 Gain")
        self.writer = bf.Writer(lambda: self.ctl, {n: n for n in names}, dict.fromkeys(names, 0), lambda e: None)
        self.writer.start()

    def test_a_running_fade_finishes_without_a_jump(self):
        end = bf.db_to_raw(-40)
        began = time.monotonic()
        self.writer.ramp(VOLUME, end, 0.3)
        time.sleep(0.05)
        self.writer.stop()
        self.writer.join(2)
        self.assertFalse(self.writer.is_alive())
        self.assertGreaterEqual(time.monotonic() - began, 0.3)      # at its own pace
        values = [v for _, v in self.ctl.log]
        self.assertEqual(values[-1], bf.even(end))
        self.assertEqual(values, sorted(values))
        self.assertLessEqual(max(values), end)
        self.assertTrue(self.ctl.closed)

    def test_a_finishing_fade_keeps_its_pace(self):
        self.writer.ramp(VOLUME, bf.db_to_raw(-40), 0.3)
        time.sleep(0.05)
        self.writer.stop()
        self.writer.join(2)
        # one write per STEP, not a flood of USB transfers while it waits to finish
        self.assertLessEqual(len(self.ctl.log), 0.3 / bf.Writer.STEP + 5)

    def test_queued_writes_are_sent(self):
        self.writer.set("Mic-AN1 Gain", 20)
        self.writer.stop()
        self.writer.join(2)
        self.assertEqual(self.ctl.log, [("Mic-AN1 Gain", 20)])

    def test_idle_writer_stops_at_once_and_writes_nothing(self):
        self.writer.stop()
        self.writer.join(2)
        self.assertFalse(self.writer.is_alive())
        self.assertEqual(self.ctl.log, [])

    def test_a_gone_card_drops_the_fade(self):
        self.writer.ramp(VOLUME, bf.db_to_raw(-40), 60)
        self.writer.stop(finish=False)
        self.writer.join(2)
        self.assertFalse(self.writer.is_alive())


@unittest.skipIf(app is None, "needs GTK 4, libadwaita and WebKitGTK")
class BootNotice(unittest.TestCase):
    def setUp(self):
        original = app.bootstate.notice
        self.addCleanup(setattr, app.bootstate, "notice", original)
        app.bootstate.notice = lambda: "Old volume"

        class Cfg(dict):
            def changed(self):
                pass

        self.a = a = app.App.__new__(app.App)
        a.args = type("Args", (), {"demo": False})
        a.cfg = Cfg(notices={})
        a.mixer = object()
        a.ready = False
        a._queue = []
        a.pushed = []
        a.push = a.pushed.append
        a.update_meters = lambda: None

    def test_waits_for_the_page_then_shows_once(self):
        self.a._boot_state_notice()             # the device connects before the page exists
        self.assertEqual((self.a.pushed, self.a.cfg["notices"]), ([], {}))
        self.a.ready = True
        self.a._after_ready()
        self.a._after_ready()
        self.assertEqual(self.a.pushed, [{"toast": {"text": "Old volume"}}])
        self.assertTrue(self.a.cfg["notices"]["boot_volumes"])


if __name__ == "__main__":
    unittest.main()
