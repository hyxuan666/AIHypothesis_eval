"""Standalone HTML reader for scientific cards and their recorded parent edges."""
import json
from pathlib import Path


def write_dashboard(path, runs):
    payload = json.dumps(runs, ensure_ascii=False, allow_nan=False).replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    page = r'''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<title>HypoEvolve 开发案例</title><style>
body{font:15px/1.65 system-ui,sans-serif;margin:28px auto;max-width:1500px;padding:0 24px;color:#183042;background:#f5f8fa}
h1{font-size:26px}h2{font-size:20px}select,button{padding:8px;margin:4px}article,section{background:white;border:1px solid #dce4ea;border-radius:12px;padding:20px;margin:18px 0}
table{width:100%;border-collapse:collapse}td,th{border-bottom:1px solid #dde5eb;padding:9px;text-align:left}tr.pick{background:#e1f5e9}button{cursor:pointer;background:#edf4fb;border:1px solid #cadbe7;border-radius:6px}.muted{color:#607280}.warn{color:#9b4d0a}pre{white-space:pre-wrap;word-break:break-word}#graph{overflow:auto}svg text{font-size:12px;fill:#163048}.score{font-weight:bold;color:#075985}#detail{scroll-margin-top:20px}
.metric-panels{display:grid;grid-template-columns:repeat(auto-fit,minmax(330px,1fr));gap:24px}.metric-panels>div{min-width:0;overflow-x:auto}.metric-panels h3{margin-bottom:8px}.metric-panels td,.metric-panels th{padding:6px;font-size:13px}.number{font-variant-numeric:tabular-nums;white-space:nowrap}#cards{min-width:1250px}#cards th{vertical-align:middle;font-size:13px}#cards .value-group{background:#edf4fb}#cards .database-group{background:#f1f5ed}
</style><h1>HypoEvolve：候选、谱系与事后评价</h1>
<p class="muted">两道开发题的案例检查。旧版与新版数据/模型条件分开查看；不构成正式方法排名。数据库分是靶点证据代理，LLM 分是需人工复核的文本判断。</p>
<label>运行条件 <select id="run"></select></label><section id="overview"></section><section><h2>真实候选谱系</h2><p class="muted">边只来自日志保存的父代关系；绿色表示框架首选。点击节点或表格查看候选全文与逐项评价理由。</p><div id="graph"></div></section>
<section><h2>候选列表</h2><p class="muted">科研价值完整列为事实证据支持度、成立后价值、验证可行性三项，各0–5分，分别保留。DepMap 使用原始选择性差值，可为负数；Open Targets 为0–1关联分。缺失和未评价不按0分显示。窗口较窄时可横向滚动表格查看全部指标。</p><div style="overflow:auto"><table id="cards"></table></div></section><article id="detail"></article>
<script type="application/json" id="data">__DATA__</script><script>
const runs=JSON.parse(document.getElementById('data').textContent), $=id=>document.getElementById(id);
const mechanismDimensions=[['drug_target_grounding','药物—靶点依据'],['target_pathway_coherence','靶点—通路连贯性'],['pathway_cancer_relevance','通路—癌种关联'],['causal_reasoning_discipline','因果推理严谨性'],['testability_falsifiability','可检验和可证伪性']];
const valueDimensions=[['evidence_support','事实证据支持度'],['conditional_scientific_value','成立后价值'],['experimental_feasibility','验证可行性']];
const databaseMetrics=[['depmap_selectivity','DepMap 选择性'],['ot_direct','Open Targets 直接关联'],['ot_indirect','Open Targets 含下位概念关联']];
function number(value,digits=2,missing='未评价'){return typeof value==='number'&&Number.isFinite(value)?String(Number(value.toFixed(digits))):missing;}
function el(tag,text,cls){const x=document.createElement(tag);if(text!==undefined)x.textContent=text;if(cls)x.className=cls;return x;}
function para(parent,label,text){parent.append(el('h3',label),el('pre',text||'未明确/未完成'));}
const select=$('run');runs.forEach((r,i)=>{let o=el('option',`${r.cohort} / ${r.task_id} / ${r.method} (${r.status})`);o.value=i;select.append(o);});
function databaseValue(c,key){return c.database_scores?number(c.database_scores[key],6,'缺失'):'未评价';}
function scoreTable(parent,dimensions,metrics,coverage){const table=el('table'),head=el('tr');['指标','首选','池内最佳','选择损失',...(coverage?['可评分候选']:[])].forEach(t=>head.append(el('th',t)));table.append(head);
for(const [key,label]of dimensions){const m=metrics?.[key],row=el('tr');row.append(el('td',label));for(const field of ['selected','pool_best','selection_loss'])row.append(el('td',number(m?.[field],6,'未完成/缺失'),'number'));if(coverage)row.append(el('td',m?`${m.scorable_candidates}/${m.valid_candidates}`:'未评价'));table.append(row);}parent.append(table);}
function showCard(r,c){const box=$('detail');box.replaceChildren();box.append(el('h2',`${c.candidate_id} · ${c.drug}`));
para(box,'主要靶点',`${c.primary_target} (${c.primary_target_status})；全部声称靶点：${(c.targets||[]).join(', ')}`);
for(const [k,n] of [['hypothesis','假设'],['mechanism','作用机制'],['prediction','可检验预测'],['rationale','理由']])para(box,n,c[k]);
para(box,'引用',JSON.stringify(c.support,null,2));
if(c.target_alignment)para(box,'独立靶点资料对照（不是药效分）',JSON.stringify(c.target_alignment,null,2));
box.append(el('h3','数据库外部指标'));const dbTable=el('table');for(const [key,label]of databaseMetrics){const row=el('tr');row.append(el('th',label),el('td',databaseValue(c,key),'number'));dbTable.append(row);}box.append(dbTable);
if(c.judgment){const j=c.judgment;box.append(el('h3',`机制均分 ${number(j.mechanism_quality_mean)} / 5；不确定性 ${j.uncertainty}`));
for(const [title,dimensions]of [['五项机制评价',mechanismDimensions],['完整科研价值判断（三项分别保留）',valueDimensions]]){box.append(el('h2',title));for(const [key,label]of dimensions){const v=j.scores[key];if(v)para(box,`${label}：${number(v.score)}/5`,v.reason+'\n证据 ID：'+v.evidence_refs.join(', ')+'\n缺失环节：'+v.missing_links.join('；'));}}para(box,'总评',j.overall_comment);}
else para(box,'独立评价','未完成评价，未补零分。');
const refs=new Set((c.support||[]).map(s=>s.source_id));for(const p of r.records||[])if(refs.has(p.id))para(box,p.id+' · '+p.title,p.abstract);
box.scrollIntoView({behavior:'smooth',block:'start'});}
function graph(r){const ns='http://www.w3.org/2000/svg', area=$('graph');area.replaceChildren();let levels={},rows={};
for(const c of r.candidates){const parents=(c.parents||[]).filter(p=>levels[p]!==undefined);levels[c.candidate_id]=parents.length?Math.max(...parents.map(p=>levels[p]))+1:0;(rows[levels[c.candidate_id]]??=[]).push(c);}
const width=Math.max(600,...Object.values(rows).map(x=>x.length*220)),height=(Math.max(0,...Object.keys(rows).map(Number))+1)*125+30;
const svg=document.createElementNS(ns,'svg');svg.setAttribute('width',width);svg.setAttribute('height',height);const coords={};
for(const [level,cs]of Object.entries(rows))cs.forEach((c,i)=>coords[c.candidate_id]={x:20+i*220,y:20+Number(level)*125});
for(const c of r.candidates)for(const p of c.parents||[]){if(!coords[p])continue;const a=coords[p],b=coords[c.candidate_id],line=document.createElementNS(ns,'line');for(const[k,v]of Object.entries({x1:a.x+95,y1:a.y+78,x2:b.x+95,y2:b.y,stroke:'#8ba0b0','stroke-width':2}))line.setAttribute(k,v);svg.append(line);}
for(const c of r.candidates){let a=coords[c.candidate_id],g=document.createElementNS(ns,'g'),rect=document.createElementNS(ns,'rect');
for(const[k,v]of Object.entries({x:a.x,y:a.y,width:195,height:78,rx:8,fill:c.selected?'#d0eddb':'#edf4fa',stroke:c.selected?'#287843':'#9bb0c0'}))rect.setAttribute(k,v);g.append(rect);
[c.candidate_id+' · '+c.drug,c.operator||'未记录操作',c.primary_target].forEach((label,i)=>{const t=document.createElementNS(ns,'text');t.setAttribute('x',a.x+8);t.setAttribute('y',a.y+19+i*22);t.textContent=label.length>26?label.slice(0,25)+'…':label;g.append(t);});g.style.cursor='pointer';g.addEventListener('click',()=>showCard(r,c));svg.append(g);}area.append(svg);}
function render(){const r=runs[Number(select.value)],overview=$('overview');overview.replaceChildren();overview.append(el('h2',`${r.task_id} / ${r.method}`));
overview.append(el('p',`状态 ${r.status}；搜索模型 ${r.search_model}；候选数 ${r.candidates.length}；首选 ${r.selected||'无'}。`));
if(r.summary)overview.append(el('p',`LLM覆盖率 ${Math.round(r.summary.coverage*100)}%；机制均分 Selected ${number(r.summary.selected_mechanism_quality)}；Pool Best ${number(r.summary.pool_best_mechanism_quality)}；Loss ${number(r.summary.mechanism_selection_loss)}。`));
if(r.error)overview.append(el('p',r.error,'warn'));overview.append(el('p',`搜索 API ${r.cost.api_calls} 次；Token ${r.cost.total_tokens.toLocaleString()}；耗时 ${r.cost.elapsed_seconds.toFixed(1)} 秒；USD ${r.cost.usd}。`));
const panels=el('div',undefined,'metric-panels'),valuePanel=el('div'),dbPanel=el('div');valuePanel.append(el('h3','科研价值三维（各0–5）'));scoreTable(valuePanel,valueDimensions,r.summary?.dimensions,false);dbPanel.append(el('h3','数据库外部评价'));scoreTable(dbPanel,databaseMetrics,r.database_summary,true);panels.append(valuePanel,dbPanel);overview.append(panels);
const table=$('cards');table.replaceChildren();const thead=el('thead'),header=el('tr'),subheader=el('tr');for(const label of ['候选','药物','主要靶点','机制分（0–5）']){const th=el('th',label);th.rowSpan=2;header.append(th);}for(const [label,cls]of [['科研价值三维（各0–5）','value-group'],['数据库外部指标','database-group']]){const th=el('th',label,cls);th.colSpan=3;header.append(th);}const last=el('th','首选');last.rowSpan=2;header.append(last);for(const [key,label]of valueDimensions)subheader.append(el('th',label,'value-group'));for(const [key,label]of databaseMetrics)subheader.append(el('th',label,'database-group'));thead.append(header,subheader);table.append(thead);const tbody=el('tbody');
for(const c of r.candidates){const row=el('tr',undefined,c.selected?'pick':'');const td=el('td'),b=el('button',c.candidate_id);b.onclick=()=>showCard(r,c);td.append(b);row.append(td,el('td',c.drug),el('td',c.primary_target),el('td',number(c.judgment?.mechanism_quality_mean),'number'));for(const [key]of valueDimensions)row.append(el('td',number(c.judgment?.scores?.[key]?.score),'number'));for(const [key]of databaseMetrics){const cell=el('td',databaseValue(c,key),'number');if(typeof c.database_scores?.[key]==='number')cell.title=`原始值：${c.database_scores[key]}`;row.append(cell);}row.append(el('td',c.selected?'是':''));tbody.append(row);}table.append(tbody);graph(r);$('detail').replaceChildren(el('p','点击候选，核对机制、完整科研价值三项、数据库指标、预测和引文。'));}
select.addEventListener('change',render);if(runs.length)render();
</script></html>'''
    Path(path).write_text(page.replace("__DATA__", payload), encoding="utf-8")
