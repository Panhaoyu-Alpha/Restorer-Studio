async ([schematicBytes,worldBytes]) => {
  const node=id=>document.getElementById(id);
  const visible=id=>node(id).getClientRects().length>0;
  const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));
  const check=(test,name)=>{if(!test)throw Error(name+" · "+node("site-log").textContent)};
  const until=async(test,name)=>{
    for(let i=0;i<160;i++){if(test())return;await pause(50)}
    check(false,name);
  };
  const width=()=>{
    const root=document.documentElement;
    if(document.body.classList.contains("android")){
      check(root.scrollWidth<=root.clientWidth,"horizontal overflow: "+root.scrollWidth);
      const links=[...document.querySelectorAll(".md-nav a")];
      check(links.length===5 && links.every(link=>{
        const rect=link.getBoundingClientRect();
        return rect.width>0 && rect.left>=0 && rect.right<=innerWidth+.1;
      }),"all five destinations fit");
    }
  };
  const file=(data,name)=>new File([Uint8Array.from(atob(data),c=>c.charCodeAt(0))],name);
  const set=(id,value)=>{
    node(id).value=value;
    node(id).dispatchEvent(new Event("input",{bubbles:true}));
  };
  if(node("mobile-login")){
    window.studioNavigate("scan-section");
    check(visible("scan-path"),"local backup path is available");
    check(!visible("execute-section"),"no native launcher bridge");
    node("mobile-login").click();
  }else {
    window.studioNavigate?.("site");
    node("site-player").click();
  }
  check(!node("site-probe").disabled && !node("site-host").value,"login without a host");
  set("site-role","Builder");
  node("site-probe").click();
  await until(()=>node("site-device").textContent==="EXAMPLE1","first prompt");
  check(visible("site-device-panel") && visible("site-phases"),"shown prompt");
  width();
  node("site-renew").click();
  await until(()=>node("site-device").textContent==="EXAMPLE2","replacement prompt");
  window.refreshAuthorization();
  await until(()=>node("site-task-title").textContent.includes("核对 Java"),"profile check");
  check(node("site-device").textContent==="" && !visible("site-device-panel"),"old code cleared");
  await until(()=>visible("site-via-session") && !node("site-form").disabled,"probe finished");
  check(node("site-via-name").textContent.includes("Builder"),"verified role");
  check(node("site-accept-rules").checked,"rule acceptance defaults on");
  width();
  set("site-role","Other");
  check(node("site-via-time").textContent.includes("仅限"),"different role");
  set("site-role","Builder");
  await loadFile(file(schematicBytes,"test.litematic"));
  await makePlan(true);
  check(plan?.block_count===45,"loaded structure");
  width();
  node("site-player").click();
  set("site-host","localhost");
  node("site-preview").click();
  await until(()=>!node("site-check").disabled,"player preview");
  check(node("site-report").textContent.includes("自动确认服务器规则"),"rules in preview");
  node("site-check").click();
  node("site-accept-rules").click();
  check(!node("site-check").checked&&node("site-start").disabled,"rule choice voids consent");
  node("site-accept-rules").click();
  node("site-preview").click();
  await until(()=>!node("site-check").disabled,"review revised plan");
  node("site-check").click();
  node("site-start").click();
  await until(()=>node("site-log").textContent.includes("build fixture completed"),"reuse login");
  check(!visible("site-device-panel") && visible("site-via-session"),"no repeated login");
  node("site-via-logout").click();
  await until(()=>!visible("site-via-session"),"logout");
  node("site-local").click();
  const upload=new DataTransfer();
  upload.items.add(file(worldBytes,"world.zip"));
  node("site-file").files=upload.files;
  await node("site-file").onchange();
  set("site-x",-5); set("site-y",64); set("site-z",4);
  node("site-right").click();
  node("site-preview").click();
  await until(()=>visible("site-impact"),"world preview");
  check(node("impact-total").textContent.includes("45") && visible("impact-warning"),"risk at chest");
  node("impact-map").dispatchEvent(new KeyboardEvent("keydown",{key:"ArrowRight",bubbles:true}));
  check(node("impact-point").textContent.includes("X -8"),"map coordinates");
  node("impact-details").open=true;
  check(node("impact-examples").textContent.includes("chest"),"sample of risky overwrite");
  width();
  node("site-check").click();
  node("impact-protect").click();
  await until(()=>visible("site-impact") && node("impact-total").textContent.includes("44"),"protected preview");
  check(!visible("impact-warning") && !node("site-check").checked && node("site-start").disabled,"reset consent");
  width();
  node("site-check").click();
  node("site-start").click();
  await until(()=>visible("site-save"),"ZIP ready");
  check(node("site-log").textContent.includes("写入 44 格，跳过 1 格"),"same counts after write");
  return "workflow passed";
}
