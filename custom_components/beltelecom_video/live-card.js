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

class BeltelecomLive extends HTMLElement {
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
    if (!/^camera\.[a-z0-9_]+$/.test(entity)) throw Error("Expected camera.entity_id");
    if (this.#entity === entity) return;
    this.#entity = entity;
    this.#delay = 20000;
    this.#view = undefined;
    this.replaceChildren();
    this.#resume();
  }

  set hass(value) {
    this.#hass = value;
    if (this.#view) this.#view.hass = value;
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
    if (this.#test) {
      if (!this.contains(this.#test.panel)) this.append(this.#test.panel);
      if (this.#test.record(document.hidden ? "hidden" : "starting")) {
        this.#view?.remove();
        this.#view = undefined;
        return;
      }
    }
    if (document.hidden || !this.#entity || !this.#hass) return;
    if (!this.#helpers) {
      if (this.#loading) return;
      this.#loading = true;
      window.loadCardHelpers().then((helpers) => {
        this.#loading = false;
        this.#helpers = helpers;
        this.#resume();
      }, () => {
        this.#loading = false;
        this.textContent = "Home Assistant card helpers unavailable";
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

if (!customElements.get("beltelecom-live")) {
  customElements.define("beltelecom-live", BeltelecomLive);
}
