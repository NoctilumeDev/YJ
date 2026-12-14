// Offline reader. Only the appearance preference persists.
const data = JSON.parse(document.getElementById("payload").textContent);
const {review, previews} = data;
document.getElementById("payload").remove();
const byId = new Map(review.nodes.map(n => [n.id, n]));
const components = new Map(review.components.map(c => [c.id, c]));
const children = new Map(review.nodes.map(n => [n.id, []]));
const owners = new Map();
const project = byId.get("project");
const header = document.getElementById("header"), main = document.getElementById("main");
const dialog = document.getElementById("overlay"), notice = document.getElementById("notice");
const scheme = matchMedia("(prefers-color-scheme: light)");
const defaultLang = document.documentElement.lang === "en" ? "en" : "zh";
let lang = defaultLang;
let mode = "dark";
let state, scope, region, activeFocus, timer;
const folded = new Set();
const labels = {
  dossier: "folder-tree", intent: "message-square", down: "file-text", contract: "scroll-text",
  ai: "cpu", agent: "bot", harness: "square-terminal", sandbox: "box", provider: "database",
  checker: "scan-line", adapter: "shuffle", m: "shield-check", channels: "arrow-left-right",
  reconciliation: "diff", up: "languages", authorization: "user-round", delivery: "package", host: "workflow",
};
const navOrder = Array.from(new Set(["dossier","contract","checker","channels","m","reconciliation",
  "delivery", ...components.keys()])).filter(k => components.has(k));
const treeIcon = {project:"boxes", module:"folder", task:"file-text", agent:"bot",
  attempt:"file-check", delivery:"package-check"};
