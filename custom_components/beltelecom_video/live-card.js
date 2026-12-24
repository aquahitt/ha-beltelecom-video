// Optional Lovelace wrapper. Only inspect media inside our own picture-entity.
function findVideo(root) {
  const video = Array.from(root.querySelectorAll("video")).find(
    (player) => player.getClientRects().length && getComputedStyle(player).visibility === "visible",
  );
  if (video) return video;
  for (const element of root.querySelectorAll("*")) {
    if (element.shadowRoot) {
      const nested = findVideo(element.shadowRoot);
      if (nested) return nested;
    }
  }
}

// Opt-in, one test card per tab. Store aggregate counters only.
class DayTest {
  panel = document.createElement("details");
  output = document.createElement("pre");

  constructor(start) {
    this.key = "beltelecom-day:" + start;
    this.end = start + 86400000;
    const label = document.createElement("summary");
    label.textContent = "24 h · Beltelecom Video";
    this.panel.open = true;
    this.panel.append(label, this.output);
    try {
      this.data = JSON.parse(sessionStorage.getItem(this.key));
    } catch { /* Storage may be blocked. Keep collecting in memory. */ }
    this.data ??= {
      start, last: start, finished: false, playing: 0, paused: 0, offline: 0,
      waiting: 0, errors: 0, stalls: 0, remounts: 0, recoveries: 0,
      hiddenSeconds: 0, missingSeconds: 0, state: "starting", pending: false,
    };
  }

  record(state) {
    const d = this.data;
    const now = Math.min(Date.now(), this.end);
    const elapsed = Math.max(0, (now - d.last) / 1000);
    if (d.state === "hidden") d.hiddenSeconds += elapsed;
    else if (elapsed > 10 || d.state === "detached") d.missingSeconds += elapsed;
    d.last = now;
    d.finished = now >= this.end;
    if (d.finished) state = "finished";
    if (["playing", "paused", "offline", "waiting", "errors"].includes(state)) d[state]++;
    if (state === "remount") {
      d.remounts++;
      if (!d.pending) d.stalls++;
      d.pending = true;
    } else if (state === "playing" && d.pending) {
      d.recoveries++;
      d.pending = false;
    }
    d.state = state;
    const json = JSON.stringify(d, null, 2);
    this.output.textContent = json;
    try { sessionStorage.setItem(this.key, json); } catch { /* Memory only. */ }
    return d.finished;
  }
}

const messages = {
  en: ["Camera", "Choose a camera", "Live video will appear on the dashboard",
    "Check the camera and your permissions", "Camera unavailable", "Disconnected from Home Assistant",
    "Live camera with automatic playback recovery", "Card helpers unavailable"],
  ru: ["Камера", "Выберите камеру", "Эфир будет доступен на панели",
    "Проверьте выбранную камеру и права доступа", "Камера недоступна", "Нет связи с Home Assistant",
    "Прямой эфир с автоматическим восстановлением", "Не удалось загрузить компоненты панели"],
  be: ["Камера", "Выберыце камеру", "Эфір будзе даступны на панэлі",
    "Праверце выбраную камеру і правы доступу", "Камера недаступная", "Няма сувязі з Home Assistant",
    "Прамы эфір з аўтаматычным аднаўленнем", "Не ўдалося загрузіць кампаненты панэлі"],
};

function labels(hass) {
  const lang = (hass?.language || navigator.language).split("-")[0];
  return messages[lang] || messages.en;
}

class LiveEditor extends HTMLElement {
  #config;
  #hass;
  #choices;
  #select;

  constructor() {
    super();
    const root = this.attachShadow({mode: "open"});
    root.innerHTML = `<style>
      :host { display:block; padding: 8px 0; color:var(--primary-text-color) }
      label { display:grid; gap:8px }
      select { width:100%; min-width:0; height:48px; padding:10px; font:inherit;
        overflow:hidden; text-overflow:ellipsis;
        color:inherit; background:var(--card-background-color, Canvas);
        border:1px solid var(--secondary-text-color, GrayText); border-radius:8px }
      span { font-weight:500 }
    </style><label><span></span><select required></select></label>`;
    this.#select = root.querySelector("select");
    this.#select.addEventListener("change", () => {
      if (!this.#select.value) return;
      this.#config = {...this.#config, entity: this.#select.value};
      this.dispatchEvent(new CustomEvent("config-changed", {
        bubbles:true, composed:true, detail:{config:this.#config},
      }));
    });
  }

