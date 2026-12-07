"""Client-side snapshot-bound code navigation script for the legacy HTML projection."""

NAVIGATION_SCRIPT = r"""
const nav=report.navigation, navPanel=get('nav-body'), trail=[];
function action(label, fn){
 const b=el('button',label); b.type='button'; b.onclick=fn; return b;
}
function link(label, page){return action(label,()=>visit(page));}
function navControls(){
 for(const key of ['nav-back','nav-home'])get(key).hidden=!trail.length;
}
function visit(build){
 trail.push({nodes:[...navPanel.childNodes],y:navPanel.scrollTop,windowY:window.scrollY,active:document.activeElement});
 navPanel.replaceChildren();build();navPanel.scrollTop=0;navControls();get('navigator').scrollIntoView({block:'start'});
}
function back(){
 const prev=trail.pop();if(!prev)return;
 navPanel.replaceChildren(...prev.nodes);navPanel.scrollTop=prev.y;navControls();
 prev.active?.focus({preventScroll:true});window.scrollTo(0,prev.windowY);
}
get('nav-back').onclick=back;get('nav-home').onclick=()=>{while(trail.length)back();};
function navList(title,items,label,display,{search=false,open=false}={}){
 const section=el('details'), heading=el('summary'), body=el('div'); section.append(heading,body);
 let limit=30,q='';
 function fill(){
  const matches=q?items.filter(x=>label(x).toLowerCase().includes(q)):items;
  const shown=matches.slice(0,limit); heading.textContent=title+' · '+(section.open?shown.length+' of ':'')+matches.length+
   (q?' ('+items.length+' total)':'');
  body.replaceChildren();if(!section.open)return;
  for(const item of shown){const row=el('div');row.append(display(item));body.append(row);}
  if(matches.length>limit)body.append(action('Show more',()=>{limit+=30;fill()}));
 }
 if(search){const input=el('input');input.type='search';input.placeholder='Filter '+title.toLowerCase();
  input.setAttribute('aria-label',input.placeholder);input.oninput=()=>{q=input.value.toLowerCase();limit=30;fill()};
  section.insertBefore(input,body);}
 section.open=open;section.ontoggle=fill;navPanel.append(section);fill();
}
function fileLink(path){return link(path,()=>filePage(path));}
function moduleLink(key){return link(byId.get(key)?.name||key,()=>modulePage(key));}
function sourceLink(path,line){return link(path+':'+line,()=>sourcePage(path,line));}
function sourcePage(path,line){
 navPanel.append(el('h3',path+':'+line),el('small','Snapshot '+report.snapshot_identity));
 const pre=el('pre'), lines=nav.sources[path].split(/\r\n|\r|\n/);
 for(let i=0;i<lines.length;i++)pre.append(el(i+1===line?'mark':'span',(i+1)+'  '+lines[i]));
 navPanel.append(pre);requestAnimationFrame(()=>{if(pre.isConnected)pre.querySelector('mark')?.scrollIntoView({block:'center'})});
}
function locations(rows){
 navList('Source locations',rows,e=>e.file+':'+e.line+' '+(e.call_expression||e.target_symbol||''),
  e=>{const row=el('span');row.append(sourceLink(e.file,e.line),
    el('small',e.kind+' · '+e.relation_modality+' · '+e.soundness+' · '+(e.source_symbol||e.file)+' → '+
     (e.target_symbol||e.call_expression||e.target_file||'unknown')));return row;},{search:true,open:true});
}
function channelPage(edge){
 navPanel.append(el('h3',edge.source+' → '+edge.target),moduleLink(edge.source),moduleLink(edge.target));
 for(const issue of edge.issues)navPanel.append(el('p',issue.rule_id+' · '+issue.severity));
 locations(edge.locations.map(i=>report.locations[i]));
}
function modulePage(key){
 const mod=byId.get(key);if(!mod)return;
 navPanel.append(el('h3',(mod.name||key)+' · '+key),el('small',mod.contract_origin||'Observed file'));
 const paths=mod.members.map(p=>p.split('::')[0]).filter(p=>nav.files.includes(p));
 navList('Member files',paths,p=>p,fileLink,{search:true,open:true});
 const children=report.nodes.filter(n=>n.parent===key);
 if(children.length)navList('Child modules',children,n=>n.name,n=>moduleLink(id(n)),{open:true});
 const api=report.symbols.filter(s=>paths.includes(s.file)&&isPublic(s));
 navList('Public symbols',api,s=>s.symbol_identity,symbolLink,{search:true});
 const declared=(nav.interfaces||[]).filter(i=>i.module===key);
 if(declared.length)navList('Contract interfaces',declared,i=>i.qualified_name,i=>{
  const s=report.symbols.find(s=>paths.includes(s.file)&&s.symbol_identity===i.qualified_name);
  return s?symbolLink(s):el('code',i.qualified_name+' · no located definition');
 },{search:true});
 for(const [title,side] of [['Direct dependencies','source'],['Direct users','target']]){
  const edges=report.edges.filter(e=>e[side]===key);
  navList(title,edges,e=>e.source+' → '+e.target,channel,{open:true});}
}
function isPublic(s){
 const module=s.file.replace(/^src\//,'').replace(/\.py$/,'').replace(/\/__init__$/,'').replaceAll('/','.');
 return (report.exports[s.file]||[]).some(name=>s.symbol_identity===module+'.'+name);
}
function symbolLink(s){return link(s.symbol_identity+' · L'+s.line,()=>symbolPage(s));}
function relationLists(rows,file,symbol){
 for(const [title,incoming] of [['Direct dependencies',false],['Direct users',true]]){
  const groups=new Map();
  for(const e of rows){
   const path=incoming?e.target_file:e.file, ident=incoming?e.target_symbol:e.source_symbol;
   if(path!==file||(symbol&&ident!==symbol))continue;
   const other=incoming?e.file:e.target_file, otherName=incoming?e.source_symbol:e.target_symbol;
   const key=JSON.stringify([other,otherName||e.call_expression]);
   if(!groups.has(key))groups.set(key,{other,otherName,label:(otherName||e.call_expression||'unknown')+
    (other?' · '+other:''),rows:[]});
   groups.get(key).rows.push(e);
  }
  navList(title,[...groups.values()],g=>g.label,g=>link(g.label+' ('+g.rows.length+')',()=>{
   navPanel.append(el('h3',title+' · '+g.label));
   if(g.other&&Object.hasOwn(nav.sources,g.other))navPanel.append(fileLink(g.other));
   for(const s of report.symbols.filter(s=>s.file===g.other&&s.symbol_identity===g.otherName))navPanel.append(symbolLink(s));
   locations(g.rows);
  }),{search:true});
 }
}
function filePage(path){
 navPanel.append(el('h3',path),sourceLink(path,1));
 for(const [title,members] of [['Observed grouping',nav.observed],['Contract membership',nav.declared]]){
  const key=members[path];
  if(!key)continue;const row=el('p',title+' · ');
  row.append(byId.has(key)&&byId.get(key).members.includes(path)?moduleLink(key):link(key,()=>{
   navPanel.append(el('h3',title+' · '+key));navList('Member files',nav.files.filter(p=>members[p]===key),
    p=>p,fileLink,{open:true,search:true});
  }));navPanel.append(row);
 }
 if(!nav.observed[path]&&!nav.declared[path])navPanel.append(el('p','No module membership recorded'));
 const syms=report.symbols.filter(s=>s.file===path);
 navList('Symbols',syms,s=>s.symbol_identity,symbolLink,{open:true,search:true});
 relationLists(report.locations,path);
}
function symbolPage(s){
 navPanel.append(el('h3',s.symbol_identity),fileLink(s.file),sourceLink(s.file,s.line));
 if(s.signature)navPanel.append(el('code',s.signature));
 const imports=report.locations.filter(e=>e.file===s.file&&e.line===s.line&&e.kind==='import'&&e.target_file);
 for(const e of imports){const row=el('p','Imported from ');
  const target=report.symbols.find(t=>t.file===e.target_file&&t.symbol_identity===e.target_symbol);
  row.append(target?symbolLink(target):fileLink(e.target_file));navPanel.append(row);}
 relationLists(report.locations,s.file,s.symbol_identity);
}
function overview(){
 navPanel.append(el('h3',nav.repository),el('small',nav.patterns.join(', ')+' · '+nav.files.length+' selected files'));
 navList('Project entries',nav.entries,e=>e.label,e=>link(e.label+' · '+e.basis,()=>{
  const s=report.symbols.find(s=>s.file===e.file&&s.symbol_identity===e.symbol&&s.line===e.line);
  if(s)symbolPage(s);else filePage(e.file);
 }),{open:true});
 const mods=report.nodes.filter(n=>!nav.files.includes(id(n)));
 navList(report.design_source==='observation'?'Observed modules (directory or dependency grouping)':'Modules',
  mods,n=>n.name||id(n),n=>moduleLink(id(n)),{open:true});
 navList('All files',nav.files,p=>p,fileLink,{search:true});
}
if(nav){
 get('navigator').hidden=false;overview();
 const unresolved=report.locations.filter(e=>e.relation_modality==='unknown');
 const groups=new Map();
 for(const e of unresolved){const label=e.resolution_note||'Target undetermined';
  if(!groups.has(label))groups.set(label,[]);groups.get(label).push(e);}
 const section=get('blind-spots');
 section.querySelector('summary').textContent='Unresolved observations · '+unresolved.length+' total';
 for(const [label,rows] of groups)section.append(link(label+' ('+rows.length+')',()=>locations(rows)));
}
"""
