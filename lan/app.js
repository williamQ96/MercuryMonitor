"use strict";
const $=id=>document.getElementById(id);
function el(tag,text,cls){
  const item=document.createElement(tag);
  if(text!==undefined)item.textContent=text;
  if(cls)item.className=cls;
  return item;
}
let compact=true, data=null, received=0, error=false, reading=false;
const openCards=new Set();
const fmt=(num,unit)=>num==null?"—":num+unit;
const gib=n=>n==null?"—":(n/1024).toFixed(1);
function amount(value){
  const bar=el("progress");
  bar.max=100;
  bar.value=value??0;
  if(value>=90)bar.className="hot";
  else if(value>=70)bar.className="warm";
  return bar;
}
function meter(name,value,more){
  const row=el("div",undefined,"meter");
  row.append(el("span",name),amount(value),el("b",fmt(value,"%")),el("small",more));
  return row;
}
function toggle(i){
  if(compact){compact=false;openCards.add(i)}
  else if(openCards.has(i))openCards.delete(i);
  else openCards.add(i);
  render();
}
function card(c){
  const title="GPU "+c.index;
  const users=[...new Set(c.procs.map(p=>p.user))].join(", ")||"无计算进程";
  const btn=el("button");
  btn.onclick=()=>toggle(c.index);
  btn.id="gpu-"+c.index;
  btn.title=title+" · "+users;
  if(compact){
    btn.className="pill";
    btn.append(amount(c.usage),el("span",title+"  "+fmt(c.usage,"%")));
    return btn;
  }
  const row=el("div",undefined,"row");
  const expanded=openCards.has(c.index);
  btn.className="top";
  btn.setAttribute("aria-expanded",String(expanded));
  btn.append(el("b",(expanded?"⌄  ":"›  ")+title),el("span",users),el("small",c.procs.length+" 个进程"));
  const percent=c.total&&c.used!=null?Math.round(100*c.used/c.total):null;
  row.append(btn,meter("GPU",c.usage,fmt(c.temp,"°C")+" · "+fmt(c.watts," W")),
    meter("VRAM",percent,gib(c.used)+" / "+gib(c.total)+" GiB"));
  if(expanded&&c.procs.length){
    const table=el("table");
    for(const values of [["用户","PID","进程","显存"],...c.procs.map(p=>[p.user,p.pid,p.app,gib(p.used)+" GiB"])]){
      const tr=el("tr");
      const cell=table.children.length?"td":"th";
      tr.append(...values.map(v=>el(cell,v)));
      table.append(tr);
    }
    row.append(table);
  }
  return row;
}
function render(){
  const focused=document.activeElement.id;
  $("cards").classList.toggle("compact",compact);
  $("fold").setAttribute("aria-expanded",String(!compact));
  $("fold").title=compact?"展开所有 GPU":"紧凑模式";
  $("fold").setAttribute("aria-label",$("fold").title);
  if(!data)return;
  const models=[...new Set(data.cards.map(c=>c.name.replace(/^NVIDIA /,"")))];
  $("model").textContent=models.length===1?"4 × "+models[0]:"4 GPUs";
  $("cards").replaceChildren(...data.cards.map(card));
  if(focused.startsWith("gpu-"))$(focused)?.focus({preventScroll:true});
}
function tick(){
  const age=data?Math.max(0,data.age+Math.floor((Date.now()-received)/1000)):0;
  const stale=error||!data||data.stale||age>Math.max(35,2*data.interval+5);
  $("monitor").classList.toggle("stale",stale);
  $("state").textContent=error?"连接中断 · 自动重试":!data?"连接 监控主机…":stale?"监控主机 · 数据已过期":"监控主机 已连接";
  $("age").textContent=data?age+" 秒前采样 · "+data.interval+"s":"";
}
async function poll(){
  if(reading)return;
  reading=true;
  $("refresh").disabled=true;
  try{
    const res=await fetch("status.json",{cache:"no-store",signal:AbortSignal.timeout(6500)});
    if(!res.ok)throw Error();
    const obj=await res.json();
    if(obj.cards.length!==4)throw Error();
    data=obj;
    received=Date.now();
    error=false;
    render();
  }catch{error=true}
  finally{reading=false;$("refresh").disabled=false;tick()}
}
$("fold").onclick=()=>{compact=!compact;render()};
$("refresh").onclick=poll;
document.addEventListener("visibilitychange",()=>{if(!document.hidden)poll()});
render();poll();setInterval(tick,1000);setInterval(()=>{if(!document.hidden)poll()},5000);
