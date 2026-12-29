/*
 * Blackmagic ATEM tile features.
 *
 * Controls for the integration's audio strips and cameras, to add to a tile
 * card: pan, gain, delay, EQ/dynamics, compressor and limiter for a strip;
 * iris, focus, white balance, gain, shutter, ND filter, pedestal, black and white balance
 * R/B, saturation and the other shading values for a camera. Each feature reads the
 * entity's attributes and calls the integration's actions. Served by the
 * integration itself; no external code is loaded.
 */

const DOMAIN = "blackmagic_atem";

const STYLES = `
  :host {
    display: block;
    --atem-bg: var(--secondary-background-color, rgba(127, 127, 127, 0.15));
  }
  .row {
    display: flex;
    align-items: center;
    gap: 6px;
    height: var(--feature-height, 42px);
    min-width: 0;
  }
  button {
    flex: 0 0 auto;
    height: 100%;
    min-width: 34px;
    padding: 0 7px;
    border: none;
    border-radius: var(--feature-border-radius, 12px);
    background: var(--atem-bg);
    color: var(--primary-text-color);
    font: inherit;
    font-size: 12px;
    font-weight: 600;
    cursor: pointer;
  }
  button:disabled, input:disabled {
    opacity: 0.4;
    cursor: default;
  }
  button.on {
    background: var(--primary-color);
    color: var(--text-primary-color, #fff);
  }
  button:focus-visible, select:focus-visible, input:focus-visible {
    outline: 2px solid var(--primary-color);
    outline-offset: 1px;
  }
  .name {
    flex: 0 0 auto;
    font-size: 11px;
    color: var(--secondary-text-color);
  }
  .value {
    flex: 0 0 auto;
    min-width: 42px;
    text-align: center;
    font-size: 12px;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .grow { flex: 1 1 auto; }
  input[type="range"] {
    flex: 1 1 auto;
    width: 0;
    min-width: 30px;
    margin: 0;
    accent-color: var(--primary-color);
  }
  select {
    flex: 0 1 auto;
    height: 100%;
    min-width: 0;
    max-width: 92px;
    padding: 0 4px;
    border: none;
    border-radius: var(--feature-border-radius, 12px);
    background: var(--atem-bg);
    color: var(--primary-text-color);
    font: inherit;
    font-size: 12px;
  }
`;

// -- what a feature can be added to ----------------------------------------

const KINDS = {
  strip: (state, id) => id.startsWith("number.") && "pan" in state.attributes,
  fairlight: (state, id) => KINDS.strip(state, id) && "eq" in state.attributes,
  compressor: (state, id) => KINDS.strip(state, id) && "compressor" in state.attributes,
  limiter: (state, id) => KINDS.strip(state, id) && "limiter" in state.attributes,
  delay: (state, id) => KINDS.strip(state, id) && "max_delay" in state.attributes,
  camera: (state, id) =>
    id.startsWith("sensor.") && "white_balance" in state.attributes && "lift_y" in state.attributes,
};

function supports(kind, hass, entityId, stateObj) {
  const id = entityId || stateObj?.entity_id;
  const state = stateObj || hass?.states?.[id];
  if (!id || !state) return false;
  // Only this integration's entities (when the entity registry is available).
  const entry = hass?.entities?.[id];
  if (hass?.entities && (!entry || entry.platform !== DOMAIN)) return false;
  return KINDS[kind](state, id);
}

// -- formatting -------------------------------------------------------------

const db = (value) =>
  value === null || value === undefined ? "–" : `${value > 0 ? "+" : ""}${Number(value).toFixed(1)} dB`;
const pan = (value) => {
  if (value === null || value === undefined) return "–";
  if (Math.round(value) === 0) return "C";
  return value < 0 ? `L${Math.round(-value)}` : `R${Math.round(value)}`;
};

// Third-stop f-numbers as lenses mark them.
const F_MARKS = [1.0, 1.1, 1.2, 1.4, 1.6, 1.8, 2.0, 2.2, 2.5, 2.8, 3.2, 3.5, 4.0, 4.5, 5.0, 5.6,
  6.3, 7.1, 8, 9, 10, 11, 13, 14, 16, 18, 20, 22, 25, 29, 32];
