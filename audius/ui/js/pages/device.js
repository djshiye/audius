// Device: what the hardware can do on its own, and the few settings that are rarely touched.
import { h, ico, clear, toast, confirmPop } from "../ui.js";
import { state, subscribe, output } from "../store.js";
import { call, send } from "../bridge.js";
import { Segmented, toggleSwitch } from "../controls.js";
import { fmtDb, fmtRate } from "../dsp.js";
import * as meters from "../meters.js";
import { Ballistics } from "../meters.js";
import { meterPos } from "../dsp.js";

const GUIDE = [
  { key: "OUT", keys: ["OUT"], title: "Switch the knob between speakers and headphones",
    text: "Press OUT to choose what the big knob controls: Outputs 1/2 (your speakers), then Phones, then Optical. Turn the knob to set that volume; hold SELECT while turning to change the balance." },
  { key: "IN", keys: ["IN"], title: "Set gain on the device",
    text: "Press IN to pick an input pair (1/2, 3/4, optical), press SELECT for left, right or both, then turn the knob." },
  { key: "MIX", keys: ["MIX"], title: "Hear an input without the computer",
    text: "Press OUT to pick an output, IN to pick an input, then MIX. The input meters blink; turn the knob to set how loud that input is in the output." },
  { key: "DIM", keys: ["DIM", "SET"], title: "Dim and recall",
    text: "DIM lowers the selected output by 20 dB. Hold SET for two seconds to remember a volume, and hold DIM for two seconds to go back to it." },
  { key: "SELECT", keys: ["SELECT"], title: "Class Compliant mode",
    text: "Audius needs Class Compliant mode. To switch, hold SELECT and DIM while plugging in USB; the meters show “CC”." },
];

const CEILINGS = [-20, -12, -6, 0, 6];
const nearest = (opts, v) => opts.reduce((a, b) => (Math.abs(b - v) < Math.abs(a - v) ? b : a));

let root, syncers = [];

export function mount(el) {
  root = h("div", { class: "page-inner device" });
  el.append(root);
  build();
  subscribe(["device", "prefs", "outputs", "locked", "strips", "meters"], sync);
}

function sync() {
  if (!syncers.length) { build(); return; }
  for (const fn of syncers) fn();
}

function build() {
  syncers = [];
  clear(root);
  if (!state.outputs.length) return;
  const grid = h("div", { class: "device-grid" });
  const col = h("div", { class: "settings-col" });
  const cards = [lockedCard(), clockCard(), safetyCard(), opticalCard(), levelsCard(), syncCard(), aboutCard()];
  const dev = deviceCard();
  syncers.push(dev.sync, ...cards.map((c) => c.sync).filter(Boolean));
  col.append(...cards.map((c) => c.el));
  grid.append(dev.el, col);
  root.append(grid);
  sync();
}

