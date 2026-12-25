// Optional Lovelace wrapper. Only inspect media inside our own picture-entity.
// Native HLS can keep fetching segments after a video leaves the DOM.
function releaseVideo(root) {
  if (root.shadowRoot) releaseVideo(root.shadowRoot);
  for (const video of root.querySelectorAll("video")) {
    if (!video.hasAttribute("src") && !video.srcObject) continue;
    video.pause();
    video.srcObject = null;
    video.removeAttribute("src");
    video.load();
  }
  for (const node of root.querySelectorAll("*")) {
    if (node.shadowRoot) releaseVideo(node.shadowRoot);
  }
}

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

const durations = [0,30,60,180,300,900];
const timerStrings = {
  ru:["Завершать просмотр через","Без ограничения","с","мин","До остановки","Просмотр завершён по таймеру"],
  en:["Stop viewing after","No limit","s","min","Time remaining","Viewing timer ended"],
  be:["Спыняць прагляд праз","Без абмежавання","с","хв","Да спынення","Час прагляду скончыўся"],
};
function timerText(hass) {
  return timerStrings[hass?.language?.split("-")[0]] || timerStrings.en;
}

const playbackStrings = {
  ru:["Режим просмотра","Прямой эфир","По нажатию","Останавливать через 30 с в фоне",
    "Смотреть эфир","Остановить эфир","Обновить снимок","Загрузка снимка…","Снимок недоступен","Снимок получен",
    "Загружать снимок при открытии"],
  en:["Playback","Live","On demand","Stop after 30 s in the background",
    "Watch live","Stop live video","Refresh snapshot","Loading snapshot…","Snapshot unavailable","Snapshot received",
    "Load snapshot on open"],
  be:["Рэжым прагляду","Прамы эфір","Па націску","Спыняць праз 30 с у фоне",
    "Глядзець эфір","Спыніць эфір","Абнавіць здымак","Загрузка здымка…","Здымак недаступны","Здымак атрыманы",
    "Загружаць здымак пры адкрыцці"],
};

function playbackText(hass) {
  return playbackStrings[hass?.language?.split("-")[0]] || playbackStrings.en;
}

// A single authenticated HA snapshot, never an automatically refreshing picture card.
class SnapshotPanel extends HTMLElement {
  #image;
  #status;
  #refresh;
  #request;
  #url;
  #received;
  #ended = false;
  #entity;
  #hass;

  constructor() {
    super();
    const root = this.attachShadow({mode:"open"});
    root.innerHTML = `
      <style>
        :host([hidden]) { display:none }
        :host { display:block; position:relative; overflow:hidden; background:#18232d; color:white;
          aspect-ratio:16/9; min-height:158px; border-radius:var(--ha-card-border-radius,12px) }
        img { position:absolute; inset:0; width:100%; height:100%; object-fit:contain }
        button { border:0; cursor:pointer; color:inherit; min-height:44px; font:inherit;
          background:#101820ed; border-radius:24px; position:absolute; padding:0 16px }
        button:focus-visible { outline:3px solid #72caff }
        .play { top:50%; left:50%; transform:translate(-50%,-50%); white-space:nowrap }
        .refresh { top:6px; right:6px; font-size:24px; width:44px; padding:0 }
        .refresh:disabled { opacity:0.6 }
        small, strong { position:absolute; left:0; right:0; padding:10px 12px;
          overflow:hidden; white-space:nowrap; text-overflow:ellipsis }
        small { top:0; padding-right:56px; background:linear-gradient(#000c,transparent) }
        strong { bottom:0; background:linear-gradient(transparent,#000d) }
      </style>
      <img hidden alt=""><small role="status"></small><strong></strong>
      <button class="refresh" type="button">↻</button>
      <button class="play" type="button"></button>`;
    this.#status = root.querySelector("small");
    this.#image = root.querySelector("img");
    this.#refresh = root.querySelector(".refresh");
    this.#refresh.onclick = () => this.#load();
    root.querySelector(".play").onclick = () => this.dispatchEvent(new Event("watch"));
  }

