"use strict";
const shades = {
  spruce_planks:"#9c7149", birch_planks:"#e5ce92", stone_bricks:"#9fa19d", mossy_stone_bricks:"#78826c",
  cherry_planks:"#efbbba", oak_log:"#886537", dark_oak_log:"#503b29", deepslate_bricks:"#4d5156",
  spruce_leaves:"#366247", oak_leaves:"#5a8642",cherry_leaves:"#e99ec4",stripped_spruce_log:"#855f3d",
  polished_andesite:"#999894",quartz_block:"#eee8de",smooth_quartz:"#fff9f1",calcite:"#ddd8d2",bricks:"#a86453",
  sea_lantern:"#d3fafd",glowstone:"#f6ca79",bookshelf:"#88613f",gold_block:"#ffda48",
  chest: "#e2a445",
  stone: "#909693",
  andesite: "#aaa99d",
  cobblestone: "#777f80",
  moss_block: "#a2c859",
  red_concrete: "#f25b41",
  white_concrete: "#fff7db",
  deepslate_tiles: "#475265",
  dark_oak_planks: "#634127",
  oak_planks: "#dcab64",
  blackstone: "#333747",
  gray_stained_glass: "#78adbc",
  ochre_froglight: "#ffce51",
  green_concrete: "#398758",
  lime_terracotta: "#a3cf65",
  green_terracotta: "#55ab67",
  flowering_azalea: "#da86a8",
  spruce_log: "#875c40",
  lightning_rod: "#efa969",
  cyan_concrete: "#2bbaba",
  glass: "#9bdee9",
  grass_block: "#86ba60",
};
let focusCell = null,
  markers = [],
  model = [],
  hits = [],
  turn = 0,
  zoom = 1,
  pan = [0, 0],
  pick = "",
  sample = 1;
function paint(canvas, cells, angle = 0, scale = 1, offset = [0, 0]) {
  const ctx = canvas.getContext("2d"),
    w = canvas.width,
    h = canvas.height;
  ctx.clearRect(0, 0, w, h);
  if (!cells.length) return [];
  const points = cells
    .map((c) => {
      let [x, y, z] = c;
      for (let t = 0; t < angle; t++) [x, z] = [-z, x];
      return { u: x - z, v: (x + z) / 2 - y, depth: x + y + z, c };
    })
    .sort((a, b) => a.depth - b.depth);
  const range = (k) => [
    Math.min(...points.map((p) => p[k])),
    Math.max(...points.map((p) => p[k])),
  ];
  const [l, r] = range("u"),
    [t, b] = range("v");
  const s = Math.min(w / (r - l + 4), h / (b - t + 4)) * scale;
  const drawn = [],
    dots = [];
  for (const { u, v, c } of points) {
    const x = w / 2 + (u - (l + r) / 2) * s + offset[0],
      y = h / 2 + (v - (t + b) / 2 - 0.5) * s + offset[1];
    if (x < -s || x > w + s || y < -2 * s || y > h + s) continue;
    if (c[4]) {
      dots.push({ x, y, c });
      continue;
    }
    const color = shades[c[3].split(":")[1]] || blockColor(c[3]);
    function face(path, shade) {
      ctx.beginPath();
      for (const [a, b] of path) ctx.lineTo(x + a * s, y + b * s);
      ctx.closePath();
      ctx.fillStyle = color;
      ctx.fill();
      if (shade) {
        ctx.fillStyle = "rgba(7,29,34," + shade + ")";
        ctx.fill();
      }
      if (s > 3) {
        ctx.strokeStyle = "#16343028";
        ctx.lineWidth = 0.7;
        ctx.stroke();
      }
    }
    face(
      [
        [0, -0.5],
        [1, 0],
        [0, 0.5],
        [-1, 0],
      ],
      0,
    );
    face(
      [
        [-1, 0],
        [0, 0.5],
        [0, 1.5],
        [-1, 1],
      ],
      0.14,
    );
    face(
      [
        [1, 0],
        [0, 0.5],
        [0, 1.5],
        [1, 1],
      ],
      0.32,
    );
    drawn.push({ x, y, s, c });
  }
  for (const { x, y, c } of dots) {
    ctx.beginPath();
    if (c[4] === "focus") {
      ctx.arc(x, y, 23, 0, 2 * Math.PI);
      ctx.strokeStyle = "#ffffff";
      ctx.lineWidth = 13;
      ctx.stroke();
      ctx.strokeStyle = "#c22f52";
      ctx.lineWidth = 8;
      ctx.stroke();
      continue;
    }
    ctx.arc(x, y, 10, 0, 2 * Math.PI);
    ctx.fillStyle = c[4] === "tile" ? "#e79420" : "#8555c7";
    ctx.fill();
    ctx.strokeStyle = "white";
    ctx.lineWidth = 3;
    ctx.stroke();
    drawn.push({ x, y: y - 7, s: 14, c });
  }
  return drawn;
}
fetch("/static/island.json")
  .then((r) => r.json())
  .then((data) => paint($("cover"), data))
  .catch(() => toast("示例预览加载失败", true));