const fMark = (value) => F_MARKS.reduce((a, b) => (Math.abs(b - value) < Math.abs(a - value) ? b : a));
const fLabel = (value) => (value ? `f/${fMark(value)}` : "f/–");
// A value the switcher has not reported is unknown: controls that step from it
// stay disabled, so nothing is ever sent from a guessed starting point.
const known = (value) => value !== null && value !== undefined;

const fStep = (value, direction) => {
  // One third of a stop: the aperture value is 2*log2(f).
  const av = Math.round(2 * Math.log2(value) * 3) / 3 + direction / 3;
  return Math.min(32, Math.max(1, Math.round(Math.pow(2, Math.max(0, av) / 2) * 100) / 100));
};

const SHUTTERS = [24, 25, 30, 50, 60, 75, 90, 100, 120, 150, 180, 250, 360, 500, 725, 1000, 1450, 2000];

// -- base element -----------------------------------------------------------

class AtemFeature extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._touched = 0;
    // Keep taps on the controls away from the tile's own tap action.
    this.addEventListener("click", (ev) => ev.stopPropagation());
  }

  static getStubConfig() {
    return { type: `custom:${this.featureType}` };
  }

  setConfig(config) {
    if (!config) throw new Error("Invalid configuration");
    this.config = config;
  }

  set hass(hass) {
    this._hass = hass;
    this._update();
  }

  get hass() {
    return this._hass;
  }

  set context(context) {
    this._context = context;
    this._update();
  }

  get context() {
    return this._context;
  }

  // Older Home Assistant versions pass the state object instead of a context.
  set stateObj(stateObj) {
    this._stateObj = stateObj;
    this._update();
  }

  get stateObj() {
    return this._stateObj;
  }

  get entityId() {
    return this._context?.entity_id || this._stateObj?.entity_id;
  }

  get attributes() {
    return this._hass?.states?.[this.entityId]?.attributes || {};
  }

  call(service, data) {
    this._touched = Date.now();
    this._hass
      .callService(DOMAIN, service, data, { entity_id: this.entityId })
      .catch(() => {}); // Home Assistant already shows the error
  }

  // A control the user is moving is not overwritten by the next state update.
  get busy() {
    return Date.now() - this._touched < 1200;
  }

  _update() {
    if (!this._hass || !this.entityId || !this._hass.states[this.entityId]) return;
    if (!this._built) {
      this.shadowRoot.innerHTML = `<style>${STYLES}</style><div class="row"></div>`;
      this.row = this.shadowRoot.querySelector(".row");
      this.build();
      this._built = true;
    }
    this.refresh(this.attributes);
  }

  // -- small building blocks --

  add(element) {
    this.row.appendChild(element);
    return element;
  }

  text(cls, content = "") {
    const span = document.createElement("span");
    span.className = cls;
    span.textContent = content;
    return this.add(span);
  }

  button(label, onClick, title) {
    const button = document.createElement("button");
    button.textContent = label;
    if (title) button.title = title;
    button.atemTitle = title || "";
    button.addEventListener("click", onClick);
    return this.add(button);
  }

  slider(min, max, step, onChange, onMove) {
    const input = document.createElement("input");
    input.type = "range";
    input.min = min;
    input.max = max;
    input.step = step;
    input.addEventListener("input", () => {
      this._touched = Date.now();
      if (onMove) onMove(Number(input.value));
    });
    input.addEventListener("change", () => onChange(Number(input.value)));
    return this.add(input);
  }

  select(options, onChange) {
    const select = document.createElement("select");
    for (const [value, label] of options) {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = label;
      select.appendChild(option);
    }
    select.addEventListener("change", () => onChange(select.value));
    return this.add(select);
  }

  setSlider(input, value) {
    if (!this.busy && known(value)) input.value = value;
  }

  // Enable controls only while the value they start from is known.
  enable(controls, value) {
    for (const control of controls) {
      control.disabled = !known(value);
      control.title = known(value) ? control.atemTitle || "" : "Waiting for the switcher to report this value";
    }
  }
}

// -- audio strip ------------------------------------------------------------

class PanFeature extends AtemFeature {
  static featureType = "atem-pan";

