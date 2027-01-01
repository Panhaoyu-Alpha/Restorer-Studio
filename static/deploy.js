"use strict";
(() => {
  const el = id => $("site-" + id);
  async function call(op,args={}){
    // Never auto-replay a mutating operation, even if a WebView lost its response.
    if(op==="preview")return api("/api/site",{method:"POST",json:{op,...args}});
    const controller=new AbortController();
    const timeout=setTimeout(()=>controller.abort(),15000);
    try{return await api("/api/site",{method:"POST",json:{op,...args},signal:controller.signal})}
    finally{clearTimeout(timeout)}
  }
  const axes = ["x","y","z"];
  let mode="world", world=null, rotation=0, camera=0, review=null, serial=0, running=false, job="", timer, uploading=false;
  let customPosition=false,previewSerial=0;
  let cachedCells=null,cachedAngle=-1;
  window.siteBusy=()=>running;
  const log=(text,bad=false)=>{
    el("log").dataset.error=bad;
    el("log").textContent=text;
  };
  const error=e=>log(e.message,true);
  const center=()=>axes.map(k=>el(k).valueAsNumber);
  function draw(){
    const canvas=el("canvas");
    const cells=review?.cells || (plan ? model : []);
    const angle=(camera+(review?0:rotation/90))%4;
    // A coordinate/host edit changes the labels, not the projected geometry.
    if(!cells.length||cachedCells!==cells||angle!==cachedAngle){
      paint(canvas,cells,angle);
      cachedCells=cells;cachedAngle=angle;
    }
    if(!cells.length){
      const c=canvas.getContext("2d");
      c.textAlign="center";c.font="26px system-ui";c.fillStyle=getComputedStyle(canvas).getPropertyValue("--muted").trim() || "#507565";
      c.textBaseline="middle";
      c.fillText(plan?"暂无可见方块":"导入投影后点击「核对预览」",canvas.width/2,canvas.height/2);
    }
    el("pose").textContent=center().map(v=>Number.isInteger(v)?v:"—").join(" / ");
    el("name").textContent=schematic?.name||"建筑缩略图";
    el("turn").textContent="+"+rotation+"°";
    el("anchor").textContent=(plan?.config.y_mode||$("y-mode").value)==="base"?"底部中心":"建筑中心";
  }
  function reset(auto=false){
    clearTimeout(timer);
    serial++;
    review=null;
    showImpact(null);
    el("risk").hidden=true;
    el("recovery").hidden=true;
    el("probe-note").textContent="";
    if(!running){log("");el("task").hidden=true;}
    el("check").checked=false;
    el("start").disabled=el("check").disabled=true;
    el("report").dataset.ready=false;
    el("report").textContent=plan?"请核对预览，检查实际范围与写入内容。":"请先导入投影。核对预览时会自动生成计划。";
    draw();
    if(auto && plan && !running && mode!=="world" && el("host").value)
      timer=setTimeout(()=>preview().catch(error),420);
  }
  function copy(){
    customPosition=false;
    axes.forEach(k=>el(k).value=$("center-"+k).value);
    reset();
  }
  for(const k of axes){
    const group=document.createElement("div");
    group.innerHTML='<label>'+k.toUpperCase()+'<input type="number" step="1" id="site-'+k+'"></label><div></div>';
    el("pos").append(group);
    for(const sign of [-1,1]){
      const b=document.createElement("button");
      b.textContent=sign>0?"+":"−";
      b.setAttribute("aria-label",k.toUpperCase()+(sign>0?" 加一":" 减一"));
      b.onclick=()=>{
        if(!Number.isInteger(el(k).valueAsNumber))return log("请先填写完整的整数坐标",true);
        customPosition=true;
        el(k).value=el(k).valueAsNumber+sign;
        reset(true);
      };
      group.lastChild.append(b);
    }
  }
  el("copy").onclick=copy;
  window.siteUpdate=()=>{
    if(!running){
      if(customPosition)reset();else copy();
      updateSource();
    }
  };
  window.siteDraw=()=>{if(!running)draw()};
  el("view").onclick=()=>{camera=(camera+1)%4;draw()};
  for(const [k,n] of [["left",270],["right",90]])
    el(k).onclick=()=>{rotation=(rotation+n)%360;reset(true)};
  const routes={link:"https://www.microsoft.com/link",live:"https://login.live.com/oauth20_remoteconnect.srf",device:"https://www.microsoft.com/devicelogin"};
  const validCode=code=>/^[A-Z0-9-]{6,16}$/.test(code);
  let autoCode=false,currentDevice=null,currentAuth=null,visualDeadline=0,renewPending=false;
  const copied=new Set();
  function openPage(source){
    if(!source||!validCode(source.code)||!Object.prototype.hasOwnProperty.call(routes,source.route))return;
    if(window.StudioPhone?.verifyMicrosoft)window.StudioPhone.verifyMicrosoft(source.route,source.code);
    else window.open(routes[source.route]+(source.route==="device"?"":"?otc="+source.code),"_blank","noopener,noreferrer");
  }
  async function copyCode(source,auto=false){
    if(!source||!validCode(source.code))return;
    const box=el(source.panel),hint=el(source.panel+"-hint");
    if(auto&&(!autoCode||copied.has(source.id)||document.hidden||!box.getClientRects().length))return;
    copied.add(source.id);
    if(copied.size>16)copied.delete(copied.values().next().value);
    try{
      if(window.StudioPhone?.copyDeviceCode){
        if(!window.StudioPhone.copyDeviceCode(source.code))throw Error();
      }else if(navigator.clipboard?.writeText){
        await navigator.clipboard.writeText(source.code);
      }else{
        const selection=getSelection(),range=document.createRange();
        range.selectNodeContents(box);selection.removeAllRanges();selection.addRange(range);
        if(!document.execCommand("copy"))throw Error();
        selection.removeAllRanges();
      }
      if(box.textContent===source.code)hint.textContent=auto?"已自动复制，可在微软页面粘贴。":"已复制设备码。";
    }catch{
      copied.delete(source.id);
      if(box.textContent===source.code)hint.textContent=auto?"系统限制自动复制，请点「复制代码」。":"无法访问剪贴板，请长按代码复制。";
    }
  }
  function populate(panel,previous,code,route,id){
    if(!validCode(code)){el(panel).textContent="";el(panel+"-hint").textContent="";return null}
    if(previous?.id===id&&previous.route===route){
      if(autoCode)copyCode(previous,true);
      return previous;
    }
    const source={code,route,id,panel};
    el(panel).textContent=code;
    el(panel+"-hint").textContent="";
    copyCode(source,true);
    return source;
  }
  for(const k of ["auto-code","auto-now"]){
    el(k).onchange=()=>{
      autoCode=el(k).checked;
      el("auto-code").checked=el("auto-now").checked=autoCode;
      if(autoCode)copyCode(currentDevice||currentAuth,true);
    };
  }
  el("copy-device").onclick=()=>copyCode(currentDevice);
  el("copy-code").onclick=()=>copyCode(currentAuth);
  el("open-ms").onclick=()=>openPage(currentAuth);
  el("verify").onclick=()=>openPage(currentDevice);
  el("renew").onclick=async()=>{
    if(!currentDevice||renewPending)return;
    const old=currentDevice;
    stopPoll();
    renewPending=el("renew").disabled=true;
    el("verify").disabled=el("copy-device").disabled=true;
    try{
      await call("renew",{job,device:old.code});
      if(old===currentDevice)deviceUI({});
    }catch(e){error(e)}
    finally{
      renewPending=el("renew").disabled=false;
      el("verify").disabled=el("copy-device").disabled=false;
      if(running)poll(true);
    }
  };
  function deviceUI(s){
    const visible=s.state==="running"&&!el("cancel").disabled&&!renewPending&&validCode(s.device)&&s.device;
    const panel=el("device-panel");
    panel.hidden=!visible;
    const old=currentDevice;
    currentDevice=populate("device",old,visible,s.route||"device",job+"/"+s.device);
    el("renew").hidden=!s.renewable;
    if(!visible){visualDeadline=0;el("expiry").textContent="";return}
    if(currentDevice!==old){
      el("destination").textContent="验证地址　"+routes[currentDevice.route];
      panel.scrollIntoView({block:"nearest"});
    }
    // This clock is advisory. Only the backend decides the outcome.
    visualDeadline=s.remaining?performance.now()+s.remaining*1000:0;
    clock();
  }
  let authDeadline=0;
  function clock(){
    const left=Math.ceil((authDeadline-Date.now())/1000);
    el("auth-expiry").textContent=left>0?"剩余 "+Math.floor(left/60)+":"+String(left%60).padStart(2,"0"):"";
    if(authDeadline && left<=0){
      currentAuth=populate("code",currentAuth,"","","");
      authDeadline=0;
      el("authorization").hidden=true;
      el("account").textContent="正在确认设备授权结果…";
    }
    const t=Math.ceil((visualDeadline-performance.now())/1000);
    el("expiry").textContent=visualDeadline&&t>0?"建议在 "+Math.floor(t/60)+":"+String(t%60).padStart(2,"0")+" 内完成":"";
    if(visualDeadline&&t<=0){
      deviceUI({});
      log("正在向 ViaProxy 确认进度…");
      if(!document.hidden)poll(true);
    }
  }
  setInterval(clock,1000);
  document.addEventListener("visibilitychange",()=>{
    clock();
    if(!document.hidden)window.refreshAuthorization();
  });
  let authTimer,identity="",authSerial=0;
  function authUI(data){
    clearTimeout(authTimer);
    const key=data.stage+":"+String(data.name||"");
    if(identity && identity!==key&&!running&&mode==="player"&&el("identity").value==="microsoft")reset();
    identity=key;
    const busy=["waiting","code"].includes(data.stage);
    el("app-row").hidden=busy||data.configured||data.stage==="online";
    el("login").hidden=busy||data.stage==="online";
    el("logout").hidden=!busy&&data.stage!=="online";
    el("logout").textContent=busy?"取消登录":"退出账号";
    authDeadline=data.stage==="code"&&data.remaining?Date.now()+data.remaining*1000:0;
    el("authorization").hidden=data.stage!=="code";
    clock();
    currentAuth=populate("code",currentAuth,data.stage==="code"?data.code:"",data.route||"device","auth/"+data.code);
    el("account").textContent=data.message||"尚未登录";
    if(busy)authTimer=setTimeout(()=>auth("status"),1800);
  }
  async function auth(op){
    const request=++authSerial;clearTimeout(authTimer);
    if(op!=="status"){
      reset();
      authDeadline=0;
      currentAuth=populate("code",currentAuth,"","","");
      el("authorization").hidden=true;
      el("login").disabled=el("logout").disabled=true;
      el("account").textContent=op==="login"?"正在申请设备码…":"正在退出…";
    }
    try{
      const r=await api("/api/account",{method:"POST",json:{op,app:op==="login"?el("app").value.trim():undefined}});
      if(request!==authSerial)return;
      if(op==="login"){try{preferences.set("restorerPublicAppId",el("app").value.trim())}catch{}}
      authUI(r);
    }catch(e){
      if(request!==authSerial)return;
      el("account").textContent=e.message;
      if(op==="status"||identity.startsWith("code:")||identity.startsWith("waiting:"))
        authTimer=setTimeout(()=>auth("status"),3500);
    }finally{if(request===authSerial)el("login").disabled=el("logout").disabled=false}
  }
  try{el("app").value=preferences.get("restorerPublicAppId")||""}catch{}
  el("new-code").onclick=el("login").onclick=()=>auth("login");
  el("logout").onclick=()=>auth("logout");
  const phone=!!window.StudioPhone;
  if(phone)el("link").value="manual";

  let viaSession=null, loginUnavailable=false;
  const sameRole=()=>viaSession&&viaSession.name.toLowerCase()===el("role").value.trim().toLowerCase();
  function showLogin(){
    el("via-session").hidden=!viaSession&&!loginUnavailable;
    el("setup").hidden=el("identity").value==="via"&&!!viaSession;
    el("probe").textContent=viaSession||loginUnavailable?"重新测试登录":"只测试 ViaProxy 登录";
    el("probe-help").hidden=!!viaSession||loginUnavailable;
    if(!viaSession){
      el("via-name").textContent=loginUnavailable?"无法读取本机登录":"";
      el("via-time").textContent=loginUnavailable?"请重新测试，或退出以清除旧记录。":"";
      return;
    }
    el("via-name").textContent=viaSession.name;
    el("via-time").textContent=sameRole()?
        (viaSession.persistent?"已验证 · 已保存在本机":"已验证 · 仅本次运行可用"):"仅限已验证角色";
    el("probe-help").textContent="同一角色免验证。重新测试会清除登录。";
    el("probe-help").hidden=false;
  }
  function syncLogin(s){
    viaSession=s.via_session||null;
    loginUnavailable=!!s.via_unavailable;
    if(viaSession&&!el("role").value&&!review)el("role").value=viaSession.name;
    el("probe-help").textContent=s.via_reusable===false?
        "外接 Termux 配对仅核对角色，建造时需再次登录。":
        "可以直接建造，登录成功后自动保存在本机。也可先测试登录，不进服。";
    showLogin();
  }
  el("via-logout").onclick=async()=>{
    if(running||submitting||(!viaSession&&!loginUnavailable))return;
    stopPoll();
    reset();
    el("via-logout").disabled=true;
    try{
      syncLogin(await call("logout_via"));
      el("probe-note").dataset.error="false";
      el("probe-note").textContent="已退出 ViaProxy 登录。";
    }catch(e){error(e);poll(true)}
    finally{el("via-logout").disabled=false}
  };
  el("role").addEventListener("input",showLogin);
  let storedMethod="";
  function playerUI(){
    const local=el("identity").value==="local";
    el("private").hidden=!local;
    el("auto-row").hidden=local;
    const via=el("identity").value==="via",mcc=el("identity").value==="mcc";
    el("ms").hidden=local||via||mcc;
    el("companion").hidden=!via&&!mcc;
    el("probe-panel").hidden=!via;
    el("rules-row").hidden=mcc;
    if(via)showLogin();else el("setup").hidden=false;
    el("probe").disabled=!catalog.some(row=>row.id===version.value&&row.proxy);
    el("link-row").hidden=!mcc||phone;
    if(mcc){
      if(!storedMethod)storedMethod=el("method").value;
      el("method").value="commands";
    }else if(storedMethod){el("method").value=storedMethod;storedMethod=""}
    el("method").disabled=mcc;
    if(mode==="player")el("start").textContent=(mcc||via)?"确认连接并建造":"确认进服建造";
    const manual=el("link").value==="manual";
    if(autoCode&&el("identity").value==="microsoft")copyCode(currentAuth,true);
    el("setup").textContent=via?(phone?
      "无需配对启动器。首次使用将下载并校验 ViaProxy 3.5.1（约 51 MiB）。":
      "需要 Java，无需项目 ID。首次使用将下载并校验 ViaProxy 3.5.1（约 51 MiB）。"):
      (manual?"需同机 MCC 519。确认后保存脚本，在 MCC 进服后加载。安卓可使用 Termux + Ubuntu。":"首次确认后下载并校验 MCC 2.0 EA13，支持 26.1 至 26.3。只支持玩家指令，需原版英文反馈。");
    if(mcc&&manual)el("setup").textContent+=" 仅限 26.1 系列及 26.2，更新版本请选 ViaProxy。";
    el("policy").textContent=mcc&&manual?"角色需有指令权限，启用指令反馈，且目标区块已加载。任务结束后请手动退出 MCC。":el("method").value==="commands"?"使用角色已有的指令权限。请开启指令反馈，并提前加载目标区块。确认后进服，完成后退出。":"仅在角色原地 4.5 格以内使用快捷栏材料。只放置受支持的普通方块，需要空位和可见支撑面。不自动走路或拆除。";
  }
  el("link").onchange=el("identity").onchange=el("method").onchange=e=>{if(e.target===el("identity"))previousProxy="";playerUI();reset()};
  const version=el("version"),filter=el("filter"),sync=el("sync");
  const initial=JSON.parse($("java-catalog").textContent);
  let catalog=initial.versions,syncState=initial.state,lastBuild="",refreshing=false;
  const tracks={site:"release",ai:"release",read:"release"};
  const category=v=>v.type==="release"?"release":/-(pre|rc)-/.test(v.id)?"preview":"snapshot";
  const titles={all:"全部",release:"正式版",snapshot:"快照版",preview:"预发布 / RC"};
  // Filtering and following the latest supported version are independent.
  let section="all";
  let previousProxy="";
  function identitySupport(){
    if(mode!=="player")return;
    const row=catalog.find(v=>v.id===version.value);
    const who=el("identity"),link=el("link");
    const auto=!!row?.mccAuto&&!phone, manual=!!row?.mccManual;
    const option=(select,id)=>select.querySelector('option[value="'+id+'"]');
    option(who,"via").disabled=!row?.proxy;
    option(who,"mcc").disabled=!auto&&!manual;
    option(who,"mcc").textContent=phone||!initial.mccAuto?"正版 · MCC（至 26.2）":"正版 · MCC（至 26.3）";
    option(link,"auto").disabled=!auto;
    option(link,"manual").disabled=!manual;
    if((auto||manual)&&link.selectedOptions[0]?.disabled)link.value=auto?"auto":"manual";
    if(who.selectedOptions[0]?.disabled){
      if(!previousProxy)previousProxy=who.value;
      who.value="microsoft";
    }else if(previousProxy && who.value==="microsoft" && !option(who,previousProxy).disabled){
      who.value=previousProxy;previousProxy="";
    }
    let note="";
    if(row&&!row.proxy)note="快照请用正版直连（需获批的 Client ID）或获授权的离线私服。ViaProxy 和 MCC 仅支持正式版。";
    else if(row && !auto && !manual)note="此版本不支持 MCC。可用 ViaProxy、正版直连或获授权的离线私服。";
    else if(row && !manual && auto)note="此版本的 MCC 仅支持桌面自动模式。";
    el("direct").hidden=!note;
    el("direct").textContent=note;
    playerUI();
  }
  function updateSource(){
    const match=schematic&&catalog.find(v=>v.ready&&v.dataVersion===schematic.data_version);
    const label=match?"Java "+match.id:schematic?.data_version?"数据版本 "+schematic.data_version:"版本未知";
    el("source-name").textContent=schematic?.name||"尚未导入投影";
    el("source-action").textContent=schematic?"放置设置":"导入投影";
    el("source-note").textContent=schematic?label+" · "+(plan?number(plan.block_count)+" 格":schematic.size.join(" × ")):"选择建筑文件，再核对目标位置";
    $("source-version").textContent=label;
    const locked=mode==="world"&&world;
    el("match").hidden=!match||match.id===version.value;
    if(match){
      const unavailable=mode==="player"&&!match.player;
      el("match-note").textContent="投影来自 "+match.id+(unavailable?" · 进服待适配":locked?" · 存档版本已锁定":"");
      el("match-button").hidden=!!locked||unavailable;
      el("match-button").onclick=()=>{
        tracks.site="";section=category(match);
        selectVersion(match.id);reset();
      };
    }
  }
  el("source-action").onclick=()=>{
    if(schematic) {if(window.studioNavigate) window.studioNavigate("placement-section"); else $("placement-section").scrollIntoView();}
    else{$("file-input").dataset.from="site";$("file-input").click()}
  };
  function renderChoices(key,selected){
    const box=$(key+"-version"),site=key==="site",isPlayer=site&&mode==="player";
    const locked=site&&mode==="world"&&world;
    const old=box.value;
    const q=site&&!locked?filter.value.trim().toLowerCase().replace(/\s+/g,"-"):"";
    const allowed=v=>v.ready&&(!isPlayer||v.player);
    const latest=kind=>catalog.find(v=>category(v)===kind&&allowed(v));
    const channel=tracks[key];
    const active=locked?null:q?"all":section;
    const visible=site?catalog.filter(v=>locked?v.id===world.version:
      (active==="all"||category(v)===active)&&v.id.toLowerCase().includes(q)):catalog;
    const choices=visible.filter(allowed);
    if(locked)selected=world.version;
    else if(channel&&!q)selected=latest(channel)?.id;
    else selected=selected||old;
    if(!choices.some(v=>v.id===selected))selected=choices[0]?.id||"";
    const groups=new Map(),fragment=document.createDocumentFragment();
    for(const v of visible){
      const title=titles[category(v)];
      if(!groups.has(title)){
        const group=document.createElement("optgroup");
        group.label=title;groups.set(title,group);fragment.append(group);
      }
      const item=new Option(v.id+(!v.ready?" · 待同步":isPlayer&&!v.player?" · 待适配":""),v.id);
      item.disabled=!allowed(v);
      groups.get(title).append(item);
    }
    if(!visible.length)fragment.append(new Option("没有匹配版本",""));
    box.replaceChildren(fragment);
    box.value=selected;
    if(site){
      box.disabled=!!locked||!visible.length;
      filter.disabled=!!locked;
      el("version-title").textContent=isPlayer?"玩家进服 · Java 版本":"Java 版本";
      el("direct").hidden=!isPlayer;
    }
    const v=visible.find(v=>v.id===box.value);
    for(const btn of $(key+"-channels").querySelectorAll("button[data-track]")){
      const kind=btn.dataset.track;
      btn.setAttribute("aria-pressed",String((site?active:channel)===kind));
      btn.disabled=site?!!locked:!latest(kind);
    }
    const state={checking:"正在更新",offline:"离线列表",ready:"已同步",unsaved:"缓存写入失败",local:"本地列表"}[syncState]||"本地列表";
    const pending=visible.length-choices.length;
    const data=v?.dataVersion?" · 数据版本 "+v.dataVersion:"";
    const more=pending?" · "+pending+" 项待"+(isPlayer?"适配":"同步"):"";
    const summary=locked?"已匹配存档":site?(q?"匹配":titles[active])+" "+choices.length+" 项可用":"";
    const follow=site&&channel&&!locked&&!q&&active!=="all"?" · 跟随最新":"";
    $(key+"-version-info").textContent=(summary?summary+" · ":"")+state+follow+data+more;
    if(site){
      identitySupport();updateSource();
      if(old!==box.value&&!running)reset();
    }else if(key==="read"&&old!==box.value)box.dispatchEvent(new Event("input"));
  }
  for(const key of Object.keys(tracks)){
    const bar=$(key+"-channels"),box=$(key+"-version");
    if(key!=="site"){
      for(const [kind,title] of [["release","最新正式版"],["snapshot","最新快照"]]){
        const button=document.createElement("button");
        button.type="button";button.textContent=title;button.dataset.track=kind;
        bar.append(button);
      }
      const btn=document.createElement("button");btn.type="button";btn.textContent="刷新";
      btn.className="sync-all";btn.onclick=()=>loadVersions(true);bar.append(btn);
    }
    for(const button of bar.querySelectorAll("[data-track]")){
      button.onclick=()=>{
        const kind=button.dataset.track;
        tracks[key]=kind==="all"?"":kind;
        if(key==="site"){section=kind;filter.value=""}
        renderChoices(key);
        if(key==="site")reset();
      };
    }
    box.addEventListener("change",()=>{
      tracks[key]="";
      if(key==="site")filter.value="";
      renderChoices(key,box.value);
      if(key==="site")reset();
    });
  }
  function selectVersion(id){
    filter.value="";
    renderChoices("site",id);
  }
  window.useDesignVersion=id=>{
    if(running)return;
    section="all";tracks.site="";lastBuild=id;selectVersion(id);reset();
  };
  let versionTimer;
  async function loadVersions(force=false){
    if(refreshing)return;
    clearTimeout(versionTimer);
    refreshing=sync.disabled=true;
    document.querySelectorAll(".sync-all").forEach(b=>b.disabled=true);
    try{
      const data=await api("/api/site/versions",force?{method:"POST"}:{});
      if(!data?.versions?.length)throw Error("版本列表为空");
      catalog=data.versions;syncState=data.state;
    }catch{syncState="offline"}
    finally{refreshing=false}
    for(const key of Object.keys(tracks)){
      if(key==="site"&&(running||review||uploading))continue;
      renderChoices(key);
    }
    if(syncState==="checking"){versionTimer=setTimeout(()=>loadVersions(),1000);return}
    sync.disabled=false;document.querySelectorAll(".sync-all").forEach(b=>b.disabled=false);
  }
  filter.oninput=e=>{e.stopPropagation();section="all";tracks.site="";renderChoices("site");reset()};
  sync.onclick=()=>{reset();loadVersions(true)};
  function choose(next){
    if(mode===next||running)return;
    if(mode!=="world"||!world)lastBuild=version.value;
    mode=next;
    for(const [button,m] of [["remote","server"],["local","world"],["player","player"]])
      el(button).setAttribute("aria-pressed",String(mode===m));
    el("zip").hidden=mode!=="world";
    el("hosts").hidden=mode==="world";
    el("user").hidden=mode!=="player";
    el("admin").hidden=el("port-row").hidden=mode!=="server";
    el("password").value="";
    selectVersion(mode==="world"&&world?world.version:lastBuild);

    el("start").textContent=mode==="player"?"确认进服建造":mode==="server"?"确认写入服务器":"确认生成副本";
    if(mode==="player"){playerUI();auth("status")}
    else el("direct").hidden=true;
    reset();
  }
  el("local").onclick=()=>choose("world");
  el("remote").onclick=()=>choose("server");
  el("player").onclick=()=>choose("player");
  const shortcut=$("mobile-login");
  if(shortcut)shortcut.onclick=event=>{
    event.preventDefault();
    if(running){document.querySelector(".md-nav a[href='#site']").click();return}
    window.studioNavigate?.("site");
    choose("player");
    const target=el("identity").value==="via"?el("role"):el("identity");
    target.scrollIntoView({block:"center"});
  };
  el("form").oninput=e=>{
    if([el("file"),el("password"),el("auto-code")].includes(e.target))return;
    if([el("host"),el("port"),el("game"),el("nickname")].includes(e.target)){el("password").value="";el("authorized").checked=false}
    const moved=axes.includes(e.target.id.slice(5));
    if(moved)customPosition=true;
    reset(moved);
  };
  el("file").onchange=async()=>{
    const f=el("file").files[0]; if(!f)return;
    if(!world)lastBuild=version.value;
    world=null;selectVersion(lastBuild);reset();
    uploading=el("file").disabled=el("preview").disabled=true;
    el("file-label").textContent="正在检查 "+f.name;
    try{
      if(f.size>1024*1024*1024)throw Error("请选择不超过 1 GiB 的 ZIP");
      const info=await api("/api/site/upload",{method:"POST",headers:{"Content-Type":"application/zip"},body:f});
      if(!catalog.some(row=>row.id===info.version&&row.ready)){
        const data=await api("/api/site/versions");
        catalog=data.versions;syncState=data.state;
      }
      world=info;
      el("file-label").textContent=world.name+" · Java "+world.version+" · "+f.name;
      if(mode==="world")selectVersion(world.version);
      reset();
      if(mode==="world")log("存档已识别。点击「核对预览」检查目标区块。");
    }catch(e){error(e);el("file-label").textContent="重新选择世界 ZIP"}
    finally{el("file").value="";uploading=el("file").disabled=el("preview").disabled=false}
  };
  async function preview(){
    if(uploading||running||planning||loadingDocument)return;
    const sequence=++previewSerial;
    reset();
    if(!schematic)throw Error("请先在页面顶部导入投影或打开灯塔示例");
    if(!plan){
      el("preview").disabled=true;
      try{await makePlan(true)}finally{el("preview").disabled=uploading||running}
      if(!plan)return;
    }
    if(sequence!==previewSerial||running||uploading)return;
    if(!version.value||version.selectedOptions[0]?.disabled)throw Error("请先选择已适配的目标版本");
    if(!center().every(Number.isInteger))throw Error("请填写完整的 XYZ 整数坐标");
    if(mode==="world"&&!world)throw Error("请先选择 Java 世界 ZIP");
    const current=serial;
    const opts={mode,world:world?.id,host:el("host").value.trim(),game:+el("game").value,port:+el("port").value,
      version:el("version").value,dim:el("dim").value,load:el("load").checked,center:center(),turn:rotation,plan:planId};
    if(mode==="player")Object.assign(opts,{method:el("method").value,identity:el("identity").value,link:el("link").value,name:el(el("identity").value==="local"?"nickname":"role").value.trim(),authorized:el("authorized").checked,accept_rules:el("accept-rules").checked});
    if(mode==="world")opts.protect=el("protect").checked;
    log(mode==="world"?"正在逐区块比对存档，原件不会改动…":"正在生成预览…");
    el("preview").disabled=true;
    let r;
    try{r=await call("preview",opts)}
    catch(e){if(current===serial&&sequence===previewSerial)throw e;return}
    finally{if(sequence===previewSerial)el("preview").disabled=uploading||running}
    if(current!==serial||sequence!==previewSerial||planId!==opts.plan)return;
    review=r;draw();showImpact(r);
    const summary=[r.title+"　·　"+opts.version+" / "+el("dim").selectedOptions[0].textContent,
      "范围　"+r.lo.join(", ")+"  →  "+r.hi.join(", "),
      number(r.count)+" 格 · "+number(r.tiles)+" 方块实体 · "+number(r.entities)+" 实体 · "+r.chunks+" 区块",
      (r.keep||opts.method==="hand"?"仅放置到空气":"替换目标方块")+" · 追加旋转 "+rotation+"°"+(r.air?" · 含 "+r.air+" 格空气":"")];
    if(mode==="server")summary.push(r.commands+" 条指令 · 确认后检查服务器版本与权限"+(opts.load?" · 允许临时加载":""));
    if(mode==="player")summary.push(({local:"离线私服",via:"ViaProxy 3.5.1 · 本机临时代理",mcc:opts.link==="auto"?"MCC EA13 · 后台启动":"MCC 519 · 手动配对",microsoft:"正版账号"})[opts.identity]+" · "+(opts.method==="hand"?"仅向空气放置，消耗快捷栏材料":r.commands+" 条玩家指令，服务器确认后继续"));
    if(mode==="player"&&opts.identity!=="mcc")summary.push(opts.accept_rules?"进服时自动确认服务器规则":"遇到服务器规则时停止");
    if(r.slots)summary.push("投影中含 "+r.slots+" 个有物品的槽位。");
    if(r.unknown)summary.push(r.unknown+" 个容器没有 Items 数据，无法推断原有物品。");
    if(r.keep && r.entities)summary.push("仅空气限制只影响方块，实体仍会生成。");
    el("risk").hidden=!r.mismatch;
    if(r.mismatch)el("risk").textContent="投影数据版本 "+r.source+" 与目标不同，方块和物品不会自动转换。";
    if(r.step>1)summary.push("缩略图已抽样，写入使用完整计划。");
    el("report").textContent=summary.join("\n");
    el("report").dataset.ready=true;
    el("check").disabled=false;
    log("");
    if(r.impact)el("impact").scrollIntoView({block:"start"});
  }
  el("preview").onclick=()=>preview().catch(error);
  $("impact-protect").onclick=async()=>{
    if(!review?.impact||running)return;
    el("protect").checked=true;
    try{
      await preview();
    }catch(e){error(e)}
  };
  el("check").onchange=()=>el("start").disabled=!(review&&el("check").checked);
  function lock(value){
    running=el("form").disabled=el("preview").disabled=value;
    el("task").hidden=!value;
    el("source-action").disabled=value;
    el("start").hidden=el("preview").hidden=value;
    if(value)el("save").hidden=true;
    $("impact-protect").disabled=value;
    el("cancel").hidden=el("meter").hidden=!value;
    if(!value){
      el("cancel").disabled=false;
      el("cancel").textContent="取消任务";
      el("phases").hidden=true;
    }
    el("check").disabled=el("start").disabled=true;
    el("check").checked=false;
  }
  let bridge="",bridgeFile="";
  const phases=["via_start","via_code","via_profile","via_connect"];
  const phaseTitles=["启动 ViaProxy","等待微软验证","核对 Java 版角色","连接服务器与建造"];
  function phaseUI(s){
    const index=phases.indexOf(s.phase);
    const row=el("phases");
    row.children[1].textContent=s.reused?"复用登录":"微软验证";
    row.lastElementChild.textContent=s.probe?"结束测试":"进服";
    row.hidden=!running||index<0;
    el("task-title").textContent=phaseTitles[index]||(s.device?"等待授权":"建造任务进行中");
    if(s.probe)el("report").textContent="本次只核对角色，不会连接游戏服务器。";
    if(s.probe)el("task-title").textContent="登录测试 · "+(phaseTitles[index]||"准备中");
    if(!row.hidden){
      [...row.children].forEach((item,i)=>{
        if(i===index)item.setAttribute("aria-current","step");
        else item.removeAttribute("aria-current");
        item.classList.toggle("passed",i<index);
      });
    }
    el("meter").hidden=!running||(index>=0&&s.total<=1);
    el("recovery").hidden=!(s.state==="error"&&s.retryable&&s.phase==="via_error"&&mode==="player"&&el("identity").value==="via");
    if(!el("recovery").hidden){
      el("recheck").textContent=s.probe?"返回登录测试":"重新核对预览";
      el("retry-note").textContent=s.probe?"请核对角色名，测试不会自动重试。":"核对后仍需手动确认，任务不会自动重试。";
      el("recheck").onclick=s.probe?()=>el("role").scrollIntoView({block:"center"}):()=>preview().catch(error);
    }
  }
  // Only one active status request. Renew, cancel and start invalidate older replies.
  let pollTimer, inflight=null, generation=0, submitting=false, uncertain=false, downloadJob="";
  function stopPoll(){
    clearTimeout(pollTimer);
    generation++;
    if(inflight)inflight.abort();
    inflight=null;
  }
  el("bridge").onclick=async()=>{
    if(bridge&&running)await download(new Blob([bridge],{type:"text/plain;charset=utf-8"}),bridgeFile);
  };
  function update(s){
    if(s.state==="idle"){
      if(running){
        deviceUI({});
        el("pair-panel").hidden=true;
        job=bridge=downloadJob="";
        lock(false);phaseUI(s);reset();
        log("本机服务未找到当前任务。请先检查目标和实际进度，再重新预览。",true);
      }
      return;
    }
    if(job&&job!==s.job&&running&&s.state!=="running")return;
    if(s.job!==job)el("cancel").disabled=false;
    job=s.job;
    if(!el("cancel").disabled)el("cancel").textContent=s.probe?"取消登录测试":"取消任务";
    downloadJob=s.download?s.download_job||s.job:"";
    deviceUI(s);
    el("pair-panel").hidden=!s.script;
    bridge=s.script||"";
    bridgeFile=s.via?"RestorerVia.py":"Restorer.cs";
    if(bridge){
      el("bridge").textContent="保存 "+bridgeFile;
      el("help").textContent=s.via?
        "保存到 Download，替换旧文件。首次在 Termux 执行\npkg install python openjdk-21\ntermux-setup-storage\n每次任务执行\npython ~/storage/downloads/RestorerVia.py\n保持 Termux 运行，返回此处完成授权。":
        "将文件放在 MCC 工作目录，替换旧文件。用自己的账号登录目标服务器后，在 MCC 输入 /script Restorer.cs 。完成后手动退出 MCC。";
    }
    lock(s.state==="running");
    phaseUI(s);
    el("task-count").textContent=s.total>1?number(s.done)+" / "+number(s.total):"";
    el("meter").max=s.total||1;
    el("meter").value=s.done||0;
    const msg=running&&el("cancel").disabled?"正在取消…":s.message;
    if(el("log").textContent!==msg||el("log").dataset.error!==String(s.state==="error"))log(msg,s.state==="error");
    if(s.probe&&!running){
      el("probe-note").textContent=msg;
      el("probe-note").dataset.error=String(s.state==="error");
    }
    el("save").hidden=!s.download;
    if(s.download)el("save").textContent=s.download_job?"保存上次生成的 ZIP":"保存建造后的 ZIP";
    if(running)pollTimer=setTimeout(poll,document.hidden?2500:650);
    else {
      review=null;
      showImpact(null);
      el("report").dataset.ready=false;
      updateSource();
    }
  }
  async function poll(fresh=false,onlyRunning=false){
    if(submitting||renewPending||(inflight&&!fresh))return;
    stopPoll();
    const id=generation, controller=inflight=new AbortController();
    const timeout=setTimeout(()=>controller.abort(),9000);
    const revision=serial;
    try{
      const s=await api("/api/site",{method:"POST",json:{op:"status"},signal:controller.signal});
      if(id!==generation)return;
      syncLogin(s);
      if(onlyRunning&&s.state!=="running")return;
      if(uncertain){
        uncertain=false;
        if(s.state!=="running"&&job!==s.job){
          lock(false);reset();
          log("未确认任务已启动，请检查当前进度和目标世界，再重新核对预览。",true);
          return;
        }
      }
      if(!running&&s.state!=="running"&&(revision!==serial||review)){
        if(s.download){downloadJob=s.download_job||s.job;el("save").hidden=false}
        return;
      }
      update(s);
    }catch{
      if(id!==generation)return;
      if(running)log("正在重新获取进度，请勿重复提交…",true);
      pollTimer=setTimeout(poll,2300);
    }finally{
      clearTimeout(timeout);
      if(id===generation)inflight=null;
    }
  }
  let resumeTimer;
  window.refreshAuthorization=()=>{
    clearTimeout(resumeTimer);
    resumeTimer=setTimeout(()=>{
      if(running)poll(true);
      else if(!submitting)poll(true,true);
      if(mode==="player"&&el("identity").value==="microsoft"&&!el("login").disabled)auth("status");
    },60);
  };
  el("refresh").onclick=()=>{log("正在核对授权状态…");poll(true)};
  async function submit(op,params){
    const probe=op==="test_via";
    stopPoll();
    submitting=true;
    job=params.key||"";
    lock(true);
    el("cancel").disabled=true;
    if(probe)el("report").textContent="本次只核对角色，不会连接游戏服务器。";
    el("task-title").textContent=probe?"正在准备登录测试":"正在提交建造任务";
    el("cancel").textContent=probe?"取消登录测试":"取消任务";
    el("meter").removeAttribute("value");
    log(probe?"正在启动 ViaProxy，不会连接目标服务器。":"正在提交已确认的任务…");
    el("task").scrollIntoView({block:"center"});
    try{
      const response=await call(op,params);
      if(probe)syncLogin({via_session:null});
      el("cancel").disabled=false;
      update(response);
    }catch(e){
      el("cancel").disabled=false;
      if(e.httpStatus>=400&&e.httpStatus<500){
        lock(false);reset();error(e);
        el("save").hidden=!downloadJob;
        if(probe){
          el("probe-note").textContent=e.message;
          el("probe-note").dataset.error="true";
        }
        setTimeout(()=>{if(!running)poll(true,true)},100);
      }else{
        uncertain=true;
        log("正在确认任务是否已启动，请勿重复提交…",true);
      }
    }finally{
      submitting=false;
      if(uncertain)poll(true);
    }
  }
  el("probe").onclick=async()=>{
    if(running||planning||loadingDocument||uploading||mode!=="player"||el("identity").value!=="via")return;
    const name=el("role").value.trim();
    if(!/^[a-zA-Z0-9_]{3,16}$/.test(name)){
      el("probe-note").dataset.error="true";
      el("probe-note").textContent="请先填写本人的 Java 版角色名（3～16 位字母、数字或下划线）。";
      el("role").focus();
      return;
    }
    reset();
    await submit("test_via",{name,version:version.value});
  };
  el("start").onclick=async()=>{
    if(!review||!el("check").checked||running||planning||loadingDocument||uploading)return;
    const password=el("password").value;
    if(mode==="server"&&!password)return log("请填写 RCON 密码",true);
    el("password").value="";
    await submit("start",{key:review.key,confirm:true,password:mode==="server"?password:undefined});
  };
  el("cancel").onclick=async()=>{
    if(!running||el("cancel").disabled)return;
    const key=job;
    stopPoll();
    deviceUI({});
    el("cancel").disabled=true;
    el("cancel").textContent="正在取消…";
    try{await call("cancel",{job:key})}
    catch(e){
      if(key===job && running){
        el("cancel").disabled=false;el("cancel").textContent="取消任务";error(e);
      }
    }finally{if(running&&key===job)poll(true)}
  };
  el("save").onclick=async()=>{
    if(!downloadJob)return;
    const savedJob=downloadJob;
    el("save").disabled=true;
    try{
      if(window.StudioPhone?.saveWorld){window.StudioPhone.saveWorld(savedJob);return;}
      if(!window.StudioPhone){
        const result=await call("ticket",{job:savedJob});
        const a=document.createElement("a");
        a.href="/api/site/save?ticket="+result.ticket;
        a.download="Restorer-world.zip";
        a.click();return;
      }
      const r=await fetch("/api/site/download?job="+encodeURIComponent(savedJob),{headers:{"X-Restorer-Token":token}});
      if(!r.ok)throw Error((await r.json()).error);
      await download(await r.blob(),"Restorer-world.zip");
    }catch(e){error(e)}finally{el("save").disabled=false}
  };
  window.addEventListener("appearancechange",()=>{cachedCells=null;draw()});
  copy();
  for(const key of Object.keys(tracks))renderChoices(key);
  loadVersions();
  poll();
})();
