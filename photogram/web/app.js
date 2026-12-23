const $=s=>document.querySelector(s),$$=s=>[...document.querySelectorAll(s)];
const esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const B=n=>n>=1e9?(n/1e9).toFixed(2)+' GB':n>=1e6?(n/1e6).toFixed(1)+' MB':Math.max(1,Math.round(n/1e3))+' KB';
const T=s=>{if(!isFinite(s)||s<0)return '--';s=Math.round(s);const h=s/3600|0,m=s%3600/60|0;return h?h+'h '+m+'m':m?m+'m '+s%60+'s':s+'s'};
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
async function api(u,o={}){o.headers={...(o.headers||{}),'X-CSRF':CSRF};const r=await fetch(u,o);
 if(r.status===401){location='/login';throw new Error('auth')}return r.json()}
function xhr(url,blob,onp){return new Promise((res,rej)=>{const x=new XMLHttpRequest();x.open('POST',url);
 x.setRequestHeader('X-CSRF',CSRF);x.setRequestHeader('Content-Type','application/octet-stream');
 x.upload.onprogress=e=>onp(e.loaded);
 x.onload=()=>{if(x.status===200){onp(blob.size);res(JSON.parse(x.responseText))}else rej(new Error(x.status))};
 x.onerror=x.ontimeout=()=>rej(new Error('net'));x.send(blob)})}

function go(v,k){if(k){FILTER=k;SER=null}
 $$('nav a').forEach(x=>x.classList.toggle('on',x.dataset.v===v&&(v!=='lib'||x.dataset.k===FILTER)));
 $$('.view').forEach(x=>x.classList.toggle('on',x.id===v));if(v==='lib')load();if(v==='adm')loadAdm();if(v==='feed'&&FD.posts.length===0)loadFeed(true)}
$$('nav a').forEach(a=>a.onclick=()=>go(a.dataset.v,a.dataset.k));

/* ---- library ---- */
let MEDIA=[],ST={used:0,free:0},FILTER='all',SER=null;
const sk=m=>m.user_id+'|'+m.series,nm=k=>k.slice(k.indexOf('|')+1),SERN=()=>nm(SER);
const nat=(a,b)=>a.orig.localeCompare(b.orig,undefined,{numeric:true,sensitivity:'base'});
const KL={all:'All',video:'Video',audio:'Music',image:'Photos',series:'Series'};
async function load(){[MEDIA,ST]=await Promise.all([api('/api/media'),api('/api/stats')]);render()}
function render(){
 const q=$('#q').value.toLowerCase();
 $('#m1').textContent=MEDIA.length;$('#m2').textContent=B(ST.used);$('#m3').textContent=B(ST.free);
 $('#quota').textContent='Your storage: '+B(ST.mine)+(ST.quota?' of '+B(ST.quota):' (no limit)');
 $('#tabs').innerHTML=Object.keys(KL).map(k=>{const n=k==='all'?MEDIA.length:k==='series'?new Set(MEDIA.filter(m=>m.series).map(sk)).size:MEDIA.filter(m=>m.kind===k).length;
  return `<button data-k=${k} class="${k===FILTER?'on':''}">${KL[k]} ${n}</button>`}).join('');
 $$('#tabs button').forEach(b=>b.onclick=()=>go('lib',b.dataset.k));
 $$('nav a[data-v=lib]').forEach(a=>a.classList.toggle('on',a.dataset.k===FILTER));
 const L=vis(),flat=q||SER;
 $('#ttl').textContent=SER?SERN():KL[FILTER]==='All'?'Library':KL[FILTER];
 $('#sub').textContent=SER?'Plays in order, next episode starts automatically':FILTER==='series'?'Shows, albums and folders':new Date().toLocaleDateString([], {weekday:'long',year:'numeric',month:'long',day:'numeric'});
 const hue=s=>{let h=0;for(const c of s)h=(h*31+c.charCodeAt(0))%360;return h};
const grad=s=>{const h=hue(s);return `linear-gradient(135deg,hsl(${h},72%,48%),hsl(${(h+55)%360},78%,34%))`};
const fileRow=m=>`<div class=pc style="--g:${grad(m.stored)}" onclick="play(${m.id})"><div class=pt><span>${m.kind==='audio'?'&#9835; ':''}${m.ext.toUpperCase()}</span>${m.kind!=='audio'?`<img src="/thumb/${m.stored}" loading=lazy alt="" onerror="this.remove()">`:''}<div class=po><i>&#9654;</i></div></div>
<div class=pi><b title="${esc(m.orig)}">${esc(m.orig)}</b><small>${B(m.size)} &middot; ${esc(m.owner)}</small><div class=pa><a href="/media/${m.stored}?dl=1" onclick="event.stopPropagation()">Save</a>${m.mine?`<button onclick="event.stopPropagation();del(${m.id})">Delete</button>`:''}</div></div></div>`;
let h='';
 if(SER){const own=L.some(m=>m.mine);
  h=`<div class=crumb><button class="btn alt" onclick="SER=null;render()">&larr; Back</button><b>${esc(SERN())}</b><button class=btn onclick="playAll()">&#9654; Play all</button>${own?`<button class="btn alt del" onclick="delSer()">Delete series</button>`:''}</div>`+
   (L.length?L.map(fileRow).join(''):'<div class=empty>This series is empty.</div>')}
 else if(q){h=L.length?L.map(fileRow).join(''):'<div class=empty>No matches.</div>'}
 else{const g={},loose=[];L.forEach(m=>m.series?(g[sk(m)]=g[sk(m)]||[]).push(m):loose.push(m));
  h=Object.keys(g).sort((a,b)=>nm(a).localeCompare(nm(b),undefined,{numeric:true})).map(n=>{const a=g[n];
   const cv=a.find(x=>x.kind!=='audio');
   return `<div class="pc ser" style="--g:${grad(nm(n))}" data-s="${esc(n)}"><div class=pt><span>&#9776; ${a.length}</span>${cv?`<img src="/thumb/${cv.stored}" loading=lazy alt="" onerror="this.remove()">`:''}<div class=po><i>&#9654;</i></div></div>
   <div class=pi><b title="${esc(nm(n))}">${esc(nm(n))}</b><small>${a.length} file${a.length>1?'s':''} &middot; ${B(a.reduce((t,m)=>t+m.size,0))}</small></div></div>`}).join('')+(FILTER==='series'?'':loose.map(fileRow).join(''));
  if(!h)h=FILTER==='series'?'<div class=empty>No series yet. Open Upload and choose Series folder.</div>':'<div class=empty>Nothing here yet. Open Upload to add files.</div>'}
 $('#list').innerHTML=h;
 $$('#list .ser').forEach(r=>r.onclick=()=>{SER=r.dataset.s;render();scrollTo(0,0)})}
