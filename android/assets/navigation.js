"use strict";
/* The workbench is one document. Keep the same five anchors, selection and
   task state when switching from a bottom bar to a navigation rail. */
(() => {
  const root = document.documentElement;
  document.body.classList.add("android");
  window.handleStudioBack = () => {
    if (window.closeAppearance?.()) return true;
    const dialog = document.querySelector("dialog[open]");
    if (!dialog) {
      if (selected === 0 && scrollY < 8) return false;
      navigate("source-section");
      return true;
    }
    if (dialog.requestClose) dialog.requestClose();
    else dialog.close();
    return true;
  };

  const appearanceButton = $("appearance-open");
  const caption = document.createElement("span");
  caption.textContent = appearanceButton.getAttribute("aria-label");
  appearanceButton.replaceChildren(appearanceButton.querySelector("svg"), caption);
  document.querySelector(".hero .welcome p").textContent = "预览、编辑与还原";
  $("choose").textContent = "导入投影";
  document.querySelector(".welcome h2").textContent = "打开建筑";
  document.querySelector(".welcome small").textContent = ".litematic 或 .nbt  ·  最大 256 MiB";

  // The Android picker replaces the desktop drag-and-drop action.
  const zone = $("drop-zone");
  zone.querySelector("strong").textContent = "从设备中选择文件";
  zone.querySelector("span").textContent = "本机解析，可按区域预览和编辑";
  zone.setAttribute("aria-label", "从设备中选择投影文件或原版结构文件");

  const destinations = [
    ["source-section", "工作台", "M3 10 12 3l9 7v11h-6v-7H9v7H3Z"],
    ["ai", "AI 设计", "M10 3 8 9l-6 2 6 2 2 7 2-7 6-2-6-2ZM19 2v5m-2.5-2.5h5M19 16v5m-2.5-2.5h5"],
    ["scan-section", "采集", "M3 8V3h5m8 0h5v5m0 8v5h-5m-8 0H3v-5M3 12h18M8 8h8v8H8Z"],
    ["plan-section", "编辑", "M3 21l5-1L21 7l-4-4L4 16ZM14 6l4 4M4 16l4 4"],
    ["site", "建造", "M3 7 12 2l9 5-9 5ZM3 7v10l9 5 9-5V7M12 12v10"]
  ];
  const sections = [
    ["source-section", 0], ["source-card", 0], ["ai", 1], ["phone", 2], ["scan-section", 2],
    ["placement-section", 3], ["plan-section", 3], ["site", 4], ["execute-section", 4]
  ].map(([id, index]) => [$(id), index]).filter(([node]) => node);
  const bar = document.createElement("nav");
  bar.className = "md-nav";
  bar.setAttribute("aria-label", "主要功能");
  document.querySelector(".steps").setAttribute("aria-label", "快捷入口");

  // Each destination retains its DOM and handlers while off screen.
  const main = document.querySelector("main");
  const shortcuts = document.querySelector(".steps");
  const editor = $("plan-section"), grid = editor.querySelector(".studio-grid");
  // Keep the model and layer controls in reach before the long command summary.
  const modelPanel = grid.querySelector(".viewport");
  const quick = $("quick");
  $("model").after(quick);
  const overview = document.createElement("details");
  overview.className = "tweaks md-overview";
  overview.innerHTML = "<summary>指令统计与放置边界</summary>";
  overview.append(editor.querySelector(".stat-grid"),editor.querySelector(".bounds-box"));
  grid.after(overview);
  grid.after($("manifest"));
  grid.before($("plan-warnings"));
  const jump = document.createElement("div");
  jump.className = "md-jump";
  for (const [name,node] of [["选区编辑",grid.querySelector("aside")],["物品与实体",$("manifest")],
      ["放置设置",$("placement-section")],["导出",editor.querySelector(".exports")]]) {
    const link = document.createElement("button");
    link.textContent = name;
    link.onclick = () => node.scrollIntoView({block:"start"});
    if(node===$("manifest")) {
      const enabled=()=>link.hidden=node.hidden;
      new MutationObserver(enabled).observe(node,{attributes:true,attributeFilter:["hidden"]});
      enabled();
    }
    jump.append(link);
  }
  modelPanel.append(jump);
  const resumeSlot = document.createElement("div");
  $("source-section").after(resumeSlot);
  resumeSlot.className = "md-resume-slot";
  const home = document.createElement("section");
  home.className = "md-hub";
  home.innerHTML = '<h2>快捷操作</h2>';
  const icon = d => '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="'+d+'"/></svg>';
  function action(id, path, title, note, go) {
    const item = document.createElement("button");
    item.id = id;
    item.innerHTML = icon(path)+'<span><strong>'+title+'</strong><small>'+note+'</small></span>'+icon("m9 6 6 6-6 6");
    item.onclick = go;
    home.append(item);
  }
  action("md-resume","M3 5h7l2 3h9v12H3ZM7 14h10", "继续编辑", "", ()=>$("quick-edit").click());
  action("md-scan",destinations[2][2],"从世界采集",window.StudioPhone?"FCL、ZL2 或存档副本":"读取存档或已连接的游戏",()=>navigate("scan-section"));
  action("md-design",destinations[1][2],"AI 建筑设计","描述建筑，或试用离线样例",()=>navigate("ai"));
  action("md-account","M4 20c0-9 16-9 16 0M16 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0Z",
    "玩家登录","管理 ViaProxy 登录与角色",()=>{
      navigate("site");
      if(!window.siteBusy?.()) {
        $("site-player").click();
        $("site-identity").scrollIntoView({block:"center"});
      }
    });
  $("source-card").after(home);
  resumeSlot.append($("md-resume"));
  sections.push([resumeSlot,0]);
  sections.push([home,0],[main.querySelector(".limits"),4]);
  function documentState() {
    const loaded = !!schematic;
    $("source-card").classList.toggle("md-away",!loaded || selected !== 0);
    $("md-resume").hidden = !loaded;
    if (loaded) {
      $("md-resume").querySelector("small").textContent = schematic.name;
      $("md-resume").querySelector("strong").textContent = plan ? "继续编辑" : "生成预演";
    }
    document.body.classList.toggle("md-loaded",loaded);
  }
  window.refreshHome = documentState;
  function taskTarget() {
    const active = id => {
      const node=$(id);
      return node && !node.closest("[hidden]") ? node : null;
    };
    return active("site-device-panel") || active("site-authorization") || active("site-pair-panel")
      || (window.siteBusy?.() && active("site-task")) || active("site-recovery");
  }
  const back = document.createElement("button");
  back.id = "md-back";
  back.setAttribute("aria-label","返回工作台");
  back.innerHTML = icon("M20 12H4m7-7-7 7 7 7");
  back.onclick = ()=>navigate("source-section");
  document.querySelector(".brand").prepend(back);
  function show(index) {
    if (index !== selected) {
      selected = index;
      sections.forEach(([node,owner])=>node.classList.toggle("md-away",owner!==index));
      Array.from(bar.children).forEach((link,i)=>{
        if (index===i) link.setAttribute("aria-current","page");
        else link.removeAttribute("aria-current");
      });
      back.hidden = index===0;
      document.body.dataset.tab=String(index);
      documentState();
      window.scrollTo({top:0,left:0,behavior:"instant"});
    }
  }
  function navigate(id) {
    if (id==="plan-section" && !plan) {
      if (!schematic) {
        show(0);
        window.scrollTo(0,0);
        toast("先导入投影，或打开灯塔示例");
        return;
      }
      id="placement-section";
    }
    const target=$(id);
    const found=sections.find(([node])=>node.contains(target));
    if (!found) return;
    show(found[1]);
    if (id==="source-section") {
      window.scrollTo({top:0,left:0,behavior:"instant"});
    } else if (id==="scan-section" && $("phone")) {
      window.scrollTo({top:0,left:0,behavior:"instant"});
    } else if (id==="site") {
      const task = taskTarget();
      const fits = task && task.offsetHeight + (rail.matches ? 0 : bar.offsetHeight) < innerHeight;
      (task || target).scrollIntoView({block: fits ? "center" : "start"});
    } else {
      target.scrollIntoView({block:"start"});
    }
    syncTask();
  }
  window.studioNavigate=navigate;
  main.addEventListener("click",event=>{
    const link=event.target.closest('a[href^="#"]');
    if (!link) return;
    event.preventDefault();
    navigate(link.hash.slice(1));
  });
  shortcuts.addEventListener("click",event=>{
    const link=event.target.closest("a");
    if (!link) return;
    event.preventDefault();
    if (link.id!=="mobile-login") navigate(link.hash.slice(1));
  });
  for (const [id, title, path] of destinations) {
    const link = document.createElement("a");
    link.href = "#" + id;
    link.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="' +
      path + '"/></svg><span>' + title + '</span>';
    link.onclick = event => {
      event.preventDefault();
      navigate(id);
    };
    bar.append(link);
  }
  document.body.append(bar);

  const viewport = window.visualViewport;
  const rail = matchMedia("(min-width: 600px) and (min-height: 480px)");
  let fullHeight = 0, priorWidth = 0;
  const field = 'textarea,input:not([type="checkbox"]):not([type="radio"]):not([type="range"]):not([type="file"])';
  function fitWindow() {
    // WebView can report a layout viewport wider than the visible freeform
    // window. Never size the bar from scrollWidth or follow manual pinch zoom.
    const visible = viewport && viewport.scale <= 1.01 ? viewport : null;
    const width = Math.floor(Math.min(root.clientWidth, visible?.width || innerWidth));
    const height = Math.round(visible?.height || innerHeight);
    if (width !== priorWidth) {
      root.style.setProperty("--md-window", width + "px");
      bar.classList.toggle("md-narrow", width < 240);
      priorWidth = width;
      fullHeight = height;
    }

    // adjustResize normally shrinks the whole window. Also handle WebViews
    // that resize only visualViewport. Don't cover an input with navigation.
    const editing = document.activeElement?.matches(field);
    fullHeight = editing ? Math.max(fullHeight, height) : height;
    const typing = editing && (fullHeight - height > 100 || innerHeight - height > 100);
    root.classList.toggle("md-typing", !!typing);
    const reserve = rail.matches ? 0 : bar.offsetHeight;
    root.style.setProperty("--md-reserve", reserve + "px");
    if (typing && !document.activeElement.closest("dialog")) {
      const box = document.activeElement.getBoundingClientRect();
      const top = (visible?.offsetTop || 0) + document.querySelector(".topbar").offsetHeight;
      const bottom = (visible?.offsetTop || 0) + height;
      if (box.bottom > bottom - 8) {
        window.scrollBy({top: box.bottom - bottom + 8, behavior: "instant"});
      } else if (box.top < top + 8 && box.height <= height - 16) {
        window.scrollBy({top: box.top - top - 8, behavior: "instant"});
      }
    }

  }

  let selected = -1;
  show(0);
  function syncTask() {
    const target = taskTarget(), link = bar.lastElementChild;
    link.classList.toggle("has-task", !!target);
    link.toggleAttribute("data-alert", target?.id === "site-recovery");
    if (target) {
      const action = {"site-task": "查看进行中的任务", "site-recovery": "查看重试选项"};
      link.setAttribute("aria-label", "建造，" + (action[target.id] || "返回验证或配对"));
    } else {
      link.removeAttribute("aria-label");
    }
  }
  const observer = new MutationObserver(syncTask);
  for (const id of ["site-device-panel", "site-authorization", "site-pair-panel", "site-task", "site-recovery", "site-user", "site-ms", "site-hosts"]) {
    if ($(id)) observer.observe($(id), {attributes: true, attributeFilter: ["hidden"]});
  }
  if (window.ResizeObserver) {
    new ResizeObserver(fitWindow).observe(bar);
  }
  addEventListener("resize", fitWindow);
  viewport?.addEventListener("resize", fitWindow);
  document.addEventListener("focusin", fitWindow);
  document.addEventListener("focusout", () => requestAnimationFrame(fitWindow));
  fitWindow();
  syncTask();

})();
