"""Open the browser recovery link against a just-built APK, with real local HTTP."""
import http.client
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
from zipfile import ZipFile

from playwright.sync_api import sync_playwright


def check(apk, root):
    with ZipFile(apk) as z:
        (root / "app.imy").write_bytes(z.read("assets/chaquopy/app.imy"))
        for item in z.namelist():
            if item.startswith("assets/studio/"):
                target = root / item.removeprefix("assets/studio/")
                if not target.resolve().is_relative_to(root):
                    raise ValueError(item)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(z.read(item))
    sys.path.insert(0, str(root / "app.imy"))
    import mobile
    from restorer.catalog import Catalog
    with patch.object(Catalog, "start"), patch.object(Catalog, "load"):
        url, native = mobile.start(str(root)).split("|")
        port = mobile.server.server_port
        origin = url.rstrip("/")

        def redeem(ticket, request_origin=origin):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            try:
                conn.request("POST", "/open", headers={"Origin": request_origin,
                                                        "X-Restorer-Launch": ticket})
                response = conn.getresponse()
                assert native.encode() not in response.read()
                return response.status
            finally:
                conn.close()

        try:
            stale, fresh = mobile.browser_ticket(), mobile.browser_ticket()
            assert redeem(stale) == 403
            assert redeem(fresh, "https://example.org") == 403
            assert redeem(fresh, "null") == 403
            with ThreadPoolExecutor(2) as pool:
                assert sorted(pool.map(redeem, [fresh, fresh])) == [200, 403]
            with patch.object(mobile.web.time, "monotonic", return_value=100):
                expired = mobile.browser_ticket()
            with patch.object(mobile.web.time, "monotonic", return_value=190):
                assert redeem(expired) == 403
            print("OK same origin, expiry, rotation and concurrent one-time use")
            with sync_playwright() as pw:
                if "--firefox" in sys.argv[2:]:
                    browser = pw.firefox.launch()
                else:
                    browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM") or None)
                page = browser.new_page(viewport={"width": 320, "height": 656}, reduced_motion="reduce")
                page.set_default_timeout(10000)
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                assert page.request.get(url).status == 403
                ticket = mobile.browser_ticket()
                page.goto(url + "open#" + ticket, wait_until="commit")
                page.wait_for_selector(".md-nav a")
                assert page.url == url + "open"
                assert page.locator("h1").first.text_content() == "Restorer Studio"
                assert page.locator(".md-nav a").count() == 5
                assert page.locator("#phone-refresh").is_hidden()
                assert page.locator("#phone-flow").is_hidden()
                assert page.locator("#read-root").is_hidden()
                assert page.locator("#termux-open").is_hidden()
                assert not page.locator("#choose-world").is_enabled()
                assert native not in page.content() and ticket not in page.content()
                assert redeem(ticket) == 403
                page.click("#demo")
                page.wait_for_selector("#export-function:enabled", state="attached")
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                page.wait_for_selector("#book-open")
                page.click('.md-nav a[href="#site"]')
                with page.expect_download() as download:
                    page.click("#export-function")
                assert download.value.path().stat().st_size > 1000
                assert download.value.suggested_filename.endswith(".mcfunction")
                assert not errors, errors
                auth = {"X-Restorer-Token": native}
                endpoint = url + "api/workspace"
                assert page.request.get(endpoint, headers=auth).json()["source"]
                key = page.locator('meta[name="restorer-token"]').get_attribute("content")
                assert key and key != native
                assert redeem(mobile.browser_ticket()) == 200
                assert page.request.get(endpoint, headers={"X-Restorer-Token":key}).status == 403
                assert page.request.get(endpoint, headers=auth).status == 200
                print("OK signed APK recovery, 320px, sample import, download and shared state")
                browser.close()
        finally:
            mobile.server.shutdown()
            mobile.server.server_close()


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        check(Path(sys.argv[1]), Path(directory))
