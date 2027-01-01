"use strict";
const $ = (id) => document.getElementById(id);
const token = document.querySelector('meta[name="restorer-token"]').content;
let schematic = null,
  plan = null,
  planId = "";
let selectedPid = 0,
  statusTimer = null,
  previewTimer = null,
  toastTimer;
let lastBuildState = "idle";
let serverPlanId = "", planning = false, loadingDocument = false;
const revision = () => (schematic?.source_id || "") + "." + serverPlanId;
const documentHeaders = () => ({"X-Workspace-Revision": revision()});
const hasHistory = () => Boolean(plan?.undo || plan?.redo);
const building = () => ["running","paused"].includes(lastBuildState) || !!window.siteBusy?.();
const preferences = {
  get(key) {
    return window.StudioPhone?.getPreference ? StudioPhone.getPreference(key) : localStorage.getItem(key);
  },
  set(key, value) {
    if(window.StudioPhone?.setPreference) StudioPhone.setPreference(key, value);
    else localStorage.setItem(key, value);
  }
};
async function replaceDocument(load, ask = false) {
  if (loadingDocument || planning || building()) throw Error("请等待当前任务结束再切换投影");
  if ((hasHistory() || (ask && schematic)) &&
      !confirm("将替换当前投影和编辑记录。需要保留修改时，请先取消并导出投影。继续吗？")) return false;
  loadingDocument = true;
  try {
    const summary = await load();
    showSchematic(summary);
    return true;
  } finally { loadingDocument = false; }
}
function restorePlacement(doc) {
  const cfg = doc.config;
  ["x","y","z"].forEach((key,i)=>$("center-"+key).value=cfg.center[i]);
  for(const key of ["y_mode","rotation","mirror","replace_mode"])
    $(key.replace("_","-")).value=cfg[key];
  $("include-air").checked=cfg.include_air;
  $("write-tiles").checked=doc.contents.write_tiles;
  $("write-entities").checked=doc.contents.write_entities;
  const regions=new Set(doc.selected_regions);
  for(const box of $("region-list").querySelectorAll("input"))box.checked=regions.has(box.value);
}
function changePlacement() {
  if (hasHistory()) {
    const current=placementOptions(), cfg=plan.config;
    if (JSON.stringify(current.center)===JSON.stringify(cfg.center) &&
        ["rotation","mirror","y_mode","replace_mode","include_air"].every(k=>current[k]===cfg[k]) &&
        JSON.stringify(current.regions)===JSON.stringify(plan.selected_regions)) return true;
    if (!confirm("更改放置设置需要重新计算，将清空编辑记录。只想移动建造位置，可在「免启动建造」里调整坐标。继续吗？")) {
      restorePlacement(plan);
      return false;
    }
  }
  invalidatePlan();
  return true;
}

async function api(path, options = {}) {
  const headers = { "X-Restorer-Token": token, ...(options.headers || {}) };
  if (options.json !== undefined) {
    headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(options.json);
  }
  const response = await fetch(path, { ...options, headers });
  const data = await response.json();
  if (!response.ok) {
    const error = new Error(data.error || `请求失败 (${response.status})`);
    error.httpStatus = response.status;
    throw error;
  }
  return data;
}
function toast(message, error = false) {
  clearTimeout(toastTimer);
  $("toast").textContent = message;
  $("toast").className = `toast${error ? " error" : ""}`;
  toastTimer = setTimeout(
    () => $("toast").classList.add("hidden"),
    error ? 6500 : 3500,
  );
}
function number(value) {
  return Number(value || 0).toLocaleString("zh-CN");
}
function busy(button, action) {
  const old = button.textContent;
  button.disabled = true;
  return Promise.resolve()
    .then(action)
    .catch((error) => toast(error.message, true))
    .finally(() => {
      button.textContent = old;
      button.disabled = false;
      refreshButtons();
    });
}
function warnings(element, values) {
  element.replaceChildren();
  (values || []).forEach((text) => {
    const p = document.createElement("p");
    p.textContent = "注意：" + text;
    element.appendChild(p);
  });
  element.classList.toggle("hidden", !values || !values.length);
}

