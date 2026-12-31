"use strict";
// The backend counts every block. Each map cell shows just the highest-priority
// result over the full Y range. Never infer a quantity from coloured pixels.
(() => {
  const labels=["范围外","状态相同","新增","保留","替换","清空","覆盖方块实体"];
  const names=["","same","added","kept","changed","removed","tile"];
  const canvas=$("impact-map");
  const context=canvas.getContext("2d");
  let result=null, cursor=null;
  function draw(){
    if(!result)return;
    const {width,height,cells,scale}=result.impact.map;
    const styles=getComputedStyle(canvas);
    const colors=names.map((name,i)=>i?styles.getPropertyValue("--impact-"+name):"transparent");
    const unit=16;
    canvas.width=width*unit;
    canvas.height=height*unit;
    canvas.style.width=Math.min(480,220*width/height,Math.max(width*16,96))+"px";
    for(let i=0;i<cells.length;i++){
      const x=i%width, z=Math.floor(i/width);
      context.fillStyle=colors[cells[i]];
      context.fillRect(x*unit+1,z*unit+1,unit-2,unit-2);
    }
    if(!cursor)return;
    const [x,z]=cursor;
    context.lineWidth=2;
    for(const [color,pad] of [["#111",1],["#fff",3]]){
      context.strokeStyle=color;
      context.strokeRect(x*unit+pad,z*unit+pad,unit-2*pad,unit-2*pad);
    }
    const range=(start,axis,limit)=>{
      const first=start+axis*scale, last=Math.min(limit,first+scale-1);
      return first===last?first:first+"…"+last;
    };
    $("impact-point").textContent="X "+range(result.lo[0],x,result.hi[0])+
      "　Z "+range(result.lo[2],z,result.hi[2])+" · "+labels[cells[z*width+x]];
  }
  function move(x,z){
    const {width,height}=result.impact.map;
    cursor=[Math.min(width-1,Math.max(0,x)),Math.min(height-1,Math.max(0,z))];
    draw();
  }
  canvas.addEventListener("click",event=>{
    if(!result)return;
    const r=canvas.getBoundingClientRect(), m=result.impact.map;
    move(Math.floor((event.clientX-r.left)*m.width/r.width),Math.floor((event.clientY-r.top)*m.height/r.height));
  });
  canvas.addEventListener("keydown",event=>{
    const delta={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]}[event.key];
    if(!result||!delta)return;
    event.preventDefault();
    const [x,z]=cursor||[0,0];
    move(x+delta[0],z+delta[1]);
  });
  window.addEventListener("appearancechange",draw);
  window.showImpact=review=>{
    const card=$("site-impact");
    result=review?.impact?review:null;
    card.hidden=!result;
    if(!result)return;
    cursor=null;
    const {map,counts,examples,written}=result.impact;
    const count=counts.changed+counts.removed;
    $("impact-total").textContent="将写入 "+number(written)+" 格";
    const legend=$("impact-legend");
    legend.replaceChildren();
    for(const i of [2,4,5,3,1,6]){
      const item=document.createElement("div"),marker=document.createElement("i");
      marker.style.backgroundColor="var(--impact-"+names[i]+")";
      item.append(marker,labels[i]+" "+number(counts[names[i]]));
      legend.append(item);
    }
    const warning=$("impact-warning");
    warning.hidden=!counts.tile;
    warning.textContent="会覆盖原有的 "+number(counts.tile)+" 个方块实体，含 "+
      number(counts.slots)+" 条物品记录。即使方块状态相同，原有数据也可能丢失。";
    $("impact-protect").hidden=result.keep||!(count||counts.tile||counts.same);
    $("impact-point").textContent="轻点地图查看坐标和影响";
    $("impact-scale").textContent="上北下南 · 每格 "+map.scale+" × "+map.scale+" · 叠层显示最高风险";
    const details=$("impact-details"),list=$("impact-examples");
    list.replaceChildren();
    details.hidden=!examples.length;
    details.open=false;
    $("impact-label").textContent="查看落点示例（"+examples.length+"）";
    for(const row of examples){
      const li=document.createElement("li"),point=document.createElement("b"),desc=document.createElement("span");
      point.textContent=labels[names.indexOf(row.kind)]+"　"+row.point.join(" / ");
      const short=id=>id.replace(/^minecraft:/,"");
      desc.textContent=short(row.before)+(row.kind==="kept"?" · 保留原方块":" → "+short(row.after));
      li.append(point,desc);
      list.append(li);
    }
    draw();
  };
})();
