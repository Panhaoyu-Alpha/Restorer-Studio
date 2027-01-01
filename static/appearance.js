"use strict";
(() => {
  const root=document.documentElement, get=id=>document.getElementById(id);
  const presets={"#198565":"松柏绿","#2973dd":"海洋蓝","#7954d6":"鸢尾紫","#cf4872":"蔷薇粉","#d46c20":"琥珀橙","#64748b":"岩石灰"};
  const defaults={mode:"system",theme:"coast",color:"#198565"};
  let saved=defaults;
  try { saved=JSON.parse(get("appearance-data").textContent); } catch {}
  let draft={...saved}, busy=false;
  const system=matchMedia("(prefers-color-scheme: dark)");
  function isDark(){
    return draft.mode==="dark" || (draft.mode==="system" && (window.StudioPhone?.night?.() ?? system.matches));
  }
  const rgb=hex=>hex.slice(1).match(/../g).map(x=>parseInt(x,16));
  const format=values=>"#"+values.map(x=>Math.round(x).toString(16).padStart(2,"0")).join("");
  function mix(a,b,f){
    const dest=rgb(b);
    return format(rgb(a).map((x,i)=>x+(dest[i]-x)*f));
  }
  function luminance(hex){
    return rgb(hex).reduce((sum,n,i)=>{
      const s=n/255;
      return sum+(s<=.04045?s/12.92:Math.pow((s+.055)/1.055,2.4))*[.2126,.7152,.0722][i];
    },0);
  }
  function hue(color){
    const [r,g,b]=rgb(color), hi=Math.max(r,g,b),d=hi-Math.min(r,g,b);
    if(!d)return 0;
    return (360+Math.round(60*(hi===r?(g-b)/d:hi===g?2+(b-r)/d:4+(r-g)/d)))%360;
  }
  function spectrum(h){
    return format([0,8,4].map(n=>{
      const k=(n+h/30)%12;
      return 255*(.48-.33*Math.max(-1,Math.min(k-3,9-k,1)));
    }));
  }
  function apply(){
    const dark=isDark(), color=draft.color, mono=draft.theme==="minimal";
    root.dataset.scheme=dark?"dark":"light";
    root.dataset.look=draft.theme;
    root.style.colorScheme=dark?"dark":"light";
    const tint=(light,night,amount)=>mix(dark?night:light,color,mono?amount*.24:amount);
    let action=color;
    while(luminance(action)>.135)action=mix(action,"#000000",.08);
    let bright=color;
    while(luminance(bright)<.49)bright=mix(bright,"#ffffff",.1);
    const primary=dark?bright:action;
    const palette={
      canvas:tint("#f6f7f8","#0e1014",.038),paper:dark?tint("#ffffff","#181b20",.042):"#ffffff",
      soft:tint("#f6f7f8","#21242a",.058),field:tint("#ffffff","#12151a",.012),
      line:tint("#d6dbe0","#3a4049",.095),muted:tint("#53606a","#bdc6cf",.075),
      ink:tint("#14202a","#f3f6fa",.09),primary,action,"primary-dark":dark?mix(primary,"#ffffff",.15):mix(action,"#000000",.18),
      "on-primary":dark?"#10151a":"#ffffff",highlight:tint("#f9fafb","#20242b",.165),
      "hero-bg":mix("#0c1923",action,dark?.36:.58),"hero-key":mix(bright,"#ffffff",.36),
      "hero-text":mix(bright,"#ffffff",.78),danger:dark?"#ffa8a4":"#aa2e34",
      caution:dark?"#ffd299":"#80440d",warnbg:dark?"#392d1d":"#fff5e6",
      badbg:dark?"#3f242b":"#ffeded",accent:primary,success:dark?"#81dfad":"#146443",seed:color
    };
    for(const [name,val] of Object.entries(palette))root.style.setProperty("--"+name,val);
    document.querySelector('meta[name="theme-color"]').content=palette.paper;
    window.StudioPhone?.bars?.(dark,palette.paper);
    if(get("night-switch")){
      const label=dark?"切换到浅色模式":"切换到深色模式";
      get("night-switch").title=label;
      get("night-switch").setAttribute("aria-label",label);
      window.dispatchEvent(new Event("appearancechange"));
    }
  }
  apply();
  window.addEventListener("systemthemechange",apply);
  system.addEventListener?system.addEventListener("change",apply):system.addListener(apply);
  document.addEventListener("DOMContentLoaded",()=>{
    const panel=get("appearance"), hex=get("tone-hex"), slider=get("tone-hue"),note=get("prefs-note");
    function refresh(){
      apply();
      panel.querySelectorAll("[data-mode],[data-theme],[data-color]").forEach(btn=>{
        const key=Object.keys(btn.dataset)[0];
        btn.setAttribute("aria-pressed",String(btn.dataset[key]===draft[key]));
      });
      get("tone-name").textContent=presets[draft.color]||"自定义";
      if(document.activeElement!==slider)slider.value=hue(draft.color);
      if(document.activeElement!==hex)hex.value=draft.color;
      hex.removeAttribute("aria-invalid");
      get("prefs-save").disabled=busy;
      note.textContent="实时预览，点「保存」后记住本机设置。";
    }
    const accent=window.StudioPhone?.systemAccent?.();
    if(/^#[0-9a-f]{6}$/i.test(accent)){
      const systemTone=document.createElement("button");
      systemTone.id="system-tone";
      systemTone.textContent="使用系统壁纸色";
      systemTone.onclick=()=>{draft.color=accent;refresh()};
      get("tone-list").after(systemTone);
    }
    for(const [code,name] of Object.entries(presets)){
      const btn=document.createElement("button");
      btn.dataset.color=code;
      btn.style.setProperty("--sample",code);
      btn.title=name;
      btn.setAttribute("aria-label",name);
      get("tone-list").append(btn);
    }
    panel.querySelectorAll("[data-mode],[data-theme],[data-color]").forEach(btn=>{
      btn.onclick=()=>{Object.assign(draft,btn.dataset);refresh()};
    });
    slider.oninput=()=>{draft.color=spectrum(+slider.value);refresh()};
    hex.oninput=()=>{
      const match=hex.value.trim().match(/^#?([0-9a-f]{6})$/i);
      if(match){draft.color="#"+match[1].toLowerCase();refresh()}
      else{
        hex.setAttribute("aria-invalid","true");
        note.textContent="请输入六位十六进制颜色，例如 #327ACD。";
        get("prefs-save").disabled=true;
      }
    };
    get("appearance-open").onclick=()=>{
      if(busy)return;
      draft={...saved};
      get("tone-more").open=!presets[draft.color];
      refresh();panel.showModal();panel.querySelector(".prefs-body").scrollTop=0;
    };
    function cancel(){
      if(!panel.open)return false;
      if(!busy){panel.close();draft={...saved};refresh()}
      return true;
    }
    window.closeAppearance=cancel;
    panel.oncancel=e=>{e.preventDefault();cancel()};
    panel.onclick=e=>{
      if(e.target!==panel)return;
      const r=panel.getBoundingClientRect();
      if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)cancel();
    };
    get("appearance-close").onclick=get("prefs-cancel").onclick=cancel;
    get("prefs-reset").onclick=()=>{draft={...defaults};refresh()};
    async function commit(){
      if(busy)return;
      busy=true;
      panel.inert=true;
      try{
        saved=await api("/api/appearance",{method:"POST",json:{...draft}});
        if(panel.open)panel.close();
      }catch(e){
        if(panel.open)note.textContent="保存失败，请确认本机目录可写后重试。";
        else{draft={...saved};apply();toast("外观设置保存失败",true)}
      }finally{busy=false;panel.inert=false}
    }
    get("prefs-save").onclick=commit;
    get("night-switch").onclick=()=>{
      if(busy)return;
      draft={...saved,mode:isDark()?"light":"dark"};
      apply();commit();
    };
    refresh();
  });
})();