  build() {
    this.text("name", "Pan");
    this.input = this.slider(-100, 100, 1, (v) => this.call("set_audio", { pan: v }),
      (v) => (this.value.textContent = pan(v)));
    this.value = this.text("value");
  }

  refresh(a) {
    this.setSlider(this.input, a.pan);
    if (!this.busy) this.value.textContent = pan(a.pan);
  }
}

class GainFeature extends AtemFeature {
  static featureType = "atem-gain";

  build() {
    this.text("name", "Gain");
    this.input = this.slider(-60, 6, 0.5, (v) => this.call("set_audio", { gain: v }),
      (v) => (this.value.textContent = db(v)));
    this.value = this.text("value");
  }

  refresh(a) {
    this.setSlider(this.input, a.gain);
    if (!this.busy) this.value.textContent = db(a.gain);
  }
}

class DynamicsFeature extends AtemFeature {
  static featureType = "atem-dynamics";

  build() {
    this.eq = this.button("EQ", () => this.call("set_audio", { eq: !this.attributes.eq }), "EQ on/off");
    this.exp = this.button("EXP", () =>
      this.call("set_expander", { enabled: !this.attributes.expander }), "Expander on/off");
    this.comp = this.button("COMP", () =>
      this.call("set_compressor", { enabled: !this.attributes.compressor }), "Compressor on/off");
    this.lim = this.button("LIM", () =>
      this.call("set_limiter", { enabled: !this.attributes.limiter }), "Limiter on/off");
    for (const button of [this.eq, this.exp, this.comp, this.lim]) button.classList.add("grow");
  }

  refresh(a) {
    this.eq.classList.toggle("on", !!a.eq);
    this.exp.classList.toggle("on", !!a.expander);
    this.exp.hidden = !("expander" in a);
    this.comp.classList.toggle("on", !!a.compressor);
    this.lim.classList.toggle("on", !!a.limiter);
    this.comp.hidden = !("compressor" in a);
    this.lim.hidden = !("limiter" in a);
  }
}

// A row with one slider for several settings: pick the setting in a list.
class ParamFeature extends AtemFeature {
  // [key, label, min, max, step, unit, action, field]
  static params = [];

  build() {
    this.params = this.constructor.params;
    this.key = this.params[0][0];
    this.buildStart();
    this.picker = this.select(this.params.map(([key, label]) => [key, label]), (key) => {
      this.key = key;
      this._touched = 0;
      this.configureSlider();
      this.refresh(this.attributes);
    });
    this.input = this.slider(0, 1, 0.01, (v) => this.send(v), (v) => (this.value.textContent = this.format(v)));
    this.value = this.text("value");
    this.buildEnd();
    this.configureSlider();
  }

  buildStart() {}

  buildEnd() {}

  get spec() {
    return this.params.find(([key]) => key === this.key);
  }

  configureSlider() {
    const [, , min, max, step] = this.spec;
    this.input.min = min;
    this.input.max = max;
    this.input.step = step;
  }

  send(value) {
    const [, , , , , , action, field] = this.spec;
    this.call(action, { [field]: value });
  }

  format(value) {
    if (value === null || value === undefined) return "–";
    const [, , , , step, unit] = this.spec;
    const decimals = step >= 1 ? 0 : step >= 0.1 ? 1 : 2;
    const number = Number(value).toFixed(decimals);
    if (unit === ":1" || unit === "°" || unit === "%") return `${number}${unit}`;
    return unit ? `${number} ${unit}` : number;
  }

  refreshParam(a) {
    this.enable([this.input], a[this.key]);
    this.setSlider(this.input, a[this.key]);
    if (!this.busy) this.value.textContent = this.format(a[this.key]);
  }

  refresh(a) {
    this.refreshParam(a);
  }
}

class CompressorFeature extends ParamFeature {
  static featureType = "atem-compressor";
  static params = [
    ["compressor_threshold", "Threshold", -50, 0, 0.5, "dB", "set_compressor", "threshold"],
    ["compressor_ratio", "Ratio", 1.2, 20, 0.1, ":1", "set_compressor", "ratio"],
    ["compressor_attack", "Attack", 0.7, 100, 0.1, "ms", "set_compressor", "attack"],
    ["compressor_hold", "Hold", 0, 4000, 10, "ms", "set_compressor", "hold"],
    ["compressor_release", "Release", 50, 4000, 10, "ms", "set_compressor", "release"],
    ["makeup_gain", "Make-up", 0, 20, 0.5, "dB", "set_audio", "makeup_gain"],
  ];