  setConfig(config) { this.#config = config; this.#render(); }
  set hass(value) { this.#hass = value; this.#render(); }

  #render() {
    if (!this.#config || !this.#hass) return;
    const text = labels(this.#hass);
    const selected = this.#config.entity || "";
    const choices = Object.entries(this.#hass.states)
      .filter(([id]) => id.startsWith("camera."))
      .map(([id, state]) => [id, state.attributes.friendly_name || id])
      .sort((a, b) => a[1].localeCompare(b[1]));
    if (selected && !this.#hass.states[selected]) choices.unshift([selected, text[4]]);
    const signature = JSON.stringify([text[0], text[1], choices]);
    if (signature !== this.#choices) {
      this.#choices = signature;
      this.shadowRoot.querySelector("span").textContent = text[0];
      const prompt = new Option(text[1], "");
      prompt.disabled = true;
      this.#select.replaceChildren(prompt, ...choices.map(([id, name]) =>
        new Option(name === id ? id : name + " · " + id, id)));
    }
    this.#select.value = selected;
  }
}

class BeltelecomLive extends HTMLElement {
  static getConfigElement() { return document.createElement("beltelecom-live-editor"); }
  static getStubConfig() { return {entity:""}; }

  #preview = false;
  set preview(value) {
    if (this.#preview === Boolean(value)) return;
    this.#preview = Boolean(value);
    this.#resume();
  }

  #notice = document.createElement("ha-card");

  #message() {
    const text = labels(this.#hass);
    if (!this.#entity) return text[1];
    if (this.#hass.connected === false) return text[5];
    const state = this.#hass.states[this.#entity]?.state;
    if (!state) return text[3];
    if (["unavailable","unknown","off"].includes(state)) return text[4];
    if (this.#preview) return text[2];
    return "";
  }

  #show(message) {
    this.#notice.style.cssText = "display:block;padding:16px;overflow-wrap:anywhere";
    this.#notice.textContent = message;
    if (!this.contains(this.#notice)) this.prepend(this.#notice);
  }

  #test;
  #deadline;
  #hass;
  #entity;
  #view;
  #helpers;
  #loading = false;
  #timer;
  #lastTime;
  #lastProgress;
  #delay = 20000;

  setConfig({ entity }) {
    if (entity && !/^camera\.[a-z0-9_]+$/.test(entity)) throw Error("Expected camera.entity_id");
    if (this.#entity === entity) return;
    this.#entity = entity;
    this.#delay = 20000;
    this.#view = undefined;
    this.replaceChildren();
    this.#resume();
  }

  set hass(value) {
    this.#hass = value;
    if (this.#view) {
      this.#view.hass = value;
      const message = this.#message();
      if (message) this.#show(message);
      else this.#notice.remove();
    }
    else this.#resume();
  }

  connectedCallback() {
    const start = Number(new URLSearchParams(location.search).get("btc_test"));
    if (Number.isSafeInteger(start) && start > 0 && start <= Date.now()) {
      this.#test ??= new DayTest(start);
      if (this.#test.end > Date.now()) {
        this.#deadline = setTimeout(this.#resume, this.#test.end - Date.now());
      }
    }
    document.addEventListener("visibilitychange", this.#resume);
    this.#resume();
  }

  disconnectedCallback() {
    clearTimeout(this.#deadline);
    this.#test?.record("detached");
    document.removeEventListener("visibilitychange", this.#resume);
    clearInterval(this.#timer);
    this.#timer = undefined;
  }

  #resume = () => {
    clearInterval(this.#timer);
    this.#timer = undefined;
    if (!this.isConnected) return;
    if (!this.#hass) return;
    if (this.#preview || !this.#entity) {
      this.#view = undefined;
      this.replaceChildren();
      this.#show(this.#message());
      return;
    }
    if (this.#test) {
      if (!this.contains(this.#test.panel)) this.append(this.#test.panel);
      if (this.#test.record(document.hidden ? "hidden" : "starting")) {
        this.#view?.remove();
        this.#view = undefined;
        return;
      }
    }
    if (document.hidden) return;
    if (!this.#view && this.#message()) {
      this.#show(this.#message());
      return;
    }
    this.#notice.remove();
    if (!this.#helpers) {
      if (this.#loading) return;
      this.#loading = true;
      window.loadCardHelpers().then((helpers) => {
        this.#loading = false;
        this.#helpers = helpers;
        this.#resume();
      }, () => {
        this.#loading = false;
        this.#show(labels(this.#hass)[7]);
      });
      return;
    }
    if (!this.#view) this.#mount();
    this.#lastTime = undefined;
    this.#lastProgress = performance.now();
    this.#timer = setInterval(() => this.#check(), 5000);
  };

  #mount() {
    const view = this.#helpers.createCardElement({
      type: "picture-entity",
      entity: this.#entity,
      camera_view: "live",
      show_name: true,
      show_state: false,
    });
    view.hass = this.#hass;
    this.#view = view;
    this.replaceChildren(view);
    if (this.#test) this.append(this.#test.panel);
  }

  #check() {
    if (this.#test && Date.now() >= this.#test.end) return this.#resume();
    const now = performance.now();
    const state = this.#hass.states[this.#entity]?.state;
    if (document.hidden || this.#hass.connected === false || !state ||
        state === "unavailable" || state === "unknown" || state === "off") {
      this.#test?.record(document.hidden ? "hidden" : "offline");
      this.#lastProgress = now;
      this.#lastTime = undefined;
      return;
    }
    const video = findVideo(this);
    if (video && video.readyState >= 2 && !video.error) {
      const previous = this.#lastTime;
      this.#lastTime = video.currentTime;
      // Respect a viewer pausing a loaded video.
      if (video.paused || (previous !== undefined && video.currentTime > previous)) {
        this.#test?.record(video.paused ? "paused" : "playing");
        this.#lastProgress = now;
        this.#delay = 20000;
        return;
      }
    }
    this.#test?.record(video?.error ? "errors" : "waiting");
    if (now - this.#lastProgress < this.#delay) return;
    this.#test?.record("remount");
    this.#lastProgress = now;
    this.#lastTime = undefined;
    this.#delay = Math.min(this.#delay * 2, 120000);
    this.#mount();
  }
}

if (!customElements.get("beltelecom-live-editor")) {
  customElements.define("beltelecom-live-editor", LiveEditor);
}
if (!customElements.get("beltelecom-live")) {
  customElements.define("beltelecom-live", BeltelecomLive);
}
const cards = window.customCards ??= [];
if (!cards.some(card => card.type === "beltelecom-live")) {
  cards.push({
    type: "beltelecom-live", name: "Beltelecom Live", preview: false,
    description: labels()[6],
    documentationURL: "https://github.com/aquahitt/ha-beltelecom-video",
  });
}
