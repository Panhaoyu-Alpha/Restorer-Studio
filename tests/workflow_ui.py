"""Browser fixture. Only the third-party ViaProxy process is simulated."""
import base64
import contextlib
import json
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

from tests.test_deploy import fixture
from tests.test_impact import footprint


@contextlib.contextmanager
def local_workflow():
    attempts = []
    with tempfile.TemporaryDirectory() as tmp:
        payloads = [base64.b64encode(blob).decode() for blob in (footprint(), fixture(Path(tmp)))]
    script = Path(__file__).with_suffix(".js").read_text(encoding="utf-8")
    script = "(" + script + ")(" + json.dumps(payloads) + ")"
    stop = threading.Event()

    @contextlib.contextmanager
    def login(host, game, version, name, report, profile):
        if profile:
            assert profile == b"private-fixture" and name == "Builder" and host == "localhost"
            report("已复用登录", phase="via_profile")
            yield 12345, name
            return
        assert (host, version, name) == ("127.0.0.1", "26.4.1", "Builder")
        attempts.append(len(attempts) + 1)
        code = "EXAMPLE" + str(len(attempts))
        deadline = time.monotonic() + (10 if len(attempts) == 1 else 1.9)
        while time.monotonic() < deadline:
            report("请在微软官方页面确认 ViaProxy 登录", code)
            if stop.wait(.04):
                raise RuntimeError("test stopped")
        assert len(attempts) == 2
        report("正在核对 Java 版角色", phase="via_profile")
        stop.wait(1.3)
        profile.extend(b"private-fixture")
        yield 12345, name

    with patch("restorer.via_helper.session", login), patch(
        "restorer.via.player.run", return_value="build fixture completed"
    ) as player:
        try:
            yield script
            assert attempts == [1, 2], attempts
            player.assert_called_once()
            target = player.call_args.args[0]
            assert target["accept_rules"] is True and target["game"] == 12345
            assert target["host"] == "127.0.0.1" and "private-fixture" not in str(target)
        finally:
            stop.set()


def check_mobile_widths(page):
    # Keep an imported plan and expanded controls present while resizing.
    page.evaluate("""() => {
        document.getElementById("schematic-name").textContent="Long_Example_Name_".repeat(4);
        document.querySelectorAll("details").forEach(d=>d.open=true);
    }""")
    for width in (195, 220, 235, 240, 260, 280, 300, 320, 340, 360, 375, 390, 412, 480,
                  590, 600, 620, 650, 768, 800, 810, 850, 910, 980, 981, 1000, 1024, 1260):
        page.set_viewport_size({"width": width, "height": 710})
        metrics = page.evaluate("""async () => {
            for(let i=0;i<3;i++)await new Promise(requestAnimationFrame);
            const root=document.documentElement;
            const links=[...document.querySelectorAll(".md-nav a")].map(a=>a.getBoundingClientRect());
            return [root.clientWidth, root.scrollWidth, links.length,
                    links.every(r=>r.width>0 && r.height>0 && r.left>=-.25 &&
                        r.right<=innerWidth+.25 && r.top>=-.25 && r.bottom<=innerHeight+.25)];
        }""")
        assert metrics == [width, width, 5, True], (width, metrics)


def check_workflow(browser, url, android):
    page = browser.new_page(viewport={"width": 360, "height": 720}, reduced_motion="reduce")
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    if android:
        page.add_init_script("""window.StudioPhone={runtime:()=>"25",night:()=>false,
            bars(){},refresh(){},launchers(){},devices(){},copyDeviceCode(){return true}}""")
    try:
        with local_workflow() as js:
            page.goto(url)
            page.wait_for_function("!document.getElementById('site-sync').disabled")
            assert page.evaluate(js) == "workflow passed"
            if android:
                check_mobile_widths(page)
            assert not errors, errors
    finally:
        page.close()
    print(f"OK probe, renewal, impact and protected ZIP, android={android}", flush=True)
