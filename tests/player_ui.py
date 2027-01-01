"""Optional Playwright regression for the player tab. No actual account or server."""
import argparse
import os
import threading
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright
from restorer.web import make_server
from tests.workflow_ui import check_workflow


def visit(page, android, destination):
    if android:
        page.click(f'.md-nav a[href="#{destination}"]')


def check_page(browser, url, width, offline, android):
    page = browser.new_page(viewport={"width": width, "height": 840}, color_scheme="dark" if offline else "light")
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    if android:
        page.add_init_script("""window.StudioPhone={
            runtime:()=>"25",night:()=>matchMedia("(prefers-color-scheme: dark)").matches,
            bars(){},refresh(){},launchers(){},devices(){},copyDeviceCode(){return true}
        }""")
    if offline:
        page.route("**/api/site/versions", lambda route: route.abort())
    page.goto(url)
    visit(page, android, "site")
    page.click("#site-player")
    box = page.locator("#site-version")

    def channel(kind):
        page.click(f'#site-channels [data-track="{kind}"]')

    def selection(version, count):
        assert box.input_value() == version, (box.input_value(), errors)
        assert box.locator("option").count() == count

    selection("26.4.1", 78)
    channel("snapshot")
    selection("26.4-snapshot-10", 40)
    assert page.input_value("#site-identity") == "microsoft"
    assert page.locator("#site-picker").evaluate("node=>node.getBoundingClientRect().right<=innerWidth")
    assert page.locator('#site-identity option[value="via"]').evaluate("option => option.disabled")
    assert page.locator('#site-identity option[value="mcc"]').evaluate("option => option.disabled")
    channel("release")
    selection("26.4.1", 7)
    assert page.input_value("#site-identity") == "via"
    channel("preview")
    selection("26.4.1-rc-4", 31)
    channel("snapshot")
    box.select_option("26.2-snapshot-4")
    page.select_option("#site-identity", "local")
    page.click("#site-sync")
    page.wait_for_selector("#site-sync:enabled")
    page.click("#site-local")
    page.click("#site-player")
    selection("26.2-snapshot-4", 40)
    page.fill("#site-filter", "26.4 snapshot 8")
    selection("26.4-snapshot-8", 1)
    page.fill("#site-filter", "unknown")
    assert not box.input_value()
    channel("snapshot")
    box.select_option("26.2-snapshot-4")
    assert page.input_value("#site-identity") == "local"
    if offline:
        visit(page, android, "source-section")
        with page.expect_response("**/api/demo"):
            page.click("#demo")
        if android:
            page.wait_for_selector("#book-open")
            visit(page, android, "site")
        page.fill("#site-host", "127.0.0.1")
        page.fill("#site-nickname", "Builder")
        page.check("#site-authorized")
        page.click("#site-preview")
        page.wait_for_selector("#site-check:enabled")
        assert "26.2-snapshot-4" in page.inner_text("#site-report")
        page.check("#site-check")
        channel("release")
        assert page.is_disabled("#site-start")
    assert not errors, errors
    page.close()
    print(f"OK width={width}, offline={offline}, android={android}", flush=True)


