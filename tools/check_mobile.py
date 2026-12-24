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
            field = page.locator("select")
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
            page.close()
        browser.close()
        print(engine.name, "OK")
