import math
import tempfile
import unittest
from pathlib import Path

from audius import babyface as bf
from audius import mixer as mx
from audius.config import Config


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def make_mixer():
    tmp = tempfile.mkdtemp()
    cfg = Config(Path(tmp) / "config.json", autosave=False)
    dev = bf.DemoDevice()
    clock = Clock()
    m = mx.Mixer(dev, cfg, clock=clock, boot="boot-1")
    patches = []
    m.listener = patches.append
    toasts = []
    m.toast = toasts.append
    return m, dev, cfg, clock, patches, toasts


class Conversions(unittest.TestCase):
    def test_db_raw(self):
        self.assertEqual(bf.db_to_raw(0), 32768)
        self.assertEqual(bf.db_to_raw(None), 0)
        self.assertEqual(bf.db_to_raw(-math.inf), 0)
        self.assertEqual(bf.db_to_raw(12), bf.MAX_RAW)
        self.assertAlmostEqual(bf.raw_to_db(65536), 6.0206, places=3)
        self.assertEqual(bf.raw_to_db(0), -math.inf)
        for db in (-50, -12.5, -3, 0, 3, 6):
            # one raw step is ~0.08 dB at -50 dB and ~0.0003 dB near 0 dB
            self.assertAlmostEqual(bf.raw_to_db(bf.db_to_raw(db)), db, delta=0.05 if db < -40 else 0.005)

    def test_control_names_match_kernel(self):
        self.assertEqual(bf.send_ctl("in:AN1", "PH3"), "Mic-AN1-PH3 Playback Volume")
        self.assertEqual(bf.send_ctl("in:IN3", "AN1"), "Line-IN3-AN1 Playback Volume")
        self.assertEqual(bf.send_ctl("in:ADAT5", "AS2"), "Line-ADAT5-AS2 Playback Volume")
        self.assertEqual(bf.send_ctl("pb:AN2", "PH4"), "PCM-AN2-PH4 Playback Volume")
        self.assertEqual(bf.gain_ctl("IN4"), "Line-IN4 Gain")
        self.assertEqual(bf.sens_ctl("IN3"), "Line-IN3 Sens.")
        self.assertEqual(len(bf.EXPECTED_CTLS), 314)
        self.assertEqual(len(set(bf.EXPECTED_CTLS)), 314)

    def test_gain(self):
        self.assertEqual(bf.db_to_gain("AN1", 26.4), 26)
        self.assertEqual(bf.db_to_gain("AN1", 99), 65)
        self.assertEqual(bf.db_to_gain("IN3", 4.5), 9)
        self.assertEqual(bf.gain_to_db("IN3", 9), 4.5)
        self.assertEqual(bf.db_to_gain("IN3", 20), 18)

    def test_ramp(self):
        r = bf.Ramp(0, 32768, 0.0, 1.0)
        self.assertEqual(r.value_at(-1), bf.db_to_raw(-60))
        self.assertEqual(r.value_at(1.0), 32768)
        vals = [r.value_at(t / 10) for t in range(11)]
        self.assertEqual(vals, sorted(vals))
        down = bf.Ramp(32768, 0, 0.0, 0.5)
        self.assertEqual(down.value_at(0.5), 0)
        flat = bf.Ramp(0, 0, 0.0, 1.0)
        self.assertEqual(flat.value_at(0.5), 0)
        lin = bf.Ramp(10, 40, 0.0, 1.0, linear=True)
        self.assertEqual(lin.value_at(0.5), 25)
        self.assertEqual(bf.db_to_raw(math.nan), 0)
        self.assertEqual(bf.db_to_raw(math.inf), bf.MAX_RAW)

    def test_balance_roundtrip(self):
        for level in (1, 1000, 32768, 65536):
            for pan in (-1, -0.5, -0.1, 0, 0.3, 1):
                left, right = mx.unbalance(level, pan)
                self.assertEqual(max(left, right), level)
                self.assertAlmostEqual(mx.balance(left, right), pan, delta=2.0 / level + 1e-9)
        self.assertIsNone(mx.balance(0, 0))


