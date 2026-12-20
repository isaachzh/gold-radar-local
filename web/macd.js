(() => {
'use strict';
const $=id=>document.getElementById(id);
let missedOpen=false, refreshSeq=0, seenSeq=null;
let latestNotification='', alertAudio;
document.addEventListener('pointerdown', () => {
  if(document.getElementById('macdPanel')?.hidden!==false) return;
  const Audio=window.AudioContext||window.webkitAudioContext;
  if(!Audio) return;
  try {
    alertAudio ||= new Audio();
    if(alertAudio.state==='suspended') alertAudio.resume().catch(()=>{});
  } catch(error) {}
});
function notifySound(){
  if(typeof navigator.vibrate==='function') navigator.vibrate(100);
  if(!alertAudio||alertAudio.state!=='running') return;
  const osc=alertAudio.createOscillator(), gain=alertAudio.createGain();
  const now=alertAudio.currentTime;
  osc.frequency.value=740;
  gain.gain.setValueAtTime(0.08, now);
  gain.gain.exponentialRampToValueAtTime(0.001, now+0.2);
  osc.connect(gain).connect(alertAudio.destination);
  osc.start(now);osc.stop(now+0.2);
}
const NZ=['auto',2.0,2.2,2.4,2.6];
async function setNZ(v){
  await fetch('/api/macd/action',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({action:'nz',value:v})});
  refresh();
}
async function setNZfield(){
  const el=$('nzin'), v=parseFloat(el.value);
  if(!isFinite(v)||v<0.02||v>20){ el.style.borderColor='var(--red)'; return; }
  el.style.borderColor='#2b3242'; el.value='';
  await setNZ(v);
}

function openChart(tf){ window.open(chartURL(tf), '_blank'); }

let chartTf=null, chartPinned=false, chartSrcId=null;
function setChart(tf, pinned){
  if(pinned) chartPinned=true;
  if(tf===chartTf) return;
  chartTf=tf;
  $('chartTf').textContent=tf;
  $('chartchips').innerHTML=TFS.map(t=>
    `<button type="button" class="chip${t===tf?' on':''}" onclick="setChart('${t}',true)">${t}</button>`).join('');
  setMacdTf(tf);
}

async function act(action,id){
  await fetch('/api/macd/action',{method:'POST',headers:{'Content-Type':'application/json'},
                         body:JSON.stringify({action,id})});
  refresh();
}
function alertCard(a){
  const side=a.bull?'<span class="side L">LONG</span>':'<span class="side S">SHORT</span>';
  const cap=(ok,label)=>`<span class="cap ${ok?'good':'bad'}">${label}</span>`;
  return `<div class="card hot"${a.is_test?' style="border-color:var(--violet)"':''}>
    ${a.is_test?'<div style="color:var(--violet);font-weight:800;font-size:11px;letter-spacing:1px;margin-bottom:6px">TEST SETUP — NOT A REAL SIGNAL</div>':''}
    <div class="row"><div><span class="tf">${a.tf}</span> ${side}</div>
      <div class="px">${(+a.price).toFixed(2)}</div></div>
    <div class="why" style="margin-top:6px">formed ${ago(a.at)} · ${myt(a.at)}</div>
    <div class="caps">${cap(a.curl_bars>0,'curl')}${cap(a.color_ok,'candle')}</div>
    <div class="btns" style="margin-top:10px">
      <a class="b-chart" href="${chartURL(a.tf)}" target="_blank" rel="noopener">Open ${a.tf} chart</a>
    </div>
    <div class="btns">
      <button class="b-acc" onclick="act('accept',${a.id})">Valid</button>
      <button class="b-mute" onclick="act('skip',${a.id})">Skip</button>
    </div></div>`;
}
async function tradeSet(id, field, val){
  const v=parseFloat(val);
  if(!isFinite(v)) return;
  if(v<0 || (v===0 && field!=='be_pct')) return;   // 0 is only meaningful for be_pct (= off)
  await fetch('/api/macd/action',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({action:'trade_set',id,[field]:v})});
  refresh();
}
async function tradeAct(action,id){
  await fetch('/api/macd/action',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({action,id})});
  refresh();
}
const RRS=[2,2.5,3], BEPCTS=[50,60,75];
function num(id,val,field,tid,step){
  return `<input id="${id}" type="number" step="${step||0.01}" value="${val}" inputmode="decimal"
    onchange="tradeSet(${tid},'${field}',this.value)"
    style="width:100%;background:#0c121b;border:1px solid var(--line);border-radius:8px;
           color:var(--txt);padding:8px 9px;font-size:14px;font-family:inherit;
           font-variant-numeric:tabular-nums">`;
}
function rBar(t, r){
  const hi = Math.max(+(t.rr || 3), 1), lo = -1, span = hi - lo;
  const pos = v => Math.max(0, Math.min(100, ((v - lo) / span) * 100));
  const zero = pos(0), now = r == null ? null : pos(r);
  let fill = '';
  if (r != null && Math.abs(r) > 0.001) {
    const a = Math.min(zero, now), b = Math.max(zero, now);
    const col = r >= 0
      ? 'linear-gradient(90deg,rgba(46,196,166,.22),rgba(46,196,166,.85))'
      : 'linear-gradient(90deg,rgba(242,84,91,.85),rgba(242,84,91,.22))';
    fill = `<div class="rfill" style="left:${a}%;width:${b-a}%;background:${col}"></div>`;
  }
  const step = span > 7 ? 2 : 1;          // a 12R trade thins its labels instead of piling up
  let ticks = '', labs = '';
  for (let k = -1; k < hi - 0.001; k++) {
    const x = pos(k);
    ticks += `<div class="rtick${k===0?' zero':''}" style="left:${x}%"></div>`;
    if (k <= 0 || k % step === 0)
      labs += `<span class="rlab${k===-1?' first':''}" style="left:${x}%">${k===0?'0':k+'R'}</span>`;
  }
  ticks += `<div class="rtick" style="left:100%"></div>`;
  labs  += `<span class="rlab last" style="left:100%">${+hi.toFixed(2)}R</span>`;
  const be = (t.be != null && t.be_rr != null)
    ? `<div class="rbe" style="left:${pos(t.be_rr)}%"></div>` : '';
  return `<div class="rwrap"><div class="rbar">${fill}${ticks}${be}${
    now==null?'':`<div class="rnow" style="left:${now}%"></div>`}</div>
    <div class="rlabs">${labs}</div></div>`;
}
function tradeCard(t, live){
  const test=t.is_test?'<span class="why" style="color:var(--violet);font-weight:800"> TEST</span>':'';
  const side=t.bull?'<span class="side L">LONG</span>':'<span class="side S">SHORT</span>';
  const r=(live&&t.sl_points)?(((t.bull?1:-1)*(live-t.entry))/t.sl_points):null;
  const rcol=r==null?'var(--dim)':(r>=0?'var(--green)':'var(--red)');
  const armed=(t.status==='open'&&t.sl_points>0);
  const done={tp:'✅ TAKE PROFIT',sl:'❌ STOP LOSS',closed:'closed'}[t.status];
  if(done) return `<div class="card ${t.status==='sl'?'dead':''}">
    <div class="row"><div><span class="tf">${t.tf}</span> ${side}${test}</div>
      <span style="font-weight:800;color:${t.status==='tp'?'var(--green)':'var(--red)'}">${done}</span></div>
    <div class="why" style="margin-top:6px">entry ${t.entry}${
      t.status==='tp'?` · target ${t.tp} reached`:(t.status==='sl'?` · stop ${t.sl} hit`:' · closed by you')}</div>
    <div class="btns">
      <button class="b-keep" onclick="tradeAct('trade_restore',${t.id})">↩ Restore</button>
      <button class="b-mute" onclick="tradeAct('trade_drop',${t.id})">Remove</button></div>
    <div class="why" style="margin-top:7px">Restore keeps your entry (${t.entry}) and asks for a new stop.</div></div>`;
  const head = `<div class="row"><div><span class="tf">${t.tf}</span> ${side}${test}</div>
      <div style="text-align:right">${armed
        ? `<span style="font-size:19px;font-weight:800;color:${rcol};font-variant-numeric:tabular-nums">${
            r==null ? '—' : (r>=0?'+':'')+r.toFixed(2)+'R'}</span>`
        : '<span style="font-size:12px;font-weight:800;color:var(--violet)">NOT WATCHING YET</span>'}</div></div>`;

  if (armed && t.collapsed) return `<div class="card hot">
    ${head}
    ${rBar(t, r)}
    <div class="bmeta" style="margin-top:2px">
      <span>entry <b>${t.entry}</b></span>
      <span>stop <b style="color:var(--red)">${t.sl}</b> <span style="opacity:.7">${t.sl_points}p</span></span>
      <span>target <b style="color:var(--green)">${t.tp}</b> <span style="opacity:.7">${t.rr}R</span></span>
      <span>break-even <b style="color:var(--gold)">${t.be==null?'off':t.be}</b>${
        t.hit&&t.hit.be?' <span style="opacity:.7">hit</span>':''}</span>
    </div>
    <div class="btns" style="margin-top:10px">
      <button class="b-mute" onclick="tradeAct('trade_collapse',${t.id})">Edit</button>
      <button class="b-mute" onclick="tradeAct('trade_close',${t.id})">Close trade</button>
    </div></div>`;

  return `<div class="card hot">
    ${head}
    ${t.is_test?'<div class="why" style="color:var(--violet)">Rehearsal only · live trade alerts disabled</div>':''}
    ${armed ? rBar(t, r) : ''}
    ${armed?'':`<div class="why" style="margin-top:6px;color:var(--violet)">${
      t.hit&&Object.keys(t.hit).length===0&&t.entry?'Restored at your original entry '+t.entry+'. ':''
      }Type how many points away your stop is — nothing is monitored until you do.</div>`}
    <div class="tgrid">
      <label>entry</label><div>${num('e'+t.id,t.entry,'entry',t.id)}</div>
      <label>stop, points away</label><div>${num('sp'+t.id,t.sl_points,'sl_points',t.id,0.1)}</div>
      <label>stop price</label><div>${num('sl'+t.id,t.sl,'sl',t.id)}</div>
    </div>
    <div class="tlab">Risk-to-reward</div>
    <div class="chips">${RRS.map(v=>`<span class="chip${Math.abs(v-t.rr)<1e-6?' on':''}"
      onclick="tradeSet(${t.id},'rr',${v})">${v}R</span>`).join('')}
      <input type="number" step="0.1" placeholder="other" inputmode="decimal"
        onchange="tradeSet(${t.id},'rr',this.value)"
        style="width:78px;background:#0c121b;border:1px solid var(--line);border-radius:8px;
               color:var(--txt);padding:6px 8px;font-size:12.5px;font-family:inherit"></div>
    <div class="tgrid" style="margin-top:9px">
      <label>target, points</label><div class="ro">${t.tp_points}</div>
      <label>target price</label><div>${num('tp'+t.id,t.tp,'tp',t.id)}</div>
    </div>
    <div class="tlab">Break-even ping at</div>
    <div class="chips">${BEPCTS.map(v=>{const on=Math.abs(v-(t.be_pct||0))<1e-6;
      return `<span class="chip${on?' on':''}" onclick="tradeSet(${t.id},'be_pct',${on?0:v})"
        >${v}%</span>`;}).join('')}</div>
    <div class="bemsg">${t.be==null
      ? '<span style="color:var(--dim)">off — tap a percentage to switch it on</span>'
      : `${t.be_rr}R → <b>${t.be}</b>${t.hit&&t.hit.be?' · ✔ already hit '+myt(t.hit.be):''}`}</div>
    <div class="btns">
      ${armed?`<button class="b-acc" onclick="tradeAct('trade_collapse',${t.id})">✓ Save</button>`:''}
      <button class="b-mute" onclick="tradeAct('trade_close',${t.id})">Close trade</button></div>
  </div>`;
}
function watchCard(w){
  const test=w.is_test?'<span class="why" style="color:var(--violet);font-weight:800"> TEST</span>':'';
  const s=w.bull?'<span class="side L">LONG</span>':'<span class="side S">SHORT</span>';
  const dead=w.status==='died';
  return `<div class="card ${dead?'dead':''}">
    <div class="row"><div><span class="tf">${w.tf}</span> ${s}${test}</div>
      <span class="why">${dead?'SETUP DIED':(w.death_overridden?'watching · your override':'watching')}</span></div>
    ${dead?`<div class="deadnote">⌛ ${w.death_reason}</div>`:''}
    <div class="why" style="margin-top:7px">${remindOn.has(w.tf)?`⏰ ${w.tf} candle reminder is ON`:`⏰ ${w.tf} reminder off`}${
      w.last_entry_ping?` · 🎯 entry ping ${myt(w.last_entry_ping)}`:''}</div>
    <div class="btns">${dead
      ?`<button class="b-keep" onclick="act('keep',${w.id})">↩ Keep watching</button>
        <button class="b-mute" onclick="act('stop',${w.id})">Confirm stop</button>`
      :`<button class="b-took" onclick="act('took',${w.id})">💰 Took it</button>
        <button class="b-mute" onclick="act('stop',${w.id})">✋ Stop</button>`}</div></div>`;
}
function boardRow(b){
  const ok=b.tracking!==false;
  const pts=(b.price-b.ema52);
  const near=Math.abs(pts)<=(b.atr_pts||9e9)*0.15;
  const status=b.blocked.length
      ? `<span style="color:var(--red);font-size:12px;text-align:right">${b.blocked.join(' · ')}</span>`
      : (b.touching?'<span style="color:var(--gold);font-weight:800;letter-spacing:.5px">TOUCHING</span>'
      : '<span style="color:var(--green);font-weight:700">clear</span>');
  return `<div class="bcard" onclick="openChart('${b.tf}')">
    <div class="brow">
      <div class="bleft">
        <span class="live${ok?'':' bad'}"></span><span class="btf">${b.tf}</span>
        <span style="color:${b.bull?'var(--green)':'var(--red)'};font-size:11px">${b.bull?'▲':'▼'}</span>
      </div>
      <div style="flex:1;text-align:right">${status}</div>
    </div>
    <div class="bmeta">
      <span>from EMA-52 <b style="color:${near?'var(--gold)':'var(--txt)'}">${pts>0?'+':''}${pts.toFixed(2)}</b></span>
      <span>near zero <b style="color:${b.in_band?'var(--gold)':'var(--dim)'}">${b.in_band?'YES':'no'}</b>
        <span style="opacity:.7">${b.macd_abs}/${b.nz_level}</span></span>
      <span>EMA gap <b>${b.ema_gap}</b> <span style="opacity:.7">${b.gap_atr}a</span></span>
      <span>ATR <b>${b.atr_pts}</b></span>
    </div>
  </div>`;
}
const TFS=['1m','3m','5m','15m','30m','45m','1h','2h','3h','4h','6h','12h'];
const TFM={'1m':1,'3m':3,'5m':5,'15m':15,'30m':30,'45m':45,'1h':60,'2h':120,'3h':180,'4h':240,'6h':360,'12h':720};
const TV={'1m':'1','3m':'3','5m':'5','15m':'15','30m':'30','45m':'45','1h':'60','2h':'120','3h':'180','4h':'240',
          '6h':'360','12h':'720'};

