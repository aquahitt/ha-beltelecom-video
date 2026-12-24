"""Exercise the actual native select on narrow Chromium and WebKit viewports."""

from pathlib import Path

from playwright.sync_api import sync_playwright

CARD = Path(__file__).resolve().parents[1] / "custom_components/beltelecom_video/live-card.js"

with sync_playwright() as playwright:
    for engine in (playwright.chromium, playwright.webkit):
        browser = engine.launch()
        for width, height in [(320, 568), (390, 844), (412, 915), (844, 390)]:
            page = browser.new_page(
                viewport={"width": width, "height": height}, has_touch=True, is_mobile=True
            )
            page.set_content(
                '<meta name="viewport" content="width=device-width,initial-scale=1">'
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
            field = page.locator("select")
            field.select_option("camera.b")
            box = field.bounding_box()
            assert page.evaluate("choice==='camera.b' && document.body.scrollWidth<=innerWidth")
            assert box and box["height"] >= 48, (engine.name, width, box)
            page.close()
        browser.close()
        print(engine.name, "OK")
