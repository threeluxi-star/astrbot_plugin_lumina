const $ = q => document.querySelector(q);
const modal = $("#modal");
const app = $("#app");
const bridge = window.AstrBotPluginView || window.AstrBotPluginPage;
const esc = v => String(v ?? "").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const fmt = ts => ts ? new Date(ts*1000).toLocaleString("zh-CN",{month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit"}) : "尚无记录";
const roomName = r => r.label || (r.kind==="group"?"群 ":"好友 ")+r.peer;
const icon = r => `<span class="avatar ${r.kind}">${r.kind==="group"?"群":"私"}</span>`;
let data,tab="settings",kind="all",search="",busy=false,dirty=false,timer;
const current=()=>data.rooms.find(r=>r.id===data.selected);
const nativeRoles=()=>data.nativeRoles||[];
const role=id=>nativeRoles().find(r=>r.id===id);
const refreshButton=`<button type="button" class="ghost sync" data-do="syncNative"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M20 10a8 8 0 1 0 0 5M20 4v6h-6"/></svg>刷新人格</button>`;
function roleLabel(r){
  if(r.neutral)return "暂停角色扮演";
  if(!r.role)return "跟随 AstrBot";
  const p=role(r.role);
  if(!p)return (r.nativeName||"原生人格")+" · 不可用";
  return "AstrBot · "+p.name;
}
function roleOptions(id){
  const group=(title,items)=>items.length?`<optgroup label="${title}">${items.map(p=>
    `<option value="${p.id}" ${p.id===id?"selected":""}>${esc(p.name)}</option>`
  ).join("")}</optgroup>`:"";
  const missing=id<0&&!role(id)?`<option selected value="${id}">原生人格暂不可用</option>`:"";
  return `<option value="0">跟随 AstrBot 当前会话</option>${missing}${group("AstrBot 原生人格",nativeRoles())}`;
}
function rolePreview(id){
  if(!id)return "使用 AstrBot 当前对话的人格。也可以在上方选择固定的人格，保存后仅对本会话生效。";
  const p=role(id);
  if(!p)return "所选原生人格暂不可用。请刷新人格或重新选择，已有关系档案会保留。";
  return p.preview||"此人格没有填写系统提示词。";
}
function nativeStatus(){
  return data.nativeError||`已读取 ${nativeRoles().length} 个 AstrBot 原生人格`;
}
function nativeList(){
  const roles=nativeRoles();
  return `<div class="spaced"><div><h3>AstrBot 原生人格 · ${roles.length}</h3>
    <small class="native-info" role="status">${esc(data.nativeError||"在 AstrBot「人格设定」中编辑，导入或添加 QQ 会话后即可一键绑定。")}</small></div>${refreshButton}</div>
    <div class="persona-grid">${roles.map(p=>`<details class="persona-card">
      <summary><span class="persona-name">${esc(p.name)}</span><span class="pill">A${-p.id} · ${data.rooms.filter(r=>r.role===p.id).length} 会话</span></summary>
      <p>${esc(p.preview||"暂无人格描述")}</p>
    </details>`).join("")||'<div class="empty-inline">可以先在 AstrBot 左侧「人格设定」创建人格，再点右上角「刷新人格」。</div>'}</div>`;
}
const PAGE_GUIDES={
  settings:["概览与快速开始","先在下方选一个「一键预设」或绑定人格，点底部「保存设置」即可生效；也可以点下方功能卡片直接跳到对应页面细调。"],
  growth:["成长分支","想让同一个角色在不同群长出不同性格？点「＋ 新建分支」后，本会话的人格演化不会影响其他群。"],
  models:["模型接入","默认直接用 AstrBot 当前模型，无需重复填密钥。想给某个群单独换模型、接自定义 API 或配故障备用时在这里改。"],
  members:["成员关系与好友申请","查看好感度和专属称呼，在这里审核来访申请、核对交友提议。"],
  group:["群聊互动","控制机器人什么时候主动插话、冷场暖场、跟风复读、回戳和调侃撤回。默认全关，按需打开即可。"],
  listen:["旁听缓冲","开启后机器人会默默记住本群最近几十条聊天，被 @ 时能听懂上下文，不再问「你们刚才在聊什么」。"],
  culture:["群聊梗文化","开启后自动学会本群独有的梗和黑话（只在本群生效，不会串群），也可以手动录入词条。"],
  network:["群成员关系网","查看群友互动与角色归纳，点选成员或连线查看依据。"],
  outreach:["主动私聊","让角色在安静一段时间后或每天固定时间主动找这位好友搭话。建议先点「预览一句」看效果再开启。"],
  delivery:["发送策略","决定回复要不要分段像真人一样一条条发、要不要配本地收藏表情、以及是否允许真实 @ 群友。"],
  review:["聊天回看","允许你回复合并转发卡片并 @ 机器人让它读懂里面的聊天记录和图片，或用指令回看最近几十条消息。"],
  media:["图片与表情","开启自主生图让角色画画；开启识图后机器人能看懂群友发的图与动图、自动收藏二次元表情包并预览网页链接。"],
  story:["剧情存档","像游戏存档一样随时保存、回退、重生成或分支续聊。默认关闭，适合想玩跑团或长线剧情的会话。"],
  memory:["长期记忆","让角色记住群友的偏好、共同经历和印象，支持无限档案与按活跃发言人智能召回。"],
  reflection:["反思审核","让角色定期复盘聊天提出性格微调建议，所有改动都必须经你亲自同意后才会生效。"],
  log:["运行日志","实时查看最近调用了哪个模型、耗时多少以及触发了哪些事件，用来排查「为什么没回复」最方便。"],
};
function presetPatch(key,isGroup){
  if(key==="classic47"){
    const common={...presetPatch("classic46",isGroup),vision_reply:"role",personal:true,
      proposal_gap:60,history_limit:30,history_chars:10500,forward_picture_limit:3,forward_sticker_limit:3,shared_limit:true,
      journal_limit:0,protect_quotes:true,segment_limit:32,chunk_chars:3500};
    if(!isGroup)return common;
    return {...common,cold_start:true,group_archive:true,recover_limit:20,
      recover_talk:true,mention:true,mention_limit:5,friend_pacing:"conversation"};
  }
  if(key==="classic46"){
    const talk={neutral:false,affinity:true,score_auto:true,dynamic_reply:true,vision:true,picture_limit:2,sticker_limit:2,normal_images:true,gif_grid:true,vision_cache:true,stickers:true,link_preview:true,link_fetch_web:true,history:true,history_intent:true,forwards:true,forward_limit:1000,chars:360,forward_vision:true,memory:true,memory_tags:true,memory_every:20,memory_boundary:true,reflect:true,reflect_mode:"turns",reflect_turns:40,proposal_tags:true,journal:true,auto_compact:true,compact_percent:80};
    return isGroup?{...talk,group_main:true,listen:true,buffer_size:40,read_images:true,trigger_at:true,trigger_reply:true,extra_prefix:".",recover:true,join:false,idle:false,threshold:4,threshold_max:8,debounce:4,skip_seconds:20,judge_window:12,hot_minutes:3,cooldown:60,idle_minutes:30,idle_max:120,idle_silence:15,active_start:9,active_end:23,idle_times:2,echo:true,echo_sticker:true,echo_people:3,echo_chance:40,echo_max:30,echo_cool:120,poke:true,poke_chance:45,poke_reply:85,recall:true,recall_media:true,recall_model:true,recall_chance:25,recall_cool:180,quote:true,quote_gap:2,segment:true,split_mode:"regex",split_length:1000,pace:"random",delay_min_ms:400,delay_max_ms:1500,at_card:true}:{...talk,private_mode:"prefix",private_prefix:".",segment:false};
  }
  if(key==="my_config")return isGroup
    ?{neutral:false,affinity:true,score_auto:true,listen:true,buffer_size:40,read_images:true,trigger_at:true,trigger_reply:true,recover:true,recover_talk:true,join:true,threshold:10,threshold_max:20,debounce:5,judge_window:12,hot_minutes:20,cooldown:10,skip_seconds:5,judge_mode:"main",idle:true,idle_minutes:35,idle_max:180,idle_silence:15,active_start:9,active_end:23,idle_times:2,quiet_start:23,quiet_end:9,echo:true,echo_sticker:true,echo_people:4,echo_chance:100,echo_max:100,echo_cool:60,poke:true,poke_chance:100,poke_reply:3,poke_cool:0,recall:true,recall_media:true,recall_model:true,recall_chance:5,recall_cool:180,quote:true,quote_gap:3,mention:true,segment:true,dynamic_reply:true,split_mode:"regex",split_length:1000,pace:"chars",per_char_ms:270,delay_min_ms:400,delay_max_ms:1500,vision:true,picture_limit:3,sticker_limit:6,normal_images:true,gif_grid:true,vision_cache:true,sticker_policy:"read",stickers:true,sticker_chance:100,sticker_cool:0,learn:true,auto_favorite:true,collect_filter:"acg",collect_rule:"",link_preview:true,link_fetch_web:true,history:true,forwards:true,at_card:true,memory:true,auto_memory:true,memory_tags:true,memory_every:20,memory_boundary:true,memory_shared:true,memory_prompt_limit:8000,memory_recall_messages:0,reflect:true,reflect_mode:"turns",reflect_turns:40,proposal_tags:true,proposal_gap:1,notify_admin:true,auto_compact:true,compact_percent:80}
    :{neutral:false,affinity:true,score_auto:true,private_mode:"all",segment:false,dynamic_reply:true,vision:true,picture_limit:3,sticker_limit:6,normal_images:true,gif_grid:true,vision_cache:true,sticker_policy:"read",stickers:true,sticker_chance:100,sticker_cool:0,learn:true,auto_favorite:true,collect_filter:"acg",collect_rule:"",link_preview:true,link_fetch_web:true,history:true,forwards:true,memory:true,auto_memory:true,memory_tags:true,memory_every:20,memory_boundary:true,memory_shared:true,memory_prompt_limit:8000,memory_recall_messages:0,reflect:true,reflect_mode:"turns",reflect_turns:40,proposal_tags:true,proposal_gap:1,notify_admin:true,journal:true,auto_compact:true,compact_percent:80};
  if(key==="group_active")return {neutral:false,affinity:true,listen:true,join:true,echo:true,poke:true,recall:true,recall_media:true,quote:true,stickers:true,vision:true,learn:true,link_preview:true,memory:true,memory_tags:true};
  if(key==="companion")return isGroup
    ?{neutral:false,affinity:true,listen:true,join:false,idle:false,stickers:true,vision:true,link_preview:true,memory:true,memory_tags:true,journal:true}
    :{neutral:false,affinity:true,private_mode:"all",stickers:true,vision:true,link_preview:true,memory:true,memory_tags:true,journal:true};
  if(key==="private_light")return {neutral:false,affinity:true,private_mode:"wake",vision:true,link_preview:true,memory:true,memory_tags:true};
  if(key==="utility")return isGroup
    ?{neutral:true,join:false,idle:false,echo:false,poke:false,recall:false,recall_media:false,history:true,forwards:true,at_card:true,vision:true,link_preview:true}
    :{neutral:true,history:true,forwards:true,vision:true,link_preview:true};
  return null;
}
function showGuide(){
  dialog("Lumina 新手快速指南",`<div class="guide-steps">
    <div class="guide-step"><span>1</span><div><b>先添加要管理的 QQ 群或好友</b><p>不用先去 QQ 里发指令。点「从 QQ 导入群聊 / 好友」直接勾选，或者点「＋ 手动添加」填群号/QQ 号即可。</p></div></div>
    <div class="guide-step"><span>2</span><div><b>选一个「一键预设」再挑个人格</b><p>进入会话后的「会话设置」页最上方有 4 套常用方案，优先体验「⭐ 作者的配置」或「🌙 安静陪伴」，点一下就能配好常用开关，不用一个个翻页。</p></div></div>
    <div class="guide-step"><span>3</span><div><b>按需去对应功能页微调</b><p>上方导航已分成「基础 / 人格与记忆 / 社交与互动 / 媒体与诊断」四组，每一页顶部都有一句话说明这页是干嘛的。</p></div></div>
    <div class="guide-step"><span>4</span><div><b>不放心？先点右上角「测试台」试玩</b><p>离线测试台完全不连真实 QQ、不花模型额度，可以放心测试 @ 回复、撤回、表情包、合并转发和分段发送。</p></div></div>
  </div>
  <div class="note">小提示：任何设置页修改完后，记得点底部的「保存设置」才会生效。</div>
  <div class="act"><button type="button" class="ghost" id="guideToLab">打开测试台</button><button type="button" class="primary" data-do="close">我知道了</button></div>`);
  $("#guideToLab").onclick=()=>showLab();
}
function adapterSummary(){
  const list=data?.adapters||[];
  const live=list.filter(a=>a.online);
  if(live.length)return {online:true,text:`已连接 QQ · ${live.map(a=>(a.nickname?a.nickname+" ":"")+a.bot).join(" / ")}`,first:live[0]};
  if(list.length)return {online:false,text:`检测到 ${list.length} 个 QQ 适配器（尚未登录或等待连接）`,first:list[0]};
  return {online:false,text:"未检测到在线 QQ 适配器（可先手动添加群号/好友号，或使用测试台体验）",first:null};
}
function openManualSessionDialog(){
  const list=data?.adapters||[];
  const sample=data?.rooms?.[0];
  const defaultPlatform=list.find(a=>a.online)?.id||list[0]?.id||sample?.platform||"aiocqhttp";
  const defaultBot=list.find(a=>a.online)?.bot||sample?.bot||"";
  dialog("手动添加 QQ 群聊或好友",`<form>
    <p class="note">无需先在 QQ 里发消息，填写群号或好友 QQ 号即可立刻进入面板绑定人格与配置功能。</p>
    <div class="social-grid">
      <label class="social-field"><span>会话类型</span><select name="kind"><option value="group">QQ 群聊</option><option value="private">QQ 好友私聊</option></select></label>
      <label class="social-field"><span>平台实例 ID</span><input name="platform" required maxlength="64" value="${esc(defaultPlatform)}" placeholder="如 aiocqhttp"></label>
      <label class="social-field"><span>机器人 QQ 号</span><input name="bot" required pattern="[1-9][0-9]{0,18}" inputmode="numeric" value="${esc(defaultBot)}" placeholder="你的机器人 QQ 号"></label>
      <label class="social-field"><span id="manualPeerLabel">目标群号</span><input name="peer" required pattern="[1-9][0-9]{0,18}" inputmode="numeric" placeholder="输入纯数字号码"></label>
    </div>
    <label>显示名称（可选）<input name="label" maxlength="40" placeholder="例如 摸鱼测试群 / 好友昵称"></label>
    <div class="act"><button type="button" data-do="close">取消</button><button type="submit" class="primary">创建并进入配置</button></div>
  </form>`);
  const f=modal.querySelector("form");
  f.elements.kind.onchange=()=>{$("#manualPeerLabel").textContent=f.elements.kind.value==="group"?"目标群号":"好友 QQ 号"};
  f.onsubmit=e=>{
    e.preventDefault();
    const el=f.elements;
    save({action:"register_sessions",items:[{platform:el.platform.value.trim(),bot:el.bot.value.trim(),kind:el.kind.value,peer:el.peer.value.trim(),label:el.label.value.trim()}]});
  };
}
async function openContactImporter(){
  if(busy)return;
  busyMode(true);
  try{
    const res=await bridge.apiPost("update",{action:"discover_contacts",scope:data?.selected||""});
    const groups=res?.groups||[],friends=res?.friends||[],adapters=res?.adapters||[];
    if(!adapters.length){
      dialog("从 QQ 导入群聊与好友",`<div class="note">当前未检测到已登录的 QQ（aiocqhttp）适配器。<br>请先在 AstrBot 左侧「机器人」中启动 OneBot v11 连接，或点下方直接手动输入群号/好友 QQ 号提前配置。</div>
        <div class="act"><button type="button" data-do="close">关闭</button><button type="button" class="primary" id="switchManual">＋ 手动添加群聊/好友</button></div>`);
      $("#switchManual").onclick=()=>openManualSessionDialog();
      return;
    }
    let mode=groups.length?"group":"private",q="";
    const selected=new Map();
    const keyOf=x=>`${x.platform}|${x.bot}|${x.kind}|${x.peer}`;
    dialog("从 QQ 导入群聊与好友",`<div class="import-box">
      <div class="spaced"><small>已读取 ${adapters.length} 个在线账号 · 群聊 ${groups.length} 个 · 好友 ${friends.length} 位</small><button type="button" class="ghost" id="switchManual">手动输入</button></div>
      <div class="tabs import-tabs"><button type="button" data-imode="group" class="${mode==="group"?"selected":""}">群聊 (${groups.length})</button><button type="button" data-imode="private" class="${mode==="private"?"selected":""}">好友 (${friends.length})</button></div>
      <input type="search" id="importSearch" placeholder="按名称或号码筛选…">
      <div class="list import-list" id="importList"></div>
      <div class="spaced section"><small id="importCount">已选择 0 项</small><div class="act"><button type="button" id="pickAllNew">勾选当前页未导入</button><button type="button" data-do="close">取消</button><button type="button" class="primary" id="doImport" disabled>导入已勾选</button></div></div>
    </div>`);
    modal.classList.add("wide");
    const renderList=()=>{
      const rows=(mode==="group"?groups:friends).filter(x=>!q||[x.label,x.peer,x.bot].join(" ").toLowerCase().includes(q));
      $("#importList").innerHTML=rows.map(x=>{
        const k=keyOf(x),checked=selected.has(k);
        return `<label class="row import-row"><span class="flex"><input type="checkbox" data-ikey="${esc(k)}" ${checked?"checked":""} ${x.exists?"disabled":""}>
          <span><b>${esc(x.label||(x.kind==="group"?"群 ":"好友 ")+x.peer)}</b><small>${esc(x.peer)}${x.memberCount?" · "+x.memberCount+" 人":""}${!x.allowed?" · 未在全局白名单":""}</small></span></span>
          <span class="pill">${x.exists?"已添加":x.kind==="group"?"群聊":"好友"}</span></label>`;
      }).join("")||'<div class="empty-inline">没有匹配的联系人</div>';
      $("#importCount").textContent=`已选择 ${selected.size} 项`;
      $("#doImport").disabled=selected.size===0;
    };
    const lookup=new Map([...groups,...friends].map(x=>[keyOf(x),x]));
    $("#importList").onchange=e=>{
      const k=e.target.dataset.ikey;
      if(!k)return;
      if(e.target.checked)selected.set(k,lookup.get(k));
      else selected.delete(k);
      $("#importCount").textContent=`已选择 ${selected.size} 项`;
      $("#doImport").disabled=selected.size===0;
    };
    modal.querySelectorAll("[data-imode]").forEach(btn=>btn.onclick=()=>{
      mode=btn.dataset.imode;
      modal.querySelectorAll("[data-imode]").forEach(n=>n.classList.toggle("selected",n===btn));
      renderList();
    });
    $("#importSearch").oninput=e=>{q=e.target.value.trim().toLowerCase();renderList()};
    $("#pickAllNew").onclick=()=>{
      for(const x of (mode==="group"?groups:friends)){
        if(!x.exists&&x.allowed&&selected.size<50)selected.set(keyOf(x),x);
      }
      renderList();
    };
    $("#switchManual").onclick=()=>openManualSessionDialog();
    $("#doImport").onclick=()=>{
      if(!selected.size)return;
      save({action:"register_sessions",items:[...selected.values()]});
    };
    renderList();
  }catch(e){
    notice(e.message||"未能读取 QQ 联系人列表");
  }finally{busyMode(false)}
}
const notice=t=>{
  clearTimeout(timer);
  $("#announce").textContent=t;
  timer=setTimeout(()=>$("#announce").textContent="",4000);
};
function busyMode(v){
  busy=v;
  app.setAttribute("aria-busy",String(v));
  document.querySelectorAll("header button,dialog button").forEach(el=>el.disabled=v);
}
function confirmChange(text){
  const ask=$("#ask");
  $("#question").textContent=text;
  ask.returnValue="no";
  return new Promise(resolve=>{
    ask.oncancel=()=>resolve(false);
    ask.querySelector("form").onsubmit=e=>{
      e.preventDefault();
      ask.close();
      resolve(e.submitter?.value==="yes");
    };
    ask.showModal();
  });
}
function leave(){return !dirty || confirmChange("切换前将放弃未保存的设置，继续吗？")}
function dialog(title,html){
  modal.classList.remove("wide");
  modal.innerHTML=`<div class="spaced"><h2 id="dlgTitle">${esc(title)}</h2><button data-do="close" aria-label="关闭">×</button></div>${html}<div class="error" role="alert"></div>`;
  modal.setAttribute("aria-labelledby","dlgTitle");
  if(!modal.open)modal.showModal();
}
async function refresh(sid=data?.selected||""){
  if(busy||!(await leave()))return;
  busyMode(true);
  try{
    if(!bridge)throw Error("请从 AstrBot 插件页面打开此视图。");
    await bridge.ready();
    const result=await bridge.apiGet("state",sid?{scope:sid}:{});
    if(!Array.isArray(result?.rooms))throw Error("未能读取会话，请确认插件已加载。");
    if(data?.selected!==result.selected)labData.online=[];
    data=result;
    render();
  }catch(e){
    if(data)notice(e.message);
    else app.innerHTML=`<div class="loading">${esc(e.message)}<br>请确认 AstrBot WebUI 已登录，再点击刷新。</div>`;
  }finally{busyMode(false)}
}
async function refreshNative(){
  if(busy||!data)return;
  busyMode(true);
  try{
    const next=await bridge.apiGet("state",{part:"personas"});
    if(next?.nativeError||!Array.isArray(next?.nativeRoles))throw Error(next?.nativeError||"无法读取人格列表，请稍后重试。");
    data.nativeRoles=next.nativeRoles;
    data.nativeError="";
    const picker=$("#options [name=role]");
    if(picker){
      const selected=Number(picker.value);
      picker.innerHTML=roleOptions(selected);
      $("#preview").textContent=rolePreview(selected);
      $("#nativeStatus").textContent=nativeStatus();
    }
    if(current())$("#boundRole").textContent=roleLabel(current());
    else render();
    if(modal.open){
      library();
      modal.querySelector(".native-info").textContent=nativeStatus();
    }else notice(nativeStatus());
  }catch(e){
    if(modal.open)modal.querySelector(".error").textContent=e.message;
    else notice(e.message);
  }finally{busyMode(false)}
}
async function save(body){
  if(busy)return;
  busyMode(true);
  try{
    const result=await bridge.apiPost("update",{scope:data.selected,...body});
    if(!result?.rooms)throw Error("保存失败，请刷新后重试。");
    data=result; modal.close();render();
    if(body.action==="preview")dialog("反思试运行",`<p class="note report">${esc(result.message)}</p><small>本次只预览，不创建申请、不发私信、不修改人格。</small>`);
    else notice(result.message||"更改已保存");
  }catch(e){
    const msg=e.message||"操作失败";
    if(modal.open)modal.querySelector(".error").textContent=msg;
    else notice(msg);
  }finally{busyMode(false)}
}
function listRooms(){
  const rows=data.rooms.filter(r=>(kind==="all"||r.kind===kind)&&[r.label,r.peer,r.platform,r.bot].join(" ").toLowerCase().includes(search.toLowerCase()));
  $("#rooms").innerHTML=rows.map(r=>`<button class="room ${r.id===data.selected?"selected":""}" data-room="${r.id}">
    ${icon(r)}<span><b class="truncate">${esc(roomName(r))}</b><small class="truncate">${esc(roleLabel(r))} · ${esc(r.peer)}</small></span>
  </button>`).join("")||'<small class="empty-inline">没有匹配的会话</small>';
}
function render(){
  dirty=false;
  clearTimeout(pollTimer);
  const r=current();
  const status=adapterSummary();
  if(!r){
    const hasPersonas=nativeRoles().length>0;
    app.innerHTML=`<div class="panel welcome-shell">
      <div class="welcome-hero">
        <div class="spaced">
          <div class="status-chip ${status.online?"online":"offline"}"><i class="dot"></i>${esc(status.text)}</div>
          <button type="button" class="ghost" data-do="showGuide">查看 1 分钟上手指南</button>
        </div>
        <div class="welcome-head">
          <div class="avatar welcome-icon">✧</div>
          <div>
            <h2>三步开始使用 Lumina 灵光</h2>
            <p>不需要先去 QQ 里发消息！跟着下面 3 步走，1 分钟就能把群聊或好友配好。</p>
          </div>
        </div>
        <div class="checklist">
          <div class="check-row ${status.online?"done":""}">
            <div class="check-badge">${status.online?"✓":"1"}</div>
            <div class="check-body">
              <b>${status.online?"QQ 协议端已连上，可以直接读取群和好友":"第 1 步 · 连接你的 QQ（可选，也可以跳过先手动配）"}</b>
              <small>${status.online?esc(status.text):"如果还没在 AstrBot 接 QQ，请先去左侧「机器人」新增并启动 OneBot v11 (aiocqhttp)；或者直接点下面「手动添加」提前把群号/QQ 号配好。"}</small>
            </div>
            ${status.online?'<span class="pill ok">已完成</span>':'<button type="button" class="ghost" data-do="refreshAll">重新检测</button>'}
          </div>
          <div class="check-row active">
            <div class="check-badge">2</div>
            <div class="check-body">
              <b>第 2 步 · 添加你的第一个群聊或好友 <span class="pill">当前需要这一步</span></b>
              <small>导入或手动填一个群号/好友 QQ 号后，就会立刻展开全部配置页面和「一键场景预设」。</small>
              <div class="welcome-actions">
                <button type="button" class="primary" data-do="importContacts">从 QQ 一键导入群聊 / 好友</button>
                <button type="button" data-do="addSession">＋ 手动填群号 / QQ 号</button>
                <button type="button" class="ghost" data-do="openLab">先去测试台体验（不连 QQ）</button>
              </div>
            </div>
          </div>
          <div class="check-row ${hasPersonas?"ready":""}">
            <div class="check-badge">3</div>
            <div class="check-body">
              <b>第 3 步 · 绑定人格并选择一键预设</b>
              <small>${hasPersonas?`已检测到 ${nativeRoles().length} 个 AstrBot 原生人格，添加完会话后可直接一键绑定。`:"提示：你目前还没有创建原生人格，可先去 AstrBot 左侧「人格设定」新建一个。"}</small>
            </div>
            <span class="pill">${hasPersonas?"已就绪":"待添加会话"}</span>
          </div>
        </div>
      </div>
      <div class="empty-library">${nativeList()}</div>
    </div>`;
    return;
  }
  if(r.kind!=="group"&&["group","listen","culture","network"].includes(tab)||r.kind==="group"&&tab==="outreach")tab="settings";
  const pendingInbound=data.inbound?.pending||0;
  const groups=[
    ["基础",[["settings","会话设置"],["models","模型接入"],["delivery","发送策略"]]],
    ["人格与记忆",[["growth","成长分支"],["memory","长期记忆"],["story","剧情存档"],["reflection","反思审核"]]],
    ["社交与互动",r.kind==="group"
      ?[["group","群聊互动"],["listen","旁听缓冲"],["members",pendingInbound?"成员关系 · "+pendingInbound:"成员关系"],["culture","群聊梗文化"],["network","群关系网"],["friendlog","交友诊断"]]
      :[["members",pendingInbound?"成员关系 · "+pendingInbound:"成员关系"],["outreach","主动私聊"],["friendlog","交友诊断"]]],
    ["媒体与诊断",[["media","图片与表情"],["review","聊天回看"],["log","运行日志"]]],
  ];
  app.innerHTML=`<div class="layout"><aside>
    <div class="spaced aside-head"><h3>会话 <span class="pill">${data.rooms.length}</span></h3>
      <div class="aside-tools"><button type="button" class="ghost" data-do="importContacts" title="从 QQ 导入群聊/好友">导入</button><button type="button" class="ghost" data-do="addSession" title="手动添加群聊/好友">＋</button></div>
    </div>
    <button type="button" id="roomSwitch" aria-expanded="false">切换会话 · ${esc(roomName(r))}<span>⌄</span></button>
    <div class="picker-body"><div class="status-mini ${status.online?"online":"offline"}" title="${esc(status.text)}"><i class="dot"></i><span class="truncate">${esc(status.text)}</span></div>
    <input type="search" id="search" placeholder="搜索名称、账号或群号" aria-label="搜索会话" value="${esc(search)}">
    <div class="tabs">${[["all","全部"],["group","群聊"],["private","私聊"]].map(([k,v])=>`<button data-kind="${k}" class="${kind===k?"selected":""}">${v}</button>`).join("")}</div>
    <div id="rooms"></div></div></aside><main class="panel">
    <div class="title"><div class="name">${icon(r)}<div><h2>${esc(roomName(r))}</h2>
      <small>${esc(r.platform)} · 机器人 ${esc(r.bot)} · ${esc(r.peer)}</small></div></div>
      <span class="pill" id="boundRole">${esc(roleLabel(r))}</span>
    </div>
    ${!r.allowed?'<div class="warn">当前会话未在全局允许范围内，这里的设置不会绕过限制。</div>':""}
    ${r.legacyBinding?'<div class="warn">此会话曾使用旧版自建人设，现已跟随 AstrBot。请从下方选择原生人格并保存。</div>':""}
    <nav class="grouped-nav ${r.kind==="group"?"for-group":""}">${groups.map(([gName,items])=>`<div class="nav-group"><span class="nav-label">${gName}</span><div class="nav-pills">${items.map(([k,v])=>`<button class="${tab===k?"selected":""}" data-tab="${k}">${v}</button>`).join("")}</div></div>`).join("")}</nav>
    ${tab!=="network"&&PAGE_GUIDES[tab]?`<div class="page-guide"><b>${esc(PAGE_GUIDES[tab][0])}</b><span>${esc(PAGE_GUIDES[tab][1])}</span></div>`:""}
    <div id="content"></div></main></div>`;
  listRooms();
  $("#roomSwitch").onclick=e=>{
    const a=e.currentTarget;
    a.setAttribute("aria-expanded",String(a.getAttribute("aria-expanded")!=="true"));
  };
  $("#search").oninput=e=>{search=e.target.value; listRooms()};
  if(["growth","culture","outreach","network"].includes(tab)){renderSocial();return}
  const s=data.settings;
  const choice=(key,options)=>options.map(([id,name])=>`<option value="${esc(id)}" ${s[key]===id?"selected":""}>${esc(name)}</option>`).join("");
  const toggle=(k,name,hint)=>`<label class="row"><span><b>${name}</b><small>${hint}</small></span><input type="checkbox" role="switch" name="${k}" ${s[k]?"checked":""}></label>`;
  const number=(k,name,min,max,unit,hint="")=>`<label class="row"><span><b>${name}</b><small>${hint||min+"～"+max}</small></span><span class="flex"><input type="number" step="1" name="${k}" min="${min}" max="${max}" value="${s[k]}" required>${unit}</span></label>`;
  const m=data.members, rt=data.runtime;
  let body="";
  if(tab==="settings"){
    const groupAutoOn=[s.join,s.idle,s.echo,s.poke,s.recall,s.recall_media,s.quote].filter(Boolean).length;
    const cards=[
      ["models","对话模型",s.model_route==="host"?"跟随 AstrBot":s.model_route==="native"?(s.provider_id||"指定提供商"):s.model_route==="direct"?"自定义直连":s.model_route==="gpt"?(data.bridge?.mode==="codex_cli"?"Codex CLI":"GPT 通道"):"反重力 CLI",true,"切换本会话使用的模型或备用路线"],
      r.kind==="group"
        ?["group","群聊互动",groupAutoOn?`已开 ${groupAutoOn} 项`:"未开启",groupAutoOn>0,"主动插话、复读、戳一戳、撤回调侃"]
        :["outreach","主动私聊",data.outreach?.settings?.enabled?"已开启":"未开启",Boolean(data.outreach?.settings?.enabled),"安静一段时间或定时主动找好友聊天"],
      ["memory","长期记忆",s.memory?(s.journal?"记忆+存档":"已开启"):"未开启",Boolean(s.memory||s.journal),"记住群友印象、共同经历与剧情分支"],
      ["media","生图与表情",s.draw_enabled||s.vision||s.stickers||s.link_preview?"已开启":"未开启",Boolean(s.draw_enabled||s.vision||s.stickers||s.link_preview),"自主画图、看图识表情、自动收图、链接预览"],
      ["review","聊天回看",s.history||s.forwards?"已开启":"未开启",Boolean(s.history||s.forwards),"回复合并转发卡片或回看近期群聊"],
      ["members","成员与好友",pendingInbound?`${pendingInbound} 条待审`:`${m.length} 位成员`,pendingInbound>0||m.length>0,"好感度、专属称呼与收到好友申请审核"],
    ];
    if(r.kind==="group"&&data.network){
      const net=data.network, pending=net.pairs.filter(x=>x.status==="candidate").length;
      cards.push(["network","群关系网",pending?pending+" 对待确认":net.settings.enabled?net.pairs.length+" 组":"未开启",net.settings.enabled,"查看连线和关系依据"]);
    }
    const mainPresets=r.kind==="group"
      ?[["my_config","⭐ 作者的配置（全功能推荐）","由 Lumina 管理文字对话，跳过宿主工具。听懂上下文、自然插话暖场、跟风复读、戳一戳/撤回调侃、分段打字可打断、只收二次元表情、看图读链接、长期记忆与反思"],["group_active","🎉 活跃群友","适合热闹水群：开启旁听、主动插话、复读/戳一戳/撤回、表情、识图、链接预览与长期记忆"],["companion","🌙 安静陪伴","平时安静不打扰，只在被 @ 时回复，同时保留长期记忆、剧情存档、识图、表情与链接预览"],["utility","🧰 纯工具助手","不做角色扮演也不主动说话，只保留聊天回看、读合并转发、看图与链接预览"]]
      :[["my_config","⭐ 作者的配置（全功能推荐）","直接套用作者自用的全套私聊体验：自然对话与中途改口、看图读链接、只收二次元表情、剧情存档自动整理、长期记忆与跨群共享、定期反思"],["companion","🌙 温柔陪伴","直接私聊互动，开启长期记忆、剧情存档、识图、表情与链接预览"],["private_light","💬 日常轻聊","保持 AstrBot 原有唤醒方式，补上长期记忆、识图与链接预览"],["utility","🧰 纯工具助手","不做角色扮演，只保留聊天回看、识图与链接预览"]];
    const classicPresets=[
      ["classic47","经典兼容模式",r.kind==="group"?"自动互动接续主会话，开启首次衔接、群文字存档、关系回看、动态改口和个性偏好。交友需另行授权。":"点号前缀、原生人格、图文续聊、按需回看、个性偏好、长期记忆和反思。"],
      ["classic46","经典角色模式",r.kind==="group"?"统一群聊上下文，40 条旁听缓冲，动态改口、按需回看、记忆与反思。默认不主动插话或暖场。":"使用点号前缀，开启图文续聊、按需回看、动态改口、记忆与反思。"],
    ];
    body=`<details class="preset-box" open><summary>快速配置 <span>4 套常用方案，点一下即可套用</span></summary>
      <div class="preset-grid four">${mainPresets.map(([k,title,desc])=>`<button type="button" class="preset-card ${k==="my_config"?"featured":""}" data-preset="${k}"><b>${title}</b><small>${desc}</small></button>`).join("")}</div>
      <details class="fold"><summary>更多经典预设（老版本兼容）</summary><div class="preset-grid four">${classicPresets.map(([k,title,desc])=>`<button type="button" class="preset-card" data-preset="${k}"><b>${title}</b><small>${desc}</small></button>`).join("")}</div></details>
    </details>
    <div class="hero"><div class="spaced"><h3>当前会话人格</h3>${refreshButton}</div>
      <small id="nativeStatus" role="status">${esc(nativeStatus())}</small>
      <div class="flex"><select name="role" aria-label="选择 AstrBot 人格">${roleOptions(r.role)}</select></div>
      <p id="preview">${esc(rolePreview(r.role))}</p>
      ${data.growth?.active?`<div class="links"><button type="button" class="ghost" data-tab="growth">当前使用成长分支 · ${esc(data.growth.branches.find(b=>b.id===data.growth.active)?.name)}</button></div>`:""}
    </div>
    <div class="section spaced"><h3>功能状态总览</h3><small>点任意卡片直达对应设置页</small></div>
    <div class="overview-grid">${cards.map(([t,name,stateText,on,desc])=>`<button type="button" class="overview-card ${on?"on":""}" data-tab="${t}">
      <div class="spaced"><b>${esc(name)}</b><span class="pill ${on?"ok":""}">${esc(stateText)}</span></div>
      <small>${esc(desc)}</small>
    </button>`).join("")}</div>
    <div class="stats"><div><small>关系成员</small><strong>${m.length}</strong></div>
    <div><small>累计交流</small><strong>${m.reduce((v,x)=>v+x.turns,0)}</strong></div>
    <div><small>转发上限</small><strong>${s.forward_limit} 条</strong></div></div>
    ${toggle("neutral","暂停角色扮演","暂停人格与专属记忆，不删除原生人格或历史档案。")}
    ${toggle("clear_context_on_role_switch","切换人格时清空上下文","默认关闭（保留当前对话上下文）；开启后，通过面板或指令切换人格时会自动清空当前上下文与旁听缓冲。")}
    ${toggle("affinity","启用好感度","按成员记录交流和好感变化，在日常回复中使用专属称呼。")}
    ${toggle("score_auto","自动计分","关闭后继续使用已设置的好感和专属称呼。")}
    <div class="note">在 AstrBot「人格设定」中创建或编辑人格，回到这里点击「刷新人格」。默认保留原有好感、称呼和上下文；开启「切换人格时清空上下文」后，切换人格会同时开始新对话。</div>
    <div class="spaced"><b>当前互动</b><button type="button" class="ghost" data-tab="members">管理关系 →</button></div>
    <p class="muted">${r.kind==="group"?esc(rt.status)+" · 待判断 "+rt.pending+" 条"+(rt.hot?" · 热聊中":""):data.outreach?.settings?.enabled?"已启用主动私聊":"主动私聊已关闭"}</p>
    <details class="fold"><summary>本地会话管理</summary><p>移除本插件在当前会话保存的设置、剧情、成员、记忆和表情。再次收到消息时会按默认设置建立新会话。</p>
    ${op("remove_session","删除本地会话",data.deletionToken?"":"disabled","danger")}</details>`;
  }else if(tab==="friendlog"){
    renderFriendLog();
    return;
  }else if(tab==="members"){
    const ib=data.inbound||{items:[],pending:0,online:false};
    const fr=data.friends||{rev:0,settings:{enabled:false},online:false,items:[]};
    const ibState={pending:"待处理",uncertain:"待核对 · 不重试",approved:"已通过",rejected:"已拒绝",dismissed:"已忽略",expired:"已过期"};
    const frState={expired:"已过期",pending:"待审批",sent:"已发送",friend:"已是好友",refused:"对方拒绝",blocked:"触发风控已停",uncertain:"未确认(不重试)",failed:"未成功",cancelled:"已取消"};
    $("#content").innerHTML=`<div class="section"><div class="spaced"><h3>成员关系 · ${m.length}</h3>
      <button data-do="addMember" class="ghost">＋ 添加成员</button></div>
      <small>初始 25 分，两分钟内最多计分一次，每天最多加 10 分、减 6 分。称呼只在启用好感度时生效。</small>
      <div class="list people">${m.map(x=>`<div class="row">
        <div class="member"><b>${esc(x.alias||x.name||x.uid)}</b><small>${esc(x.uid)} · 交流 ${x.turns} 次</small></div>
        <div class="score">${x.score} · ${x.level}<div class="meter"><i style="width:${x.score}%"></i></div></div>
        <button class="ghost" data-member="${esc(x.uid)}">调整</button></div>`).join("")||'<div class="empty">还没有互动记录。直接与角色聊几句，或手动添加成员。</div>'}</div>
      <div class="spaced section"><h3>收到的好友申请 · ${ib.pending} 待处理</h3>
      <div class="links">${ib.items.some(x=>!["pending","uncertain"].includes(x.status))?op("inbound_clear","清理已处理"):""}</div></div>
      <small>这里列出当前机器人账号的来访申请。角色只提供看法，通过和拒绝由你确认。结果待核对时请在 QQ 查看，面板不会再次提交。</small>
      <div class="list">${ib.items.map(x=>`<article class="log-line">
        <div class="spaced"><b>${esc(x.nickname||x.userId)} <small>${esc(x.userId)}</small></b><span class="pill">${ibState[x.status]||esc(x.status)}</span></div>
        ${x.comment?`<p>验证语：${esc(x.comment)}</p>`:""}
        ${x.knownGroups?.length?`<small>同群线索：${x.knownGroups.map(g=>esc(g.groupName+(g.alias||g.memberName?"（"+(g.alias||g.memberName)+"）":"")+(g.relationship?"·"+g.relationship:""))).join("、")}</small>`:'<small>未在已授权群聊中匹配到记录</small>'}
        ${x.roleOpinion?`<p class="assistant-line">角色看法：${esc(x.roleOpinion)}</p>`:""}
        ${x.detail?`<small>${esc(x.detail)}</small>`:""}
        <small>${fmt(x.ts)}</small>
        ${x.status==="pending"?`<div class="links">${op("inbound_approve","通过申请",`data-req="${esc(x.id)}" data-remark="${esc(x.suggestedRemark||"")}"`,"primary")}${op("inbound_reject","拒绝",`data-req="${esc(x.id)}"`,"danger")}${op("inbound_dismiss","忽略",`data-req="${esc(x.id)}"`)}</div>`:""}
      </article>`).join("")||'<div class="empty">暂未收到新的好友申请。</div>'}</div>
      <details class="fold" ${fr.settings?.enabled||fr.items.some(x=>x.status==="pending")?"open":""}><summary>主动交友（进阶 · 需协议端支持 send_packet） · ${fr.settings?.enabled?"已开启":"已关闭"}</summary>
      <div class="spaced section"><h3>主动交友 · ${fr.pending??fr.items.filter(x=>x.status==="pending").length} 待审核</h3><button type="button" class="ghost" data-tab="friendlog">交友诊断</button><span class="pill">${fr.settings?.enabled?"已开启":"已关闭"}</span></div>
      <small>通过协议端扩展 <code>send_packet</code> 静默探测验证方式并发送申请，不弹 QQ 窗口。需要协议端支持 <code>send_packet</code>，${r.kind==="group"?"在「群聊互动 → 拟人互动」选择是否允许角色接话与提议。":"管理员可在本私聊使用明确指令提名，普通私聊不提议第三人。"}待审有效期 24 小时。每次提交须你确认。角色只可提出建议，协议风控或结果不明时不重试。</small>
      <div class="links">${op("friends_toggle",fr.settings?.enabled?"关闭主动交友":"开启主动交友","",fr.settings?.enabled?"danger":"primary")}${op("friends_diagnose","检测 send_packet 支持")}${fr.settings?.enabled?op("friends_nominate","＋ 提名联系人"):""}</div>
      <small>全部待审核、待核对申请始终显示，另列最近 40 条已结束记录。</small><div class="list">${fr.items.map(x=>`<article class="log-line">
        <div class="spaced"><b>${esc(x.targetName||x.target)} <small>${esc(x.target)}</small></b><span class="pill">${frState[x.status]||esc(x.status)}</span></div>
        ${x.reason?`<p>${esc(x.reason)}</p>`:""}
      ${x.note?`<p>验证语：${esc(x.note)}</p>`:""}
        ${x.settingLabel?`<small>验证方式：${esc(x.settingLabel)}${x.questions?.length?" · 问题："+esc(x.questions.join(" / ")):""}</small>`:""}
        ${x.detail?`<small>${esc(x.detail)}</small>`:""}
        <small>${fmt(x.ts)}</small>
        ${x.status==="pending"?`<div class="links">${op("friends_inspect","探查验证方式",`data-req="${esc(x.id)}"`)}${x.questions?.length?op("friends_draft","让角色拟答",`data-req="${esc(x.id)}"`):""}${op("friends_approve","核对并发送",`data-req="${esc(x.id)}"`,"primary")}${op("friends_cancel","取消",`data-req="${esc(x.id)}"`,"danger")}</div>`:""}
      </article>`).join("")||'<small>尚未创建主动交友提议。</small>'}</div></details>
      <h3>好感变化</h3><div class="list">${data.changes.map(c=>{
        const x=m.find(u=>u.uid===c.uid);
        return `<div class="row"><span>${esc(x?.alias||x?.name||c.uid)} · ${esc(c.reason)}<small>${fmt(c.ts)}</small></span><b>${c.delta>0?"+":""}${c.delta}</b></div>`
      }).join("")||'<small>最近 48 次变化会显示在这里。</small>'}</div></div>`;
    return;
  }else if(tab==="group"){
    body=`<div class="spaced section"><h3>发言时机</h3><button class="danger" type="button" data-do="pause">关闭本群自动互动</button></div>
    <div class="note">${esc(rt.status)} · 每小时合计最多 ${rt.hourly} 次 · UTC${rt.timezone>=0?"+":""}${rt.timezone}<br>开启插话或冷场发言后，最近的群消息会临时保存在内存中，按需交给当前模型判断。</div>
    ${toggle("join","主动插话","积累消息并停顿后，由模型决定是否接话。")}
    ${number("threshold","插话判断间隔",2,60,"条")}
    ${number("hot_minutes","热聊期",0,60,"分钟","回复后，热聊期内每 2 条触发一次判断。0 表示关闭。")}
    ${toggle("idle","冷场发言","收到群友新消息后开始计时，可在详细设置中调整随机间隔和连续发言次数。")}
    ${number("idle_minutes","冷场时长",5,1440,"分钟")}
    ${fields("opportunity",null,true)}
    <h3 class="section">拟人互动</h3>
    ${toggle("echo","跟随复读","不同成员连续发送相同短文本时，按设置跟随。")}
    ${toggle("poke","戳一戳回戳","仅回应戳向机器人的动作，需要协议端支持 group_poke。")}
    ${toggle("recall","回应撤回","群友短时间内撤回自己发的消息时，轻松回应，不复述内容。")}
    ${toggle("quote","智能引用","中间已有其他新消息时，按设置引用原消息。流式回复除外。")}
    ${fields("social",null,true)}
    <div class="links">${op("force_join","立即判断插话")}${op("force_idle","立即尝试水群")}</div>
    <small>手动触发可能向该群发送消息。无消息测试请打开右上方「测试台」。</small>
    <h3 class="section">频率与免打扰</h3>
    ${number("cooldown","自动互动冷却",10,3600,"秒")}
    ${number("quiet_start","免打扰开始",0,23,"时","免打扰时段内不会自动发言或回戳。")}
    ${number("quiet_end","免打扰结束",0,23,"时","两项相同即全天允许，支持跨午夜。")}`;
  }else if(tab==="listen"){
    body=bufferPanel();
  }else if(tab==="story"){
    body=storyPanel();
  }else if(tab==="delivery"){
    body='<div class="note">本页只处理角色输出。默认保留宿主的发送方式。分段预览只使用已保存设置，不会发消息。</div>'+fields("delivery")+'<div class="links">'+op("try_segments","分段预览")+'</div>';
  }else if(tab==="log"){
    $("#content").innerHTML=logsPanel();
    logRows(data);
    scheduleLogs();
    return;
  }else if(tab==="models"){
    const direct=data.direct||{}, providers=data.providers||[];
    const choices=[["","选择已启用的对话提供商"],...providers.map(p=>[p,p])];
    if(s.provider_id&&!providers.includes(s.provider_id))choices.push([s.provider_id,s.provider_id+"（暂不可用）"]);
    body=`<div class="hero">
      <label class="setting-label"><b>当前会话模型</b>
        <select name="model_route">${choice("model_route",[["host","跟随 AstrBot 当前模型"],["native","指定 AstrBot 提供商"],["direct","自定义 API 直连"],["gpt","GPT 通道（桥接 / Codex CLI）"],["ag","反重力 CLI（可选）"]])}</select>
      </label>
      <p id="modelHint"></p>
      ${r.kind==="private"?`<label class="setting-label"><b>私聊分流</b>
        <select name="private_mode">${choice("private_mode",[["wake","跟随 AstrBot 唤醒规则"],["prefix","只处理带前缀的消息"],["all","接管普通私聊文字"]])}</select></label>
        <label class="row"><span><b>专用前缀</b><small>选择前缀分流时，其他消息继续交由 AstrBot 处理。</small></span>
        <input class="field" maxlength="16" name="private_prefix" value="${esc(s.private_prefix??">")}"></label>
        <div class="links">${op("private_test","测试 QQ 私聊",data.onlineSession&&r.allowed?"":"disabled")}</div>
        <small>只向当前好友发一条已确认的测试文字，不调用模型。</small>`:""}
      <label class="setting-label" id="nativeProvider"><b>AstrBot 提供商</b><select name="provider_id">${choice("provider_id",choices)}</select></label>
      </div>
      <div class="note">默认选「跟随 AstrBot 当前模型」即可直接使用，无需填额外密钥；只有在下方切换其他通道时，才需去 AstrBot「插件配置」填写对应接口或本机 CLI 路径。</div>
      <div id="directOptions">
      ${number("direct_turns","直连短期上下文",0,12,"轮","仅在内存中保留，0 表示关闭。使用 lumina 清空直连 可随时清除。")}
      <div class="warn">启用后，当前会话的对话、所选人格、相关记忆、回看和反思材料会按需发给配置的接口。直连文本对话不调用 AstrBot 工具。保存后生效。</div>
      </div>
      ${modelInfo()}`;
  }else if(tab==="media"){
    const clips=data.clips||[];
    const dw=data.draw||{api:{},comfyui:{},running:0,queued:0};
    const dc=dw.comfyui||{}, da=dw.api||{};
    const drawBadge=dc.online?(dc.moss_ready?"本机 MOSS 就绪":"本机 ComfyUI 就绪"):da.ready?"通用 API 就绪":dc.checked?"未检测到后端":"待检测";
    body=`<div class="hero">
      <div class="spaced"><h3>🎨 自主生图（通用 API + 本机 ComfyUI / MOSS）</h3><span class="pill ${dc.online||da.ready?"ok":""}">${esc(drawBadge)}</span></div>
      <small>本机 ComfyUI / MOSS：${dc.online?esc(dc.engine_label+" · "+dc.url+(dc.gpu&&dc.vram_gb?" · "+dc.gpu+" "+dc.vram_gb+"GB":"")+(dc.loras_count>0?" · LoRA "+dc.loras_count+" 个":"")):esc(dc.checked?(dc.error||"未检测到"):"点击下方按钮自动探测 127.0.0.1:8188 / 8189")}</small>
      <small>通用 API：${da.ready?esc(da.protocol+" · "+da.model):esc(da.error||"未配置")}${dw.running||dw.queued?" · 队列 "+dw.running+"/"+dw.queued:""}</small>
      <div class="links">${op("draw_probe","自动检测本机 ComfyUI / MOSS")}</div>
      ${fields("draw")}
      <div class="note">其他电脑无本地 ComfyUI/MOSS 时会自动跳过并走通用生图 API；API 密钥、自定义 ComfyUI 地址与工作流 JSON 请在 AstrBot「插件配置」填写。</div>
    </div>
    <div class="section"><h3>图片识别</h3></div>
      ${toggle("vision","使用视觉模型","直接提问、引用图片或回看记录时读取图片。模型可在插件全局设置中指定。")}
      ${number("picture_limit","普通图片上限",0,50,"张","单次最多 50 张，0 表示不识别普通图片。")}
      ${number("sticker_limit","表情包上限",0,50,"张","单次识别与自动学习共用，0 表示跳过。重复图片合并处理。")}
      ${toggle("learn","自动学习表情包","仅收录 QQ 标为表情的图片，含已回看的合并转发。开启识图后可由模型标注用途。")}
      ${toggle("auto_favorite","自动收藏学到的表情","按下方条件收藏，可在本会话通过指令发送。手动收藏不受限制。")}
      <div class="hero filter-box">
      <label class="setting-label"><b>自动收藏类型</b>
      <select name="collect_filter">${choice("collect_filter",[["all","全部表情包"],["acg","仅二次元表情包"],["custom","自定义筛选条件"]])}</select></label>
      <label class="setting-label" id="customRule"><b>自定义收藏条件</b>
      <textarea name="collect_rule" rows="3" maxlength="200" placeholder="例如，只收可爱的猫猫，不要真人照片、熊猫头和纯文字图">${esc(s.collect_rule)}</textarea>
      <small id="ruleCount"></small></label>
      <p id="filterHint"></p></div>
      ${fields("pictures",null,true)}
      ${s.clip_folder?`<div class="hero"><h3>按文件夹管理收藏</h3><p>插件数据目录下的 <code>${esc(data.clipFolder||"stickers")}</code></p>
        <small>先导出建立目录，每个子文件夹对应一个分类。导入时按图片内容去重，已收藏的保持原状。当前最多扫描 ${s.clip_scan_limit??1000} 张，支持导入表情描述文件。${s.clip_common?"正在使用同账号公共目录。":"当前目录按会话隔离。"}不会删除原图。</small>
        <div class="links">${op("folder_sync","同步目录变化")}${op("folder_export","导出收藏")}${op("folder_import","从文件夹导入")}</div></div>`:""}
    <div class="row"><small>已缓存 ${data.cacheSize||0} 份画面描述</small>${op("clear_visuals","清空识图缓存")}</div>
    <div class="note">管理员引用转发卡片后，<code>lumina 收图 开心</code> 仅收 QQ 标记的表情包。<code>lumina 批量收藏 开心</code> 会包括普通照片。也可以回复单张图片发送 <code>lumina 收藏表情 开心</code>。用 <code>lumina 发表情 开心</code> 调用收藏。当前上限 ${s.clip_count||100} 张 / ${s.clip_mb||32} MiB。共享收藏只能在来源会话编辑。</div>
      <div class="spaced"><h3>表情库 · ${clips.length}</h3><small>已收藏 ${clips.filter(c=>c.fav).length} 张</small></div>
      <div class="links">${op("upload_clip","导入本地表情")}</div>
      <input type="search" id="clipSearch" placeholder="搜索表情名称、描述或编号" aria-label="搜索表情">
      <div class="clip-grid">${clips.map(c=>`<button type="button" data-clip="${c.id}" title="${esc(c.note||c.caption||c.name)}">
      <img loading="lazy" width="72" height="72" src="data:image/jpeg;base64,${esc(c.thumb)}" alt="">
      <span>${c.fav?"★ ":""}${esc(c.name)}</span><small>#${c.id}${c.note?" · "+esc(c.note.slice(0,16)):" · 见过 "+c.hits+" 次"}</small></button>`).join("")}</div>
      ${clips.length?"":'<small>还没有表情。学习或收藏后，点右上角刷新即可查看。</small>'}`;
  }else if(tab==="memory"){
    const facts=data.facts||[];
    body=`<div class="section"><h3>长期记忆</h3></div>
      ${toggle("memory","记住成员信息","按会话、原生人格与发言人分别保存。关闭后不再读取或学习，已有记录保留。")}
      ${toggle("auto_memory","自动记住偏好和称呼","仅从成功回复的直接对话中提取简短自述，不记录旁人的聊天或转发内容。")}
      ${number("memory_count","每次最多引用",1,12,"条","优先取与当前消息相关的记忆，其次取近期记录。")}
      ${number("memory_days","记忆保留时间",0,3650,"天","0 表示长期保留。缩短后超期记录会删除。")}
      ${fields("persona",["memory_tags","memory_every","memory_boundary","memory_book","book_background","memory_shared","share_people","personal","memory_prompt_limit","memory_recall_messages"])}
      ${habitsPanel()}
      ${notesPanel()}
      <div class="note">用 <code>lumina 记住 内容</code> 添加个人记忆，<code>lumina 忘记 编号</code> 删除。每人每个人格最多 60 条。</div>
      <h3>本会话记忆 · ${facts.length}</h3><small>展示最近 500 条，包括其他人格的记录。</small>
      <div class="list">${facts.map(f=>`<div class="row"><span><b>${esc(f.body)}</b>
      <small>#${f.id} · ${esc(f.pid)} · ${esc(f.uid)} · ${esc(f.origin)} · ${fmt(f.ts)}</small></span>
      <button class="ghost" type="button" data-fact="${f.id}">管理</button></div>`).join("")||'<div class="empty">暂时没有记忆。</div>'}</div>`;
  }else if(tab==="reflection"){
    const info=data.reflection||{}, proposals=data.proposals||[];
    const states={pending:"待审核",approved:"已同意",rejected:"已拒绝",expired:"已过期",cancelled:"已取消",stale:"已失效"};
    body=`<div class="section"><h3>人格定期反思</h3></div>
      ${toggle("reflect","定期反思","仅在有新对话时调用模型。建议必须人工审核，未批准前不会修改原生人格。")}
      ${number("reflect_minutes","反思间隔",1,43200,"分钟","从收到首条有效对话开始计时，最长 30 天。")}
      ${number("reflect_turns","最低有效轮数",1,1000,"轮","跨重载累计，最多 1000 轮。调用模型时使用最近 30 轮样本。")}
      ${fields("persona",["proposal_tags","reflect_mode","branch_policy","branch_cooldown"])}
      ${number("proposal_gap","同人格申请冷却",1,43200,"分钟","同一人格在所有会话共用冷却时间，一次只保留一份待审申请。")}
      ${toggle("notify_admin","私信审核管理员","仅发送给全局配置中的 AstrBot 管理员。可引用原审核私信回复同意、拒绝或反馈。草稿更新后须用新编号。待审期间暂停日常私聊，24 小时后过期。")}
      <div class="hero"><h3>${esc(info.pid||"等待直接对话")}</h3>
      <p>本次样本 ${info.samples||0} 轮 · 已累计 ${info.turns||0} 轮 · ${s.reflect_mode==="turns"?"按轮数触发":info.due?"预计 "+fmt(info.due):"尚未计时"}<br>${info.reviewer?"审核管理员 "+esc(info.reviewer):"仅面板审核或尚未获得会话信息"}</p>
      <div class="links"><button type="button" data-do="preview">试运行</button><button type="button" data-do="reflect_now">立即反思</button>${op("test_notification","测试审核私信")}</div>
      <small>试运行会调用模型，仅显示预览。立即反思会按设置提交申请并通知管理员。测试审核私信只发送固定内容，不提交申请、不挂起私聊。</small></div>
      <h3 class="section">审核记录</h3>
      <div class="warn">没有草稿时同意会追加建议，有草稿时采用完整草稿。请核对每份申请的写入范围。</div>
      ${proposals.map(p=>`<div class="proposal">
      <div class="spaced"><b>${esc(p.pid)}</b><span class="pill">${states[p.state]||"已结束"}</span></div>
      <small>${p.growth_id?"仅当前会话分支 · "+esc(p.growth_name):"共享原生人格 · 影响使用原版的会话"}</small><p>${esc(p.addition)}</p><small>理由 · ${esc(p.reason)}</small><small>${fmt(p.ts)} · ${p.delivered?"已私信审核员":"面板审核"}</small>
      ${p.outdated?'<small>人格或分支已变更，无法批准旧申请。</small>':""}
      ${p.draft?`<p>${esc(p.comment)}</p><details class="fold" open><summary>草稿差异 · 请核对</summary><pre>${esc(p.diff)}</pre></details><details class="fold"><summary>完整草稿</summary><pre>${esc(p.draft)}</pre></details>`:""}
      ${p.state==="pending"?`<div class="act">${op("draft","反馈与改稿",'data-code="'+p.code+'"')}<button type="button" data-deny="${p.code}">拒绝</button><button type="button" class="primary" data-approve="${p.code}" ${p.outdated?"disabled":""}>${p.draft?"同意草稿":"同意并追加"}</button></div>`:""}</div>`).join("")||'<small>尚无待审核申请。</small>'}
      ${revisionsPanel()}
      <h3 class="section">诊断日志</h3><div class="list">${(data.diagnostics||[]).map(x=>`<div class="row"><small>${fmt(x.ts)} · ${esc(x.detail)}</small></div>`).join("")||'<small>暂无日志。首次启用后，请先完成一次日常对话。</small>'}</div>`;
  }else{
    body=`<div class="note">角色会结合当前对话一次阅读选中的消息和图片。统计请看运行日志。原文未自动脱敏，阅读材料不计好感、不作为学习依据。开启存档时只保存提问和可见回复。同一会话切换已绑定的人格时，分别保留回看和图片数量设置。</div>
    ${toggle("history_intent","让角色按上下文决定是否回看","只在本人唤醒角色后判断。还需开启普通回看，保留原有群历史权限，可能增加一次推理。")}
    ${toggle("history","回看普通消息",rt.adminOnly&&r.kind==="group"?"本群仅限 AstrBot 管理员读取历史。":"仅可读取当前会话。需要协议端支持历史查询。")}
    ${number("history_limit","普通回看上限",1,100,"条")}
    ${number("history_chars","普通历史总字数预算",0,1000000,"字符","0 表示不额外限制。保留最近匹配消息，至少一条。合并转发和单条不限制时忽略此项。")}
    ${toggle("forwards","阅读合并转发","只读消息中附带或真实引用的卡片。最多展开三层，共用条数限制。")}
    ${r.kind==="group"?toggle("at_card","引用卡片并 @ 提问","引用合并转发并 @ 机器人即可阅读，无需固定关键词。"):""}
    ${number("forward_limit","合并转发上限",1,1000,"条")}
    ${number("chars","单条文字上限",0,100000,"字符","0 表示不限制。记录过长时可能超出一次模型请求的容量。")}
    <div class="hero"><b>使用举例</b><p>使用你的 AstrBot 唤醒前缀加 <code>lumina 回看 20</code> 或 <code>lumina 回看 50 关键词：周末</code>。可引用卡片，询问大家最后决定了什么。在「图片与表情」中开启识图并设置上限。</p></div>`;
  }
  $("#content").innerHTML=`<form id="options">${body}<div class="actions sticky-bar spaced"><small id="dirty">仅当前会话 · 修改后保存</small>
    <div class="act"><button type="button" data-do="revert">还原</button><button type="submit" class="primary">保存设置</button></div></div></form>`;
  const form=$("#options");
  if(tab==="media"){
    $("#clipSearch").oninput=e=>{
      const q=e.target.value.toLowerCase().trim();
      for(const node of document.querySelectorAll("[data-clip]"))node.hidden=!(node.title+" "+node.textContent).toLowerCase().includes(q);
    };
    const f=form.elements;
    function filterState(){
      const mode=f.collect_filter.value;
      $("#customRule").hidden=mode!=="custom";
      f.collect_rule.required=mode==="custom";
      $("#ruleCount").textContent=f.collect_rule.value.length+" / 200 字符";
      const rule=mode==="all"?"识别到情绪或标签后收藏。":mode==="acg"?"仅收动漫、游戏立绘和 Q 版二次元角色。真人、熊猫头、纯文字图等会跳过。":"由视觉模型逐张判断，不确定时跳过。更改条件不影响已有收藏。";
      const state=!f.auto_favorite.checked?"自动收藏已关闭。":mode!=="all"&&!f.vision.checked?"未开启识图，筛选时将跳过自动收藏。":"";
      $("#filterHint").textContent=state+rule;
    }
    form.addEventListener("input",e=>{
      if(e.target===f.auto_favorite&&f.auto_favorite.checked)f.learn.checked=true;
      if(e.target===f.learn&&!f.learn.checked)f.auto_favorite.checked=false;
      filterState();
    });
    f.collect_filter.onchange=filterState;
    filterState();
  }
  if(tab==="models"){
    const route=form.elements.model_route;
    function modelState(){
      const v=route.value;
      $("#nativeProvider").hidden=v!=="native";
      form.elements.provider_id.required=v==="native";
      $("#directOptions").hidden=!(["ag","direct","gpt"].includes(v)||form.elements.use_session_chat?.checked||form.elements.fallback_enabled?.checked||s.journal||["all","prefix"].includes(form.elements.private_mode?.value));
      const directBox=$("#routeDirectBox"), gptBox=$("#routeGptBox"), agBox=$("#routeAgBox");
      if(directBox)directBox.hidden=v!=="direct";
      if(gptBox)gptBox.hidden=v!=="gpt";
      if(agBox)agBox.hidden=v!=="ag";
      $("#modelHint").textContent={gpt:"使用管理员配置的 GPT 通道（HTTP 桥接或本机 Codex CLI）。可在下方选择模型和思考强度。",host:"保持 AstrBot 的当前对话配置。",native:"在 AstrBot 中选择已配置的模型，不需要重复填写密钥。",direct:"使用下方接口处理普通文字对话和 Lumina 的模型任务。只有显式启用备用才会转交请求。",ag:"使用本机已登录的命令行程序，需先在插件配置中开启。使用前请核对模型 ID 和思考强度。"}[v];
    }
    route.onchange=modelState;
    form.addEventListener("change",modelState);
    modelState();
  }
  form.oninput=()=>{dirty=true;$("#dirty").textContent="有未保存的修改"};
  if(form.elements.role)form.elements.role.onchange=e=>{
    $("#preview").textContent=rolePreview(Number(e.target.value));
    if(form.elements.neutral)form.elements.neutral.checked=false;
  };
  if(form.elements.neutral)form.elements.neutral.onchange=e=>{if(e.target.checked)form.elements.role.value="0"};
  form.onsubmit=async e=>{
    e.preventDefault();
    const patch={};
    for(const n of form.elements)if(n.name)patch[n.name]=n.type==="checkbox"?n.checked:typeof s[n.name]==="string"?n.value:Number(n.value);
    if(patch.model_route==="direct"&&s.model_route!=="direct"&&!await confirmChange("确认启用自定义直连？此会话的对话和相关材料将按需发送至管理员配置的模型接口。"))return;
    const warnings=[];
    if(patch.vision_share&&!s.vision_share)warnings.push("其他开启共享的同账号会话可在图片内容相同时复用这里的画面描述");
    if(patch.clip_common&&!s.clip_common)warnings.push("切换至同一机器人账号下的公共分类目录，导入与导出文件会保留，自动保存的表情也可能被其他参与会话使用");
    if(patch.friend_decline==="group_day"&&s.friend_decline!=="group_day")warnings.push("以后由角色识别的拒绝仅在本群保护 24 小时，手动免打扰仍持续有效");
    if(patch.friend_mode==="invite"&&s.friend_mode!=="invite")warnings.push("普通群友需真实 @ 且被角色判断为明确邀请。更改判断范围会取消原模型待审");
    if(["off","mention"].includes(patch.friend_mode)&&s.friend_mode!=="off"&&patch.friend_mode!==s.friend_mode)warnings.push("收紧交友范围将取消本群原角色待审提议，保留手动提名");
    if(patch.book_background&&!s.book_background)warnings.push("同一账号和人格下，授权群之间可回忆暂时不在场的群友印象，不包括其他私聊对象的个人记忆");
    if(patch.memory_book&&!s.memory_book)warnings.push("与相同账号和人格、也开启统一记忆本的会话合并旧经历与成员记忆。相同成员可能在群聊与私聊间被认出");
    if(patch.group_main&&!s.group_main)warnings.push("本群公开问答由不同成员共享上下文，并由 Lumina 管理普通文字对话");
    if(patch.history_intent&&!s.history_intent)warnings.push("由角色决定是否按需补读近期聊天，启用 Lumina 文字对话流程");
    if(patch.friend_pacing==="conversation"&&s.friend_pacing!=="conversation")warnings.push("交友对话不受普通插话冷却限制，仍受安静时段与每小时限额约束");
    if(patch.clip_folder&&patch.clip_sync&&!(s.clip_folder&&s.clip_sync))warnings.push("每 30 秒扫描此会话的表情分类目录。导入的表情可被使用，移除原图时会取消相应自动收藏");
    if(patch.clip_folder&&patch.clip_mirror&&!(s.clip_folder&&s.clip_mirror))warnings.push("将新增收藏原图另存到插件数据目录。删除收藏后磁盘副本仍保留");
    if(patch.friend_mode==="mention"&&s.friend_mode!=="mention")warnings.push("由 Lumina 管理普通文字对话，让角色判断是否提议，跳过宿主工具");
    if(patch.fallback_records&&!s.fallback_records)warnings.push("授权备用模型读取聊天记录和合并转发，含图时仍需图片授权");
    if(patch.model_route==="gpt"&&s.model_route!=="gpt")warnings.push("将本会话的模型请求交给配置的 GPT 兼容桥接");
    if(patch.fallback_vision&&!s.fallback_vision&&!patch.fallback_enabled)warnings.push("今后启用备用通道时允许转交图片");
    if(patch.recall_glimpse&&!s.recall_glimpse)warnings.push("允许当前角色参考撤回前短暂缓存的文字或图像描述");
    if(patch.group_archive&&!s.group_archive)warnings.push("保存本群后续成员的文字发言到本机，可用于记忆与关系归纳");
    if(patch.clip_share&&!s.clip_share)warnings.push("允许同一机器人下其他已授权会话使用这里的收藏表情，包括历史收藏");
    if(patch.share_people&&!s.share_people)warnings.push("允许同一账号下双方均授权的同人格会话读取对应成员的历史印象和经历");
    if(patch.friend_mode==="dialog"&&s.friend_mode!=="dialog")warnings.push("启用交友后由当前角色判断是否主动回应相关群消息，仍需逐条审核好友提议，将增加模型用量");
    if(patch.friend_mode==="chat"&&s.friend_mode!=="chat")warnings.push("开启交友后每条合格群消息都交给角色判断，模型用量将增加");
    if(patch.native_compact&&!s.native_compact)warnings.push("允许在反重力会话副本执行原生压缩和分批历史重建，可能增加用量");
    if(patch.ag_resume&&!s.ag_resume)warnings.push("反重力 CLI 在本机保存原生会话，适用于开启剧情存档的反重力文字聊天");
    if(patch.dynamic_reply&&!s.dynamic_reply)warnings.push("让 Lumina 管理普通文字对话以支持动态打断，跳过宿主工具");
    if(patch.private_mode&&patch.private_mode!==s.private_mode&&patch.private_mode!=="wake")warnings.push("由 Lumina 管理对应私聊文字，跳过宿主工具");
    if(patch.model_route==="ag"&&s.model_route!=="ag")warnings.push("调用已配置的反重力 CLI");
    if(patch.fallback_enabled&&(!s.fallback_enabled||patch.fallback_first!==s.fallback_first||patch.fallback_second!==s.fallback_second||patch.fallback_third!==s.fallback_third||patch.fallback_vision!==s.fallback_vision))warnings.push("主模型故障时向指定备用模型转交材料");
    if(patch.memory_shared&&!s.memory_shared)warnings.push("与两端均授权的同人格会话共享新经历和摘要");
    if(patch.journal&&!s.journal)warnings.push("在本机持久保存文字对话并使用 Lumina 会话流程");
    if(patch.recover_talk&&!s.recover_talk)warnings.push("断线恢复后模型可能自动在群中补答");
    if(warnings.length&&!await confirmChange("保存后将"+warnings.join("、")+"。确认继续吗？"))return;
    if(patch.memory_days&&(!s.memory_days||patch.memory_days<s.memory_days)&&!await confirmChange("保存后会删除超过新保留时间的记忆，继续吗？"))return;
    save({action:"settings",rev:data.rev,patch});
  };
}
function editRecord(item,clip){
  const base={id:item.id,item_rev:item.rev,rev:data.rev};
  dialog(clip?"管理表情":"管理记忆",`<form>${clip?`<img class="thumb" src="data:image/jpeg;base64,${esc(item.thumb)}" alt="">
    <label>名称与情绪标签<input name="label" maxlength="48" required value="${esc(item.name)}"></label>
    <label>含义与画面说明（可选，模型会参考）<input name="note" maxlength="80" value="${esc(item.note||item.caption||"")}" placeholder="例如 翻白眼无语吐槽"></label>
    <label class="row">加入收藏<input name="fav" type="checkbox" role="switch" ${item.fav?"checked":""}></label>`:
    `<small>${esc(item.pid)} · ${esc(item.uid)}</small><label>记忆内容<textarea name="body" required maxlength="240">${esc(item.body)}</textarea></label>`}
    <div class="act">${clip?op("download_clip","下载原图",'data-id="'+item.id+'"'):""}<button type="button" class="danger" data-do="erase">删除</button><button type="submit" class="primary">保存</button></div></form>`);
  const form=modal.querySelector("form");
  form.onsubmit=e=>{
    e.preventDefault();
    const fields=form.elements;
    save({...base,...(clip?{action:"clip",name:fields.namedItem("label").value,note:fields.namedItem("note").value,fav:fields.fav.checked}:{action:"fact",text:fields.body.value})});
  };
  form.querySelector('[data-do="erase"]').onclick=async()=>{
    if(await confirmChange("永久删除此记录？"))save({...base,action:clip?"erase_clip":"erase_fact"});
  };
}
function library(){
  dialog("人格列表",'<div class="section">'+nativeList()+'</div>');
}
function memberEditor(uid){
  const r=current(), m=data.members.find(x=>x.uid===uid);
  const base={scope_rev:data.rev,role:data.affinityRole??r.role,rev:m?.rev??-1};
  dialog(m?"调整关系":"添加成员",`<form>
    <label>成员 QQ 号<input name="uid" required pattern="[1-9][0-9]{0,18}" inputmode="numeric" value="${esc(m?.uid||(r.kind==="private"?r.peer:""))}" ${m||r.kind==="private"?"readonly":""}></label>
    <label>专属称呼<input name="alias" maxlength="20" value="${esc(m?.alias)}" placeholder="留空使用默认称呼"></label>
    <label>好感度 <output>${m?.score??25}</output><input name="score" type="range" min="0" max="100" value="${m?.score??25}"></label>
    <div class="act">${m?'<button type="button" data-do="forget" class="danger">移除记录</button>':""}<button type="button" data-do="close">取消</button>
    <button type="submit" class="primary">保存</button></div></form>`);
  const f=modal.querySelector("form");
  f.elements.score.oninput=()=>f.querySelector("output").value=f.elements.score.value;
  f.onsubmit=e=>{
    e.preventDefault();save({action:"member",...base,uid:f.elements.uid.value,alias:f.elements.alias.value,score:Number(f.elements.score.value)});
  };
  if(m)f.querySelector('[data-do="forget"]').onclick=async()=>{
    if(await confirmChange("移除该成员在当前人格下的好感度和变化记录？"))save({action:"forget",uid,...base});
  };
}

// Advanced settings are supplied by the same schema used by the Python validators.
function fields(section,keys=null,fold=false){
  const spec=data.sections?.find(s=>s.key===section);
  if(!spec)return "";
  const current=data.settings;
  const content=spec.fields.filter(f=>!keys||keys.includes(f.key)).map(f=>{
    const k=esc(f.key),v=current[f.key]??f.default;
    const title=`<span><b>${esc(f.label)}</b><small>${esc(f.hint)}</small></span>`;
    let input;
    if(typeof f.default==="boolean"){
      input=`<input type="checkbox" role="switch" name="${k}" ${v?"checked":""}>`;
    }else if(typeof f.default==="number"){
      input=`<input type="number" name="${k}" min="${f.spec[0]}" max="${f.spec[1]}" step="1" required value="${v}">`;
    }else if(k==="gpt_choice"){
      const ids=Array.from(new Set(["",...(data.bridge?.models||[]),...(v?[v]:[])]));
      input=`<select name="${k}">${ids.map(x=>`<option value="${esc(x)}" ${x===v?"selected":""}>${esc(x||"跟随管理员配置")}</option>`).join("")}</select>`;
    }else if(f.spec==="provider"||typeof f.spec==="object"){
      const options=f.spec==="provider"?[["",k==="judge_provider"?"跟随本会话":"不启用"],...(data.providers||[]).map(p=>[p,p]),["@direct","自定义直连"],["@gpt","GPT 兼容桥接"],["@ag","反重力 CLI"],...(k.startsWith("fallback_")?[["@studio","Google AI Studio · 独立密钥"],["@deepseek","DeepSeek · 独立密钥"]]:[])]:Object.entries(f.spec);
      if(!options.some(x=>x[0]===v))options.push([v,v+" · 暂不可用"]);
      input=`<select name="${k}">${options.map(([id,label])=>`<option value="${esc(id)}" ${v===id?"selected":""}>${esc(label)}</option>`).join("")}</select>`;
    }else if(f.spec>500){
      return `<label class="stack">${title}<textarea rows="3" name="${k}" maxlength="${f.spec}">${esc(v)}</textarea></label>`;
    }else{
      input=`<input class="field" name="${k}" maxlength="${f.spec}" value="${esc(v)}">`;
    }
    return `<label class="row dynamic">${title}${input}</label>`;
  }).join("");
  if(!fold)return content;
  return `<details class="fold"><summary>${esc(spec.title)} · 详细设置</summary>${content}</details>`;
}
function op(key,label,extra="",style="ghost"){
  return `<button type="button" class="${style}" data-op="${key}" ${extra}>${esc(label)}</button>`;
}
function stats(items){
  return `<div class="stats">${items.map(([key,value])=>`<div><small>${esc(key)}</small><strong class="${String(value).length>8?"word":""}">${esc(value)}</strong></div>`).join("")}</div>`;
}
function bufferPanel(){
  const msgs=data.listening||[];
  const sch=data.schedule||{};
  return `${stats([["暂存消息",msgs.length],["未读",msgs.filter(x=>x.unread).length],["连接",data.connectivity||"等待消息"]])}
    ${fields("listen")}
    <div class="spaced section"><small>本群当前人格已保存 ${Number(data.speechCount||0)} 条文字。关闭存档保留已有记录。</small>${op("clear_speech","清空群文字存档","","danger")}</div>
    <div class="spaced section"><h3>本群旁听记录</h3>${op("clear_buffer","清空缓冲","","danger")}</div>
    <small>刷新查看最新内容。消息仅在内存中短暂保存，记录会传给选中的模型。</small>
    <div class="list">${msgs.map(m=>`<div class="log-line"><div class="spaced"><b>${esc(m.speaker)} ${m.unread?"· 未读":""}</b><small>${fmt(m.ts)}</small></div>
    ${m.quote?`<small class="quote">${esc(m.quote)}</small>`:""}<p>${esc(m.body)}</p></div>`).join("")||'<div class="empty">暂无旁听消息</div>'}</div>
    <div class="links">${op("judge_preview","试判插话")}${op("reconnect","手动补读")}</div>
    <small>本轮插话阈值 ${sch.next||data.settings.threshold} 条 · 连续冷场发言 ${sch.idleCount||0} 次 · 下次冷场判断 ${sch.due?fmt(sch.due):"尚未安排"}<br>冷却剩余 ${sch.cool||0} 秒。启用恢复后补答时，手动补读也可能触发模型发言。</small>`;
}
function storyPanel(){
  const j=data.journal||{},branches=j.scenes||[], limit=j.budget||data.settings.context_budget||0;
  const ratio=limit?Math.round(100*(j.usage||0)/limit):0;
  const active=branches.find(x=>x.active);
  const action=(k,name,row,css)=>op(k,name,`data-id="${row.id}"`,css);
  return `<div class="hero"><div class="spaced"><h3>${esc(active?.title||"当前对话")}</h3><span class="pill">${esc(j.pid||"等待选择人格")}</span></div>
      <p>估算占用 ${j.usage||0} / ${limit} token · ${ratio}%</p>
      <div class="meter full"><i style="width:${Math.min(100,ratio)}%"></i></div>
      <div class="links">${op("new","新对话") }${op("import","导入存档")}${op("fork","保存分支")}${op("undo","回退")}${op("regen","重新生成")}${op("compact","压缩上下文")}</div>
      <small>回退和重新生成会保留旧分支。生成本身只写本地，私聊可在核对文字后另行投递。</small></div>
      ${j.ready&&current()?.kind==="private"?`<article class="note"><b>重生成预览 · 仅当前私聊</b><p class="report">${esc(j.ready.text)}</p><small>两分钟内可确认一次，收到新消息后失效。</small><div class="links">${op("send_regeneration","核对并投递到本私聊")}</div></article>`:""}
      ${j.summary?`<details class="fold"><summary>当前剧情摘要</summary><p class="report">${esc(j.summary)}</p></details>`:""}
      <div class="note">开启后，普通文字问答将由 Lumina 保存并使用所选模型续聊。不会读取或删除 AstrBot 已有对话，也不调用宿主工具。</div>
      ${fields("story",["journal","journal_limit","auto_compact","context_budget","compact_percent","share_branches"])}
      <details class="fold"><summary>反重力原生续聊 · ${j.native?.count||0} 个检查点</summary>
        <p>${j.native?.last?"最近记录 "+fmt(j.native.last)+" · 涉及 "+j.native.branches+" 个分支":"没有当前人格的原生续聊绑定"}</p>
        <small>仅解除本会话当前人格的绑定。下次按已送达的剧情重建。不会删除本地剧情、其他分支的原文或外部 CLI 文件。</small>
        ${op("native_clear","解除续聊绑定",j.native?.count?"":"disabled","danger")}
        ${j.native?.retired?`<p>有 ${j.native.retired} 个外部副本已无绑定。仅在启用 CLI 外部清理并再次确认后运行。</p>${op("native_cleanup","清理已淘汰的外部副本",j.native.cleanup?"":"disabled","danger")}`:""}</details>
      <div class="spaced section"><h3>已有分支</h3><small>${branches.length} / 60</small></div>
      <div class="list">${branches.map(row=>`<article class="log-line"><div class="spaced"><b>#${row.id} · ${esc(row.title)}</b>${row.active?'<span class="pill">当前</span>':""}</div>
      <small>${row.turns} 轮 · ${fmt(row.ts)}${row.parent?" · 来自 #"+row.parent:""}${row.shared?" · 共享中":""}</small>
      <div class="links">${action("view","查看",row)}${action("export","导出",row)}${action("rename","改名",row)}${row.active?"":action("switch","切换",row)}
      ${data.settings.share_branches||row.shared?action("share",row.shared?"取消共享":"共享",row):""}
      ${row.active?"":action("delete","删除",row,"danger")}</div></article>`).join("")||'<div class="empty">开启存档并完成一次对话后，可在这里查看记录。</div>'}</div>
      ${j.shared?.length?`<h3 class="section">可导入的共享分支</h3>${j.shared.map(row=>`<div class="row"><b>${esc(row.title)}</b>${action("load","复制并续聊",row)}</div>`).join("")}`:""}`;
}
function renderFriendLog(){
  const fr=data.friends||{}, rows=fr.diagnostics||[], items=fr.items||[];
  const stages=[...new Set(rows.map(x=>x.stage))];
  $("#content").innerHTML=`<div class="spaced section"><h3>交友诊断</h3><div class="links"><button type="button" class="ghost" data-tab="members">查看待审</button><button type="button" id="logReload">刷新</button></div></div>
    ${stats([["允许提议",fr.settings?.enabled?"已允许":"已关闭"],["角色判断",({off:"关闭",invite:"仅明确邀请",mention:"唤醒时",chat:"旁听",dialog:"自主回应"})[data.settings.friend_mode]||"关闭"],["待审核",items.filter(r=>r.status==="pending").length]])}
    <div class="note">只保留当前会话最近 60 条判断和核验结果。重启即清空，不保存发言原文。角色只能提议，提交申请需要管理员审核。</div>
    <div class="spaced"><label>按阶段筛选 <select id="friendStage"><option value="">全部阶段</option>${stages.map(x=>`<option>${esc(x)}</option>`).join("")}</select></label><small id="diagCount"></small></div>
    <div id="friendTimeline" class="list"></div>`;
  function draw(){
    const stage=$("#friendStage").value;
    const matches=rows.filter(x=>!stage||stage===x.stage);
    $("#diagCount").textContent=matches.length+" 条";
    $("#friendTimeline").innerHTML=matches.map(x=>`<article class="log-line"><div class="spaced"><b>${esc(x.stage)}</b><small>${fmt(x.ts)}</small></div><p>${esc(x.reason)}</p></article>`).join("")||'<div class="empty">暂无判断。请先在成员关系里开启主动交友，并选择角色判断方式。</div>';
  }
  $("#friendStage").onchange=draw;
  $("#logReload").onclick=()=>refresh();
  draw();
}
async function showBook(){
  if(busy)return;
  busyMode(true);
  try{
    const {items}=await bridge.apiPost("update",{scope:data.selected,action:"persona_book",pid:data.notebook.pid,rev:data.rev});
    dialog("统一记忆本 · "+data.notebook.pid,`<input type="search" id="findNote" aria-label="按内容检索合并记忆" placeholder="按关键词、成员或来源查找"><div class="list" id="bookRows"></div>`);
    function draw(){
      const q=$("#findNote").value.trim().toLowerCase();
      const visible=items.filter(x=>(x.body+" "+x.uid+" "+x.origins.map(s=>s.label).join(" ")).toLowerCase().includes(q));
      $("#bookRows").innerHTML=visible.map(x=>`<article class="log-line"><small>${esc(x.kind)} · ${esc(x.uid||"共同")} · ${fmt(x.ts)}</small>
        <p>${esc(x.body)}</p><div class="links">${x.origins.map(o=>op("library_list",o.label,"data-id="+data.notebook.sources.findIndex(s=>s.id===o.source))).join("")}</div></article>`).join("")||'<div class="empty">没有匹配的共享记忆</div>';
    }
    $("#findNote").oninput=draw;
    draw();
  }catch(e){notice(e.message||"请刷新后重试")}
  finally{busyMode(false)}
}
async function showLibrary(source){
  if(!source||busy)return;
  const base={scope:data.selected,rev:data.rev,pid:data.notebook.pid,source:source.id,source_rev:source.rev};
  busyMode(true);
  try{
    const book=await bridge.apiPost("update",{...base,action:"library_list"});
    const list=[...book.notes.map((x,index)=>({...x,index})),...book.facts.map(x=>({...x,kind:x.origin+"记忆"}))].sort((a,b)=>b.ts-a.ts);
    dialog(source.label+" · "+base.pid,`<input type="search" id="findNote" placeholder="按内容或成员搜索" aria-label="搜索记忆"><div id="bookRows" class="list"></div>`);
    function draw(){
      const q=$("#findNote").value.trim().toLowerCase();
      $("#bookRows").innerHTML=list.map((x,i)=>(x.body+" "+x.uid).toLowerCase().includes(q)?`<article class="log-line"><small>${esc(x.kind)} · ${esc(x.uid||"共同")} · ${fmt(x.ts)}</small><p>${esc(x.body)}</p><button type="button" data-local="${i}">编辑</button></article>`:"").join("")||'<div class="empty">没有匹配记录</div>';
    }
    $("#findNote").oninput=draw;
    $("#bookRows").onclick=e=>{
      const b=e.target.closest("[data-local]");if(!b)return;
      const x=list[Number(b.dataset.local)];
      dialog("修改来源 · "+source.label,`<form><textarea rows="5" maxlength="${x.id?240:x.kind==="摘要"?800:300}" required>${esc(x.body)}</textarea><div class="act"><button type="button" class="danger" id="deleteOrigin">删除</button><button class="primary">保存</button></div></form>`);
      async function commit(remove){
        if(!await confirmChange((remove?"删除":"修改")+"「"+source.label+"」的这条记忆？"+(remove?"对应印象本的旧版本也可能被清理。":"")))return;
        const value=x.id?{id:x.id,rev:x.rev}:{index:x.index};
        return save({...base,action:"library_edit",confirm:true,note_rev:book.version,value:{...value,delete:remove,text:$("#modal textarea").value}});
      }
      $("#deleteOrigin").onclick=()=>commit(true);
      $("#modal form").onsubmit=e=>{e.preventDefault();commit(false)};
    };
    draw();
  }catch(e){notice(e.message||"读取未完成，请刷新后重试。")}
  finally{busyMode(false)}
}
function notesPanel(){
  const n=data.notebook||{}, list=n.notes||[];
  return `<div class="spaced section"><h3>印象与共同经历</h3><span class="pill">${esc(n.pid||"尚无对话")}</span></div>
    ${stats([["当前版本",n.rev||0],["已整理",list.length],["待整理",n.waiting||0]])}
    ${data.settings.memory_book?`<div class="hero"><div class="spaced"><h3>统一记忆本</h3><span class="pill">${n.bookCount||0} 条</span></div>
      <p>只纳入双方明确启用的相同账号、人格，保留来源。成员印象按当前参与者召回。</p>${op("persona_book","查阅合并记忆")}</div>`:""}
    ${n.sources?.length?`<details class="fold"><summary>同人格记忆管理 · ${n.sources.length} 个会话</summary>
      <small>按来源查看、搜索或修正记忆。只在管理面板汇总，模型仍按各会话的共享设置读取。</small>
      <div class="list">${n.sources.map((x,i)=>`<div class="row"><span><b>${esc(x.label)}</b><small>${x.kind==="group"?"群聊":"私聊"} · ${x.count} 条 · ${x.shared?"允许共享":"仅本地"}</small></span>${op("library_list","查看",'data-id="'+i+'"')}</div>`).join("")}</div></details>`:""}
    ${n.paused?'<div class="warn">此人格的自动记忆已暂停。恢复后只从新对话整理。</div>':""}
    <div class="links">${n.paused?op("notes_resume","恢复自动记忆"):op("archive_now","立即整理") }${op("notes_save","编辑摘要")}${op("notes_forget","按关键词忘记")}${op("notes_purge","清空记忆","","danger")}</div>
    <div class="list">${[...list].reverse().map((x,i)=>`<div class="log-line"><div class="spaced"><small>${esc(x.kind)} ${esc(x.uid)} · ${fmt(x.ts)} ${x.shared?"· 可共享":""}</small>${op("notes_edit","编辑",`data-id="${list.length-i-1}"`)}</div><p>${esc(x.body)}</p></div>`).join("")||'<small>启用长期记忆后，可在这里查看按人格整理的内容。</small>'}</div>
    ${n.versions?.length>1?`<details class="fold"><summary>恢复历史版本</summary>${n.versions.filter(v=>v.rev!==n.rev).map(v=>`<div class="row"><span>版本 ${v.rev} · ${fmt(v.ts)}</span>${op("notes_rollback","恢复",`data-id="${v.rev}"`)}</div>`).join("")}</details>`:""}`;
}
function revisionsPanel(){
  const items=data.revisions||[];
  if(!items.length)return "";
  return `<h3 class="section">人格修订记录</h3><div class="list">${items.map(x=>`<div class="row"><span>#${x.id} · ${esc(x.pid)}<small>${fmt(x.ts)}</small></span>
  ${x.reversed?"已回滚":op("revert_persona","回滚",`data-id="${x.id}"`,"danger")}</div>`).join("")}</div>`;
}
function modelInfo(){
  const ag=data.ag||{},route=data.router||{},direct=data.direct||{},br=data.bridge||{},s=data.settings||{};
  const gptModeLabel=br.mode==="codex_cli"?"本机 Codex CLI":"HTTP 桥接";
  return `<div id="routeDirectBox" ${s.model_route==="direct"?"":"hidden"}>
      <div class="spaced section"><h3>自定义直连</h3><span class="pill">${direct.ready?"配置完整":"未配置"}</span></div>
      <div class="row"><span><b>${direct.ready?esc((direct.protocol==="gemini"?"Gemini":"OpenAI 兼容")+" · "+direct.model):"请先填写插件配置"}</b><small>${esc(direct.error||"测试只发送固定短句，不含聊天内容。")}</small></span>
      <button type="button" class="ghost" data-do="probe" ${direct.ready?"":"disabled"}>测试连接</button></div>
      <div class="note">在 AstrBot「插件配置」填写服务商的协议、地址、密钥和模型。此配置可供多个会话选用。切换模型来源会清空本会话的直连短期对话和待反思样本。</div>
    </div>
    <div id="routeGptBox" ${s.model_route==="gpt"?"":"hidden"}>
      <div class="spaced section"><h3>GPT 通道</h3><span class="pill">${br.ready?gptModeLabel+" · 就绪":"未配置"}</span></div>
      <div class="row"><span><b>${esc(br.model||"独立模型通道")}</b><small>${esc(br.error||(br.mode==="codex_cli"?"直接调用本机 Codex CLI，无需填写地址或密钥。":"在插件配置填写桥接地址、密钥（或密钥文件路径）和模型清单。"))}</small></span>${op("gpt_probe","测试已保存配置",br.ready?"":"disabled")}</div>
      ${fields("routing",["gpt_choice","gpt_effort"])}
    </div>
    <div id="routeAgBox" ${s.model_route==="ag"?"":"hidden"}>
      <div class="spaced section"><h3>反重力 CLI</h3><span class="pill">${ag.installed?"已找到程序":ag.enabled?"需配置":"未启用"}</span></div>
      <div class="row"><span><b>${esc(ag.model||"可选的本机 CLI")}</b><small>${esc(ag.error||"默认无需安装。实验性接入需先在服务端安装并登录兼容 CLI，然后填写插件配置中的程序路径与默认模型 ID，开启开关。")}</small></span>
      ${op("cli_probe","测试 CLI",ag.installed?"":"disabled")}</div><small>检查到程序不代表已登录或版本兼容。文字使用 stream-json，图片还需支持 ACP 和指定模型。</small>
      ${fields("routing",["ag_model","model_effort"])}
      <details class="fold"><summary>反重力原生续聊与重放（高级）</summary>${fields("routing",["ag_resume","native_compact","native_days","replay_kib","replay_batches"])}</details>
    </div>
    <details class="fold" id="fallbackFold" ${s.fallback_enabled||s.use_session_chat?"open":""}><summary>故障备用与高级接管（可选）</summary>
      <div class="note">备用模型仅用于 Lumina 发起的请求。启用后会将相同请求转交给选定的备用提供商。普通文字对话将由 Lumina 管理，不执行工具。网络超时可能产生额外计费。</div>
      ${fields("routing",["fallback_enabled","fallback_first","fallback_second","fallback_third","fallback_records","fallback_vision","route_timeout","quota_minutes","use_session_chat"])}
    </details>
    <div class="spaced section"><h3>最近调用</h3>${op("reset_routes","清除冷却")}</div>
    <p class="report">${esc(route.source||"暂无调用")} ${route.fallback?"· 备用":""} ${esc(route.error||"")} ${route.ms!=null?route.ms+" ms":""}</p>
    ${route.model?`<small>${esc(route.model)} · ${esc(route.effort||"默认强度")}</small>`:""}
    ${route.total_tokens?stats([["输入 tokens",route.prompt_tokens||"—"],["输出 tokens",route.completion_tokens||"—"],["本次合计",route.total_tokens]]):"<small>没有通道用量回执时，仅显示本地剧情估算。</small>"}
    ${route.window?`<small>通道报告的上下文窗口为 ${esc(route.window)} tokens。</small>`:""}
    ${(route.paused||[]).map(x=>`<small>${esc(x.provider)} · 还需 ${x.seconds} 秒</small>`).join("")}`;
}
function logsPanel(){
  return `<div id="journalStream"></div><small>本页每 5 秒刷新一次，只展示状态与统计，不展示模型密钥或完整聊天内容。</small>`;
}
function logRows(snap){
  const box=$("#journalStream");
  if(!box)return;
  const route=snap.router||{};
  box.innerHTML=stats([["最近模型",route.source||"—"],["响应耗时",route.ms!=null?route.ms+" ms":"—"],["状态",route.error||snap.runtime?.status||"就绪"]])+
    `<div class="spaced section"><h3>事件时间线</h3><span class="pill">本会话 · 自动刷新</span></div>
    <div class="events">${(snap.diagnostics||[]).map(x=>`<div class="log-line"><small>${esc(fmt(x.ts))}</small><span>${esc(x.detail)}</span></div>`).join("")||'<div class="empty">暂无事件，发送状态指令后再查看。</div>'}</div>`;
}
let pollTimer=0;
function scheduleLogs(){
  clearTimeout(pollTimer);
  if(tab!=="log"||!data.selected)return;
  const sid=data.selected;
  pollTimer=setTimeout(async()=>{
    try{
      if(!document.hidden&&!busy){
        const next=await bridge.apiGet("state",{scope:sid,part:"events"});
        if(tab==="log"&&data.selected===sid)logRows(next);
      }
    }catch(e){if(tab==="log")notice("暂时无法刷新日志")}
    finally{if(tab==="log"&&data.selected===sid)scheduleLogs()}
  },5000);
}
function inputDialog(title,prompt,initial,fn,multiline=false){
  dialog(title,`<form><label>${esc(prompt)}${multiline?`<textarea name="value" required maxlength="800">${esc(initial)}</textarea>`:`<input name="value" maxlength="80" value="${esc(initial)}" required>`}</label>
  <div class="act"><button type="button" data-do="close">取消</button><button type="submit" class="primary">确认</button></div></form>`);
  modal.querySelector("form").onsubmit=e=>{e.preventDefault();fn(e.target.elements.namedItem("value").value.trim())};
}
async function readDetail(payload){
  if(busy)return;
  busyMode(true);
  try{
    const result=await bridge.apiPost("update",{scope:data.selected,rev:data.rev,...payload});
    if(result.image&&payload.action==="download_clip"){
      const bytes=Uint8Array.from(atob(result.image),ch=>ch.charCodeAt(0));
      const link=document.createElement("a");
      link.href=URL.createObjectURL(new Blob([bytes],{type:"application/octet-stream"}));
      link.download=result.name;
      document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(link.href),5000);
      notice("已请求下载原图。");
    }else if(result.archive){
      const file=new Blob([JSON.stringify(result.archive,null,2)],{type:"application/json;charset=utf-8"});
      const link=document.createElement("a");
      link.href=URL.createObjectURL(file);link.download="lumina-branch-"+Number(payload.id)+".json";
      document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(link.href),5000);
      notice("已生成存档，文件包含对话原文，请妥善保存。");
    }else if(result.preview){
      dialog("分段预览",result.preview.map((p,i)=>`<div class="log-line"><small>第 ${i+1} 段 · 等待 ${p.delay} 秒</small><p>${esc(p.text)}</p></div>`).join("")||"<p>没有可发送的文字</p>");
    }else if(result.detail){
      const d=result.detail;
      dialog(d.title,`<p class="note report">${esc(d.summary||"未压缩")}</p>
        ${d.turns.map(x=>`<div class="log-line"><small>第 ${x.n} 轮 · ${esc(x.name)} · ${fmt(x.ts)}</small><p>${esc(x.question)}</p><p class="assistant-line">${esc(x.answer)}</p></div>`).join("")}
        ${d.turns.length===20?op("view","更早的记录",`data-id="${payload.id}" data-before="${d.turns[0].n}"`):""}`);
      modal.scrollTop=0;
    }
  }catch(e){if(modal.open)modal.querySelector(".error").textContent=e.message;else notice(e.message)}
  finally{busyMode(false)}
}
// These controls use independent policy revisions. Do not submit them as general settings.
function socialButton(section,action,label,id=0,version=0,style="ghost"){
  return op(section+"_"+action,label,`data-id="${Number(id)}" data-version="${Number(version)}"`,style);
}
function growthPanel(){
  const tree=data.growth;
  if(!tree?.available)return `<div class="note">请在「会话设置」绑定一个 AstrBot 原生人格，或在跟随模式完成一次普通对话后刷新。暂停角色扮演时不会使用成长分支。</div><div class="links"><button data-tab="settings">会话设置</button></div>`;
  const btn=(...args)=>socialButton("growth",...args);
  const active=tree.branches.find(x=>x.id===tree.active);
  const paths=[{id:0,name:"原生人格",versions:[]},...tree.branches];
  const versionLabels={fork:"创建快照",approved:"审核通过",edit:"手动修订",restore:"恢复版本"};
  return `<div class="hero"><div class="spaced"><h3>${esc(tree.pid)} · ${esc(active?.name||"原生人格")}</h3><span class="pill">${active?"仅此会话":"共享原版"}</span></div>
    <p>${active?"本会话的反思与角色申请经审核后只修改这条分支，保留 AstrBot 原生人格。":"从当前原生人格创建独立的成长路径。使用原版时，审核通过的修订仍会修改共享原生人格。"}</p>
    <div class="links">${btn("fork","＋ 新建分支",tree.active,active?.versions[0]?.id,"primary")}${active?btn("edit","编辑当前分支",active.id,active.versions[0].id):""}<button type="button" class="ghost" data-tab="reflection">反思审核</button></div>
    </div>
    <div class="section spaced"><h3>成长路径</h3><small>${tree.branches.length} / 8</small></div>
    <div class="growth-list">${paths.map(b=>`<article class="spaced path-row ${b.id===tree.active?"using":""}"><div><b>${esc(b.name)}</b> ${b.id===tree.active?'<span class="pill">使用中</span>':""}
      <small>${b.id?"从「"+esc(b.source)+"」创建 · "+b.versions.length+" 个版本":"在 AstrBot 人格设定中维护"}</small>
      ${b.drift?'<small>原生人格已有修改，此分支仍使用自己的版本。</small>':""}</div>
      <div class="links">${btn("read","查看",b.id,b.versions[0]?.id)}${b.id!==tree.active?btn("switch","切换",b.id):""}${b.id?btn("rename","改名",b.id):""}${b.id&&b.id!==tree.active?btn("delete","删除",b.id,0,"danger"):""}</div></article>`).join("")}</div>
    <small>成长分支隔离人格正文和反思样本。剧情、称呼、记忆仍使用原有设置。切换分支保留聊天记录。</small>
    ${active?`<h3 class="section">当前分支的修订记录</h3><div class="list">${active.versions.map((v,i)=>`<article class="log-line">
        <div class="spaced"><b>${versionLabels[v.via]||"修订"} · #${v.id}</b><small>${fmt(v.ts)} · ${v.size} 字</small></div>
        <p>${esc(v.summary)}</p><div class="links">${btn("read","查看差异",active.id,v.id)}${btn("fork","从此版新建",active.id,v.id)}${i?btn("restore","恢复此版",active.id,v.id):""}</div>
        </article>`).join("")}</div><small>保留创建快照和最近 15 次修订。恢复会生成一个新版本。</small>`:""}`;
}


const relationTitles={active:"手动标注",learned:"角色归纳",candidate:"待确认",auto:"互动",dismissed:"已忽略"};
function graphShell(v){
  const p=v.progress||{}, done=(key)=>p[key]?p[key].join(" / "):"—";
  return `<section class="atlas" aria-label="互动图谱">
    <div class="atlas-head"><div><h3>群成员关系网</h3><small>${esc(v.pid||"跟随当前人格")} · ${v.memberCount||0} 人 · ${v.edgeCount||0} 次互动 · ${v.pairs?.length||0} 组关系</small></div>
    <div class="graph-tools"><input id="netFind" type="search" aria-label="搜索群友或关系" placeholder="昵称、账号或关系">
    <select id="netFilter" aria-label="关系类别"><option value="">全部关系</option><option value="candidate">待确认</option><option value="learned">角色归纳</option><option value="active">手动标注</option><option value="auto">日常互动</option></select></div></div>
    <div class="graph-view" id="graphView"></div>
    <div class="legend"><span>互动</span><span>已确认</span><span>待确认</span><span>角色好感</span>
    <span class="atlas-zoom"><button type="button" aria-label="缩小" id="graphOut">−</button><output id="graphScale">100%</output><button type="button" aria-label="放大" id="graphIn">＋</button>
    <button type="button" class="ghost" id="graphFit">适应画布</button><button type="button" class="ghost" id="graphReset">重置</button></span></div>
    <div id="graphInfo" aria-live="polite"></div>
    </section><div class="atlas-footer"><span>本群历史 · ${done("H")}</span><span>长期记忆 · ${done("M")}</span><small>只随已有对话分批梳理</small></div>`;
}
function bindGraph(v){
  const find=$("#netFind"),filter=$("#netFilter"),canvas=$("#graphView"),info=$("#graphInfo");
  if(!canvas||!canvas.addEventListener)return;
  const all=v.pairs||[],members=new Map(),tags={D:"近期",H:"历史",M:"记忆"};
  for(const m of data.members||[])members.set(m.uid,{name:m.alias||m.name||m.uid,score:m.score,turns:m.turns});
  for(const p of all)for(const [id,name] of [[p.a,p.nameA],[p.b,p.nameB]])if(!members.has(id))members.set(id,{name});
  let focus="",picked="",frame=[0,0,700,380],drag=null,moved=false;
  const coords=new Map(),touches=new Map();
  let positions=new Map();
  const showFrame=()=>{
    canvas.querySelector("svg")?.setAttribute("viewBox",frame.join(" "));
    $("#graphScale").textContent=Math.round(70000/frame[2])+"%";
  };
  const scale=(factor,px=.5,py=.5)=>{
    const width=Math.min(2450,Math.max(140,frame[2]/factor)),height=width*380/700;
    frame=[frame[0]+(frame[2]-width)*px,frame[1]+(frame[3]-height)*py,width,height];
    showFrame();
  };
  const fit=()=>{
    const points=[[350,184],...positions.values()];
    const xs=points.map(p=>p[0]),ys=points.map(p=>p[1]);
    const l=Math.min(...xs),r=Math.max(...xs),top=Math.min(...ys),end=Math.max(...ys);
    const w=Math.max(520,r-l+148,(end-top+108)*700/380);
    frame=[(l+r-w)/2,(top+end-w*380/700)/2-2,w,w*380/700];showFrame();
  };
  const draw=()=>{
    const query=find.value.trim().toLowerCase();
    const rows=all.filter(p=>(!filter.value||p.status===filter.value)&&(!focus||p.a===focus||p.b===focus)&&
      [p.pair,p.nameA,p.nameB,p.label,members.get(p.a)?.name,members.get(p.b)?.name].join(" ").toLowerCase().includes(query));
    const keys=new Set(focus?[focus]:[]);
    for(const p of rows)if(keys.size+Number(!keys.has(p.a))+Number(!keys.has(p.b))<=40){keys.add(p.a);keys.add(p.b)}
    if(!filter.value&&!focus)for(const [id,m] of members)if(keys.size<40&&(m.name+" "+id).toLowerCase().includes(query))keys.add(id);
    const ids=[...keys],loc=new Map(),n=ids.length,lines=[],nodes=[];
    const node=(x,y,name,id="",tone="")=>`<g transform="translate(${x} ${y})" class="point ${tone} ${id&&focus===id?"focused":""}" ${id?`tabindex="0" role="button" data-node="${esc(id)}"`:""}>
      <title>${esc(name)}</title><circle r="${id?19:29}"/><text y="6">${esc(id?[...name][0]:"✧")}</text>
      <text class="node-name" y="${id?37:49}">${esc([...name].slice(0,7).join(""))}</text></g>`;
    ids.forEach((id,i)=>{
      const inner=n>15?Math.max(6,Math.floor(n*.35)):0;
      const ring=i<inner, count=ring?inner:n-inner;
      const a=(count===2?0:-Math.PI/2)+(ring?i:i-inner)*2*Math.PI/count+(ring?.25:0);
      const [x,y]=coords.get(id)||[Math.round(350+(ring?148:278)*Math.cos(a)),Math.round(184+(ring?82:142)*Math.sin(a))];
      loc.set(id,[x,y]);
      const m=members.get(id);
      if(m.score!=null)lines.push(`<line class="bond affinity" x1="350" y1="184" x2="${x}" y2="${y}" stroke-width="${1+m.score/32}"/>`);
      nodes.push(node(x,y,m.name,id,i%3===0?"sky":i%3===1?"mint":"iris"));
    });
    positions=loc;
    for(const p of rows.slice(0,130)){
      if(!loc.has(p.a)||!loc.has(p.b))continue;
      const [x,y]=loc.get(p.a),[X,Y]=loc.get(p.b), path=`M ${x} ${y} Q ${(x+X)/2+(Y-y)*0.14} ${(y+Y)/2+(x-X)*0.14} ${X} ${Y}`;
      lines.push(`<g data-edge="${esc(p.pair)}" tabindex="0" role="button" aria-label="${esc(p.nameA+" 和 "+p.nameB)}"><title>${esc(p.label||"互动 "+p.count+" 次")}</title>
        <path d="${path}" class="hit"/><path d="${path}" class="bond ${esc(p.status)} ${picked===p.pair?"chosen":""}" stroke-width="${Math.min(5,1.5+Math.sqrt(p.count)/2)}"/></g>`);
    }
    canvas.innerHTML=n?`<svg viewBox="0 0 700 380" role="group" aria-label="点击成员聚焦，点击连线查看依据"><ellipse class="orbit" cx="350" cy="184" rx="258" ry="142"/>${lines.join("")}${node(350,184,v.pid||"角色","","self")}${nodes.join("")}</svg>`:
      `<div class="net-empty">${query||filter.value?"没有匹配的成员":"暂无互动连线"}<small>${v.settings.enabled?"群友交流后，可在这里查看联系和依据。":"在下方开启关系网，保存后开始记录。"}</small></div>`;
    showFrame();
    const details=p=>{
      const attrs=`data-pair="${esc(p.pair)}" data-label="${esc(p.label||"")}"`;
      const proof=Object.entries(p.sources||{}).map(([k,c])=>tags[k]+" "+c).join(" · ");
      return `<article class="pair-item ${p.pair===picked?"picked":""}"><div><strong>${esc(p.nameA)} ↔ ${esc(p.nameB)}</strong>
        <span class="relation-badge ${esc(p.status)}">${esc(p.label||relationTitles[p.status])}</span>
        <small>${esc(relationTitles[p.status])} · 提及 ${p.mentions||0} 次 · 引用 ${p.quotes||0} 次 ${proof?" · "+esc(proof):""}</small>
        ${p.proof?.length?`<details class="net-proof"><summary>查看归纳依据 · ${Number(p.votes||0)} 条一致发言</summary>${p.proof.map(x=>`<small>${fmt(x.ts)}　${esc(tags[x.via])} · ${esc(x.from===p.a?p.nameA:x.from===p.b?p.nameB:"本地记忆")} · ${esc(x.label)}</small>`).join("")}</details>`:""}</div>
        <div class="links">${p.status==="candidate"?op("network_accept","采用",attrs,"primary")+op("network_dismiss","忽略",attrs):""}
        ${op("network_label","标注",attrs)}${op("network_delete","移除",attrs,"danger")}</div></article>`;
    };
    const chosen=rows.find(p=>p.pair===picked);
    const m=members.get(focus);
    info.innerHTML=chosen?details(chosen):m?`<b>${esc(m.name)}</b> · ${rows.length} 组关系${m.score==null?"":" · 好感 "+m.score}`:
       `<small>点击成员聚焦，点击连线查看来源。拖动成员调整位置，滚轮或双指缩放。图中最多显示 40 位成员，下方可查全部 ${rows.length} 组关系。</small>`;
    $("#pairList").innerHTML=rows.map(details).join("")||'<div class="empty">没有符合条件的关系。</div>';
  };
  const select=e=>{
    const item=e.target.closest("[data-node],[data-edge]");if(!item)return;
    if(item.dataset.node)focus=focus===item.dataset.node?"":item.dataset.node;
    picked=item.dataset.edge||"";draw();
  };
  const point=e=>[e.clientX,e.clientY];
  const gap=()=>{const [a,b]=[...touches.values()];return Math.max(1,Math.hypot(a[0]-b[0],a[1]-b[1]))};
  canvas.onpointerdown=e=>{
    if(e.button!==0||!canvas.querySelector("svg"))return;
    touches.set(e.pointerId,point(e));
    if(touches.size===2){drag={pinch:gap()};moved=true;return}
    const item=e.target.closest("[data-node]");
    const id=item?.dataset.node,rect=canvas.querySelector("svg").getBoundingClientRect();
    moved=false;
    drag={x:e.clientX,y:e.clientY,frame:[...frame],id,start:positions.get(id),units:Math.max(frame[2]/rect.width,frame[3]/rect.height)};
  };
  canvas.onpointermove=e=>{
    if(!drag||!touches.has(e.pointerId))return;
    touches.set(e.pointerId,point(e));
    if(touches.size>=2){const d=gap();if(drag.pinch)scale(d/drag.pinch);drag.pinch=d;return}
    if(drag.pinch)return;
    const dx=e.clientX-drag.x,dy=e.clientY-drag.y;
    if(!moved&&Math.hypot(dx,dy)<4)return;
    if(!moved)canvas.setPointerCapture(e.pointerId);
    moved=true;
    if(drag.id&&drag.start){
      coords.set(drag.id,[drag.start[0]+dx*drag.units,drag.start[1]+dy*drag.units]);draw();
    }else{
      frame=[drag.frame[0]-dx*drag.units,drag.frame[1]-dy*drag.units,...drag.frame.slice(2)];showFrame();
    }
  };
  canvas.onpointerup=canvas.onpointercancel=e=>{touches.delete(e.pointerId);if(!touches.size)drag=null};
  canvas.addEventListener("wheel",e=>{
    if(!positions.size)return;
    e.preventDefault();const rect=canvas.getBoundingClientRect();
    scale(e.deltaY<0?1.17:1/1.17,(e.clientX-rect.left)/rect.width,(e.clientY-rect.top)/rect.height);
  },{passive:false});
  canvas.onclick=e=>{if(!moved)select(e);moved=false};
  $("#graphIn").onclick=()=>scale(1.25);
  $("#graphOut").onclick=()=>scale(.8);
  $("#graphFit").onclick=fit;
  canvas.onkeydown=e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();select(e)}};
  find.oninput=filter.onchange=()=>{focus=picked="";draw()};
  $("#graphReset").onclick=()=>{find.value=filter.value=focus=picked="";coords.clear();frame=[0,0,700,380];draw()};
  draw();
}
function habitsPanel(){
  const view=data.personal;
  if(!view?.pid)return '<small>绑定人格或完成一次普通对话后可管理相处偏好。</small>';
  const labels={fixed:"手动固定",explicit:"本人明确",learned:"多次印证",infer:"待印证"};
  return `<div class="section spaced"><h3>个性化相处方式 · ${view.people.length} 人</h3>${op("personal_set","添加偏好")}</div>
    <small>手动固定优先。暂停会停止参考和学习，遗忘会清除这个人的全部相处偏好。只在当前会话与人格内使用。</small>
    <div class="habits">${view.people.map(person=>{
      const attrs=`data-uid="${esc(person.uid)}"`;
      return `<details class="habit"><summary>${esc(person.name||person.uid)} <span class="pill">${person.paused?"已暂停":Object.keys(person.active).length+" 已采用 · "+Object.keys(person.pending).length+" 待印证"}</span></summary>
      ${["active","pending"].flatMap(key=>Object.entries(person[key]).map(([area,x])=>{
        const ident=attrs+` data-area="${esc(area)}"`;
        return `<div class="pair-item"><div><small>${esc(view.areas[area])} · ${labels[x.kind]}${x.count?" · "+x.count+" 条依据":""}</small>${esc(x.text)}</div><div class="links">${key==="pending"?op("personal_accept","采用",ident)+op("personal_dismiss","忽略",ident):op("personal_set","修改",ident)+op("personal_remove","移除",ident)}</div></div>`;
      })).join("")}
      <div class="links">${op("personal_pause",person.paused?"恢复":"暂停",attrs)}${op("personal_forget","遗忘此人偏好",attrs,"danger")}</div></details>`
    }).join("")}</div>`;
}
async function habitAction(b){
  const v=data.personal,r=current(),{uid,area}=b.dataset,operation=b.dataset.op.split("_")[1];
  const body={action:"personal",operation,rev:data.rev,pid:v.pid,version:v.rev,uid,area};
  if(operation==="set"){
    const prev=v.people.find(x=>x.uid===uid)?.active?.[area];
    dialog("固定相处偏好",`<form class="habit-form"><label>成员 QQ 号<input name="uid" required inputmode="numeric" pattern="[1-9][0-9]{3,18}" value="${esc(uid||(r.kind==="private"?r.peer:""))}" ${uid||r.kind==="private"?"readonly":""}></label>
      <label>方面<select name="area">${Object.entries(v.areas).map(([k,name])=>`<option value="${esc(k)}" ${k===area?"selected":""}>${esc(name)}</option>`).join("")}</select></label>
      <label>偏好<textarea name="value" required minlength="2" maxlength="80" placeholder="例如 讨论技术问题时先给结论，再解释原理">${esc(prev?.text||"")}</textarea></label>
      <small>固定后角色不会自动覆盖。只影响与该成员的相处方式。</small><button class="primary" type="submit">保存并固定</button></form>`);
    modal.querySelector("form").onsubmit=e=>{e.preventDefault();const f=e.target.elements;save({...body,uid:f.uid.value,area:f.area.value,text:f.namedItem("value").value})};
    return;
  }
  if(operation==="forget"&&!await confirmChange("遗忘这位成员的全部相处偏好？其他长期记忆不受影响。"))return;
  return save(body);
}

function socialForm(section){
  const view=data[section],s=view.settings;
  const btn=(...args)=>socialButton(section,...args);
  const toggle=(k,label,help)=>`<label class="row"><span><b>${label}</b><small>${help}</small></span><input type="checkbox" role="switch" name="${k}" ${s[k]?"checked":""}></label>`;
  const field=(k,name,lo=null,hi=null)=>`<label class="social-field"><span>${name}</span><input name="${k}" type="${lo===null?"time":"number"}" value="${esc(s[k])}" required ${lo===null?"":'min="'+lo+'" max="'+hi+'" step="1"'}></label>`;
  const footer=`<div class="actions spaced"><small id="dirty">设置仅对当前会话生效</small><div class="act"><button type="button" data-do="revert">还原</button><button type="submit" class="primary">保存设置</button></div></div>`;
  if(section==="network"){
    const pairs=view.pairs||[];
    return `${graphShell(view)}
      <form id="socialForm"><div class="section spaced"><h3>学习与参考</h3><span class="pill">${s.enabled?"已开启":"已关闭"}</span></div>
      ${toggle("enabled","启用群成员关系网","按群与人格记录互动，优先回看 90 天内最近的发言。双方多次印证后才会自动采用。")}
      ${toggle("history","分批梳理已有记录","每轮最多 24 条当前人格的本群文字或剧情存档和 8 条本群记忆，需要开启相应功能。会增加模型输入。")}
      ${toggle("hints","向角色提供关系参考","仅提供当前活跃群友的互动背景，不用于授权或推测隐私。")}
      <div class="social-grid"><label class="social-field"><span>使用模式</span><select name="mode">
        <option value="auto" ${s.mode==="auto"?"selected":""}>多次印证后自动采用</option>
        <option value="review" ${s.mode==="review"?"selected":""}>归纳候选，手动确认</option>
        <option value="off" ${s.mode==="off"?"selected":""}>暂停记录与参考</option>
      </select></label>${field("max_hints","每次最多参考关系数",1,8)}</div>${footer}</form>
      <div class="section spaced"><h3>全部关系 · ${pairs.length}</h3><div class="links">${op("network_add","添加关系")}${op("network_clear","清空关系网","","danger")}</div></div>
      <div class="list pair-list" id="pairList"></div>`;
  }
  if(section==="culture"){
    const items=view.terms;
    return `${stats([["新样本",view.samples+" / "+s.every],["参与群友",view.authors+" 人"],["待审核",items.filter(x=>!x.active).length+" 条"]])}
      <form id="socialForm"><div class="section spaced"><h3>本群的表达习惯</h3><span class="pill">${s.enabled?"已开启":"已关闭"}</span></div>
      ${toggle("enabled","启用群聊梗文化","只有本群使用已启用的词条，其他群和私聊看不到。")}
      ${toggle("learn","从新发言中学习","使用最近两小时内的新纯文字样本，提交给会话模型。关闭后可只使用手动词库。")}
      ${toggle("auto","高频梗自动启用","至少 3 人、4 次、2 种语境，且满足下方门槛。其他词条由你审核。")}
      <div class="social-grid">${field("every","每多少条样本学习",6,150)}${field("gap","自动学习最短间隔（分钟）",5,1440)}
      ${field("people","最少不同发言人",2,10)}${field("min_hits","最少出现次数",2,30)}
      ${field("max_hints","每次最多参考词条",1,8)}${field("retention","未设常驻的词条保留天数",1,365)}</div>${footer}</form>
      <div class="section spaced"><h3>本群词库 · ${items.length} / 80</h3>
      <div class="links">${btn("learn",view.learning?"学习中…":"立即提取候选")}${btn("add","手动添加")}</div></div>
      <small>上次学习 · ${fmt(view.last)} · 已忽略 ${view.ignored} 个短语。刷新查看新候选。</small>
      <div class="links" id="termFilters"><button data-term-list="all" class="primary">全部</button><button data-term-list="pending">待审核</button><button data-term-list="active">已启用</button></div>
      <div class="list">${items.map(x=>`<article class="log-line" data-term-state="${x.active?"active":"pending"}">
        <div class="spaced"><b>${esc(x.term)} ${x.pinned?"· 常驻":""}</b><span class="pill">${x.active?"已启用":"待审核"}</span></div>
        <p>${esc(x.meaning)}</p>${x.usage?`<small>适用场景 · ${esc(x.usage)}</small>`:""}
        <small>${x.hits?x.hits+" 次 · 至少 "+x.people+" 人":"手动添加"} · ${fmt(x.ts)}</small>
        <div class="links">${x.active?btn("hold","停用",x.id):btn("accept","审核启用",x.id,0,"primary")}${btn("edit","编辑",x.id)}${btn("pin",x.pinned?"取消常驻":"设为常驻",x.id)}${btn("delete","删除并忽略",x.id,0,"danger")}</div></article>`).join("")}
        <small id="noTerms" ${items.length?"hidden":""}>暂无匹配词条，可手动添加或等待本群讨论。</small></div>
        <div class="links">${btn("clear","清空本群词库",0,0,"danger")}</div>`;
  }
  const time=v=>v?new Date((v+3600*data.runtime.timezone)*1000).toLocaleString("zh-CN",{timeZone:"UTC",month:"numeric",day:"numeric",hour:"2-digit",minute:"2-digit",hour12:false}):"暂无";
  return `<div class="hero"><div class="spaced"><h3>${esc(view.status)}</h3><span class="pill">${s.enabled?"计划已开启":"计划关闭"}</span></div>
    <p>${esc(view.result||"暂无发送记录")} · 上次收到好友消息 ${time(view.incoming)}</p>
    <div class="links">${btn("preview","预览一句 · 不发送")}${btn("gate",view.paused?"解除本账号暂停":"暂停本账号全部主动私聊",0,0,view.paused?"ghost":"danger")}</div></div>
    ${stats([["今日已尝试",view.count+" / "+s.daily_limit],["上次主动联系",time(view.last_sent)],["下次判断",view.due?time(view.due):"未安排"]])}
    <form id="socialForm"><h3 class="section">联系计划</h3>
    ${toggle("enabled","允许主动私聊","仅对当前好友生效。对方没回复时不追发，协议端未确认时不重发。")}
    <div class="social-grid"><label class="social-field"><span>触发方式</span><select name="mode"><option value="idle" ${s.mode==="idle"?"selected":""}>安静一段时间后</option><option value="daily" ${s.mode==="daily"?"selected":""}>每天指定时间</option></select></label>
    ${field("daily_at","每天联系时间")}${field("idle_min","最短安静时间（分钟）",5,10080)}${field("idle_max","最长安静时间（分钟）",5,10080)}
    ${field("quiet_start","免打扰开始")}${field("quiet_end","免打扰结束")}${field("cooldown","最短联系间隔（分钟）",30,10080)}${field("daily_limit","每日最多尝试次数",1,3)}</div>
    ${toggle("use_context","参考最近私聊","参考开启后最多 4 轮近期问答和最近主动开场，内存保留 24 小时，不读取群聊。")}
    <label class="stack">话题与语气偏好（可选）<textarea name="topic" rows="2" maxlength="240" placeholder="例如，聊聊最近一起看过的电影。">${esc(s.topic)}</textarea></label>
    <div class="note">时间按插件时区 UTC${data.runtime.timezone>=0?"+":""}${data.runtime.timezone} 计算。免打扰起止相同表示全天允许，指定时间错过 15 分钟后不补发。保存后重新计时。</div>
    <small>好友可用「lumina 主动私聊 关」暂停，只有本人发「lumina 主动私聊 恢复」可解除。请在命令前加上 AstrBot 唤醒前缀。</small>
    ${footer}</form>`;
}

function renderSocial(){
  $("#content").innerHTML=tab==="growth"?growthPanel():socialForm(tab);
  const form=$("#socialForm");
  if(!form)return;
  const section=tab,view=data[section],room=current();
  const update=()=>{
    if(section!=="outreach")return;
    const daily=form.elements.mode.value==="daily";
    for(const k of ["idle_min","idle_max","daily_at"]){
      const el=form.elements[k];
      el.disabled=k==="daily_at"?!daily:daily;
      el.closest("label").hidden=el.disabled;
    }
    form.elements.mode.closest("label").classList.toggle("full",!daily);
  };
  update();
  form.oninput=()=>{dirty=true;$("#dirty").textContent="有未保存的修改";update()};
  if(section==="network")bindGraph(view);
  if(section==="outreach")form.elements.mode.onchange=update;
  if(section==="culture"){
    $("#termFilters").onclick=e=>{
      const state=e.target.dataset.termList;
      if(!state)return;
      for(const b of $("#termFilters").querySelectorAll("button")) b.classList.toggle("primary",b.dataset.termList===state);
      let count=0;
      for(const row of document.querySelectorAll("[data-term-state]")){
        row.hidden=state!=="all"&&row.dataset.termState!==state;
        if(!row.hidden)count++;
      }
      $("#noTerms").hidden=count>0;
    };
  }
  form.onsubmit=async e=>{
    e.preventDefault();
    if(busy)return;
    const settings={...view.settings};
    for(const n of form.elements)if(n.name&&!n.disabled)settings[n.name]=n.type==="checkbox"?n.checked:n.type==="number"?Number(n.value):n.value.trim();
    if(section==="culture"&&settings.enabled&&settings.learn&&(!view.settings.enabled||!view.settings.learn||settings.auto&&!view.settings.auto)
        &&!await confirmChange("允许把本群后续的纯文字样本提交给会话模型学习？可能产生费用。"+(settings.auto?"符合条件的高频词条会自动启用。":"候选需你确认才会启用。")))return;
    if(section==="outreach"&&settings.enabled&&!await confirmChange(`允许机器人 ${room.bot} 按计划向好友 ${roomName(room)}（${room.peer}）发送真实 QQ 私聊？未获回复时不追发。`))return;
    if(section==="network"&&settings.history&&!view.settings.history&&!await confirmChange("将本群当前人格的本地存档与长期记忆分批交给当前模型归纳关系？"))return;
    await save({action:section,operation:"settings",rev:data.rev,policy_rev:view.rev,settings,peer:room.peer,bot:room.bot,confirm:true,...(section==="network"?{version:view.version,pid:view.pid}:{})});
  };
}

async function socialAction(b){
  const [action,operation]=b.dataset.op.split("_");
  const view=data[action]||{},room=current();
  const id=Number(b.dataset.id||0),version=Number(b.dataset.version||0);
  const body={action,operation,id,version,rev:data.rev,policy_rev:view.rev};
  if(action==="growth")Object.assign(body,{pid:view.pid,original:view.original});
  const send=extra=>save({...body,...extra});
  const get=async(operation=body.operation)=>{
    busyMode(true);
    try{return await bridge.apiPost("update",{scope:data.selected,...body,operation})}
    catch(e){notice(e.message||"读取失败");return null}
    finally{busyMode(false)}
  };
  if(action==="network"){
    const context={pid:view.pid,version:view.version,policy_rev:view.rev};
    if(operation==="add"){
      dialog("添加群友关系",`<form class="habit-form"><label>成员一 QQ 号<input name="left" inputmode="numeric" required pattern="[1-9][0-9]{3,18}"></label>
      <label>成员二 QQ 号<input name="right" inputmode="numeric" required pattern="[1-9][0-9]{3,18}"></label>
      <label>关系备注<input name="label" required maxlength="18" placeholder="一起拍照"></label>
      <button type="submit" class="primary">确认标注</button></form>`);
      modal.querySelector("form").onsubmit=e=>{
        e.preventDefault();
        const f=e.target.elements;
        send({...context,operation:"label",pair:[f.left.value,f.right.value].sort().join(":"),label:f.label.value.trim()})
      };return;
    }
    if(operation==="accept")return send({...context,operation:"label",pair:b.dataset.pair,label:b.dataset.label});
    if(operation==="dismiss")return send({...context,pair:b.dataset.pair});
    if(operation==="label"){
      const pair=b.dataset.pair||"";
      const presets=["一起玩游戏","互相打趣","互相帮忙","交流爱好","相约活动","一起协作"];
      dialog("编辑成员关系备注",`<form><label>关系备注（留空清除，限 18 字）<input name="value" maxlength="18" value="${esc(b.dataset.label||"")}" placeholder="例如 一起玩游戏"></label>
        <div class="links">${presets.map(t=>`<button type="button" class="ghost" data-quick-tag="${t}">${t}</button>`).join("")}</div>
        <div class="act"><button type="button" data-do="close">取消</button><button type="submit" class="primary">确认</button></div></form>`);
      modal.querySelectorAll("[data-quick-tag]").forEach(btn=>btn.onclick=()=>{modal.querySelector("input[name=value]").value=btn.dataset.quickTag});
      modal.querySelector("form").onsubmit=e=>{e.preventDefault();save({...context,action:"network",operation:"label",rev:data.rev,pair,label:e.target.elements.namedItem("value").value.trim()})};
      return;
    }
    if(operation==="delete"){
      if(await confirmChange("移除该组成员关系及互动统计？"))return save({...context,action:"network",operation:"delete_pair",rev:data.rev,pair:b.dataset.pair||""});
      return;
    }
    if(operation==="clear"){
      if(await confirmChange("清空本群当前人格的关系网统计和备注？此操作无法恢复。"))return save({...context,action:"network",operation:"clear",rev:data.rev});
      return;
    }
    return;
  }
  if(action==="friends"){
    const fr=data.friends||{rev:0,settings:{enabled:false},items:[]};
    const reqId=b.dataset.req||"";
    if(operation==="toggle"){
      const next=!fr.settings?.enabled;
      const scope=data.selected,rev=data.rev;
      if(!await confirmChange(next?"开启当前会话主动交友？发送申请仍需逐条核对并确认。":"关闭当前会话主动交友，同时取消这里所有尚未提交的手动及角色提议？来访好友审核、免打扰和待核对记录不受影响。"))return;
      if(data.selected!==scope||data.rev!==rev||data.friends?.rev!==fr.rev)return notice("会话已变化，请刷新核对。");
      return save({action:"friends",operation:"settings",rev:data.rev,policy_rev:fr.rev,settings:{enabled:next}});
    }
    if(operation==="diagnose"){
      const res=await get("diagnose");
      if(res?.message)notice(res.message);
      return;
    }
    if(operation==="nominate"){
      dialog("提名联系人",`<form><label>目标 QQ 号<input name="target" required pattern="[1-9][0-9]{4,11}" inputmode="numeric" placeholder="输入纯数字 QQ 号"></label>
        <label>对方称呼（可选）<input name="targetName" maxlength="32" placeholder="方便核对"></label>
        <label>好友验证语（可选，限 60 字）<input name="note" maxlength="60" placeholder="例如 群里常一起聊天的朋友~"></label>
        <small>提交后仅创建待审提议，不会立即发送申请。</small>
        <div class="act"><button type="button" data-do="close">取消</button><button type="submit" class="primary">创建待审提议</button></div></form>`);
      modal.querySelector("form").onsubmit=e=>{
        e.preventDefault();
        const f=e.target.elements;
        save({action:"friends",operation:"nominate",rev:data.rev,target:f.target.value.trim(),targetName:f.targetName.value.trim(),note:f.note.value.trim()});
      };
      return;
    }
    if(operation==="inspect"){
      return save({action:"friends",operation:"inspect",rev:data.rev,id:reqId});
    }
    if(operation==="cancel"){
      if(await confirmChange("取消这条主动交友提议？"))return save({action:"friends",operation:"cancel",rev:data.rev,id:reqId});
      return;
    }
    if(operation==="draft"||operation==="approve"){
      const item=fr.items.find(x=>x.id===reqId);
      if(!item)return notice("提议已更新，请刷新。");
      const qs=item.questions||[],sid=data.selected;
      let draft;
      if(operation==="draft"){
        if(!await confirmChange("用本会话人格和与对方有关的材料生成逐题拟答？仅供预览，不会填写或发送。"))return;
        body.id=reqId;
        draft=await get();
        if(!draft)return;
        if(draft.id!==reqId||data.selected!==sid||JSON.stringify(draft.questions)!==JSON.stringify(qs)||draft.answers?.length!==qs.length)return notice("验证信息已变化，请刷新。");
      }
      dialog(draft?"核对角色拟答":"核对好友申请",`<form>
        <p class="note">目标：${esc(item?.targetName||item?.target||"")}（${esc(item?.target||"")}）${item?.settingLabel?" · "+esc(item.settingLabel):""}</p>
        <label>验证语（限 60 字）<input name="note" maxlength="60" value="${esc(item?.note||"")}"></label>
        ${qs.map((q,i)=>`<label>验证问题 ${i+1}：${esc(q)}<input name="ans_${i}" required maxlength="60" value="${esc(draft?.answers[i]||"")}" placeholder="填写回答"></label>`).join("")}
        ${draft?.evidence?.length?`<div class="note">${draft.evidence.map((e,i)=>`<small>第 ${i+1} 题 · ${esc(e.source)}（${esc(e.ref)}）</small>`).join("")}</div>`:""}
        <small>确认后单次提交。免验证账号可能直接成为好友，遇风控或超时停止且不自动重试。</small>
        <div class="act"><button type="button" data-do="close">取消</button><button type="submit" class="primary">确认发送申请</button></div></form>`);
      modal.querySelector("form").onsubmit=e=>{
        e.preventDefault();
        const f=e.target.elements;
        const answers=qs.map((_,i)=>f["ans_"+i].value.trim());
        save({action:"friends",operation:"approve",rev:data.rev,id:reqId,target:item.target,policy_rev:fr.rev,settingType:item.settingType,note:f.note.value.trim(),questions:qs,answers:qs.length?answers:undefined,confirm:true});
      };
      return;
    }
    return;
  }
  if(action==="inbound"){
    const scope=data.selected,rev=data.rev,bot=view.bot;
    const reqId=b.dataset.req||"",item=view.items?.find(x=>x.id===reqId);
    if(!bot||operation!=="clear"&&item?.status!=="pending")return notice("申请已更新，请刷新。");
    const submit=(remark="")=>{
      if(data.selected!==scope||data.rev!==rev||data.inbound?.bot!==bot||data.inbound!==view)return notice("会话或申请已变化，请刷新。");
      return save({action,operation,scope,rev,bot,confirm:true,id:reqId,target:item?.userId,remark});
    };
    if(operation==="clear"){
      if(await confirmChange("清理本账号已处理、已忽略和已过期的申请记录？待审与待核对记录会保留。"))return submit();
      return;
    }
    const applicant=(item.nickname||"申请人")+"（"+item.userId+"）";
    if(operation==="approve"){
      dialog("通过好友申请",`<form><p class="report">使用账号 ${esc(bot)} 通过 ${esc(applicant)} 的申请</p>
        <label>好友备注（可选，限 24 字）<input name="remark" maxlength="24" value="${esc(item.suggestedRemark||"")}" placeholder="留空不修改备注"></label>
        <small>确认后将向 QQ 提交一次。若未收到明确回执，请到 QQ 核对。</small>
        <div class="act"><button type="button" data-do="close">取消</button><button type="submit" class="primary">确认通过</button></div></form>`);
      modal.querySelector("form").onsubmit=e=>{
        e.preventDefault();
        submit(e.target.elements.remark.value.trim());
      };
      return;
    }
    if(operation==="reject"&&await confirmChange("使用账号 "+bot+" 拒绝 "+applicant+" 的好友申请？"))return submit();
    if(operation==="dismiss"&&await confirmChange("仅在面板忽略 "+applicant+" 的申请？不会通过或拒绝。"))return submit();
    return;
  }
  if(action==="growth"){
    const path=view.branches.find(x=>x.id===id);
    if(operation==="fork"||operation==="rename"){
      const fork=operation==="fork";
      dialog(fork?"新建成长分支":"修改分支名称",`<form><p class="note">${fork?"从「"+esc(path?.name||view.pid)+"」"+(version?"版本 #"+version:"")+"创建独立快照并切换。":"只修改分支名称，保留各个历史版本。"}</p>
        <label>分支名称<input name="title" value="${fork?"":esc(path.name)}" placeholder="例如 周末茶话会" required maxlength="32"></label>
        <div class="act"><button class="primary">${fork?"创建并切换":"保存"}</button></div></form>`);
      modal.querySelector("form").onsubmit=e=>{e.preventDefault();send({name:e.target.elements.namedItem("title").value.trim(),confirm:true})};
      return;
    }
    if(operation==="read"||operation==="edit"){
      const result=(await get("read"))?.version;
      if(!result)return;
      if(operation==="read"){
        dialog(path?path.name+" · #"+version:"原生人格 · "+view.pid,`
          ${path?`<h3>与当前原生人格对比</h3><pre>${esc(result.diff||"内容相同")}</pre>`:""}
          <details ${path?"":"open"}><summary>完整正文</summary><pre>${esc(result.body)}</pre></details>
          <div class="links">${socialButton("growth","fork","从此版新建",id,version,"primary")}</div>`);
      }else{
        dialog("手动修订 · "+path.name,`<form>
          <label>分支正文<textarea name="body" maxlength="32000" rows="12" required>${esc(result.body)}</textarea></label>
          <label>修订说明（可选）<input maxlength="140" name="memo"></label>
          <small>本会话立即生效，保留历史版本，原生人格不变。</small>
          <div class="act"><button class="primary">保存新版本</button></div></form>`);
        modal.querySelector("form").onsubmit=async e=>{
          e.preventDefault();const f=e.target.elements;
          if(await confirmChange("只更新此会话的成长分支，确认保存新版本？"))await send({text:f.body.value,summary:f.memo.value,confirm:true});
        };
      }
      return;
    }
    const questions={switch:"切换到「"+(path?.name||"原生人格")+"」？聊天记录会保留。",restore:"将历史版本 #"+version+" 恢复为当前分支的新版本？",delete:"永久删除「"+path?.name+"」和它的修订记录？"};
    if(questions[operation]&&await confirmChange(questions[operation]))await send({confirm:true});
    return;
  }
  if(action==="culture"){
    if(operation==="edit"||operation==="add"){
      const term=view.terms.find(x=>x.id===id);
      dialog(term?"编辑群梗":"手动添加群梗",`<form>
        <label>词条<input name="term" minlength="2" maxlength="24" required value="${esc(term?.term)}"></label>
        <label>本群含义<textarea name="meaning" minlength="2" maxlength="120" rows="3" required>${esc(term?.meaning)}</textarea></label>
        <label>适用场景（可选）<input name="usage" maxlength="80" value="${esc(term?.usage)}"></label>
        <small>${term?"保存后保留审核状态。":"手动添加后直接启用并常驻，仅供本群使用。"}</small>
        <div class="act"><button class="primary">保存词条</button></div></form>`);
      modal.querySelector("form").onsubmit=e=>{e.preventDefault();send({fields:Object.fromEntries(new FormData(e.target))})};
      return;
    }
    const questions={learn:"将当前临时样本提交给所选模型学习？可能发生费用，不会发群消息。",clear:"清空本群词库、临时样本和忽略列表？此操作无法恢复。",delete:"删除并阻止再次自动收录该词？可通过手动添加恢复。"};
    if(questions[operation]&&!await confirmChange(questions[operation]))return;
    return send({confirm:true});
  }
  if(operation==="preview"){
    if(!await confirmChange("使用已保存的话题偏好和会话模型生成一次预览？可能计费，不会发送到 QQ。"))return;
    body.confirm=true;
    const result=await get();
    if(result)dialog("主动私聊预览",`<p class="note report">${esc(result.opening||result.reason)}</p><small>参考 ${result.pairs} 轮近期私聊，仅在面板显示，不修改计划。</small>`);
  }else if(operation==="gate"){
    if(await confirmChange(view.paused?`解除机器人 ${room.bot} 的全局暂停？到期的计划可能向好友发送真实私聊。`:`暂停机器人 ${room.bot} 的全部主动私聊？日常对话和审核通知不受影响。`))
      await send({bot:room.bot,gate_rev:view.gate_rev,paused:!view.paused,confirm:true});
  }
}

async function operate(b){
  const key=b.dataset.op,id=Number(b.dataset.id||0),s=data.settings;
  const base={rev:data.rev};
  if(dirty)return notice("请先保存或还原本页设置。");
  if(key==="library_list")return showLibrary(data.notebook.sources[id]);
  if(key==="persona_book")return showBook();
  if(key==="remove_session"){
    const label=roomName(current());
    if(!data.deletionToken||!await confirmChange("永久删除 Lumina 在「"+label+"」的本地会话数据？会移除所有人格在此会话的记录。QQ、AstrBot 原生记录、外部副本、免打扰和防重复状态保留。此操作无法撤销。"))return;
    return save({...base,action:key,confirm:true,token:data.deletionToken});
  }
  if(key==="native_cleanup"){
    const j=data.journal;
    if(j.native?.cleanup&&j.native.retired&&await confirmChange("将调用已配置的 CLI 删除 "+j.native.retired+" 个已淘汰且无其他绑定的外部会话副本。此操作无法撤销。"))return save({...base,action:key,pid:j.pid,preview:j.native.preview,confirm:true});
    return;
  }
  if(key==="folder_sync"){
    if(await confirmChange("同步分类文件夹？会添加新收藏、调整目录分类，取消已移除原图的自动收藏。不会删除磁盘文件。"))return save({...base,action:key,confirm:true});
    return;
  }
  if(["native_clear","folder_import","folder_export","gpt_probe"].includes(key)){
    const ask={native_clear:"解除当前会话此人格的原生续聊绑定？下轮将从已送达的剧情重建。",folder_import:"从本会话目录导入图片为收藏？可能按容量上限淘汰未收藏图片。",folder_export:"将收藏的原图按分类保存到插件数据目录？文件将独立保留。",gpt_probe:"使用已保存的 GPT 兼容通道做一次请求？可能消耗额度。"};
    if(await confirmChange(ask[key]))return save({...base,action:key,confirm:true,pid:data.journal?.pid,version:data.journal?.native?.version});
    return;
  }
  if(key==="clear_speech"){
    if(await confirmChange("清空本群当前人格的独立文字存档？原有剧情分支和长期记忆保留。"))return save({action:"clear_speech",rev:data.rev,pid:data.personal?.pid||""});
    return;
  }
  if(key.startsWith("personal_"))return habitAction(b);
  if(/^(growth|culture|outreach|network|inbound|friends)_/.test(key))return socialAction(b);
  const item=data.journal||{},n=data.notebook||{};
  const scene={...base,action:"scene",id,operation:key,pid:item.pid,token:[item.active,item.rev]};
  const memo={...base,action:key,pid:n.pid,note_rev:n.rev};
  const submit=value=>save({...scene,value});
  if(key==="send_regeneration"){
    const p=data.journal?.ready,r=current(),scope=data.selected,rev=data.rev;
    if(!p||r.kind!=="private"||p.peer!==r.peer)return notice("请刷新后核对预览。");
    if(!await confirmChange("向「"+roomName(r)+"」（"+p.peer+"）发送以下完整文字？将真实投递一次。\n\n"+p.text))return;
    if(data.selected!==scope||data.rev!==rev||data.journal?.ready?.ticket!==p.ticket)return notice("预览已失效。");
    return save({scope,rev,action:key,ticket:p.ticket,peer:p.peer,text:p.text,confirm:true});
  }
  if(key==="private_test"){
    const peer=current().peer;
    return inputDialog("测试 QQ 私聊","发给当前好友 "+peer+" 的测试文字","Lumina 私聊通道测试",async value=>{
      if(await confirmChange("确认向 QQ "+peer+" 发送以下真实私信？\n"+value))return save({...base,action:key,confirm:true,peer,text:value});
    },true);
  }
  if(key==="download_clip"){
    const clip=data.clips.find(c=>c.id===id);
    if(clip)return readDetail({action:key,id,item_rev:clip.rev});
    return;
  }
  if(key==="upload_clip"){
    dialog("导入本地表情",`<form><label>分类名称<input name="category" required maxlength="48" placeholder="例如 开心"></label>
      <label>选择图片<input name="image" type="file" required accept="image/jpeg,image/gif,image/webp,image/png"></label>
      <small>每张最多 8 MiB。保留原图，直接加入当前会话收藏。不会上传到模型。</small>
      <div class="act"><button type="submit" class="primary">导入收藏</button></div></form>`);
    modal.querySelector("form").onsubmit=async e=>{
      e.preventDefault();
      const f=e.target.elements,file=f.image.files[0],name=f.category.value.trim();
      if(!name||!file||file.size>8388608){modal.querySelector(".error").textContent="请填写分类名称并选择 8 MiB 以内的图片。";return}
      const reader=new FileReader();
      reader.onerror=()=>modal.querySelector(".error").textContent="未能读取文件";
      reader.onload=()=>save({...base,action:key,name,image:reader.result.split(",")[1]});
      reader.readAsDataURL(file);
    };
    return;
  }
  if(key==="notes_edit"){
    const record=n.notes[id];
    if(!record)return;
    dialog("编辑"+record.kind,`<form><label>当前内容<textarea name="body" maxlength="${record.kind==="摘要"?800:300}" required>${esc(record.body)}</textarea></label>
      <small>${record.shared?"此条可在获准的会话间共享。":"此条未共享。"}所属对象保持不变。</small>
      <div class="act"><button type="button" class="danger" id="dropNote">删除</button><button class="primary" type="submit">保存修改</button></div></form>`);
    modal.querySelector("form").onsubmit=e=>{e.preventDefault();save({...memo,value:{index:id,text:e.target.elements.body.value}})};
    $("#dropNote").onclick=async()=>{if(await confirmChange("永久删除该条记忆并清理旧版本？"))save({...memo,value:{index:id,delete:true}})};
    return;
  }
  if(key==="export"){
    if(await confirmChange("导出本分支的文字对话和人格名称？文件会包含私人聊天内容。"))return readDetail(scene);
    return;
  }
  if(key==="import"){
    dialog("导入剧情存档",`<form><p class="note">请选择 Lumina 或兼容 RP 面板导出的分支 JSON。只读取 userText 和 assistantText，将成为当前人格下的新分支。</p>
       <label>选择文件<input type="file" required name="branch" accept="application/json,.json"></label>
       <div class="act"><button class="primary" type="submit">预览并导入</button></div></form>`);
    modal.querySelector("form").onsubmit=async e=>{
      e.preventDefault();
      const file=e.target.elements.branch.files[0];
      try{
        if(!file||file.size>8*1024*1024)throw Error("请选择 8 MiB 以内的存档。");
        const obj=JSON.parse((await file.text()).replace(/^\uFEFF/,""));
        if(!Array.isArray(obj.turns)||!obj.turns.length)throw Error("未找到对话记录。");
        if(await confirmChange(`将「${String(obj.name||"未命名").slice(0,48)}」的 ${obj.turns.length} 轮内容导入「${item.pid}」并切换到该分支？请只导入可信文件。`))submit({name:obj.name,turns:obj.turns.map(x=>({userText:x.userText,assistantText:x.assistantText}))});
      }catch(err){modal.querySelector(".error").textContent=err.message}
    };
    return;
  }
  if(key==="draw_probe")return save({...base,action:key});
  if(key==="view")return readDetail({...scene,before:Number(b.dataset.before||0)});
  if(key==="try_segments")return inputDialog("分段测试","输入需要试切的回复","今天好开心。要一起出去吗？",text=>readDetail({...base,action:key,text}),true);
  if(key==="fork"||key==="rename")return inputDialog("分支名称","最多 48 字",item.scenes?.find(x=>x.id===id)?.title||"",submit);
  if(key==="undo")return inputDialog("对话回退","回退几轮？原文将保留在旧分支。","1",submit);
  if(key==="notes_save")return inputDialog("编辑摘要","保留重要事实与共同经历",n.notes.find(x=>x.kind==="摘要")?.body||"",value=>save({...memo,value}),true);
  if(key==="notes_forget")return inputDialog("忘记指定内容","输入关键词或 QQ 号。清除旧版本并持续阻止自动重新学习，原剧情档案保留。","",value=>save({...memo,value}));
  if(key==="draft")return inputDialog("反馈并生成草稿","写下希望保留或修改的部分。生成后旧编号失效，不会直接写入。","保留原有风格，只微调表达。",feedback=>save({...base,action:"draft",code:b.dataset.code,feedback}),true);
  const confirm={
    test_notification:"向已配置的审核管理员发送一条真实 QQ 测试私信？不会发送群消息、生成申请或修改人格。",
    clear_buffer:"清空本会话的旁听内容并停止当前判断？",clear_visuals:"清空画面识别缓存？收藏会保留。",
    force_idle:"将调用模型，可能在当前 QQ 群真实发送一条冷场消息。继续？",force_join:"将调用模型，可能在当前 QQ 群真实插话。继续？",
    cli_probe:"将启动已配置的本机 CLI，发送固定的测试短句。可能消耗模型额度，继续？",reset_routes:"清除当前会话的通道冷却？",
    judge_preview:"将最近群消息交给已选判断模型，预览是否适合插话？不在群里发言。",
    reconnect:"从该群的实际 QQ 历史中补读缺失消息？如果开启了恢复后补答，可能真实发言。",
    compact:"用当前模型压缩已保存对话？保留分支原文。",regen:"请模型重新生成上一轮回复并保存为新分支？不发到 QQ。",
    new:"建立新对话？原有分支保留。",switch:"切换至此分支继续对话？",load:"复制此共享分支的文字内容到当前会话？",
    share:"切换共享状态？共享后同一账号与人格下开启共享的会话可复制完整分支。",delete:"永久删除这个分支的对话记录？",
    notes_resume:"恢复本会话当前人格的自动记忆？仅处理此后的新对话。",notes_purge:"永久清空本会话当前人格的记忆和旧版本，并暂停整理？剧情存档仍会保留。",notes_rollback:"恢复选定的记忆版本？",archive_now:"使用会话模型整理近期文字对话？",
    revert_persona:"恢复该次修订前的原生人格？会影响所有使用它的会话。"
  };
  if(!confirm[key]||!await confirmChange(confirm[key]))return;
  if(["compact","new","load","switch","share","delete","regen"].includes(key)){
    const current=item.scenes.find(x=>x.id===id);
    return submit(key==="share"?!current.shared:"");
  }
  if(key.startsWith("notes_")||key==="archive_now")return save({...memo,value:String(id)});
  return save({...base,action:key,confirm:true,id});
}


let labData={rows:[],token:""};
const exercises={group:"群友发言",at:"@ 机器人",private:"私聊",photo:"图片提问",sticker:"表情包",forward:"合并转发",poke:"戳一戳",recall:"撤回上一条",command:"插件指令",join:"插话判断",idle:"冷场发言",reflection:"反思试运行"};
function showLab(){
  const online=Boolean(data?.selected&&data?.onlineSession);
  if(labData.selected!==data?.selected){labData.online=[];labData.selected=data?.selected}
  dialog("消息测试台",`<div class="lab-grid">
    <form id="labForm">
      <label>运行方式<select name="mode"><option value="lab">离线模拟</option><option value="lab_live" ${online?"":"disabled"}>模型联调${online?"":" · 等待会话"}</option></select></label>
      <div id="labDescription" class="note"></div>
      <div id="labChoices">
        <div class="lab-pair"><label>模拟发言人<select name="actor"><option value="1">成员 1 · 管理员</option><option value="2">成员 2</option><option value="3">成员 3</option></select></label>
        <label>事件<select name="kind">${Object.entries(exercises).map(([k,n])=>`<option value="${k}">${n}</option>`).join("")}</select></label></div>
        <label id="labFile" hidden>选择本地测试图片<input type="file" accept="image/jpeg,image/png,image/gif,image/webp" name="image"></label>
      </div>
      <label id="labHistory" class="row" hidden><span>附加本会话存档最近 6 轮</span><input type="checkbox" role="switch" name="history"></label>
      <label>输入内容<textarea name="text" maxlength="3000" placeholder="输入一句话，合并转发每行一条。"></textarea></label>
      <label id="labMock">模拟模型回复（可选）<textarea name="mock" maxlength="3000" placeholder="例如，好呀。[@:成员1]周六出发！"></textarea></label>
      <div class="act"><button type="button" id="clearLab">清空模拟</button><button class="primary" type="submit" id="labRun">模拟发送</button></div>
    </form>
    <div class="lab-out">
      <div class="spaced"><h3>测试记录</h3><span class="pill" id="labMode"></span></div>
      <div id="labStats"></div><div id="labLines" aria-live="polite"></div>
      <details id="labExplain"><summary>本轮模拟输入与上下文</summary><pre></pre></details>
    </div>
  </div>`);
  modal.classList.add("wide");
  const f=$("#labForm"),fields=f.elements;
  function display(){
    const live=fields.mode.value==="lab_live";
    $("#labMode").textContent=live?"只返回面板":"模拟 OneBot";
    $("#labChoices").hidden=live;
    $("#labMock").hidden=live;
    $("#labHistory").hidden=!live||!data?.settings?.journal;
    $("#labExplain").hidden=live;
    $("#labFile").hidden=live||!["photo","sticker"].includes(fields.kind.value);
    $("#labDescription").textContent=live?"使用当前会话的人格和模型，可能产生费用。不会发送到 QQ，也不计好感或保存本轮。":"使用独立临时数据和预设回复，不连 QQ、不调模型。建议先模拟群友发言，再换成员 @ 机器人。";
    $("#labRun").textContent=live?"调用模型":"模拟发送";
    $("#clearLab").textContent=live?"清空联调显示":"清空模拟";
    const rows=live?(labData.online||[]):labData.rows||[];
    $("#labStats").innerHTML=live?"":stats([["旁听",labData.buffer||0],["好感",labData.score??25],["收藏",labData.clips||0]]);
    $("#labLines").innerHTML=rows.map(x=>`<div class="sample human"><small>${x.actor?"成员 "+x.actor+" · "+esc(exercises[x.kind]):"测试输入"}</small><p>${esc(x.text)}</p></div>${x.replies.map(a=>`<div class="sample bot"><small>${live?"模型回复":"模拟机器人"}</small><p>${esc(a)}</p></div>`).join("")}`).join("")||'<div class="empty"><div class="avatar">✧</div><h3>从一条测试消息开始</h3><p>处理结果仅在本窗口显示。</p></div>';
    $("#labExplain pre").textContent=[labData.context,labData.input].filter(Boolean).join("\n\n")||"暂无模型输入";
    $("#labLines").scrollTop=$("#labLines").scrollHeight;
  }
  fields.mode.onchange=display;
  fields.kind.onchange=display;
  const run=async(reset=false)=>{
    if(busy)return;
    const live=fields.mode.value==="lab_live";
    const query=fields.text.value.trim();
    const req=live?{action:"lab_live",scope:data.selected,rev:data.rev,text:query,history:fields.history.checked,confirm:true}:
      {action:"lab",kind:fields.kind.value,text:query,actor:Number(fields.actor.value),mock:fields.mock.value,token:labData.token,reset};
    if(live&&!await confirmChange("确认使用当前会话人格和所选模型进行一次联调？"+(req.history?"将附加存档最近 6 轮。":"")+"不会发送到 QQ。"))return;
    busyMode(true);
    f.inert=true;
    modal.querySelector(".error").textContent="";
    try{
      if(!reset&&!live&&!$("#labFile").hidden){
        const file=fields.image.files[0];
        if(!file||file.size>1572864)throw Error("请选择 1.5 MiB 以内的图片。");
        req.image=await new Promise((ok,no)=>{
          const reader=new FileReader();
          reader.onload=()=>ok(reader.result.split(",")[1]);
          reader.onerror=()=>no(Error("无法读取图片"));
          reader.readAsDataURL(file);
        });
      }
      const back=await bridge.apiPost("update",req);
      if(live){
        if(!back?.answer)throw Error("模型未返回文字");
        labData.online=[...(labData.online||[]),{text:query,replies:[back.answer]}].slice(-10);
      }else{
        if(!Array.isArray(back?.rows))throw Error("模拟结果不可用");
        labData={...back,online:labData.online,selected:data?.selected};
      }
      fields.text.value="";
      if(reset)fields.mock.value="";
      display();
    }catch(e){modal.querySelector(".error").textContent=e.message}
    finally{f.inert=false;busyMode(false)}
  };
  f.onsubmit=e=>{e.preventDefault();run()};
  $("#clearLab").onclick=()=>{if(fields.mode.value==="lab_live"){labData.online=[];display()}else run(true)};
  display();
}

$("#lab").onclick=()=>{if(data)showLab()};
$("#guide").onclick=()=>showGuide();
$("#refresh").onclick=()=>refresh();
$("#personas").onclick=()=>{if(data)library()};
$("#help").onclick=()=>dialog("使用指令",`<p class="note">先加当前 AstrBot 配置的唤醒前缀，再发送以下内容。也可用「灵光」替代 lumina。</p>
<div class="row"><code>lumina 状态</code>查看本会话</div>
<div class="row"><code>lumina 好感</code>查自己的好感度</div>
<div class="row"><code>lumina 识图</code>识别附图或引用图片</div>
<div class="row"><code>lumina 收藏表情 开心</code>管理员收藏图片</div>
<div class="row"><code>lumina 发表情 开心</code>发送本会话收藏</div>
<div class="row"><code>lumina 记住 内容</code>写入长期记忆</div>
<div class="row"><code>lumina 回看 20</code>总结聊天</div>
<div class="row"><code>lumina 人格列表</code>管理员查看编号</div>
<div class="row"><code>lumina 切换 A1</code>管理员绑定原生人格</div>
<div class="row"><code>lumina 存档 分支名</code>保存并切换分支</div>
<div class="row"><code>lumina 上一句 1</code>回退 1 轮，旧分支仍保留</div>
<div class="row"><code>lumina 重生</code>重新回答上一条</div>
<div class="row"><code>lumina 记忆 总结</code>整理印象与经历</div>
<div class="row"><code>lumina 批量收藏 开心</code>引用合并转发后使用</div>
<div class="row"><code>lumina 主动私聊 关 / 恢复</code>本人暂停或解除暂停</div>
<div class="row"><code>lumina 交友 QQ号 验证语</code>群聊或私聊管理员点名，仅进入待审</div>
<div class="row"><code>/ag 加好友 QQ号</code>在插件配置启用兼容别名后使用</div>
<div class="row"><code>/rp 列表 · /rp 人格名</code>单独开启人格指令兼容后生效</div>
<div class="row"><code>lumina 交友 免打扰 / 恢复</code>本人控制交友提议</div>
<div class="row"><code>lumina 通道</code>查看最近模型来源</div>
<div class="row"><code>lumina 停止互动</code>管理员关闭自动互动</div>`);
document.addEventListener("click",async e=>{
  const b=e.target.closest("button");
  if(!b||busy)return;
  if(b.dataset.do==="close"){modal.close();return}
  if(!data)return;
  if(b.dataset.op)return operate(b);
  if(b.dataset.do==="probe"){
    if(!await confirmChange("向全局配置的自定义接口发送一条测试短句？可能产生少量模型费用，不会发送 QQ 消息。"))return;
    busyMode(true);
    try{
      const result=await bridge.apiPost("update",{action:"probe",scope:data.selected,confirm:true});
      notice(result.message||"连接测试未返回结果");
    }catch(err){notice(err.message||"连接测试未完成")}
    finally{busyMode(false)}
    return;
  }
  if(b.dataset.clip||b.dataset.fact||b.dataset.approve||b.dataset.deny||["preview","reflect_now"].includes(b.dataset.do)){
    if(dirty)return notice("请先保存或还原本页设置。");
    if(b.dataset.clip)return editRecord(data.clips.find(x=>x.id===Number(b.dataset.clip)),true);
    if(b.dataset.fact)return editRecord(data.facts.find(x=>x.id===Number(b.dataset.fact)),false);
    const code=b.dataset.approve||b.dataset.deny;
    if(code){
      const accept=Boolean(b.dataset.approve);
      const proposal=data.proposals.find(x=>x.code===code);
      const confirmBranch=proposal.growth_id?`确认${proposal.draft?"应用完整草稿":"追加「"+proposal.addition+"」"}到当前会话分支「${proposal.growth_name}」？原生人格不变。`:"";
      if(await confirmChange(accept?confirmBranch||(proposal.draft?`使用完整草稿更新原生人格「${proposal.pid}」？将影响所有使用它的会话。`:`同意将「${proposal.addition}」追加到原生人格「${proposal.pid}」？将影响所有使用它的会话。`):"确定拒绝本次申请？"))save({action:"decide",rev:data.rev,code,accept});
      return;
    }
    if(b.dataset.do==="preview"||await confirmChange("立即调用模型反思？如有建议，会提交审核并按设置私信管理员。"))save({action:b.dataset.do,rev:data.rev});
    return;
  }
  if(b.dataset.do==="syncNative")return refreshNative();
  if(b.dataset.do==="refreshAll")return refresh();
  if(b.dataset.do==="showGuide")return showGuide();
  if(b.dataset.do==="importContacts")return openContactImporter();
  if(b.dataset.do==="addSession")return openManualSessionDialog();
  if(b.dataset.do==="openLab")return showLab();
  if(b.dataset.preset){
    const r=current();
    const patch=presetPatch(b.dataset.preset,r?.kind==="group");
    if(b.dataset.preset==="classic47"){
      const group=r.kind==="group";
      const scope=data.selected,rev=data.rev;
      const extra=group?"会保存群友后续原话、首次补读近期历史、启用关系网和历史回看（保留已手动设置的关系网）、断线补答、复读、回戳、撤回回应、最多提及五人。普通插话和水群默认关闭。":"改用点号前缀，不会新开主动私聊。";
      if(!await confirmChange("将「经典兼容模式」应用到「"+roomName(r)+"」？由当前角色管理对话，跳过宿主工具，开启识图、网页链接抓取、回看、个性偏好和反思申请，按需读取最多 1000 条合并转发。剧情本地保存不限轮数，可能增加用量和磁盘占用。"+extra+"不新增交友、跨会话共享、外部清理或通知权限。"))return;
      if(data.selected!==scope||data.rev!==rev)return notice("会话已变化，请刷新核对。");
      return save({action:"settings",scope,rev,patch,initialize_graph:group,confirm:true});
    }
    if(b.dataset.preset==="classic46"&&!await confirmChange("此方案由 Lumina 管理对话，启用图片、按需回看、链接预览、剧情存档、记忆与反思。群聊同时开启旁听、复读、回戳和撤回回应，私聊改用点号前缀。可能增加模型用量。不会新增交友权限、跨会话共享或外部清理授权。"))return;
    if(patch&&(b.dataset.preset==="classic46"||await confirmChange(`将「${b.querySelector("b")?.textContent||"推荐方案"}」套用到当前会话？${b.dataset.preset==="my_config"?"该方案会启用同人格记忆共享、审核私信、网页抓取和自动学习。群聊还会主动发言，私聊会接管所有符合条件的文字。":"应用后仍可随时微调各项开关。"}`))){
      return save({action:"settings",rev:data.rev,patch});
    }
    return;
  }
  if(b.dataset.room)refresh(b.dataset.room);
  if(b.dataset.kind){
    kind=b.dataset.kind;
    document.querySelectorAll("[data-kind]").forEach(n=>n.classList.toggle("selected",n===b));
    listRooms();
  }
  if(b.dataset.tab&&await leave()){tab=b.dataset.tab;render()}
  if(b.dataset.member)memberEditor(b.dataset.member);
  if(b.dataset.do==="revert")render();
  if(b.dataset.do==="addMember")memberEditor("");
  if(b.dataset.do==="pause"&&await confirmChange("关闭本群的主动发言、复读、回戳、撤回回应和角色交友判断？本群尚未提交的角色提议将取消。保留手动提名、来访审核和旁听设置。")){
    save({action:"settings",rev:data.rev,patch:{join:false,idle:false,poke:false,echo:false,recall:false,recall_media:false,quote:false,echo_sticker:false,mention:false,recover_talk:false,emoji_react:false,friend_mode:"off"}});
  }
});
refresh();