  buildStart() {
    this.toggle = this.button("COMP", () =>
      this.call("set_compressor", { enabled: !this.attributes.compressor }), "Compressor on/off");
  }

  refresh(a) {
    this.toggle.classList.toggle("on", !!a.compressor);
    this.refreshParam(a);
  }
}

class LimiterFeature extends ParamFeature {
  static featureType = "atem-limiter";
  static params = [
    ["limiter_threshold", "Threshold", -30, 0, 0.5, "dB", "set_limiter", "threshold"],
    ["limiter_attack", "Attack", 0.7, 30, 0.1, "ms", "set_limiter", "attack"],
    ["limiter_hold", "Hold", 0, 4000, 10, "ms", "set_limiter", "hold"],
    ["limiter_release", "Release", 50, 4000, 10, "ms", "set_limiter", "release"],
  ];

  buildStart() {
    this.toggle = this.button("LIM", () =>
      this.call("set_limiter", { enabled: !this.attributes.limiter }), "Limiter on/off");
  }

  refresh(a) {
    this.toggle.classList.toggle("on", !!a.limiter);
    this.refreshParam(a);
  }
}

class DelayFeature extends AtemFeature {
  static featureType = "atem-delay";

  build() {
    this.text("name", "Delay");
    this.button("−", () => this.step(-1), "One frame less");
    this.value = this.text("value grow");
    this.button("+", () => this.step(1), "One frame more");
  }

  step(direction) {
    const a = this.attributes;
    const next = Math.min(a.max_delay || 0, Math.max(0, (a.delay || 0) + direction));
    this.value.textContent = `${next} fr`;
    this.call("set_audio", { delay: next });
  }

  refresh(a) {
    if (!this.busy) this.value.textContent = a.delay === null || a.delay === undefined ? "– fr" : `${a.delay} fr`;
  }
}

// -- camera -----------------------------------------------------------------

class IrisFeature extends AtemFeature {
  static featureType = "atem-iris";

  build() {
    this.text("name", "Iris");
    this.steps = [this.button("−", () => this.step(-1), "Open one third stop")];
    this.value = this.text("value grow");
    this.steps.push(this.button("+", () => this.step(1), "Close one third stop"));
    this.button("AUTO", () => this.call("camera_action", { action: "auto_iris" }), "Auto iris");
  }

  step(direction) {
    if (!known(this.attributes.iris)) return;
    const next = fStep(this.attributes.iris, direction);
    this.value.textContent = fLabel(next);
    this.call("set_camera", { iris: next });
  }

  refresh(a) {
    this.enable(this.steps, a.iris);
    if (!this.busy) this.value.textContent = fLabel(a.iris);
  }
}

class FocusFeature extends AtemFeature {
  static featureType = "atem-focus";

  build() {
    this.button("AF", () => this.call("camera_action", { action: "auto_focus" }), "Auto focus");
    this.input = this.slider(0, 100, 1, (v) => this.call("set_camera", { focus: v }),
      (v) => (this.value.textContent = `${v}`));
    this.input.title = "0 = near, 100 = far";
    this.value = this.text("value");
  }

  refresh(a) {
    this.setSlider(this.input, a.focus);
    if (!this.busy) this.value.textContent = a.focus === null || a.focus === undefined ? "–" : `${a.focus}`;
  }
}

class WhiteBalanceFeature extends AtemFeature {
  static featureType = "atem-white-balance";

  build() {
    this.button("AWB", () => this.call("camera_action", { action: "auto_white_balance" }),
      "Auto white balance");
    this.steps = [this.button("−", () => this.step(-100), "100 K lower")];
    this.value = this.text("value grow");
    this.steps.push(this.button("+", () => this.step(100), "100 K higher"));
  }

  step(delta) {
    if (!known(this.attributes.white_balance)) return;
    const next = Math.min(10000, Math.max(2500, this.attributes.white_balance + delta));
    this.value.textContent = `${next} K`;
    this.call("set_camera", { white_balance: next });
  }