function chartURL(tf){
  return `https://www.tradingview.com/chart/?symbol=CAPITALCOM%3AXAUUSD&interval=${TV[tf]||'15'}`;
}
function myt(iso){
  if(!iso) return '';
  const d=new Date(iso);
  if(isNaN(d)) return '';
  return d.toLocaleTimeString('en-GB',{hour:'numeric',minute:'2-digit',hour12:true})
          .replace(/\s?(am|pm)/i,m=>m.trim().toLowerCase());
}
function ago(iso){
  const s=Math.floor((Date.now()-new Date(iso))/1000);
  if(s<60) return 'just now';
  const m=Math.floor(s/60);
  if(m<60) return m+' min ago';
  const h=Math.floor(m/60);
  return h+'h '+(m%60)+'m ago';
}
let remindOn=new Set();
let reminderSchedules={}, reminderDefaults={}, reminderCustom=new Set();
let remEditTf='30m', remDraft=[], remDirty=false, remStatus='', remStatusTone='';
let watcherMuted=false;
async function toggleWatcher(){
  watcherMuted=!watcherMuted;
  renderWatcher();
  await fetch('/api/macd/action',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({action:'watcher',muted:watcherMuted})});
  refresh();
}
let macdMuted=false;
function renderMacdAlerts(){
  const b=$('macdbtn');
  b.textContent=macdMuted?'off':'on';
  b.className='chip'+(macdMuted?'':' on');
  b.setAttribute('aria-checked',macdMuted?'false':'true');
  $('macdsub').textContent=macdMuted
    ? '— every MACD ping is off · SNR is unaffected'
    : '— setup, entry, trade and candle-close pings';
}
async function toggleMacdAlerts(){
  const want=!macdMuted;
  macdMuted=want; renderMacdAlerts();                 // optimistic, so the chip responds at once
  try{
    const response=await fetch('/api/macd/action',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({action:'macd_alerts',muted:want})});
    if(!response.ok) throw new Error('The server could not save that switch');
  }finally{ refresh(); }
}
function renderWatcher(){
  const b=$('wmbtn');
  b.textContent=watcherMuted?'muted':'on';
  b.className='chip'+(watcherMuted?'':' on');
  $('wmsub').textContent=watcherMuted
    ? '— muted, no entry notifications (setups still tracked)'
    : '— tells you the moment the curl starts';
}
async function toggleRemind(tf){
  const want=!remindOn.has(tf);
  if(want) remindOn.add(tf); else remindOn.delete(tf);   // optimistic, so the chip responds at once
  renderChips();
  try{
    const response=await fetch('/api/macd/action',{method:'POST',headers:{'Content-Type':'application/json'},
                           body:JSON.stringify({action:'remind',tf,on:want,owner:'macd'})});
    if(!response.ok) throw new Error('The server could not save that reminder');
  }finally{ refresh(); }
}
let lastCloses={};
function setReminderStatus(text,tone=''){
  remStatus=text; remStatusTone=tone;
  const el=$('remmsg');
  if(el){ el.textContent=text; el.className='rem-msg'+(tone?' '+tone:''); }
}
function fmtSecs(s){
  if(s%60===0) return (s/60)+' min';
  if(s>=60){ const m=Math.floor(s/60), r=s%60; return m+'m '+r+'s'; }
  return s+'s';
}
function selectReminderTf(tf){
  if(!TFS.includes(tf)||tf===remEditTf) return;
  if(remDirty){
    setReminderStatus('Save or discard the current changes before switching timeframe.','error');
    return;
  }
  remEditTf=tf;
  remDraft=[...(reminderSchedules[tf]||reminderDefaults[tf]||[60])];
  remStatus=''; remStatusTone='';
  renderReminderEditor();
}
function addReminderMinute(){
  const input=$('reminput'), raw=Number(input.value), max=TFM[remEditTf]*60-1;
  if(!Number.isInteger(raw)||raw<1||raw>max){
    setReminderStatus(`${remEditTf} times must be whole seconds from 1 to ${max} (${fmtSecs(max)}).`,'error');
    input.focus(); return;
  }
  if(remDraft.includes(raw)){
    setReminderStatus(`${fmtSecs(raw)} is already in this schedule.`,'error');
    input.focus(); return;
  }
  if(remDraft.length>=20){
    setReminderStatus('Use no more than 20 alert times for one timeframe.','error'); return;
  }
  remDraft=[...remDraft,raw].sort((a,b)=>b-a);
  remDirty=true; remStatus='Unsaved changes'; remStatusTone='';
  input.value='';
  renderReminderEditor();
}
function removeReminderMinute(sec){
  remDraft=remDraft.filter(m=>m!==sec);
  remDirty=true;
  remStatus=remDraft.length?'Unsaved changes':'Add at least one time, or discard these changes.';
  remStatusTone=remDraft.length?'':'error';
  renderReminderEditor();
}
function discardReminderTimes(){
  remDraft=[...(reminderSchedules[remEditTf]||reminderDefaults[remEditTf]||[60])];
  remDirty=false; remStatus='Changes discarded'; remStatusTone='';
  renderReminderEditor();
}
async function saveReminderTimes(){
  if(!remDraft.length){
    setReminderStatus('Keep at least one alert time, or switch this timeframe off.','error'); return;
  }
  const save=$('remsave'); save.disabled=true; setReminderStatus('Saving...');
  try{
    const response=await fetch('/api/macd/action',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({action:'remind_times',tf:remEditTf,seconds:remDraft})});
    const data=await response.json();
    if(!response.ok||!data.ok) throw new Error(data.error||'The server rejected these times');
    reminderSchedules[remEditTf]=[...data.remind_at];
    reminderCustom.add(remEditTf);
    remDraft=[...data.remind_at]; remDirty=false;
    remStatus=`Saved ${remEditTf}: ${remDraft.map(fmtSecs).join(', ')} before close`;
    remStatusTone='ok'; renderReminderEditor();
    refresh();
  }catch(error){
    save.disabled=false;
    setReminderStatus(error.message||'Could not save. Check the server and try again.','error');
  }
}
async function resetReminderTimes(){
  setReminderStatus('Resetting...');
  try{
    const response=await fetch('/api/macd/action',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({action:'remind_times',tf:remEditTf,seconds:null})});
    const data=await response.json();
    if(!response.ok||!data.ok) throw new Error(data.error||'Could not restore the default');
    reminderSchedules[remEditTf]=[...data.remind_at];
    reminderCustom.delete(remEditTf);
    remDraft=[...data.remind_at]; remDirty=false;
    remStatus=`${remEditTf} reset to its default times`;
    remStatusTone='ok'; renderReminderEditor();
    refresh();
  }catch(error){ setReminderStatus(error.message||'Could not reset. Try again.','error'); }
}
function renderReminderEditor(){
  if(!$('remeditor')) return;
  const schedule=tf=>reminderSchedules[tf]||reminderDefaults[tf]||[60];
  $('remtfs').innerHTML=TFS.map(tf=>`<button type="button" class="rem-tf${tf===remEditTf?' active':''}"
      aria-pressed="${tf===remEditTf}" onclick="selectReminderTf('${tf}')">
      <span>${tf}</span><span class="rem-tf-times">${schedule(tf).map(fmtSecs).join(',')}</span></button>`).join('');
  $('remtitle').textContent=`${remEditTf} alert times`;
  $('remrange').textContent=`1 to ${TFM[remEditTf]*60-1} seconds before close`;
  $('remstate').textContent=`${remindOn.has(remEditTf)?'enabled':'currently off'} | ${
    reminderCustom.has(remEditTf)?'custom schedule':'default schedule'}`;
  $('rempills').innerHTML=remDraft.length?remDraft.map(m=>`<span class="rem-pill">${fmtSecs(m)}
      <button type="button" aria-label="Remove ${fmtSecs(m)} alert" onclick="removeReminderMinute(${m})">&times;</button>
      </span>`).join(''):'<span class="why" style="color:var(--red)">No alert times in this draft.</span>';
  const input=$('reminput'); input.max=TFM[remEditTf]*60-1;
  $('remsave').disabled=!remDirty||!remDraft.length;
  $('remdiscard').disabled=!remDirty;
  setReminderStatus(remStatus,remStatusTone);
  const close=lastCloses[remEditTf];
  if(close&&remDraft.length){
    const at=remDraft.map(s=>myt(new Date(new Date(close)-s*1000).toISOString())).join(', ');
    $('rempreview').innerHTML=`Next ${remEditTf} close: <b>${myt(close)}</b> local market time<br>`
      +`This schedule alerts at <b>${at}</b>. ${remindOn.has(remEditTf)?'It is enabled now.':'Turn the timeframe on above when you want it active.'}`;
  }else $('rempreview').textContent='Add at least one time to see the next alert preview.';
}