function render() {
  const y = +$("cut").value,
    mode = $("slice").value;
  $("height").value = "Y " + y;
  const visible = ($("pins").checked ? model.concat(markers) : model).filter(
    (c) =>
      mode === "all" ||
      (mode === "above"
        ? c[1] >= y
        : mode === "below"
          ? c[1] <= y
          : c[1] === y),
  );
  if (focusCell && mode==="one" && focusCell[1]===y)
    visible.push([...focusCell,"","focus"]);
  hits = paint($("model"), visible, turn, zoom, pan);
  $("model-info").textContent =
    turn * 90 +
    "° · " +
    number(visible.filter((c) => !c[4]).length) +
    " 格" +
    (sample > 1 ? "（抽样）" : "");
}
const post = (op, fields = {}) =>
  api("/api/studio", { method: "POST", json: { id: planId, op, ...fields } });
const bind = (id, fn) => ($(id).onclick = () => busy($(id), fn));
function selectBox(layer = false) {
  for (const [id, corner] of [
    ["cornerA", plan.world_min],
    ["cornerB", plan.world_max],
  ]) {
    const a = [...corner];
    if (layer) a[1] = +$("cut").value;
    $(id).value = a.join(" ");
  }
}
function studioPlan(keepView) {
  const layer=+$("cut").value;
  focusCell=null;
  window.resetBook?.();
  pick="";
  pointers.clear();
  cancelAnimationFrame(frame);
  frame=0;
  updateContents();
  $("confirm-build").checked = false;
  $("report").hidden = true;
  $("undo").disabled = !plan.undo;
  $("redo").disabled = !plan.redo;
  $("cut").min = plan.world_min[1];
  $("cut").max = plan.world_max[1];
  $("cut").value = keepView ? layer : plan.world_min[1];
  if (!keepView) {
    $("slice").value = "all";
    $("brush").value = "";
    turn=0;zoom=1;pan=[0,0];
    selectBox();
  }
  const id = planId;
  markers = [];
  model = [];
  window.siteUpdate?.();
  render();
  post("model")
    .then((data) => {
      if (planId !== id) return;
      markers = data.markers || [];
      model = data.cells;
      sample = data.step;
      window.siteDraw?.();
      render();
    })
    .catch((e) => {if (id===planId)toast(e.message, true)});
}
function coords(id) {
  const a = $(id)
    .value.trim()
    .split(/[ ,，]+/)
    .map(Number);
  if (a.length !== 3 || !a.every(Number.isInteger))
    throw Error("坐标需要三个整数，用空格分隔");
  return a;
}
function changeFields() {
  const op = $("op").value;
  for (const [id, actions] of Object.entries({
    mask: ["replace"],
    direction: ["orient"],
    "accent-block": ["checker", "bands"],
    spacing: ["checker", "bands", "pillars"],
    block: ["checker","bands","frame","stairs","pillars","gable","dome","tube","globe","line", "replace", "fill", "walls", "shell", "ball", "cylinder"],
    delta: ["move", "copy", "stack"],
    times: ["stack"],
  })) {
    $(id).parentElement.style.display = actions.includes(op) ? "block" : "none";
  }
}
$("op").onchange = changeFields;
changeFields();
async function apply(op) {
  const fields = {};
  if (!["undo", "redo"].includes(op)) {
    fields.a = coords("cornerA");
    fields.b = coords("cornerB");
    if (["move", "copy", "stack"].includes(op)) fields.delta = coords("delta");
    fields.direction = $("direction").value;
    fields.times = +$("times").value;
    fields.mask = $("mask").value;
    fields.accent = $("accent-block").value;
    fields.spacing = +$("spacing").value;
    fields.block = $("block").value;
  }
  const id = planId,
    result = await post(op, fields);
  if (id !== planId) return;
  plan = result;
  planId = result.plan_id;
  showPlan(true,true);
  toast("已更新预演，尚未写入世界");
}
bind("apply", () => apply($("op").value));
for (const op of ["undo", "redo"])
  $(op).onclick = () => apply(op).catch((e) => toast(e.message, true));
