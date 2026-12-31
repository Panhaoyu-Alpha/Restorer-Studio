"use strict";
(() => {
  const source = $("scan-source"),
    call = (op, args = {}) =>
      api("/api/capture", { method: "POST", json: { op, ...args } });
  let peers = [],
    scan = {},
    timer;
  const selected = () => peers.find((p) => p.pid === source.value);
  const modes = {
    disk: "本地备份",
    rcon:"RCON · 只读",
    integrated: "内置服务端",
    servux: "Servux",
    vanilla: "原版 NBT 查询",
    visible: "可见数据 · 部分 NBT",
    multiplayer: "多人游戏",
  };
  const gameList = $("scan-game"),
    protocol = $("scan-protocol");
  const delay = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  async function games() {
    const prev = gameList.value,
      data = await api("/api/processes?all=0");
    gameList.replaceChildren();
    for (const p of data.processes.filter((p) => p.likely_minecraft)) {
      gameList.add(
        new Option((p.version || "Minecraft") + " · PID " + p.pid, p.pid),
      );
    }
    if (!gameList.length)
      gameList.add(new Option("未找到游戏，请进入世界后刷新", ""));
    else if ([...gameList.options].some((x) => x.value === prev))
      gameList.value = prev;
  }
  bind("scan-refresh", games);
  async function connectGame(id){
    if (!id) throw Error("请进入世界并刷新进程");
    $("agent-note").textContent = "正在连接本机游戏…";
    try {
      if(window.StudioPhone)await discover();
      if(!window.StudioPhone||!peers.some(p=>p.pid===id))
        await call("connect", { pid: id, jdk_path: $("jdk-path").value.trim() });
      for (let i = 0; i < 10; i++) {
        await discover();
        if (peers.some((p) => p.pid === id)) {
          source.value = id;
          access="auto";resetAuth();sessionKey="";
          show();
          $("agent-note").textContent = "已启用采集 · PID " + id;
          return;
        }
        await delay(300);
      }
      throw Error("尚未收到心跳，进入世界后请刷新采集端");
    } catch (e) {
      $("agent-note").textContent = e.message;
      $("scan-help").open = true;
      throw e;
    }
  }
  bind("scan-connect",()=>connectGame(gameList.value));
  if(window.StudioPhone)window.connectPhoneGame=async pid=>{
    const id=String(pid);
    await games();
    if(![...gameList.options].some(x=>x.value===id))throw Error("游戏已退出，请进入世界后刷新");
    gameList.value=id;
    await connectGame(id);
  };
  bind("scan-stop", async () => {
    const game = selected();
    if (!game) return;
    await call("stop", { pid: game.pid, session: game.session });
    await delay(750);
    await discover();
    $("agent-note").textContent = selected()
      ? "已请求停止，请保持游戏运行并刷新采集端"
      : "采集已停止，退出游戏后 Agent 卸载";
  });
  call("launch")
    .then((r) => ($("scan-arg").value = r.argument))
    .catch((e) => ($("scan-arg").placeholder = e.message));
  bind("scan-copy", async () => {
    $("scan-arg").select();
    try {
      await navigator.clipboard.writeText($("scan-arg").value);
      toast("JVM 参数已复制");
    } catch {
      toast("已选中参数，请手动复制");
    }
  });
  let menu = null,
    sessionKey = "";
  const guide=$("access-choices"), rec=$("access-choose");
  let access="auto", connected=false;
  const isAdmin=()=>source.value==="rcon";
  const allowed=p=>!!p&&p.mode==="multiplayer"&&p.canQuery===true;
  function resetAuth(){
    $("read-password").value="";
    $("read-ok").checked=false;
  }
  function advise(){
    const p=selected(), multiplayer=p?.mode==="multiplayer", single=p?.mode==="integrated";
    const a=$("access-help");
    for(const b of guide.children)b.setAttribute("aria-pressed",String(b.dataset.access===access));
    $("access-badge").textContent=isAdmin()?"需单独授权":single?"单人世界":allowed(p)?"游戏报告可查询 NBT":multiplayer?"仅确认可见数据":access==="disk"?"离线读取":"等待选择";
    $("access-refresh").hidden=isAdmin()||access==="disk";
    $("scan-agent").hidden=isAdmin()||access==="disk";
    rec.hidden=true;
    if(isAdmin()){
      a.textContent="只读 RCON · 填写实际版本和端口，核对选区，再点「开始采集」。没有投影时可先导出记录包。";return;
    }
    if(access==="disk"){
      a.textContent="建议使用已关闭的维度副本。选择同时包含 region 和 entities 的目录，即可读取已保存的物品和实体，无需运行游戏。";return;
    }
    if(!p){
      if(peers.length>1){a.textContent="发现多个游戏会话，请在采集来源中按 PID 选择目标世界。";return;}
      a.textContent=access==="integrated"?"进入单人世界，选中下面的游戏进程并连接。可读取内置服务端，不必开启作弊。":
       access==="visible"?"连接游戏后使用「可见数据」。可手动记录已获准打开的容器，未同步的字段将保持未知。":
       access==="vanilla"?"请先连接目标多人游戏。工具会检查游戏报告的原版查询权限，无权限时可改选普通玩家。":
       (connected?"未检测到已连接游戏。":"不清楚权限也可以开始。")+"进入世界后选择下方游戏进程，点「连接并启用采集」。如果有已关闭的世界副本，直接选「有存档备份」。";
      if(window.StudioPhone)a.textContent+=" 安卓请先在「启动器」完成 FCL 或 ZL2 配对。";
      return;
    }
    if(single){
      a.textContent="已识别单人世界，建议从内置服务端读取方块、库存和实体。保持游戏运行、选区已加载，再输入两个角点。";return;
    }
    if(access==="integrated"){
      a.textContent="当前连接的是多人游戏。请切换单人世界并重新连接，或点击下方按钮改用此会话支持的方式。";
      rec.hidden=false;return;
    }
    if(access==="vanilla"&&!allowed(p)){
      a.textContent="尚未检测到原版 NBT 查询权限。若刚获授权，请重新检查。也可切换至「普通玩家」采集可见字段。";
      rec.hidden=false;rec.textContent="改用普通玩家方式";return;
    }
    if(protocol.value==="servux"){
      a.textContent="已手动选择 Servux。只有服务器安装并开放相关通道时才可用。";return;
    }
    a.textContent=protocol.value==="vanilla"?"推荐原版 NBT 查询。会逐项读取已加载方块实体与已追踪实体。若服务端拒绝，先检查权限，或切换至普通玩家方式。":
      "可见数据模式。要保存箱内物品，请瞄准箱子约一秒、正常打开，等库存同步，再点「检查窗口 → 确认记录」。未知库存不会按空箱统计。";
    if(allowed(p)&&protocol.value==="visible"&&access!=="visible"){rec.hidden=false;rec.textContent="使用原版查询";}
  }
  function choose(role){
    access=role;
    resetAuth();
    rec.textContent="使用推荐方式";
    if(role==="disk"||role==="rcon")source.value=role;
    else{
      let p=selected();
      if(role==="integrated"&&p?.mode!=="integrated")p=peers.find(x=>x.mode==="integrated");
      if(["visible","vanilla"].includes(role)&&p?.mode!=="multiplayer")p=peers.find(x=>x.mode==="multiplayer");
      source.value=p?.pid||"";
    }
    sessionKey="";
    show();
  }
  guide.onclick=e=>{if(e.target.dataset.access)choose(e.target.dataset.access);};
  rec.onclick=()=>choose("auto");
  bind("access-refresh",async()=>{
    await games();
    await discover(true);
    connected=true;
    advise();
  });
  $("read-output").onchange=()=>{
    const merge=$("read-output").value==="plan";
    $("read-help").textContent=merge?"先用同版本投影生成预演，再点「取当前投影范围」。逐格验证投影给出的状态，读取方块实体及投影包含的实体种类，生成新文件。":"不需要投影。导出方块实体和指定实体的 NBT 与 JSON 记录，不包含普通方块布局。实体类型留空只读取方块实体。";
    estimate();
  };
  for(const id of ["host","game","port","version","dim","output","types"]){
    $("read-"+id).addEventListener("input",()=>{$("read-ok").checked=false;});
  }
  function adminArgs(){
    if(!$("read-ok").checked)throw Error("请先确认你有权使用该服务器的 RCON");
    if(!$("read-host").value.trim()||!$("read-password").value)throw Error("请在本机填写主机地址和本次密码");
    const opts={host:$("read-host").value.trim(),game:+$("read-game").value,port:+$("read-port").value,
      dim:$("read-dim").value,version:$("read-version").value,output:$("read-output").value,
      entity_types:$("read-types").value.trim(),plan_id:planId,password:$("read-password").value,authorized:true};
    if(opts.output==="plan"&&!plan)throw Error("请先在编辑器生成同版本的参照投影");
    resetAuth();
    return opts;
  }
  function resetMenu() {
    menu = null;
    $("menu-record").disabled = true;
    $("menu-status").textContent =
      "本次会话已记录 " +
      (selected()?.recorded || 0) +
      " 个方块，记录保留 10 分钟。";
  }
  protocol.onchange = () => {
    $("menu-card").hidden = protocol.value !== "visible";
    $("protocol-hint").textContent =
      protocol.value === "visible"
        ? "仅采集已加载的方块、公开标签及可见实体。未记录的库存未知，实体属性可能不全。"
        : protocol.value === "servux"
          ? "仅适用于已有 Servux 的 26.4.1 服务器，开始时验证通道和权限。"
          : "逐项读取方块实体和已追踪实体，需要游戏管理员权限。采集时请勿使用 F3+I。";
    resetMenu();
    advise();
  };
  bind("menu-check", async () => {
    const prior = selected();
    await discover();
    const peer = selected();
    if (!peer || prior?.session !== peer.session || !peer.menu)
      throw Error(
        "未识别到匹配的容器。请瞄准一秒再打开，等待物品同步，不要拿起物品。",
      );
    menu = peer.menu;
    $("menu-status").textContent =
      menu.block +
      " · " +
      menu.position.join(" ") +
      " · " +
      menu.slots +
      " 格。请确认是当前打开的容器。";
    $("menu-record").disabled = false;
  });
  async function menuAction(action) {
    const peer = selected();
    if (!peer) throw Error("请刷新采集端");
    const res = await call("menu", {
      action,
      session: peer.session,
      pid: peer.pid,
      menu,
    });
    peer.recorded = res.recorded;
    resetMenu();
    $("menu-status").textContent =
      (action === "clear"
        ? "记录已清空。"
        : "已记录 " + res.slots + " 条物品。") + $("menu-status").textContent;
  }
  $("menu-record").onclick = async () => {
    $("menu-record").disabled = true;
    try {
      await menuAction("record");
    } catch (e) {
      resetMenu();
      toast(e.message, true);
    }
  };
  bind("menu-clear", async () => {
    if (confirm("清空当前会话的容器记录？")) await menuAction("clear");
  });
  function show() {
    const game = selected();
    if(!isAdmin())resetAuth();
    protocol.querySelector("option[value=servux]").hidden =
      game?.game !== "26.4.1";
    const key = game?.session || source.value;
    const permission=allowed(game);
    protocol.querySelector("option[value=vanilla]").disabled=!permission;
    if(!permission && protocol.value==="vanilla")protocol.value="visible";
    if (key !== sessionKey) {
      sessionKey = key;
      protocol.value = access!=="visible"&&permission ? "vanilla" : "visible";
    }
    protocol.onchange();
    $("world-dir").hidden = source.value!=="disk";
    $("scan-admin").hidden=!isAdmin();
    $("read-output").onchange();
    advise();
    $("use-a").disabled = $("use-b").disabled = !game;
    $("scan-stop").hidden = !game;
    $("remote-options").hidden = game?.mode !== "multiplayer";
    $("source-hint").textContent = !game && source.value!=="disk" ? "" : !game
      ? "离线模式仅需粘贴已关闭的维度备份路径，无需连接游戏。"
      : (game.game || "") +
        " · " +
        game.dimension +
        "  ·  DataVersion " +
        game.version +
        "  ·  玩家 " +
        game.player.join(" ") +
        "  ·  " +
        (game.busy ? "采集中" : "等待请求");
  }
  async function discover(first = false) {
    const prev = source.value;
    peers = (await call("clients")).clients;
    source.replaceChildren(new Option("选择采集来源",""),new Option("本地维度备份 · Anvil","disk"),new Option("RCON · 授权只读","rcon"));
    peers.forEach(p=>source.add(new Option(modes[p.mode]+" · PID "+p.pid,p.pid)));
    const wanted=peers.filter(p=>access==="integrated"?p.mode==="integrated":
      ["visible","vanilla"].includes(access)?p.mode==="multiplayer":true);
    if(access==="disk"||access==="rcon")source.value=access;
    else if(peers.some(p=>p.pid===prev))source.value=prev;
    else if(first&&wanted.length===1)source.value=wanted[0].pid;
    else source.value="";
    if(first&&access==="auto")sessionKey="";
    show();
  }
  source.onchange = ()=>{
    access=["disk","rcon"].includes(source.value)?source.value:"auto";
    resetAuth();sessionKey="";show();
  };
  protocol.addEventListener("change",()=>{
    if(selected()?.mode==="multiplayer")access=protocol.value==="servux"?"auto":protocol.value;
    advise();
  });
  bind("discover", async () => {
    await discover(true);
    if (!peers.length) toast("未发现采集端，请进入世界并保持游戏未暂停");
  });
  function range() {
    const a = coords("scan-a"),
      b = coords("scan-b");
    const size = a.map((n, i) => Math.abs(n - b[i]) + 1);
    const n = size.reduce((x, y) => x * y, 1),
      chunks = [0, 2].reduce(
        (v, i) =>
          v * (Math.abs(Math.floor(a[i] / 16) - Math.floor(b[i] / 16)) + 1),
        1,
      );
    if(isAdmin()&&n>4096)throw Error("RCON 只读采集最多 4096 格");
    if (n > 250000 || chunks > 128)
      throw Error("请缩小选区，最多 25 万格、128 个区块");
    $("estimate").textContent =
      size.join(" × ") + "  ·  " + number(n) + " 格  ·  " + chunks + " 区块";
    if(isAdmin())$("estimate").textContent+=" · 最多约 20 条查询/秒，已加载区块限定";
    return { a, b };
  }
  function estimate() {
    try {
      range();
    } catch (err) {
      $("estimate").textContent = err.message;
    }
  }
  $("scan-a").oninput = $("scan-b").oninput = ()=>{$("read-ok").checked=false;estimate();};
  $("use-plan").onclick = () => {
    if (!plan) return toast("请先生成投影预演");
    $("read-ok").checked=false;
    $("scan-a").value = plan.world_min.join(" ");
    $("scan-b").value = plan.world_max.join(" ");
    estimate();
  };
  for (const k of ["a", "b"])
    $("use-" + k).onclick = async () => {
      try {
        const last = selected();
        await discover();
        if (!selected() || selected().session !== last?.session)
          throw Error("游戏会话变化，请重新取点");
        $("scan-" + k).value = selected().player.join(" ");
        estimate();
      } catch (e) {
        toast(e.message, true);
      }
    };
  function draw(data) {
    clearTimeout(timer);
    scan = data;
    const running = data.state === "running",
      ready = data.state === "ready";
    $("scan-start").disabled = running||!!window.phoneReading;
    $("scan-cancel").hidden = !running;
    $("scan-report").hidden = true;
    $("scan-diff").hidden =
      $("scan-save").hidden =
      $("scan-load").hidden =
        !ready;
    $("scan-save").textContent=data.records?"下载 NBT 记录包":"下载投影";
    $("scan-load").hidden=$("scan-diff").hidden=!ready||!!data.records;
    $("scan-gaps").hidden=!ready||!data.missing?.length;
    $("gap-list").textContent=(data.missing||[]).map(p=>p.join(" ")).join("\n")+(data.unknown>100?"\n仅列出前 100 个位置":"");
    $("scan-progress").max = data.total || 1;
    $("scan-progress").value = data.done || 0;
    $("scan-status").textContent = ready
      ? data.records?"已生成 NBT 记录包":"已采集 " + number(data.blocks) + " 个非空气方块"
      : running
        ? data.done + " / " + data.total + (data.mode==="rcon"?" 格":" 区块")
        : data.state === "error"
          ? "采集未完成"
          : data.state==="cancelled"?"已取消":"准备采集";
    $("scan-tag").textContent =
      (modes[data.mode] || "CAPTURE STATUS") +
      (data.version ? "  /  " + data.version : "");
    if (ready)
      $("scan-result").textContent =
        (data.mode==="rcon"?((data.records?"记录包不含普通方块。":"方块布局来自参照投影。")+(data.entityTypes?.length?"查询种类 "+data.entityTypes.join(", ")+"。":"未查询普通实体。")):"")+
        (data.mode === "visible"
          ? "部分数据，无法保证隐藏物品或实体属性完整。"
          : "") +
        data.tiles +
        " 个方块实体 · " +
        data.slots +
        " 条容器物品 · " +
        data.entities +
        " 个实体组。" +
        (data.unknown
          ? "有 " + data.unknown + " 个容器未提供 Items，无法判断是否为空。"
          : "") +
        data.lo.join(" ") +
        " → " +
        data.hi.join(" ");
    else if (data.message) $("scan-result").textContent = data.message;
    if (running) timer = setTimeout(refresh, 450);
  }
  async function refresh() {
    try {
      draw(await call("status"));
    } catch (e) {
      toast(e.message, true);
      timer = setTimeout(refresh, 2000);
    }
  }
  $("scan-start").onclick = async () => {
    try {
      if(!source.value)throw Error("请先连接游戏，或选择已获授权的采集来源");
      if(access==="vanilla"&&!allowed(selected()))throw Error("未确认查询权限，请重新检查或改用普通玩家方式");
      if(access==="integrated"&&selected()?.mode!=="integrated")throw Error("请连接单人世界，或改用推荐方式");
      const args = {
        ...range(),
        source: source.value,
        session: selected()?.session,
        protocol: protocol.value,
        world: source.value==="disk"?$("scan-path").value.trim():"",
        ...(isAdmin()?adminArgs():{}),
      };
      $("scan-start").disabled = true;
      if(args.source==="disk"&&window.preparePhoneCapture){
        const snapshot=await window.preparePhoneCapture(args.a,args.b);
        if(snapshot)args.snapshot=snapshot;
      }
      draw(await call("start", args));
    } catch (e) {
      $("scan-start").disabled = false;
      toast(e.message, true);
    }
  };
  $("scan-cancel").onclick = () =>
    call("cancel")
      .then(draw)
      .catch((e) => toast(e.message, true));
  async function file() {
    const r = await fetch("/api/capture", {
      method: "POST",
      headers: {
        "X-Restorer-Token": token,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ op: "download", id: scan.id }),
    });
    if (!r.ok) throw Error((await r.json()).error);
    return new File(
      [await r.blob()],
      scan.records?"Restorer-NBT-"+scan.lo.join("_")+".zip":(scan.mode === "visible" ? "visible-partial-" : "capture-") +
        scan.lo.join("_") +
        ".litematic",
    );
  }
  bind("scan-diff", async () => {
    const id = scan.id;
    const res = await call("compare", { id, plan_id: planId });
    if (scan.id !== id) return;
    $("scan-report").hidden = false;
    $("scan-report").textContent =
      "投影 → 采集结果　·　计划内方块、Items 及顶层实体种类数量（最多 150 行）\n" +
      (Object.entries(res.counts)
        .map(([k, v]) => k + " " + v)
        .join("   ") || "上述项目未发现差异") +
      "\n" +
      res.rows.join("\n");
  });
  bind("scan-save", async () => {
    const f = await file();
    await download(f, f.name);
  });
  bind("scan-load", async () => {
    const { lo, hi } = scan;
    if (!await loadFile(await file())) return;
    ["x", "y", "z"].forEach(
      (k, i) =>
        ($("center-" + k).value =
          i === 1 ? lo[i] : Math.floor((lo[i] + hi[i]) / 2)),
    );
    $("y-mode").value = "base";
    $("rotation").value = "0";
    $("mirror").value = "none";
    $("include-air").checked = false;
    await makePlan();
  });
  if(document.body.classList.contains("portable")){
    source.options[0].disabled=true;
    choose("disk");
  }else{
    show();
    games().catch((e) => ($("agent-note").textContent = e.message));
    discover(true).catch((e) => toast(e.message, true));
  }
  refresh();
})();