class MixerModel(unittest.TestCase):
    def setUp(self):
        self.m, self.dev, self.cfg, self.clock, self.patches, self.toasts = make_mixer()

    def st(self, sid, out):
        return self.m.send_state(self.m.strip(sid), out)

    def test_initial_state_decodes_users_setup(self):
        comp = self.st("pb:AN1", "PH3")
        self.assertAlmostEqual(comp["db"], 6.02, places=2)
        self.assertEqual(comp["pan"], 0)
        mic = self.st("in:AN1", "PH3")
        self.assertAlmostEqual(mic["db"], 6.02, places=2)
        self.assertEqual(mic["pan"], 0)
        self.assertIsNone(self.st("in:AN1", "AN1")["db"])
        # Speakers sit at -90 dB, headphones are on the knob.
        self.assertEqual(self.m.listen_mode(), "headphones")

    def test_pan_and_memory(self):
        self.m.set_send("in:AN1", "PH3", db=0, pan=0.5)
        left = self.dev.values[bf.send_ctl("in:AN1", "PH3")]
        right = self.dev.values[bf.send_ctl("in:AN1", "PH4")]
        self.assertEqual(right, 32768)
        self.assertEqual(left, 16384)
        self.m.set_send("in:AN1", "PH3", db=None)
        self.assertEqual(self.dev.values[bf.send_ctl("in:AN1", "PH4")], 0)
        self.assertEqual(self.st("in:AN1", "PH3")["pan"], 0.5)
        self.m.set_send("in:AN1", "PH3", db=-6)
        self.assertAlmostEqual(self.st("in:AN1", "PH3")["pan"], 0.5, places=2)

    def test_pan_only(self):
        self.m.set_send("pb:AN1", "AN1", pan=-0.25, keep_db=True)
        st = self.st("pb:AN1", "AN1")
        self.assertAlmostEqual(st["db"], 6.02, places=2)
        self.assertAlmostEqual(st["pan"], -0.25, places=3)

    def test_mute(self):
        c = bf.send_ctl("in:AN1", "PH3")
        self.m.set_send_mute("in:AN1", "PH3", True)
        self.assertEqual(self.dev.values[c], 0)
        self.assertTrue(self.st("in:AN1", "PH3")["muted"])
        self.assertAlmostEqual(self.st("in:AN1", "PH3")["db"], 6.02, places=2)
        # moving a muted fader updates what comes back, like TotalMix
        self.m.set_send("in:AN1", "PH3", db=0)
        self.assertEqual(self.dev.values[c], 0)
        self.m.set_send_mute("in:AN1", "PH3", False)
        self.assertEqual(self.dev.values[c], 32768)

    def test_output_off_memory(self):
        c = bf.send_ctl("pb:AN1", "PH3")
        self.m.set_output_on("PH3", False)
        self.assertEqual(self.dev.values[c], 0)
        self.assertFalse(self.m.output_on("PH3"))
        self.assertAlmostEqual(self.st("pb:AN1", "PH3")["db"], 6.02, places=2)
        self.m.set_send("pb:AN1", "PH3", db=-10)          # adjusted while off
        self.assertEqual(self.dev.values[c], 0)
        self.m.set_output_on("PH3", True)
        self.assertEqual(self.dev.values[c], bf.even(bf.db_to_raw(-10)))

    def test_dim(self):
        comp, mic = bf.send_ctl("pb:AN1", "PH3"), bf.send_ctl("in:AN1", "PH4")
        speakers = bf.send_ctl("pb:AN1", "AN1")
        self.m.set_dim_all(True)
        self.assertTrue(self.m.dimmed("PH3") and self.m.dimmed("AN1"))
        self.assertEqual(self.dev.values[comp], bf.even(round(bf.MAX_RAW * 0.1)))   # -20 dB
        self.assertEqual(self.dev.values[comp] % 2, 0)
        self.assertEqual(self.dev.values[speakers], self.dev.values[comp])
        self.assertAlmostEqual(self.st("pb:AN1", "PH3")["db"], 6.02, places=2)       # faders don't move
        # adjusting while dimmed stores the real level and writes it dimmed
        self.m.set_send("pb:AN1", "PH3", db=0)
        self.assertEqual(self.dev.values[comp], bf.even(round(32768 * 0.1)))
        self.assertAlmostEqual(self.st("pb:AN1", "PH3")["db"], 0.0, places=2)
        # DIM is not an undo step, and undo keeps DIM on
        self.m.undo()
        self.assertTrue(self.m.dimmed("PH3"))
        self.assertAlmostEqual(self.st("pb:AN1", "PH3")["db"], 6.02, places=2)
        self.assertEqual(self.dev.values[comp], bf.even(round(bf.MAX_RAW * 0.1)))
        self.assertFalse(self.m.undo_view()["can_undo"])
        # a deeper dim moves the hardware, not the faders
        self.m.set_pref("dim_db", -40)
        self.assertEqual(self.dev.values[mic], bf.even(round(bf.MAX_RAW * 0.01)))
        self.m.set_dim_all(False)
        self.assertEqual(self.dev.values[comp], bf.MAX_RAW)
        self.assertEqual(self.dev.values[mic], bf.MAX_RAW)
        self.assertEqual(self.cfg["dim"], {})

    def test_dim_with_mute_off_and_scenes(self):
        comp = bf.send_ctl("pb:AN1", "PH3")
        mic = bf.send_ctl("in:AN1", "PH3")
        sid = self.m.save_scene("full")
        self.m.set_dim("PH3", True)
        self.m.set_send_mute("in:AN1", "PH3", True)
        self.assertEqual(self.dev.values[mic], 0)
        self.m.set_send_mute("in:AN1", "PH3", False)
        self.assertEqual(self.dev.values[mic], bf.even(round(bf.MAX_RAW * 0.1)))
        # a scene saved while dimmed holds the real levels
        self.assertEqual(self.m._mix_state()["sends"][comp], bf.MAX_RAW)
        self.m.set_send("pb:AN1", "PH3", db=None)
        self.m.recall_scene(sid)
        self.assertTrue(self.m.dimmed("PH3"))
        self.assertEqual(self.dev.values[comp], bf.even(round(bf.MAX_RAW * 0.1)))
        # switching off ends DIM; switching on comes back at full level
        self.m.set_output_on("PH3", False)
        self.assertFalse(self.m.dimmed("PH3"))
        self.assertEqual(self.dev.values[comp], 0)
        self.m.set_dim("PH3", True)                       # nothing to dim while off
        self.assertFalse(self.m.dimmed("PH3"))
        self.m.set_output_on("PH3", True)
        self.assertEqual(self.dev.values[comp], bf.MAX_RAW)

    def test_dim_covers_outputs_switched_back_on(self):
        speakers = bf.send_ctl("pb:AN1", "AN1")
        self.m.set_listen("both")
        self.m.set_dim_all(True)
        self.m.set_listen("headphones")
        self.assertEqual(self.dev.values[speakers], 0)
        self.m.set_listen("both")
        self.assertTrue(self.m.dimmed("AN1"))
        self.assertEqual(self.dev.values[speakers], bf.even(round(bf.MAX_RAW * 0.1)))
        self.m.undo()                                      # speakers off again
        self.assertEqual(self.dev.values[speakers], 0)
        self.m.redo()                                      # and back on, still dimmed
        self.assertTrue(self.m.dimmed("AN1"))
        self.assertEqual(self.dev.values[speakers], bf.even(round(bf.MAX_RAW * 0.1)))
        self.m.set_dim_all(False)
        self.assertEqual(self.dev.values[speakers], bf.MAX_RAW)

    def test_dim_external_change(self):
        comp = bf.send_ctl("pb:AN1", "PH3")
        self.m.set_dim("PH3", True)
        self.dev.values[comp] = 1000                     # alsamixer, while dimmed
        self.m.on_device_change({comp: 1000})
        self.assertEqual(self.cfg["dim"]["PH3"][comp], 10000)
        self.m.set_dim("PH3", False)
        self.assertEqual(self.dev.values[comp], 10000)

    def test_listen_on_speakers_starts_quiet(self):
        self.m.set_listen("speakers")
        self.assertFalse(self.m.output_on("PH3"))
        self.assertTrue(self.m.output_on("AN1"))
        self.assertAlmostEqual(self.m.volume_db("AN1"), -40, places=1)
        self.assertEqual(self.m.listen_mode(), "speakers")
        self.assertTrue(any("Speakers start" in t for t in self.toasts))
        # the speaker volume went through a fade from the floor
        name, start, end, dur = self.dev.ramps[-1]
        self.assertEqual(start, bf.db_to_raw(mx.TAKEOVER_FLOOR_DB))
        self.m.set_listen("both")
        self.assertEqual(self.m.listen_mode(), "both")
        self.m.undo()
        self.assertEqual(self.m.listen_mode(), "speakers")

    def test_volume_takeover_and_limit(self):
        self.m.set_volume("PH3", -20)
        name, start, end, dur = self.dev.ramps[-1]
        self.assertEqual(dur, mx.TAKEOVER_FADE)
        self.assertEqual(start, bf.db_to_raw(mx.TAKEOVER_FLOOR_DB))
        self.clock.t += 1.0                          # after the fade, within the window
        self.m.set_volume("PH3", -18)
        self.assertLess(self.dev.ramps[-1][3], 0.1)
        self.clock.t += mx.TAKEOVER_WINDOW + 1       # knob may have moved
        self.m.set_volume("PH3", -17)
        self.assertEqual(self.dev.ramps[-1][3], mx.TAKEOVER_FADE)
        self.m.set_volume("PH3", 6)                  # ceiling defaults to 0 dB
        self.assertAlmostEqual(self.m.volume_db("PH3"), 0.0, places=2)

    def test_drag_during_fade_keeps_fading(self):
        self.m.set_volume("PH3", -20)
        self.clock.t += 0.2
        self.m.set_volume("PH3", -15)
        self.assertAlmostEqual(self.dev.ramps[-1][3], mx.TAKEOVER_FADE - 0.2, places=6)

    def test_undo_gesture_merges(self):
        before = self.dev.values[bf.send_ctl("in:AN1", "PH3")]
        for db in (0, -3, -6, -9):
            self.m.set_send("in:AN1", "PH3", db=db, gesture="g1")
        self.m.end_gesture()
        self.assertTrue(self.m.undo_view()["can_undo"])
        self.m.undo()
        self.assertEqual(self.dev.values[bf.send_ctl("in:AN1", "PH3")], before)
        self.assertFalse(self.m.undo_view()["can_undo"])
        self.m.redo()
        self.assertEqual(self.dev.values[bf.send_ctl("in:AN1", "PH3")], bf.even(bf.db_to_raw(-9)))

    def test_scenes(self):
        sid = self.m.save_scene("Listening")
        self.m.set_send("in:AN1", "PH3", db=None)
        self.m.set_output_on("AN1", False)
        self.m.recall_scene(sid)
        self.assertAlmostEqual(self.st("in:AN1", "PH3")["db"], 6.02, places=2)
        self.assertTrue(self.m.output_on("AN1"))
        self.m.undo()
        self.assertIsNone(self.st("in:AN1", "PH3")["db"])
        self.m.rename_scene(sid, "Evening")
        self.assertEqual(self.m.view()["scenes"][0]["name"], "Evening")
        self.m.delete_scene(sid)
        self.assertEqual(self.m.view()["scenes"], [])

    def test_link_mono_pair(self):
        self.m.set_send("in:AN2", "PH3", db=-6)
        self.m.set_link("in:AN1", True)
        st = self.st("in:AN1", "PH3")
        self.assertAlmostEqual(st["db"], 6.02, places=2)
        self.assertEqual(self.dev.values[bf.send_ctl("in:AN1", "PH4")], 0)   # cross term cleared
        self.assertEqual(self.dev.values[bf.send_ctl("in:AN2", "PH4")], bf.MAX_RAW)
        self.m.set_link("in:AN1", False)
        self.assertAlmostEqual(self.st("in:AN1", "PH3")["pan"], -1.0)
        self.assertAlmostEqual(self.st("in:AN2", "PH3")["pan"], 1.0)

    def test_external_change_switches_output_back_on(self):
        self.m.set_output_on("PH3", False)
        c = bf.send_ctl("pb:AN1", "PH3")
        self.dev.values[c] = 1000
        self.m.on_device_change({c: 1000})
        self.assertTrue(self.m.output_on("PH3"))
        self.assertIn("raw", self.patches[-1])

    def test_external_change_refreshes_rest_of_off_memory(self):
        # The output's other sends leave "off" memory and read as the (silent) device values;
        # the view must not keep showing their remembered levels.
        self.m.set_send("in:AN1", "AN1", db=-6)
        self.m.set_send("pb:AN1", "AN1", db=0)
        self.m.set_output_on("AN1", False)
        c = bf.send_ctl("pb:AN1", "AN1")
        self.dev.values[c] = 32768
        self.patches.clear()
        self.m.on_device_change({c: 32768})
        self.assertIsNone(self.patches[-1]["sends"]["in:AN1"]["AN1"]["db"])
        self.assertEqual(self.patches[-1]["raw"][bf.send_ctl("in:AN1", "AN1")], 0)

    def test_undo_refreshes_off_memory_raw(self):
        # Undo/recall replace the "off" memory wholesale: raw (Routing) must follow even though
        # no device value moves.
        c = bf.send_ctl("in:AN2", "AN1")
        self.m.set_output_on("AN1", False)
        self.m.end_gesture()
        self.m.set_send("in:AN2", "AN1", db=-30)
        self.m.end_gesture()
        self.assertGreater(self.m.view()["raw"][c], 0)
        self.m.undo()
        self.assertEqual(self.dev.values[c], 0)
        self.assertEqual(self.patches[-1]["raw"][c], 0)

    def test_big_gain_jump_walks(self):
        self.m.set_gain("AN1", 60)
        name, start, end, dur = self.dev.ramps[-1]
        self.assertEqual((name, end), ("Mic-AN1 Gain", 60))
        self.assertAlmostEqual(dur, 34 * mx.GAIN_STEP_TIME)
        self.m.set_gain("AN1", 61)
        self.assertEqual(self.dev.values["Mic-AN1 Gain"], 61)

    def test_view_is_json_safe(self):
        import json
        v = self.m.view()
        json.dumps(v)
        self.assertEqual(len(v["raw"]), 288)
        self.assertEqual(v["listen"], "headphones")
        names = [s["name"] for s in v["strips"] if s["visible"]]
        self.assertEqual(names[:4], ["Mic 1", "Mic 2", "Instrument 3", "Instrument 4"])
        self.assertIn("Computer", names)

    def test_resend_skips_phantom_and_volumes(self):
        n = self.m.resend_all()
        self.assertNotIn("Mic-AN1 48V", self.dev.resent)
        self.assertNotIn("Main-Out PH3", self.dev.resent)
        self.assertEqual(n, len(self.dev.resent))
        self.m.resend_all(include_volumes=True)
        self.assertIn("Main-Out PH3", self.dev.resent)