async function loadFile(file) {
  if (!file || !/[.](litematic|nbt)$/i.test(file.name))
    return toast("请选择 .litematic 或 .nbt 文件", true);
  if (file.size > 256 * 1024 * 1024)
    return toast("文件超过 256 MiB 上限", true);
  return replaceDocument(async () => {
    toast(`正在解析 ${file.name}…`);
    return api(`/api/schematic/upload?name=${encodeURIComponent(file.name)}`, {
      method: "POST",
      headers: { ...documentHeaders(), "Content-Type": "application/octet-stream" },
      body: file,
    });
  });
}
async function loadPath() {
  const path = $("path-input").value.trim();
  if (!path) return toast("请输入投影文件完整路径", true);
  if(await replaceDocument(()=>api("/api/schematic/path", {
    method: "POST", headers: documentHeaders(), json: { path },
  }))) $("file-next").scrollIntoView({block:"nearest"});
}
function showSchematic(summary) {
  schematic = summary;
  openStockList(summary.source_id);
  serverPlanId = "";
  $("file-next").hidden=false;
  if(summary.name === "Studio Visible (Partial)"){
    $("replace-mode").value="keep";
    $("write-entities").checked=false;
  }
  invalidatePlan();
  $("schematic-name").textContent = summary.name;
  $("schematic-author").textContent =
    `作者：${summary.author} · ${summary.source_path}`;
  $("schematic-size").textContent = summary.size.join(" × ");
  $("schematic-regions").textContent = number(summary.region_count);
  $("schematic-blocks").textContent = number(summary.declared_blocks);
  $("schematic-version").textContent =
    `${summary.version} / ${summary.data_version}`;
  $("file-empty").classList.add("hidden");
  $("file-info").classList.remove("hidden");
  const list = $("region-list");
  list.replaceChildren();
  summary.regions.forEach((region) => {
    const wrapper = document.createElement("div");
    wrapper.className = "region-item";
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.checked = true;
    checkbox.value = region.name;
    checkbox.id = `region-${list.children.length}`;
    checkbox.addEventListener("change", changePlacement);
    const label = document.createElement("label");
    label.htmlFor = checkbox.id;
    const name = document.createElement("strong");
    name.textContent = region.name;
    name.title = region.name;
    const info = document.createElement("span");
    info.textContent = `${region.absolute_size.join("×")} · ${number(region.volume)} 体积 · 调色板 ${region.palette_size}`;
    label.append(name, info);
    wrapper.append(checkbox, label);
    list.appendChild(wrapper);
  });
  $("region-panel").classList.remove("hidden");
  warnings($("source-warnings"), summary.warnings);
  toast(`已解析：${summary.name}`);
  refreshButtons();
}
function invalidatePlan() {
  if (lastBuildState === "running" || lastBuildState === "paused") return;
  if (plan) $("confirm-build").checked = false;
  window.resetBook?.();
  plan = null;
  planId = "";
  window.refreshHome?.();
  window.siteUpdate?.();
  $("plan-section").classList.add("hidden");
  refreshButtons();
}
function placementOptions() {
  return {
    center: [
      $("center-x").valueAsNumber,
      $("center-y").valueAsNumber,
      $("center-z").valueAsNumber,
    ],
    y_mode: $("y-mode").value,
    rotation: Number($("rotation").value),
    mirror: $("mirror").value,
    write_tiles: $("write-tiles").checked,
    write_entities: $("write-entities").checked,
    include_air: $("include-air").checked,
    replace_mode: $("replace-mode").value,
    regions: [...$("region-list").querySelectorAll("input:checked")].map(
      (input) => input.value,
    ),
  };
}
async function makePlan(quiet = false) {
  if (planning || loadingDocument || building()) return toast("请等待当前任务结束", true);
  const options = placementOptions();
  if (!options.regions.length) return toast("请至少选择一个构建区域", true);
  if (options.center.some((value) => !Number.isInteger(value)))
    return toast("中心点必须是整数", true);
  if (hasHistory() && !confirm("重新生成将丢弃当前编辑，继续吗？")) return;

  const source=schematic;
  const button=$("make-plan"), oldLabel=button.textContent;
  planning = true;
  refreshButtons();
  button.textContent = "正在计算…";
  let result;
  try {
    result = await api("/api/plan", { method: "POST", json: {...options, revision:revision()} });
    serverPlanId = result.plan_id;
  } finally {
    planning = false;
    button.textContent=oldLabel;
    refreshButtons();
  }
  if (source!==schematic || JSON.stringify(options)!==JSON.stringify(placementOptions())) {
    invalidatePlan();
    return toast("投影或设置已变化，请重新预演",true);
  }
  plan = result;
  planId = result.plan_id;
  showPlan(quiet);
  if(quiet!==true)toast("预演完成，请核对世界边界");
}
function showPlan(quiet = false, keepView = false) {
  serverPlanId=planId;
  $("plan-ready-badge").textContent=plan.undo ? "已编辑 · 可撤销 " + plan.undo + " 步" : "预演就绪";
  studioPlan(keepView);
  window.refreshHome?.();
  $("plan-blocks").textContent = number(plan.block_count);
  $("plan-commands").textContent = number(plan.command_count);
  $("plan-command-types").textContent =
    `${number(plan.fill_count)} / ${number(plan.setblock_count)}`;
  $("plan-size").textContent = plan.size.join(" × ");
  const start = document.createElement("span"), end = document.createElement("span");
  start.textContent = "(" + plan.world_min.join(", ") + ")";
  end.textContent = "(" + plan.world_max.join(", ") + ")";
  $("plan-bounds").replaceChildren(start," → ",end);
  warnings($("plan-warnings"), plan.warnings);
  $("command-preview").textContent =
    plan.command_preview.join("\n") || "没有指令";
  const slider = $("layer-slider");
  slider.min = plan.world_min[1];
  slider.max = plan.world_max[1];
  slider.value = $("cut").value;
  $("layer-y").min = plan.world_min[1];
  $("layer-y").max = plan.world_max[1];
  $("layer-y").value = slider.value;
  renderMaterials();
  $("plan-section").classList.remove("hidden");
  refreshButtons();
  schedulePreview();
  if (quiet === true) return;
  if (window.studioNavigate) return window.studioNavigate("plan-section");
  setTimeout(
    () =>
      $("plan-section").scrollIntoView({ behavior: "smooth", block: "start" }),
    80,
  );
}
// Quantities belong to the open document in this tab. They never go to a game or AI provider.
const stocks = new Map();
const stockKey = "studio.stock.v1";
function openStockList(sourceId) {
  stocks.clear();
  $("waste").value="0";
  $("material-search").value = "";
  $("only-needed").checked = false;
  try {
    const saved = JSON.parse(sessionStorage.getItem(stockKey));
    if (saved?.sourceId === sourceId) {
      for (const [name, count] of saved.items)
        if (Number.isSafeInteger(count) && count > 0) stocks.set(name, count);
      if ([1,16,64].includes(saved.unit)) $("stack-size").value = String(saved.unit);
    } else sessionStorage.removeItem(stockKey);
  } catch { /* Storage may be disabled in an embedded browser. */ }
}
function storeStocks() {
  try {
    sessionStorage.setItem(stockKey, JSON.stringify({
      sourceId: schematic.source_id, items: [...stocks], unit: +$("stack-size").value
    }));
  } catch { /* The in-memory list remains available. */ }
}
function stockLine(item) {
  const available = stocks.get(item.name) || 0;
  const missing = Math.max(0, item.count - available);
  const unit = +$("stack-size").value;
  return { available, missing, unit, groups: Math.floor(missing / unit), extra: missing % unit };
}
function stockTotals() {
  let total = 0, missing = 0;
  for (const item of plan.materials) {
    total += item.count;
    missing += stockLine(item).missing;
  }
  $("stock-summary").textContent = "已备 " + number(total-missing) + " / " + number(total)
    + (missing ? "　还缺 " + number(missing) : "　已备齐");
  $("stock-progress").max = total || 1;
  $("stock-progress").value = total-missing;
  $("stock-reset").disabled = !stocks.size;
  window.updatePacking?.();
}
function renderMaterials(limit = 80) {
  const query = $("material-search").value.trim().toLowerCase();
  const body = $("material-list");
  const only = $("only-needed").checked;
  stockTotals();
  const items = plan.materials.filter(item =>
    item.name.toLowerCase().includes(query) && (!only || stockLine(item).missing));
  if ($("stock-order").value === "missing") items.sort((a,b)=>stockLine(b).missing-stockLine(a).missing);
  if ($("stock-order").value === "id") items.sort((a,b)=>a.name.localeCompare(b.name));
  body.replaceChildren();
  if (!items.length) body.textContent = query ? "没有匹配的方块" : only ? "没有缺少的方块" : "没有非空气方块";
  for (const item of items.slice(0,limit)) {
    const row = document.createElement("div");
    row.className = "stock-row";
    const desc = document.createElement("div");
    const name = document.createElement("strong");
    const info = document.createElement("small");
    const label = document.createElement("label");
    const input = document.createElement("input");
    name.textContent = item.name.replace(/^minecraft:/, "");
    name.title = item.name;
    input.type = "text";
    input.inputMode = "numeric";
    input.maxLength = 9;
    input.placeholder = "0";
    input.setAttribute("aria-label",item.name+" 已备数量");
    function display() {
      const {missing,unit,groups,extra} = stockLine(item);
      const detail = groups && unit > 1 ? "（" + number(groups) + " 组" + (extra ? " + " + extra : "") + "）" : "";
      info.textContent = "需 " + number(item.count) + (missing ? " · 缺 " + number(missing) : " · 已备齐");
      if (detail) {
        const group = document.createElement("span");
        group.textContent = detail;
        info.append(group);
      }
      row.dataset.ready = String(!missing);
    }
    input.value = String(stocks.get(item.name) || "");
    input.oninput = () => {
      input.value = input.value.replace(/[^0-9]/g, "");
      if (+input.value) stocks.set(item.name,+input.value);
      else stocks.delete(item.name);
      display();
      stockTotals();
      storeStocks();
    };
    input.onchange = () => {
      if (only && !stockLine(item).missing) {
        row.remove();
        if (!body.childElementCount) renderMaterials(limit);
      }
    };
    input.onkeydown = e => { if (e.key === "Enter") input.blur(); };
    display();
    const ready = document.createElement("button");
    ready.className = "stock-ready";
    ready.textContent = "备齐";
    ready.setAttribute("aria-label", "备齐 " + item.name);
    ready.onclick = () => {
      input.value = String(Math.max(item.count, +input.value));
      input.oninput();
      input.onchange();
    };
    const locate = document.createElement("button");
    locate.className = "stock-ready";
    locate.textContent = "定位";
    locate.onclick = () => window.openBook("find",item.name);
    desc.append(name,info,ready,locate);
    label.append("已备",input);
    row.append(desc,label);
    body.append(row);
  }
  $("stock-more").hidden = items.length <= limit;
  $("stock-more").onclick = () => renderMaterials(limit+80);
}
$("stack-size").onchange = () => { if (plan) {storeStocks(); renderMaterials();} };
$("only-needed").onchange = () => { if (plan) renderMaterials(); };
$("stock-reset").onclick = () => {
  if (!plan || !confirm("清空这份投影的所有已备数量？")) return;
  stocks.clear();
  storeStocks();
  renderMaterials();
};
function schedulePreview() {
  if (!plan) return;
  $("layer-y").value = $("layer-slider").value;
  clearTimeout(previewTimer);
  previewTimer = setTimeout(loadLayer, 100);
}
async function loadLayer() {
  if (!plan) return;
  const y = Number($("layer-slider").value), id=planId;
  try {
    const data = await api(`/api/preview?y=${encodeURIComponent(y)}`,{headers:documentHeaders()});
    if (plan && id===planId && +$("layer-slider").value === y) drawLayer(data);
  } catch (error) {
    if(id===planId)toast(error.message, true);
  }
}
function blockColor(name) {
  const key=name.replace("minecraft:","").split("[")[0];
  if(typeof shades!=="undefined" && shades[key])return shades[key];
  const dye=key.match(/^(.+?)_(?:wool|terracotta|concrete|stained_glass)$/);
  if(dye){
    const value=({red:"#be483d",pink:"#ef9cb3",black:"#27282b",blue:"#414ba7",yellow:"#f7cc37",orange:"#ea873e",brown:"#845538",lime:"#82ba37",purple:"#913fac",magenta:"#b447aa",green:"#58732f",light_gray:"#abb0ad",gray:"#525860",white:"#f8f8f4",cyan:"#199799",light_blue:"#62bde4"})[dye[1]];
    if(value)return value;
  }
  let hash = 0;
  for (let i = 0; i < name.length; i++)
    hash = ((hash << 5) - hash + name.charCodeAt(i)) | 0;
  return `hsl(${Math.abs(hash) % 360} 46% 48%)`;
}
let displayedLayer = null;
window.addEventListener("appearancechange", () => {
  if (displayedLayer && displayedLayer.plan === plan) drawLayer(displayedLayer.data);
});
function drawLayer(data) {
  displayedLayer={plan,data};
  const colors=getComputedStyle(document.documentElement);
  const canvas = $("layer-canvas"),
    ctx = canvas.getContext("2d"),
    width = canvas.width,
    height = canvas.height;
  ctx.clearRect(0, 0, width, height);
  ctx.fillStyle = colors.getPropertyValue("--soft").trim() || "#f5f7fb";
  ctx.fillRect(0, 0, width, height);
  const minX = plan.world_min[0],
    minZ = plan.world_min[2],
    columns = plan.size[0],
    rows = plan.size[2];
  const scale = Math.min(
    24,
    (width - 50) / Math.max(columns, 1),
    (height - 50) / Math.max(rows, 1),
  );
  const ox = (width - columns * scale) / 2,
    oz = (height - rows * scale) / 2;
  if (scale >= 5 && columns * rows <= 200000) {
    ctx.strokeStyle = colors.getPropertyValue("--line").trim() || "#e3e7ef";
    ctx.lineWidth = 1;
    ctx.beginPath();
    for (let x = 0; x <= columns; x++) {
      ctx.moveTo(ox + x * scale, oz);
      ctx.lineTo(ox + x * scale, oz + rows * scale);
    }
    for (let z = 0; z <= rows; z++) {
      ctx.moveTo(ox, oz + z * scale);
      ctx.lineTo(ox + columns * scale, oz + z * scale);
    }
    ctx.stroke();
  }
  data.cells.forEach(([x, z, name]) => {
    ctx.fillStyle = blockColor(name);
    ctx.fillRect(
      ox + (x - minX) * scale,
      oz + (z - minZ) * scale,
      Math.max(0.8, scale - (scale > 4 ? 1 : 0)),
      Math.max(0.8, scale - (scale > 4 ? 1 : 0)),
    );
  });
  $("layer-info").textContent =
    `Y=${data.y} · ${number(data.cells.length)} 个可见方块${data.truncated ? "（已抽样）" : ""}`;
}