let SORT='name';$('#sort').onchange=()=>{SORT=$('#sort').value;render()};
$('#q').oninput=render;
let CUR=null;
function vis(){const q=$('#q').value.toLowerCase();let L=MEDIA.filter(m=>(FILTER==='all'||m.kind===FILTER||(FILTER==='series'&&m.series))&&(m.orig.toLowerCase().includes(q)||(m.series||'').toLowerCase().includes(q)));
 L.sort(SORT==='new'?(a,b)=>b.created-a.created:SORT==='size'?(a,b)=>b.size-a.size:nat);if(SER)L=L.filter(m=>sk(m)===SER).sort(nat);return L}
function step(d){const L=vis(),i=L.findIndex(m=>m.id===CUR);if(i<0||!L.length)return;play(L[(i+d+L.length)%L.length].id)}
function playAll(){const L=vis();if(L.length)play(L[0].id)}
function media(){return $('#mb video,#mb audio')}
async function play(id){CUR=id;const m=MEDIA.find(x=>x.id===id);let u='/media/'+m.stored;
 $('#mt').textContent=m.orig+' ('+m.ext.toUpperCase()+')';$('#modal').classList.add('open');
 if(m.kind==='video'&&(m.ext==='mkv'||m.ext==='mov')&&ST.ffmpeg){
  $('#pbar').style.display='none';$('#mb').innerHTML='<p class=note>Preparing for playback (first time only, large files take a while)...</p>';
  try{let r=await api('/api/remux/'+m.id,{method:'POST'});
   while(r.state==='working'){await sleep(2000);if(CUR!==id)return;r=await api('/api/remux/'+m.id,{method:'POST'})}
   if(CUR!==id)return;if(r.url)u=r.url}catch(e){if(CUR!==id)return}}
 $('#mb').innerHTML=m.kind==='video'?`<video controls autoplay playsinline src="${u}"></video>`
  :m.kind==='audio'?`<div class="badge k-audio">${m.ext.toUpperCase()}</div><audio controls autoplay src="${u}"></audio>`
  :`<img src="${u}" alt="">`;
 if((m.ext==='mkv'||m.ext==='mov')&&u.startsWith('/media/'))$('#mb').insertAdjacentHTML('beforeend','<p class=note>If it will not play, your browser may not support this format. Use Save and open it in VLC.</p>');
 $('#pbar').style.display=m.kind==='image'?'none':'flex';$('#shb').style.display=m.mine?'':'none';$('#fsb').style.display=m.kind==='audio'?'none':'';
 if(m.kind==='image'&&ST.photo_fs!==false){const mo=$('#modal');mo.classList.add('full');if(mo.requestFullscreen&&!document.fullscreenElement)mo.requestFullscreen().catch(()=>{})}
 else if(m.kind!=='image'&&!document.fullscreenElement)$('#modal').classList.remove('full');
 const md=media();if(md){md.playbackRate=+$('#rate').value;md.onended=()=>{const L=vis(),i=L.findIndex(m=>m.id===CUR);if(i>=0&&i<L.length-1)step(1)}}}
function closeM(){$('#modal').classList.remove('full');if(document.fullscreenElement)document.exitFullscreen().catch(()=>{});$('#modal').classList.remove('open');$('#mb').innerHTML='';CUR=null}
$('#pv').onclick=()=>step(-1);$('#nx').onclick=()=>step(1);
$('#rate').onchange=()=>{const md=media();if(md)md.playbackRate=+$('#rate').value};
document.addEventListener('keydown',e=>{if(!$('#modal').classList.contains('open')||/INPUT|SELECT/.test(e.target.tagName))return;
 const md=media(),k=e.key.toLowerCase();
 if(k==='escape')closeM();else if(k==='f')fs();else if(k==='n')step(1);else if(k==='p')step(-1);
 else if(!md&&$('#mb img')&&(k==='arrowright'||k==='arrowleft'))step(k==='arrowright'?1:-1);
 else if(md){if(k===' '){md.paused?md.play():md.pause()}else if(k==='arrowright')md.currentTime+=10;else if(k==='arrowleft')md.currentTime-=10;
  else if(k==='arrowup')md.volume=Math.min(1,md.volume+.1);else if(k==='arrowdown')md.volume=Math.max(0,md.volume-.1);
  else if(k==='f'&&md.requestFullscreen)md.requestFullscreen();else return;}
 else return;e.preventDefault()});
$('#mx').onclick=closeM;$('#modal').onclick=e=>{if(e.target.id==='modal')closeM()};
async function delSer(){if(confirm('Delete your files in "'+SERN()+'" from the server?')){await api('/api/delete_series',{method:'POST',body:new URLSearchParams({name:SERN(),uid:SER.split('|')[0]})});SER=null;load()}}
async function del(id){if(confirm('Delete this file from the server?')){await api('/api/delete/'+id,{method:'POST'});load()}}

