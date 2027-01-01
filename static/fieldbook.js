"use strict";
(() => {
  const dialog = $("book"), summary = $("book-summary"), results = $("book-results");
  const hints = {
    layers: "按非空气格统计。点层号查看分层用料，勾选记录施工进度。重新编辑后进度重置。",
    chunks: "按世界区块划分。点行查看区块内的用料或单独导出。",
    palette: "按两个角点计算，包含端点。书签跟随本次打开的投影。",
    check: "仅检查投影中的方块。下方无支撑按投影判断，仍需核对目标地形。未检查指令内容或实体行为。",
    find: "查找完整预演中的方块，点结果将选区设为该格。大模型的 3D 图可能抽样。",
    change: "对比上一步编辑的方块状态，含移出当前范围的坐标。未比较实体或物品。"
  };
  const kinds = {all:"全部关注项",clear:"计划清空",fall:"下方无支撑",fluid:"流体与含水方块",
    special:"命令、结构、刷怪与 TNT",circuit:"常见红石元件",custom:"非原版命名空间",tile:"含方块实体"};
  let mode, page, generation = 0, levels = [], done = new Set(), pins = [], source = "", version = "";
  const button = (text, action, parent) => {
    const node = document.createElement("button");
    node.type = "button";
    node.textContent = text;
    node.onclick = action;
    parent.append(node);
    return node;
  };
  const fail = error => {summary.textContent = error.message; summary.scrollIntoView({block:"nearest"})};
  const remember = () => {
    try {sessionStorage.setItem("studio.fieldbook",JSON.stringify({source,version,pins,done:[...done]}))} catch {}
  };
  function restore() {
    if (source === schematic.source_id && version === planId) return;
    let saved;
    try { saved = JSON.parse(sessionStorage.getItem("studio.fieldbook")); } catch {}
    source = schematic.source_id;
    version = planId;
    pins = saved?.source === source && Array.isArray(saved.pins) ? saved.pins.slice(0,30) : [];
    done = new Set(saved?.version === version && Array.isArray(saved.done) ? saved.done : []);
    remember();
  }
  window.resetBook = () => {
    generation++;
    if (dialog.open) dialog.close();
  };
  function setBox(a,b) {
    $("book-a").value = a.join(" ");
    $("book-b").value = b.join(" ");
  }
  function box() {
    const a = coords("book-a"), b = coords("book-b");
    if ([...a,...b].some(n=>Math.abs(n)>30000000)) throw Error("坐标超出允许范围");
    return {a,b};
  }
  function locate(a,b) {
    $("cornerA").value = a.join(" ");
    $("cornerB").value = b.join(" ");
    $("brush").value = "";
    pick = "";
    focusCell = null;
    zoom = 1;
    pan = [0,0];
    if (a[1]===b[1] && a[1]>=plan.world_min[1] && a[1]<=plan.world_max[1]) {
      if (a.every((n,i)=>n===b[i])) focusCell=a;
      $("cut").value = a[1];
      $("slice").value = "one";
      syncLayer();
    } else {
      $("slice").value="all";
      render();
    }
    dialog.close();
    $("model").scrollIntoView({block:"center"});
    toast("已设置选区 " + a.join(" ") + (a.join()===b.join() ? "" : " → "+b.join(" ")));
  }
  function pinsList() {
    const list = $("box-pins");
    list.replaceChildren();
    for (const pin of pins) {
      const row = document.createElement("div");
      button(pin.title,()=>{setBox(pin.a,pin.b);query()},row);
      button("删除",()=>{pins=pins.filter(p=>p!==pin);remember();pinsList()},row);
      list.append(row);
    }
  }
  $("box-pin").onclick = () => {
    try {
      if (pins.length >= 30) throw Error("已有 30 个书签，请先移除不再需要的书签");
      const {a,b} = box();
      pins.push({a,b,title:$("box-title").value.trim() || a.join(" ")+" → "+b.join(" ")});
      $("box-title").value = "";
      remember();
      pinsList();
    } catch(e){fail(e)}
  };
  $("box-use").onclick = () => {try { const {a,b}=box();locate(a,b) } catch(e){fail(e)}};
  for (const id of ["book-a","book-b"]) {
    $(id).oninput = () => {
      generation++;
      results.replaceChildren();
      $("book-paging").hidden=true;
      $("box-metrics").textContent="";
      summary.textContent="更新统计后查看选区用料";
    };
  }
  for (const id of ["box-save","box-bare"]) $(id).onclick = async () => {
    $(id).disabled=true;
    try { await binary("selection",{...box(),bare:id==="box-bare"}) }
    catch(e){fail(e)}
    finally {$(id).disabled=false}
  };
  function scope(a,b) {
    setBox(a,b);
    switchPage("palette");
  }
  function layer(y) {
    scope([plan.world_min[0],y,plan.world_min[2]], [plan.world_max[0],y,plan.world_max[2]]);
  }
  function progress() {
    const count=levels.filter(y=>done.has(y)).length;
    $("layer-progress").max=levels.length || 1;
    $("layer-progress").value=count;
    $("next-layer").disabled=count===levels.length;
    $("reset-layers").disabled=!count;
    summary.textContent="已完成 "+number(count)+" / "+number(levels.length)+" 层";
  }
  $("next-layer").onclick=()=>layer(levels.find(y=>!done.has(y)));
  $("reset-layers").onclick=()=>{
    if (confirm("清空本次预演的分层完成标记？")) {done.clear();remember();query(page)}
  };
  function showRow([key,value]) {
    const row=document.createElement("div");
    if (mode==="layers") {
      const label=document.createElement("label"), check=document.createElement("input");
      check.type="checkbox";
      check.checked=done.has(key);
      check.setAttribute("aria-label","完成 Y "+key);
      check.onchange=()=>{
        if (check.checked) done.add(key); else done.delete(key);
        progress();remember();
      };
      label.append(check);row.append(label);
      button("Y "+key+"　·　"+number(value)+" 格",()=>layer(key),row);
      button("看模型",()=>locate([plan.world_min[0],key,plan.world_min[2]],[plan.world_max[0],key,plan.world_max[2]]),row);
    } else if (mode==="chunks") {
      const [x,z]=key.map(n=>n*16);
      button("区块 "+key.join(", ")+"　·　"+number(value)+" 格",()=>scope(
        plan.world_min.map((n,i)=>Math.max(n,[x,n,z][i])),
        plan.world_max.map((n,i)=>Math.min(n,[x+15,n,z+15][i]))),row);
    } else if (mode==="palette") {
      button(key.replace(/^minecraft:/,"")+"　× "+number(value),()=>{
        $("mask").value=key;
        $("op").value="replace";
        changeFields();
        $("box-use").click();
      },row).title="设为替换源并选中范围";
    } else {
      button(key.join("  ")+"　·　"+value,()=>locate(key,key),row);
    }
    results.append(row);
  }
  async function query(index=0) {
    const ticket=++generation;
    page=index;
    results.replaceChildren();
    $("book-paging").hidden=true;
    $("book-progress").hidden=true;
    summary.textContent="正在核对完整预演…";
    try {
      const range=mode==="palette" ? box() : {a:plan.world_min,b:plan.world_max};
      let material=$("find-id").value.trim();
      if (mode==="find" && !material) throw Error("请输入方块 ID");
      if (!material.includes(":")) material="minecraft:"+material;
      const data=await post("report",{mode,page,...range,material,kind:$("book-filter").value});
      if (ticket!==generation || !dialog.open) return;
      const {total,rows,size,totals}=data;
      summary.textContent="共 "+number(total)+" 项";
      if (mode==="palette") {
        const {a,b}=range, dims=a.map((n,i)=>Math.abs(n-b[i])+1);
        const volume=dims.reduce((v,n)=>v*BigInt(n),1n);
        $("box-metrics").textContent=dims.join(" × ")+"　·　"+volume.toLocaleString()+" 格　·　两点距离 "+Math.hypot(...dims.map(n=>n-1)).toFixed(2);
        summary.textContent=number(data.solid)+" 个非空气方块 · "+number(total)+" 种。点材料设为替换源并选中范围。";
      } else if (mode==="layers") {
        levels=data.levels;
        $("book-progress").hidden=false;
        progress();
      } else if (mode==="check") {
        const filter=$("book-filter"), value=filter.value;
        filter.replaceChildren(...Object.entries(kinds).map(([k,label])=>new Option(
          label+(k==="all"?"":" · "+number(totals[k])),k==="all"?"":k)));
        filter.value=value;
        summary.textContent=number(total)+" 个位置";
      } else if (mode==="change") {
        summary.textContent="新增 "+number(totals.added)+" · 修改 "+number(totals.changed)+" · 移除 "+number(totals.removed);
      }
      rows.forEach(showRow);
      $("book-paging").hidden=total<=size;
      $("book-prev").disabled=!page;
      $("book-next").disabled=(page+1)*size>=total;
      $("book-index").textContent=(page+1)+" / "+Math.ceil(total/size);
      if (page || total>size) summary.scrollIntoView({block:"nearest"});
    } catch(e) {if(ticket===generation) fail(e)}
  }
  function switchPage(next) {
    mode=next;
    dialog.querySelectorAll("[data-page]").forEach(b=>b.setAttribute("aria-pressed",String(b.dataset.page===mode)));
    $("book-box").hidden=mode!=="palette";
    $("box-metrics").textContent="";
    $("find-wrap").hidden=mode!=="find";
    $("book-filter").hidden=mode!=="check";
    $("book-hint").textContent=hints[mode];
    dialog.querySelector(".book-body").scrollTop=0;
    if (mode==="palette") pinsList();
    query();
  }
  window.openBook = (next,material="")=>{
    if (!plan) return toast("请先生成预演",true);
    restore();
    $("book-a").value=$("cornerA").value;
    $("book-b").value=$("cornerB").value;
    $("book-filter").value="";
    $("find-id").value=material || $("mask").value;
    $("palette-ids").replaceChildren(...plan.materials.slice(0,500).map(i=>new Option(i.name,i.name)));
    dialog.showModal();
    switchPage(next);
  };
  $("book-close").onclick=()=>dialog.close();
  $("book-open").onclick=()=>openBook("layers");
  $("book-review").onclick=()=>openBook("check");
  $("box-open").onclick=()=>openBook("palette");
  dialog.querySelectorAll("[data-page]").forEach(b=>b.onclick=()=>switchPage(b.dataset.page));
  $("box-measure").onclick=$("find-go").onclick=$("book-filter").onchange=()=>query();
  $("find-id").oninput=()=>{
    generation++;
    results.replaceChildren();
    $("book-paging").hidden=true;
    summary.textContent="点击查找坐标以更新结果";
  };
  $("find-id").onkeydown=e=>{if(e.key==="Enter")query()};
  $("book-prev").onclick=()=>query(page-1);
  $("book-next").onclick=()=>query(page+1);

  function purchase() {
    const rows=[];
    const unit=+$("stack-size").value;
    for(const {name,count} of plan.materials) {
      const need=Math.ceil(count*(100 + +$("waste").value)/100);
      const missing=need-(stocks.get(name)||0);
      if(missing>0) rows.push([name,missing,Math.ceil(missing/unit)]);
    }
    return rows;
  }
  window.updatePacking=()=>{
    if (!plan) return;
    const rows=purchase(), slots=rows.reduce((s,row)=>s+row[2],0);
    $("packing").textContent=slots ? "还需 "+rows.length+" 种 · "+number(slots)+" 格 · 至少 "+number(Math.ceil(slots/27))+" 个潜影盒" : "采购清单已备齐";
    $("shopping").disabled=!slots;
  };
  $("waste").onchange=window.updatePacking;
  $("stock-order").onchange=()=>renderMaterials();
  bind("shopping",()=>{
    const rows=purchase().map(([name,missing,slots])=>{
      const safe=name.replace(/^[=+@\-\s]/,c=>"'"+c).replace(/"/g,'""');
      return '"'+safe+'",'+missing+','+slots;
    });
    return download(new Blob(["\ufeff方块 ID,需采购,占用格数\r\n",rows.join("\r\n")],{type:"text/csv"}),"shopping.csv");
  });
  bind("stock-backup",()=>download(new Blob([JSON.stringify({format:"restorer-stock-1",items:[...stocks]})],
    {type:"application/json"}),"inventory.json"));
  $("stock-import").onclick=()=>$("stock-file").click();
  $("stock-file").onchange=async e=>{
    const file=e.target.files[0], sourceId=schematic?.source_id;
    e.target.value="";
    if(!file)return;
    try {
      if(file.size>2*1024*1024)throw Error("库存文件上限为 2 MiB");
      const data=JSON.parse(await file.text());
      if(data?.format!=="restorer-stock-1" || !Array.isArray(data.items))throw Error("库存格式不正确");
      const next=new Map();
      for(const pair of data.items) {
        if(!Array.isArray(pair)||pair.length!==2||typeof pair[0]!=="string"||!pair[0]||
           !Number.isSafeInteger(pair[1])||pair[1]<1||pair[1]>999999999||next.has(pair[0]))
          throw Error("库存条目无效或重复，原库存未改变");
        next.set(...pair);
      }
      if(!plan||sourceId!==schematic.source_id)return;
      if(!confirm("将用文件中的 "+next.size+" 种库存替换本次已备记录，继续吗？"))return;
      stocks.clear();
      next.forEach((v,k)=>stocks.set(k,v));
      storeStocks();renderMaterials();toast("库存已导入");
    }catch(err){toast(err instanceof SyntaxError?"无法读取库存 JSON":err.message,true)}
  };
})();
