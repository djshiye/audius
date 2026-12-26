#!/usr/bin/env python3
"""Make the Babyface Pro's saved crosspoint levels even (see docs/KERNEL-BUG.md).

Run as root with alsa-state stopped:
    sudo systemctl stop alsa-state && sudo python3 tools/fix-alsa-state.py && sudo reboot

Only `… Playback Volume` crosspoints of the Babyface card are touched. `Main-Out` values are
left alone on purpose: their stored `1` keeps the boot-time restore from overriding the knob.
"""
import re
import shutil
import sys
import time
from pathlib import Path

_tree = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_tree) if (_tree / "audius" / "bootstate.py").is_file() else "/usr/share/audius")
from audius import bootstate  # noqa: E402

STATE = bootstate.STATE
CROSSPOINT = re.compile(r"^(Mic|Line|PCM)-\w+-\w+ Playback Volume$")
PATTERN = re.compile(r"(\tcontrol\.\d+ \{\n\t\tiface MIXER\n\t\tname '([^']+)'\n(\t\tindex \d+\n)?\t\tvalue )(\d+)")


def main():
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else STATE
    text = path.read_text()
    blocks = list(bootstate.babyface_blocks(text))
    if not blocks:
        sys.exit("No Babyface Pro card in " + str(path))
    changed = []

    def fix(match):
        name, value = match.group(2), int(match.group(4))
        if CROSSPOINT.match(name) and value % 2:
            changed.append(f"{name}: {value} -> {value - 1}")
            return f"{match.group(1)}{value - 1}"
        return match.group(0)

    out, last = [], 0
    for start, end in blocks:
        out.append(text[last:start])
        out.append(PATTERN.sub(fix, text[start:end]))
        last = end
    out.append(text[last:])
    if not changed:
        print("Nothing to fix: every saved crosspoint is already even.")
        return
    backup = path.with_name(path.name + time.strftime(".audius-%Y%m%d-%H%M%S"))
    shutil.copy2(path, backup)
    bootstate.write_atomically(path, "".join(out))
    print(f"Backed up to {backup}")
    print("\n".join(changed))
    print("Now reboot (or replug the Babyface, then `sudo systemctl start alsa-state`).")


if __name__ == "__main__":
    main()