async function refreshProcesses() {
  $("process-status").textContent = "正在读取…";
  const data = await api(`/api/processes?all=${$("all-java").checked ? 1 : 0}`);
  const select = $("process-select");
  select.replaceChildren();
  const placeholder = document.createElement("option");
  placeholder.value = "";
  placeholder.textContent = data.processes.length
    ? "请选择游戏进程"
    : "未发现匹配的 Java 进程";
  select.appendChild(placeholder);
  data.processes.forEach((process) => {
    const option = document.createElement("option");
    option.value = process.pid;
    option.textContent = `PID ${process.pid} · ${process.version} · ${process.game_dir || process.name}`;
    option.dataset.process = JSON.stringify(process);
    select.appendChild(option);
  });
  if (selectedPid && data.processes.some((p) => p.pid === selectedPid))
    select.value = selectedPid;
  $("process-status").textContent = `发现 ${data.processes.length} 个候选进程`;
  showProcessInfo();
}
function selectedProcess() {
  const option = $("process-select").selectedOptions[0];
  if (!option || !option.dataset.process) return null;
  return JSON.parse(option.dataset.process);
}
function showProcessInfo() {
  const process = selectedProcess();
  if(selectedPid !== (process?.pid || 0)){
    $("confirm-build").checked=false;
    $("confirm-contents").checked=false;
  }
  selectedPid = process ? process.pid : 0;
  $("process-info").textContent = process
    ? `PID ${process.pid} · 版本 ${process.version}\n游戏目录：${process.game_dir || "未识别"}\n还原时通过进程内 Agent 调用游戏指令接口，不模拟键鼠。`
    : "只读取进程参数和日志，开始还原或测试连接时附加 Agent。";
  $("process-info").style.whiteSpace = "pre-line";
  $("agent-test-result").classList.add("hidden");
  $("read-log").classList.toggle("hidden", !process || !process.log_exists);
  $("game-log").classList.add("hidden");
  refreshButtons();
}
async function testAgent() {
  if (!selectedPid) return toast("请先选择 Minecraft 进程", true);
  $("agent-test-result").textContent = "正在附加 Agent 并测试游戏内连接…";
  $("agent-test-result").classList.remove("hidden");
  const result = await api("/api/agent/test", {
    method: "POST",
    json: { pid: selectedPid, jdk_path: $("jdk-path").value.trim() },
  });
  const profileLabel =
    result.profile === "fabric-intermediary"
      ? "Fabric intermediary"
      : "官方命名";
  $("agent-test-result").textContent =
    `${result.message}\n运行命名空间：${profileLabel} · 主类：${result.mc_class}`;
  $("agent-test-result").style.whiteSpace = "pre-line";
  toast(result.message, !result.in_world);
}
async function readGameLog() {
  if (!selectedPid) return;
  const data = await api(`/api/processes/${selectedPid}/log`);
  $("game-log").textContent = data.lines.join("\n");
  $("game-log").classList.remove("hidden");
}
async function startBuild() {
  if (!plan || !planId) return toast("请先生成构建预演", true);
  if (!$("confirm-build").checked) return toast("请先确认备份与覆盖范围", true);
  if (!selectedPid) return toast("请选择 Minecraft 进程", true);
  if (
    !window.confirm(
      "将把轻量 Agent 附加到所选游戏进程，在游戏内部直接执行指令（不模拟键鼠、不抢窗口焦点）。请确认已进入正确世界、已开启作弊或拥有指令权限且已备份，是否继续？",
    )
  )
    return;
  const request = {
    plan_id: planId,
    confirm: true,
    confirm_contents: $("confirm-contents").checked,
    channel: "agent",
    pid: selectedPid,
    jdk_path: $("jdk-path").value.trim(),
    delay: Number($("command-delay").value),
    skip_existing: $("skip-existing").checked,
  };
  await api("/api/build/start", { method: "POST", json: request });
  $("build-progress-panel").classList.remove("hidden");
  lastBuildState = "running";
  $("confirm-build").checked = $("confirm-contents").checked = false;
  refreshButtons();
  startStatusPolling();
}
function startStatusPolling() {
  clearTimeout(statusTimer);
  updateStatus();
}
let pollNumber=0;
async function updateStatus() {
  const n=++pollNumber;
  clearTimeout(statusTimer);
  try {
    const status = await api("/api/status");
    if(n!==pollNumber)return;
    lastBuildState = status.state;
    $("build-message").textContent = status.message;
    $("build-count").textContent =
      `${number(status.current)} / ${number(status.total)}`;
    $("build-progress").style.width =
      `${status.total ? (status.current / status.total) * 100 : 0}%`;
    $("build-transport").textContent =
      "游戏内 Agent · 进程内直接执行，不占用键鼠与窗口";
    const skipped = status.skipped_blocks || 0;
    $("build-failures").textContent =
      `${number(status.sent)} 已发送 · ${number(status.failed || 0)} 失败${skipped ? ` · ${number(skipped)} 已跳过` : ""}`;
    const lines = [...(status.log || [])];
    if (status.last_response) lines.push("最近状态：" + status.last_response);
    $("build-log").textContent = lines.join("\n");
    $("build-log").scrollTop = $("build-log").scrollHeight;
    if (["running","paused"].includes(status.state)) {
      statusTimer=setTimeout(updateStatus,650);
    } else {
      statusTimer = null;
      if (["completed", "error", "stopped"].includes(status.state))
        toast(status.message, status.state === "error");
    }
    refreshButtons();
  } catch (error) {
    if(n!==pollNumber)return;
    $("build-message").textContent="进度获取失败，正在重试…";
    statusTimer=setTimeout(updateStatus,2300);
  }
}
function refreshButtons() {
  const active = ["running", "paused"].includes(lastBuildState);
  $("quick-edit").disabled = $("make-plan").disabled = !schematic || active || planning;
  $("quick-edit").textContent=plan?"返回编辑器":"进入编辑器";
  $("start-build").disabled =
    !plan ||
    !planId ||
    !selectedPid ||
    !$("confirm-build").checked ||
    active ||
    !plan.command_count ||
    plan.contents.long > 0 ||
    plan.contents.bad > 0 ||
    (!$("consent-wrap").hidden && !$("confirm-contents").checked);
  $("export-function").disabled = !plan || active;
  $("pause-build").classList.toggle("hidden", lastBuildState !== "running");
  $("resume-build").classList.toggle("hidden", lastBuildState !== "paused");
  $("stop-build").classList.toggle("hidden", !active);
  $("test-agent").disabled = active;
  if (!plan) $("consent-wrap").hidden = true;
  for (const k of [
    "source-section",
    "source-card","scan-section",
    "placement-section",
    "plan-section",
  ])
    $(k).inert = active;
  $("capture").disabled = active;
  $("start-build").classList.toggle("hidden", active);
  if (active) $("build-progress-panel").classList.remove("hidden");
}
async function exportFunction() {
  const response = await fetch("/api/export", {
    headers: { "X-Restorer-Token": token, ...documentHeaders() },
  });
  if (!response.ok) {
    const data = await response.json();
    throw new Error(data.error);
  }
  const blob = await response.blob(),
    url = URL.createObjectURL(blob),
    link = document.createElement("a");
  link.href = url;
  link.download = `${(schematic.name || "litematica_build").replace(/[\\/:*?"<>|]/g, "_")}.mcfunction`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  toast("函数文件已导出");
}

