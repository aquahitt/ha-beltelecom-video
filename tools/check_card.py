"""Run with Playwright and Chromium. No HA connection or real camera required."""

import subprocess
import tempfile
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

CARD = Path(__file__).resolve().parents[1] / "custom_components/beltelecom_video/live-card.js"

with sync_playwright() as playwright, tempfile.TemporaryDirectory() as profile:
    process = subprocess.Popen(
        [
            playwright.chromium.executable_path,
            "--headless",
            "--remote-debugging-port=0",
            "--disable-background-networking",
            "--no-first-run",
            f"--user-data-dir={profile}",
        ],
        stderr=subprocess.DEVNULL,
    )
    try:
        port = Path(profile) / "DevToolsActivePort"
        for _ in range(100):
            if port.exists():
                break
            time.sleep(0.1)
        browser = playwright.chromium.connect_over_cdp(
            "http://127.0.0.1:" + port.read_text().splitlines()[0], no_defaults=True
        )
        context = browser.contexts[0]
        context.set_offline(True)
        page = context.new_page()
        page.clock.install()
        page.route(
            "http://localhost/**",
            lambda route: route.fulfill(content_type="text/html", body="<main></main>"),
        )
        page.goto("http://localhost/")
        page.evaluate("history.replaceState(null, '', '?btc_test=' + Date.now())")
        page.evaluate("""() => {
          window.mounts = 0;
          window.loadCardHelpers = async () => ({
            createCardElement(config) {
              if (config.type !== "picture-entity" || config.camera_view !== "live"
                  || config.entity !== "camera.demo") throw Error("wrong config");
              window.liveConfig = config;
              window.mounts++;
              const view = document.createElement("div");
              const video = document.createElement("video");
              const inactive = document.createElement("video");
              inactive.hidden = true;
              view.attachShadow({mode:"open"}).append(inactive, video);
              Object.defineProperties(video, {
                currentTime: {get: () => window.moving ? performance.now()/1000 : 0},
                readyState: {get: () => window.moving || window.manualPause ? 4 : 0},
                paused: {get: () => !window.moving}
              });
              return view;
            }
          });
          window.moving = true;
        }""")
        page.add_script_tag(path=CARD)
        page.evaluate("""async () => {
          const C = customElements.get("beltelecom-live");
          const config = {type:"custom:beltelecom-live", ...C.getStubConfig(), extra:42};
          const editor = await C.getConfigElement();
          const demo = {attributes:{friendly_name:"Demo"},state:"idle"};
          const hass = {language:"ru", states:{"camera.a":demo, "camera.b":demo, "light.c":demo}};
          const preview = new C();
          preview.preview = true;
          preview.setConfig(config);
          preview.hass = hass;
          editor.setConfig(config);
          editor.hass = hass;
          document.body.append(editor, preview);
          const input = editor.shadowRoot.querySelector("select");
          if (input.options.length !== 3 || input.value || input.options[1].text === input.options[2].text)
            throw Error("camera choices");
          let result;
          editor.addEventListener("config-changed", e => result = e.detail.config);
          input.value = "camera.b";
          input.dispatchEvent(new Event("change"));
          if (result.entity !== "camera.b" || result.extra !== 42 || config.entity)
            throw Error("invalid update");
          preview.setConfig(result);
          await Promise.resolve();
          if (window.mounts || window.customCards.filter(x=>x.type==="beltelecom-live").length !== 1)
            throw Error("preview should not start live");
          editor.remove();
          preview.remove();
        }""")
        page.evaluate("""() => {
          window.card = document.createElement("beltelecom-live");
          card.setConfig({entity:"camera.demo"});
          window.ha = card.hass = {language:"ru",connected:true, states: {"camera.demo": {state:"idle"}}};
          document.querySelector("main").append(card);
        }""")

        page.evaluate("""() => {
          if (liveConfig.show_state !== false || liveConfig.show_name !== false)
            throw Error("No HA overlay on the video");
          const checkNotice = (hass, expected) => {
            card.hass = hass;
            const notice = card.querySelector("ha-card")?.textContent;
            if (notice !== expected) throw Error("Unexpected camera notice");
          };
          checkNotice({...ha, connected:false}, "Нет связи с Home Assistant");
          checkNotice({...ha, states:{"camera.demo":{state:"unavailable"}}}, "Камера недоступна");
          checkNotice(ha, undefined);
          if (ha.states["camera.demo"].state !== "idle") throw Error("Entity state changed");
        }""")

        def check(seconds, expected):
            page.clock.run_for(seconds * 1000)
            actual = page.evaluate("mounts")
            assert actual == expected, (seconds, actual, expected)

        check(40, 1)
        page.evaluate("moving = false")
        other = context.new_page()
        other.bring_to_front()
        assert page.evaluate("document.hidden")
        check(90, 1)
        page.bring_to_front()
        assert not page.evaluate("document.hidden")
        check(10, 1)
        check(15, 2)
        check(25, 2)
        page.evaluate("moving = true")
        check(45, 2)
        page.evaluate("moving = false")
        page.evaluate("moving = false; manualPause = true")
        check(60, 2)
        page.evaluate("manualPause = false; ha.connected = false")
        check(90, 2)
        page.evaluate("ha.connected = true")
        check(25, 3)
        check(40, 4)
        check(80, 5)
        check(120, 6)
        check(120, 7)

        def report():
            return page.evaluate("JSON.parse(card.querySelector('pre').textContent)")

        stats = report()
        assert stats["remounts"] == 6 and stats["recoveries"] == 1
        assert stats["stalls"] == 2 and stats["paused"] >= 11
        assert stats["offline"] >= 17 and stats["hiddenSeconds"] >= 89
        assert "camera.demo" not in str(stats)
        page.evaluate("card.remove()")
        check(180, 7)
        page.evaluate("document.body.append(card)")
        # Detaching releases the player, even in unlimited live mode.
        assert page.evaluate("mounts") == 8
        assert report()["stalls"] == 2
        page.clock.fast_forward(86400000)
        assert report()["finished"] and report()["missingSeconds"] > 80000
        assert not page.evaluate("card.querySelector('div') !== null")
        page.evaluate("card.remove()")
        check(180, 8)
        page.evaluate("""() => {
          history.replaceState(null, '', '/');
          window.saver = document.createElement("beltelecom-live");
          saver.setConfig({entity:"camera.demo",stop_in_background:true});
          saver.hass = {...ha,fetchWithAuth:async () => new Response("",{status:503})};
          window.moving = true;
          document.body.append(saver);
        }""")
        check(1, 9)
        other.bring_to_front()
        check(15, 9)
        page.bring_to_front()
        check(1, 9)
        other.bring_to_front()
        check(32, 9)
        assert page.locator("beltelecom-viewer").count() == 0
        page.bring_to_front()
        check(1, 10)
        page.evaluate("moving = false; manualPause = true")
        other.bring_to_front()
        check(33, 10)
        page.bring_to_front()
        check(5, 10)
        assert page.locator("beltelecom-snapshot").count() == 1
        page.evaluate("""() => {
          moving = true; manualPause = false;
          saver.setConfig({entity:"camera.demo",playback:"on_demand"});
          saver.querySelector("beltelecom-snapshot").shadowRoot.querySelector(".play").click();
        }""")
        check(1, 11)
        other.bring_to_front()
        check(35, 11)
        page.bring_to_front()
        check(40, 11)
        assert page.locator("beltelecom-viewer").count() == 0
        assert page.get_by_text("Снимок недоступен").is_visible()
        page.evaluate("saver.remove()")
        # Real media clock, independent of the deterministic timer checks above.
        media = context.new_page()
        media.add_script_tag(path=CARD)
        media.evaluate("""() => {
          const canvas = document.createElement('canvas');
          const ctx = canvas.getContext('2d');
          setInterval(() => ctx.fillRect(0, 0, 8, 8), 100);
          window.mounts = 0;
          window.loadCardHelpers = async () => ({
            createCardElement() {
              window.mounts++;
              const root = document.createElement('div');
              const player = document.createElement('video');
              root.attachShadow({mode:'open'}).append(player);
              player.muted = player.autoplay = true;
              player.srcObject = canvas.captureStream(10);
              window.player = player;
              return root;
            }
          });
          const card = document.createElement('beltelecom-live');
          card.setConfig({entity:'camera.demo'});
          card.hass = {connected:true, states:{'camera.demo':{state:'idle'}}};
          document.body.append(card);
        }""")
        media.wait_for_function("player.currentTime > 1", timeout=8000)
        assert not media.locator("beltelecom-live pre").count()
        media.evaluate("window.original = player")
        media.locator(".toggle").click()
        media.locator("nav button").last.click()
        media.wait_for_function("player.currentTime > 2")
        assert media.locator("dialog:modal").count() == 1
        media.locator(".toggle").click()
        media.wait_for_function("!document.fullscreenElement")
        assert media.evaluate("player === original && mounts === 1 && !player.paused")
        other.bring_to_front()
        assert media.evaluate("document.hidden")
        media.evaluate("player.srcObject = null")
        page.wait_for_timeout(22000)
        assert media.evaluate("mounts === 1")
        media.bring_to_front()
        assert not media.evaluate("document.hidden")
        media.wait_for_function("mounts === 2 && player.currentTime > 1", timeout=32000)
        print("Foreground recovery OK", media.evaluate("[player.readyState, player.paused]"))
        browser.close()
    finally:
        process.terminate()
        try:
            process.wait(timeout=4)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
