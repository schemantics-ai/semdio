"""Offline review of one XML sheet. No source data leaves the generated file."""

import argparse
import json
from pathlib import Path

from .native_xml import _LIMIT, _inspect, _parse
from .xml_graphics import _render


def review_html(raw):
    """Return a self-contained review page with the complete embedded source."""
    root, _ = _parse(raw)
    report = _inspect(root)
    try:
        svg, warnings = _render(root)
    except ValueError as error:
        svg = "<p>Drawing unavailable</p>"
        warnings = [str(error)]
    report.update(xml=raw.decode("utf8"), warnings=warnings)
    payload = (
        json.dumps(report, ensure_ascii=True)
        .replace("<", r"\u003c")
        .replace(">", r"\u003e")
        .replace("&", r"\u0026")
    )
    return _PAGE.replace("@DATA@", payload).replace("@DRAWING@", svg, 1)


_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>Semdio · XML review</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f5f6f7;color:#16191c;font:14px/1.45 system-ui,sans-serif}
header,.row,nav{display:flex;align-items:center;gap:10px}header{padding:17px 3%;background:white;border-bottom:1px solid #dedfe1}
header strong{font-size:22px;letter-spacing:-1px}small{color:#626971}header span{margin-left:auto;font:12px monospace}
main{max-width:1800px;margin:22px auto;padding:0 3%}section,aside{border:1px solid #dedfe1;border-radius:16px;background:white;min-width:0;overflow:hidden}
.grid{display:grid;grid-template-columns:minmax(0,1fr) 320px;gap:15px}
.row,nav{padding:13px 16px;border-bottom:1px solid #edeef0;flex-wrap:wrap}.row strong{margin-right:auto}
button,input{color:inherit;background:white;border:1px solid #dcdfe3;font:inherit;padding:7px 11px;border-radius:8px}
button{cursor:pointer}button:hover{background:#eff2f4}button.active{background:#dcf78e;border-color:#cce77e}
#canvas{overflow:auto;height:clamp(360px,64vh,1050px);padding:15px}svg{width:100%;height:100%;display:block;margin:auto}
svg [data-object]{cursor:pointer}svg .chosen{stroke:#0064dc;stroke-width:.85}svg text.chosen{fill:#0049b2;stroke:none;font-weight:bold}
aside{display:flex;flex-direction:column}input{width:100%}#list{overflow:auto;height:clamp(300px,56vh,970px);padding:7px}
#list button{display:block;width:100%;text-align:left;border:0;margin-bottom:3px;overflow-wrap:anywhere}#list small{display:block}
section.detail{margin-top:15px}#record{padding:14px;display:flex;gap:14px;flex-wrap:wrap;align-items:center;overflow-wrap:anywhere}
pre{white-space:pre-wrap;overflow-wrap:anywhere;margin:0;font-size:12px;background:#181b20;color:#e6edf2;padding:18px;max-height:320px;overflow:auto}
#notice{color:#626971;padding:0 0 14px}#record strong{font-size:17px}nav button{flex-grow:1}
@media(max-width:800px){.grid{grid-template-columns:1fr}#list{height:190px}#canvas{height:auto;max-height:52vh;min-height:160px}header small{display:none}main{margin-top:10px}#record{gap:7px}.row{padding:10px}}
</style></head><body>
<header><strong>Semdio</strong><small> / XML review</small><span id="profile"></span></header>
<main><div id="notice"></div><div class="grid"><section><div class="row"><strong>Drawing</strong><button id="minus" aria-label="Zoom out">−</button><button id="fit">Fit</button><button id="plus" aria-label="Zoom in">+</button></div>
<div id="canvas">@DRAWING@</div></section><aside><nav><button id="all">Objects</button><button id="problems">Issues</button><input type="search" id="search" aria-label="Filter by tag, ID or class" placeholder="Filter by tag, ID or class"></nav><div id="list"></div></aside></div>
<section class="detail"><div id="record"></div><details><summary class="row">XML source</summary><pre id="source"></pre></details></section></main>
<script type="application/json" id="data">@DATA@</script><script>
const $=id=>document.getElementById(id), data=JSON.parse($('data').textContent);
const xml=new DOMParser().parseFromString(data.xml,'application/xml'), nodes=new Map();
for(const el of xml.querySelectorAll('[ID],[id]'))nodes.set(el.getAttribute('ID')||el.getAttribute('id'),el);
const objects=new Map(Object.entries(data.objects)),segments=new Map(data.segments.map(s=>[s.id,s]));
const items=[...objects.keys()].sort((a,b)=>Number(Boolean(objects.get(b).tag))-Number(Boolean(objects.get(a).tag)));
let selected='',issues=false,zoom=1;
$('profile').textContent=data.profile;
$('notice').textContent=items.length+' IDs   ·   '+data.segments.length+' pipe segments   ·   '+data.issues.length+' findings   ·   '+['Schematic preview',...new Set(data.warnings)].join(' · ');
$('problems').textContent='Issues ('+data.issues.length+')';
function add(parent,tag,text){const e=document.createElement(tag);e.textContent=text;parent.append(e);return e}
function choose(id,issue){
 selected=id;
 const obj=objects.get(id), rec=$('record');rec.replaceChildren();
 add(rec,'strong',obj?.tag||id||'Document');add(rec,'span',obj?.kind||'');add(rec,'small',id||'');
 if(issue)add(rec,'span',JSON.stringify(issue));
 function link(label,key){if(objects.has(key))add(rec,'button',label+' · '+key).onclick=()=>choose(key)}
 if(obj?.parent)link('Parent',obj.parent);
 const segment=segments.get(id);
 if(segment){link('Start',segment.start);link('End',segment.end)}
 for(const s of data.segments)if(s.start===id||s.end===id)link('Pipe',s.id);
 const related=new Set();
 for(const ref of data.references){
  if(ref.owner===id&&objects.has(ref.target))related.add(ref.target);
  if(ref.target===id&&objects.has(ref.owner))related.add(ref.owner);
 }
 related.delete(id);
 if(related.size){
  const more=add(rec,'details','');add(more,'summary',related.size+' references');
  for(const key of related)add(more,'button',key).onclick=()=>choose(key);
 }
 $('source').textContent=nodes.has(id)?new XMLSerializer().serializeToString(nodes.get(id)):data.xml;
 let matches=0;
 for(const el of document.querySelectorAll('svg [data-object]')){
  const hit=!!id&&el.dataset.object===id;el.classList.toggle('chosen',hit);if(hit)matches++;
 }
 if(id&&!matches)add(rec,'small','No direct graphic');
 for(const b of $('list').children)b.classList.toggle('active',b.dataset.id===id);
}
function list(){
 $('all').classList.toggle('active',!issues);$('problems').classList.toggle('active',issues);
 const q=$('search').value.toLowerCase(), list=$('list');list.replaceChildren();
 for(const value of (issues?data.issues:items)){
  const id=issues?(value.segment||value.object):value,obj=objects.get(id);
  const a=issues?value.reason:obj?.tag||id,b=issues?[id,value.side,value.field,value.target].filter(Boolean).join(' · '):[id,obj.kind].join(' · ');
  if(!(a+' '+b).toLowerCase().includes(q))continue;
  const btn=add(list,'button',a);btn.dataset.id=id||'';add(btn,'small',b);btn.onclick=()=>choose(id,issues?value:null);
  btn.classList.toggle('active',id===selected);
 }
 if(!list.children.length)add(list,'small','No matches');
}
$('search').oninput=list;
for(const name of ['all','problems'])$(name).onclick=()=>{issues=name==='problems';$('search').value='';list()};
$('canvas').onclick=e=>{const target=e.target.closest('[data-object]');if(target)choose(target.dataset.object)};
function resize(n){zoom=Math.min(8,Math.max(.5,n));const svg=document.querySelector('svg');if(svg){svg.style.width=svg.style.height=(zoom*100)+'%'}}
$('plus').onclick=()=>resize(zoom*1.5);$('minus').onclick=()=>resize(zoom/1.5);$('fit').onclick=()=>resize(1);
list();choose(items[0]);
</script></body></html>"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with args.source.open("rb") as stream:
        page = review_html(stream.read(_LIMIT + 1))
    with args.output.open("x", encoding="utf8") as target:
        target.write(page)


if __name__ == "__main__":
    main()
