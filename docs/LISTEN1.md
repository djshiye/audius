# Listen1: the "Listen on" control for other programs

SoundMix uses this to show the listening presets and the headphone and speaker volumes in its popup.
Audius makes every sound decision. A caller only says what the user picked and shows what Audius
reports.

| | |
|---|---|
| Bus | session |
| Name | `io.github.djshiye.Audius` |
| Object | `/io/github/djshiye/Audius` |
| Interface | `io.github.djshiye.Audius.Listen1` |

## Properties

`PropertiesChanged` announces every change, also one made in Audius's own window.

| Property | Type | Meaning |
|---|---|---|
| `ApiVersion` | `u` | 1. Show controls only for a version you know. |
| `Connected` | `b` | The Babyface is there and can be controlled. |
| `Preset` | `s` | `phones_mic`, `speakers_mic`, `speakers`, `both`, or empty for a custom mix. |
| `Outputs` | `a{sa{sv}}` | One entry each for `phones` and `speakers`. Empty while not connected. |

Keys of an output (ignore any you don't know):

| Key | Type | Meaning |
|---|---|---|
| `on` | `b` | The output is switched on. |
| `certain` | `b` | Audius knows the volume, as far as it can. By default only the headphones become uncertain; speakers stay certain once set, even if the knob has moved. |
| `limit` | `d` | The highest volume allowed, in dB. |
| `dimmed` | `b` | DIM is lowering this output. |
| `volume` | `d` | The volume in dB. Left out when uncertain. −120 means silent. |
| `last` | `d` | The last volume Audius set since the computer started, including the preset's −40 dB start. Left out when there is none, when that can't be told, or when it was silence. It doesn't know about the knob or other apps: never show it as the current volume or step from it. |

## Methods

**`SetPreset(s name)`**: as if pressed in Audius. One undo step; undoing it doesn't restore the volume.

**`SetVolume(s output, d db, b fade_from_quiet)`**

- *Certain volume:* moves there, up to the ceiling. If Audius hasn't set the output for 45 s, it fades
  in from −60 dB, so send one call per burst of scrolling or key presses.
- *Uncertain volume:* refused when `fade_from_quiet` is false, faded in from quiet when it is true.
  Send true only for a level the user picked on purpose: the end of a drag, or Enter on a level.
- `fade_from_quiet` works even when the user turned the normal fade off. It adds no fade to a volume
  Audius set within the last 45 s, so a drag doesn't dip when it ends.
- *Speakers:* while Audius hasn't set an uncertain speaker volume since the computer started, the
  quiet start level (−40 dB by default) caps the call. Listen for the volume you really got.
- Volume isn't part of undo.

If the Audius window has been in the background for 5 s, volumes set from it before that no longer
count as fresh. Volumes set through `SetVolume` in the meantime do, until the window is back.

## Errors

All under `io.github.djshiye.Audius.Error.`; a refused call has changed nothing on the Babyface.

| Error | When |
|---|---|
| `NotConnected` | No Babyface. |
| `UnknownName` | No such preset or output. |
| `BadValue` | The volume is NaN or infinite. |
| `OutputOff` | `SetVolume` on an output that is switched off. |
| `VolumeUncertain` | Uncertain volume and `fade_from_quiet` is false. |

## Starting and leaving

D-Bus can start Audius (`data/io.github.djshiye.Audius.service`). It then shows no window, loads no
page and writes nothing to the Babyface until a method asks for a change. With no window and no
requests for three minutes it leaves, never during a fade.

Callers create their proxy with `DO_NOT_AUTO_START`, start Audius only when their popup opens, never
call a method on their own, and never repeat a failed call.

## Trying it

```sh
./audius-run --demo --gapplication-service &
gdbus introspect --session --dest io.github.djshiye.Audius --object-path /io/github/djshiye/Audius
gdbus call --session --dest io.github.djshiye.Audius --object-path /io/github/djshiye/Audius \
  --method io.github.djshiye.Audius.Listen1.SetPreset speakers
```
