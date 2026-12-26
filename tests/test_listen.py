"""The "Listen on" control for other programs: its rules, and the object on a real (private) bus."""
import math
import shutil
import time
import unittest
from types import SimpleNamespace

from audius import babyface as bf
from audius import mixer as mx
from tests.test_model import make_mixer

try:
    from gi.repository import Gio, GLib
    from audius import listen
except ImportError:
    listen = None
try:
    from audius import app
except (ImportError, ValueError):       # no GTK 4 / libadwaita / WebKitGTK (CI's build container)
    app = None


@unittest.skipIf(listen is None, "needs PyGObject")
class ListenCase(unittest.TestCase):
    def setUp(self):
        self.m, self.dev, self.cfg, self.clock, _, _ = make_mixer()
        self.connected = True
        self.api = listen.Listen(lambda: self.m if self.connected else None)

    def output(self, name):
        return self.api.state()["Outputs"][name]

    def raw(self, out):
        return self.dev.values[bf.volume_ctl(out)]

    def fades(self, out):
        """(start, end, seconds) of every ramp sent to this output's left volume."""
        return [(s, e, d) for n, s, e, d in self.dev.ramps if n == bf.volume_ctl(out)]

    def assertRefused(self, error, call, *args):
        before = dict(self.dev.values), list(self.dev.ramps), dict(self.cfg["volumes"])
        with self.assertRaises(listen.Refused) as caught:
            call(*args)
        self.assertEqual(caught.exception.error, "io.github.djshiye.Audius.Error." + error)
        self.assertEqual((dict(self.dev.values), list(self.dev.ramps), dict(self.cfg["volumes"])), before)

    def assertDb(self, raw, db):
        self.assertAlmostEqual(bf.raw_to_db(raw), db, delta=0.1)


class State(ListenCase):
    def test_reading_writes_nothing(self):
        before = dict(self.dev.values)
        state = self.api.state()
        self.assertTrue(state["Connected"])
        self.assertEqual(set(state["Outputs"]), {"phones", "speakers"})
        self.assertEqual((self.dev.values, self.dev.ramps), (before, []))

    def test_not_connected(self):
        self.connected = False
        self.assertEqual(self.api.state(), {"Connected": False, "Preset": "", "Outputs": {}})

    def test_uncertain_output_has_no_volume(self):
        self.assertEqual(self.output("phones"), {"on": True, "certain": False, "limit": 0.0, "dimmed": False})

    def test_headphones_become_uncertain_and_speakers_dont(self):
        self.m.set_volume("PH3", -20)
        self.m.set_volume("AN1", -30)
        self.assertEqual(self.output("phones")["volume"], -20)
        self.clock.t += mx.TAKEOVER_WINDOW + 1
        phones, speakers = self.output("phones"), self.output("speakers")
        self.assertEqual((phones["certain"], phones["last"]), (False, -20))
        self.assertNotIn("volume", phones)
        self.assertEqual((speakers["certain"], speakers["volume"], speakers["last"]), (True, -30, -30))

    def test_last_is_only_from_this_boot(self):
        self.m.set_volume("PH3", -20)
        again = mx.Mixer(self.dev, self.cfg, clock=self.clock, boot="boot-1")
        self.assertEqual(again.last_volume("PH3"), -20)
        after_reboot = mx.Mixer(self.dev, self.cfg, clock=self.clock, boot="boot-2")
        self.assertIsNone(after_reboot.last_volume("PH3"))
        self.cfg["volumes_boot"] = None                 # which boot this is can't be told
        unknown = mx.Mixer(self.dev, self.cfg, clock=self.clock, boot="")
        unknown.boot = None
        self.assertIsNone(unknown.last_volume("PH3"))
        self.assertFalse(unknown.volume_known("AN1"))
        unknown.set_volume("PH3", -25)                  # but this one was just now
        self.assertEqual(unknown.last_volume("PH3"), -25)

    def test_silence(self):
        self.m.set_volume("PH3", None)
        phones = self.output("phones")
        self.assertEqual((phones["certain"], phones["volume"]), (True, -120))
        self.assertNotIn("last", phones)


