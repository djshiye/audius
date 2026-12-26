"""pw-dump runs off the UI thread; a late answer must never reopen the capture stream
(and light GNOME's microphone indicator) after the meters were stopped."""
import unittest

try:
    from audius import meters
except (ImportError, ValueError):       # no GStreamer introspection data (CI's build container)
    meters = None

try:
    from audius import app
except (ImportError, ValueError):       # no GTK 4 / libadwaita / WebKitGTK
    app = None


def fake_meters():
    m = meters.Meters.__new__(meters.Meters)
    m.on_levels = lambda levels: None
    m._pipelines, m._restart_id, m._generation, m._retries = [], None, 0, 0
    m._nodes = {"source": {"name": "old"}}
    m.channels = []
    m.on_channels = None
    m.started = []
    m.start = lambda nodes: m.started.append(nodes)
    return m


@unittest.skipIf(meters is None, "needs GStreamer's introspection data")
class MeterRestartTest(unittest.TestCase):
    def setUp(self):
        self.m = fake_meters()
        self.pending = []
        self.m.discover = self.pending.append

    def test_restart_waits_for_discovery_and_uses_fresh_nodes(self):
        self.m._restart()
        self.assertEqual(self.m.started, [])          # nothing blocks: the answer comes later
        self.pending.pop()({"source": {"name": "new"}})
        self.assertEqual(self.m.started, [{"source": {"name": "new"}}])

    def test_late_discovery_after_stop_does_nothing(self):
        self.m._restart()
        self.m.stop()                                 # window hidden while pw-dump runs
        self.pending.pop()({"source": {"name": "new"}})
        self.assertEqual(self.m.started, [])

    def test_found_nothing_yet_is_retried_until_stopped(self):
        self.m._nodes = {}                            # PipeWire hadn't created the nodes yet
        self.m._restart()
        self.pending.pop()({"source": {"name": "late"}})
        self.assertEqual(self.m.started, [{"source": {"name": "late"}}])
        self.m._restart()
        self.m.stop()
        self.pending.pop()({"source": {"name": "late"}})
        self.assertEqual(len(self.m.started), 1)

    def test_failed_discovery_falls_back_to_known_nodes(self):
        self.m._restart()
        self.pending.pop()(None)
        self.assertEqual(self.m.started, [{"source": {"name": "old"}}])


@unittest.skipIf(app is None, "needs GTK 4, libadwaita and WebKitGTK")
class AppDiscoveryTest(unittest.TestCase):
    def make(self, wanted):
        a = app.App.__new__(app.App)
        a._finding_nodes = True
        a._meter_source = 1
        a.pushed = []
        a.push = a.pushed.append
        a.meters = fake_meters()
        a.meters_wanted = lambda: wanted
        return a

    def test_starts_meters_when_still_wanted(self):
        a = self.make(wanted=True)
        a._on_nodes_found({"source": {"name": "bf"}})
        self.assertEqual(a.meters.started, [{"source": {"name": "bf"}}])
        self.assertFalse(a._finding_nodes)

    def test_hidden_window_never_opens_the_mic(self):
        a = self.make(wanted=False)
        a._on_nodes_found({"source": {"name": "bf"}})
        self.assertEqual(a.meters.started, [])
        self.assertFalse(a._finding_nodes)            # a later show can look again

    def test_hiding_the_window_cancels_a_pending_retry(self):
        a = self.make(wanted=False)
        a.cfg = {"prefs": {"meters": True}}
        a._levels, a._levels_dirty = {"in:AN1": (0, 0)}, True
        generation = a.meters._generation
        a.update_meters()                             # nothing runs yet, but a retry may be waiting
        self.assertGreater(a.meters._generation, generation)
        self.assertEqual((a._levels, a._levels_dirty, a.pushed), ({}, False, []))


if __name__ == "__main__":
    unittest.main()