$("entire").onclick = () => selectBox();
$("one").onclick = () => selectBox(true);
for (const k of ["A", "B"])
  $("pick" + k).onclick = () => {
    pick = k;
    toast("点击模型选取角点 " + k);
  };
function changeZoom(f) {
  zoom = Math.max(0.25, Math.min(10, zoom * f));
  render();
}
$("plus").onclick = () => changeZoom(1.25);
$("minus").onclick = () => changeZoom(0.8);
$("turnL").onclick = () => {
  turn = (turn + 3) % 4;
  render();
};
$("turnR").onclick = () => {
  turn = (turn + 1) % 4;
  render();
};
$("reset").onclick = () => {
  focusCell = null;
  turn = 0;
  pan = [0, 0];
  zoom = 1;
  render();
};
const view = $("model");
const pointers=new Map();
let frame=0,gesture=null;
const requestRender=()=>{
  if(!frame)frame=requestAnimationFrame(()=>{frame=0;render()});
};
function pointerState(){
  const [a,b]=pointers.values();
  return b ? {x:(a.x+b.x)/2,y:(a.y+b.y)/2,d:Math.max(1,Math.hypot(a.x-b.x,a.y-b.y))}:a;
}
function beginGesture(tap){
  gesture=pointers.size ? {...pointerState(),tap,zoom,pan} : null;
}
// Zoom around the user's fingers, keeping the pointed block in view.
function transformView(start,x,y,factor) {
  const rect=view.getBoundingClientRect();
  const scaleX=view.width/rect.width, scaleY=view.height/rect.height;
  zoom=Math.max(.25,Math.min(10,start.zoom*factor));
  const ratio=zoom/start.zoom;
  pan=[(x-rect.x-rect.width/2)*scaleX-((start.x-rect.x-rect.width/2)*scaleX-start.pan[0])*ratio,
       (y-rect.y-rect.height/2)*scaleY-((start.y-rect.y-rect.height/2)*scaleY-start.pan[1])*ratio];
  requestRender();
}
view.onwheel = (e) => {
  e.preventDefault();
  const x=e.clientX,y=e.clientY;
  transformView({x,y,zoom,pan},x,y,e.deltaY<0?1.15:1/1.15);
};
view.onpointerdown = (e) => {
  if(e.button!==0||pointers.size>=2)return;
  view.setPointerCapture(e.pointerId);
  pointers.set(e.pointerId,{x:e.clientX,y:e.clientY});
  beginGesture(pointers.size===1);
};
view.onpointermove = (e) => {
  if (!pointers.has(e.pointerId)) return;
  pointers.set(e.pointerId,{x:e.clientX,y:e.clientY});
  const pos=pointerState();
  if(gesture.tap && Math.hypot(pos.x-gesture.x,pos.y-gesture.y)<=5)return;
  gesture.tap=false;
  transformView(gesture,pos.x,pos.y,pos.d?pos.d/gesture.d:1);
};
view.onpointercancel=view.onlostpointercapture=e=>{
  if(pointers.delete(e.pointerId))beginGesture(false);
};
view.onpointerup = (e) => {
  if(!pointers.delete(e.pointerId))return;
  const start = gesture;
  beginGesture(false);
  if (!start?.tap || Math.hypot(e.clientX - start.x, e.clientY - start.y) > 5) return;
  const x = (e.offsetX * view.width) / view.clientWidth,
    y = (e.offsetY * view.height) / view.clientHeight;
  const hit = hits
    .slice()
    .reverse()
    .find(
      (p) =>
        Math.abs(x - p.x) <= p.s &&
        Math.abs(y - p.y - 0.5 * p.s) + 0.5 * Math.abs(x - p.x) <= p.s,
    );
  if (!hit) return;
  if (focusCell) { focusCell=null; render(); }
  const xyz = hit.c.slice(0, 3).join(" ");
  if (pick) {
    const axes = $("lock").value;
    let corner = xyz;
    if (pick === "B" && axes) {
      try {
        corner = coords("cornerA")
          .map((n, i) => (axes.includes("xyz"[i]) ? hit.c[i] : n))
          .join(" ");
      } catch (err) {
        toast(err.message, true);
        return;
      }
    }
    $("corner" + pick).value = corner;
    pick = "";
  } else if (hit.c[4] && !$("brush").value) {
    $("model-info").textContent = xyz + " · " + hit.c[3];
    $("open-data").click();
    return;
  } else if ($("brush").value) {
    const r = Math.min(24, Math.max(0, Math.trunc(+$("radius").value) || 0));
    $("op").value = $("brush").value;
    changeFields();
    for (const [which, m] of [
      ["A", -1],
      ["B", 1],
    ])
      $("corner" + which).value = hit.c
        .slice(0, 3)
        .map(
          (n, i) =>
            n + (i === 1 && $("brush").value === "cylinder" ? 0 : r * m),
        )
        .join(" ");
    $("apply").click();
  } else {
    $("mask").value = hit.c[3];
    if ($("op").value !== "replace") $("block").value = hit.c[3];
  }
  $("model-info").textContent = xyz + " · " + hit.c[3];
};
function syncLayer() {
  if (focusCell && focusCell[1] !== +$("cut").value) focusCell = null;
  $("layer-slider").value = $("cut").value;
  schedulePreview();
  render();
}
$("cut").oninput = syncLayer;
$("slice").onchange = render;
$("layer-slider").oninput = $("layer-y").onchange = () => {
  $("cut").value = $("layer-slider").value;
  render();
};
for (const [key, n] of [
  ["up", 1],
  ["down", -1],
])
  $(key).onclick = () => {
    if ($("slice").value === "all") $("slice").value = "one";
    $("cut").value = +$("cut").value + n;
    syncLayer();
  };