class KernelBugWorkaround(unittest.TestCase):
    """The driver packs `index | value << 9` with a 10-bit index (see babyface.py)."""

    def setUp(self):
        self.m, self.dev, self.cfg, self.clock, self.patches, self.toasts = make_mixer()

    def test_reads_are_normalized(self):
        self.assertEqual(bf.normalize("Main-Out PH3", 1), (0, False))            # never written
        self.assertEqual(bf.normalize("Main-Out AN1", 20001), (20000, False))
        self.assertEqual(bf.normalize("Mic-AN1-PH3 Playback Volume", 65536), (65536, False))
        self.assertEqual(bf.normalize("Mic-AN1-PH3 Playback Volume", 1), (0, True))   # poisoned
        self.assertEqual(bf.normalize("Mic-AN1 Gain", 27), (27, False))           # other controls untouched

    def test_only_even_values_reach_volume_controls(self):
        for db in (-59.3, -33.1, -6.7, -0.1, 0.0, 3.3, 6.0):
            self.m.set_send("in:AN1", "PH3", db=db, pan=0.37)
            self.m.set_volume("PH3", db)
        self.m.set_listen("speakers")
        self.m.set_listen("both")
        for name in bf.EVEN_ONLY:
            self.assertEqual(self.dev.values[name] % 2, 0, name)
        for name, start, end, dur in self.dev.ramps:
            if name in bf.EVEN_ONLY:
                self.assertEqual(end % 2, 0, name)

    def test_unknown_volumes(self):
        outs = {o["id"]: o for o in self.m.view()["outputs"]}
        self.assertIsNone(outs["PH3"]["volume_db"])
        self.assertFalse(outs["AN1"]["volume_known"])
        self.assertEqual(self.m.listen_mode(), "headphones")   # headphones live on the knob
        self.m.set_volume("PH3", -20)
        self.assertTrue(self.m.volume_known("PH3"))
        self.assertAlmostEqual(self.m.volume_db("PH3"), -20, places=1)
        # someone (alsactl, alsamixer) changed it behind our back -> unknown again
        for ch in ("Main-Out PH3", "Main-Out PH4"):
            self.dev.values[ch] = 2000
        self.assertFalse(self.m.volume_known("PH3"))

    def test_knob_volume_is_only_trusted_while_fresh(self):
        # The knob may move the headphones without the driver hearing about it, so once the
        # takeover window passes Audius must not offer its stale value as "where it is".
        self.m.set_volume("PH3", -13.4)
        self.assertTrue(self.m.volume_known("PH3"))
        self.clock.t += mx.TAKEOVER_WINDOW + 1
        self.m.expire()
        self.assertFalse(self.m.volume_known("PH3"))
        self.assertIsNone(self.m.volume_db("PH3"))
        ph = {o["id"]: o for o in self.m.view()["outputs"]}["PH3"]
        self.assertFalse(ph["volume_known"])
        self.assertTrue(ph["knob"])
        self.assertTrue(self.m.audible("PH3"))          # still counts as listening on headphones
        # an output the knob doesn't drive keeps its value
        self.m.set_volume("AN1", -30)
        self.clock.t += mx.TAKEOVER_WINDOW + 1
        self.m.expire()
        self.assertAlmostEqual(self.m.volume_db("AN1"), -30, places=1)

    def test_restart_within_the_knob_window_is_not_trusted(self):
        # Same boot, Audius reopened: nothing it wrote is fresh in the new run.
        self.m.set_volume("PH3", -12.2)
        m2 = mx.Mixer(self.dev, self.cfg, clock=self.clock, boot="boot-1")
        self.assertTrue(m2.volume_written("PH3"))
        self.assertFalse(m2.volume_known("PH3"))
        m2.set_volume("PH3", -12.0)                    # a deliberate change still fades in
        self.assertEqual(self.dev.ramps[-1][3], mx.TAKEOVER_FADE)

    def test_a_level_restored_at_boot_is_unknown(self):
        # Dino's case: -12.2 dB set yesterday, saved at shutdown as 8045, restored at boot. The
        # driver and the config agree, but it's a new boot, so neither is evidence of the device.
        self.m.set_volume("PH3", -12.2)
        self.m.set_volume("AN1", -30)
        self.assertEqual(self.dev.values["Main-Out PH3"], bf.even(bf.db_to_raw(-12.2)))
        m2 = mx.Mixer(self.dev, self.cfg, clock=self.clock, boot="boot-2")
        for out in ("PH3", "AN1"):                     # the knob can drive the speakers too
            self.assertFalse(m2.volume_written(out), out)
            self.assertFalse(m2.volume_known(out), out)
            self.assertIsNone(m2.volume_db(out), out)
        self.assertEqual(m2.listen_mode(), "headphones")
        m2.set_volume("AN1", -24)                      # writing in this boot starts afresh
        self.assertEqual(self.cfg["volumes_boot"], "boot-2")
        self.assertNotIn("PH3", self.cfg["volumes"])
        self.assertAlmostEqual(m2.volume_db("AN1"), -24, places=1)

    def test_balance_survives_the_window(self):
        self.m.set_volume("PH3", -20)
        self.dev.values["Main-Out PH4"] = bf.even(self.dev.values["Main-Out PH4"] // 2)
        self.cfg["volumes"]["PH3"] = -20
        self.clock.t += mx.TAKEOVER_WINDOW + 1
        self.m.set_volume("PH3", -20)
        left, right = self.m.volume_raw("PH3")
        self.assertGreater(left, right)

    def test_poisoned_crosspoints_are_never_written(self):
        c = bf.send_ctl("in:AN1", "PH3")
        self.dev.poisoned.add(c)
        before = self.dev.values[c]
        self.m.set_crosspoint(c, -20)
        self.m.set_send("in:AN1", "PH3", db=-12)
        self.m.set_output_on("PH3", False)
        self.m.set_output_on("PH3", True)
        self.assertEqual(self.dev.values[c], before)
        self.assertIn(c, self.m.view()["locked"])


class ListeningPresets(unittest.TestCase):
    def setUp(self):
        self.m, self.dev, self.cfg, self.clock, self.patches, self.toasts = make_mixer()
        self.sp = [bf.send_ctl("in:AN1", "AN1"), bf.send_ctl("in:AN1", "AN2")]
        self.ph = [bf.send_ctl("in:AN1", "PH3"), bf.send_ctl("in:AN1", "PH4")]

    def mic(self, ctls):
        return [self.dev.values[c] for c in ctls]

    def test_phones_mic(self):
        self.m.set_preset("speakers")
        self.m.set_preset("phones_mic")
        self.assertTrue(self.m.output_on("PH3"))
        self.assertFalse(self.m.output_on("AN1"))
        self.assertEqual(self.mic(self.ph), [bf.MAX_RAW] * 2)
        self.assertEqual(self.m.preset(), "phones_mic")

    def test_phones_mic_restores_silent_mic(self):
        self.m.set_send("in:AN1", "PH3", db=None)
        self.m.set_preset("phones_mic")
        self.assertEqual(self.mic(self.ph), [bf.even(bf.db_to_raw(mx.MIC_PHONES_DB))] * 2)
        self.cfg["mic_levels"]["PH3"] = -9.0
        self.m.set_send("in:AN1", "PH3", db=None)
        self.m.set_preset("phones_mic")
        self.assertEqual(self.mic(self.ph), [bf.even(bf.db_to_raw(-9))] * 2)
        # a mic that is muted comes back at the level it had
        self.m.set_send("in:AN1", "PH3", db=-12)
        self.m.set_send_mute("in:AN1", "PH3", True)
        self.assertIsNone(self.m.preset())
        self.m.set_preset("phones_mic")
        self.assertEqual(self.mic(self.ph), [bf.even(bf.db_to_raw(-12))] * 2)
        self.assertNotIn("in:AN1>PH3", self.cfg["send_mute"])

    def test_phones_mic_off_memory_is_kept(self):
        self.m.set_send("in:AN1", "AN1", db=-10)
        self.m.set_preset("phones_mic")
        self.assertFalse(self.m.output_on("AN1"))
        self.assertEqual(self.mic(self.sp), [0, 0])
        self.assertEqual(self.cfg["output_off"]["AN1"][self.sp[0]], bf.even(bf.db_to_raw(-10)))
        self.assertEqual(self.cfg["mic_levels"]["AN1"], -10.0)

    def test_speakers(self):
        self.m.set_send("in:AN1", "AN1", db=-6)
        self.m.set_preset("speakers")
        self.assertFalse(self.m.output_on("PH3"))
        self.assertTrue(self.m.output_on("AN1"))
        self.assertEqual(self.mic(self.sp), [0, 0])
        self.assertEqual(self.cfg["mic_levels"]["AN1"], -6.0)
        self.assertEqual(self.m.preset(), "speakers")
        # safety kept: the speakers start quiet
        self.assertAlmostEqual(self.m.volume_db("AN1"), -40, places=1)
        self.assertTrue(any("Speakers start" in t for t in self.toasts))
        # headphones' sends went to memory, untouched
        self.assertEqual(self.cfg["output_off"]["PH3"][self.ph[0]], bf.MAX_RAW)

    def test_speakers_mic_fades_in_to_default(self):
        self.m.set_preset("speakers_mic")
        self.assertFalse(self.m.output_on("PH3"))
        self.assertTrue(self.m.output_on("AN1"))
        want = bf.even(bf.db_to_raw(mx.MIC_SPEAKERS_DB))
        self.assertEqual(self.mic(self.sp), [want] * 2)
        fades = [r for r in self.dev.ramps if r[0] in self.sp]
        self.assertEqual(fades[-2:], [(c, 0, want, mx.MIC_FADE) for c in self.sp])
        self.assertEqual(self.m.preset(), "speakers_mic")
        self.assertEqual(self.m.view()["preset"], "speakers_mic")

    def test_level_is_remembered_from_speakers(self):
        self.m.set_preset("speakers_mic")
        self.m.set_send("in:AN1", "AN1", db=-12)
        self.m.set_preset("speakers")
        self.assertEqual(self.mic(self.sp), [0, 0])
        self.m.set_preset("speakers_mic")
        want = bf.even(bf.db_to_raw(-12))
        self.assertEqual(self.mic(self.sp), [want] * 2)
        self.assertEqual([r for r in self.dev.ramps if r[0] in self.sp][-2:],
                         [(c, 0, want, mx.MIC_FADE) for c in self.sp])

    def test_level_is_remembered_from_phones_mic(self):
        self.m.set_preset("speakers_mic")
        self.m.set_send("in:AN1", "AN1", db=-8)
        self.m.set_preset("phones_mic")
        self.assertEqual(self.mic(self.sp), [0, 0])      # off, in memory
        self.m.set_preset("speakers_mic")
        self.assertEqual(self.mic(self.sp), [bf.even(bf.db_to_raw(-8))] * 2)
        # the memory is not restored with the output (that would skip the slow fade)
        self.assertNotIn("AN1", self.cfg["output_off"])

    def test_audible_mic_is_kept_without_dip(self):
        self.m.set_preset("speakers_mic")
        self.m.set_send("in:AN1", "AN1", db=-3)
        n = len(self.dev.ramps)
        self.m.set_preset("speakers_mic")
        self.assertEqual(self.mic(self.sp), [bf.even(bf.db_to_raw(-3))] * 2)
        self.assertFalse([r for r in self.dev.ramps[n:] if r[0] in self.sp])

    def test_both_leaves_sends_alone(self):
        self.m.set_preset("speakers")
        before = {c: self.m._logical_ctl(c) for c in bf.SEND_CTLS}
        self.m.set_preset("both")
        self.assertTrue(self.m.output_on("PH3") and self.m.output_on("AN1"))
        self.assertEqual(self.m.preset(), "both")
        self.assertEqual(self.mic(self.sp), [0, 0])
        self.assertEqual({c: self.dev.values[c] for c in before}, before)

    def test_each_preset_is_one_undo_step(self):
        for name, label in mx.PRESETS.items():
            self.m.set_preset("speakers" if name == "phones_mic" else "phones_mic")
            n = len(self.m._undo)
            before = (self.m.preset(), dict(self.dev.values))
            self.m.set_preset(name)
            self.m._commit()
            self.assertEqual(len(self.m._undo), n + 1, name)
            self.assertEqual(self.m.undo_view()["undo_label"], label)
            self.m.undo()
            self.assertEqual(self.m.preset(), before[0], name)
            for c in self.sp + self.ph:
                self.assertEqual(self.dev.values[c], before[1][c], (name, c))

    def test_reclicking_reapplies_after_drift(self):
        self.m.set_preset("speakers_mic")
        want = self.mic(self.sp)
        self.dev.values[self.sp[0]] = self.dev.values[self.sp[1]] = 0       # zeroed behind our back
        self.assertEqual(self.m.preset(), "speakers")
        self.m.set_preset("speakers_mic")
        self.assertEqual(self.mic(self.sp), want)
        self.assertEqual(self.m.preset(), "speakers_mic")
        # and: a speaker send raised externally is silenced again by Speakers
        self.m.set_preset("speakers")
        self.dev.values[self.sp[0]] = bf.MAX_RAW
        self.m.set_preset("speakers")
        self.assertEqual(self.mic(self.sp), [0, 0])
        # an output switched on elsewhere while the preset said otherwise
        self.m.set_output_on("PH3", True)
        self.assertEqual(self.m.preset(), "both")
        self.m.set_preset("speakers")
        self.assertFalse(self.m.output_on("PH3"))

    def test_preset_field_is_derived(self):
        self.assertEqual(self.m.view()["preset"], "both")             # the demo card has both outputs on
        self.m.set_preset("phones_mic")
        self.assertEqual(self.m.view()["preset"], "phones_mic")
        self.m.set_send("in:AN1", "PH3", db=None)
        self.assertIsNone(self.m.view()["preset"])
        self.assertIsNone(self.patches[-1]["preset"])
        self.m.set_preset("speakers_mic")
        self.assertEqual(self.patches[-1]["preset"], "speakers_mic")
        self.m.set_send_mute("in:AN1", "AN1", True)
        self.assertEqual(self.patches[-1]["preset"], "speakers")
        self.m.set_preset("both")
        self.assertEqual(self.patches[-1]["preset"], "both")
        self.m.set_output_on("PH3", False)
        self.m.set_output_on("AN1", False)
        self.assertIsNone(self.m.view()["preset"])

    def test_later_action_supersedes_the_fade(self):
        w = bf.Writer(lambda: None, {}, {self.sp[0]: 0}, lambda: None)
        w.ramp(self.sp[0], 8000, mx.MIC_FADE, start=0)
        w.ramp(self.sp[0], 0, mx.SWITCH_FADE)                         # preset 3 bailing out
        self.assertEqual(len(w._ramps), 1)
        self.assertEqual(w._ramps[self.sp[0]].end, 0)
        w.set(self.sp[0], 4000)                                       # or a slider move
        self.assertEqual((w._ramps, w._pending), ({}, {self.sp[0]: 4000}))

    def test_unknown_preset(self):
        with self.assertRaises(KeyError):
            self.m.set_preset("nope")

    def test_speakers_mic_remembers_level_when_off_or_muted(self):
        self.m.set_send("in:AN1", "AN1", db=-12)
        self.m.set_output_on("AN1", False)
        self.m.set_preset("speakers_mic")
        self.assertEqual(self.mic(self.sp), [bf.even(bf.db_to_raw(-12))] * 2)
        # muted mic level is also remembered rather than lost
        self.m.set_send("in:AN1", "AN1", db=-9)
        self.m.set_send_mute("in:AN1", "AN1", True)
        self.m.set_preset("speakers_mic")
        self.assertEqual(self.mic(self.sp), [bf.even(bf.db_to_raw(-9))] * 2)

    def test_preset_handles_stereo_linked_mic(self):
        self.m.set_link("in:AN1", True)
        self.m.set_preset("phones_mic")
        self.m.set_send("in:AN1", "PH3", db=-6, pan=1.0)     # hard right: Mic-AN1-PH3 is 0, Mic-AN2-PH4 is audible
        self.assertEqual(self.m.preset(), "phones_mic")


class AuditRegressions(unittest.TestCase):
    def setUp(self):
        self.m, self.dev, self.cfg, self.clock, self.patches, self.toasts = make_mixer()

    def test_dim_survives_switching_between_single_outputs(self):
        speakers = bf.send_ctl("pb:AN1", "AN1")
        phones = bf.send_ctl("pb:AN1", "PH3")
        self.m.set_preset("phones_mic")
        self.m.set_dim_all(True)
        self.assertTrue(self.m.dimmed("PH3"))
        # switching from dimmed headphones to speakers must keep DIM active
        self.m.set_preset("speakers")
        self.assertFalse(self.m.dimmed("PH3"))
        self.assertTrue(self.m.dimmed("AN1"))
        self.assertEqual(self.dev.values[speakers], bf.even(round(bf.MAX_RAW * 0.1)))
        # undoing back to headphones must also keep headphones dimmed
        self.m.undo()
        self.assertTrue(self.m.dimmed("PH3"))
        self.assertFalse(self.m.dimmed("AN1"))
        self.assertEqual(self.dev.values[phones], bf.even(round(bf.MAX_RAW * 0.1)))

    def test_discrete_actions_commit_undo_immediately(self):
        self.m.set_send_mute("in:AN1", "PH3", True)
        self.assertTrue(self.m.undo_view()["can_undo"])
        self.assertEqual(self.patches[-1]["undo"]["can_undo"], True)
        self.assertEqual(self.patches[-1]["undo"]["undo_label"], "Mute Mic 1")
        self.m.undo()
        self.assertTrue(self.m.undo_view()["can_redo"])
        # a new discrete action immediately clears redo
        self.m.set_switch(bf.pad_ctl("AN1"), True, label="PAD")
        self.assertTrue(self.m.undo_view()["can_undo"])
        self.assertFalse(self.m.undo_view()["can_redo"])
        self.assertEqual(self.patches[-1]["undo"]["undo_label"], "PAD")
        # standalone set_listen also commits immediately
        self.m.set_listen("speakers")
        self.assertEqual(self.patches[-1]["undo"]["undo_label"], "Listen on")

    def test_volume_to_silence_stays_known_during_session(self):
        self.m.set_volume("PH3", None)
        self.assertTrue(self.m.volume_written("PH3"))
        self.assertTrue(self.m.volume_known("PH3"))
        self.assertIsNone(self.m.volume_db("PH3"))
        self.assertFalse(self.m.audible("PH3"))
        # after a restart, raw 0 is treated as unknown again
        m2 = mx.Mixer(self.dev, self.cfg, clock=self.clock, boot="boot-1")
        self.assertFalse(m2.volume_written("PH3"))
        self.assertFalse(m2.volume_known("PH3"))

    def test_external_volume_change_invalidates_confirmation(self):
        self.m.set_volume("PH3", -20)
        self.assertTrue(self.m.volume_fresh("PH3"))
        self.dev.values["Main-Out PH3"] = 4000
        self.m.on_device_change({"Main-Out PH3": 4000})
        self.assertFalse(self.m.volume_fresh("PH3"))
        self.assertFalse(self.m.volume_known("PH3"))

    def test_pref_validation_and_writer_sequence_busy(self):
        self.m.set_pref("speaker_start_db", 12)
        self.assertEqual(self.cfg["prefs"]["speaker_start_db"], 0.0)
        with self.assertRaises(ValueError):
            self.m.set_pref("dim_db", float("nan"))
        w = bf.Writer(lambda: None, {}, {}, lambda: None)
        w.sequence([("Main-Out PH3", 2)])
        self.assertTrue(w.busy("Main-Out PH3"))


if __name__ == "__main__":
    unittest.main()
