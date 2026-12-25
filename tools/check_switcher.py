"""Exercise the multi-camera fixture with no provider access."""

from pathlib import Path

from playwright.sync_api import sync_playwright

fixture = Path(__file__).with_suffix(".html").resolve().as_uri()
with sync_playwright() as playwright:
    for engine in (playwright.chromium, playwright.webkit):
        browser = engine.launch()
        page = browser.new_page(
            viewport={"width": 320, "height": 640}, is_mobile=True, has_touch=True
        )
        page.goto(fixture)
        page.wait_for_function(
            "!document.querySelector('output').textContent.startsWith('Testing')", timeout=32000
        )
        status = page.locator("output").inner_text()
        print(engine.name, status, flush=True)
        assert status.startswith("PASS")
        page.get_by_role("button", name="Следующая камера").tap()
        page.get_by_text("camera.b", exact=True).wait_for(timeout=3000)
        page.get_by_role("button", name="Предыдущая камера").tap()
        page.get_by_text("camera.a", exact=True).wait_for(timeout=3000)
        if engine.name == "chromium":
            # Use a local solid-color frame so a wrong-camera preview is detectable.
            page.evaluate("""async () => {
              const source = document.createElement("canvas");
              const ctx = source.getContext("2d");
              const v = document.createElement("video");
              v.muted = true;
              v.srcObject = source.captureStream(5);
              document.querySelector("test-feed").append(v);
              ctx.fillStyle = "#00ff00";
              ctx.fillRect(0, 0, source.width, source.height);
              await v.play();
            }""")
            page.get_by_role("button", name="Следующая камера").tap()
            still = page.locator("beltelecom-live ha-card canvas")
            assert still.count() == 0
            page.get_by_role("button", name="Предыдущая камера").tap()
            assert still.evaluate("c => c.getContext('2d').getImageData(8,8,1,1).data[1]") > 240
            assert page.get_by_text("Последний кадр", exact=False).is_visible()
            page.get_by_text("camera.a", exact=True).wait_for(timeout=3000)
            assert still.count() == 0
        browser.close()
