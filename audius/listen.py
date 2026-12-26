"""The "Listen on" control for other programs on this desktop: io.github.djshiye.Audius.Listen1.

SoundMix's popup uses it to pick a listening preset and set the headphone and speaker volumes.
Every sound decision stays here and in mixer.py: a caller says what the user picked, Audius
decides how to get there safely, or refuses. docs/LISTEN1.md is the contract.

`Listen` holds the rules and needs no bus; `ListenObject` puts it on one.
"""
import logging
import math

from gi.repository import Gio, GLib

from . import babyface as bf
from .mixer import PRESETS

log = logging.getLogger(__name__)

IFACE = "io.github.djshiye.Audius.Listen1"
OBJECT_PATH = "/io/github/djshiye/Audius"
ERROR_PREFIX = "io.github.djshiye.Audius.Error."
PROPERTIES = "org.freedesktop.DBus.Properties"
API_VERSION = 1
OUTPUTS = {"phones": "PH3", "speakers": "AN1"}
SILENCE_DB = -120.0     # how a volume that is known to be silent is reported: finite, unlike -inf

XML = f"""
<node>
  <interface name="{IFACE}">
    <property name="ApiVersion" type="u" access="read">
      <annotation name="org.freedesktop.DBus.Property.EmitsChangedSignal" value="const"/>
    </property>
    <property name="Connected" type="b" access="read"/>
    <property name="Preset" type="s" access="read"/>
    <property name="Outputs" type="a{{sa{{sv}}}}" access="read"/>
    <method name="SetPreset">
      <arg name="name" type="s" direction="in"/>
    </method>
    <method name="SetVolume">
      <arg name="output" type="s" direction="in"/>
      <arg name="db" type="d" direction="in"/>
      <arg name="fade_from_quiet" type="b" direction="in"/>
    </method>
  </interface>
</node>
"""


class Refused(Exception):
    """A call that was turned down before anything was written."""

    def __init__(self, error, message):
        super().__init__(message)
        self.error = ERROR_PREFIX + error


class Listen:
    def __init__(self, get_mixer):
        self._get_mixer = get_mixer     # the Mixer, or None while no Babyface is connected

    # ---- state
    def state(self):
        """{property: plain value} of everything that can change."""
        m = self._get_mixer()
        if m is None:
            return {"Connected": False, "Preset": "", "Outputs": {}}
        return {"Connected": True, "Preset": m.preset() or "",
                "Outputs": {name: self._output(m, out) for name, out in OUTPUTS.items()}}

    @staticmethod
    def _output(m, out):
        certain = m.volume_known(out)
        item = {"on": m.output_on(out), "certain": certain, "limit": m.limit(out), "dimmed": m.dimmed(out)}
        if certain:
            db = m.volume_db(out)
            item["volume"] = SILENCE_DB if db is None else db
        last = m.last_volume(out)
        if last is not None:
            item["last"] = last
        return item

    # ---- calls
    def _mixer(self):
        m = self._get_mixer()
        if m is None:
            raise Refused("NotConnected", "No Babyface is connected.")
        return m

    def set_preset(self, name):
        m = self._mixer()
        if name not in PRESETS:
            raise Refused("UnknownName", f"There is no preset called “{name}”.")
        m.set_preset(name)

    def set_volume(self, output, db, fade_from_quiet):
        m = self._mixer()
        out = OUTPUTS.get(output)
        if out is None:
            raise Refused("UnknownName", f"There is no output called “{output}”.")
        if not math.isfinite(db):
            raise Refused("BadValue", "The volume must be a finite number of dB.")
        if not m.output_on(out):
            raise Refused("OutputOff", "This output is switched off.")
        if not m.volume_known(out):
            if not fade_from_quiet:
                raise Refused("VolumeUncertain", "Audius can't tell where this volume is now. "
                                                 "Only a level picked on purpose can set it.")
            if out == "AN1" and not m.volume_set_this_boot(out):
                # Nobody has heard the speakers at a level from Audius yet: start them quiet.
                db = min(db, float(m.prefs.get("speaker_start_db", -40.0)))
        # A volume Audius has only just set is where it says: moving on from there needs no fade,
        # and one would make the sound dip at the end of every drag.
        m.set_volume(out, db if bf.even(bf.db_to_raw(db)) else None,
                     force_fade=fade_from_quiet and not m.volume_fresh(out))


def _variants(state):
    """{property: GLib.Variant} for plain values as Listen.state() returns them."""
    kinds = {"Connected": "b", "Preset": "s"}
    out = {k: GLib.Variant(kinds[k], v) for k, v in state.items() if k in kinds}
    if "Outputs" in state:
        out["Outputs"] = GLib.Variant("a{sa{sv}}", {
            name: {k: GLib.Variant("b" if isinstance(v, bool) else "d", v) for k, v in item.items()}
            for name, item in state["Outputs"].items()})
    return out


class ListenObject:
    """Listen on a bus connection."""

    def __init__(self, listen, on_used=lambda: None):
        self.listen = listen
        self.on_used = on_used          # called for every request, so an idle Audius knows it is needed
        self._connection = None
        self._id = 0
        self._published = None

    def export(self, connection):
        info = Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0]
        # Without property handlers, GDBus sends property reads to the method handler as well.
        self._id = connection.register_object(OBJECT_PATH, info, self._on_call, None, None)
        self._connection = connection
        self._published = self.listen.state()

    def unexport(self):
        if self._id:
            self._connection.unregister_object(self._id)
        self._connection, self._id = None, 0

    def publish(self):
        """Announce what changed since the last announcement, in one signal."""
        if not self._id:
            return
        state = self.listen.state()
        changed = {k: v for k, v in state.items() if v != self._published[k]}
        if not changed:
            return
        self._published = state
        try:
            self._connection.emit_signal(None, OBJECT_PATH, PROPERTIES, "PropertiesChanged",
                                         GLib.Variant("(sa{sv}as)", (IFACE, _variants(changed), [])))
        except GLib.Error as e:         # the session bus is going away
            log.info("could not announce a change: %s", e.message)

    def _properties(self):
        return {"ApiVersion": GLib.Variant("u", API_VERSION), **_variants(self.listen.state())}

    def _on_call(self, _connection, _sender, _path, interface, method, params, invocation):
        self.on_used()
        args = params.unpack()
        try:
            if interface == PROPERTIES:         # GDBus has checked the property's name and access
                if method == "Get":
                    result = GLib.Variant("(v)", (self._properties()[args[1]],))
                elif method == "GetAll":
                    result = GLib.Variant("(a{sv})", (self._properties(),))
                else:
                    invocation.return_dbus_error("org.freedesktop.DBus.Error.PropertyReadOnly",
                                                 "Listen1 properties are read-only.")
                    return
            else:
                if method == "SetPreset":
                    self.listen.set_preset(*args)
                else:
                    self.listen.set_volume(*args)
                result = None
        except Refused as e:
            invocation.return_dbus_error(e.error, str(e))
        except Exception:  # noqa: BLE001 - the caller must always get an answer
            log.exception("%s failed", method)
            invocation.return_dbus_error("org.freedesktop.DBus.Error.Failed", "Audius ran into a problem.")
        else:
            invocation.return_value(result)
        self.publish()      # also after a refusal: a volume may have become uncertain since the last tick