class Calls(ListenCase):
    def test_refusals_leave_the_device_alone(self):
        self.assertRefused("UnknownName", self.api.set_preset, "loud")
        self.assertRefused("UnknownName", self.api.set_volume, "AN1", -20.0, True)
        for bad in (math.nan, math.inf, -math.inf):
            self.assertRefused("BadValue", self.api.set_volume, "phones", bad, True)
        self.assertRefused("VolumeUncertain", self.api.set_volume, "phones", -20.0, False)
        self.m.set_output_on("AN1", False)
        self.assertRefused("OutputOff", self.api.set_volume, "speakers", -20.0, True)
        self.connected = False
        self.assertRefused("NotConnected", self.api.set_preset, "both")
        self.assertRefused("NotConnected", self.api.set_volume, "phones", -20.0, True)

    def test_uncertain_volume_fades_in_even_with_the_normal_fade_off(self):
        self.cfg["prefs"]["takeover_fade"] = False
        self.api.set_volume("phones", -20.0, True)
        (start, end, seconds), = self.fades("PH3")
        self.assertDb(start, -60)
        self.assertDb(end, -20)
        self.assertEqual(seconds, mx.TAKEOVER_FADE)

    def test_a_drag_doesnt_dip_when_it_ends(self):
        self.api.set_volume("phones", -20.0, True)
        self.clock.t += 1
        self.api.set_volume("phones", -18.0, False)
        self.api.set_volume("phones", -17.0, True)
        self.assertEqual([s for s, _, _ in self.fades("PH3")[1:]], [None, None])
        self.assertDb(self.raw("PH3"), -17)

    def test_a_step_after_45_s_fades_in_again(self):
        self.api.set_volume("speakers", -30.0, True)
        self.clock.t += mx.TAKEOVER_WINDOW + 1
        self.api.set_volume("speakers", -29.0, False)
        self.assertDb(self.fades("AN1")[-1][0], -60)

    def test_ceiling(self):
        self.m.set_limit("PH3", -10)
        self.api.set_volume("phones", 6.0, True)
        self.assertDb(self.raw("PH3"), -10)

    def test_speakers_start_quiet_only_until_audius_has_set_them(self):
        self.api.set_volume("speakers", 0.0, True)
        self.assertDb(self.raw("AN1"), -40)
        self.dev.values[bf.volume_ctl("AN1")] = self.dev.values[bf.volume_ctl("AN2")] = 0
        self.m.on_device_change({bf.volume_ctl("AN1"): 0})      # another app moved them: uncertain again
        self.assertFalse(self.output("speakers")["certain"])
        self.api.set_volume("speakers", -5.0, True)
        self.assertDb(self.raw("AN1"), -5)
        self.assertDb(self.fades("AN1")[-1][0], -60)

    def test_quieter_than_the_start_level_is_kept(self):
        self.api.set_volume("speakers", -50.0, True)
        self.assertDb(self.raw("AN1"), -50)

    def test_speakers_are_capped_again_after_a_reboot(self):
        self.api.set_volume("speakers", -40.0, True)
        self.api.set_volume("speakers", -5.0, False)
        self.m = mx.Mixer(self.dev, self.cfg, clock=self.clock, boot="boot-2")
        self.api.set_volume("speakers", 0.0, True)
        self.assertDb(self.raw("AN1"), -40)

    def test_preset_is_one_undo_step_and_volume_is_none(self):
        self.api.set_preset("speakers")
        self.assertEqual(self.api.state()["Preset"], "speakers")
        self.assertEqual(self.output("speakers")["last"], -40)      # the quiet start
        self.api.set_volume("speakers", -30.0, False)
        self.m.undo()
        self.assertEqual(self.api.state()["Preset"], "both")
        self.assertFalse(self.m.undo_view()["can_undo"])
        self.assertDb(self.raw("AN1"), -30)

    def test_window_in_the_background_forgets_only_what_it_set(self):
        self.m.set_volume("PH3", -20)
        self.clock.t += 1
        away = self.clock.t
        self.clock.t += 1
        self.m.set_volume("AN1", -30)
        self.m.forget_volumes(before=away)
        self.assertFalse(self.m.volume_fresh("PH3"))
        self.assertTrue(self.m.volume_fresh("AN1"))
        self.m.forget_volumes()
        self.assertFalse(self.m.volume_fresh("AN1"))


