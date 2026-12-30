"use strict";
(() => {
  const el=k=>$("ai-"+k);
  let preview=null,spec=null,turn=0;
  const endpoint=el("endpoint"),secret=el("key"),model=el("model"),list=el("model-list");
  let modelRevision=0,loading=false,modelIds=[];
  const search=el("model-filter");
  function filterModels(){
    const q=search.value.trim().toLowerCase(), matched=modelIds.filter(id=>id.toLowerCase().includes(q));
    list.replaceChildren(new Option(matched.length?"请选择模型（"+matched.length+"）":"无匹配模型，可手动填写",""));
    const fragment=document.createDocumentFragment();
    for(const id of matched)fragment.append(new Option(id,id));
    list.append(fragment);
    list.value=matched.includes(model.value)?model.value:"";
    list.disabled=!matched.length;
  }
  search.oninput=filterModels;
  const modelStatus=(text,bad=false)=>{
    el("model-info").textContent=text;
    el("model-info").style.color=bad?"var(--danger)":"";
  };
  function invalidate(){
    modelRevision++;loading=false;el("fetch").disabled=false;
    modelIds=[];search.value="";list.replaceChildren();el("picker").hidden=true;
  }
  async function fetchModels(){
    if(loading)return;
    const key=secret.value.trim(),url=endpoint.value.trim();
    const current=++modelRevision;
    loading=el("fetch").disabled=true;
    modelStatus("正在读取模型列表…");
    try{
      const data=await api("/api/design",{method:"POST",json:{op:"models",endpoint:url,key}});
      if(current!==modelRevision)return;
      const ids=data.models;
      modelIds=ids;search.value="";search.hidden=ids.length<6;
      if(!model.value.trim()&&ids.length===1)model.value=ids[0];
      filterModels();
      el("picker").hidden=false;
      modelStatus("已获取 "+ids.length+" 个模型。请选择支持对话和 JSON 输出的模型。");
    }catch(e){if(current===modelRevision)modelStatus(e.message,true)}
    finally{if(current===modelRevision)loading=el("fetch").disabled=false}
  }
  const auto=()=>{
    if(!el("auto").checked)return;
    let local=false;
    try{local=["127.0.0.1","localhost","[::1]"].includes(new URL(endpoint.value.trim()).hostname)}catch{}
    if(secret.value.trim()||local)fetchModels();
  };
  endpoint.oninput=()=>{invalidate();secret.value=model.value="";modelStatus("地址已变更，请核对域名后输入密钥。")};
  endpoint.onchange=auto;
  secret.oninput=()=>{invalidate();modelStatus("离开此栏后可自动获取模型。密钥不会写入设置。")};
  secret.onchange=auto;
  el("fetch").onclick=fetchModels;
  el("auto").onchange=auto;
  list.onchange=()=>{if(list.value)model.value=list.value};
  model.oninput=()=>{list.value=model.value};

  const settings=()=>({size:["w","h","d"].map(k=>+el(k).value),version:el("version").value,style:el("style").value,face:el("face").value});
  const draw=()=>paint(el("canvas"),preview.blocks,turn);
  const message=(s,error=false)=>{el("message").textContent=s;el("message").style.color=error?"var(--danger)":"";};
  el("turn").onclick=()=>{turn=(turn+1)%4;draw();};
  async function run(action){
    const use=action==="adopt",demo=action==="example",rev=action==="revise";
    const conf=use?spec:settings();
    if(!conf.version){message("请选择已同步的 Java 版本。",true);return}
    let payload={...conf,op:use?"adopt":demo?"example":"generate"};
    if(use){
      payload.revision=revision();
      payload.design=preview.design;
    }else if(!demo){
      if(!el("brief").value.trim()||!el("model").value.trim()){el("settings").open=true;message("请填写模型 ID 和建筑描述。",true);return;}
      Object.assign(payload,{endpoint:el("endpoint").value.trim(),model:el("model").value.trim(),brief:el("brief").value,key:el("key").value});
      if(rev)payload.previous=preview.design;
      el("key").value="";modelRevision++;loading=el("fetch").disabled=false;
      el("settings").open=true;
    }
    const buttons=["generate","revise","adopt","example"];
    buttons.forEach(k=>el(k).disabled=true);
    message(use?"正在转换为投影…":demo?"正在生成本地示例…":"等待模型返回方案，请勿重复提交…");
    try{
      if(use){
        if(!await replaceDocument(()=>api("/api/design",{method:"POST",json:payload}),true)){
          message("已保留当前投影。");return;
        }
        window.useDesignVersion(spec.version);
        await makePlan();message("已载入编辑器。进服或写入存档仍需单独确认。");return;
      }
      const data=await api("/api/design",{method:"POST",json:payload});
      if(demo){
        ["w","h","d"].forEach((k,i)=>el(k).value=[17,13,15][i]);
        el("face").value="south";el("style").value="wood";
        Object.assign(conf,{size:[17,13,15],face:"south",style:"wood"});
      }
      el("placeholder").hidden=true;el("canvas").hidden=false;
      preview=data;spec=conf;turn=0;draw();
      el("count").textContent=spec.version+" · "+data.count.toLocaleString()+" 格 · "+data.design.ops.length+" 步 · 首层可达 "+data.walk+"/"+data.floor+" 格";
      el("review").textContent=(data.checks.join("。")||"首层连通、孤立方块和常用光源检查未发现异常。")+" 通行检查只计算平地，请核对楼梯和内部。";
      el("palette").textContent=data.materials.map(([n,c])=>n+" × "+c).join("　");
      el("turn").disabled=false;
      message((demo?"本地样例，没有联网。":"已完成，尚未写入世界。")+"修改描述后可返修当前方案。");
      if(innerWidth<760)el("canvas").scrollIntoView({block:"center"});
    }catch(e){message(e.message+(preview&&!use?" 已保留上次预览。":""),true);}
    finally{buttons.forEach(k=>el(k).disabled=!preview&&(k==="adopt"||k==="revise"));}
  }
  for(const k of ["example","generate","revise","adopt"])el(k).onclick=()=>run(k);
})();