const t = (zh, en) => lang === "zh" ? zh : en;
const str = x => x == null ? "" : String(x);
const short = (s, w=10) => str(s).slice(0, w);
const unknown = () => t("未知", "Unknown");
const issues = n => [...n.findings, ...n.notes];
const nameOf = k => components.get(k).label[lang];
const count = (n, word, one, plural) => t(n + " " + word, n + " " + (n === 1 ? one : (plural || one + "s")));
const blank = val => val == null || val === "";
const nodesBy = (list, kind) => list.filter(n => n.kind === kind);
const filesBy = (node, component) => node.records.filter(r => component === "dossier" || Object.hasOwn(r.roles,component));
const roleName = k => ({
  input:t("输入","Input"), basis:t("依据","Basis"), output:t("输出","Output"),
  handoff:t("交接","Handoff"), process:t("实际进程","Process"), original:t("原件","Original"),
  context:t("相关记录","Context"), snapshot:t("版本快照","Snapshot"), unmatched:t("归属待核实","Unmatched"),
  sent:t("发出","Sent"), received:t("收到","Received"), available:t("可查阅","Available"),
  unverified:t("待核实","Unverified"), declaration:t("来源声明","Declaration"),
})[k] || k;
for (const n of review.nodes) {
  if (n.parent) children.get(n.parent).push(n);
  for (const r of n.records) {
    if (!owners.has(r.file)) owners.set(r.file, []);
    owners.get(r.file).push({n,r});
  }
}
function el(tag, cls="", ...content) {
  const x=document.createElement(tag);
  if (cls) x.className=cls;
  for (const child of content.flat()) {
    if (child !== undefined && child !== null && child !== false) x.append(child instanceof Node ? child : str(child));
  }
  return x;
}
const div = (cls, ...children) => el("div", cls, ...children);
const span = (cls, ...children) => el("span", cls, ...children);
const code = value => el("code", "", value);
const hint = (...txt) => el("p","hint",...txt);
function icon(key, size=16) {
  const ns="http://www.w3.org/2000/svg";
  const svg=document.createElementNS(ns,"svg");
  const use=document.createElementNS(ns,"use");
  use.setAttribute("href","#i-"+key);
  svg.setAttribute("width",size); svg.setAttribute("height",size);
  svg.setAttribute("aria-hidden","true");
  svg.append(use);
  return svg;
}
function btn(label, cls, fn, ...contents) {
  const b = el("button",cls,...(contents.length?contents:[label]));
  b.type="button";
  b.title=label; b.setAttribute("aria-label",label);
  b.addEventListener("click",fn);
  return b;
}
const tool=(key,label,fn)=>btn(label,"icon-button",fn,icon(key,17));
function anchor(href,label,cls,download=false) {
  const a=el("a",cls,label);
  a.href=href;
  if (download) a.setAttribute("download","");
  a.rel="noopener noreferrer";
  return a;
}
const badge=(text,cls="")=>span("badge "+cls,text);
function verdict(value) {
  const valid=["PASS","FAIL","PENDING","INCONCLUSIVE","NOT_EVALUATED","ERROR"].includes(value);
  const tone=value==="PASS"?"good":value==="FAIL"?"bad":valid?"warn":"quiet";
  return span("verdict "+tone,icon(tone==="good"?"circle-check":tone==="bad"?"circle-x":"circle-dashed",14),
              valid?value:unknown());
}
function lineage(n) {
  const list=[];
  while(n){ list.unshift(n); n=byId.get(n.parent); }
  return list;
}
function members(n) {
  return [n,...children.get(n.id).flatMap(members)];
}
function runName(n) {
  if (n.kind === "project") return t("全工程","Project");
  if (!n.run_id) return n.label;
  const id = n.run_id;
  if (n.kind === "attempt") {
    const m = /^attempt-([0-9]{1,10})-/.exec(id);
    return m ? t("第 "+Number(m[1])+" 轮","Run "+Number(m[1])) : id;
  }
  return n.kind === "agent"? t("Agent 执行","Agent run"):t("交付记录","Delivery");
}
function locationName(n) {
  return n.kind === "project" ? review.project : lineage(n).slice(1).map(runName).join(" / ");
}
function issueCount(list) { return list.reduce((total,n)=>total+issues(n).length,0); }
function findOwned(n,name) { return n.records.find(r=>!r.origin && r.name===name); }
function putPref(key,value) {
  try { localStorage.setItem("yanji."+key,value); } catch (_) { /* optional */ }
}
function appearance() {
  document.documentElement.dataset.theme=mode==="system"?(scheme.matches?"light":"dark"):mode;
}
try {
  const pref=localStorage.getItem("yanji.appearance");
  if (["dark","light","system"].includes(pref)) mode=pref;
} catch (_) { /* file origins can disable persistent preferences */ }
scheme.addEventListener("change",appearance);
appearance();
function flash(message) {
  clearTimeout(timer);
  (dialog.open?dialog:document.body).append(notice);
  notice.textContent=message;
  notice.classList.add("visible");
  timer=setTimeout(()=>notice.classList.remove("visible"),2400);
}
async function copy(text) {
  try {
    await navigator.clipboard.writeText(text);
    flash(t("已复制","Copied"));
  } catch (_) {
    const box=el("textarea","copybox");
    box.value=text; box.readOnly=true;
    showDialog(t("复制引用","Copy reference"), [hint(t("浏览器不允许直接复制。请复制下方选中的文字。",
      "Copy the selected text below. The browser blocked automatic copying.")), box]);
    box.focus(); box.select();
  }
}
function citation(n=scope, extra={}) {
  const keys=["task_id","module","run_id","attempt_id","contract_sha256","candidate_sha256","tools_sha256"];
  const context=Object.fromEntries(keys.filter(k=>n[k]!=null).map(k=>[k,n[k]]));
  const filter=n===scope&&state.check?{check_id:state.check}:{};
  return JSON.stringify({project:review.project,index:"review.json",generated_at:review.generated_at,
    component:state.tab,node:n.id,...context,...filter,...extra},null,2);
}
function closeDialog() {
  if(dialog.open) dialog.close();
}
function showDialog(title, contents, type="small", actions=[]) {
  if (!dialog.open) activeFocus=document.activeElement;
  if (notice.parentElement===dialog)document.body.append(notice);
  const name=el("h2","",title); name.id="dialog-title";
  const head=div("dialog-head",name,...actions,tool("x",t("关闭","Close"),closeDialog));
  const body=div("dialog-body",...contents);
  dialog.className=type; dialog.replaceChildren(head,body);
  if (!dialog.open) dialog.showModal();
  body.scrollTop=0;
  return body;
}
dialog.addEventListener("click",e=>{
  if(e.target!==dialog)return;
  const b=dialog.getBoundingClientRect();
  if(e.clientX<b.left||e.clientX>b.right||e.clientY<b.top||e.clientY>b.bottom) closeDialog();
});
dialog.addEventListener("close",()=>{
  if (notice.parentElement===dialog)document.body.append(notice);
  dialog.replaceChildren();
  if(activeFocus?.isConnected) activeFocus.focus({preventScroll:true});
});
function readState() {
  const p=new URLSearchParams(location.hash.slice(1));
  const id=p.get("at")||"project", tab=p.get("view")||"dossier";
  const version=p.get("version")||"";
  const check=p.get("check")||"";
  const missing=!byId.has(id)||!components.has(tab)||(version &&
    !review.reverse.versions.some(row=>row.sha256===version))||(check &&
    (tab!=="checker"||byId.get(id).kind!=="attempt"||!byId.get(id).checks.some(
      row=>row.check_id===check&&(!version||row.version===version))));
  return {id:byId.has(id)?id:"project",tab:components.has(tab)?tab:"dossier",
    version:(!missing&&tab==="checker")?version:"",check:missing?"":check,missing};
}
function go(n,tab=state.tab,version="",check="") {
  closeDialog();
  const params=new URLSearchParams();
  if (n!==project) params.set("at",n.id);
  if (tab!=="dossier") params.set("view",tab);
  if (version) params.set("version",version);
  if (check) params.set("check",check);
  const target=params.size?"#"+params.toString():"#";
  if(location.hash===target || (!location.hash && target==="#")) render(true);
  else location.hash=target;
}
function topicList() {
  const grid=div("topic-list");
  for (const c of review.components) {
    const name=c.label[lang];
    const active=c.id===state.tab;
    const row=btn(name,"topic-entry"+(active?" chosen":""),()=>go(scope,c.id),icon(labels[c.id],19),
      div("",el("strong","",name),span("subtle",c.question[lang])),icon(active?"check":"chevron-right",15));
    grid.append(row);
  }
  showDialog(t("全部组件","All components"),[div("scope-mini",icon("folder-open"),locationName(scope)),grid],"wide");
}
function chooseTheme() {
  const choices=div("settings-list");
  for (const [value,key,label] of [["dark","moon",t("深色","Dark")],["light","sun",t("浅色","Light")],
            ["system","monitor",t("跟随系统","System")]]) {
    choices.append(btn(label,"choice",()=>{
      mode=value;putPref("appearance",mode);appearance();closeDialog();topBar();
    },icon(key),label,mode===value?icon("check"):null));
  }
  showDialog(t("外观","Appearance"),[choices]);
}
function help() {
  showDialog(t("如何查卷宗","Reading this dossier"),[
    el("h3","",t("从问题出发","Start with a question")),
    hint(t("直接点组件，查全工程。先打开模块、任务或轮次，再点组件，就只查选中的范围。点路径里的「全工程」返回。每次验收单列，页面不会替你选最新一轮。",
      "Choose a component to review this project. Open a folder or a run first to narrow the scope. The Project breadcrumb resets it. No run is preselected.")),
    el("h3","",t("从记录追到原件","Follow records back to originals")),
    hint(t("检查器可能一开始就报错。对照实际输入、原始记录、发出和收到的值，最后看验迹采用了什么。点「复制引用」可把同一条证据交给 Agent。",
      "A checker can be wrong at the source. Compare its input, raw records and both ends of the handoff with the value used by Yanji. Copy a reference to share it with an agent.")),
    el("h3","",t("这里能证明什么","What this covers")),
    hint(t("这是所选记录的只读快照。没有记录的环节仍然未知。这里不能核实所有记录者的身份或云端权限，也不能授权或交付。",
      "This read-only snapshot covers selected records. Missing records leave questions open. It cannot authenticate all writers, verify cloud permissions or authorize delivery.")),
    div("metadata",t("生成时间","Generated"),code(review.generated_at)),
    div("flex",anchor("README.md",t("文字卷宗","Text guide"),"action",true),
      anchor("review.json",t("组件索引","Component index"),"action",true),
      anchor("index.json",t("完整目录","Dossier index"),"action",true)),
  ]);
}