/* ---- fullscreen + side panel ---- */
function fs(){const v=$('#mb video');
if(v){if(v.requestFullscreen)v.requestFullscreen();else if(v.webkitEnterFullscreen)v.webkitEnterFullscreen();else if(v.webkitRequestFullscreen)v.webkitRequestFullscreen();return}
if(!$('#mb img'))return;const m=$('#modal'),on=m.classList.toggle('full');
if(on&&m.requestFullscreen)m.requestFullscreen().catch(()=>{});else if(!on&&document.fullscreenElement)document.exitFullscreen().catch(()=>{})}
let TX=null;$('#mb').addEventListener('touchstart',e=>{TX=e.touches.length===1?e.touches[0].clientX:null},{passive:true});
$('#mb').addEventListener('touchend',e=>{if(TX===null||!$('#mb img'))return;const dx=e.changedTouches[0].clientX-TX;TX=null;if(Math.abs(dx)>70)step(dx<0?1:-1)},{passive:true});
$('#fsb').onclick=fs;$('#mb').addEventListener('click',e=>{if(e.target.tagName==='IMG')fs()});
document.addEventListener('fullscreenchange',()=>{if(!document.fullscreenElement)$('#modal').classList.remove('full')});
function sb(on){document.body.classList.toggle('nosb',!on);try{localStorage.setItem('sb',on?'1':'0')}catch(e){}}
$('#sbx').onclick=()=>sb(false);$('#sbo').onclick=()=>sb(true);
try{if(localStorage.getItem('sb')==='0')sb(false)}catch(e){}
/* ---- admin ---- */
let USERS=[];
const B0=n=>n?B(n):'0';
function renderStorage(s){
 const pct=s.total?Math.round(s.used/s.total*100):0,kn={video:'Video',audio:'Music',image:'Photos'};
 $('#stnote').textContent='Server disk: '+B(s.used)+' used of '+B(s.total)+' ('+pct+'%), '+B(s.free)+' free.'+(s.lib_dir?' Media library ('+s.lib_dir+'): '+B(s.lib_used)+' used of '+B(s.lib_total)+', '+B(s.lib_free)+' free.':'')+' Linked files stay in their original folder and use no extra space here.';
 $('#stbar').style.width=pct+'%';
 const c=[['Stored in library',s.uploads],['Linked (not copied)',s.linked],['Thumbnails',s.thumbs],['Converted videos (cache)',s.cache],['Unfinished uploads',s.tmp]];
 s.kinds.forEach(k=>c.push([(kn[k.kind]||k.kind)+' ('+k.n+' files)',k.s]));
 $('#stgrid').innerHTML=c.map(x=>`<div class=card><span class=lbl>${x[0]}</span><div class=big style="font-size:22px">${B0(x[1])}</div></div>`).join('');
 $('#toptbl').innerHTML='<tr><th>File<th>Size<th>Owner<th>Where</tr>'+s.top.map(t=>`<tr><td>${esc(t.orig)}<td>${B(t.size)}<td>${esc(t.owner)}<td>${t.linked?'linked':'library'}</tr>`).join('')}
/* ---- admin: photos ---- */
function phFill(u){$('#phOn').checked=!!u.photos;$('#phFs').checked=!!u.photo_fs;$('#phQ').value=u.photo_q;$('#phQv').textContent=u.photo_q;$('#phMax').value=String(u.photo_max)}
$('#phQ').oninput=()=>{$('#phQv').textContent=$('#phQ').value};
const phBody=x=>new URLSearchParams({quality:$('#phQ').value,maxside:$('#phMax').value,photos:$('#phOn').checked?1:0,fullscreen:$('#phFs').checked?1:0,...x});
$('#phSave').onclick=async()=>{const r=await api('/api/admin/photo_settings',{method:'POST',body:phBody()});$('#phSt').textContent=r.error||'Saved.';if(!r.error)ST.photo_fs=$('#phFs').checked};
async function phRun(dry){
 if(!dry&&!confirm('Recompress your library photos at quality '+$('#phQ').value+'? This rewrites the files and cannot be undone. Tip: run Preview first.'))return;
 const b=$$('#phPrev,#phGo');b.forEach(x=>x.disabled=true);
 try{let r=await api('/api/admin/recompress',{method:'POST',body:phBody({dry:dry?1:0})});
  while(r.state==='running'){$('#phSt').textContent=(dry?'Checking ':'Recompressing ')+r.done+' of '+r.total+' photos...';await sleep(1000);r=await api('/api/admin/recompress/status')}
  $('#phSt').textContent=r.state==='error'?r.msg:(dry?'Preview: would save ':'Saved ')+B0(r.saved)+' on '+r.changed+' of '+r.total+' photos.'+(dry?' Nothing was changed.':'');
  if(!dry)loadAdm()}
 catch(e){$('#phSt').textContent='Failed: '+e.message}
 b.forEach(x=>x.disabled=false)}
$('#phPrev').onclick=()=>phRun(true);$('#phGo').onclick=()=>phRun(false);
$('#clrcache').onclick=async()=>{if(!confirm('Delete converted video copies? They are rebuilt when someone plays the video again.'))return;
 const r=await api('/api/admin/clear_cache',{method:'POST'});$('#clrst').textContent='Freed '+B0(r.freed)+' ('+r.n+' files)';loadAdm()};
$('#prune').onclick=async()=>{const r=await api('/api/admin/prune',{method:'POST'});
 if(!r.missing){$('#clrst').textContent='No missing files.';return}
 if(!confirm(r.missing+' library entr'+(r.missing>1?'ies point':'y points')+' to files that no longer exist (deleted or moved on the phone, or storage not available right now). Remove them from the library? Make sure your storage is available first.'))return;
 const d=await api('/api/admin/prune',{method:'POST',body:new URLSearchParams({go:1})});$('#clrst').textContent='Removed '+d.removed+' entries.';loadAdm()};
async function loadAdm(){const [u,l,s]=await Promise.all([api('/api/admin/users'),api('/api/admin/log'),api('/api/admin/storage')]);USERS=u.users;renderStorage(s);phFill(u);
 $('#invtxt').innerHTML='Invite code: <b>'+esc(u.invite)+'</b> &middot; default quota: '+(u.default_quota?u.default_quota+' GB':'none');
 $('#impsel').innerHTML=u.places.map(d=>`<option value="${esc(d)}">${esc(d)}</option>`).join('')+(u.places.length>1?'<option value="__all__">All saved places ('+u.places.length+')</option>':'');
 $('#impnote').innerHTML='Default mode: '+(u.import_mode==='link'?'link (files stay where they are)':'move (files are taken into the library)')+'. '+(u.group?'Each folder becomes a series.':'Folders do not become series; files are listed by type.')+(u.photos?'':' Photos are skipped.')+(u.auto?' Auto-scan runs every '+u.auto+' min.':' Auto-scan is off (turn it on with python server2.py --setup).');
 $('#users').innerHTML=u.users.map(x=>`<div class=row><div class=meta><b>${esc(x.name)}${x.is_admin?' (admin)':''}</b>
  <small>${x.n} files &middot; ${B(x.used)} &middot; quota ${x.is_admin?'unlimited':x.quota_gb==null?'default':x.quota_gb?x.quota_gb+' GB':'unlimited'}</small></div>
  <div class=acts><button class="btn alt" onclick="resetPin(${x.id})">Reset PIN</button>${x.is_admin?'':`<button class="btn alt" onclick="setQ(${x.id})">Quota</button><button class="btn alt del" onclick="delUser(${x.id})">Delete</button>`}</div></div>`).join('');
 $('#logt').innerHTML='<tr><th>Time<th>User<th>IP<th>Action<th>Detail</tr>'+l.map(r=>`<tr><td>${new Date(r.ts*1000).toLocaleString([], {dateStyle:'short',timeStyle:'short'})}<td>${esc(r.user||'')}<td>${esc(r.ip||'')}<td>${esc(r.action)}<td>${esc(r.detail||'')}</tr>`).join('')}
