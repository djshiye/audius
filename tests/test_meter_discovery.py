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
    m._pipelines, m._restart_id, m._generation = [], None, 0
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


if __name__ == "__main__":
    unittest.main()