function breadcrumb() {
  const bar=el("nav","crumbs");
  bar.setAttribute("aria-label",t("当前范围","Current scope"));
  const box=div("trail");
  for(const [idx,n] of lineage(scope).entries()){
    if(idx) box.append(icon("chevron-right",13));
    const item=btn(runName(n),"crumb"+(n===scope?" at":""),()=>go(n,state.tab,state.version),
       !idx?icon("boxes",15):null,span("truncate",runName(n)));
    if(n===scope) item.setAttribute("aria-current","page");
    item.title=locationName(n);
    box.append(item);
  }
  const picker=tool("list-tree",t("选择查阅范围","Select scope"),scopePicker);
  bar.append(picker,box);
  requestAnimationFrame(()=>{box.scrollLeft=box.scrollWidth;});
  return bar;
}
function topBar() {
  const brand=btn(t("验迹 · 工程首页","Yanji · Project home"),"brand",()=>go(project,"dossier"),
    icon("circle-dot",21),span("",t("验迹","Yanji")));
  const swap=btn(t("English","简体中文"),"language",()=>{lang=lang==="zh"?"en":"zh";render(false);},
    t("EN","中"));
  const actions=div("tools",tool("search",t("查找卷宗  /","Search  /"),search),
    tool("copy",t("复制当前引用","Copy current reference"),()=>copy(citation(scope,state.version?{checker_version:state.version}:{}))),
    swap,tool(mode==="system"?"monitor":mode==="light"?"sun":"moon",t("切换外观","Change appearance"),chooseTheme),
    tool("circle-help",t("如何查卷宗","Reading this dossier"),help));
  const row=div("bar",brand,span("separator"),span("project-name truncate",review.project),actions);
  const tabs=el("nav","tabs");
  tabs.setAttribute("aria-label",t("组件","Components"));
  const menu=btn(t("全部组件","All components"),"all-tabs",topicList,icon("sliders-horizontal",15),
    span("menu-label",t("全部组件","All")),icon("chevron-down",12));
  const windowed=div("windowed");
  for(const key of navOrder) {
    const tab=btn(nameOf(key),"tab",()=>go(scope,key),icon(labels[key],16),nameOf(key));
    tab.dataset.tab=key;
    if (key===state.tab) tab.setAttribute("aria-current","page");
    if(key==="dossier") tabs.append(tab);
    else windowed.append(tab);
  }
  const forward=tool("chevron-right",t("更多组件","More components"),()=>showPage(page+1));
  const back=tool("chevron-left",t("前面的组件","Earlier components"),()=>showPage(page-1));
  const band=div("band",back,windowed,forward);
  tabs.append(band,menu);
  const scopeBar=div("scope-bar",breadcrumb(),
    span("snapshot",icon("clock-3",14),t("只读快照","Snapshot"),span("date",review.generated_at.slice(0,16).replace("T"," ")+" UTC")));
  scopeBar.lastChild.title=review.generated_at;
  header.replaceChildren(row,tabs,scopeBar);
  // Fit whole names only. The complete list remains available in the menu at any width.
  band.classList.toggle("scrollable",windowed.scrollWidth>windowed.clientWidth);
  const pages=[[]];
  let used=0, page=0;
  const max=windowed.clientWidth;
  for(const item of windowed.children) {
    const w=item.getBoundingClientRect().width;
    if (used && used+w>max){pages.push([]);used=0;}
    pages.at(-1).push(item);
    if(item.hasAttribute("aria-current"))page=pages.length-1;
    used+=w+3;
  }
  function showPage(value){
    page=Math.max(0,Math.min(value,pages.length-1));
    pages.forEach((set,i)=>set.forEach(b=>{b.hidden=i!==page;}));
    back.disabled=page===0;forward.disabled=page===pages.length-1;
  }
  let start;
  windowed.addEventListener("touchstart",e=>{start=e.touches[0].clientX;},{passive:true});
  windowed.addEventListener("touchend",e=>{
    const delta=e.changedTouches[0].clientX-start;
    if(Math.abs(delta)>39) showPage(page-Math.sign(delta));
  });
  showPage(page);
}
function alertRow(n,item) {
  const f=recordForIssue(n,item);
  const details=[div("issue-detail",
    span("code-label",item.code),span("",item[lang]||item.code),
    item.file?span("subtle mono",item.file):null)];
  if(f) return btn(item[lang]||item.code,"issue-line clickable",()=>preview(n,f),icon("triangle-alert"),...details,icon("chevron-right",14));
  return div("issue-line",icon("triangle-alert"),...details);
}
function recordForIssue(n,item) {
  if(item.file_id) return n.records.find(r=>r.file===item.file_id);
  const same=n.records.filter(r=>r.name===item.file);
  return same.length===1?same[0]:null;
}
function noData(first,second="") {
  return div("empty",icon("inbox",22),el("strong","",first),second?hint(second):null);
}
function groupHeading(title,countLabel="",...extras) {
  return div("group-heading",el("h2","",title),countLabel?span("count",countLabel):null,...extras);
}
function action(label,fn,key="arrow-right",cls="action") {
  return btn(label,cls,fn,label,icon(key,14));
}
function cue(title,body,kind="info") {
  return div("cue "+kind,icon(kind==="warn"?"triangle-alert":"info",16),div("",el("strong","",title),body?hint(body):null));
}
function meta(label,value) {
  return div("meta",span("subtle",label),span("wrap",value??unknown()));
}
function hashValue(value) {
  if(!value) return span("subtle",unknown());
  const row=btn(t("复制完整 SHA-256","Copy full SHA-256"),"hash",()=>copy(value),
                code(short(value,12)),icon("copy",12));
  row.title=value;
  return row;
}
function scopePicker(){
  showDialog(t("选择查阅范围","Select scope"),[
    div("scope-mini",icon(labels[state.tab]),nameOf(state.tab)),compactTree(project)
  ]);
}
