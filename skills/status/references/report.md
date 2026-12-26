# Render the status report

In `auto`, report with the Markdown tables in chat and delegate any requested HTML widget. In `suggest` and `manual`, use one inline widget when the host offers one and follow its widget rules, or use the Markdown tables. Keep the report in chat and write it in the user's language.

## What goes where

The template counts the four numbers at the top from the cards, so never type a number there. Fill only the data object `D`, with one entry per task in one board:

- `running`: one column per stage, such as in progress and in test. Open dispatches go here.
- `waiting`: only what the user can approve, answer or do now.
- `todo`: the rest, in working order, each with what it waits on. A later step of the user's own goes here with the owner `you`.
- `done`: finished tasks. `broken`: one entry per failure known from evidence.
- `lists`: plain names for work after this release. They are not counted.
- `notes`: date, source, open pull requests, omitted rows and missing sources. Include the `delegation` line, any `unverified` line and any `output_saving` block from `status_report.py` here and in Markdown. With metrics off, the delegation line reads "Delegation, last 7 days: 2 dispatched. Kept count needs usage metrics on." with the observed count.

A card is `[icon, title, description, owner, fact icon, fact, fact tooltip, share, failed]`. A done card needs only the first three. `owner` is `[icon, name, tooltip]`. Use `you` itself for the user's tasks, because the template counts them by that value. Leave `share` out unless something is countable: tasks, test groups, or minutes against a budget, and then the tooltip says what the bar counts. Set `failed` only for a real failure. For unfinished work without evidence, say that the wait is unknown.

Keep titles to a few words and descriptions to one short line in plain words. One bar a card at most, one colour. Icons are Tabler outline names, never emoji. Where the host loads no icon font, the labels still carry the meaning. Pass strings as data. If serializing into an inline script, encode `<` as `\u003c` in the JSON so it cannot end the script element.

