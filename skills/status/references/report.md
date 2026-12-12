# Render the status report

Use a single inline widget when the host offers one. Follow the host's widget rules first. Otherwise use the Markdown table. Keep the report in chat.

Replace the sample data with groups of rows in the form `[name, done, total, wait]`. Use `null` for an unknown task total and for the waiting line of a finished row. For unfinished rows without evidence use “Waiting on unknown”. Include the date, source, open pull requests, dispatches, totals, omitted rows and missing sources in the notes where applicable. Pass strings as data. If serializing into an inline script, encode `<` as `\u003c` in the JSON so it cannot end the script element.

```html
<section id="project-report">
<style>
#project-report{color:var(--text-primary)}
#project-report h2{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
#project-report article{border-top:1px solid var(--border);padding:.4em 0}
#project-report article div{display:grid;grid-template-columns:minmax(0,1fr) 25% auto;align-items:center;gap:.6em;overflow-wrap:anywhere}
#project-report article div span:last-child{text-align:right;font-variant-numeric:tabular-nums}
#project-report progress{width:100%;height:4px;accent-color:var(--fill-accent);background:var(--bg-neutral);border:0}
#project-report small,#project-report footer{color:var(--text-secondary)}
#project-report details>div{display:grid;grid-template-columns:repeat(auto-fit,minmax(12em,1fr));gap:.4em}
</style>
<h2>Project status report</h2>
<script>
{
const groups=[["Doing",[["002-search",2,5,"Waiting on review"]]],["Done",[["001-setup",3,3,null]]]];
const notes=["5/8 tasks"];
const root=document.getElementById("project-report");
function add(parent,tag,value){
 const el=document.createElement(tag);parent.append(el);
 if(value!=null)el.textContent=value;
 return el;
}
for(const [group,rows] of groups){
 add(root,"h3",group);
 for(const [name,done,total,wait] of rows.filter(r=>r[3]!=null)){
  const row=add(root,"article"),line=add(row,"div");
  add(line,"span",name);
  if(total){
   const bar=add(line,"progress");bar.max=total;bar.value=done;
   bar.setAttribute("aria-label","Tasks complete");
  }else add(line,"span","");
  add(line,"span",total?done+"/"+total:"—");
  add(row,"small",wait);
 }
 const done=rows.filter(r=>r[3]==null);
 if(done.length){
  const fold=add(root,"details");
  add(fold,"summary","Finished ("+done.length+")");
  const grid=add(fold,"div");
  for(const [name,n,total] of done)add(grid,"span",name+(total?" · "+n+"/"+total:""));
 }
}
for(const note of notes)add(root,"p",note);
add(root,"footer","Bars count tasks and are not a share of effort.");
}
</script>
</section>
```

## Markdown fallback

Repeat the heading and table for each group. Use a dash when the task total is unknown. Keep finished rows compact. Escape names as Markdown text. Add the same notes and footnote below the tables.

### Doing

| Feature | Tasks | Waiting on |
| --- | ---: | --- |
| 002-search | 2/5 | Review |

### Done

| Feature | Tasks |
| --- | ---: |
| 001-setup | 3/3 |

5/8 tasks. Bars count tasks and are not a share of effort.
