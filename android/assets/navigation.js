"use strict";
/* The workbench is one document. Keep the same five anchors, selection and
   task state when switching from a bottom bar to a navigation rail. */
(() => {
  const root = document.documentElement;
  document.body.classList.add("android");
  window.handleStudioBack = () => {
    if (window.closeAppearance?.()) return true;
    const dialog = document.querySelector("dialog[open]");
    if (!dialog) return false;
    if (dialog.requestClose) dialog.requestClose();
    else dialog.close();
    return true;
  };

  const appearanceButton = $("appearance-open");
  const caption = document.createElement("span");
  caption.textContent = appearanceButton.getAttribute("aria-label");
  appearanceButton.replaceChildren(appearanceButton.querySelector("svg"), caption);
  const intro = document.querySelector(".hero .welcome p");
  intro.replaceChildren("先预览、编辑方块，", document.createElement("wbr"), "再还原到世界中。");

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
    ["source-section", 0], ["ai", 1], ["phone", 2], ["scan-section", 2],
    ["placement-section", 3], ["plan-section", 3], ["site", 4], ["execute-section", 4]
  ].map(([id, index]) => [$(id), index]).filter(([node]) => node);
  const bar = document.createElement("nav");
  bar.className = "md-nav";
  bar.setAttribute("aria-label", "主要功能");
  document.querySelector(".steps").setAttribute("aria-label", "快捷入口");

  function taskTarget() {
    const panel = ["site-device-panel", "site-authorization", "site-pair-panel"]
      .map($).find(node => node?.getClientRects().length);
    if (panel) return panel;
    if (window.siteBusy?.() && $("site-task").getClientRects().length) return $("site-task");
    if ($("site-recovery")?.getClientRects().length) return $("site-recovery");
    return null;
  }
  function navigate(id) {
    if (id === "source-section") {
      window.scrollTo({top: 0, left: 0});
    } else if (id === "plan-section" && !plan) {
      $(schematic ? "placement-section" : "source-card").scrollIntoView();
      toast(schematic ? "确认放置设置，再进入编辑器" : "先导入投影或采用 AI 方案");
    } else if (id === "scan-section" && window.StudioPhone && $("phone") &&
               !$("scan-source").value && !$("scan-game").value) {
      $("phone").scrollIntoView();
    } else if (id === "site") {
      const task = taskTarget();
      const fits = task && task.offsetHeight + (rail.matches ? 0 : bar.offsetHeight) < innerHeight;
      (task || $(id)).scrollIntoView({block: fits ? "center" : "start"});
    } else {
      $(id).scrollIntoView();
    }
  }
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
  let fullHeight = 0, priorWidth = 0, queued = false;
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
      const top = visible?.offsetTop || 0;
      if (box.bottom > top + height - 8) {
        window.scrollBy({top: box.bottom - top - height + 8, behavior: "instant"});
      } else if (box.top < top + 8 && box.height <= height - 16) {
        window.scrollBy({top: box.top - top - 8, behavior: "instant"});
      }
    }
    queueSelection();
  }

  let selected = -1;
  function updateSelection() {
    queued = false;
    const threshold = Math.max(44, innerHeight * .28);
    let index = 0;
    for (const [section, owner] of sections) {
      if (section.getClientRects().length && section.getBoundingClientRect().top <= threshold) index = owner;
    }
    if (index === selected) return;
    if (selected >= 0) bar.children[selected].removeAttribute("aria-current");
    bar.children[index].setAttribute("aria-current", "location");
    selected = index;
  }
  function queueSelection() {
    if (queued) return;
    queued = true;
    requestAnimationFrame(updateSelection);
  }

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
    const sizes = new ResizeObserver(queueSelection);
    for (const [node] of sections) sizes.observe(node);
    new ResizeObserver(fitWindow).observe(bar);
  }
  addEventListener("scroll", queueSelection, {passive: true});
  addEventListener("resize", fitWindow);
  viewport?.addEventListener("resize", fitWindow);
  document.addEventListener("focusin", fitWindow);
  document.addEventListener("focusout", () => requestAnimationFrame(fitWindow));
  fitWindow();
  syncTask();
  updateSelection();
})();