def check_editor(browser, url, android):
    """Exercise the same controls on desktop and in the bundled mobile markup."""
    page = browser.new_page(viewport={"width": 360 if android else 1180, "height": 840},
                            reduced_motion="reduce")
    page.set_default_timeout(8000)
    errors, prompts = [], []
    page.on("pageerror",lambda e:errors.append(str(e)))
    def dismiss(dialog):
        if dialog.type == "beforeunload":
            dialog.accept()
        else:
            prompts.append(dialog.message)
            dialog.dismiss()
    page.on("dialog", dismiss)
    if android:
        page.add_init_script("""window.StudioPhone={
            runtime:()=>"25",night:()=>false,bars(){},refresh(){},launchers(){},devices(){},
            copyDeviceCode(){return true}
        }""")
    page.goto(url)
    page.wait_for_function("!loadingDocument")
    with page.expect_response("**/api/plan"):
        page.click("#demo")
    page.wait_for_selector("#apply:enabled")
    page.select_option("#slice", "one")
    page.click("#up")
    page.click("#turnR")
    layer = page.input_value("#cut")
    page.click("#apply")
    page.wait_for_selector("#undo:enabled")
    assert page.input_value("#slice") == "one" and page.input_value("#cut") == layer
    assert page.inner_text("#model-info").startswith("90°")
    page.select_option("#rotation", "90")
    assert page.input_value("#rotation") == "0" and prompts
    visit(page, android, "source-section")
    page.click("#demo")
    visit(page, android, "plan-section")
    assert len(prompts) == 2 and not page.is_disabled("#undo")
    page.fill("#material-search","stone")
    item = page.locator('#material-list input[aria-label="minecraft:stone 已备数量"]')
    item.fill("10")
    page.select_option("#stack-size","16")
    assert "缺 212" in page.inner_text("#material-list")
    assert "13 组 + 4" in page.inner_text("#material-list")
    assert page.locator("#materials").evaluate("n => n.scrollWidth<=n.clientWidth+1")
    page.reload()
    page.wait_for_selector("#undo:enabled", state="attached")
    visit(page, android, "plan-section")
    page.wait_for_selector("#undo:enabled")
    assert page.is_disabled("#site-start")
    assert item.input_value()=="10" and page.input_value("#stack-size")=="16"
    page.click("#undo")
    page.wait_for_selector("#redo:enabled")
    assert item.input_value()=="10"
    if not android:
        with page.expect_download() as event:
            page.click("#stock-export")
        data = event.value.path().read_text(encoding="utf-8-sig")
        assert '"minecraft:stone",222,10,212,16,13,4' in data
    page.check("#only-needed")
    item.fill("222")
    item.press("Enter")
    assert item.count() == 0
    visit(page, android, "site")
    page.click("#site-player")
    page.select_option("#site-version","26.3")
    assert page.locator('#site-identity option[value="mcc"]').evaluate("el => el.disabled") == android
    visit(page, android, "ai")
    page.click("#ai-example")
    page.wait_for_selector("#ai-adopt:enabled")
    page.route("**/api/design", lambda r:r.fulfill(json={"models":[f"model-{i}" for i in range(10)]}))
    page.click("#ai-fetch")
    page.fill("#ai-model-filter","model-4")
    assert page.locator("#ai-model-list option").count()==2
    page.select_option("#ai-model-list","model-4")
    assert page.input_value("#ai-model")=="model-4"
    assert not errors, errors
    page.close()
    print(f"OK editor, history, stock, model search, android={android}",flush=True)


def check_device_codes(browser, url, android):
    """Deterministic code rotation and copy checks. No external authorization."""
    page = browser.new_page(viewport={"width": 340, "height": 700}, reduced_motion="reduce")
    page.set_default_timeout(6000)
    page.add_init_script("""window.testCopies=[];
        Object.defineProperty(navigator,'clipboard',{value:{
            writeText:async code=>window.testCopies.push(code)
        }})""")
    if android:
        page.add_init_script("""window.StudioPhone={runtime:()=>"25",night:()=>false,
            bars(){},refresh(){},launchers(){},devices(){},
            copyDeviceCode(code){window.testCopies.push(code);return true}}""")
    state = dict(state="running", job="mock", total=1, done=0, device="EXAMPLE1",
                 route="link", remaining=60, renewable=True, message="Mock")
    def response(route):
        data = route.request.post_data_json
        if data["op"] == "renew":
            assert data["device"] == "EXAMPLE1" and data["job"] == "mock"
            state.update(device="EXAMPLE2")
        else:
            assert data["op"] == "status"
        route.fulfill(json=state)
    page.route("**/api/site", response)
    page.goto(url)
    visit(page, android, "site")
    page.wait_for_selector("#site-device-panel:visible")
    assert page.evaluate("window.testCopies") == []
    assert page.inner_text("#site-device")=="EXAMPLE1"
    page.click("#site-copy-device")
    assert page.evaluate("window.testCopies")==["EXAMPLE1"]
    page.check("#site-auto-now")
    page.click("#site-renew")
    page.wait_for_function("document.getElementById('site-device').textContent === 'EXAMPLE2'")
    assert page.evaluate("window.testCopies")==["EXAMPLE1","EXAMPLE2"]
    with page.expect_response("**/api/site"):
        page.wait_for_timeout(750)
    assert page.evaluate("window.testCopies")==["EXAMPLE1","EXAMPLE2"]
    state.update(state="done", device="", renewable=False)
    page.wait_for_selector("#site-device-panel", state="hidden")
    assert page.text_content("#site-device")==""
    page.close()
    print(f"OK device code renewal and copy, android={android}",flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--static", type=Path, default=Path("static"))
    args = cli.parse_args()
    android = (args.static / "index.html").read_text(encoding="utf-8").find('id="phone"') >= 0
    with patch("restorer.catalog.Catalog.start"), patch("restorer.catalog.Catalog.load"):
        server = make_server("127.0.0.1", 0, "ui-test", args.static.resolve())
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=os.environ.get("CHROMIUM"))
                check_workflow(browser, f"http://127.0.0.1:{server.server_port}/", android)
                for width in (320, 360, 412, 1100):
                    check_page(browser, f"http://127.0.0.1:{server.server_port}/", width, width == 360, android)
                check_editor(browser, f"http://127.0.0.1:{server.server_port}/", android)
                check_device_codes(browser, f"http://127.0.0.1:{server.server_port}/", android)
                browser.close()
        finally:
            server.shutdown()
            server.server_close()
