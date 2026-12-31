"""Real APK web resources and HTTP capture. Simulate only Android bridge responses."""
import argparse
import os
import sys
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from playwright.sync_api import sync_playwright

HOST = """
window.saved={};
window.StudioPhone={
    runtime:()=>"25",night:()=>true,bars(){},devices(){},agentAvailable(){return true},
    getPreference:k=>saved[k]||null,setPreference:(k,v)=>{saved[k]=v},
    refresh(){window.showLaunchers?.({devices:[
        {name:'FCL',installed:true,version:'test'},
        {name:'ZL2',installed:true,version:'test'}]})},
    listWorlds(r,i,root){
        if(root){window.launcherReply(r,{error:'Root 未能读取存档'});return}
        window.launcherReply(r-2,{error:'obsolete'});
        window.launcherReply(r,{pid:123,worlds:[{id:"a".repeat(64),label:"山间世界 · 主世界 · 26.4.1",active:true}]})
    },
    copySelection(r,i,id,ax,az,bx,bz){
        if(window.hold){window.deferred=r;return}
        window.requested=[i,id,ax,az,bx,bz];
        window.launcherReply(r,{snapshot:"abc12345".repeat(4)})
    },
    cancelRead(r){window.launcherReply(r,{error:"已取消"})},
    agent(i){window.pairSaved(i,i===1?"/storage/emulated/0/Android/data/com.movtery.zalithlauncher.v2/files/.minecraft/Restorer-ZL2.jar":"")},
    clipboard(s){window.copied=s},chooseSave(i){window.picked=i}
};
"""


def check(root, screen):
    from restorer import web
    from restorer.catalog import Catalog
    from tests.test_capture import world
    static = root / "static"
    target = root / "snapshots" / ("abc12345"*4)
    target.parent.mkdir()
    world(target)
    with patch.object(Catalog,"start"), patch.object(Catalog,"load"), sync_playwright() as pw:
        server = web.make_server("127.0.0.1", 0, "example", static, mobile=True)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            browser = pw.chromium.launch(executable_path=os.environ.get("CHROMIUM"))
            page = browser.new_page(viewport={"width":360,"height":800},color_scheme="dark",
                    reduced_motion="reduce",extra_http_headers={"X-Restorer-Token":"example"})
            page.set_default_timeout(6000)
            errors=[]
            page.on("pageerror",lambda ex:errors.append(str(ex)))
            page.add_init_script(HOST)
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            page.locator('#devices .device').wait_for()
            page.locator('.md-nav a[href="#scan-section"]').click()
            page.click('#read-root')
            assert "Root" in page.inner_text("#world-note")
            page.click("#choose-save")
            assert page.evaluate("window.picked")==0
            page.click("#pairing > summary")
            page.click("#pair-export")
            assert page.locator("#pair-manual").get_attribute("open") is not None
            page.click('[data-launcher="1"]')
            page.click("#pair-export")
            assert page.evaluate("window.copied").endswith("/Restorer-ZL2.jar=mobile")
            page.evaluate("window.StudioPhone.clipboard=()=>false")
            page.click("#pair-export")
            assert "长按" in page.inner_text("#pair-step")
            assert page.locator("#pair-example").is_visible()
            page.click("#pairing > summary")
            page.click("#read-shizuku")
            page.wait_for_selector("#world-use")
            assert "使用中" in page.inner_text("#launcher-world")
            for width in [195,280,320,360,390,412,768,1100,360]:
                page.set_viewport_size({"width":width,"height":800})
                page.wait_for_timeout(80)
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"),width
            page.locator('#phone').evaluate("x=>x.scrollIntoView()")
            page.wait_for_timeout(350)
            if screen:page.screenshot(path=str(screen))
            page.click("#world-use")
            page.fill("#scan-a","-1 64 0")
            page.fill("#scan-b","-1 65 0")
            page.evaluate("window.hold=true")
            page.click("#scan-start")
            page.get_by_text("取消读取",exact=True).click()
            page.wait_for_selector("#scan-start:enabled")
            assert not page.evaluate("window.phoneReading")
            page.evaluate("window.hold=false;window.launcherReply(window.deferred,{error:'stale'})")
            page.click("#scan-start")
            page.wait_for_function("document.querySelector('#scan-status').textContent.includes('已采集')")
            assert page.evaluate("window.requested")==[1,'a'*64,-1,0,-1,0]
            assert not target.exists()
            assert "1 个实体组" in page.inner_text("#scan-result")
            # A paired game should be selected directly, even after reading a local world.
            from restorer.processes import MinecraftProcess
            game=MinecraftProcess(345,"ZL2","",[],"ZL2","26.4.1",5)
            peer=dict(pid="345",mode="integrated",session="mock",game="26.4.1",
                      dimension="overworld",player=[0,65,0],version=4567)
            with patch.object(web,"find_minecraft_processes",return_value=[game]), \
                    patch.object(web,"clients",return_value=[peer]), \
                    patch.object(web,"activate_capture",side_effect=AssertionError) as attach:
                page.evaluate("Promise.all([window.phoneRefresh(),window.phoneRefresh()])")
                page.locator("#devices").get_by_text("直接采集",exact=True).click()
                page.wait_for_function("document.querySelector('#scan-source').value==='345'")
                assert "单人世界" in page.inner_text("#access-badge")
                assert page.locator("#world-dir").is_hidden()
                attach.assert_not_called()
            assert not errors,errors
            print("OK Android bridge simulation, SAF, pairing, denied request, world selection, capture and cleanup")
            browser.close()
        finally:
            server.shutdown()
            server.server_close()


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("apk",type=Path)
    cli.add_argument("--screen",type=Path)
    opts=cli.parse_args()
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
    with tempfile.TemporaryDirectory() as td:
        root=Path(td)
        if opts.apk.is_dir():
            import shutil
            shutil.copytree(opts.apk,root/"static")
        else:
            with ZipFile(opts.apk) as jar:
                (root/"app.imy").write_bytes(jar.read("assets/chaquopy/app.imy"))
                sys.path.insert(0,str(root/"app.imy"))
                for entry in jar.namelist():
                    if entry.startswith("assets/studio/static/") and not entry.endswith("/"):
                        dest=root/entry.removeprefix("assets/studio/")
                        assert dest.resolve().is_relative_to(root)
                        dest.parent.mkdir(parents=True,exist_ok=True)
                        dest.write_bytes(jar.read(entry))
        check(root,opts.screen)