@unittest.skipIf(shutil.which("dbus-daemon") is None, "needs dbus-daemon")
class OnTheBus(ListenCase):
    @classmethod
    def setUpClass(cls):
        if listen is None:
            raise unittest.SkipTest("needs PyGObject")
        cls.bus = Gio.TestDBus.new(Gio.TestDBusFlags.NONE)
        cls.bus.up()

    @classmethod
    def tearDownClass(cls):
        cls.bus.stop()

    def connection(self):
        flags = Gio.DBusConnectionFlags
        c = Gio.DBusConnection.new_for_address_sync(
            self.bus.get_bus_address(), flags.AUTHENTICATION_CLIENT | flags.MESSAGE_BUS_CONNECTION, None, None)
        self.addCleanup(c.close_sync, None)
        return c

    def setUp(self):
        super().setUp()
        self.server, self.client = self.connection(), self.connection()
        self.used = 0

        def on_used():
            self.used += 1
        self.object = listen.ListenObject(self.api, on_used)
        self.object.export(self.server)
        self.addCleanup(self.object.unexport)
        self.m.listener = lambda patch: self.object.publish()
        self.signals = []
        self.client.signal_subscribe(self.server.get_unique_name(), listen.PROPERTIES, "PropertiesChanged",
                                     listen.OBJECT_PATH, None, Gio.DBusSignalFlags.NONE,
                                     lambda *a: self.signals.append(a[5].unpack()))

    def call(self, interface, method, args):
        done = []
        self.client.call(self.server.get_unique_name(), listen.OBJECT_PATH, interface, method, args, None,
                         Gio.DBusCallFlags.NONE, 5000, None, lambda c, r: done.append(r))
        while not done:
            GLib.MainContext.default().iteration(True)
        result = self.client.call_finish(done[0])
        return result.unpack()

    def get_all(self):
        return self.call(listen.PROPERTIES, "GetAll", GLib.Variant("(s)", (listen.IFACE,)))[0]

    def test_properties(self):
        props = self.get_all()
        self.assertEqual((props["ApiVersion"], props["Connected"], props["Preset"]), (1, True, "both"))
        self.assertEqual(props["Outputs"], self.api.state()["Outputs"])
        one = self.call(listen.PROPERTIES, "Get", GLib.Variant("(ss)", (listen.IFACE, "ApiVersion")))
        self.assertEqual(one, (1,))
        self.assertEqual(self.used, 2)
        self.assertEqual(self.dev.ramps, [])

    def test_a_change_is_announced_once(self):
        self.call(listen.IFACE, "SetPreset", GLib.Variant("(s)", ("speakers",)))
        self.get_all()
        (iface, changed, invalidated), = self.signals
        self.assertEqual((iface, set(changed), invalidated), (listen.IFACE, {"Preset", "Outputs"}, []))
        self.assertAlmostEqual(changed["Outputs"]["speakers"]["volume"], -40, delta=0.05)

    def test_window_changes_and_unplugging_are_announced(self):
        self.m.set_dim("PH3", True)
        self.connected = False
        self.object.publish()
        self.get_all()
        self.assertTrue(self.signals[0][1]["Outputs"]["phones"]["dimmed"])
        self.assertEqual(self.signals[1][1], {"Connected": False, "Preset": "", "Outputs": {}})

    def test_errors_have_names(self):
        for args, error in ((("phones", -20.0, False), "VolumeUncertain"), (("phones", math.nan, True), "BadValue"),
                            (("tv", -20.0, True), "UnknownName")):
            with self.assertRaises(GLib.Error) as caught:
                self.call(listen.IFACE, "SetVolume", GLib.Variant("(sdb)", args))
            self.assertEqual(Gio.DBusError.get_remote_error(caught.exception),
                             "io.github.djshiye.Audius.Error." + error)
        self.assertEqual((self.dev.ramps, self.signals), ([], []))

    def test_properties_cant_be_set(self):
        with self.assertRaises(GLib.Error):
            self.call(listen.PROPERTIES, "Set",
                      GLib.Variant("(ssv)", (listen.IFACE, "Preset", GLib.Variant("s", "both"))))
        self.assertEqual(self.dev.ramps, [])


@unittest.skipIf(app is None, "needs GTK 4, libadwaita and WebKitGTK")
class WithoutTheWindow(unittest.TestCase):
    def setUp(self):
        self.a = a = app.App.__new__(app.App)
        self.left = []
        self.writing = False
        a.win = a._quit_id = None
        a.dev = SimpleNamespace(writing=lambda: self.writing)
        a.finish_and_quit = lambda: self.left.append(True)
        a._last_used = time.monotonic() - app.IDLE_TIME - 1

    def test_leaves_when_idle(self):
        self.a._leave_when_idle()
        self.assertEqual(self.left, [True])

    def test_stays_while_used_fading_or_open(self):
        self.writing = True
        self.a._leave_when_idle()
        self.writing = False
        self.a.win = object()
        self.a._leave_when_idle()
        self.a.win = None
        self.a._on_used()
        self.a._leave_when_idle()
        self.assertEqual(self.left, [])

    def test_background_window_forgets_what_it_set(self):
        calls = []
        w = SimpleNamespace(_away_id=7, _inactive_since=123.0,
                            app=SimpleNamespace(mixer=SimpleNamespace(forget_volumes=lambda **k: calls.append(k))))
        self.assertFalse(app.Window._on_away(w))
        self.assertEqual((calls, w._away_id), ([{"before": 123.0}], None))


del ListenCase      # only a base: nothing to run on its own

if __name__ == "__main__":
    unittest.main()