$('#impbtn').onclick=async()=>{const b=$('#impbtn');b.disabled=true;
 try{let r=await api('/api/admin/import',{method:'POST',body:new URLSearchParams({path:$('#impdir').value.trim()||$('#impsel').value,mode:$('#impmode').value,series:$('#impser').value.trim()})});
  if(r.error){$('#impst').textContent=r.error;b.disabled=false;return}
  while(r.state==='running'){$('#impst').textContent='Importing... '+r.done+' added';await sleep(1500);r=await api('/api/admin/import/status')}
  $('#impst').textContent='Done: '+r.done+' added, '+r.skipped+' skipped'+(r.msg?' ('+r.msg+')':'')}catch(e){$('#impst').textContent='Failed'}
 b.disabled=false;loadAdm()};
let BR='';
async function browseTo(p){const r=await api('/api/admin/browse?path='+encodeURIComponent(p||''));
 if(r.error){alert(r.error);return}
 BR=r.path;$('#brw').style.display='block';$('#brwp').textContent=r.path+'  ('+r.media+' media files here)';
 $('#brwl').innerHTML=(r.parent?`<button class="btn alt" data-p="${esc(r.parent)}">&uarr; Up</button>`:'')+r.dirs.map(d=>`<button class="btn alt" data-p="${esc(r.path.replace(/\/$/,'')+'/'+d)}">${esc(d)}/</button>`).join('');
 $$('#brwl button').forEach(b=>b.onclick=()=>browseTo(b.dataset.p))}
$('#brwbtn').onclick=()=>browseTo($('#impdir').value.trim()||($('#impsel').value!=='__all__'?$('#impsel').value:''));
$('#brwuse').onclick=()=>{$('#impdir').value=BR;$('#brw').style.display='none'};
$('#plsave').onclick=async()=>{const p=$('#impdir').value.trim();if(!p){alert('Type or browse to a folder first.');return}
 const r=await api('/api/admin/place_add',{method:'POST',body:new URLSearchParams({path:p})});if(r.error)alert(r.error);else $('#impdir').value='';loadAdm()};
$('#plrm').onclick=async()=>{const p=$('#impsel').value;if(p==='__all__')return;if(!confirm('Remove this place from the list? Your files are not touched.'))return;
 const r=await api('/api/admin/place_remove',{method:'POST',body:new URLSearchParams({path:p})});if(r.error)alert(r.error);loadAdm()};
async function setQ(id){const v=prompt('Storage quota in GB for this user (0 = unlimited, empty = default):');if(v===null)return;
 const r=await api('/api/admin/quota',{method:'POST',body:new URLSearchParams({uid:id,gb:v})});if(r.error)alert(r.error);loadAdm()}
async function delUser(id){const x=USERS.find(u=>u.id===id);if(!x||!confirm('Delete user "'+x.name+'" and ALL their files? This cannot be undone.'))return;
 const r=await api('/api/admin/delete_user',{method:'POST',body:new URLSearchParams({uid:id})});if(r.error)alert(r.error);loadAdm()}

async function resetPin(id){const x=USERS.find(u=>u.id===id);const v=prompt('New PIN for "'+x.name+'" (4 to 8 digits). Tell them to sign in with it:');if(v===null)return;
const r=await api('/api/admin/reset_pin',{method:'POST',body:new URLSearchParams({uid:id,pin:v})});alert(r.error||'PIN changed.')}
/* ---- upload + live speed ---- */
let QU=[],running=false,sent=0,samples=[],peak=0,t0=0,meter=null;
$('#drop').onclick=()=>$('#files').click();
['files','fVideo','fMusic','fPics'].forEach(id=>$('#'+id).onchange=e=>{add([...e.target.files],false,$('#sname').value.trim());e.target.value=''});
$$('[data-pick]').forEach(b=>b.onclick=()=>$('#'+b.dataset.pick).click());
$('#dirbtn').onclick=()=>$('#dirs').click();
const OKX=/\.(mp4|mov|webm|mkv|mp3|m4a|wav|ogg|flac|jpg|jpeg|png|gif|webp)$/i;
$('#dirs').onchange=e=>{const fl=[...e.target.files].sort((a,b)=>a.webkitRelativePath.localeCompare(b.webkitRelativePath,undefined,{numeric:true}));
 const ok=fl.filter(f=>OKX.test(f.name));if(fl.length>ok.length)alert((fl.length-ok.length)+' non-media file(s) skipped.');
 add(ok,true,$('#sname').value.trim());e.target.value=''};
['dragover','dragenter'].forEach(ev=>$('#drop').addEventListener(ev,e=>{e.preventDefault();$('#drop').classList.add('over')}));
['dragleave','drop'].forEach(ev=>$('#drop').addEventListener(ev,e=>{e.preventDefault();$('#drop').classList.remove('over')}));
$('#drop').addEventListener('drop',e=>add([...e.dataTransfer.files],false,$('#sname').value.trim()));
const nat2=(a,b)=>a.localeCompare(b,undefined,{numeric:true,sensitivity:'base'});
function add(fl,dir,sname){fl=[...fl];if(sname&&!dir)fl.sort((a,b)=>nat2(a.name,b.name));
 for(const f of fl){const rp=dir&&f.webkitRelativePath?f.webkitRelativePath.split('/'):null;
  QU.push({f,state:'queued',done:0,orig:rp&&rp.length>1?rp.slice(1).join(' - '):f.name,series:sname||(rp?rp[0]:'')})}
 drawQ();if(!running)runQ()}
