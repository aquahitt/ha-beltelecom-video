"""Run the mobile timer fixture and check the autoplay lifecycle with virtual time."""

from pathlib import Path

from playwright.sync_api import sync_playwright

url = Path(__file__).with_suffix(".html").resolve().as_uri()
with sync_playwright() as pw:
    for engine in (pw.chromium, pw.webkit):
        browser = engine.launch()
        page = browser.new_page(viewport={"width": 320, "height": 640}, is_mobile=True)
        page.clock.install()
        page.goto(url)
        page.clock.run_for(500)
        assert page.locator("output").inner_text() == "RUN", page.locator("output").inner_text()
        page.locator(".toggle").click()
        assert page.locator("dialog:modal .countdown").is_visible()
        page.clock.run_for(31_000)
        assert not page.locator("dialog:modal").count()
        assert page.locator("output").inner_text() == "PASS", page.locator(
            "output"
        ).inner_text()
        page.evaluate("""() => {
          window.live={...config, playback:'live', additional_entities:['camera.b']};
          card.setConfig(live);
          check(countdown()==='0:30','autoplay');
        }""")
        page.clock.run_for(22_000)
        page.evaluate("""() => {
          check(countdown()==='0:08','recovery reset timer');
          card.querySelector('beltelecom-switcher').shadowRoot.querySelectorAll('button')[1].click();
        }""")
        page.clock.run_for(1500)
        assert page.evaluate("countdown()") == "0:07"
        page.clock.run_for(7000)
        page.evaluate("""() => {
          card.hass=hass;
          check(!card.querySelector('test-feed'),'live restarted');
          play();
          check(countdown()==='0:30','manual restart');
          card.remove();
          check(!card.querySelector('test-feed'),'detached');
        }""")
        page.evaluate("""() => {
          card.setConfig({...live,auto_stop_seconds:0});
          document.querySelector("main").append(card);
        }""")
        page.clock.fast_forward(1_000_000)
        assert page.locator("test-feed").count() == 1
        assert not page.locator(".countdown").count()
        print(engine.name, "PASS")
        browser.close()
