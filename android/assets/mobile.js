"use strict";
(() => {
  const phone=window.StudioPhone, path=$("pair-path");
  if(!phone){
    document.querySelector(".brand p").textContent="本机浏览器模式";
    document.querySelector('.steps a[href="#phone"]').textContent="使用说明";
    $("phone-title").textContent="本机浏览器模式";
    $("phone").querySelector("small").textContent="请保持 Restorer Studio 运行。可在浏览器导入、编辑和下载投影，也可生成存档副本。";
    for(const id of ["phone-refresh","phone-flow","termux-open"]){
      $(id).hidden=true;
      $(id).style.display="none";
    }
    $("phone-extra").open=true;
    $("runtime-label").textContent="启动器、配对、终端和存档目录要在应用内打开。已配对的游戏可在「游戏连接」中刷新。";
    $("choose-world").disabled=true;
    $("choose-world").textContent="请在应用内导入维度目录";
    return;
  }
  let latest=null,paired=[],downloading=false,checking=null,idx=0,chosen=false,connecting=false;
  let rows=[],choice=null,pending=null,seq=Math.floor(Math.random()*1e8),pid=0;
  const tabs=[...$("launcher-tabs").children],label=()=>idx===0?"FCL":"ZL2";
  const settings=()=>idx===0?"Java 虚拟机参数":"JVM 启动参数";
  const btn=$("pair-connect"),select=$("launcher-world");
  function el(tag,content,cls=""){
    const item=document.createElement(tag);
    item.textContent=content;item.className=cls;
    return item;
  }
  $("runtime-label").textContent=(phone.runtime?.()||"Java")+" · 内置终端";
  $("termux-open").onclick=()=>phone.terminal();
  const picked=el("div","");picked.id="picked-world";picked.setAttribute("role","status");
  $("choose-world").before(picked);
  const abort=el("button","取消读取","text-button");
  abort.type="button";abort.hidden=true;
  $("scan-start").after(abort);
  abort.onclick=()=>{if(pending)phone.cancelRead?.(pending.key)};
  const note=(s,bad=false)=>{
    $("world-note").textContent=s;
    $("world-note").dataset.error=String(bad);
  };
  function resetWorld(){
    choice=null;rows=[];pid=0;
    picked.textContent="";$("world-table").hidden=true;
    $("choose-world").textContent="导入维度备份目录";
    select.replaceChildren();
    if($("scan-path").value.startsWith("启动器 · ")){
      $("scan-path").value="";
      if($("scan-source").value==="disk")document.querySelector('[data-access="auto"]').click();
    }
  }
  function setKind(value){
    if(pending)return;
    if(idx!==value){resetWorld();note("");}
    idx=value;
    tabs.forEach((b,i)=>b.setAttribute("aria-pressed",String(i===idx)));
    $("pair-export").textContent="保存并复制 "+label()+" 参数";
    path.value=preferences.get("jar"+label())||"";
    path.placeholder="/实际路径/Restorer-"+label()+".jar";
    $("pair-manual").open=false;
    path.oninput();
    render();
  }
  tabs.forEach((tab,i)=>tab.onclick=()=>{chosen=true;setKind(i)});
  function instructions(copied){
    $("pair-step").textContent=copied?"已复制。粘贴到 "+label()+" 的「"+settings()+"」，重启游戏。进入世界后返回这里。":
      path.value?"已记录路径。若尚未设置，展开下方路径，复制到「"+settings()+"」。":
      "保存到 "+label()+" 的 .minecraft 目录，再粘贴到「"+settings()+"」。";
  }
  path.oninput=()=>{
    const value=path.value.trim();
    preferences.set("jar"+label(),value);
    const valid=/^\/[^\s"'=]+\.jar$/i.test(value)&&value.length<=980;
    $("pair-example").textContent=valid?"-javaagent:"+value+"=mobile":"请填写无空格的 .jar 绝对路径";
    $("pair-copy").disabled=!valid;
    instructions(false);
  };
  function copyArg(){
    if($("pair-copy").disabled)return;
    if(phone.clipboard($("pair-example").textContent)===false){
      $("pair-manual").open=true;
      $("pair-step").textContent="未能写入剪贴板，请长按下方参数复制。";
    }else instructions(true);
  }
  window.pairSaved=(i,file)=>{
    if(i!==idx&&!pending)setKind(i);
    if(idx!==i){preferences.set("jar"+(i?"ZL2":"FCL"),file);return}
    $("pairing").open=true;path.value=file;path.oninput();
    if(!file||$("pair-copy").disabled){
      $("pair-manual").open=true;
      $("pair-step").textContent="已保存。系统没有提供可用的路径，请填入实际位置并复制参数。";
    }else copyArg();
    $("pair-step").scrollIntoView({block:"center"});
  };
  $("pair-copy").onclick=copyArg;
  $("pair-export").onclick=()=>phone.agent(idx);
  $("pair-open").onclick=()=>phone.launch(idx);
  if(phone.agentAvailable?.()===false){
    $("pair-export").disabled=true;
    $("pair-export").after(el("small","配对组件不可用。可直接读取单人存档，或检查空间后覆盖安装完整 APK。"));
  }
  let awaiting=-1;
  async function connect(game){
    if(connecting)return;
    if(!game){
      $("pairing").open=true;awaiting=idx;
      $("pair-step").textContent="等待 "+label()+" 连接。请加好启动参数并完全重启游戏，进入世界后返回。";
      return;
    }
    connecting=true;awaiting=-1;
    btn.disabled=true;btn.textContent="连接中…";
    try{
      const id=String(game.pid);
      await window.connectPhoneGame(id);
      if([...$("process-select").options].some(v=>v.value===id)){
        $("process-select").value=id;showProcessInfo();
      }
      $("pair-step").textContent="已连接 "+game.name+" · PID "+id;
      $("scan-section").scrollIntoView();
    }catch(e){$("pair-step").textContent=e.message;toast(e.message,true)}
    finally{connecting=false;btn.disabled=false;btn.textContent="连接游戏"}
  }
  btn.onclick=async()=>{
    awaiting=-1;
    await window.phoneRefresh();
    await connect(paired.find(p=>p.name===label()));
  };
  function render(){
    if(!latest?.devices)return;
    const row=latest.devices[idx],game=paired.find(p=>p.name===label());
    if(!row)return;
    const list=$("devices"),box=el("div","","device"), head=el("div","","device-head");
    const found=pid||row.gamePid||row.mainPid;
    head.append(el("strong",label()),el("span",game?"游戏已连接":found?"进程可见":row.installed?"已安装":"未检测到",game?"online":""));
    box.append(head,el("small",(game?"PID "+game.pid+" · "+game.version:
       (idx?"Zalith Launcher 2":"Fold Craft Launcher")+(row.version?" · "+row.version:"")+
       (found?" · PID "+found:""))));
    const tools=el("div","","tools"),go=el("button","打开","button secondary");
    go.disabled=!row.installed;go.onclick=()=>phone.launch(idx);
    const use=el("button",game?"直接采集":"实时配对","button primary");
    use.onclick=()=>{
      if(game)return connect(game);
      $("pairing").open=true;$("pairing").scrollIntoView();
    };
    tools.append(go,use);box.append(tools);list.replaceChildren(box);
    const notes=$("usage-note");
    notes.replaceChildren(el("small",latest.usage&&row.seen?"最近使用 · "+new Date(row.seen).toLocaleTimeString():
      "可选的使用情况权限仅显示近期启动记录，无法用于读取世界。"));
    const b=el("button",latest.usage?"管理权限":"查看权限","text-button");
    b.onclick=()=>phone.access();notes.append(b);
  }
  window.showLaunchers=data=>{
    latest=data;
    if(!chosen&&!pending&&!choice&&data?.devices?.[1]?.installed&&!data.devices[0]?.installed)setKind(1);
    else render();
  };
  window.phoneRefresh=()=>{
    if(!checking)checking=refreshLauncher().finally(()=>{checking=null});
    return checking;
  };
  async function refreshLauncher(){
    $("phone-refresh").disabled=true;
    try{
      phone.refresh();
      paired=(await api("/api/processes?all=0")).processes;
      if(!chosen&&!pending&&!choice&&paired.length===1&&["FCL","ZL2"].includes(paired[0].name))
        setKind(paired[0].name==="ZL2"?1:0);
      render();
      if(!["running","paused"].includes(lastBuildState)){
        $("scan-refresh").click();
        await refreshProcesses();
        const peer=paired.find(p=>p.name===label());
        if(awaiting===idx&&peer)await connect(peer);
      }
    }catch(e){paired=[];render();toast(e.message,true)}
    finally{$("phone-refresh").disabled=false}
  }
  window.launcherReply=(key,data)=>{
    if(key!==pending?.key)return;
    const job=pending;pending=null;clearTimeout(job.timeout);
    if(data.error)job.reject(Error(data.error));else job.resolve(data);
  };
  function request(send,delay){
    if(pending)return Promise.reject(Error("请先完成上次读取"));
    return new Promise((resolve,reject)=>{
      const key=++seq;
      const timeout=setTimeout(()=>{
        phone.cancelRead?.(key);window.launcherReply(key,{error:"读取超时，请重新选择世界。"});
      },delay);
      pending={key,resolve,reject,timeout};
      try{send(key)}catch{window.launcherReply(key,{error:"本机读取不可用，请使用存档目录。"})}
    });
  }
  function lock(v){
    for(const b of [...tabs,$("read-root"),$("read-shizuku"),$("choose-save"),$("world-use"),select,$("choose-world")])b.disabled=v;
  }
  async function listWorlds(root){
    if(pending)return;
    chosen=true;lock(true);resetWorld();
    note("正在查找 "+label()+" 的单人世界…");
    try{
      const data=await request(k=>phone.listWorlds(k,idx,root),115000);
      rows=data.worlds;pid=data.pid;render();
      if(!rows.length){note("没有找到存档。自定义目录可用「选择存档目录」打开。",true);return}
      for(const [i,w] of rows.entries())select.add(new Option((w.active?"使用中 · ":"")+w.label,String(i)));
      $("world-table").hidden=false;
      note("找到 "+rows.length+" 个维度。"+(rows.some(w=>w.active)?"使用中的世界仅读取已落盘内容。":"请选择采集目标。"));
    }catch(e){note(e.message,true)}
    finally{lock(false)}
  }
  $("read-root").onclick=()=>listWorlds(true);
  $("read-shizuku").onclick=()=>listWorlds(false);
  $("world-use").onclick=()=>{
    const row=rows[Number(select.value)];if(!row||pending)return;
    choice={...row,launcher:idx};
    document.querySelector('[data-access="disk"]').click();
    picked.textContent=label()+" · "+row.label+" · 仅采集已保存的选区";
    $("choose-world").textContent="改用目录副本";
    $("scan-path").value="启动器 · "+row.label;
    $("world-dir").scrollIntoView({block:"center"});
  };
  window.preparePhoneCapture=async(a,b)=>{
    if(!choice)return null;
    const src=choice,old=picked.textContent;
    window.phoneReading=true;abort.hidden=false;lock(true);
    const controls=["scan-a","scan-b","scan-source","use-plan","scan-game","scan-connect"].map($);
    const previous=controls.map(n=>n.disabled);
    controls.forEach(n=>n.disabled=true);
    picked.textContent="正在读取 "+src.label+" 的选区…";
    try{
      const res=await request(k=>phone.copySelection(k,src.launcher,src.id,a[0],a[2],b[0],b[2]),190000);
      if(!/^[a-f0-9]{32}$/.test(res.snapshot))throw Error("选区副本无效，请重试");
      return res.snapshot;
    }finally{
      window.phoneReading=false;abort.hidden=true;lock(false);
      controls.forEach((n,i)=>n.disabled=previous[i]);
      picked.textContent=old;
    }
  };
  $("choose-save").onclick=()=>{
    note("选择 "+label()+" 的世界文件夹，或直接选择含 region 和 entities 的维度目录。");
    phone.chooseSave(idx);
  };
  window.worldReady=()=>{
    resetWorld();document.querySelector('[data-access="disk"]').click();
    picked.textContent="已导入存档目录 · 本机副本";$("scan-path").value="已导入应用私有目录";
    $("world-dir").scrollIntoView({block:"center"});toast("维度备份导入完成");
  };
  $("choose-world").onclick=()=>phone.world();
  setKind(0);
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
  $("phone-refresh").onclick=window.phoneRefresh;
  phoneRefresh();
})();