function drawQ(){
 if(!QU.length){$('#queue').innerHTML='<div class=empty>Nothing uploading.</div>';return}
 const tot=QU.reduce((n,i)=>n+i.f.size,0),got=QU.reduce((n,i)=>n+(i.state==='done'?i.f.size:i.done),0),nd=QU.filter(i=>i.state==='done').length,ne=QU.filter(i=>i.state==='error').length;
 const act=QU.filter(i=>i.state!=='done'),show=act.slice(0,25);
 $('#queue').innerHTML=`<div class=ovl><b>${nd} of ${QU.length} files done${ne?', '+ne+' failed':''}</b><span class=lbl>${B(got)} / ${B(tot)}</span></div><div class=bar style="margin-bottom:8px"><i style="width:${tot?got/tot*100:0}%"></i></div>`+
  show.map(it=>{const p=Math.floor(it.done/it.f.size*100);
  const lab=it.state==='error'?esc(it.err):it.state==='queued'?'Waiting':p+'%';
  return `<div class="q ${it.state}"><div class=top><span>${it.series?esc(it.series)+' / ':''}${esc(it.orig)}</span><small>${B(it.f.size)} &middot; ${lab}</small></div><div class=bar><i style="width:${p}%"></i></div></div>`}).join('')+
  (act.length>25?`<p class=note style="margin:10px 0 0">+ ${act.length-25} more waiting</p>`:'')}
function info(){const CH=+$('#chunk').value*1048576;
 $('#info').innerHTML=`Each file is cut into <b>${$('#chunk').value} MB chunks</b>, about ${Math.round(CH/1460).toLocaleString()} network packets of 1,460 bytes each. A 50 GB file becomes ${Math.ceil(50*1024**3/CH).toLocaleString()} chunks. ${$('#streams').value} chunk(s) travel at once and a failed chunk is retried by itself. A series can hold any number of files.`}
$('#chunk').onchange=info;$('#streams').onchange=info;info();
function tick(){
 const now=performance.now();samples.push([now,sent]);samples=samples.filter(s=>now-s[0]<=4000);
 const a=samples[0],dt=(now-a[0])/1000,bps=dt>0.4?(sent-a[1])/dt:0;peak=Math.max(peak,bps);
 const left=QU.reduce((n,i)=>i.state==='queued'||i.state==='uploading'?n+i.f.size-i.done:n,0),avg=sent/((now-t0)/1000);
 $('#spd').innerHTML=(bps/1e6).toFixed(2)+' <small>MB/s</small>';$('#mbps').textContent=(bps*8/1e6).toFixed(1)+' Mbps';
 $('#eta').textContent=bps>1e4?T(left/bps):'--';$('#avg').textContent='average '+(avg/1e6).toFixed(2)+' MB/s';
 $('#sentv').innerHTML=(sent/1e6).toFixed(0)+' <small>MB</small>';$('#peak').textContent='peak '+(peak/1e6).toFixed(2)+' MB/s';drawQ()}
async function runQ(){running=true;sent=0;peak=0;samples=[];t0=performance.now();meter=setInterval(tick,500);
 for(const it of QU)if(it.state==='queued')await one(it);
 running=false;clearInterval(meter);tick();load()}
async function one(it){
 it.state='uploading';const f=it.f,N=+$('#streams').value;let CH=+$('#chunk').value*1048576;
 try{
 const fp='up:'+[f.name,f.size,f.lastModified,it.series].join('|'),have=new Set();let st=null;
 try{const sv=JSON.parse(localStorage.getItem(fp)||'null');if(sv){const s2=await api('/api/upload/status/'+sv.id);
  if(s2.got){st={id:sv.id};CH=sv.ch;s2.got.forEach(([o,n])=>{have.add(o);it.done+=n})}}}catch(e){}
 if(!st){st=await api('/api/upload/start',{method:'POST',body:new URLSearchParams({size:f.size,orig:it.orig,series:it.series||''})});
  if(st.error){it.state='error';it.err=st.error;return}
  try{localStorage.setItem(fp,JSON.stringify({id:st.id,ch:CH}))}catch(e){}}
 const offs=[];for(let o=0;o<f.size;o+=CH)if(!have.has(o))offs.push(o);let next=0,failed=false;
 const worker=async()=>{while(!failed){const i=next++;if(i>=offs.length)return;const o=offs[i];let ok=false,last=0;
  for(let t=0;t<8&&!ok;t++){try{await xhr(`/api/upload/chunk/${st.id}?offset=${o}`,f.slice(o,o+CH),l=>{sent+=l-last;it.done+=l-last;last=l});ok=true}
   catch(e){sent-=last;it.done-=last;last=0;await sleep(700*(t+1))}}
  if(!ok){failed=true}}};
 await Promise.all(Array.from({length:N},worker));
 if(failed){it.state='error';it.err='Connection lost. Add the file again to resume.';return}
 const r=await api('/api/upload/finish/'+st.id,{method:'POST'});try{localStorage.removeItem(fp)}catch(e){}
 if(r.ok){it.state='done'}else{it.state='error';it.err=r.error||'Failed'}
 }catch(e){it.state='error';it.err='Upload failed'}}

/* ---- speed test ---- */
$('#run').onclick=async()=>{const b=$('#run');b.disabled=true;$('#eta5').style.display='none';
 const R={},N=+$('#streams').value||3;try{
 $('#st').textContent='Testing download...';let t=performance.now();
 const ds=await Promise.all(Array.from({length:N},(_,i)=>fetch('/api/speedtest/down?mb=32&_='+Date.now()+i).then(r=>r.arrayBuffer())));
 R.down=ds.reduce((a,x)=>a+x.byteLength,0)/((performance.now()-t)/1000)/1e6;
 $('#st').textContent='Testing upload...';const blob=new Blob([new Uint8Array(16*1048576)]);t=performance.now();
 await Promise.all(Array.from({length:N},()=>fetch('/api/speedtest/up',{method:'POST',headers:{'X-CSRF':CSRF},body:blob})));
 R.up=blob.size*N/((performance.now()-t)/1000)/1e6;
 $('#st').textContent='Testing server disk...';R.disk=(await api('/api/speedtest/disk',{method:'POST'})).mbps;
 $('#st').textContent='Done.';
 const card=(l,v)=>`<div class=card><span class=lbl>${l}</span><div class=big>${v.toFixed(2)} <small>MB/s</small></div><span class=lbl>${(v*8).toFixed(0)} Mbps</span></div>`;
 $('#res').innerHTML=card('Upload to server',R.up)+card('Download from server',R.down)+card('Server disk write',R.disk);
 const lim=Math.min(R.up,R.disk),why=R.disk<R.up*1.3?'Server storage is the limit':'Wi-Fi is the limit';
 $('#tbl').innerHTML='<tr><th>File size<th>Time<th></tr>'+[1,5,10,20].map(g=>`<tr><td>${g} GB<td>${T(g*1000/lim)}<td></tr>`).join('')+`<tr><td colspan=3 class=note>${why}. Real uploads also lose a little to chunk overhead.</tr>`;
 $('#eta5').style.display='block'}catch(e){$('#st').textContent='Test failed. Check the connection.'}
 b.disabled=false};