$("drop-zone").addEventListener("click", e => {
  if(e.target!==$("file-input")){
    delete $("file-input").dataset.from;
    $("file-input").click();
  }
});
$("drop-zone").addEventListener("keydown", (event) => {
  if (["Enter", " "].includes(event.key)) {
    event.preventDefault();
    $("file-input").click();
  }
});
["dragenter", "dragover"].forEach((type) =>
  $("drop-zone").addEventListener(type, (event) => {
    event.preventDefault();
    $("drop-zone").classList.add("dragging");
  }),
);
["dragleave", "drop"].forEach((type) =>
  $("drop-zone").addEventListener(type, (event) => {
    event.preventDefault();
    $("drop-zone").classList.remove("dragging");
  }),
);
$("drop-zone").addEventListener("drop", (event) =>
  loadFile(event.dataTransfer.files[0]).catch((error) =>
    toast(error.message, true),
  ),
);
$("file-input").addEventListener("change", (event) =>
  {
    const input=event.target, file=input.files[0];
    input.value="";
    if(!file)return;
    const fromSite=input.dataset.from==="site";
    delete input.dataset.from;
    loadFile(file).then(loaded=>{
      if(loaded)$(fromSite?"site":"file-next").scrollIntoView({block:fromSite?"start":"nearest"});
    }).catch(error=>toast(error.message,true));
  },
);
$("load-path").addEventListener("click", () => busy($("load-path"), loadPath));
$("make-plan").addEventListener("click", () => busy($("make-plan"), makePlan));
$("regions-all").addEventListener("click", () => {
  $("region-list")
    .querySelectorAll("input")
    .forEach((input) => (input.checked = true));
  changePlacement();
});
$("regions-none").addEventListener("click", () => {
  $("region-list")
    .querySelectorAll("input")
    .forEach((input) => (input.checked = false));
  changePlacement();
});
[
  "center-x",
  "center-y",
  "center-z",
  "y-mode",
  "rotation",
  "mirror",
  "replace-mode",
  "include-air",
].forEach((id) => $(id).addEventListener("input", changePlacement));
$("layer-slider").addEventListener("input", schedulePreview);
$("layer-y").addEventListener("change", () => {
  const y = Math.max(
    Number($("layer-y").min),
    Math.min(Number($("layer-y").max), Number($("layer-y").value)),
  );
  $("layer-slider").value = y;
  schedulePreview();
});
$("material-search").addEventListener("input", () => plan && renderMaterials());
$("copy-bounds").addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText($("plan-bounds").textContent);
    toast("世界边界已复制");
  } catch {toast("无法访问剪贴板，请长按边界坐标复制",true)}
});
$("refresh-processes").addEventListener("click", () =>
  busy($("refresh-processes"), refreshProcesses),
);
$("test-agent").addEventListener("click", () =>
  busy($("test-agent"), testAgent),
);
$("all-java").addEventListener("change", () =>
  refreshProcesses().catch((error) => toast(error.message, true)),
);
$("process-select").addEventListener("change", showProcessInfo);
$("read-log").addEventListener("click", () =>
  readGameLog().catch((error) => toast(error.message, true)),
);
$("start-build").addEventListener("click", () =>
  busy($("start-build"), startBuild),
);
$("pause-build").addEventListener("click", () =>
  api("/api/build/pause", { method: "POST", json: {} })
    .then(updateStatus)
    .catch((error) => toast(error.message, true)),
);
$("resume-build").addEventListener("click", () =>
  api("/api/build/resume", { method: "POST", json: {} })
    .then(updateStatus)
    .catch((error) => toast(error.message, true)),
);
$("stop-build").addEventListener("click", () => {
  if (window.confirm("确定停止当前构建？已经执行的指令不会撤销。"))
    api("/api/build/stop", { method: "POST", json: {} })
      .then(updateStatus)
      .catch((error) => toast(error.message, true));
});
$("confirm-build").addEventListener("change", refreshButtons);
$("export-function").addEventListener("click", () =>
  exportFunction().catch((error) => toast(error.message, true)),
);
document
  .querySelectorAll("[data-scroll]")
  .forEach((button) =>
    button.addEventListener("click", () =>
      window.studioNavigate ? window.studioNavigate(button.dataset.scroll) : $(button.dataset.scroll).scrollIntoView({ behavior: "smooth" }),
    ),
  );