function download(blob, name) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}
const connection = () => {
  if (!selectedPid) throw Error("请先在下方刷新并选择游戏进程");
  return { pid: selectedPid, jdk_path: $("jdk-path").value.trim() };
};
async function binary(op, fields = {}) {
  const r = await fetch("/api/studio", {
    method: "POST",
    headers: { "X-Restorer-Token": token, "Content-Type": "application/json" },
    body: JSON.stringify({ id: planId, op, ...fields }),
  });
  if (!r.ok) throw Error((await r.json()).error);
  await download(await r.blob(), op + (op === "structure" ? ".nbt" : ".litematic"));
}
bind("capture", () =>
  binary("capture", {
    ...connection(),
    a: coords("capA"),
    b: coords("capB"),
    version: +$("version").value,
  }),
);
bind("structure", () => binary("structure"));
bind("save", () => binary("save"));
bind("func", exportFunction);
bind("csv", exportMaterials);
bind("stock-export", exportMaterials);
function exportMaterials() {
  const lines = ["方块 ID,需求,已备,缺少,每组数量,缺少整组,缺少余数"];
  for (const item of plan.materials) {
    const {available,missing,unit,groups,extra} = stockLine(item);
    const id = item.name.replace(/^[=+@\-\s]/, c => "'" + c).replace(/"/g,'""');
    lines.push(['"'+id+'"',item.count,available,missing,unit,groups,extra].join(","));
  }
  return download(new Blob(["\ufeff",lines.join("\r\n")],{type:"text/csv;charset=utf-8"}),"materials.csv");
}
bind("check", async () => {
  const id = planId,
    fields = connection();
  toast("正在读取已加载区块…");
  const data = await post("verify", fields);
  if (id !== planId) return;
  $("report").hidden = false;
  $("report").textContent =
    "PID " +
    fields.pid +
    " · 仅核对方块状态，未核对物品与实体\n" +
    Object.entries(data.counts)
      .map(([k, v]) => k + " " + v)
      .join("   ") +
    "\n差异明细（最多 2000 行） · 类型 / X Y Z / 目标 / 实际\n" +
    data.rows.map((r) => r.join("  ")).join("\n");
});
$("choose").onclick = () => {delete $("file-input").dataset.from;$("file-input").click()};
bind("demo", async () => {
  if (await replaceDocument(()=>api("/api/demo", { method: "POST", headers:documentHeaders(), json: {} })))
    await makePlan();
});
$("navedit").onclick = (e) => {
  if (!plan) {
    e.preventDefault();
    toast("导入投影后，点击「进入编辑器」");
    $("placement-section").scrollIntoView();
  }
};
const step = () =>
  Math.max(1, Math.min(1024, Math.trunc(+$("unit").value) || 1));
for (const axis of ["x", "y", "z"])
  for (const n of [-1, 1]) {
    const button = document.createElement("button");
    button.textContent = axis.toUpperCase() + (n < 0 ? " −" : " +");
    button.onclick = () => {
      const input = $("center-" + axis);
      if(!Number.isInteger(input.valueAsNumber))return toast("请先填写完整的整数坐标",true);
      input.value = input.valueAsNumber + n * step();
      changePlacement();
    };
    $("nudge").append(button);
  }
for (const action of ["snap", "chunk"])
  $(action).onclick = () => {
    if(["center-x","center-z"].some(k=>!Number.isInteger($(k).valueAsNumber)))return toast("请先填写完整的整数坐标",true);
    const d = action === "chunk" ? 16 : step();
    for (const k of ["center-x", "center-z"])
      $(k).value =
        (action === "chunk" ? Math.floor : Math.round)(+$(k).value / d) * d;
    changePlacement();
  };
const settings = [
  "center-x",
  "center-y",
  "center-z",
  "rotation",
  "mirror",
  "y-mode",
  "replace-mode",
  "unit",
  "command-delay",
];
bind("store", () => {
  preferences.set(
    "studio.v1",
    JSON.stringify(settings.map((k) => $(k).value)),
  );
  toast("已在本机保存放置设置");
});
bind("restore", () => {
  const values = JSON.parse(preferences.get("studio.v1"));
  if (!values) throw Error("尚未保存设置");
  settings.forEach((k, i) => ($(k).value = values[i]));
  if(changePlacement())toast("已读取设置");
});
document.addEventListener("keydown", (e) => {
  if (!plan || document.querySelector("dialog[open]") || /INPUT|SELECT|TEXTAREA/.test(e.target.tagName) || e.altKey)
    return;
  const key = (
    e.ctrlKey || e.metaKey
      ? { z: "undo", y: "redo" }
      : { r: "turnR", "[": "down", "]": "up" }
  )[e.key.toLowerCase()];
  if (key) {
    e.preventDefault();
    $(key).click();
  }
});
for (const ev of ["dragover", "drop"])
  $("source-section").addEventListener(ev, (e) => {
    e.preventDefault();
    if (ev === "drop")
      loadFile(e.dataTransfer.files[0]).catch((err) =>
        toast(err.message, true),
      );
  });

bind("merge", async () => {
  const file = $("mergeFile").files[0];
  if (!file) throw Error("请先选择第二份投影");
  const id=planId;
  const params = new URLSearchParams({
    id,
    center: coords("mergeCenter").join(","),
    rotation: $("mergeRot").value,
  });
  const result = await api("/api/merge?" + params, {
    method: "POST",
    body: file,
  });
  if(id!==planId)return;
  plan = result;
  planId = result.plan_id;
  showPlan(true,true);
  toast("已合并至当前预演");
});

let records = [];
$("confirm-contents").onchange = refreshButtons;
function updateContents() {
  const d = plan.contents;
  records = [];
  $("manifest").hidden = !(d.tiles || d.entities);
  const counts = [[d.tiles, "方块实体"], [d.containers, "物品列表"],
                  [d.slots, "物品条目"], [d.entities, "实体"]];
  $("counts").replaceChildren(...counts.map(([value, label]) => {
    const span = document.createElement("span");
    span.textContent = number(value) + " 个" + label;
    return span;
  }));
  $("consent-wrap").hidden = !(
    (d.tiles && d.write_tiles) ||
    (d.entities && d.write_entities)
  );
  $("confirm-contents").checked = false;
  const notes = [];
  if (d.unknown)
    notes.push(d.unknown + " 个容器缺少 Items，请检查后再决定是否覆盖库存");
  if (!d.write_tiles && d.tiles) notes.push("指令不写入方块实体 NBT");
  if (!d.write_entities && d.entities) notes.push("指令不生成实体");
  if (d.bad) notes.push("检测到指令不可用字符，请导出原版结构 .nbt");
  else if (d.long)
    notes.push(
      d.long +
        " 条指令超过直连长度，已禁止直接执行。请导出原版结构 .nbt 或 .mcfunction",
    );
  $("data-note").textContent = notes.join(" · ");
}
bind("open-data", async () => {
  const id = planId;
  const data = await post("inspect");
  if (planId !== id) return;
  records = data.rows;
  $("data-query").value = "";
  $("data-kind").value = "";
  drawRecords();
  $("inspector").showModal();
});
$("close-data").onclick = () => $("inspector").close();
$("data-query").oninput = $("data-kind").onchange = drawRecords;
function drawRecords() {
  const query = $("data-query").value.trim().toLowerCase(),
    kind = $("data-kind").value;
  const list = records.filter(
    (r) =>
      (!kind || r[0] === kind) &&
      (!query || r.join(" ").toLowerCase().includes(query)),
  );
  $("data-view").replaceChildren();
  for (const [type, id, xyz, items, text] of list.slice(0, 200)) {
    const card = document.createElement("article");
    const node = (tag, label, parent = card) => {
      const el = document.createElement(tag);
      el.textContent = label;
      parent.append(el);
      return el;
    };
    node("small", type + "   /   " + xyz.join("  "));
    node("strong", id);
    if (items) node("p", items);
    const locate = node("button", "定位到本层");
    locate.onclick = () => {
      $("inspector").close();
      $("cut").value = Math.floor(xyz[1]);
      $("slice").value = "one";
      syncLayer();
      $("cornerA").value = $("cornerB").value = xyz.map(Math.floor).join(" ");
      $("model").scrollIntoView({ block: "center" });
      toast("已将选区设为 " + $("cornerA").value);
    };
    const details = node("details", "");
    node("summary", "查看 SNBT", details);
    node("pre", text, details);
    $("data-view").append(card);
  }
  $("data-footer").textContent =
    "匹配 " +
    list.length +
    " 条" +
    (list.length > 200 ? "，显示前 200 条，请输入更精确的关键词" : "");
}
$("brush").onchange = () => {
  if ($("brush").value) {
    $("op").value = $("brush").value;
    changeFields();
    toast("点击模型会把目标方块绘入预演，可撤销");
  }
};

$("pins").onchange = render;
for (const key of ["write-tiles", "write-entities"])
  $(key).onchange = async () => {
    if (!plan) return;
    const id = planId;
    $("write-tiles").disabled = $("write-entities").disabled = true;
    try {
      const next = await post("policy", {
        write_tiles: $("write-tiles").checked,
        write_entities: $("write-entities").checked,
      });
      if (id !== planId) return;
      plan = next;
      planId = next.plan_id;
      showPlan(true,true);
    } catch (err) {
      if (plan) {
        $("write-tiles").checked = plan.contents.write_tiles;
        $("write-entities").checked = plan.contents.write_entities;
      }
      toast(err.message, true);
    } finally {
      $("write-tiles").disabled = $("write-entities").disabled = false;
    }
  };

if(window.StudioPhone || navigator.maxTouchPoints)
  $("gesture-help").textContent="单指平移 · 双指缩放 · 轻点取样";
