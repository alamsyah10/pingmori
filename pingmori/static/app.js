'use strict';
const $ = id => document.getElementById(id);
let token = sessionStorage.getItem('pingmori-admin') || '';
let busy = false;
let keyValue = '';
async function api(path, method='GET', data) {
  const response = await fetch('/api/v1'+path, {method, headers:{Authorization:'Bearer '+token,'Content-Type':'application/json'},body:data===undefined?undefined:JSON.stringify(data),cache:'no-store'});
  if (!response.ok) { let detail; try { detail=(await response.json()).detail; } catch {} throw new Error(typeof detail==='string'?detail:JSON.stringify(detail||response.status)); }
  return response.json();
}
function error(e) { $('error').textContent=e.message; $('error').hidden=false; }
function time(v) { return v?new Date(v).toLocaleString():'—'; }
function td(value) { const el=document.createElement('td'); el.textContent=value??'—'; return el; }
function status(value) { const el=td(''); const tag=document.createElement('span'); tag.className='status '+value; tag.textContent=value; el.append(tag); return el; }
function button(label, handler) { const b=document.createElement('button'); b.type='button'; b.className='secondary'; b.textContent=label; b.addEventListener('click',async()=>{try{await handler();}catch(e){error(e);}}); return b; }
function rows(id, records, render, columns) { const target=$(id);target.replaceChildren(); if(!records.length){const r=document.createElement('tr');const c=td('No records yet');c.colSpan=columns;r.append(c);target.append(r);return;} for(const record of records){const r=document.createElement('tr');r.append(...render(record));target.append(r);} }
function showKey(id,key) { keyValue=key;$('key-text').textContent='Monitor ID: '+id+'\nMonitor key: '+key;$('key-box').hidden=false; }
async function history(m){ const checks=await api('/monitors/'+m.id+'/checks');$('history-title').textContent=m.name+' · recent checks';$('history').hidden=false;rows('history-rows',checks,c=>[td(time(c.created_at)),td(c.status_code),td(c.latency_ms===null?'—':c.latency_ms+' ms'),status(c.ok?'healthy':'down')],4); }
async function refresh(){ if(busy||!token)return;busy=true;try{
  const [s,ms,js,is,ns]=await Promise.all(['/summary','/monitors','/jobs','/incidents','/notifications'].map(p=>api(p)));
  $('stat-monitors').textContent=s.monitors;$('stat-uptime').textContent=s.uptime_24h===null?'—':s.uptime_24h+'%';$('stat-latency').textContent=s.latency_24h===null?'—':s.latency_24h+' ms';$('stat-incidents').textContent=s.open_incidents;
  const names=new Map(ms.map(m=>[m.id,m.name]));
  rows('monitor-rows',ms,m=>{const name=td(m.name);const id=document.createElement('small');id.textContent=m.id;name.append(id);const actions=td('');if(m.kind==='http'){actions.append(button('History',()=>history(m)));}else{actions.append(button('Rotate key',async()=>{if(!confirm('Invalidate the current key?'))return;const k=await api('/monitors/'+m.id+'/rotate-key','POST');showKey(m.id,k.ingest_key);}));}actions.append(button(m.enabled?'Pause':'Resume',async()=>{await api('/monitors/'+m.id+(m.enabled?'/pause':'/resume'),'POST');await refresh();}));return [name,td(m.kind),status(!m.enabled?'paused':m.kind==='job'?(m.last_seen?'receiving':'pending'):m.status),td(time(m.last_seen)),actions];},5);
  rows('job-rows',js,j=>[td(names.get(j.monitor_id)),td(j.run_id),status(j.status),td(time(j.last_seen))],4);
  rows('incident-rows',is,i=>{const a=td('');if(i.run_id&&!i.closed_at)a.append(button('Acknowledge',async()=>{await api('/incidents/'+i.id+'/acknowledge','POST');await refresh();}));return [td(i.monitor_name),td(i.reason),td(time(i.opened_at)),status(i.closed_at?'closed':'open'),a];},5);
  rows('notice-rows',ns,n=>[td(n.message),status(n.state),td(n.attempts),td(time(n.created_at))],4);
  $('error').hidden=true;$('workspace').hidden=false;$('login').hidden=true;$('disconnect').hidden=false;
}catch(e){error(e);}finally{busy=false;}}
$('login-form').addEventListener('submit',async e=>{e.preventDefault();token=$('token').value;try{await api('/summary');sessionStorage.setItem('pingmori-admin',token);$('token').value='';await refresh();}catch(e){token='';error(e);}});
$('disconnect').addEventListener('click',()=>{sessionStorage.removeItem('pingmori-admin');location.reload();});
$('refresh').addEventListener('click',refresh);
function fields(){const k=$('kind').value;$('url-field').hidden=k!=='http';$('interval-field').hidden=k==='job';$('grace-field').hidden=k!=='heartbeat';$('timeout-field').hidden=k==='heartbeat';$('queue-field').hidden=k!=='job';$('url-field').querySelector('input').required=k==='http';}
$('kind').addEventListener('change',fields);fields();
$('create-form').addEventListener('submit',async e=>{e.preventDefault();const f=new FormData(e.target);const k=f.get('kind');const data={name:f.get('name'),kind:k,url:k==='http'?f.get('url'):null,interval:Number(f.get('interval')),timeout:Number(f.get('timeout')),grace:Number(f.get('grace')),queue_timeout:Number(f.get('queue_timeout'))};try{const m=await api('/monitors','POST',data);if(m.ingest_key)showKey(m.id,m.ingest_key);e.target.reset();fields();await refresh();}catch(e){error(e);}});
$('copy-key').addEventListener('click',async()=>{try{await navigator.clipboard.writeText(keyValue);}catch(e){error(e);}});
$('hide-key').addEventListener('click',()=>{keyValue='';$('key-text').textContent='';$('key-box').hidden=true;});
if(token)refresh();setInterval(refresh,10000);