// ---------------------------------------------------------------- the unit
function deviceCard() {
  const bars = ["in:AN1", "in:AN2", "pb:AN1", "pb:AN2"].map((ch) => {
    const cover = h("i", { class: "bar-cover" });
    const bar = h("div", { class: "unit-bar" }, cover);
    const b = new Ballistics();
    meters.register({
      el: bar,
      tick: (dt, now) => {
        b.step(meters.level(ch), dt, now);
        cover.style.transform = `scaleY(${(1 - meterPos(b.disp)).toFixed(4)})`;
        return !b.idle;
      },
    });
    return bar;
  });
  const keyEls = {};
  const guideEls = {};
  const key = (k) => {
    const el = h("button", { class: "unit-key", "data-key": k, "aria-label": `${k} key` }, h("span", {}, k));
    const on = (v) => { el.classList.toggle("hl", v); guideEls[k]?.classList.toggle("hl", v); };
    el.addEventListener("pointerenter", () => on(true));
    el.addEventListener("pointerleave", () => on(false));
    el.addEventListener("focus", () => on(true));
    el.addEventListener("blur", () => on(false));
    el.addEventListener("click", () => guideEls[k]?.scrollIntoView({ behavior: "smooth", block: "nearest" }));
    keyEls[k] = el;
    return el;
  };
  const unit = h("div", { class: "unit", "aria-hidden": "false" },
    h("div", { class: "unit-face" },
      h("div", { class: "unit-meters" },
        h("div", { class: "unit-meter-group" }, h("div", { class: "unit-cap" }, "INPUT"), h("div", { class: "unit-bars" }, bars[0], bars[1])),
        h("div", { class: "unit-meter-group" }, h("div", { class: "unit-cap" }, "OUTPUT"), h("div", { class: "unit-bars" }, bars[2], bars[3]))),
      h("div", { class: "unit-keys" }, key("IN"), key("OUT"), key("SET"), key("MIX"), key("SELECT"), key("DIM")),
      h("div", { class: "unit-knob" }, h("div", { class: "unit-knob-ptr" }))),
    h("div", { class: "unit-brand" }, "Babyface Pro FS"));

  const guide = h("div", { class: "guide" }, h("div", { class: "section-title" }, "Using the Babyface’s own controls"));
  for (const g of GUIDE) {
    const rowEl = h("div", { class: "guide-row", "data-key": g.key },
      h("span", { class: "guide-key" }, g.key),
      h("div", {}, h("div", { class: "guide-title" }, g.title), h("div", { class: "guide-text" }, g.text)));
    const on = (v) => {
      rowEl.classList.toggle("hl", v);
      for (const k of g.keys) keyEls[k]?.classList.toggle("hl", v);
    };
    rowEl.addEventListener("pointerenter", () => on(true));
    rowEl.addEventListener("pointerleave", () => on(false));
    for (const k of g.keys) guideEls[k] = rowEl;
    guide.append(rowEl);
  }
  guide.append(h("div", { class: "guide-note" }, ico("info"),
    h("span", {}, "Changes made on the device aren’t reported to the computer, so Audius keeps showing the last values it set. Volume changes made in Audius after you’ve used the knob fade in gently.")));

  const titleEl = h("div", { class: "card-title big" }, "Babyface Pro FS");
  const modeVal = h("dd", { class: "num" });
  const serialVal = h("dd", { class: "num" });
  const facts = h("dl", { class: "facts" },          // rate and clock live in the Clock card
    h("div", { class: "fact" }, h("dt", {}, "Mode"), modeVal),
    h("div", { class: "fact" }, h("dt", {}, "Serial"), serialVal));
  const el = h("section", { class: "card device-card" },
    h("div", { class: "card-head" }, h("div", { class: "titles" }, titleEl,
      h("div", { class: "card-sub" }, "RME · USB 2.0"))),
    unit, facts, guide);
  return {
    el,
    sync() {
      const d = state.device || {};
      titleEl.textContent = d.name || "Babyface Pro FS";
      modeVal.textContent = d.demo ? "Demo (no hardware)" : "Class Compliant";
      serialVal.textContent = d.serial || "—";
    },
  };
}

// Locked routes only matter if you can see them (the optical ones are hidden by default).
function visibleLocked() {
  const shownIn = new Set(state.strips.filter((s) => s.visible).flatMap((s) => s.channels.map((c) => `${s.kind}:${c}`)));
  const shownOut = new Set(state.outputs.filter((o) => o.visible).flatMap((o) => o.channels));
  return (state.locked || []).filter((ctl) => {
    const m = ctl.match(/^(Mic|Line|PCM)-(\w+)-(\w+) Playback Volume$/);
    if (!m) return true;
    return shownIn.has(`${m[1] === "PCM" ? "pb" : "in"}:${m[2]}`) && shownOut.has(m[3]);
  });
}

function lockedCard() {
  const titleText = h("span", {});
  const desc = h("p", { class: "setting-desc" });
  const list = h("div", { class: "locked-list" });
  const el = h("section", { class: "card settings-card notice", hidden: true },
    h("div", { class: "settings-title" }, ico("warning"), titleText), desc, list);
  return {
    el,
    sync() {
      const locked = visibleLocked();
      const n = locked.length;
      el.hidden = !n;
      if (!n) return;
      titleText.textContent = n === 1 ? "1 route is locked" : `${n} routes are locked`;
      desc.textContent = `Something set an odd level on ${n === 1 ? "this route" : "these routes"}, which the Linux Babyface driver mishandles: further changes would land on the wrong channel, so Audius leaves ${n === 1 ? "it" : "them"} alone. Clearing it takes a one-time fix of the saved ALSA state; the README explains how.`;
      clear(list);
      list.append(...locked.map((c) => h("code", {}, c.replace(" Playback Volume", ""))));
    },
  };
}

// ---------------------------------------------------------------- settings
function settingsCard(title, rows, extraClass = "") {
  return h("section", { class: `card settings-card ${extraClass}` }, h("div", { class: "settings-title" }, title), ...rows);
}

function row(label, desc, control) {
  const descEl = desc !== null && desc !== undefined ? h("div", { class: "setting-desc" }, desc) : null;
  const el = h("div", { class: "setting" },
    h("div", { class: "setting-text" }, h("div", { class: "setting-label" }, label), descEl),
    h("div", { class: "setting-control" }, control));
  el.descEl = descEl;
  return el;
}

