"""Exercise the actual native select on narrow Chromium and WebKit viewports."""

from pathlib import Path

from playwright.sync_api import sync_playwright

CARD = Path(__file__).resolve().parents[1] / "custom_components/beltelecom_video/live-card.js"

with sync_playwright() as playwright:
    for engine in (playwright.chromium, playwright.webkit):
        browser = engine.launch()
        for width, height in [(320, 568), (390, 844), (402, 678), (412, 915), (844, 390)]:
            page = browser.new_page(
                viewport={"width": width, "height": height}, has_touch=True, is_mobile=True
            )
            page.set_content(
                '<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">'
            )
            page.add_script_tag(path=CARD)
            page.evaluate("""() => {
              const editor = customElements.get("beltelecom-live").getConfigElement();
              const camera = {attributes:{friendly_name:"Камера ".repeat(30)}};
              editor.hass = {language:"ru",states:{"camera.a":camera,"camera.b":camera}};
              editor.setConfig({entity:"camera.a"});
              editor.addEventListener("config-changed", e => window.choice=e.detail.config.entity);
              document.body.append(editor);
            }""")
            field = page.locator("select").first
            field.select_option("camera.b")
            field.focus()
            assert field.evaluate("""select => {
              const style = getComputedStyle(select);
              const options = select.options;
              return select.matches(":focus") && select.value === "camera.b"
                && options[1].text !== options[2].text
                && options[2].text.endsWith("camera.b")
                && options[2].text.includes("Камера ".repeat(29))
                && style.textOverflow === "ellipsis";
            }"""), (engine.name, width, "long camera labels")
            # Chromium forces overflow:visible on native selects. Safari needs
            # explicit clipping to contain the option text on iOS 18.
            if engine.name == "webkit":
                assert field.evaluate("s => getComputedStyle(s).overflowX === 'hidden'")
            box = field.bounding_box()
            assert page.evaluate(
                "choice==='camera.b' && document.documentElement.scrollWidth<=innerWidth"
            )
            assert box and box["height"] >= 48, (engine.name, width, box)
            page.evaluate("""() => {
              window.mounts = 0;
              window.loadCardHelpers = async () => ({createCardElement() {
                mounts++;
                const view = document.createElement('div');
                view.style.cssText = "display:block;aspect-ratio:16/9;background:green";
                return view;
              }});
              window.cam = document.createElement('beltelecom-live');
              cam.setConfig({entity:"camera.a"});
              cam.hass = {language:"ru",states:{"camera.a":{state:"idle"}}};
              document.body.append(cam);
              HTMLElement.prototype.requestFullscreen = () => Promise.reject(Error("denied"));
            }""")
            expand = page.get_by_role("button", name="Развернуть видео")
            expand.tap(timeout=1500)
            stage = page.locator(".stage")
            assert page.locator("dialog:modal").count() == 1
            page.get_by_role("button", name="Увеличить").tap()
            assert page.get_by_text("1.5×", exact=True).is_visible()
            stage.evaluate("""el => {
              const send = (type,id,x) => el.dispatchEvent(new PointerEvent(type,{
                pointerId:id,clientX:x,clientY:100,bubbles:true
              }));
              send("pointerdown",1,100);
              send("pointerdown",2,140);
              send("pointermove",2,300);
              send("pointerup",2,300);
              send("pointermove",1,50);
              send("pointercancel",1,50);
            }""")
            assert page.get_by_text("4×", exact=True).is_visible()
            assert "translate(" in page.locator(".image").evaluate("el=>el.style.transform")
            page.get_by_role("button", name="Сбросить масштаб").tap()
            assert page.get_by_text("1×", exact=True).is_visible()
            page.keyboard.press("Escape")
            expand.wait_for(state="visible", timeout=1500)
            assert page.evaluate(
                "mounts === 1 && document.documentElement.scrollWidth<=innerWidth"
            )
            expand.tap()
            page.evaluate("cam.hass={...cam.hass,connected:false}")
            assert page.locator("dialog:modal").count() == 0
            mode = page.locator("select.mode")
            mode.evaluate("""el => el.getRootNode().host.addEventListener(
                'config-changed', e => window.modeConfig = e.detail.config)""")
            mode.select_option("on_demand", timeout=1800)
            assert page.evaluate(
                "modeConfig.playback==='on_demand' && modeConfig.stop_in_background"
            )
            page.get_by_role("checkbox", name="Загружать снимок при открытии").uncheck()
            assert page.evaluate("modeConfig.auto_snapshot===false")
            page.get_by_role("checkbox", name="Останавливать в фоне").uncheck()
            assert page.evaluate(
                "!modeConfig.stop_in_background && modeConfig.entity==='camera.b'"
            )
            page.evaluate("""() => {
              window.snapshots = 0;
              window.config = {entity:"camera.a", playback:"on_demand"};
              window.demo = {language:"ru",states:{"camera.a":{state:"idle",attributes:{friendly_name:"Demo"}}},
                fetchWithAuth:async path=>{
                  if (path !== "/api/camera_proxy/camera.a") throw Error("unsafe path");
                  snapshots++;
                  return new Response('<svg xmlns="http://www.w3.org/2000/svg" width="64" height="36"/>',
                    {headers:{"Content-Type":"image/svg+xml"}});
                }};
              cam.setConfig(config);
              cam.hass = demo;
              cam.hass = demo;
            }""")
            start = page.get_by_role("button", name="Смотреть эфир")
            start.wait_for(timeout=1800)
            assert page.evaluate("mounts===1 && snapshots===1")
            assert page.locator("beltelecom-viewer").count() == 0
            page.get_by_role("button", name="Обновить снимок").tap(timeout=2200)
            assert page.evaluate("snapshots===2")
            snapshot_image = page.locator("beltelecom-live img")
            snapshot_image.wait_for(state="visible", timeout=2200)
            assert snapshot_image.evaluate("img=>img.naturalWidth===64")
            start.tap()
            expand.wait_for(timeout=2200)
            page.get_by_role("button", name="Остановить эфир").tap()
            assert page.evaluate("mounts===2 && snapshots===2")
            assert start.is_visible()
            page.evaluate("cam.hass={...demo,connected:false}")
            assert not start.is_visible()
            page.evaluate("cam.hass=demo")
            assert start.is_visible()
            page.evaluate("cam.setConfig({...config,auto_snapshot:false});cam.hass=demo")
            assert page.evaluate("snapshots===2 && mounts===2")
            assert start.is_visible()
            page.get_by_role("button", name="Обновить снимок").tap()
            assert page.evaluate("snapshots===3 && mounts===2")
            page.close()
        browser.close()
        print(engine.name, "OK")
