"""Exercise production workbench endpoints through the mobile and desktop UI."""
import argparse
import json
import os
from pathlib import Path
from threading import Thread
from unittest.mock import patch

from playwright.sync_api import sync_playwright, expect
from restorer.web import make_server


def check(browser, assets, mobile):
    with patch("restorer.catalog.Catalog.start"), patch("restorer.catalog.Catalog.load"):
        server = make_server("127.0.0.1", 0, "book-test", assets.resolve())
        Thread(target=server.serve_forever, daemon=True).start()
        page = browser.new_page(viewport={"width": 360 if mobile else 1100, "height": 800},
                                reduced_motion="reduce")
        page.set_default_timeout(6500)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("dialog", lambda d: d.accept())
        if mobile:
            page.add_init_script("""window.StudioPhone={runtime:()=>"25",night:()=>true,
                systemAccent:()=>"#265596",bars(){},refresh(){},launchers(){},devices(){},
                chunk:()=>true,finishFile:name=>window.testName=name}""")
        try:
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            if mobile:
                page.click("#appearance-open")
                page.click("#system-tone")
                assert page.input_value("#tone-hex") == "#265596"
                page.click("#prefs-cancel")
                assert page.is_hidden("#site")
            page.click("#demo")
            page.click("#book-open")
            page.check('[aria-label="完成 Y 64"]')
            expect(page.locator("#book-summary")).to_contain_text("1 / 22")
            page.click("#next-layer")
            expect(page.locator("#book-summary")).to_contain_text("209 个")
            assert page.input_value("#book-a").split()[1] == "65"
            page.click("#book-box summary")
            page.fill("#box-title", "塔基")
            page.click("#box-pin")
            if mobile:
                page.click("#box-bare")
                page.wait_for_function("window.testName==='selection.litematic'")
            else:
                with page.expect_download() as exported:
                    page.click("#box-bare")
                assert exported.value.path().stat().st_size > 100
            page.click('[data-page="chunks"]')
            page.locator("#book-results button").first.click()
            page.get_by_text("塔基", exact=True).click()
            page.click("#box-use")
            assert page.input_value("#cut") == "65"
            page.click("#entire")
            page.select_option("#op", "checker")
            page.fill("#cornerA","20 64 20")
            page.fill("#cornerB","24 64 24")
            page.fill("#spacing","2")
            page.click("#apply")
            page.wait_for_selector("#undo:enabled")
            page.click("#book-review")
            page.select_option("#book-filter","tile")
            expect(page.locator("#book-summary")).to_have_text("1 个位置")
            page.click('[data-page="change"]')
            expect(page.locator("#book-summary")).to_contain_text("新增 25")
            page.click('[data-page="find"]')
            page.fill("#find-id","stone")
            page.click("#find-go")
            expect(page.locator("#book-summary")).to_contain_text("222 项")
            page.click("#book-next")
            expect(page.locator("#book-index")).to_have_text("2 / 6")
            page.locator("#book-results button").first.click()
            assert page.evaluate("focusCell.join(' ') === $('cornerA').value")
            page.click("#reset")
            assert page.evaluate("focusCell === null")
            page.click("#book-open")
            if mobile:
                assert page.evaluate("handleStudioBack()")
                assert page.evaluate("handleStudioBack()")
                page.click("#md-resume")
            else:
                page.click("#book-close")
            page.click("#undo")
            page.wait_for_selector("#redo:enabled")
            page.click("#materials .supply summary")
            page.select_option("#waste","10")
            page.select_option("#stock-order","missing")
            page.click('[aria-label="备齐 minecraft:stone"]')
            page.set_input_files("#stock-file",dict(name="inventory.json",mimeType="application/json",
                buffer=json.dumps(dict(format="restorer-stock-1",items=[["minecraft:stone",10]])).encode()))
            expect(page.locator('[aria-label="minecraft:stone 已备数量"]')).to_have_value("10")
            if not mobile:
                with page.expect_download() as shopping:
                    page.click("#shopping")
                assert '"minecraft:stone",235,4' in shopping.value.path().read_text(encoding="utf-8-sig")
            else:
                for dest in ("source-section","ai","scan-section","plan-section","site"):
                    page.click(f'.md-nav a[href="#{dest}"]')
                    for width in (195,240,320,360,599,600,840,1100):
                        page.set_viewport_size({"width":width,"height":800})
                        page.evaluate("() => new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>r(1))))")
                        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"),(dest,width)
                page.click('.md-nav a[href="#plan-section"]')
                page.click("#book-open")
                for tab in ("layers","palette","chunks","check","find","change"):
                    page.click(f'[data-page="{tab}"]')
                    for width in (240,320,390,760):
                        page.set_viewport_size({"width":width,"height":720})
                        assert page.locator(".book-body").evaluate("b=>b.scrollWidth<=b.clientWidth"), (tab,width)
            assert not errors, errors
            print(f"OK construction workflow, mobile={mobile}",flush=True)
        finally:
            page.close()
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--static",type=Path)
    opts=parser.parse_args()
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        check(browser,opts.static or Path("static"),bool(opts.static))
        browser.close()