window.addEventListener("beforeunload", (event) => {
  if (building() || hasHistory()) {
    event.preventDefault();
    event.returnValue = "";
  }
});
refreshButtons();

$("quick-edit").onclick=()=>plan?(window.studioNavigate ? window.studioNavigate("plan-section") : $("plan-section").scrollIntoView()):busy($("quick-edit"),makePlan);
window.addEventListener("DOMContentLoaded", async()=>{
  if(document.body.dataset.resume!=="yes")return;
  loadingDocument=true;
  try {
    const data=await api("/api/workspace");
    if(!data.source)return;
    showSchematic(data.source);
    if(data.plan){
      plan=data.plan;planId=plan.plan_id;
      restorePlacement(plan);
      showPlan(true);
    }
    toast("已恢复本次运行中的投影和编辑记录，请重新核对建造目标");
    await updateStatus();
  } catch(e){toast("恢复工作台失败，请刷新重试。"+e.message,true)}
  finally {loadingDocument=false}
});

if(!document.body.classList.contains("android")&&!window.StudioPhone){
  const navLinks=Array.from(document.querySelectorAll(".steps a"));
  let activeLink=null,queued=false;
  function highlight(){
    queued=false;
    let active=navLinks[0];
    for(const a of navLinks){
      const section=$(a.hash.slice(1));
      if(section.getClientRects().length&&section.getBoundingClientRect().top<=Math.max(84,innerHeight*.27))active=a;
    }
    if(active===activeLink)return;
    activeLink?.removeAttribute("aria-current");
    active.setAttribute("aria-current","location");activeLink=active;
  }
  window.addEventListener("scroll",()=>{
    if(!queued){requestAnimationFrame(highlight);queued=true}
  },{passive:true});
  highlight();
}