function clockCard() {
  const clock = new Segmented({
    size: "sm", label: "Clock source", value: (state.device && state.device.clock) || "autosync",
    items: [{ value: "autosync", label: "AutoSync" }, { value: "internal", label: "Internal" }],
    onChange: (v) => send("clock", { mode: v }),
  });
  const rateVal = h("span", { class: "setting-value num" }, "Idle");
  const el = settingsCard("Clock", [
    row("Clock source", "AutoSync follows a digital input when one is connected. Internal makes the Babyface the master.", clock.el),
    row("Sample rate", "Chosen by the computer while audio is playing.", rateVal),
  ]);
  return {
    el,
    sync() {
      const d = state.device || {};
      clock.set(d.clock || "autosync");
      rateVal.textContent = fmtRate(d.rate) || "Idle";
    },
  };
}

function ceilingControl(outId) {
  const o0 = output(outId);
  const seg = new Segmented({
    size: "sm", label: `${o0 ? o0.name : outId} ceiling`, value: nearest(CEILINGS, o0 ? o0.limit_db : 0),
    items: CEILINGS.map((v) => ({ value: v, label: fmtDb(v, { digits: 0, unit: false }) })),
    onChange: (v) => send("limit", { out: outId, db: v }),
  });
  return {
    el: seg.el,
    sync() {
      const o = output(outId);
      if (o) seg.set(nearest(CEILINGS, o.limit_db));
    },
  };
}

function safetyCard() {
  const p0 = state.prefs || {};
  const phCeil = ceilingControl("PH3");
  const spCeil = ceilingControl("AN1");
  const fade = toggleSwitch({ checked: p0.takeover_fade !== false, label: "Fade in after the knob",
    onToggle: (v) => send("pref", { key: "takeover_fade", value: v }) });
  const startOpts = [-50, -40, -30, -20];
  const start = new Segmented({
    size: "sm", label: "Speakers start at", value: nearest(startOpts, p0.speaker_start_db ?? -40),
    items: startOpts.map((v) => ({ value: v, label: fmtDb(v, { digits: 0, unit: false }) })),
    onChange: (v) => send("pref", { key: "speaker_start_db", value: v }),
  });
  const dimOpts = [-10, -20, -30, -40];
  const dim = new Segmented({
    size: "sm", label: "Dim lowers by", value: nearest(dimOpts, p0.dim_db ?? -20),
    items: dimOpts.map((v) => ({ value: v, label: fmtDb(v, { digits: 0, unit: false }) })),
    onChange: (v) => send("pref", { key: "dim_db", value: v }),
  });
  const el = settingsCard("Volume safety", [
    row("Headphones ceiling", "The loudest Audius will set your headphones, in dB.", phCeil.el),
    row("Speakers ceiling", "The loudest Audius will set your speakers, in dB.", spCeil.el),
    row("Fade in after the knob", "Audius can’t see the knob, so after you use it the next volume change here starts quiet and fades in.", fade),
    row("Speakers start at", "Where the speakers begin when you switch to them from silence.", start.el),
    row("Dim lowers by", "How far Dim (Ctrl+D) turns down what you hear, in dB. The Babyface’s own DIM key uses 20.", dim.el),
  ]);
  return {
    el,
    sync() {
      const p = state.prefs || {};
      phCeil.sync();
      spCeil.sync();
      fade.setChecked(p.takeover_fade !== false);
      start.set(nearest(startOpts, p.speaker_start_db ?? -40));
      dim.set(nearest(dimOpts, p.dim_db ?? -20));
    },
  };
}

function opticalCard() {
  const d0 = state.device || {};
  const p0 = state.prefs || {};
  const fmt = new Segmented({
    size: "sm", label: "Optical output format", value: d0.optical_out || "adat",
    items: [{ value: "adat", label: "ADAT" }, { value: "spdif", label: "S/PDIF" }],
    onChange: (v) => send("optical_out", { format: v }),
  });
  const show = toggleSwitch({ checked: !!p0.show_optical, label: "Show optical channels", onToggle: (v) => send("pref", { key: "show_optical", value: v }) });
  const pro = toggleSwitch({ checked: !!d0.spdif_pro, label: "Professional format", onToggle: (v) => send("spdif_pro", { on: v }) });
  const emph = toggleSwitch({ checked: !!d0.spdif_emphasis, label: "Emphasis", onToggle: (v) => send("spdif_emphasis", { on: v }) });
  const proRow = row("Professional format", "Sends AES/EBU-style channel status.", pro);
  const emphRow = row("Emphasis", "Flags the signal as pre-emphasised.", emph);
  const el = settingsCard("Optical", [
    row("Show optical channels", "Adds the optical inputs and outputs to the Mixer and Routing.", show),
    row("Output format", "ADAT carries 8 channels; S/PDIF carries 2.", fmt.el),
    proRow,
    emphRow,
  ]);
  return {
    el,
    sync() {
      const d = state.device || {};
      const p = state.prefs || {};
      show.setChecked(!!p.show_optical);
      fmt.set(d.optical_out || "adat");
      const spdif = d.optical_out === "spdif";
      proRow.hidden = !spdif;
      emphRow.hidden = !spdif;
      pro.setChecked(!!d.spdif_pro);
      emph.setChecked(!!d.spdif_emphasis);
    },
  };
}