function renderChips(){
  $('chips').innerHTML=TFS.map(t=>`<span class="chip${remindOn.has(t)?' on':''}" onclick="toggleRemind('${t}')">${t}${
    remindOn.has(t)?`<span class="t">${fmtLeft(lastCloses[t])}</span>`:''}</span>`).join('');
}
function fmtLeft(iso){
  if(!iso) return '';
  const ms=new Date(iso)-new Date();
  if(ms<0) return '';
  const h=Math.floor(ms/3600000), m=Math.floor(ms/60000)%60, s=Math.floor(ms/1000)%60;
  if(h) return `${h}h${String(m).padStart(2,'0')}`;
  if(m) return s?`${m}m ${s}s`:`${m}m`;
  return `${Math.floor(ms/1000)}s`;
}
async function refresh(){
  const seq=++refreshSeq;
  try{
    const response=await fetch('/api/macd/state');
    if(!response.ok) throw new Error('MACD state unavailable');
    const s=await response.json();
    if(seq!==refreshSeq) return;
    const bd=s.board||[];
    $('banner').textContent=s.meta.macd_muted?'MACD signals are off. SNR alerts continue to run.':'';
    const notices=s.notifications||[];
    const newestNotice=notices[notices.length-1];
    if(seenSeq===null) seenSeq=newestNotice?.seq||0;
    if(newestNotice && newestNotice.seq>seenSeq){
      seenSeq=newestNotice.seq;
      latestNotification=newestNotice.title+' · '+newestNotice.detail;
      if(document.getElementById('macdPanel')?.hidden===false) notifySound();
    }
    $('macdnotice').className=latestNotification?'banner':'';
    $('macdnotice').textContent=latestNotification;
    const pend=s.alerts.filter(a=>a.status==='pending');
    $('np').textContent=pend.length;
    $('alerts').innerHTML=pend.length?pend.map(alertCard).join(''):'<div class="empty">no setups forming</div>';
    // missed / expired setups, collapsed by default with a per-timeframe tally
    const gone=s.alerts.filter(a=>['expired','superseded','skipped'].includes(a.status));
    if(gone.length){
      const tally={};
      gone.forEach(a=>tally[a.tf]=(tally[a.tf]||0)+1);
      const summary=Object.entries(tally).map(([t,n])=>`${n} ${t}`).join(' · ');
      $('missedwrap').innerHTML=`
        <div class="missed${missedOpen?' open':''}" onclick="toggleMissedMacd()">
          missed / expired: ${summary}<span class="arrow">▾</span></div>
        ${missedOpen?`<div class="missedlist">${gone.map(a=>
          `<div class="missedrow"><span><b>${a.tf}</b> ${a.bull?'LONG':'SHORT'} · ${myt(a.at)} · ${a.status}${
            a.expired_why?' ('+a.expired_why+')':''}</span>
            <span class="xbtn" onclick="event.stopPropagation();act('drop',${a.id})">✕</span></div>`).join('')}
          <div class="clearall" onclick="event.stopPropagation();act('clear_missed',0)">clear all</div>
          </div>`:''}`;
    } else { $('missedwrap').innerHTML=''; }
    const act_=s.watches.filter(w=>['watching','died'].includes(w.status));
    $('nw').textContent=act_.length;
    $('watches').innerHTML=act_.length?act_.map(watchCard).join(''):'<div class="empty">nothing being watched</div>';
    $('board').innerHTML=bd.map(boardRow).join('');
    // Do not re-render while he is typing into a trade field - it would wipe the keystroke.
    const tr=s.trades||[], focused=document.activeElement,
          typing=focused&&focused.tagName==='INPUT'&&$('trades')&&$('trades').contains(focused);
    $('nt').textContent=tr.filter(t=>t.status==='open'&&t.sl_points>0).length;
    if(!typing) $('trades').innerHTML=tr.length
        ? tr.map(t=>tradeCard(t,s.meta.live_price)).join('')
        : '<div class="empty">no live trades · press "Took it" on a watch to start one</div>';
    watcherMuted=!!s.meta.watcher_muted; renderWatcher();
    macdMuted=!!s.meta.macd_muted; renderMacdAlerts();
    remindOn=new Set(s.reminders||[]);          // server is the source of truth
    lastCloses=s.meta.closes||{};
    renderChips();
    const sched=s.meta.remind_at||{};
    reminderSchedules=sched;
    reminderDefaults=s.meta.remind_defaults||{};
    reminderCustom=new Set(Object.keys(s.meta.remind_custom||{}));
    const remFocused=document.activeElement&&$('remeditor').contains(document.activeElement);
    if(!remDirty&&!remFocused)
      remDraft=[...(sched[remEditTf]||reminderDefaults[remEditTf]||[60])];
    $('remsched').innerHTML=TFS.map(t=>{
        const on=remindOn.has(t), close=lastCloses[t];
        if(!close) return `<span style="opacity:.55">${on?'●':'○'} ${t} — tap it on to see its times</span>`;
        const cl=new Date(close);
        const pings=(sched[t]||[60]).map(s=>myt(new Date(cl-s*1000).toISOString())).join(', ');
        return `<span style="color:${on?'var(--gold)':'var(--dim)'};font-weight:${on?700:400}">`
             +`${on?'●':'○'} ${t}</span> closes <b style="color:var(--txt)">${myt(close)}</b>`
             +` · pings ${pings}`;
      }).join('<br>')
      +'<br><span style="opacity:.75">Local time · no ping at the close itself</span>';
    // Follow the newest setup, but only re-point the chart when it is a DIFFERENT setup —
    // otherwise every 10s refresh reloads the iframe and loses his scroll position.
    if(!remFocused) renderReminderEditor();
    const newest=(pend[0]||act_[0]||null);
    if(!chartTf) setChart(newest? newest.tf : '15m');
    else if(!chartPinned && newest && newest.id!==chartSrcId) setChart(newest.tf);
    if(newest) chartSrcId=newest.id;
    const nz=s.meta.nz15;
    const auto=(nz==null);
    $('nzchips').innerHTML=NZ.map(v=>{
      const on=(v==='auto')?auto:(!auto&&Math.abs(v-nz)<1e-6);
      return `<span class="chip${on?' on':''}" onclick="setNZ('${v}')">${v==='auto'?'AUTO':v}</span>`;
    }).join('');
    const l15=(bd.find(x=>x.tf==='15m')||{}).nz_level;
    $('nzbig').textContent = auto ? (l15??'…') : nz;
    $('nzsub').textContent  = auto ? 'on the 15m · AUTO, tracks volatility' : 'on the 15m · fixed';
    $('nzshow').textContent = auto
      ? 'every timeframe scales itself from live volatility'
      : `1h ${(nz*2.25).toFixed(2)} · 2h ${(nz*3.05).toFixed(2)} · 4h ${(nz*4.34).toFixed(2)} · 12h ${(nz*8.53).toFixed(2)}`;
    $('macdhist').innerHTML=(s.history||[]).slice(0,10).join('<br>')||'—';

    if(!bd.length) $('board').innerHTML='<div class="empty">Waiting for at least 120 candles per timeframe.</div>';
    $('night').textContent='';
  }catch(error){
    $('banner').textContent=error.message||'MACD state unavailable';
  }
}
function toggleMissedMacd(){missedOpen=!missedOpen;refresh()}
Object.assign(window,{refreshMacd:refresh,setNZ,setNZfield,openChart,setChart,act,tradeSet,tradeAct,
  toggleWatcher,toggleMacdAlerts,toggleRemind,selectReminderTf,addReminderMinute,removeReminderMinute,
  discardReminderTimes,saveReminderTimes,resetReminderTimes,toggleMissedMacd});
})();