  refresh(a) {
    this.enable(this.steps, a.white_balance);
    if (!this.busy) this.value.textContent = known(a.white_balance) ? `${a.white_balance} K` : "– K";
  }
}

class CameraGainFeature extends AtemFeature {
  static featureType = "atem-camera-gain";

  build() {
    this.text("name", "Gain");
    this.steps = [this.button("−", () => this.step(-2), "2 dB lower")];
    this.value = this.text("value grow");
    this.steps.push(this.button("+", () => this.step(2), "2 dB higher"));
  }

  step(delta) {
    if (!known(this.attributes.gain)) return;
    const next = Math.min(36, Math.max(-12, this.attributes.gain + delta));
    this.value.textContent = `${next} dB`;
    this.call("set_camera", { gain: next });
  }

  refresh(a) {
    this.enable(this.steps, a.gain);
    if (!this.busy) this.value.textContent = known(a.gain) ? `${a.gain} dB` : "– dB";
  }
}

class ShutterFeature extends AtemFeature {
  static featureType = "atem-shutter";

  build() {
    this.text("name", "Shutter");
    this.steps = [this.button("−", () => this.step(-1), "Longer shutter")];
    this.value = this.text("value grow");
    this.steps.push(this.button("+", () => this.step(1), "Shorter shutter"));
  }

  step(direction) {
    const current = this.attributes.shutter;
    if (!known(current)) return;
    const index = SHUTTERS.reduce((best, s, i) =>
      (Math.abs(s - current) < Math.abs(SHUTTERS[best] - current) ? i : best), 0);
    const next = SHUTTERS[Math.min(SHUTTERS.length - 1, Math.max(0, index + direction))];
    this.value.textContent = `1/${next}`;
    this.call("set_camera", { shutter: next });
  }

  refresh(a) {
    this.enable(this.steps, a.shutter);
    if (!this.busy) this.value.textContent = known(a.shutter) ? `1/${a.shutter}` : "1/–";
  }
}

// ND wheel positions in stops, as on cameras with built-in ND filters.
const ND_STOPS = [0, 2, 4, 6];

class NdFeature extends AtemFeature {
  static featureType = "atem-nd";

  build() {
    this.text("name", "ND");
    this.buttons = ND_STOPS.map((stops) => {
      const button = this.button(stops ? String(stops) : "Clear", () => {
        this.mark(stops);
        this.call("set_camera", { nd_filter: stops });
      }, stops ? `ND ${stops} stops` : "No ND filter");
      button.classList.add("grow");
      return button;
    });
  }

  mark(current) {
    ND_STOPS.forEach((stops, i) => this.buttons[i].classList.toggle("on", Number(current) === stops));
  }

  refresh(a) {
    if (!this.busy) this.mark(a.nd_filter);
  }
}

// Paint controls as on a camera control panel, one row each:
// [key, tile label, feature name, min, max, step, neutral value, unit, feature type]
// The neutral value is for reference only; nothing is sent from it.
const PAINT = [
  ["lift_y", "Pedestal", "ATEM pedestal", -1, 1, 0.01, 0, "", "atem-pedestal"],
  ["lift_r", "Black R", "ATEM black balance R", -1, 1, 0.01, 0, "", "atem-black-r"],
  ["lift_b", "Black B", "ATEM black balance B", -1, 1, 0.01, 0, "", "atem-black-b"],
  ["gain_r", "White R", "ATEM white balance R", 0, 4, 0.01, 1, "", "atem-white-r"],
  ["gain_b", "White B", "ATEM white balance B", 0, 4, 0.01, 1, "", "atem-white-b"],
  ["saturation", "Sat", "ATEM saturation", 0, 200, 1, 100, "%", "atem-saturation"],
];

class PaintFeature extends AtemFeature {
  static spec = PAINT[0];

  build() {
    const [, label, , min, max, step] = this.constructor.spec;
    this.text("name", label);
    this.controls = [this.button("−", () => this.step(-1), `${label} lower`)];
    this.input = this.slider(min, max, step, (v) => this.send(v), (v) => (this.value.textContent = this.format(v)));
    this.value = this.text("value");
    this.controls.push(this.input, this.button("+", () => this.step(1), `${label} higher`));
  }

