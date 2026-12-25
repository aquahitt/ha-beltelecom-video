"""Beta 7 controls, profiles, background suspension and navigation."""

from pathlib import Path

from playwright.sync_api import sync_playwright

with sync_playwright() as pw:
    for engine in [pw.chromium, pw.webkit]:
        browser = engine.launch()
        page = browser.new_page(viewport={"width": 320, "height": 600})
        page.clock.install()
        page.goto(Path(__file__).with_name("check_timer.html").resolve().as_uri() + "?profiles")
        page.clock.run_for(500)
        page.evaluate("""() => {
          const root=editor.shadowRoot;
          const profile=root.querySelector('.profile');
          check(profile,'missing profiles');
          editor.addEventListener('config-changed',e=>window.cfg=e.detail.config);
          for(const [name,limit,delay] of [['monitor',0,0],['standard',900,30],['eco',180,5]]){
            profile.value=name;
            profile.dispatchEvent(new Event('change'));
            check(cfg.auto_stop_seconds===limit && cfg.background_seconds===delay &&
                  cfg.stop_offscreen===(delay!==0) && cfg.extra===42,'preset '+name);
          }
          card.setConfig(cfg);play();
          const viewer=card.querySelector('beltelecom-viewer').shadowRoot;
          const bottom=viewer.querySelector('.stage').getBoundingClientRect().bottom;
          for(const k of ['.toggle','.stop','.countdown','.name']){
            check(viewer.querySelector(k).getBoundingClientRect().top>=bottom,'overlap '+k);
          }
        }""")
        page.locator(".toggle").click()
        page.clock.run_for(3150)
        assert page.locator(".countdown").evaluate("el=>getComputedStyle(el).opacity") == "0"
        page.keyboard.press("Escape")
        page.evaluate("""() => {
          window.hide=v=>{
            Object.defineProperty(document,'hidden',{configurable:true,value:v});
            document.dispatchEvent(new Event('visibilitychange'));
          };
          hide(true);
        }""")
        page.clock.run_for(4700)
        assert page.locator("test-feed").count()
        page.clock.run_for(500)
        assert not page.locator("test-feed").count()
        page.evaluate("""() => {
          hide(false);check(!card.querySelector('test-feed'),'demand restarted');
          card.setConfig({entity:'camera.a',profile:'monitor'});
          hide(true);
        }""")
        page.clock.run_for(35000)
        assert page.locator("test-feed").count()
        page.evaluate("""() => {
          hide(false); window.dispatchEvent(new Event('pagehide'));
          check(!card.querySelector('test-feed'),'pagehide');
          window.dispatchEvent(new Event('pageshow'));
          check(card.querySelector('test-feed'),'pageshow');
          card.setConfig({entity:'camera.a',profile:'standard',background_seconds:5});
          document.querySelector('main').style.marginTop='1500px';
        }""")
        page.wait_for_timeout(200)
        page.clock.run_for(6000)
        assert not page.locator("test-feed").count()
        page.evaluate("document.querySelector('main').style.marginTop='0'")
        page.wait_for_timeout(200)
        assert page.locator("test-feed").count()
        page.evaluate("""() => {
          const history=card.playbackDiagnostics;
          check(history.some(x=>x.reason==='offscreen'),'scroll');
          check(history.some(x=>x.reason==='pagehide'),'pagehide');
          check(history.some(x=>x.reason==='background'),'background');
          check(!JSON.stringify(history).includes('camera.'),'privacy');
          for(const bad of [{profile:'xxx'},{background_seconds:2},{stop_offscreen:1},{monitor_mode:1}]){
            let rejected=false;
            try{card.setConfig({entity:'camera.a',...bad})}catch{rejected=true}
            check(rejected,'validation');
          }
          card.setConfig({entity:'camera.a',profile:'eco',background_seconds:0});
          play();hide(true);
          check(!card.querySelector('test-feed'),'immediate');
          hide(false);
          card.setConfig({entity:'camera.a',profile:'monitor'});
          const root=card.querySelector('beltelecom-viewer').shadowRoot;
          check(!root.querySelector('.countdown') && root.querySelector('.quiet'),'monitor');
          root.querySelector('section').dispatchEvent(new PointerEvent('pointerdown'));
          check(!root.querySelector('.quiet'),'wake');
        }""")
        print(engine.name, "PASS")
        browser.close()