```html
<style>
#pr{position:relative;color:var(--text-primary)}#pr h3{margin:0;font-size:13px;font-weight:500}#pr p{margin:7px 0 0;font-size:12px;line-height:1.45;color:var(--text-secondary)}#pr .ti{font-size:15px}
#pr .k,#pr .cols{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;align-items:start}#pr .k{align-items:stretch}#pr .k>div,#pr .col{background:var(--surface-1,var(--bg-neutral));border-radius:8px;padding:12px}#pr .cols{grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:8px}#pr .col{padding:8px}
#pr .n{font-size:24px;font-weight:500}#pr .n small{font-size:13px;font-weight:400;color:var(--text-secondary)}#pr .w{display:flex;flex-wrap:wrap;gap:3px;margin-top:8px}#pr .w i{width:9px;height:12px;border-radius:2px;box-shadow:inset 0 0 0 .5px var(--border)}
#pr .h{margin:18px 0 8px;font-size:15px}#pr .g{display:grid;gap:6px;grid-template-columns:repeat(auto-fill,minmax(200px,1fr))}#pr .two{grid-template-columns:repeat(2,minmax(0,1fr))}
#pr .c{background:var(--surface-2);border:.5px solid var(--border);border-radius:6px;padding:9px;font-size:12px;color:var(--text-secondary);overflow-wrap:anywhere}#pr .col .c{margin-top:6px}#pr .t{display:flex;gap:8px;align-items:center;color:var(--text-primary)}#pr .t b{flex:1;font-size:13px;font-weight:500}#pr .t .ti{flex:none;width:28px;line-height:28px;text-align:center;border-radius:7px;background:var(--bg-neutral);font-size:17px}
#pr .b{height:3px;border-radius:2px;background:var(--border);margin-top:10px}#pr .b i{display:block;height:3px;background:var(--text-secondary)}#pr .f{display:flex;flex-wrap:wrap;justify-content:space-between;gap:4px 8px;margin-top:7px}#pr .f span{white-space:nowrap}#pr .f .ti{margin-right:4px;vertical-align:-2px}
#pr [data-tip]{cursor:help}#pr .tip{position:absolute;z-index:9;max-width:230px;padding:7px 10px;border-radius:6px;background:var(--text-primary);color:var(--surface-2);font-size:12px;pointer-events:none;visibility:hidden}
#pr details{margin-top:10px;border-top:.5px solid var(--border);padding-top:9px;font-size:13px}#pr li{color:var(--text-secondary)}@media(max-width:430px){#pr .two{grid-template-columns:1fr}}
</style>
<section id="pr" aria-label="Project status"></section>
<script>{
const you=["user","You","Waits on you"],codex=["terminal-2","Codex","Codex does this"];
const D={
ask:["How far to the release?","What is running?","What do you need to do?","What is broken?"],
unit:["left","tasks","tasks","failures"],
say:["1 of 4 tasks done.","Codex writes the index.","Approve the copy now.","Nothing known to be failing."],
running:[["In progress",[["search","Search index","Builds the index for product names",codex,"clock","12/60 min","Ran 12 minutes of 60. Not a share of the work.",.2]]],["In test",[]]],
waiting:["Waiting on you",[["pencil","Approve the copy","Three new button labels",you,"player-play","now","Can be done now"]]],
todo:["To do",[["tag","Tag the release","Marks the published version",you,"hourglass","tests","Waits on the full test run"]]],
done:["Done",[["settings","Setup","Project settings approved"]]],
broken:[],
lists:[["After the release",["Update the catalog"]]],
notes:["12 December 2026. Source: Spec Kit.","Delegation, last 7 days: 3 kept, 2 dispatched."]
};
const root=document.getElementById("pr"),add=(p,t,c,x)=>{const e=document.createElement(t);if(c)e.className=c;if(x!=null)e.textContent=x;p.append(e);return e},icon=(p,n)=>add(p,"i","ti ti-"+n).setAttribute("aria-hidden","true"),tip=(e,s)=>{e.dataset.tip=s;e.tabIndex=0;e.setAttribute("aria-label",(e.textContent+". "+s).replace(/^\. /,""))};
const live=D.running.flatMap(c=>c[1]),now=D.waiting[1],todo=D.todo[1],done=D.done[1],all=live.length+now.length+todo.length+done.length,mine=now.length+todo.filter(c=>c[3]===you).length;
const strip=add(root,"div","k");
[[all-done.length,done.length,all,"--fill-success"],[live.length,live.length,live.length,"--fill-accent"],[mine,now.length,mine,"--fill-warning"],[D.broken.length,D.broken.length,D.broken.length,"--text-danger"]].forEach(([n,on,of,colour],i)=>{
const box=add(strip,"div");add(box,"h3","",D.ask[i]);const big=add(box,"div","n",n+" ");add(big,"small","",D.unit[i]);const row=add(box,"div","w");
for(let j=0;j<of;j++){const cell=add(row,"i");if(j<on)cell.style.background="var("+colour+",currentColor)"}add(box,"p","",D.say[i])});
const card=(p,[ic,name,note,owner,factIcon,fact,factTip,share,failed])=>{
const c=add(p,"div","c"),t=add(c,"div","t");icon(t,ic);add(t,"b","",name);
if(!owner){tip(t,note);return}
add(c,"p","",note);
if(share!=null){const b=add(c,"div","b"),fill=add(b,"i");fill.style.width=Math.min(1,share)*100+"%";if(failed)fill.style.background="var(--text-danger)";tip(b,factTip)}
const f=add(c,"div","f");for(const [i,x,s] of [owner,[factIcon,fact,factTip]]){const e=add(f,"span");icon(e,i);e.append(x);tip(e,s)}};
const board=(title,cards,cls)=>{if(cards.length){add(root,"h3","h",title+" · "+cards.length);const g=add(root,"div",cls);cards.forEach(c=>card(g,c))}};
const cols=[...D.running,D.waiting].filter(c=>c[1].length);
if(cols.length){const g=add(root,"div","cols h");for(const [title,cards] of cols){const c=add(g,"div","col");add(c,"h3","",title+" · "+cards.length);cards.forEach(x=>card(c,x))}}
board(D.todo[0],todo,"g two");board(D.done[0],done,"g");
for(const [title,items] of D.lists){const d=add(root,"details");add(d,"summary","",title+" · "+items.length);const u=add(d,"ul");items.forEach(x=>add(u,"li","",x))}
D.notes.forEach(x=>add(root,"p","",x));
const bubble=add(root,"div","tip"),hide=()=>bubble.style.visibility="hidden";
const show=e=>{const q=e.target.closest("[data-tip]");if(!q)return hide();bubble.textContent=q.dataset.tip;const a=q.getBoundingClientRect(),b=root.getBoundingClientRect();bubble.style.left="0";bubble.style.left=Math.max(0,Math.min(a.left-b.left,b.width-bubble.offsetWidth))+"px";const y=a.top-b.top-bubble.offsetHeight-6;bubble.style.top=(y<0?a.bottom-b.top+6:y)+"px";bubble.style.visibility="visible"};
for(const n of ["pointerover","focusin","click"])root.addEventListener(n,show);root.addEventListener("pointerleave",hide);root.addEventListener("focusout",hide);
}</script>
```

## Markdown fallback

Give the same four answers in one line, then one table per board. Leave out empty boards. Escape names as Markdown text and add the notes below.

3 left of 4, 1 running, 2 for you (1 now), nothing known to be failing.

Delegation, last 7 days: 3 kept, 2 dispatched.

### Running

| Task | Owner | Progress |
| --- | --- | --- |
| Search index | Codex | 12 of 60 minutes |
| Approve the copy | You | Waiting on you |

### To do

| Task | Owner | Waits on |
| --- | --- | --- |
| Tag the release | You | Full test run |

### Done

Setup