function levelsCard() {
  const p0 = state.prefs || {};
  const m = toggleSwitch({ checked: p0.meters !== false, label: "Live levels", onToggle: (v) => send("pref", { key: "meters", value: v }) });
  const pb = toggleSwitch({ checked: !!p0.show_all_playback, label: "Show computer channels 3 to 12", onToggle: (v) => send("pref", { key: "show_all_playback", value: v }) });
  const pbRow = row("Computer channels 3–12", "Your system currently plays through channels 1/2 only.", pb);
  const el = settingsCard("Levels and channels", [
    row("Live levels", "Measures your inputs and the computer’s playback while Audius is open. GNOME shows its microphone indicator meanwhile, because the levels come from the Babyface’s inputs.", m),
    pbRow,
  ]);
  return {
    el,
    sync() {
      const p = state.prefs || {};
      m.setChecked(p.meters !== false);
      pb.setChecked(!!p.show_all_playback);
      const multiPb = (state.meters.channels || []).some((c) => c.startsWith("pb:") && c !== "pb:AN1" && c !== "pb:AN2");
      pbRow.descEl.textContent = multiPb
        ? "Shows all computer playback channels in the Mixer and Routing."
        : "Your system currently plays through channels 1/2 only.";
    },
  };
}

function syncCard() {
  let volumes = false;
  const vol = toggleSwitch({ checked: false, label: "Include output volumes", onToggle: (v) => { volumes = v; } });
  const btn = h("button", { class: "btn" }, ico("resend"), "Resend");
  btn.addEventListener("click", async () => {
    if (volumes) {
      const ok = await confirmPop(btn, {
        title: "Resend output volumes too?",
        body: "Your speakers and headphones will jump to the volumes Audius shows, which may differ from where the knob left them.",
        ok: "Resend All", okClass: "warn",
      });
      if (!ok) return;
    }
    const r = await call("resend", { volumes });
    if (r && r.count) toast(`Sent ${r.count} settings to the Babyface`);
  });
  const el = settingsCard("Resend to the Babyface", [
    row("Resend settings", "If the Babyface was power-cycled and sounds different from what Audius shows, send everything again. 48V is never resent.", btn),
    row("Include output volumes", "Off by default, so nothing gets suddenly louder.", vol),
  ]);
  return { el };
}

function aboutCard() {
  const v = (state.platform && state.platform.version) || "";
  const el = h("section", { class: "card settings-card about" },
    h("div", { class: "about-head" },
      h("img", { class: "about-icon", src: "app-icon.svg", alt: "" }),
      h("div", {}, h("div", { class: "card-title" }, "Audius"), h("div", { class: "card-sub" }, `Version ${v}`))),
    h("p", { class: "setting-desc" }, "A control panel for the RME Babyface Pro FS in Class Compliant mode, built on the Linux kernel’s Babyface Pro mixer driver. RME, Babyface and TotalMix are trademarks of RME Audio AG; Audius is not affiliated with RME."),
    h("div", { class: "kbd-list" },
      kbd("Ctrl", "1–4", "Switch pages"), kbd("Ctrl", "Z", "Undo"), kbd("Ctrl", "Shift", "Z", "Redo"),
      kbd("Ctrl", "Shift", "1–3 / B", "Listening presets"),
      kbd("Ctrl", "D", "Dim"), kbd("Shift", "drag", "Fine adjustment"),
      kbd("Alt", "click", "Fader to 0 dB"), kbd("Double-click", "Type a value")));
  return { el };
}

function kbd(...parts) {
  const label = parts.pop();
  return h("div", { class: "kbd-row" }, h("span", { class: "kbd-keys" }, ...parts.map((p) => h("span", { class: "kbd" }, p))), h("span", { class: "dim" }, label));
}