/* ---- feed: posts, likes, comments, stories, offline ---- */
const FD={posts:[],last:0,more:false,busy:false};let SS=[];
const ago=t=>{const d=Date.now()/1000-t;return d<60?'just now':d<3600?(d/60|0)+'m':d<86400?(d/3600|0)+'h':(d/86400|0)+'d'};
const tagged=s=>esc(s).replace(/#(\w+)/g,'<span class=ht>#$1</span>').replace(/\n/g,'<br>');
const colr=n=>'hsl('+[...String(n)].reduce((h,c)=>(h*31+c.charCodeAt(0))%360,0)+',62%,44%)';
const ava=(n,s)=>`<span class=pav style="${s?`width:${s}px;height:${s}px;`:''}background:${colr(n)}">${esc(String(n)[0]||'?').toUpperCase()}</span>`;
const mm=s=>(s/60|0)+':'+String(Math.floor(s%60)).padStart(2,'0');
const cset=(k,v)=>{try{localStorage.setItem(k,JSON.stringify(v))}catch(e){}},cget=k=>{try{return JSON.parse(localStorage.getItem(k)||'null')}catch(e){return null}};
let TT=null;function toast(m){const t=$('#toast');t.textContent=m;t.classList.add('on');clearTimeout(TT);TT=setTimeout(()=>t.classList.remove('on'),2400)}
function openM(id){if(!MEDIA.find(x=>x.id===id))for(const p of FD.posts){const m=p.media.find(x=>x.id===id);if(m){MEDIA.push({...m,mine:p.mine,owner:p.owner,series:null,user_id:0,created:p.created});break}}play(id)}

function mediaHTML(p){
 const vs=p.media.filter(m=>m.kind!=='audio'),au=p.media.filter(m=>m.kind==='audio');let h='';
 if(vs.length){
  const sl=vs.map(m=>m.kind==='image'
   ?`<div class=sl><img src="${m.ext==='gif'?'/media/'+m.stored:'/preview/'+m.stored}" loading=lazy alt="" onclick="openM(${m.id})"></div>`
   :(m.ext==='mp4'||m.ext==='webm')?`<div class=sl><video src="/media/${m.stored}#t=0.1" poster="/thumb/${m.stored}" controls playsinline preload=none></video></div>`
   :`<div class=sl onclick="openM(${m.id})"><img src="/thumb/${m.stored}" alt="" onerror="this.remove()"><span class=pl>&#9654;</span></div>`).join('');
  h+=`<div class=car><div class=trk onscroll="dots(this)">${sl}</div>${vs.length>1?`<button class="cb l" onclick="cscroll(this,-1)">&#8249;</button><button class="cb r" onclick="cscroll(this,1)">&#8250;</button><div class=dots>${vs.map((_,i)=>`<i class="${i?'':'on'}"></i>`).join('')}</div><span class=cnt>1/${vs.length}</span>`:''}</div>`}
 au.forEach(m=>h+=`<div class=mus data-src="/media/${m.stored}"><button class=mp aria-label=Play>&#9654;</button><div class=mi><b>${esc(m.orig.replace(/\.\w+$/,''))}</b><small>by ${esc(p.owner)}</small><div class=mbar><i></i></div></div><span class=mt>0:00</span></div>`);
 return h}
function dots(t){const n=Math.round(t.scrollLeft/t.clientWidth),c=t.parentNode;c.querySelectorAll('.dots i').forEach((d,i)=>d.classList.toggle('on',i===n));const k=c.querySelector('.cnt');if(k)k.textContent=(n+1)+'/'+t.children.length}
function cscroll(b,d){const t=b.parentNode.querySelector('.trk');t.scrollBy({left:d*t.clientWidth,behavior:'smooth'})}

function postHTML(p){
 const menu=(ISADM?`<button data-act=feat data-id=${p.id}>${p.featured?'Remove from stories':'Feature in stories'}</button>`:'')+(p.can_del?`<button class=dg data-act=del data-id=${p.id}>Delete post</button>`:'');
 return `<article class=post id=p${p.id}><header>${ava(p.owner)}<div><b>${esc(p.owner)}</b>${p.owner_admin?'<em class=adm>ADMIN</em>':''}${p.featured?'<em class=feat>STORY</em>':''}<small>${ago(p.created)}</small></div>${menu?`<details class=pdm><summary>&#8943;</summary><div>${menu}</div></details>`:''}</header>
 ${mediaHTML(p)}${p.caption?`<div class=pcap><b>${esc(p.owner)}</b>${tagged(p.caption)}</div>`:''}
 <div class=pact><button class="lk${p.liked?' on':''}" data-act=like data-id=${p.id}><i>${p.liked?'&#9829;':'&#9825;'}</i><span>${p.likes||''}</span></button><button data-act=cm data-id=${p.id}><i>&#128172;</i><span>${p.comments||''}</span></button></div>
 <div class=cmts id=c${p.id}></div></article>`}
function drawFeed(posts,reset){
 const h=posts.map(postHTML).join('');
 if(reset)$('#posts').innerHTML=h||'<div class=empty>No posts yet. Share the first one above.</div>';else $('#posts').insertAdjacentHTML('beforeend',h);
 $('#pmore').style.display=FD.more?'block':'none'}
async function loadFeed(reset){
 if(FD.busy)return;FD.busy=true;
 try{const r=await api('/api/feed?limit=8'+(reset||!FD.last?'':'&before='+FD.last));if(!r.posts)throw new Error('bad');
  if(reset)FD.posts=[];FD.posts.push(...r.posts);FD.last=r.last;FD.more=r.more;
  if(reset)cset('pg_feed',r.posts);$('#offl').style.display=navigator.onLine?'none':'block';drawFeed(r.posts,reset)}
 catch(e){if(e.message==='auth'){FD.busy=false;return}
  const c=cget('pg_feed');if(reset&&c){FD.posts=c;FD.more=false;drawFeed(c,true)}$('#offl').style.display='block'}
 FD.busy=false}
$('#morebtn').onclick=()=>loadFeed(false);
new IntersectionObserver(e=>{if(e[0].isIntersecting&&FD.more)loadFeed(false)},{rootMargin:'400px'}).observe($('#pmore'));
window.addEventListener('online',()=>{$('#offl').style.display='none';loadFeed(true);loadStories()});
window.addEventListener('offline',()=>{$('#offl').style.display='block'});

/* actions (likes, comments, delete, feature) */
async function openCmts(id){const box=$('#c'+id);if(box.dataset.open){box.innerHTML='';delete box.dataset.open;return}
 box.dataset.open=1;box.innerHTML='<p class=note>Loading...</p>';
 let r;try{r=await api('/api/posts/'+id+'/comments')}catch(e){box.innerHTML='<p class=note>Comments are not available offline.</p>';return}
 box.innerHTML=r.comments.map(cmHTML).join('')+`<div class=cform><input id=ci${id} maxlength=300 placeholder="Add a comment..."><button class=btn data-act=send data-id=${id}>Post</button></div>`;
 $('#ci'+id).onkeydown=e=>{if(e.key==='Enter')sendCm(id)}}
const cmHTML=c=>`<div class=cm id=cm${c.id}>${ava(c.user,26)}<p><b>${esc(c.user)}</b>${esc(c.text)}<small>${ago(c.created)}</small></p>${c.can_del?`<button data-act=cdel data-cid=${c.id} aria-label=Delete>&times;</button>`:''}</div>`;
async function sendCm(id){const i=$('#ci'+id),t=i.value.trim();if(!t)return;
 try{const r=await api('/api/posts/'+id+'/comments',{method:'POST',body:new URLSearchParams({text:t})});if(r.error){toast(r.error);return}
  i.parentNode.insertAdjacentHTML('beforebegin',cmHTML(r.comment));i.value='';const s=$('#p'+id+' [data-act=cm] span');s.textContent=(+s.textContent||0)+1}
 catch(e){toast('You are offline.')}}
$('#feed').addEventListener('click',async e=>{
 const b=e.target.closest('[data-act]');if(!b)return;const a=b.dataset.act,id=+b.dataset.id;
 if(a==='cm')return openCmts(id);if(a==='send')return sendCm(id);
 const dt=b.closest('details');if(dt)dt.open=false;
 try{
  if(a==='like'){const r=await api('/api/posts/'+id+'/like',{method:'POST'});if(r.error)return;
   b.classList.toggle('on',r.liked);b.querySelector('i').innerHTML=r.liked?'&#9829;':'&#9825;';b.querySelector('span').textContent=r.count||''}
  else if(a==='del'){if(!confirm('Delete this post? Files you uploaded with it are deleted too.'))return;
   const r=await api('/api/posts/'+id+'/delete',{method:'POST'});if(r.ok){$('#p'+id).remove();toast('Post deleted');loadStories();load()}}
  else if(a==='feat'){const r=await api('/api/posts/'+id+'/feature',{method:'POST'});if(r.ok){toast(r.featured?'Added to stories':'Removed from stories');loadFeed(true);loadStories()}}
  else if(a==='cdel'){const r=await api('/api/comments/'+b.dataset.cid+'/delete',{method:'POST'});if(r.ok){b.closest('.cm').remove()}}
 }catch(x){if(x.message!=='auth')toast('You are offline.')}});

/* in-feed music player: one song at a time */
const AU=new Audio();let AC=null;
const aicon=on=>{if(AC)AC.querySelector('.mp').innerHTML=on?'&#10074;&#10074;':'&#9654;'};
AU.onplay=()=>aicon(true);AU.onpause=()=>aicon(false);AU.onended=()=>{aicon(false);if(AC){AC.querySelector('.mbar i').style.width='0';AC.querySelector('.mt').textContent='0:00'}};
AU.ontimeupdate=()=>{if(!AC||!AU.duration)return;AC.querySelector('.mbar i').style.width=AU.currentTime/AU.duration*100+'%';AC.querySelector('.mt').textContent=mm(AU.currentTime)+' / '+mm(AU.duration)};
$('#feed').addEventListener('click',e=>{
 const c=e.target.closest('.mus');if(!c)return;
 if(e.target.closest('.mbar')){if(AC===c&&AU.duration){const r=e.target.closest('.mbar').getBoundingClientRect();AU.currentTime=(e.clientX-r.left)/r.width*AU.duration}return}
 if(!e.target.closest('.mp'))return;
 if(AC===c&&!AU.paused){AU.pause();return}
 if(AC!==c){aicon(false);AC=c;AU.src=c.dataset.src}
 $$('#posts video').forEach(v=>v.pause());AU.play().catch(()=>toast('Could not play this file.'))});

/* stories: short automatic clips of the admins' newest posts and anything an admin featured */
const CLIP=6,seen=()=>cget('pg_seen')||{};
async function loadStories(){
 let r;try{r=await api('/api/stories');if(r.stories)cset('pg_stories',r)}catch(e){r=cget('pg_stories')}
 SS=(r&&r.stories)||[];const sn=seen();
 $('#stories').innerHTML=SS.map((s,i)=>`<button class="story${s.owner_admin?' adm':''}${sn[s.post_id]?' seen':''}" data-i=${i}><div class=ring><span>${s.clip.kind==='audio'?ava(s.owner):`<img src="/thumb/${s.clip.stored}" alt="" onerror="this.remove()">`}</span></div><small>${esc(s.owner)}</small></button>`).join('')}
$('#stories').onclick=e=>{const b=e.target.closest('.story');if(b)svOpen(+b.dataset.i)};
let SV={i:0,t:null,mute:true};
function svOpen(i){SV.i=i;$('#sv').classList.add('on');document.body.style.overflow='hidden';svShow()}
function svClose(){clearTimeout(SV.t);AU.pause();$('#svm').innerHTML='';$('#sv').classList.remove('on');document.body.style.overflow='';loadStories()}
function svNext(){if(SV.i<SS.length-1){SV.i++;svShow()}else svClose()}
function svPrev(){if(SV.i>0)SV.i--;svShow()}
function svShow(){
 clearTimeout(SV.t);const s=SS[SV.i];if(!s)return svClose();
 const sn=seen();sn[s.post_id]=1;cset('pg_seen',sn);
 const c=s.clip,vid=c.kind==='video'&&(c.ext==='mp4'||c.ext==='webm');let dur=c.kind==='image'||!vid&&c.kind==='video'?5:CLIP;
 $('#svb').innerHTML=SS.map((_,i)=>`<i class="${i<SV.i?'done':i===SV.i?'act':''}"><b ${i===SV.i?`style="animation-duration:${dur}s"`:''}></b></i>`).join('');
 $('#sva').outerHTML=`<span class=pav id=sva style="background:${colr(s.owner)}">${esc(s.owner[0].toUpperCase())}</span>`;
 $('#svu').textContent=s.owner;$('#svt').textContent=ago(s.created)+(s.count>1?' \u00b7 '+s.count+' items':'');
 $('#svc').textContent=s.caption;$('#svmute').style.display=vid?'':'none';$('#svmute').innerHTML=SV.mute?'&#128263;':'&#128266;';
 const m=$('#svm');AU.pause();
 if(vid){m.innerHTML=`<video src="/media/${c.stored}#t=0.1" ${SV.mute?'muted':''} autoplay playsinline></video>`;const v=m.firstChild;
  v.ontimeupdate=()=>{if(v.currentTime>=CLIP)svNext()};v.onended=svNext;v.onerror=()=>{SV.t=setTimeout(svNext,1500)};
  v.play().catch(()=>{});SV.t=setTimeout(svNext,(CLIP+2)*1000)}
 else if(c.kind==='audio'){m.innerHTML=`<div class=au><i>&#9835;</i><p>${esc(c.orig.replace(/\.\w+$/,''))}</p></div>`;AC=null;AU.src='/media/'+c.stored;AU.play().catch(()=>{});SV.t=setTimeout(svNext,CLIP*1000)}
 else{m.innerHTML=`<img src="${c.kind==='image'?'/preview/'+c.stored:'/thumb/'+c.stored}" alt="">`;SV.t=setTimeout(svNext,dur*1000)}}
$('#svr').onclick=svNext;$('#svl').onclick=svPrev;$('#svx').onclick=svClose;
$('#svmute').onclick=()=>{SV.mute=!SV.mute;const v=$('#svm video');if(v)v.muted=SV.mute;$('#svmute').innerHTML=SV.mute?'&#128263;':'&#128266;'};
$('#svo').onclick=async()=>{const id=SS[SV.i].post_id;svClose();go('feed');let el=$('#p'+id);
 if(!el){try{const r=await api('/api/posts/'+id);FD.posts.unshift(r.post);$('#posts').insertAdjacentHTML('afterbegin',postHTML(r.post));el=$('#p'+id)}catch(e){return}}
 el.scrollIntoView({behavior:'smooth',block:'start'})};
document.addEventListener('keydown',e=>{if(!$('#sv').classList.contains('on'))return;if(e.key==='Escape')svClose();else if(e.key==='ArrowRight')svNext();else if(e.key==='ArrowLeft')svPrev()});

/* composer: reuses the resumable chunk upload, then creates the post */
let CF=[];
function drawC(){$('#cprev').innerHTML=CF.map((x,i)=>{const k=x.f.type.split('/')[0];
 return `<div class=cp>${k==='image'?`<img src="${x.url}" alt="">`:k==='video'?`<video src="${x.url}" muted></video>`:'&#9835;'}<button data-rm=${i} aria-label=Remove>&times;</button></div>`}).join('')}
$('#cfiles').onchange=e=>{for(const f of e.target.files){if(CF.length>=10){toast('Up to 10 files per post');break}CF.push({f,url:URL.createObjectURL(f)})}e.target.value='';drawC()};
$('#cprev').onclick=e=>{const b=e.target.closest('[data-rm]');if(b){CF.splice(+b.dataset.rm,1);drawC()}};
async function upOne(f,onp){
 const CH=8*1048576,st=await api('/api/upload/start',{method:'POST',body:new URLSearchParams({size:f.size,orig:f.name,series:''})});
 if(st.error)throw new Error(st.error);let sent=0;
 for(let o=0;o<f.size;o+=CH){const b=f.slice(o,o+CH);let ok=false;
  for(let t=0;t<5&&!ok;t++){try{await xhr('/api/upload/chunk/'+st.id+'?offset='+o,b,l=>onp(sent+l));ok=true}catch(e){await sleep(600*(t+1))}}
  if(!ok)throw new Error('Connection lost');sent+=b.size}
 const r=await api('/api/upload/finish/'+st.id,{method:'POST'});if(!r.ok)throw new Error(r.error||'Upload failed');return r.id}
$('#cpost').onclick=async()=>{
 const cap=$('#cap').value.trim();if(!cap&&!CF.length){toast('Add a caption or some media');return}
 const b=$('#cpost'),ids=[];b.disabled=true;
 try{for(let i=0;i<CF.length;i++){const f=CF[i].f;
   ids.push(await upOne(f,l=>{$('#cst').textContent='Uploading '+(i+1)+' of '+CF.length+' \u00b7 '+Math.min(100,Math.floor(l/f.size*100))+'%'}))}
  $('#cst').textContent='Posting...';
  const r=await api('/api/posts',{method:'POST',body:new URLSearchParams({caption:cap,media:ids.join(','),owned:1})});
  if(r.error)throw new Error(r.error);
  $('#cap').value='';CF=[];drawC();$('#cst').textContent='';toast('Posted');loadFeed(true);loadStories();load()}
 catch(e){if(e.message!=='auth')$('#cst').textContent=e.message||'Upload failed. Try again.'}
 b.disabled=false};

/* share an existing library file to the feed */
$('#shb').onclick=async()=>{const m=MEDIA.find(x=>x.id===CUR);if(!m)return;const c=prompt('Caption for your post (optional):');if(c===null)return;
 const r=await api('/api/posts',{method:'POST',body:new URLSearchParams({caption:c,media:m.id})});
 if(r.error){toast(r.error);return}closeM();toast('Posted to the feed');go('feed')};

/* offline support + clean sign-out */
if('serviceWorker' in navigator)navigator.serviceWorker.register('/sw.js').catch(()=>{});
$('.profile').addEventListener('submit',async e=>{e.preventDefault();const f=e.target;
 try{Object.keys(localStorage).filter(k=>/^pg_/.test(k)).forEach(k=>localStorage.removeItem(k));if(window.caches)for(const k of await caches.keys())await caches.delete(k)}catch(x){}f.submit()});

load();loadFeed(true);loadStories();