  format(value) {
    if (value === null || value === undefined) return "–";
    const [, , , , , step, , unit] = this.constructor.spec;
    return `${Number(value).toFixed(step >= 1 ? 0 : 2)}${unit}`;
  }

  send(value) {
    this._value = value;
    this.call("set_camera", { [this.constructor.spec[0]]: value });
  }

  step(direction) {
    const [key, , , min, max, step] = this.constructor.spec;
    // Taps in quick succession count on from the value just sent.
    const current = this.busy && this._value !== undefined ? this._value : this.attributes[key];
    if (!known(current)) return;
    const next = Math.min(max, Math.max(min, Math.round((Number(current) + direction * step) / step) * step));
    const value = Number(next.toFixed(step >= 1 ? 0 : 2));
    this.input.value = value;
    this.value.textContent = this.format(value);
    this.send(value);
  }

  refresh(a) {
    const key = this.constructor.spec[0];
    this.enable(this.controls, a[key]);
    this.setSlider(this.input, a[key]);
    if (!this.busy) this.value.textContent = this.format(a[key]);
  }
}

const PAINT_FEATURES = PAINT.map((spec) => {
  const cls = class extends PaintFeature {
    static featureType = spec[8];
    static spec = spec;
  };
  return [cls, spec[2], "camera"];
});

const SHADING = [
  ["gamma_y", "Gamma Y", -1, 1, 0.01],
  ["gain_y", "Gain Y", 0, 4, 0.01], ["offset_y", "Offset Y", -2, 2, 0.01],
  ["contrast", "Contrast", 0, 200, 1],
  ["hue", "Hue", -180, 180, 1], ["luma_mix", "Luma mix", 0, 100, 1],
  ["lift_g", "Lift G", -1, 1, 0.01],
  ["gamma_r", "Gamma R", -1, 1, 0.01], ["gamma_g", "Gamma G", -1, 1, 0.01], ["gamma_b", "Gamma B", -1, 1, 0.01],
  ["gain_g", "Gain G", 0, 4, 0.01],
  ["offset_r", "Offset R", -2, 2, 0.01], ["offset_g", "Offset G", -2, 2, 0.01], ["offset_b", "Offset B", -2, 2, 0.01],
  ["pivot", "Pivot", 0, 100, 1],
];

class ShadingFeature extends ParamFeature {
  static featureType = "atem-shading";
  static params = SHADING.map(([key, label, min, max, step]) => [
    key, label, min, max, step, key === "hue" ? "°" : step >= 1 ? "%" : "", "set_camera", key,
  ]);

  buildEnd() {
    this.button("↺", () => this.call("camera_action", { action: "reset_shading" }), "Reset shading");
  }
}

// -- registration -----------------------------------------------------------

const FEATURES = [
  [PanFeature, "ATEM pan", "strip"],
  [GainFeature, "ATEM gain", "fairlight"],
  [DynamicsFeature, "ATEM EQ / dynamics", "fairlight"],
  [CompressorFeature, "ATEM compressor", "compressor"],
  [LimiterFeature, "ATEM limiter", "limiter"],
  [DelayFeature, "ATEM delay", "delay"],
  [IrisFeature, "ATEM iris", "camera"],
  [FocusFeature, "ATEM focus", "camera"],
  [WhiteBalanceFeature, "ATEM white balance", "camera"],
  [CameraGainFeature, "ATEM camera gain", "camera"],
  [ShutterFeature, "ATEM shutter", "camera"],
  [NdFeature, "ATEM ND filter", "camera"],
  ...PAINT_FEATURES,
  [ShadingFeature, "ATEM shading", "camera"],
];

window.customCardFeatures = window.customCardFeatures || [];
for (const [cls, name, kind] of FEATURES) {
  const type = cls.featureType;
  if (!customElements.get(type)) customElements.define(type, cls);
  if (!window.customCardFeatures.some((feature) => feature.type === type)) {
    window.customCardFeatures.push({
      type,
      name,
      configurable: false,
      isSupported: (hass, context) => supports(kind, hass, context?.entity_id),
      // Home Assistant before 2025.x
      supported: (stateObj) => supports(kind, undefined, undefined, stateObj),
    });
  }
}
