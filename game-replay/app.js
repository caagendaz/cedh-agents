"use strict";
(() => {
 const $ = id => document.getElementById(id);
 const colors = ['#76bfdf','#df9a68','#b9a6fc','#aad992'];
 const state = { data:null,frames:[],index:-1, time:0,playing:false,speed:1, lastNow:0,raf:0,showHands:false,voiceEnabled:false,caption:null };
 let selectedZone=null, currentCards = new WeakMap();
 const str=(v,fallback='')=>v==null?fallback:String(v);
 const arr=v=>Array.isArray(v)?v:[];
 const el=(tag,cls,content)=>{const e=document.createElement(tag);if(cls)e.className=cls;if(content!==undefined)e.textContent=str(content);return e;};
 const seatNo=(v)=>{if(v===null||v===undefined)return -1;let m=String(v).match(/^(?:P)?[0-3]$/i);return m?+m[0].slice(-1):-1};
 const seconds=(v)=>Number.isFinite(+v)?+v:0;
 function stamp(t){t=Math.floor(Math.max(0,t));const h=Math.floor(t/3600), m=String(Math.floor(t/60)%60).padStart(2,'0'), s=String(t%60).padStart(2,'0');return h?h+':'+m+':'+s:m+':'+s}
 function seatLabel(n){const s=state.data.seats.find(x=>seatNo(x.seat)===n);return 'P'+n+(s?.deck?' · '+s.deck:'')}
 function cardInfo(c){const name=typeof c==='string'?c:(c?.name||'Unknown card');const dictionary=state.data.cards||{};let base=dictionary[name]||{};if(typeof base==='string')base={text:base};let d=typeof c==='object'?c.detail:null;if(typeof d==='string')d={text:d};return {...base,...(d||{}),...(typeof c==='object'?c:{}),name}}
 function cardType(info){return info.type||info.cardType||info.type_line||info.typeLine||''}
 function cardColor(info,zone){let c=info.colors||info.colorIdentity||info.color_identity||info.color; if(Array.isArray(c))c=c.length>1?'M':c[0]; c=str(c).toUpperCase();if(c.length>1)c=c.includes(',')?'M':({WHITE:'W',BLUE:'U',BLACK:'B',RED:'R',GREEN:'G',COLORLESS:'C',MULTICOLOR:'M'})[c]||'M';if(!c&&zone==='lands')return 'L';return ['W','U','B','R','G','M','L'].includes(c)?c:'C'}
 function symbol(info,zone){let t=cardType(info).toLowerCase();if(zone==='lands'||t.includes('land'))return '◇';if(t.includes('creature'))return '✳';if(t.includes('artifact'))return '⬡';if(t.includes('enchantment'))return '◈';if(t.includes('instant')||t.includes('sorcery'))return '✦';return '✧'}
 function cardNode(c,zone){const info=cardInfo(c);const b=el('button','game-card'+(info.tapped?' tapped':''));b.type='button';b.dataset.color=cardColor(info,zone);b.setAttribute('aria-label',info.name+(info.tapped?', tapped':'')+'. Inspect card.');b.append(el('span','cardname',info.name),el('span','cardstrip',symbol(info,zone)),el('span','ctype',info.tapped?'Tapped':cardType(info)||(zone==='lands'?'Land':zone==='commanders'?'Command':'Card')));currentCards.set(b, {info,zone});return b}
 function unknownNode(){let x=el('span','game-card unknown','?');x.setAttribute('aria-label','Unknown hand card');return x}
 function cardRow(list,zone,emptyLabel='No cards logged'){const row=el('div','cards');for(const c of arr(list))row.append(cardNode(c,zone));if(!row.childElementCount)row.append(el('span','empty',emptyLabel));return row}
 function label(text,count,note){let e=el('div','zone-title',text);if(count!==undefined&&count!==null)e.append(el('span','count',count));if(note)e.append(el('span','note',note));return e}
 function handZone(p){const known=state.showHands && !!p.handKnown;const list=known?arr(p.hand):[];const count=p.handCount??(p.handKnown?arr(p.hand).length:null);
  const zone=el('div','hand-zone');zone.append(label('Hand',count??'?',!state.showHands?'hidden for spoiler-free replay':known?(p.handStatus?.startsWith('last observed')?'last observed; may be stale':'logged snapshot'):'contents unavailable'));
  const row=el('div','cards');const limit=Math.min(25,count??list.length);
  for(const c of list.slice(0,25))row.append(cardNode(c,'hand'));
  for(let i=list.length;i<limit;i++)row.append(unknownNode());
  if((count??0)>25)row.append(el('span','empty','+'+(count-25)));
  if(!row.children.length)row.append(el('span','empty',count===0?'Empty hand':'No hand data'));zone.append(row);return zone
 }
 function makeZone(name,list,cls){let z=el('div','zone '+(cls||''));z.append(label(name,list.length),cardRow(list,name.toLowerCase(),name==='Lands'?'No lands logged':'None logged'));return z}
 function drawSeat(node,p,n,frame){const s=state.data.seats.find(x=>seatNo(x.seat)===n)||{};node.classList.toggle('active',seatNo(frame.active)===n);node.classList.toggle('eliminated',!!p.eliminated);node.replaceChildren();
 const header=el('div','seat-head');const name=el('div','seat-name');name.append(el('span','seat-num','P'+n),el('strong',null,s.deck||'Seat '+n));const model=el('span','seat-model',s.model||'');header.append(name,model,el('span','turn-chip','ACTIVE'));node.append(header,handZone(p));
 const board=el('div','battle');const main=el('div','battle-main');const commanders=arr(p.commanders), lands=arr(p.lands), permanent=arr(p.board);
 main.append(makeZone('Commanders',commanders,'command-zone'),makeZone('Battlefield',permanent)); board.append(main,makeZone('Lands',lands,'land-zone'));
 const foot=el('div','zones-foot');for(const zone of ['graveyard','exile']){const cards=arr(p[zone]);let b=el('button','zone-button',zone==='graveyard'?'Graveyard':'Exile');b.append(el('strong',null,cards.length));b.addEventListener('click',()=>showZone(n,zone,cards));foot.append(b)} const lib=el('span','zone-button','Library');lib.append(el('strong',null,p.library??'—'));foot.append(lib);if(p.eliminated)foot.append(el('span','zone-button','Eliminated'));board.append(foot);node.append(board)
 }
 function showZone(n,zone,cards){const d=$('zone-dialog');selectedZone={n,zone};$('zone-dialog-title').textContent=seatLabel(n)+' · '+zone[0].toUpperCase()+zone.slice(1);const wrap=$('zone-dialog-cards');wrap.replaceChildren();for(const c of cards)wrap.append(cardNode(c,zone));if(!cards.length)wrap.append(el('span','empty','No cards logged'));if(!d.open)d.showModal()}
 function displayFrame(index,force=false){if(index===state.index&&!force)return;state.index=index;const f=state.frames[index];if(!f)return;const p=arr(f.players);
 $('turn').textContent=f.turn??'—';const active=seatNo(f.active);$('active').textContent=active<0?'—':seatLabel(active);$('phase').textContent=index===state.frames.length-1?str(state.data.outcome,'Game ended'):str(f.phase,'—');$('snapshot-status').textContent=f.sampled?'Observed snapshot':'Between snapshots · held state';
 const seats=document.querySelectorAll('.seat');$('life').replaceChildren();
 for(let n=0;n<4;n++){let q=p.find(x=>seatNo(x.seat)===n)||{};drawSeat(seats[n],q,n,f);let life=el('div','life',q.life??'—');if(q.eliminated)life.style.opacity='.45';life.style.color=colors[n];life.append(el('small',null,'P'+n));$('life').append(life)}
 const stack=arr(f.stack);$('stack-count').textContent=stack.length+' item'+(stack.length===1?'':'s');$('stack').replaceChildren();for(const x of stack){$('stack').append(el('div','stackline',typeof x==='string'?x:x?.text||x?.name||'Stack object'))};if(!stack.length)$('stack').append(el('span','empty-line','Stack empty or not recorded.'));
 const entries=[];for(let i=index;i>=0&&entries.length<25;i--){const frame=state.frames[i];for(const e of arr(frame.events).slice().reverse())entries.push({event:e,t:frame.t,current:i===index});}
 const events=$('events');events.replaceChildren();$('event-count').textContent=entries.length?entries.length+' recent':'';
 for(const {event:e,t,current} of entries){const row=el('div','event'+(current?' current':''));const n=seatNo(e.seat);if(n>=0)row.dataset.seat=n;row.append(el('span','event-time',stamp(t)+(n>=0?' P'+n:'')),document.createTextNode(str(e.text,typeof e==='string'?e:'')));events.append(row)}
 if(!entries.length)events.append(el('div','empty-line','No logged activity before this snapshot.'));
 if(selectedZone&&$('zone-dialog').open){const q=p.find(x=>seatNo(x.seat)===selectedZone.n);showZone(selectedZone.n,selectedZone.zone,arr(q?.[selectedZone.zone]))}
 }
 function showPop(target,event){const c=currentCards.get(target);if(!c)return;const {info,zone}=c;const pop=$('card-pop');pop.replaceChildren();pop.append(el('h2',null,info.name),el('div','pop-type',[str(cardType(info)),str(info.manaCost||info.mana_cost||info.mana)].filter(Boolean).join(' · ')||('Logged '+zone.replace(/s$/,''))),el('div','pop-symbol',symbol(info,zone)),el('div','pop-text',info.text||info.oracleText||info.oracle_text||'Card description is not present in the source data.'));if(info.tapped)pop.append(el('p','pop-note','Tapped in this snapshot'));pop.append(el('p','pop-note','Original text-based card view • no external artwork'));pop.classList.add('show');pop.setAttribute('aria-hidden','false');
  const b=target.getBoundingClientRect(), r=pop.getBoundingClientRect(), pad=10;
  let left=Math.min(window.innerWidth-r.width-pad,event?.clientX?event.clientX+15:b.right+10);if(left<b.right&&b.left>=r.width+pad)left=b.left-r.width-pad;let top=Math.max(pad,Math.min(window.innerHeight-r.height-pad,event?.clientY?event.clientY+15:b.top));pop.style.left=Math.max(pad,left)+'px';pop.style.top=top+'px';
 }
 function hidePop(){const p=$('card-pop');p.classList.remove('show');p.setAttribute('aria-hidden','true')}
 function findFrame(t){let a=0,b=state.frames.length-1;while(a<b){const m=(a+b+1)>>1;if(seconds(state.frames[m].t)<=t)a=m;else b=m-1}return a}
 function setCaption(c){state.caption=c;$('voice-meta').textContent=c?(seatLabel(seatNo(c.seat))+' · '+(c.kind==='decision'?'Recorded action / decision':'Recorded table talk')+' · '+stamp(c.t)):'';$('voice-line').textContent=c?.text||'No recorded pilot speech at this point.'}
 function updateTime(t,seek=false){state.time=Math.max(0,Math.min(state.duration,t));const index=findFrame(state.time);if(index!==state.index)hidePop();displayFrame(index);$('scrubber').value=state.time;$('clock').textContent=stamp(state.time)+' / '+stamp(state.duration);if(seek)window.ReplayVoice?.seek?.(state.time);window.ReplayVoice?.sync?.(state.time,state.playing,state.speed)}
 function tick(now){if(!state.playing)return;const elapsed=Math.min(.1,(now-(state.lastNow||now))/1000);state.lastNow=now;updateTime(state.time+elapsed*state.speed);if(state.time>=state.duration){toggle(false);return}state.raf=requestAnimationFrame(tick)}
 function toggle(force){if(!state.data)return;let v=typeof force==='boolean'?force:!state.playing;if(v&&state.time>=state.duration){updateTime(state.frames[0].t,true)}state.playing=v;const play=$('play');play.textContent=v?'Ⅱ Pause':'▶ Play';play.setAttribute('aria-label',v?'Pause replay':'Play replay');cancelAnimationFrame(state.raf);state.lastNow=0;if(v)state.raf=requestAnimationFrame(tick);else window.ReplayVoice?.stop?.();window.ReplayVoice?.sync?.(state.time,v,state.speed)}
 function step(dir){toggle(false);const i=Math.min(state.frames.length-1,Math.max(0,state.index+dir));updateTime(seconds(state.frames[i].t),true);displayFrame(i,true)}
 function voiceToggle(){const v=window.ReplayVoice;if(!v?.supported){$('voice-state').textContent='Speech unavailable';return}state.voiceEnabled=!!v.setEnabled(!state.voiceEnabled);$('voice-toggle').setAttribute('aria-pressed',String(state.voiceEnabled));$('voice-toggle').textContent=state.voiceEnabled?'Mute voice':'Enable voice';$('voice-state').textContent=state.voiceEnabled?'Synthesized':'Off';v.sync(state.time,state.playing,state.speed)}
 function wire(){
 $('play').addEventListener('click',()=>toggle());$('prev').addEventListener('click',()=>step(-1));$('next').addEventListener('click',()=>step(1));$('reset').addEventListener('click',()=>{toggle(false);updateTime(seconds(state.frames[0].t),true)});
 $('scrubber').addEventListener('input',e=>{toggle(false);updateTime(+e.target.value,true)});$('speed').addEventListener('change',e=>{state.speed=+e.target.value;window.ReplayVoice?.sync?.(state.time,state.playing,state.speed)});
 $('hands-toggle').addEventListener('click',()=>{state.showHands=!state.showHands;$('hands-toggle').textContent=state.showHands?'Hide private hands':'Show hands';$('hands-toggle').setAttribute('aria-pressed',String(state.showHands));hidePop();displayFrame(state.index,true)});
 $('voice-toggle').addEventListener('click',voiceToggle);$('voice-mode').addEventListener('change',e=>{window.ReplayVoice?.setMode?.(e.target.value);window.ReplayVoice?.sync?.(state.time,state.playing,state.speed)});$('voice-volume').addEventListener('input',e=>window.ReplayVoice?.setVolume?.(+e.target.value));
 $('zone-close').addEventListener('click',()=>{$('zone-dialog').close();selectedZone=null;hidePop()});$('zone-dialog').addEventListener('close',()=>{selectedZone=null;hidePop()});
 document.addEventListener('pointerover',e=>{const b=e.target.closest?.('.game-card');if(b&&currentCards.has(b))showPop(b,e)});document.addEventListener('pointerout',e=>{const b=e.target.closest?.('.game-card');if(b&&!b.contains(e.relatedTarget))hidePop()});document.addEventListener('focusin',e=>{const b=e.target.closest?.('.game-card');if(b&&currentCards.has(b))showPop(b)});document.addEventListener('focusout',e=>{if(e.target.closest?.('.game-card'))hidePop()});document.addEventListener('click',e=>{const b=e.target.closest?.('.game-card');if(b&&currentCards.has(b))showPop(b);else hidePop()});
 document.addEventListener('keydown',e=>{if(e.key==='Escape'){hidePop();return}if(e.target.matches('button,input,select,textarea')||$('zone-dialog').open)return;if(e.code==='Space'){e.preventDefault();toggle()}else if(e.key==='ArrowLeft'||e.key==='ArrowRight'){e.preventDefault();step(e.key==='ArrowLeft'?-1:1)}});
 window.addEventListener('blur',hidePop);
 }
 async function main(){
  const data=window.REPLAY_DATA||await fetch('replay-data.json',{cache:'no-store'}).then(r=>{if(!r.ok)throw Error('Replay data was not found.');return r.json()});
  if(!data||!Array.isArray(data.frames)||!data.frames.length)throw Error('No valid replay snapshots found.');
  state.data=data;state.data.seats=arr(data.seats);const privateMode=data.privacy==='private-postgame';$('hands-toggle').hidden=!privateMode;$('voice-mode').querySelector('option[value=all]').disabled=!privateMode;state.frames=data.frames.slice().sort((a,b)=>seconds(a.t)-seconds(b.t));state.duration=Math.max(seconds(data.duration),seconds(state.frames.at(-1).t),.01);
  $('subtitle').textContent='Game '+str(data.gameId,'—')+' · Seed '+str(data.seed,'—')+' · '+(privateMode?'Private post-game replay':'Public-safe replay');$('scrubber').max=state.duration;$('scrubber').step='0.01';
  const voice=window.ReplayVoice;voice?.init?.(arr(data.speeches),data.seats,setCaption);
  if(!voice?.supported){$('voice-toggle').disabled=true;$('voice-state').textContent='Voice unavailable';}
  wire();updateTime(seconds(state.frames[0].t),true);$('loading').hidden=true;
 }
 main().catch(err=>{$('loading-msg').textContent=err.message+' Open the embedded standalone replay or serve the project directory over local HTTP.';console.error(err)});
})();