  update(hass, entity, automatic, expired) {
    this.#hass = hass;
    this.#entity = entity;
    const text = playbackText(hass);
    this.shadowRoot.querySelector("strong").textContent = hass.states[entity]?.attributes?.friendly_name || entity;
    const play = this.shadowRoot.querySelector(".play");
    play.setAttribute("aria-label", text[4]);
    play.textContent = "▶  " + text[4];
    this.#refresh.title = text[6];
    this.#refresh.setAttribute("aria-label", text[6]);
    if (expired && !this.#ended && !this.#request) this.#status.textContent = timerText(hass)[5];
    if (!expired && this.#ended && this.#status.textContent === timerText(hass)[5]) {
      this.#status.textContent = "";
    }
    this.#ended = expired;
    if (automatic && !this.#received && !this.#request && !this.#status.textContent) this.#load();
  }

  async #load() {
    if (this.#request || document.hidden || !this.isConnected) return;
    const text = playbackText(this.#hass);
    const request = this.#request = new AbortController();
    const timeout = setTimeout(() => request.abort(), 15000);
    this.#refresh.disabled = true;
    this.#status.textContent = text[7];
    this.#image.hidden = true;
    this.#release();
    try {
      const response = await this.#hass.fetchWithAuth("/api/camera_proxy/" + this.#entity,
        {signal:request.signal, cache:"no-store"});
      if (!response.ok) throw Error();
      const blob = await response.blob();
      if (this.#request !== request) return;
      if (request.signal.aborted) throw Error();
      this.#url = URL.createObjectURL(blob);
      this.#image.src = this.#url;
      await this.#image.decode();
      if (this.#request !== request) return;
      this.#image.hidden = false;
      this.#received = new Date();
      this.#status.textContent = text[9] + " · " + this.#received.toLocaleTimeString();
    } catch {
      if (this.#request !== request) return;
      this.#release();
      this.#status.textContent = text[8];
    } finally {
      clearTimeout(timeout);
      if (this.#request === request) {
        this.#request = undefined;
        this.#refresh.disabled = false;
      }
    }
  }

  #release() {
    if (this.#url) URL.revokeObjectURL(this.#url);
    this.#url = undefined;
    this.#image.removeAttribute("src");
  }

  disconnectedCallback() {
    this.#request?.abort();
    this.#request = undefined;
    this.#release();
  }
}

if (!customElements.get("beltelecom-snapshot")) customElements.define("beltelecom-snapshot", SnapshotPanel);

const groupStrings = {
  ru:["Добавить камеру","Выше","Ниже","Убрать","Предыдущая камера","Следующая камера","Выбрать камеру","Последний кадр","Экономить трафик при пролистывании камер","Эфир сейчас"],
  en:["Add camera","Move up","Move down","Remove","Previous camera","Next camera","Select camera","Last frame","Save data while browsing cameras","Play now"],
  be:["Дадаць камеру","Вышэй","Ніжэй","Прыбраць","Папярэдняя камера","Наступная камера","Выбраць камеру","Апошні кадр","Эканоміць трафік пры пераключэнні камер","Эфір зараз"],
};
function groupText(hass) {
  return groupStrings[hass.language?.split("-")[0]] || groupStrings.en;
}

function cameraList(entity, extra = []) {
  if (!Array.isArray(extra) || (!entity && extra.length)) throw Error("Expected a primary camera");
  const ids = entity ? [entity, ...extra] : [];
  if (ids.some(id => typeof id !== "string" || !/^camera\.[a-z0-9_]+$/.test(id)))
    throw Error("Expected camera.entity_id");
  return [...new Set(ids)];
}

class CameraSwitcher extends HTMLElement {
  #select;
  #signature;

  constructor() {
    super();
    const root = this.attachShadow({mode:"open"});
    root.innerHTML = `<style>
      :host { display:grid; grid-template-columns:44px minmax(0,1fr) 44px; gap:6px;
        align-items:center; margin:6px 0; touch-action:pan-y pinch-zoom }
      button, select { height:44px; border:0; border-radius:12px; color:var(--primary-text-color,CanvasText);
        background:var(--secondary-background-color,Canvas); font:inherit; cursor:pointer }
      button { font-size:28px; line-height:1 }
      select { padding:0 8px; min-width:0; width:100%; text-overflow:ellipsis; overflow:hidden }
      :focus-visible { outline:2px solid var(--primary-color,Highlight) }
    </style><button type="button">‹</button><select></select><button type="button">›</button>`;
    this.#select = root.querySelector("select");
    root.querySelectorAll("button").forEach((button,i) => {
      button.onclick = () => this.step(i ? 1 : -1);
    });
    this.#select.onchange = () => this.#choose(this.#select.value);
  }

  #choose(id) {
    this.dispatchEvent(new CustomEvent("camera-change",{detail:id}));
  }

  step(delta) {
    const {options, selectedIndex} = this.#select;
    if (options.length) this.#choose(options[(selectedIndex+delta+options.length)%options.length].value);
  }

  update(hass, ids, current) {
    const text = groupText(hass);
    const names = ids.map(id => hass.states[id]?.attributes?.friendly_name || id);
    const signature = JSON.stringify([ids,names,text[6]]);
    if (this.#signature !== signature) {
      this.#signature = signature;
      this.shadowRoot.querySelectorAll("button").forEach((b,i) => {
        b.title = text[4+i];
        b.setAttribute("aria-label", b.title);
      });
      this.#select.setAttribute("aria-label", text[6]);
      this.#select.replaceChildren(...ids.map((id,i) => {
        const duplicate = names.indexOf(names[i]) !== names.lastIndexOf(names[i]);
        return new Option(`${i+1}/${ids.length} · ${names[i]}${duplicate ? " · "+id : ""}`,id);
      }));
    }
    this.#select.value = current;
  }
}

if (!customElements.get("beltelecom-switcher")) customElements.define("beltelecom-switcher",CameraSwitcher);

const presets = {
  eco: {playback:"on_demand", auto_stop_seconds:180, auto_snapshot:false,
    stop_in_background:true, background_seconds:5, stop_offscreen:true, monitor_mode:false},
  standard: {playback:"live", auto_stop_seconds:900, auto_snapshot:true,
    stop_in_background:true, background_seconds:30, stop_offscreen:true, monitor_mode:false},
  monitor: {playback:"live", auto_stop_seconds:0, auto_snapshot:false,
    stop_in_background:false, background_seconds:0, stop_offscreen:false, monitor_mode:true},
};
function settings(config) {
  if (config.profile === undefined) return config;
  if (!Object.hasOwn(presets,config.profile)) throw Error("Invalid viewing profile");
  const {profile,...rest} = config;
  return {...presets[profile],...rest};
}
const profileLabels = {
  ru:["Профиль","Свои настройки","Экономичный","Обычный","Монитор","Останавливать в фоне","Задержка остановки","Останавливать за пределами экрана","Скрывать управление поверх видео","Сразу"],
  be:["Профіль","Свае налады","Эканомны","Звычайны","Манітор","Спыняць у фоне","Затрымка спынення","Спыняць па-за экранам","Хаваць кіраванне паверх відэа","Адразу"],
  en:["Profile","Custom","Economy","Standard","Monitor","Stop in background","Stop delay","Stop when off screen","Auto-hide controls over video","Immediately"],
};

class LiveEditor extends HTMLElement {
  #config;
  #profile;
  #delay;
  #outside;
  #monitor;
  #hass;
  #choices;
  #add;
  #mode;
  #duration;
  #save;
  #saveSwitch;
  #auto;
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
      label + label, label:has(.mode) { margin-top:14px }
      .group div { display:grid; grid-template-columns:minmax(0,1fr) repeat(3,44px);
        align-items:center; gap:4px; margin-top:6px }
      .group span { overflow-wrap:anywhere }
      .group button { cursor:pointer; font-size:20px; height:44px; border-radius:10px;
        color:inherit; background:var(--secondary-background-color,Canvas); border:0 }
      .group button:disabled { opacity:.35; cursor:default }
      .add { margin-top:8px }
      label.setting[hidden] { display:none }
      label.setting { display:flex; align-items:center; min-height:44px }
    </style><label><span></span><select required></select></label>
    <div class="group"></div><select class="add"></select>
    <label><span class="profile-label"></span><select class="profile"></select></label>
    <label><span class="mode-label"></span><select class="mode"></select></label>
    <label><span class="duration-label"></span><select class="duration"></select></label>
    <label class="setting"><input class="save" type="checkbox"><span class="save-label"></span></label>
    <label class="setting"><input class="outside" type="checkbox"><span></span></label>
    <label><span class="delay-label"></span><select class="delay"></select></label>
    <label class="setting"><input class="monitor" type="checkbox"><span></span></label>
    <label class="setting"><input class="save-switch" type="checkbox"><span></span></label>
    <label class="setting"><input class="auto" type="checkbox"><span class="auto-label"></span></label>`;
    this.#profile = root.querySelector(".profile");
    this.#delay = root.querySelector(".delay");
    this.#outside = root.querySelector(".outside");
    this.#monitor = root.querySelector(".monitor");
    this.#add = root.querySelector(".add");
    this.#mode = root.querySelector(".mode");
    this.#duration = root.querySelector(".duration");
    this.#saveSwitch = root.querySelector(".save-switch");
    this.#save = root.querySelector(".save");
    this.#auto = root.querySelector(".auto");
    this.#select = root.querySelector("select");
    root.addEventListener("change", e => {
      if (e.target === this.#profile && this.#profile.value) {
        this.#emit({...this.#config,...presets[this.#profile.value]});
        return;
      }
      if (e.target === this.#mode) this.#save.checked = this.#mode.value === "on_demand";
      this.#auto.parentElement.hidden = this.#mode.value !== "on_demand";
      if (!this.#select.value) return;
      const ids = cameraList(this.#select.value,this.#config.additional_entities);
      if (e.target === this.#add && this.#add.value) ids.push(this.#add.value);
      this.#edit(ids);
    }, {capture:true});
  }

  #edit(ids) {
    const [entity,...additional_entities] = ids;
    const config = {...this.#config,entity,additional_entities,playback:this.#mode.value,
      stop_in_background:this.#save.checked,auto_snapshot:this.#auto.checked};
    if (this.#duration.value === "0" && !this.#monitor.checked) delete config.auto_stop_seconds;
    else config.auto_stop_seconds = Number(this.#duration.value);
    config.stop_offscreen = this.#outside.checked;
    config.monitor_mode = this.#monitor.checked;
    config.background_seconds = Number(this.#delay.value);
    if (!additional_entities.length) delete config.additional_entities;
    if (this.#saveSwitch.checked) delete config.save_on_switch;
    else config.save_on_switch = false;
    this.#emit(config);
  }

  #emit(config) {
    this.setConfig(config);
    this.dispatchEvent(new CustomEvent("config-changed", {
      bubbles:true, composed:true, detail:{config},
    }));
  }

  #renderGroup(ids, choices) {
    const text = groupText(this.#hass);
    const group = this.shadowRoot.querySelector(".group");
    const row = (id,i) => {
      const line = document.createElement("div");
      const label = document.createElement("span");
      const name = choices.find(pair => pair[0] === id)?.[1] || id;
      label.textContent = name === id ? id : name + " · " + id;
      line.append(label);
      ["↑","↓","×"].forEach((glyph,k) => {
        const b = document.createElement("button");
        b.type = "button";
        b.textContent = glyph;
        b.setAttribute("aria-label",text[k+1]+" · "+id);
        b.disabled = k === 1 && i === ids.length-1;
        b.onclick = () => {
          const next = ids.slice();
          if (k === 2) next.splice(i,1);
          else {
            const j = i + (k ? 1 : -1);
            [next[i],next[j]] = [next[j],next[i]];
          }
          this.#edit(next);
        };
        line.append(b);
      });
      return line;
    };
    group.replaceChildren(...ids.slice(1).map((id,i) => row(id,i+1)));
    const available = choices.filter(([id]) => !ids.includes(id) && this.#hass.states[id]);
    this.#add.hidden = !ids.length || !available.length;
    this.#add.setAttribute("aria-label",text[0]);
    const prompt = new Option("+ "+text[0],"");
    prompt.disabled = true;
    this.#add.replaceChildren(prompt,...available.map(([id,name]) =>
      new Option(name === id ? id : name+" · "+id,id)));
    this.#add.value = "";
  }

  setConfig(config) { this.#config = settings(config); this.#render(); }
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
    const ids = cameraList(selected,this.#config.additional_entities);
    const signature = JSON.stringify([text[0], text[1], choices,ids]);
    if (signature !== this.#choices) {
      this.#choices = signature;
      this.#renderGroup(ids,choices);
      this.shadowRoot.querySelector("span").textContent = text[0];
      const prompt = new Option(text[1], "");
      prompt.disabled = true;
      this.#select.replaceChildren(prompt, ...choices.filter(([id]) => !ids.slice(1).includes(id)).map(([id, name]) =>
        new Option(name === id ? id : name + " · " + id, id)));
    }
    const copy = playbackText(this.#hass);
    if (this.#mode.options[0]?.text !== copy[1]) {
      this.shadowRoot.querySelector(".mode-label").textContent = copy[0];
      const ui = profileLabels[this.#hass.language?.split("-")[0]] || profileLabels.en;
      this.shadowRoot.querySelector(".profile-label").textContent = ui[0];
      this.#profile.replaceChildren(...["",...Object.keys(presets)].map((key,i)=>new Option(ui[i+1],key)));
      this.#profile.options[0].disabled = true;
      this.shadowRoot.querySelector(".save-label").textContent = ui[5];
      this.shadowRoot.querySelector(".delay-label").textContent = ui[6];
      this.#outside.nextElementSibling.textContent = ui[7];
      this.#monitor.nextElementSibling.textContent = ui[8];
      this.#delay.replaceChildren(...[0,5,15,30,60].map(n=>new Option(n?n+" "+timerText(this.#hass)[2]:ui[9],String(n))));
      this.shadowRoot.querySelector(".auto-label").textContent = copy[10];
      const timer = timerText(this.#hass);
      this.shadowRoot.querySelector(".duration-label").textContent = timer[0];
      this.#duration.replaceChildren(...durations.map(sec=>new Option(
        !sec ? timer[1] : sec < 60 ? sec+" "+timer[2] : sec/60+" "+timer[3],String(sec))));
      this.#mode.replaceChildren(new Option(copy[1],"live"), new Option(copy[2],"on_demand"));
    }
    this.#profile.value = Object.keys(presets).find(key=>
      Object.entries(presets[key]).every(([k,v])=>this.#config[k]===v)) || "";
    this.#delay.value = String(this.#config.background_seconds ?? 30);
    this.#outside.checked = this.#config.stop_offscreen ?? false;
    this.#monitor.checked = this.#config.monitor_mode ?? false;
    this.#duration.value = String(this.#config.auto_stop_seconds ?? 0);
    this.#mode.value = this.#config.playback || "live";
    this.#save.checked = this.#config.stop_in_background ?? this.#mode.value === "on_demand";
    this.#delay.parentElement.hidden = !this.#outside.checked && !this.#save.checked;
    this.#saveSwitch.checked = this.#config.save_on_switch ?? true;
    this.#saveSwitch.parentElement.hidden = ids.length < 2 || this.#mode.value !== "live";
    this.#saveSwitch.nextElementSibling.textContent = groupText(this.#hass)[8];
    this.#auto.checked = this.#config.auto_snapshot ?? true;
    this.#auto.parentElement.hidden = this.#mode.value !== "on_demand";
    this.#select.value = selected;
  }
}

// Keep the HA element in the light DOM throughout expansion and zoom.
class LiveViewer extends HTMLElement {
  #dialog;
  #frame;
  #stage;
  #image;
  #controls;
  #open;
  #reset;
  #hide;
  #points = new Map();
  #scale = 1;
  #x = 0;
  #y = 0;
  #native = false;
  #resize = new ResizeObserver(() => this.#paint());

  constructor() {
    super();
    const root = this.attachShadow({mode:"open"});
    root.innerHTML = `
      <style>
        :host { display:block }
        dialog { position:relative; margin:0; padding:0; border:none; width:100%;
          max-width:none; max-height:none; background:transparent; color:inherit; overflow:visible }
        section { position:relative }
        button { font:600 22px system-ui; color:white; background:#13181ee6; border:0;
          min-width:44px; height:44px; border-radius:50%; cursor:pointer; padding:0 8px }
        button:focus-visible { outline:3px solid #73ceff; outline-offset:2px }
        .toggle { position:absolute; top:8px; right:8px; z-index:2; display:grid; place-items:center }
        .countdown { position:absolute; top:12px; left:50%; transform:translateX(-50%);
          z-index:2; padding:6px 12px; background:#13181ee6; color:white; border-radius:20px;
          font:600 14px system-ui; font-variant-numeric:tabular-nums; pointer-events:none }
        dialog:modal .countdown { top:calc(12px + env(safe-area-inset-top)) }
        .stop { position:absolute; z-index:2; top:8px; left:8px; width:44px }
        dialog:modal .stop { top:calc(8px + env(safe-area-inset-top)); left:calc(8px + env(safe-area-inset-left)) }
        nav { display:none }
        dialog:modal, dialog:modal section { position:fixed; inset:0; width:100%; height:100%;
          overflow:hidden; background:black; color:white }
        dialog:modal section { display:grid; place-items:center; grid-template-columns:minmax(0,1fr);
          grid-template-rows:minmax(0,1fr); touch-action:none; user-select:none; -webkit-user-select:none }
        dialog:modal .stage { width:100%; overflow:hidden; cursor:grab }
        dialog:modal .image { pointer-events:none }
        dialog:modal .toggle { top:calc(8px + env(safe-area-inset-top)); right:calc(8px + env(safe-area-inset-right)) }
        dialog:modal nav { display:flex; gap:4px; position:absolute; bottom:calc(12px + env(safe-area-inset-bottom));
          left:50%; transform:translateX(-50%); background:#13181ee6; padding:3px; border-radius:28px }
        nav button { background:none }
        .reset { font-size:16px; min-width:62px; border-radius:20px }
        .name { display:none }
        :host(:not([monitor])) dialog:not(:modal) section {
          display:flex; flex-wrap:wrap; align-items:center; gap:4px; background:var(--ha-card-background,var(--card-background-color,Canvas));
          border-radius:var(--ha-card-border-radius,12px); overflow:hidden; padding-bottom:4px }
        :host(:not([monitor])) dialog:not(:modal) .stage { flex:0 0 100%; min-width:0 }
        :host(:not([monitor])) dialog:not(:modal) .name {
          display:block; flex:1; min-width:0; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;
          margin-left:12px; font-weight:500; color:var(--primary-text-color,CanvasText) }
        :host(:not([monitor])) dialog:not(:modal) :is(.stop,.toggle,.countdown) {
          position:static; transform:none; background:transparent; color:var(--primary-text-color,CanvasText) }
        :host(:not([monitor])) dialog:not(:modal) .toggle { order:3; margin-right:4px }
        :host(:not([monitor])) dialog:not(:modal) .stop { order:2 }
        :host(:not([monitor])) dialog:not(:modal) .countdown { padding:0 4px }
        .quiet .countdown { opacity:0 }
        .quiet button:not(:focus-visible) { opacity:0; pointer-events:none }
        .quiet nav:not(:has(:focus-visible)) { opacity:0; pointer-events:none }
      </style>
      <dialog open><section>
        <div class="stage"><div class="image"><slot></slot></div></div>
        <span class="name"></span><button class="toggle" type="button"></button>
        <nav><button type="button">−</button><button type="button" class="reset" aria-live="polite">1×</button>
          <button type="button">+</button></nav>
      </section></dialog>`;
    this.#dialog = root.querySelector("dialog");
    this.#frame = root.querySelector("section");
    this.#stage = root.querySelector(".stage");
    this.#image = root.querySelector(".image");
    this.#controls = [...root.querySelectorAll("button")];
    [this.#open,,this.#reset] = this.#controls;
    this.#open.onclick = () => this.#expanded ? this.close() : this.#expand();
    this.#controls[1].onclick = () => this.#zoom(this.#scale - 0.5);
    this.#reset.onclick = () => this.#zoom(1);
    this.#controls[3].onclick = () => this.#zoom(this.#scale + 0.5);
    this.#dialog.oncancel = e => { e.preventDefault(); this.close(); };
    this.#frame.onfullscreenchange = () => {
      if (root.fullscreenElement === this.#frame) this.#native = true;
      else if (this.#native) this.close();
    };
    this.#frame.addEventListener("pointerdown", () => {
      if (this.hasAttribute("monitor") && !this.#expanded) this.#wake();
    },true);
    this.#frame.onfocusin = () => { if (this.#expanded || this.hasAttribute("monitor")) this.#wake(); };
    this.#frame.onkeydown = e => {
      if (!this.#expanded) return;
      this.#wake();
      const actions = {Escape:()=>this.close(), "+":()=>this.#zoom(this.#scale+0.5),
        "-":()=>this.#zoom(this.#scale-0.5), "0":()=>this.#zoom(1)};
      if (Object.hasOwn(actions,e.key) && !e.ctrlKey && !e.metaKey) {
        e.preventDefault();
        e.stopPropagation();
        actions[e.key]();
      }
    };
    this.#frame.onpointerdown = e => {
      if (!this.#expanded) return;
      this.#wake();
      if (e.target.closest("button,nav") || e.button !== 0 || this.#points.size >= 2) return;
      if (e.isTrusted)
        this.#frame.setPointerCapture(e.pointerId);
      this.#points.set(e.pointerId, e);
    };
    this.#frame.onpointermove = e => {
      if (!this.#expanded) {
        if (this.hasAttribute("monitor")) this.#wake();
        return;
      }
      if (e.pointerType === "mouse") this.#wake();
      const old = this.#points.get(e.pointerId);
      if (!old) return;
      this.#points.delete(e.pointerId);
      const other = this.#points.values().next().value;
      this.#points.set(e.pointerId, e);
      const dx = e.clientX - old.clientX, dy = e.clientY - old.clientY;
      if (!other) {
        this.#x += dx;
        this.#y += dy;
        this.#paint();
        return;
      }
      const distance = p => Math.hypot(p.clientX-other.clientX, p.clientY-other.clientY);
      const box = this.#stage.getBoundingClientRect();
      const x = (other.clientX+old.clientX-box.left-box.right)/2;
      const y = (other.clientY+old.clientY-box.top-box.bottom)/2;
      this.#zoom(this.#scale * distance(e)/Math.max(1,distance(old)), x, y, dx/2, dy/2);
    };
    this.#frame.onpointerup = this.#frame.onpointercancel = this.#frame.onlostpointercapture =
      e => this.#points.delete(e.pointerId);
  }

  set caption(value) {
    const name = this.shadowRoot.querySelector(".name");
    if (name.textContent !== value) name.textContent = name.title = value;
  }

  set monitor(value) {
    this.toggleAttribute("monitor",value);
    this.#frame.classList.toggle("quiet",value);
  }

  countdown(seconds,label) {
    let badge = this.shadowRoot.querySelector(".countdown");
    if (!seconds) { badge?.remove(); return; }
    if (!badge) {
      badge = document.createElement("span");
      badge.className = "countdown";
      badge.setAttribute("role","timer");
      this.#frame.append(badge);
    }
    badge.setAttribute("aria-label",label);
    badge.textContent = Math.floor(seconds/60)+":"+String(seconds%60).padStart(2,"0");
  }

  set stopLabel(label) {
    let button = this.shadowRoot.querySelector(".stop");
    if (!label) { button?.remove(); return; }
    if (!button) {
      button = document.createElement("button");
      button.className = "stop";
      button.type = "button";
      button.textContent = "■";
      button.onclick = () => this.dispatchEvent(new Event("stop-live"));
      this.#frame.append(button);
    }
    button.title = label;
    button.setAttribute("aria-label", label);
  }

  get expanded() { return this.#expanded; }

  get #expanded() { return this.#dialog.matches(":modal"); }

  set language(lang) {
    const names = {
      ru:["Развернуть видео","Уменьшить","Сбросить масштаб","Увеличить","Закрыть"],
      be:["Разгарнуць відэа","Паменшыць","Скінуць маштаб","Павялічыць","Закрыць"],
      en:["Expand video","Zoom out","Reset zoom","Zoom in","Close"],
    };
    const text = names[lang?.split("-")[0]] || names.en;
    this.#controls.forEach((button,i) => {
      button.title = text[!i && this.#expanded ? 4 : i];
      button.setAttribute("aria-label", button.title);
    });
    this.#open.innerHTML = this.#expanded ? "×" :
      '<svg width="24" height="24" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 9V4H9 M15 4H20V9 M20 15V20H15 M9 20H4V15" fill="none" stroke="currentColor" stroke-width="2"/></svg>';
    this.lang = lang || "en";
  }

  #wake() {
    clearTimeout(this.#hide);
    this.#frame.classList.remove("quiet");
    this.#hide = setTimeout(() => this.#frame.classList.add("quiet"), 3000);
  }

  #expand() {
    this.#dialog.removeAttribute("open");
    this.#dialog.showModal();
    this.language = this.lang;
    this.#wake();
    this.#resize.observe(this.#frame);
    this.#resize.observe(this.#image);
    this.#paint();
    // Safari can restrict fullscreen to video. The modal remains usable there.
    // A width change can rebuild the Lovelace grid, detaching the active player.
    // In a split window keep the modal at the current viewport size.
    // Android can round the viewport down by one CSS pixel.
    if (window.innerWidth + 1 >= screen.width && document.fullscreenEnabled && this.#frame.requestFullscreen)
      this.#frame.requestFullscreen().catch(() => {});
  }

  #zoom(scale, x=0, y=0, dx=0, dy=0) {
    const next = Math.min(4, Math.max(1, scale));
    this.#x = x + dx + (this.#x-x)*next/this.#scale;
    this.#y = y + dy + (this.#y-y)*next/this.#scale;
    this.#scale = next;
    this.#reset.textContent = Number(next.toFixed(2)) + "×";
    this.#paint();
  }

  #paint() {
    if (!this.#expanded) return;
    const stage = this.#stage;
    const ratio = this.#image.offsetHeight / stage.clientWidth;
    if (ratio > 0 && Number.isFinite(ratio))
      stage.style.width = Math.min(this.#frame.clientWidth, this.#frame.clientHeight/ratio) + "px";
    const clamp = (v,size) => Math.sign(v)*Math.min(Math.abs(v),size*(this.#scale-1)/2);
    this.#x = clamp(this.#x,stage.clientWidth);
    this.#y = clamp(this.#y,stage.clientHeight);
    this.#image.style.transform = `translate(${this.#x}px,${this.#y}px) scale(${this.#scale})`;
  }

  close() {
    if (!this.#expanded && !this.#native) {
      clearTimeout(this.#hide);
      this.#frame.classList.toggle("quiet",this.hasAttribute("monitor"));
      return;
    }
    clearTimeout(this.#hide);
    this.#hide = undefined;
    this.#resize.disconnect();
    this.#points.clear();
    this.#native = false;
    if (this.shadowRoot.fullscreenElement === this.#frame) document.exitFullscreen().catch(()=>{});
    this.#frame.classList.remove("quiet");
    this.#dialog.close();
    this.#dialog.open = true;
    this.#stage.style.width = "";
    this.#image.style.transform = "";
    this.#scale = 1;
    this.#x = this.#y = 0;
    this.#reset.textContent = "1×";
    this.language = this.lang;
    if (this.isConnected) this.#open.focus({preventScroll:true});
    if (this.hasAttribute("monitor")) this.#wake();
  }

  disconnectedCallback() { this.close(); }
}

if (!customElements.get("beltelecom-viewer")) customElements.define("beltelecom-viewer", LiveViewer);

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
    if (!this.contains(this.#notice)) this.#insert(this.#notice);
  }

  #test;
  #deadline;
  #hass;
  #entity;
  #view;
  #viewer = document.createElement('beltelecom-viewer');
  #helpers;
  #loading = false;
  #timer;
  #lastTime;
  #lastProgress;
  #delay = 20000;

  #demand = false;
  #saving = false;
  #autoSnapshot = true;
  #waiting = false;
  #manual = false;
  #poster;
  #background;
  #hiddenAt;
  #wasPaused = false;

  #drop() {
    clearInterval(this.#timer);
    this.#timer = undefined;
    if (this.#view) releaseVideo(this.#view);
    this.#viewer.remove();
    this.#viewer.replaceChildren();
    this.#view = undefined;
  }

  #limit = 0;
  #until;
  #tick;
  #expired = false;

  #cancelLimit() {
    clearTimeout(this.#tick);
    this.#until = undefined;
    this.#viewer.countdown(0);
  }

  // One deadline per viewing session, independent of player recovery and tab throttling.
  #updateLimit = () => {
    clearTimeout(this.#tick);
    if (this.#until === undefined) return;
    const left = this.#until - Date.now();
    if (left <= 0) {
      this.#expired = true;
      this.#stop();
      return;
    }
    const seconds = Math.ceil(left/1000);
    this.#viewer.countdown(seconds,timerText(this.#hass)[4]);
    this.#tick = setTimeout(this.#updateLimit,left-(seconds-1)*1000);
  };

  #stop = () => {
    this.#record("stop",this.#expired ? "timer" : "manual");
    this.#cancelLimit();
    clearTimeout(this.#switchTimer);
    this.#switchTimer = undefined;
    clearTimeout(this.#background);
    this.#hiddenAt = undefined;
    this.#waiting = true;
    this.#drop();
    this.#resume();
  };

  #away = false;
  #offscreen = false;
  #outside = false;
  #space = document.createElement("div");
  #grace = 30000;
  #observer;
  #history = [];

  #record(action,reason) {
    this.#history.push({action,reason,time:Date.now()});
    if (this.#history.length > 20) this.#history.shift();
  }

  get playbackDiagnostics() { return this.#history.map(item=>({...item})); }

  #observe() {
    this.#observer?.disconnect();
    this.#observer = undefined;
    this.#outside = false;
    if (!this.isConnected || !this.#offscreen || !window.IntersectionObserver) return;
    this.#observer = new IntersectionObserver(([entry],observer) => {
      if (observer !== this.#observer || !this.isConnected) return;
      this.#outside = !entry.isIntersecting;
      this.#visibility();
    });
    if (getComputedStyle(this).display === "inline") this.style.display = "block";
    this.#observer.observe(this);
  }

  #pageHide = () => {
    this.#away = true;
    clearTimeout(this.#background);
    this.#hiddenAt = undefined;
    this.#suspend("pagehide");
  };

  #pageShow = () => {
    this.#away = false;
    this.#visibility();
  };

  #blocked() {
    return this.#outside && !this.#viewer.expanded;
  }

  #visibility = () => {
    clearTimeout(this.#background);
    if (this.#until !== undefined) this.#updateLimit();
    const hidden = this.#saving && document.hidden;
    const outside = this.#blocked();
    if (this.#view && (hidden || outside)) {
      if (this.#hiddenAt === undefined) {
        this.#hiddenAt = Date.now();
        const video = findVideo(this);
        this.#wasPaused = !!(video?.paused && video.readyState >= 2);
      }
      const left = this.#grace - (Date.now() - this.#hiddenAt);
      const stop = () => this.#suspend(hidden ? "background" : "offscreen");
      if (left <= 0) stop();
      else this.#background = setTimeout(stop,left);
    } else if (this.#hiddenAt !== undefined && Date.now()-this.#hiddenAt >= this.#grace) {
      this.#suspend("visibility");
    } else this.#hiddenAt = undefined;
    this.#resume();
  };

  #suspend(reason) {
    this.#hiddenAt = undefined;
    if (!this.#view) return;
    if (this.#offscreen && reason === "offscreen") {
      // Keep the scroll position stable while the video is detached.
      this.#space.style.height = this.#viewer.offsetHeight+"px";
      this.#space.setAttribute("aria-hidden","true");
      this.#viewer.before(this.#space);
    }
    this.#record("stop",reason);
    this.#waiting = this.#demand || this.#wasPaused;
    this.#wasPaused = false;
    if (this.#waiting) this.#cancelLimit();
    this.#drop();
  }

  #standby() {
    if (!this.#poster) {
      this.#poster = document.createElement("beltelecom-snapshot");
      this.#poster.addEventListener("watch", e => {
        if (e.target !== this.#poster) return;
        this.#expired = false;
        this.#waiting = false;
        this.#manual = true;
        this.#poster.hidden = true;
        this.#resume();
      });
      this.#insert(this.#poster);
    }
    this.#poster.hidden = false;
    this.#poster.update(this.#hass, this.#entity, this.#demand && this.#autoSnapshot,this.#expired);
  }

  #ids = [];
  #switcher = document.createElement("beltelecom-switcher");
  #touch;
  #switchTimer;
  #saveOnSwitch = true;
  #lastSwitch = -Infinity;
  #switchCount = 0;
  #frames = new Map();

  #rememberFrame() {
    if (!this.#view || this.#demand || this.#message()) return;
    const video = findVideo(this.#viewer);
    if (!video?.videoWidth || !video.videoHeight || video.readyState < 2) return;
    const frame = document.createElement("canvas");
    frame.width = Math.min(480,video.videoWidth);
    frame.height = Math.min(480,Math.round(frame.width*video.videoHeight/video.videoWidth));
    try {
      frame.getContext("2d").drawImage(video,0,0,frame.width,frame.height);
    } catch { return; } // Some mobile players do not allow frame capture.
    this.#frames.delete(this.#entity);
    this.#frames.set(this.#entity,{frame,time:performance.now()});
    if (this.#frames.size > 4) this.#frames.delete(this.#frames.keys().next().value);
  }

  #switchPreview(delay) {
    const cached = this.#frames.get(this.#entity);
    const showFrame = cached && performance.now()-cached.time < 30000;
    this.#show("");
    this.#notice.style.cssText = "display:grid;place-items:center;aspect-ratio:16/9;background:#17202a;color:white;overflow:hidden";
    if (showFrame) {
      cached.frame.style.cssText = "grid-area:1/1;width:100%;height:100%;object-fit:contain;min-height:0";
      this.#notice.append(cached.frame);
    }
    const label = document.createElement("span");
    label.style.cssText = "grid-area:1/1;z-index:1;padding:6px 12px;background:#000a;border-radius:12px";
    label.textContent = showFrame ? groupText(this.#hass)[7]+" …" : "…";
    this.#notice.append(label);
    if (delay <= 1500) return;
    const button = document.createElement("button");
    button.type = "button";
    button.className = "watch-now";
    button.textContent = groupText(this.#hass)[9];
    button.style.cssText = "font:inherit;cursor:pointer;border:none;border-radius:22px;min-height:44px;padding:0 18px;background:white;color:#17202a";
    button.onclick = () => {
      if (!this.contains(button) || this.#switchTimer === undefined) return;
      clearTimeout(this.#switchTimer);
      this.#switchTimer = undefined;
      this.#switchCount = 0;
      this.#lastSwitch = -Infinity;
      this.#resume();
    };
    label.style.cssText += ";display:grid;gap:8px;text-align:center";
    if (!showFrame) label.textContent = "";
    label.append(button);
    if (!matchMedia("(prefers-reduced-motion: reduce)").matches) {
      const line = document.createElement("span");
      line.style.cssText = "height:3px;border-radius:2px;background:white;transform-origin:left";
      label.append(line);
      line.animate?.([{transform:"scaleX(0)"},{transform:"scaleX(1)"}],{duration:delay,fill:"forwards"});
    }
  }

  #clearSwitchHistory() {
    this.#switchCount = 0;
    this.#lastSwitch = -Infinity;
    this.#frames.clear();
    this.#notice.replaceChildren();
  }

  constructor() {
    super();
    this.#switcher.addEventListener("camera-change", e => this.#activate(e.detail));
    this.addEventListener("touchstart", e => {
      this.#touch = this.#ids.length > 1 && e.touches.length === 1 &&
        !this.#viewer.expanded && !e.composedPath().some(n => n instanceof HTMLButtonElement ||
          n instanceof HTMLSelectElement) ? e.touches[0] : undefined;
    }, {passive:true,capture:true});
    this.addEventListener("touchcancel", () => { this.#touch = undefined; });
    this.addEventListener("touchend", e => {
      const start = this.#touch;
      this.#touch = undefined;
      if (!start || e.touches.length || this.#viewer.expanded) return;
      const end = e.changedTouches[0];
      const dx = end.clientX-start.clientX, dy = end.clientY-start.clientY;
      if (Math.abs(dx) < 60 || Math.abs(dx) < Math.abs(dy)*2) return;
      if (e.cancelable) e.preventDefault();
      e.stopPropagation();
      this.#switcher.step(dx < 0 ? 1 : -1);
    }, {passive:false,capture:true});
  }

  #navigation() {
    if (this.#ids.length < 2 || this.#preview || !this.#hass || this.#test?.data.finished) {
      this.#switcher.remove();
      return;
    }
    this.#switcher.update(this.#hass, this.#ids, this.#entity);
    if (!this.contains(this.#switcher)) this.prepend(this.#switcher);
  }

  #insert(content) {
    if (this.contains(this.#switcher)) this.#switcher.after(content);
    else this.prepend(content);
  }

  #activate(id) {
    if (id === this.#entity || !this.#ids.includes(id)) return;
    const now = performance.now();
    const gap = now-this.#lastSwitch;
    this.#switchCount = gap <= 5300 ? this.#switchCount+1 : 1;
    // Keep isolated switches responsive. After two short visits, allow the
    // next selection to supersede this one before HA opens another stream.
    let delay = this.#switchTimer !== undefined || gap < 1400 ? 1500 : 220;
    if (this.#saveOnSwitch && !this.#demand && this.#switchCount >= 3 && gap >= 1400) {
      delay = Math.min(5500, Math.round(gap)+500);
    }
    this.#lastSwitch = now;
    this.#rememberFrame();
    this.#resetCamera(id);
    this.#navigation();
    // Coalesce rapid taps before asking HA for the final selection.
    if (this.#message()) {
      this.#switchCount = 0;
      this.#resume();
      return;
    }
    this.#switchPreview(delay);
    this.#switchTimer = setTimeout(() => {
      this.#switchTimer = undefined;
      if (delay >= 1500) this.#switchCount = 0;
      this.#resume();
    }, delay);
  }

  #resetCamera(id) {
    clearTimeout(this.#switchTimer);
    this.#switchTimer = undefined;
    clearTimeout(this.#background);
    this.#hiddenAt = undefined;
    this.#wasPaused = false;
    this.#touch = undefined;
    this.#space.remove();
    this.#drop();
    this.#poster?.remove();
    this.#poster = undefined;
    this.#notice.remove();
    if (this.#demand) this.#expired = false;
    this.#waiting = this.#demand || this.#expired;
    if (this.#demand) this.#cancelLimit();
    this.#entity = id;
    this.#delay = 20000;
  }

  setConfig(config) {
    const {background_seconds=30,stop_offscreen=false,monitor_mode=false,entity, additional_entities=[], playback="live", auto_stop_seconds=0, auto_snapshot=true, save_on_switch=true, stop_in_background=playback==="on_demand"} = settings(config);
    if (![0,5,15,30,60].includes(background_seconds) || typeof stop_offscreen !== "boolean" ||
        typeof monitor_mode !== "boolean") throw Error("Invalid visibility options");
    if (!durations.includes(auto_stop_seconds) || !["live","on_demand"].includes(playback) || typeof stop_in_background !== "boolean" ||
        typeof auto_snapshot !== "boolean" || typeof save_on_switch !== "boolean")
      throw Error("Invalid playback options");
    const ids = cameraList(entity,additional_entities);
    if (this.#grace===background_seconds*1000 && this.#offscreen===stop_offscreen &&
        this.#viewer.hasAttribute("monitor")===monitor_mode && this.#limit === auto_stop_seconds && JSON.stringify(this.#ids) === JSON.stringify(ids) && this.#demand === (playback==="on_demand") &&
        this.#saveOnSwitch === save_on_switch && this.#saving === stop_in_background && this.#autoSnapshot === auto_snapshot) return;
    this.#clearSwitchHistory();
    this.#cancelLimit();
    this.#expired = false;
    this.#grace = background_seconds*1000;
    this.#offscreen = stop_offscreen;
    this.#viewer.monitor = monitor_mode;
    this.#observe();
    this.#limit = auto_stop_seconds;
    this.#ids = ids;
    this.#saveOnSwitch = save_on_switch;
    this.#saving = stop_in_background;
    this.#autoSnapshot = auto_snapshot;
    this.#demand = playback === "on_demand";
    this.#resetCamera(entity);
    this.#resume();
  }

  set hass(value) {
    const userChanged = this.#hass && this.#hass.user?.id !== value.user?.id;
    this.#hass = value;
    if (userChanged) this.#clearSwitchHistory();
    if (this.#switchTimer !== undefined && (userChanged || this.#message())) {
      clearTimeout(this.#switchTimer);
      this.#switchTimer = undefined;
    }
    if (this.#view) {
      this.#navigation();
      this.#view.hass = value;
      this.#viewer.caption = value.states?.[this.#entity]?.attributes?.friendly_name || this.#entity;
      if (this.#viewer.lang !== value.language) this.#viewer.language = value.language;
      const message = this.#message();
      if (message) { this.#viewer.close(); this.#show(message); }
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
    this.#viewer.addEventListener("stop-live", this.#stop);
    this.#away = false;
    this.#observe();
    window.addEventListener("pagehide",this.#pageHide);
    window.addEventListener("pageshow",this.#pageShow);
    document.addEventListener("visibilitychange", this.#visibility);
    this.#resume();
  }

  disconnectedCallback() {
    clearTimeout(this.#deadline);
    this.#cancelLimit();
    this.#clearSwitchHistory();
    clearTimeout(this.#switchTimer);
    this.#switchTimer = undefined;
    this.#test?.record("detached");
    clearTimeout(this.#background);
    this.#hiddenAt = undefined;
    this.#poster?.remove();
    this.#poster = undefined;
    this.#notice.remove();
    this.#observer?.disconnect();
    this.#space.remove();
    window.removeEventListener("pagehide",this.#pageHide);
    window.removeEventListener("pageshow",this.#pageShow);
    this.#waiting = this.#demand || this.#waiting;
    this.#drop();
    this.#viewer.removeEventListener("stop-live", this.#stop);
    document.removeEventListener("visibilitychange", this.#visibility);
    clearInterval(this.#timer);
    this.#timer = undefined;
  }

  #resume = () => {
    clearInterval(this.#timer);
    this.#timer = undefined;
    if (!this.isConnected) return;
    if (!this.#hass || this.#away) return;
    if (this.#until !== undefined && Date.now() >= this.#until) return this.#updateLimit();
    if (this.#preview || !this.#entity) {
      this.#cancelLimit();
      this.#poster = undefined;
      this.#drop();
      this.replaceChildren();
      this.#show(this.#message());
      return;
    }
    if (this.#test) {
      if (!this.contains(this.#test.panel)) this.append(this.#test.panel);
      if (this.#test.record(document.hidden ? "hidden" : "starting")) {
        this.#cancelLimit();
        this.#switcher.remove();
        this.#poster?.remove();
        this.#poster = undefined;
        this.#drop();
        return;
      }
    }
    this.#navigation();
    if (document.hidden || this.#switchTimer !== undefined) return;
    if (!this.#view && this.#message()) {
      if (this.#poster) this.#poster.hidden = true;
      this.#show(this.#message());
      return;
    }
    this.#notice.remove();
    if (this.#blocked()) return;
    this.#space.remove();
    if (this.#waiting) { this.#standby(); return; }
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
    this.#record("start",this.#view ? "recovery" : this.#manual ? "manual" : "live");
    this.#manual = false;
    if (this.#view) releaseVideo(this.#view);
    const view = this.#helpers.createCardElement({
      type: "picture-entity",
      entity: this.#entity,
      camera_view: "live",
      show_name: false,
      show_state: false,
    });
    view.hass = this.#hass;
    this.#view = view;
    this.#viewer.replaceChildren(view);
    this.#viewer.caption = this.#hass.states[this.#entity]?.attributes?.friendly_name || this.#entity;
    this.#viewer.language = this.#hass.language;
    if (this.#limit && this.#until === undefined) {
      this.#until = Date.now() + this.#limit * 1000;
      this.#updateLimit();
    }
    this.#viewer.stopLabel = this.#demand || this.#limit ? playbackText(this.#hass)[5] : "";
    if (!this.contains(this.#viewer)) this.#insert(this.#viewer);
    if (this.#test) this.append(this.#test.panel);
  }

  #check() {
    if (this.#test && Date.now() >= this.#test.end) return this.#resume();
    const now = performance.now();
    const state = this.#hass.states[this.#entity]?.state;
    if (document.hidden || this.#blocked() || this.#hass.connected === false || !state ||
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
