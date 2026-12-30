"use strict";
(() => {
  let latest=null, paired=[], downloading=false, checking=false;
  const phone=window.StudioPhone, kind=$("pair-type"), path=$("pair-path");
  $("runtime-label").textContent=(phone.runtime?.()||"Java")+" · Termux Beta 3";
  $("termux-open").onclick=()=>phone.terminal();
  const label=()=>kind.value==="0"?"FCL":"ZL2";
  function pairChange(){
    $("pair-export").textContent="导出 "+label()+" 配对 JAR";
    path.value=preferences.get("jar"+label())||"";
    path.placeholder="/实际路径/Restorer-"+label()+".jar";
    path.oninput();
  }
  path.oninput=()=>{
    let value=path.value.trim();
    preferences.set("jar"+label(),value);
    const valid=/^\/[^\s"=]+\.jar$/i.test(value);
    $("pair-example").textContent=valid?"-javaagent:"+value+"=mobile":"请先填写 .jar 的位置";
    $("pair-copy").disabled=!valid;
  };
  kind.onchange=pairChange;pairChange();
  if(phone.agentAvailable?.()===false){
    $("pair-export").disabled=true;
    const warning=document.createElement("p");
    warning.setAttribute("role","status");
    warning.textContent="配对组件无法加载，暂时不能导出 JAR。请检查可用空间或覆盖安装完整 APK。离线工作台仍可使用。";
    $("pairing").before(warning);
  }
  $("pair-export").onclick=()=>phone.agent(Number(kind.value));
  $("pair-copy").onclick=()=>phone.clipboard($("pair-example").textContent);
  const when=ts=>{
    const m=Math.max(0,Math.floor((Date.now()-ts)/60000));
    return m<1?"刚刚":m<60?m+" 分钟前":Math.floor(m/60)+" 小时前";
  };
  function el(tag,content,cls=""){
    let v=document.createElement(tag);v.textContent=content;v.className=cls;return v;
  }
  function render(){
    if(!latest?.devices)return;
    const list=$("devices");list.replaceChildren();
    latest.devices.forEach((row,i)=>{
      const game=paired.find(p=>p.name===row.name);
      const box=el("div","","device"), name=el("div","","device-head");
      const state=game?"JVM 已连接":row.gamePid?"游戏进程可见":row.mainPid?"启动器进程可见":row.installed?"已安装":"未检测到";
      name.append(el("strong",row.name),el("span",state,game?"online":""));
      box.append(name,el("small", (i?"Zalith Launcher 2":"Fold Craft Launcher")+(row.version?" · "+row.version:"")));
      let desc=game?"PID "+game.pid+" · "+game.version:
        row.gamePid?"游戏 PID "+row.gamePid:row.mainPid?"启动器 PID "+row.mainPid:
        row.installed?"系统未提供实时 PID":"未找到支持的包名";
      box.append(el("div",desc,"pid"));
      if(row.game||row.seen) box.append(el("small",row.game?"游戏界面或服务 · "+when(row.game):"启动器活动 · "+when(row.seen)));
      const buttons=el("div","","tools");
      const go=el("button","打开");go.disabled=!row.installed;go.onclick=()=>phone.launch(i);
      const pair=el("button",game?"去采集":"配对");
      pair.onclick=()=>{
        if(game){
          const id=String(game.pid);
          if([...$("scan-game").options].some(v=>v.value===id))$("scan-game").value=id;
          if([...$("process-select").options].some(v=>v.value===id)){
            $("process-select").value=id;showProcessInfo();
          }
          $("scan-section").scrollIntoView();return;
        }
        kind.value=String(i);pairChange();$("pairing").open=true;$("pairing").scrollIntoView();
      };
      buttons.append(go,pair);box.append(buttons);list.append(box);
    });
    const notes=$("usage-note");notes.replaceChildren();
    notes.append(el("small",latest.usage?"显示最近 6 小时的启动器活动。历史记录不能证明进程仍在运行。":"可选权限仅用于显示 FCL / ZL2 最近活动。未授权也能识别已安装的启动器和配对进程。"));
    const b=el("button",latest.usage?"管理权限":"查看权限","text-button");
    b.onclick=()=>phone.access();notes.append(b);
  }
  window.showLaunchers=data=>{latest=data;render();};
  window.phoneRefresh=async()=>{
    if(checking)return;
    checking=true;
    try{
      phone.refresh();
      paired=(await api("/api/processes?all=0")).processes;render();
      if(!["running","paused"].includes(lastBuildState)){
        $("scan-refresh").click();
        await refreshProcesses();
      }
    }catch(e){toast(e.message,true);}finally{checking=false;}
  };
  window.worldReady=()=>{document.querySelector('[data-access="disk"]').click();$("scan-path").value="已导入应用私有目录";toast("维度备份导入完成");};
  $("choose-world").onclick=()=>phone.world();
  window.phoneDownload=async(blob,name)=>{
    if(downloading)return toast("上一个导出仍在处理");
    downloading=true;
    try{
      for(let i=0;i<blob.size||i===0;i+=98304){
        const a=new Uint8Array(await blob.slice(i,i+98304).arrayBuffer());
        let raw="";
        for(let j=0;j<a.length;j+=8192)raw+=String.fromCharCode(...a.subarray(j,j+8192));
        if(!phone.chunk(btoa(raw),i===0))throw Error("导出失败，请检查文件大小与可用空间");
      }
      phone.finishFile(name);
    }catch(e){toast(e.message,true);}finally{downloading=false;}
  };
  phoneRefresh();
})();
(() => {
  document.body.classList.add("android");
  window.handleStudioBack=()=>{
    if(window.closeAppearance?.())return true;
    if($("inspector").open){$("inspector").close();return true}
    return false;
  };
  const items=[
    ["source-section","工作台","M3 10 12 3l9 7v11h-6v-7H9v7H3Z"],
    ["ai","AI 设计","M10 3 8 9l-6 2 6 2 2 7 2-7 6-2-6-2ZM19 2v5m-2.5-2.5h5M19 16v5m-2.5-2.5h5"],
    ["scan-section","采集","M3 8V3h5m8 0h5v5m0 8v5h-5m-8 0H3v-5M3 12h18M8 8h8v8H8Z"],
    ["plan-section","编辑","M3 21l5-1L21 7l-4-4L4 16ZM14 6l4 4M4 16l4 4"],
    ["site","建造","M3 9 12 4l9 5-9 5ZM3 9v9l9 5 9-5V9M12 14v9"]
  ];
  const bar=document.createElement("nav");
  bar.setAttribute("aria-label","常用功能");bar.className="md-nav";
  for(const [id,title,path] of items){
    const link=document.createElement("a");link.href="#"+id;
    link.innerHTML='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="'+path+'"/></svg>'+title;
    link.onclick=e=>{e.preventDefault();if(id==="plan-section"&&!plan){
      $(schematic?"placement-section":"source-card").scrollIntoView();
      toast(schematic?"确认放置设置，再进入编辑器":"先导入投影或采用 AI 方案");return;
    }
    if(id==="source-section")window.scrollTo({top:0,behavior:"smooth"});
    else if(id==="site"&&window.siteBusy?.())$("site-task").scrollIntoView({block:"center"});
    else $(id).scrollIntoView();};
    bar.append(link);
  }
  document.body.append(bar);
  function active(){
    let i=0;
    items.forEach(([id],j)=>{const s=$(id);if(s.getClientRects().length&&s.getBoundingClientRect().top<innerHeight*.35)i=j;});
    if($("placement-section").getBoundingClientRect().top<innerHeight*.35&&i<3)i=3;
    [...bar.children].forEach((a,j)=>i===j?a.setAttribute("aria-current","location"):a.removeAttribute("aria-current"));
  }
  let queued=false;
  addEventListener("scroll",()=>{
    if(queued)return;
    queued=true;
    requestAnimationFrame(()=>{active();queued=false});
  },{passive:true});active();
})();
