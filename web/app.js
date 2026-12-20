function ensureSnrChart(){
  if(snrChart) return true;
  const empty=$('snrchartempty'), LWC=window.LightweightCharts;
  if(!LWC){
    empty.hidden=false;
    empty.textContent='The interactive chart could not load. The local chart assets are missing; restart the local server.';
    return false;
  }
  const mytTime=time=>new Intl.DateTimeFormat('en-GB',{timeZone:'Asia/Kuala_Lumpur',day:'2-digit',month:'short',hour:'2-digit',minute:'2-digit',hour12:false}).format(new Date(Number(time)*1000));
  snrChart=LWC.createChart($('snrchart'),{
    autoSize:true,
    layout:{background:{type:'solid',color:'#b9b9b9'},textColor:'#161616',fontSize:FLOAT?9:12,fontFamily:'-apple-system,system-ui,Segoe UI,Roboto,sans-serif'},
    grid:{vertLines:{color:'#a5a5a5'},horzLines:{color:'#a5a5a5'}},
    rightPriceScale:{borderColor:'#8c8c8c',scaleMargins:{top:.08,bottom:.08}},
    timeScale:{borderColor:'#8c8c8c',timeVisible:true,secondsVisible:false,rightOffset:4,barSpacing:8,tickMarkFormatter:mytTime},
    localization:{locale:'en-MY',priceFormatter:price=>Number(price).toFixed(FLOAT?0:2),timeFormatter:mytTime,
      tickmarksPriceFormatter:prices=>{
        const step=prices.length>1?Math.abs(prices[1]-prices[0]):1;
        return prices.map(p=>Number(p).toFixed(FLOAT&&step>=1?0:2));
      }},
    crosshair:{mode:LWC.CrosshairMode.Normal,vertLine:{color:'#3c3c3c',labelBackgroundColor:'#161616'},horzLine:{color:'#3c3c3c',labelBackgroundColor:'#161616'}},
    trackingMode:{exitMode:LWC.TrackingModeExitMode.OnTouchEnd},
    handleScroll:{mouseWheel:true,pressedMouseMove:true,horzTouchDrag:true,vertTouchDrag:true},
    handleScale:{axisPressedMouseMove:{time:true,price:true},axisDoubleClickReset:{time:true,price:true},mouseWheel:true,pinch:true}
  });
  snrSeries=snrChart.addSeries(LWC.CandlestickSeries,{
    upColor:'#f5f5f5',downColor:'#161616',borderUpColor:'#161616',borderDownColor:'#161616',
    wickUpColor:'#161616',wickDownColor:'#161616',priceLineColor:'#3c3c3c',
    priceFormat:{type:'price',precision:2,minMove:.01}
  });
  snrChart.timeScale().subscribeVisibleLogicalRangeChange(()=>{ snrRangeAt=performance.now(); requestAnimationFrame(drawSnrChart); });
  bindChartTap();
  snrChart.subscribeCrosshairMove(param=>{
    const bar=param.seriesData&&param.seriesData.get(snrSeries);
    snrHovering=Boolean(param.point&&bar);
    renderSnrOhlc(bar||(snrBars.length?snrBars[snrBars.length-1]:null));
  });
  ['pointermove','pointerup','wheel','touchmove'].forEach(name=>$('snrchart').addEventListener(name,()=>requestAnimationFrame(drawSnrChart),{passive:true}));
  if(window.ResizeObserver){
    snrResize=new ResizeObserver(()=>requestAnimationFrame(drawSnrChart));
    snrResize.observe($('snrchartwrap'));
  }
  bindZoneCanvas();
  setSnrChartTool();
  return true;
}
function setSnrTimeframe(tf){
  if(!SNR_DISPLAY_TFS.includes(tf)) return;
  snrTf=tf; writeLocal(SNR_TF_KEY,tf);
  SNR_DISPLAY_TFS.forEach(v=>$('stf'+v).className='chip'+(v===tf?' on':''));
  $('snrTf').textContent=tf; $('snrtfchip').textContent=tf;
  loadSnrCandles(true);
}
function renderSnrOhlc(bar){
  if(!bar){ $('snrohlc').textContent='Waiting for candles'; return; }
  const value=key=>Number(bar[key]).toFixed(2);
  $('snrohlc').textContent=`O ${value('open')}  H ${value('high')}  L ${value('low')}  C ${value('close')}`;
}
async function toggleSnrFullscreen(){
  const card=$('snrlivecard');
  try{
    if(document.fullscreenElement) await document.exitFullscreen();
    else if(card.requestFullscreen) await card.requestFullscreen();
    else throw new Error('Full screen is not available in this browser');
  }catch(error){ setZoneMessage(error.message,'error'); }
}
function syncSnrFullscreen(){
  $('zfull').textContent=document.fullscreenElement?'Exit full screen':'Full screen';
  requestAnimationFrame(drawSnrChart);
}
function setSnrChartTool(tool='move'){
  snrTool=['draw','line','edit'].includes(tool)?tool:'move';
  $('zmove').className=snrTool==='move'||snrTool==='edit'?'on':'';
  $('zdraw').className=snrTool==='draw'?'on':'';
  $('zline').className=snrTool==='line'?'on':'';
  $('snroverlay').className='snr-zone-overlay'+(snrTool!=='move'?' drawing':'');
  $('zcharthelp').textContent=snrTool==='draw'
    ? 'Drag anywhere to move the crosshair · tap to set one edge, move it to the other edge, tap again to arm the zone.'
    : snrTool==='line'
      ? 'Drag anywhere to move the crosshair to your breakout level · tap to arm the line.'
      : snrTool==='edit'
        ? 'Drag the selected zone (middle moves it, edges resize it) or line · tap anywhere else when done.'
        : 'Drag in any direction to move · pinch, wheel, or drag the right price scale to zoom · tap the chart for the wheel (timeframes, Draw zone, Draw line) · hold, move to a price and let go to draw a line there · tap a line or a zone\'s border to edit it.';
  if(snrTool!=='edit'){ snrSelected=null; snrLineSelected=null; }
  closeHoldLine();
  snrPreview=null; snrDrag=null; snrFirst=null;
  snrCross=snrTool==='draw'||snrTool==='line'?startCross():null;
  if(FLOAT&&snrTool!=='move') setZoneMessage($('zcharthelp').textContent);
  $('zcancel').hidden=!(snrTool==='draw'||snrTool==='line');
  closeTfWheel();
  renderSnrZoneSelection();
  requestAnimationFrame(drawSnrChart);
}

function snrPane(){
  const r=$('snroverlay').getBoundingClientRect();
  const sw=snrChart?snrChart.priceScale('right').width():56, th=snrChart?snrChart.timeScale().height():26;
  return {w:Math.max(1,r.width-sw),h:Math.max(1,r.height-th)};
}
function startCross(){
  const pane=snrPane(), last=snrBars[snrBars.length-1];
  const y=last&&snrSeries?snrSeries.priceToCoordinate(last.close):null;
  return {x:pane.w/2,y:Number.isFinite(y)&&y>0&&y<pane.h?y:pane.h/2};
}
function moveCross(x,y){
  const pane=snrPane();
  snrCross={x:Math.min(Math.max(x,0),pane.w),y:Math.min(Math.max(y,0),pane.h)};
  const price=priceAtY(snrCross.y), time=xToTime(snrCross.x);
  snrPreview=snrTool==='draw'&&snrFirst!=null&&price!=null&&time!=null
    ?{low:snrFirst.price,high:price,from:Math.min(snrFirst.time,time),until:Math.max(snrFirst.time,time)}:null;
  requestAnimationFrame(drawSnrChart);
}
async function placeCrossPoint(){
  const price=snrCross?priceAtY(snrCross.y):null, time=snrCross?xToTime(snrCross.x):null;
  if(price==null||snrSaving) return;
  const line=snrTool==='line';
  if(!line&&time==null){ setZoneMessage('Waiting for candles before a zone can be drawn.','error'); return; }
  if(!line&&snrFirst==null){
    snrFirst={price,time}; moveCross(snrCross.x,snrCross.y);
    setZoneMessage(`Corner ${price.toFixed(2)} set · move the crosshair to the opposite corner and tap.`);
    return;
  }
  const low=line?price:Math.min(snrFirst.price,price), high=line?price:Math.max(snrFirst.price,price);
  const from=line?null:Math.min(snrFirst.time,time), until=line?null:Math.max(snrFirst.time,time);
  if(!line&&high-low<0.05){
    setZoneMessage('That zone is too thin to arm — move the crosshair further up or down.','error'); return;
  }
  if(!line&&until-from<snrStep()/2){
    setZoneMessage('Move the crosshair sideways too — a rectangle needs a start and an end time.','error'); return;
  }
  if(!line&&until<=radarNow()){
    setZoneMessage('Put the right edge to the right of the last candle — a zone only alerts until its right edge.','error'); return;
  }
  snrSaving=true;
  try{
    await snrPost(line?{action:'snr_line_add',price}
      :{action:'snr_add',low,high,active_from:isoAt(from),active_until:isoAt(until)});
    setSnrChartTool('move');
    await refresh();
    setZoneMessage(line?`Breakout line armed at ${price.toFixed(2)} · it alerts the moment price touches it.`
      :`Zone armed until ${mytShort(isoAt(until))} — it alerts the moment price touches it.`,'ok');
  }catch(error){ setZoneMessage(error.message,'error'); }
  finally{ snrSaving=false; requestAnimationFrame(drawSnrChart); }
}

function bindChartTap(){
  const el=$('snrchart');
  const multi=event=>{ if(!event.isPrimary&&event.pointerType!=='mouse'){ snrTapStart=null; cancelHold(); snrMultiAt=performance.now(); } };
  ['pointerdown','pointermove','pointerup','pointercancel'].forEach(name=>document.addEventListener(name,multi,true));
  el.addEventListener('pointerdown',event=>{
    if(!event.isPrimary||event.button>0){ snrTapStart=null; cancelHold(); return; }
    cancelHold();
    if(snrHoldLine!=null){ closeHoldLine(); snrTapStart=null; return; }
    const now=performance.now(), range=snrChart.timeScale().getVisibleLogicalRange();
    snrTapStart=now-snrRangeAt<300||now-snrMultiAt<500?null
      :{x:event.clientX,y:event.clientY,t:now,from:range?range.from:null};
    if(snrTapStart&&snrTool==='move') startHold(event);
  });
  el.addEventListener('pointermove',event=>{
    if(snrTapStart&&Math.hypot(event.clientX-snrTapStart.x,event.clientY-snrTapStart.y)>8) snrTapStart=null;
    moveHold(event.clientX,event.clientY,event.pointerType==='mouse');
  });
  el.addEventListener('pointercancel',()=>{ snrTapStart=null; if(!snrHold||!snrHold.active) cancelHold(); });
  el.addEventListener('touchmove',event=>{ if(event.touches.length===1) moveHold(event.touches[0].clientX,event.touches[0].clientY,false); },{passive:true});
  el.addEventListener('touchend',()=>finishHold());
  el.addEventListener('touchcancel',()=>cancelHold());
  el.addEventListener('contextmenu',event=>{ if(snrHold||snrHoldLine!=null) event.preventDefault(); });
  el.addEventListener('pointerup',event=>{
    if(snrHold&&snrHold.active){ snrTapStart=null; finishHold(); return; }
    cancelHold();
    const start=snrTapStart; snrTapStart=null;
    const now=performance.now();
    if(!start||!event.isPrimary||now-start.t>350||now-snrMultiAt<500) return;
    const range=snrChart.timeScale().getVisibleLogicalRange();
    if(range&&start.from!=null&&Math.abs(range.from-start.from)>0.01) return;
    const box=el.getBoundingClientRect(), pane=snrPane();
    const x=event.clientX-box.left, y=event.clientY-box.top;
    if(x<0||y<0||x>pane.w||y>pane.h) return;
    onSnrChartTap({point:{x,y}});
  });
}

function startHold(event){
  snrHold={x:event.clientX,y:event.clientY,sx:event.clientX,sy:event.clientY,active:false,
    timer:setTimeout(()=>{
      if(!snrHold) return;
      const at=chartPoint(snrHold.x,snrHold.y);
      if(!at||snrTool!=='move'){ snrHold=null; return; }
      snrHold.active=true; snrTapStart=null;
    },350)};
}
function moveHold(x,y,mouse){
  if(!snrHold) return;
  if((!snrHold.active||mouse)&&Math.abs(x-snrHold.sx)+Math.abs(y-snrHold.sy)>=5){ cancelHold(); return; }
  snrHold.x=x; snrHold.y=y;
}
function cancelHold(){ if(snrHold) clearTimeout(snrHold.timer); snrHold=null; }
function finishHold(){
  const hold=snrHold; cancelHold();
  if(!hold||!hold.active) return;
  const at=chartPoint(hold.x,hold.y), price=at?priceAtY(at.y):null;
  if(price!=null) openHoldLine(at.x,at.y,price);
}

function chartPoint(clientX,clientY){
  const box=$('snrchart').getBoundingClientRect(), pane=snrPane();
  const x=clientX-box.left, y=clientY-box.top;
  return x<0||y<0||x>pane.w||y>pane.h?null:{x,y};
}
function openHoldLine(x,y,price){
  snrHoldLine=Math.round(price*100)/100; snrHoldAt=performance.now();
  $('holdprice').textContent=snrHoldLine.toFixed(2);
  const box=$('holdline'), wrap=$('snrchartwrap'); box.hidden=false;
  const w=box.offsetWidth, h=box.offsetHeight;
  box.style.left=Math.max(4,Math.min(x-w/2,wrap.clientWidth-w-4))+'px';
  box.style.top=Math.max(4,Math.min(y-h-44>=4?y-h-44:y+36,wrap.clientHeight-h-4))+'px';
  snrPreview={line:snrHoldLine};
  requestAnimationFrame(drawSnrChart);
}
function closeHoldLine(){
  if(snrHoldLine==null) return;
  snrHoldLine=null; snrPreview=null; $('holdline').hidden=true;
  requestAnimationFrame(drawSnrChart);
}
async function holdLineTap(event,draw){
  event.stopPropagation();
  if(performance.now()-snrHoldAt<350) return;
  const price=snrHoldLine;
  if(!draw||price==null){ closeHoldLine(); return; }
  if(snrSaving) return;
  snrSaving=true;
  try{
    await snrPost({action:'snr_line_add',price});
    await refresh();
    setZoneMessage(`Line armed at ${price.toFixed(2)} · it alerts the moment price touches it.`,'ok');
  }catch(error){ setZoneMessage(error.message,'error'); }
  finally{ snrSaving=false; if(snrHoldLine===price) closeHoldLine(); }
}
function onSnrChartTap(param){
  if(snrTool!=='move'||!param.point||!snrSeries) return;
  const {x,y}=param.point, line=lineAtY(y), hit=line?null:zoneAt(x,y);
  if(line||hit){
    snrLineSelected=line?line.z.id:null; snrSelected=hit?hit.z.id:null;
    setSnrChartTool('edit');
    return;
  }
  openTfWheel(x,y);
}

function openTfWheel(x,y){
  const wrap=$('snrchartwrap'), w=wrap.clientWidth, h=wrap.clientHeight, r=68;
  const k=Math.max(.6,Math.min(1,(Math.min(w,h)/2-4)/(r+24))), edge=(r+24)*k+4;
  const ring=$('tfring'), n=SNR_DISPLAY_TFS.length;
  ring.style.left=Math.min(Math.max(x,edge),Math.max(edge,w-edge))+'px';
  ring.style.top=Math.min(Math.max(y,edge),Math.max(edge,h-edge))+'px';
  ring.style.transform=k<1?`scale(${k.toFixed(3)})`:'';
  ring.innerHTML=SNR_DISPLAY_TFS.map((tf,i)=>{
    const a=i/n*2*Math.PI-Math.PI/2;
    return `<button type="button" class="${tf===snrTf?'on':''}" style="left:${(r*Math.cos(a)).toFixed(1)}px;top:${(r*Math.sin(a)).toFixed(1)}px" onclick="tfWheelTap(event,'${tf}')">${tf}</button>`;
  }).join('')
    +`<button type="button" class="tool" style="left:0;top:-17px" onclick="tfWheelTap(event,null,'draw')">Zone</button>`
    +`<button type="button" class="tool" style="left:0;top:17px" onclick="tfWheelTap(event,null,'line')">Line</button>`;
  snrWheelPoint={x,y};
  tfWheelAt=performance.now();
  $('tfwheel').hidden=false;
}

function tfWheelTap(event,tf,tool){
  event.stopPropagation();
  if(performance.now()-tfWheelAt<350) return;
  closeTfWheel();
  if(tf) setSnrTimeframe(tf);
  else if(tool){
    setSnrChartTool(tool);
    if(snrWheelPoint) moveCross(snrWheelPoint.x,snrWheelPoint.y);
  }
}
function closeTfWheel(){ const el=$('tfwheel'); if(el) el.hidden=true; }
function chartX(event){ return event.clientX-$('snrchart').getBoundingClientRect().left; }
function chartY(event){ return event.clientY-$('snrchart').getBoundingClientRect().top; }
function priceAtY(y){
  const price=snrSeries&&snrSeries.coordinateToPrice(y);
  return Number.isFinite(price)?price:null;
}
function snrStep(){ return SNR_TF_SECONDS[snrTf]||60; }
function isoAt(t){ return new Date(t*1000).toISOString(); }
function mytShort(iso){
  return new Date(iso).toLocaleString('en-GB',{timeZone:'Asia/Kuala_Lumpur',day:'2-digit',month:'short',
    hour:'numeric',minute:'2-digit',hour12:true}).replace(/\s?(am|pm)/i,m=>m.trim().toLowerCase());
}
function timeToLogical(t){
  const n=snrBars.length; if(!n||!Number.isFinite(t)) return null;
  const first=snrBars[0].time, last=snrBars[n-1].time, step=snrStep();
  if(t>=last) return n-1+(t-last)/step;
  if(t<=first) return (t-first)/step;
  let lo=0, hi=n-1;
  while(hi-lo>1){ const mid=(lo+hi)>>1; if(snrBars[mid].time<=t) lo=mid; else hi=mid; }
  return lo+(t-snrBars[lo].time)/Math.max(1,snrBars[hi].time-snrBars[lo].time);
}
function logicalToTime(l){
  const n=snrBars.length; if(!n||!Number.isFinite(l)) return null;
  if(l>=n-1) return snrBars[n-1].time+(l-(n-1))*snrStep();
  if(l<=0) return snrBars[0].time+l*snrStep();
  const i=Math.floor(l);
  return snrBars[i].time+(l-i)*(snrBars[i+1].time-snrBars[i].time);
}
function timeToX(t){
  const l=timeToLogical(t); if(l==null) return null;
  const ts=snrChart.timeScale(), i=Math.floor(l), a=ts.logicalToCoordinate(i), b=ts.logicalToCoordinate(i+1);
  const x=a==null||b==null?null:a+(l-i)*(b-a);
  return Number.isFinite(x)?x:null;
}
function xToTime(x){
  const l=snrChart?snrChart.timeScale().coordinateToLogical(x):null;
  const t=l==null?null:logicalToTime(l);
  return t==null?null:Math.round(t);
}
function zoneTimes(z){
  const from=z.active_from?Date.parse(z.active_from)/1000:null, until=z.active_until?Date.parse(z.active_until)/1000:null;
  return [Number.isFinite(from)?from:null,Number.isFinite(until)?until:null];
}

function rectOf(low,high,from,until){
  const top=snrSeries.priceToCoordinate(Number(high)), bottom=snrSeries.priceToCoordinate(Number(low));
  if(top==null||bottom==null) return null;
  const x1=from==null?-Infinity:timeToX(from), x2=until==null?Infinity:timeToX(until);
  if(x1==null||x2==null) return null;
  return {x1:Math.min(x1,x2),x2:Math.max(x1,x2),y1:Math.min(top,bottom),y2:Math.max(top,bottom)};
}
function zoneRect(z){ const [from,until]=zoneTimes(z); return rectOf(z.low,z.high,from,until); }
const ZONE_EDGE=10;
function borderDistance(r,x,y){
  if(x<r.x1-ZONE_EDGE||x>r.x2+ZONE_EDGE||y<r.y1-ZONE_EDGE||y>r.y2+ZONE_EDGE) return Infinity;
  const d=Math.min(Math.abs(x-r.x1),Math.abs(x-r.x2),Math.abs(y-r.y1),Math.abs(y-r.y2));
  return d<=ZONE_EDGE?d:Infinity;
}
function zoneAt(x,y){
  return activeChartZones()
    .map(z=>({z,r:zoneRect(z)}))
    .map(hit=>({...hit,d:hit.r?borderDistance(hit.r,x,y):Infinity}))
    .filter(hit=>hit.d<Infinity)
    .sort((a,b)=>a.d-b.d)[0]||null;
}
function selectedZone(){
  if(snrSelected==null||!snrState) return null;
  return (snrState.snr_zones||[]).find(z=>Number(z.id)===Number(snrSelected))||null;
}
function activeChartLines(){
  return (snrState&&snrState.snr_lines||[]).filter(z=>z.status!=='stopped');
}
function selectedLine(){
  if(snrLineSelected==null||!snrState) return null;
  return (snrState.snr_lines||[]).find(z=>Number(z.id)===Number(snrLineSelected))||null;
}
function lineAtY(y){
  return activeChartLines()
    .map(z=>({z,y:snrSeries.priceToCoordinate(Number(z.low))}))
    .filter(hit=>hit.y!=null&&Math.abs(hit.y-y)<=12)
    .sort((a,b)=>Math.abs(a.y-y)-Math.abs(b.y-y))[0]||null;
}
function lineSide(z){
  return z.bull?'<span class="side L">LONG ▲</span>':'<span class="side S">SHORT ▼</span>';
}
function snrLineCard(z){
  const e=z.latest_event;
  return `<div class="card${z.touched_at?' hot':''}">
    <div class="row"><div>${lineSide(z)} <b style="margin-left:6px">${Number(z.low).toFixed(2)}</b></div><span class="why">line #${z.id}</span></div>
    <div class="snr-stage">${z.touched_at?`Touched${e?` at ${Number(e.price).toFixed(2)}`:''} · alert fired · drag it to re-arm`:'Armed · alerts once when price reaches this level'}</div>
    <div class="snr-tools"><button class="b-danger" onclick="dropSnrLine(${z.id})">Delete line</button></div></div>`;
}
async function dropSnrLine(id){
  if(snrSaving) return;
  snrSaving=true;
  try{
    await snrPost({action:'snr_line_drop',id});
    if(Number(id)===Number(snrLineSelected)) clearSnrZoneSelection();
    await refresh();
    setZoneMessage('Line deleted.','ok');
  }catch(error){ setZoneMessage(error.message,'error'); }
  finally{ snrSaving=false; renderSnrZoneSelection(); requestAnimationFrame(drawSnrChart); }
}
function renderSnrZoneSelection(){
  const box=$('zselected'), z=selectedZone(), line=selectedLine();
  if(!box) return;
  box.hidden=!z&&!line;
  if(FLOAT&&(z||line)&&snrSeries){
    const y=snrSeries.priceToCoordinate(line?Number(line.low):(Number(z.low)+Number(z.high))/2);
    const wrap=$('snrchartwrap'), up=y!=null&&y>wrap.clientHeight/2;
    box.style.top=up?(wrap.getBoundingClientRect().top+6)+'px':'';
    box.style.bottom=up?'auto':'';
  }
  if(line){
    box.innerHTML=`<div class="row"><div>${lineSide(line)} <b style="margin-left:6px">Line ${Number(line.low).toFixed(2)}</b></div><span class="why">${line.touched_at?'touched':'armed'}</span></div>
    <div class="snr-note">Drag the line to move it; letting go re-arms it, so its next touch alerts.</div>
    <div class="snr-tools"><button class="b-danger" onclick="dropSnrLine(${line.id})">Delete line</button><button class="b-mute" onclick="clearSnrZoneSelection()">Done</button></div>`;
    return;
  }
  if(!z) return;
  const side=z.bull?'<span class="side L">LONG</span>':'<span class="side S">SHORT</span>';
  const until=z.active_until?(z.status==='expired'?'ended':'until '+mytShort(z.active_until)):`#${z.id}`;
  box.innerHTML=`<div class="row"><div>${side} <b style="margin-left:6px">${Number(z.low).toFixed(2)} – ${Number(z.high).toFixed(2)}</b></div><span class="why">${until}</span></div>
    <div class="snr-note">${zoneMovable(z)?'Drag the middle to move it, drag any edge to resize. Letting go re-arms it, so its next touch alerts until its right edge.'

      :`From ${z.source||'TradingView'}: move or resize it there. Delete removes it here for good - a reload will not bring it back.`}</div>
    <div class="snr-tools"><button class="b-danger" onclick="dropSnrZone(${z.id})">Delete zone</button><button class="b-mute" onclick="clearSnrZoneSelection()">Done</button></div>`;
}
function clearSnrZoneSelection(){
  snrSelected=null; snrLineSelected=null; snrPreview=null; snrDrag=null;
  if(snrTool==='edit') setSnrChartTool('move');
  renderSnrZoneSelection(); requestAnimationFrame(drawSnrChart);
}
async function dropSnrZone(id){
  if(snrSaving) return;
  snrSaving=true;
  try{
    await snrPost({action:'snr_drop',id});
    if(Number(id)===Number(snrSelected)) clearSnrZoneSelection();
    await refresh();
    setZoneMessage('Zone deleted.','ok');
  }catch(error){ setZoneMessage(error.message,'error'); }
  finally{ snrSaving=false; requestAnimationFrame(drawSnrChart); }
}
function zoneDown(event){
  if(snrTool==='move'||snrSaving||!snrSeries||event.button>0||!event.isPrimary) return;
  const y=chartY(event), price=priceAtY(y);
  if(price==null) return;
  event.preventDefault();
  if(snrTool==='draw'||snrTool==='line'){
    if(event.pointerType==='mouse') moveCross(chartX(event),y);
    try{ $('snroverlay').setPointerCapture(event.pointerId); }catch(_error){}
    snrDrag={mode:'cross',pointerId:event.pointerId,fx:event.clientX,fy:event.clientY,
             cx:snrCross.x,cy:snrCross.y,moved:false};
    return;
  }
  const line=selectedLine(), z=selectedZone(), x=chartX(event);
  const lineY=line?snrSeries.priceToCoordinate(Number(line.low)):null;
  const r=z?zoneRect(z):null;
  if(line&&lineY!=null&&Math.abs(lineY-y)<=16){
    snrDrag={mode:'lmove',id:line.id,startY:y,startPrice:price,pointerId:event.pointerId,
             level:Number(line.low),moved:false};
    snrPreview={line:snrDrag.level};
  }else if(r&&!zoneMovable(z)&&x>=r.x1-12&&x<=r.x2+12&&y>=r.y1-10&&y<=r.y2+10){
    return;
  }else if(r&&x>=r.x1-12&&x<=r.x2+12&&y>=r.y1-10&&y<=r.y2+10){
    const [from,until]=zoneTimes(z), timed=from!=null&&until!=null, tall=r.y2-r.y1>=24;
    const mode=timed&&Math.abs(x-r.x1)<=12?'left':timed&&Math.abs(x-r.x2)<=12?'right'
      :tall&&y-r.y1<=11?'top':tall&&r.y2-y<=11?'bottom':'move';
    snrDrag={mode,id:z.id,startX:x,startY:y,startPrice:price,pointerId:event.pointerId,
             startLogical:snrChart.timeScale().coordinateToLogical(x),
             low:Number(z.low),high:Number(z.high),from,until,moved:false};
    snrPreview={low:snrDrag.low,high:snrDrag.high,from,until};
  }else{
    clearSnrZoneSelection();
    return;
  }
  try{ $('snroverlay').setPointerCapture(event.pointerId); }catch(_error){}
  requestAnimationFrame(drawSnrChart);
}
function zoneMove(event){
  if(!snrDrag&&snrCross&&event.pointerType==='mouse'){ moveCross(chartX(event),chartY(event)); return; }
  if(!snrDrag||snrSaving||event.pointerId!==snrDrag.pointerId) return;
  if(snrDrag.mode==='cross'){
    const dx=event.clientX-snrDrag.fx, dy=event.clientY-snrDrag.fy;
    if(Math.hypot(dx,dy)>6) snrDrag.moved=true;
    if(event.pointerType==='mouse') moveCross(chartX(event),chartY(event));
    else if(snrDrag.moved) moveCross(snrDrag.cx+dx,snrDrag.cy+dy);
    return;
  }
  const y=chartY(event), x=chartX(event), price=priceAtY(y);
  if(price==null) return;
  if(Math.hypot(x-(snrDrag.startX??x),y-snrDrag.startY)>3) snrDrag.moved=true;
  const delta=price-snrDrag.startPrice;
  if(snrDrag.mode==='lmove'){
    snrPreview={line:snrDrag.level+delta};
    requestAnimationFrame(drawSnrChart);
    return;
  }
  let {low,high,from,until}=snrDrag;
  const step=snrStep(), at=xToTime(x);
  if(snrDrag.mode==='move'){
    low+=delta; high+=delta;
    const now=snrChart.timeScale().coordinateToLogical(x);
    if(from!=null&&until!=null&&now!=null&&snrDrag.startLogical!=null){
      const shift=now-snrDrag.startLogical;
      from=logicalToTime(timeToLogical(from)+shift); until=logicalToTime(timeToLogical(until)+shift);
    }
  }
  else if(snrDrag.mode==='top'){ high=Math.max(snrDrag.low+0.05,snrDrag.high+delta); }
  else if(snrDrag.mode==='bottom'){ low=Math.min(snrDrag.high-0.05,snrDrag.low+delta); }
  else if(snrDrag.mode==='left'&&at!=null){ from=Math.min(at,until-step); }
  else if(snrDrag.mode==='right'&&at!=null){ until=Math.max(at,from+step); }
  snrPreview={low,high,from,until};
  requestAnimationFrame(drawSnrChart);
}
async function zoneUp(event){
  if(!snrDrag||event.pointerId!==snrDrag.pointerId) return;
  zoneMove(event);
  const drag=snrDrag;
  const preview=snrPreview;
  snrDrag=null;
  if(drag.mode!=='cross') snrPreview=null;
  try{ if($('snroverlay').hasPointerCapture(event.pointerId)) $('snroverlay').releasePointerCapture(event.pointerId); }catch(_error){}
  if(drag.mode==='cross'){
    if(!drag.moved) await placeCrossPoint();
    requestAnimationFrame(drawSnrChart); return;
  }
  if(drag.mode==='lmove'){
    if(!drag.moved||!preview||!Number.isFinite(preview.line)){ requestAnimationFrame(drawSnrChart); return; }
    const level=preview.line;
    snrSaving=true;
    try{
      await snrPost({action:'snr_line_move',id:drag.id,price:level});
      await refresh();
      setZoneMessage('Line moved and re-armed.','ok');
    }catch(error){ setZoneMessage(error.message,'error'); }
    finally{ snrSaving=false; requestAnimationFrame(drawSnrChart); }
    return;
  }
  if(!drag.moved||!preview){ requestAnimationFrame(drawSnrChart); return; }
  const low=Math.min(preview.low,preview.high), high=Math.max(preview.low,preview.high);
  const span=preview.from!=null&&preview.until!=null
    ?{active_from:isoAt(Math.round(preview.from)),active_until:isoAt(Math.round(preview.until))}:{};
  snrSaving=true;
  try{
    await snrPost({action:'snr_redraw',id:drag.id,low,high,...span});
    await refresh();
    setZoneMessage('Zone moved and re-armed.','ok');
  }catch(error){ setZoneMessage(error.message,'error'); }
  finally{ snrSaving=false; requestAnimationFrame(drawSnrChart); }
}
function zoneCancel(event){
  if(!snrDrag||(event&&event.pointerId!==undefined&&event.pointerId!==snrDrag.pointerId)) return;
  const cross=snrDrag.mode==='cross';
  snrDrag=null; if(!cross) snrPreview=null;
  requestAnimationFrame(drawSnrChart);
}
function bindZoneCanvas(){
  const canvas=$('snroverlay');
  canvas.addEventListener('pointerdown',zoneDown);
  canvas.addEventListener('pointermove',zoneMove);
  canvas.addEventListener('pointerup',zoneUp);
  canvas.addEventListener('pointercancel',zoneCancel);
  canvas.addEventListener('lostpointercapture',zoneCancel);
}
function lockSnrPriceScale(){
  if(snrChart) snrChart.priceScale('right').applyOptions({autoScale:false});
}
function fitSnrChart(){
  if(!snrChart||!snrBars.length) return;
  snrChart.priceScale('right').applyOptions({autoScale:true});
  const last=snrBars.length-1, shown=Math.min(90,snrBars.length);
  snrChart.timeScale().setVisibleLogicalRange({from:last-shown+1,to:last+Math.max(4,Math.round(shown*.2))});
  requestAnimationFrame(drawSnrChart);
  lockSnrPriceScaleWhenReady();
}

function lockSnrPriceScaleWhenReady(attempt=0){
  if(!snrChart||!snrSeries) return;
  const last=snrBars[snrBars.length-1];
  const y=last?snrSeries.priceToCoordinate(last.close):null;
  if(attempt>=3&&Number.isFinite(y)&&y>1){ lockSnrPriceScale(); drawSnrChart(); return; }
  if(document.hidden){
    document.addEventListener('visibilitychange',
      ()=>lockSnrPriceScaleWhenReady(attempt),{once:true});
    return;
  }
  if(attempt<120) requestAnimationFrame(()=>lockSnrPriceScaleWhenReady(attempt+1));
}
async function loadSnrCandles(forceFit=false){
  const requestedTf=snrTf, seq=++snrLoadSeq;
  try{
    if(!ensureSnrChart()) return;
    const before=snrChart.timeScale().getVisibleLogicalRange();
    const response=await fetch(`api/snr/candles?tf=${encodeURIComponent(requestedTf)}`,{cache:'no-store'});
    const data=await response.json();
    if(!response.ok||data.error) throw new Error(data.error||'Chart candles are unavailable');
    if(seq!==snrLoadSeq||requestedTf!==snrTf) return;
    snrBars=(data.bars||[]).map(b=>({time:Number(b.time),open:Number(b.open),high:Number(b.high),low:Number(b.low),close:Number(b.close)}))
      .filter(b=>[b.time,b.open,b.high,b.low,b.close].every(Number.isFinite));
    snrSeries.setData(snrBars); snrLastLoad=Date.now();
    if(data.price!=null&&Number.isFinite(Number(data.price))) setPrice(Number(data.price).toFixed(2));
    if(Number.isFinite(Number(data.live_age)))
      snrLiveReceived=Date.now()-Number(data.live_age)*1000;
    const providerAge=data.provider_age==null?NaN:Number(data.provider_age);
    $('snrchartsource').textContent=(data.live_source||data.feed||'XAU/USD')
      +(Number.isFinite(providerAge)?` · source ${providerAge}s old`:``);
    renderSnrOhlc(snrBars.length?snrBars[snrBars.length-1]:null);
    $('snrchartempty').hidden=snrBars.length>0;
    if(!snrBars.length){
      $('snrchartempty').textContent=mode==='disconnected'?(FLOAT?'Select CONNECT above to set up Twelve Data.':'Connect Twelve Data to load the gold chart.'):`Waiting for ${snrTf} candle history from the server.`;
      setZoneMessage(mode==='disconnected'?'':`Waiting for ${snrTf} candle history.`);
    }else if(forceFit||!before){ fitSnrChart(); }
    else{ snrChart.timeScale().setVisibleLogicalRange(before); requestAnimationFrame(drawSnrChart); }
  }catch(error){
    if(seq!==snrLoadSeq) return;
    $('snrchartempty').hidden=false;
    $('snrchartempty').textContent='The local chart could not refresh. Check the selected data source.';
    setZoneMessage(error.message||'Chart refresh failed.','error');
  }
}
function zoneMovable(z){ return true; }
function activeChartZones(){
  return (snrState&&snrState.snr_zones||[]).filter(z=>z.status!=='stopped'
    &&(z.status!=='expired'||zoneMovable(z)));
}
function setZoneMessage(text,tone=''){
  const el=$('zmsg'); el.textContent=text; el.className='zone-msg'+(tone?' '+tone:'');
  if(FLOAT){
    clearTimeout(zoneMsgTimer);
    zoneMsgTimer=setTimeout(()=>{ if(el.textContent===text) el.textContent=''; },5000);
  }
}
function drawSnrChart(){
  const canvas=$('snroverlay'); if(!canvas||!snrSeries) return;
  const rect=canvas.getBoundingClientRect(), dpr=Math.min(devicePixelRatio||1,2);
  if(rect.width<20||rect.height<20) return;
  const width=Math.round(rect.width*dpr), height=Math.round(rect.height*dpr);
  if(canvas.width!==width||canvas.height!==height){ canvas.width=width; canvas.height=height; }
  const c=canvas.getContext('2d'); c.setTransform(dpr,0,0,dpr,0,0); c.clearRect(0,0,rect.width,rect.height);
  const pane=snrPane(), scaleWidth=rect.width-pane.w;
  const box=(low,high,from,until,fill,stroke,{dashed=false,selected=false,alpha=1}={})=>{
    const r=rectOf(low,high,from,until); if(!r) return;
    const x1=Math.max(0,r.x1), x2=Math.min(pane.w,r.x2); if(x2<=x1) return;
    const y=r.y1, h=Math.max(2,r.y2-r.y1);
    c.fillStyle=SNR_RECT_FILL; c.fillStyle=fill; c.globalAlpha=alpha; c.fillRect(x1,y,x2-x1,h); c.globalAlpha=1;
    c.strokeStyle=stroke; c.lineWidth=1; c.setLineDash(dashed?[5,4]:[]); c.beginPath();
    c.moveTo(x1,y+.5); c.lineTo(x2,y+.5); c.moveTo(x1,y+h-.5); c.lineTo(x2,y+h-.5);
    if(r.x1>=0){ c.moveTo(Math.round(r.x1)+.5,y); c.lineTo(Math.round(r.x1)+.5,y+h); }
    if(r.x2<=pane.w){ c.moveTo(Math.round(r.x2)-.5,y); c.lineTo(Math.round(r.x2)-.5,y+h); }
    c.stroke(); c.setLineDash([]);
    if(!selected) return;
    const xm=(x1+x2)/2, ym=y+h/2;
    [[r.x1,y],[r.x2,y],[r.x1,y+h],[r.x2,y+h],[xm,y],[xm,y+h],[r.x1,ym],[r.x2,ym]]
      .filter(([hx])=>hx>=0&&hx<=pane.w).forEach(([hx,hy])=>{
        c.beginPath(); c.arc(hx,hy,4.5,0,2*Math.PI); c.fillStyle='#ffffff'; c.fill();
        c.strokeStyle='#2962ff'; c.lineWidth=1.5; c.stroke();
      });
  };
  const selectedId=Number(snrSelected);
  const paint=z=>{
    const [from,until]=zoneTimes(z), expired=z.status==='expired', sel=Number(z.id)===selectedId;
    box(z.low,z.high,from,until,z.fill||SNR_RECT_FILL,
      sel?'#161616':expired?'rgba(22,22,22,.35)':'rgba(22,22,22,.55)',
      {dashed:expired,selected:sel&&zoneMovable(z),alpha:expired?.4:1});
  };
  const zones=activeChartZones();
  zones.filter(z=>Number(z.id)!==selectedId).forEach(paint);
  zones.filter(z=>Number(z.id)===selectedId).forEach(paint);
  if(snrPreview&&snrPreview.line==null){
    const low=Math.min(snrPreview.low,snrPreview.high), high=Math.max(snrPreview.low,snrPreview.high);
    box(low,high,snrPreview.from??null,snrPreview.until??null,'rgba(41,98,255,.16)','#2962ff',{dashed:true});
  }
  const hline=(level,color,width,selected)=>{
    const y=snrSeries.priceToCoordinate(Number(level));
    if(y==null) return;
    const yy=Math.round(y)+.5;
    c.strokeStyle=color; c.lineWidth=width; c.setLineDash([7,5]);
    c.beginPath(); c.moveTo(0,yy); c.lineTo(pane.w,yy); c.stroke(); c.setLineDash([]);
    if(selected){
      c.beginPath(); c.arc(pane.w/2,yy,4.5,0,2*Math.PI); c.fillStyle='#ffffff'; c.fill();
      c.strokeStyle=color; c.lineWidth=1.5; c.stroke();
    }
    const label=Number(level).toFixed(2);
    c.font='700 11px -apple-system,system-ui,Roboto,sans-serif';
    const w=Math.max(scaleWidth,c.measureText(label).width+8);
    c.fillStyle=color; c.fillRect(rect.width-w,yy-8,w,16);
    c.fillStyle='#ffffff'; c.fillText(label,rect.width-w+4,yy+4);
  };
  const selectedLineId=Number(snrLineSelected);
  activeChartLines().forEach(z=>hline(z.low,z.touched_at?'rgba(156,39,176,.45)':SNR_LINE_PURPLE,
    Number(z.id)===selectedLineId?2:1,Number(z.id)===selectedLineId));
  if(snrPreview&&Number.isFinite(snrPreview.line)) hline(snrPreview.line,SNR_LINE_PURPLE,2,true);
  if(snrCross){
    const pane=snrPane(), {x,y}=snrCross, price=priceAtY(y);
    c.strokeStyle='#161616'; c.lineWidth=1; c.setLineDash([4,3]); c.beginPath();
    c.moveTo(0,Math.round(y)+.5); c.lineTo(pane.w,Math.round(y)+.5);
    c.moveTo(Math.round(x)+.5,0); c.lineTo(Math.round(x)+.5,pane.h); c.stroke(); c.setLineDash([]);
    c.beginPath(); c.arc(x,y,5,0,2*Math.PI); c.stroke();
    if(price!=null){
      const label=price.toFixed(2); c.font='700 11px -apple-system,system-ui,Roboto,sans-serif';
      const w=Math.max(rect.width-pane.w,c.measureText(label).width+8);
      c.fillStyle='#1d4ed8'; c.fillRect(rect.width-w,y-8,w,16);
      c.fillStyle='#ffffff'; c.fillText(label,rect.width-w+4,y+4);
    }
  }
}

const $=id=>document.getElementById(id);
const SNR_TF_SECONDS={'1m':60,'5m':300,'15m':900,'30m':1800,'45m':2700,'1h':3600,'4h':14400};
const SNR_DISPLAY_TFS=Object.keys(SNR_TF_SECONDS), SNR_TF_KEY='goldRadar:snrChartTf';
const SNR_RECT_FILL='rgba(156,39,176,0.2)', SNR_LINE_PURPLE='#9c27b0';
const FLOAT=new URLSearchParams(location.search).has('float');
let activeMode='macd',snrState=null,snrBars=[],snrTf=FLOAT?'1m':'1h';
let snrChart=null,snrSeries=null,snrResize=null,snrHovering=false,snrLastLoad=0,snrLoadSeq=0,snrLiveReceived=0;
let snrTool='move',snrSelected=null,snrPreview=null,snrDrag=null,snrSaving=false,snrLineSelected=null,zoneMsgTimer=null;
let snrCross=null,snrFirst=null,tfWheelAt=0,snrTapStart=null,snrRangeAt=0,snrMultiAt=0,snrWheelPoint=null,snrHold=null,snrHoldLine=null,snrHoldAt=0;
let macdChart=null,macdSeries=null,macdTf='15m',macdSeq=0,refreshSeq=0,mode='disconnected';
let lastLoadedKey='',busy=false;
let feedSetupInitialized=false;
function readLocal(key,fallback){try{return localStorage.getItem(key)||fallback}catch(_){return fallback}}
function writeLocal(key,value){try{localStorage.setItem(key,value)}catch(_){}}
function radarNow(){return Number(snrState&&snrState.meta&&snrState.meta.now)||Date.now()/1000}
function myt(iso){const d=new Date(iso);return Number.isFinite(+d)?d.toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'}):''}
function fmt(value){return value==null||!Number.isFinite(Number(value))?'—':Number(value).toFixed(2)}
function esc(value){return String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
function setPrice(price){$('price').textContent=price;$('floatprice').textContent=price}
function uiMessage(message,tone=''){setZoneMessage(message,tone);$('snrsyncstate').textContent=message}
async function jsonRequest(url,payload){
 const opts={cache:'no-store'};
 if(payload!==undefined)Object.assign(opts,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
 const res=await fetch(url,opts);const data=await res.json().catch(()=>({}));
 if(!res.ok||data.ok===false||data.error)throw new Error(data.error||'Request failed');
 return data;
}
async function snrPost(payload){return jsonRequest('/api/act',payload)}
async function action(payload,fit=false){try{const data=await snrPost(payload);await refresh(fit);return data}catch(error){uiMessage(error.message,'error');return null}}
async function ackAllSnr(){await action({action:'snr_ack_all'})}
async function snrAction(actionName,id){await action({action:actionName,id})}
async function toggleSnrAuto(){if(snrState)await action({action:'snr_auto',on:!snrState.snr_auto_on})}
async function toggleSnrPop(){if(snrState)await action({action:'snr_pop',on:snrState.snr_pop_on===false})}
async function setSnrAutoTf(tf){await action({action:'snr_auto_tf',tf})}
async function replayStep(){if(busy)return;busy=true;$('replayStep').disabled=true;try{await action({action:'replay_step'})}finally{busy=false;renderReplay()}}
async function replayReset(){if(!confirm('Reset fictional prices and all replay zones and alerts?'))return;await action({action:'replay_reset'},true)}
function setFeedSetup(open){
 $('feedSetup').hidden=!open;$('setupButton').setAttribute('aria-expanded',String(open));
 $('connectionPrompt').hidden=mode!=='disconnected'||open;
}
function toggleFeedSetup(){setFeedSetup($('feedSetup').hidden)}
function setFeedError(message=''){const el=$('feedError');el.textContent=message;el.hidden=!message}
function setFeedStatus(feed){
 mode=feed.mode||'disconnected';if(!busy)$('feedMessage').textContent=feed.message||mode;
 $('replayControls').hidden=mode!=='replay';$('floatStep').hidden=mode!=='replay';
 $('algorithmPanel').hidden=mode!=='replay';$('disconnectButton').hidden=mode==='disconnected';
 $('demoButton').hidden=mode==='replay';$('demoHelp').hidden=mode==='replay';
 $('floatOpen').textContent=mode==='disconnected'?'CONNECT':'OPEN';
 const canDraw=mode==='replay'||feed.status==='connected';
 for(const id of ['zdraw','zline']){const button=$(id);button.disabled=!canDraw;button.title=canDraw?'':'Connect Twelve Data and wait for a fresh quote.'}
 if(!feedSetupInitialized){feedSetupInitialized=true;setFeedSetup(mode==='disconnected')}
 else $('connectionPrompt').hidden=mode!=='disconnected'||!$('feedSetup').hidden;
}
async function configureLive(event){
 event.preventDefault();if(busy)return;const field=$('feedKey'),key=field.value.trim();if(!key)return;
 const submit=$('feedForm').querySelector('button');submit.disabled=true;field.value='';busy=true;
 setFeedError();
 $('feedMessage').textContent='Checking your feed…';
 try{const result=await jsonRequest('/api/feed',{mode:'live',api_key:key});busy=false;setFeedStatus(result);await refresh(true);setFeedSetup(false)}
 catch(error){setFeedError(error.message)}
 finally{busy=false;submit.disabled=false}
}
async function configureReplay(){
 if(busy)return;busy=true;setFeedError();
 try{const result=await jsonRequest('/api/feed',{mode:'replay'});busy=false;setFeedStatus(result);await refresh(true);setFeedSetup(false)}
 catch(error){setFeedError(error.message)}finally{busy=false}
}
async function disconnectFeed(){
 if(busy)return;busy=true;setFeedError();
 try{const result=await jsonRequest('/api/feed',{mode:'disconnected'});busy=false;setFeedStatus(result);setPrice('—');await refresh(true);setFeedSetup(true)}
 catch(error){setFeedError(error.message)}finally{busy=false}
}
function toggleTvSetup(){$('tvSetup').hidden=!$('tvSetup').hidden}
function renderTv(status){
 const url=status.chart_url, link=$('tvOpen');link.hidden=!url;$('tvReload').hidden=!url;
 if(url){link.href=url;$('tvLink').value=url}else{link.removeAttribute('href');$('tvLink').value=''}
}
async function configureTv(event){
 event.preventDefault();try{const result=await jsonRequest('/api/tv',{action:'configure',chart_url:$('tvLink').value.trim()});renderTv(result);uiMessage('TradingView chart link saved. Load your drawing file when ready.','ok')}
 catch(error){uiMessage(error.message,'error')}
}
async function disconnectTv(){
 try{renderTv(await jsonRequest('/api/tv',{action:'configure',chart_url:''}));uiMessage('TradingView chart link disconnected. Existing chart alerts remain.')}
 catch(error){uiMessage(error.message,'error')}
}
async function reloadTvFile(event){
 const field=event.target,file=field.files?.[0];field.value='';if(!file)return;
 try{
  if(file.size>32768)throw new Error('Choose a JSON drawing file smaller than 32 KB.');
  const data=JSON.parse(await file.text());
  const result=await jsonRequest('/api/tv',{...data,action:'reload'});
  renderTv(result);await refresh();uiMessage(`Loaded ${result.imported} changed levels · ${result.unchanged} unchanged · ${result.removed} removed.`,'ok');
 }catch(error){uiMessage(error.message,'error')}
}
function renderReplay(){
 const r=snrState&&snrState.replay||{};
 $('replayControls').hidden=mode!=='replay';$('replayStep').disabled=busy||r.complete===true||r.remaining===0;
 $('floatStep').hidden=mode!=='replay';$('floatStep').disabled=$('replayStep').disabled;
 $('replayStatus').textContent=r.remaining==null?'Fictional prices':r.remaining+' of '+r.total+' prices remaining'+(r.next_price==null?'':' · next '+fmt(r.next_price));
}
function showMode(name){
 activeMode=name==='macd'?'macd':'snr';$('macdPanel').hidden=activeMode!=='macd';$('snrPanel').hidden=activeMode!=='snr';
 $('tabmacd').classList.toggle('active',activeMode==='macd');$('tabsnr').classList.toggle('active',activeMode==='snr');
 history.replaceState(null,'',activeMode==='snr'?'#snr':'#macd');
 if(activeMode==='snr')loadSnrCandles(true);else loadMacdChart(true);
}
function setSnrFeedState(label,tone){const e=$('snrlivestate');e.textContent=label;e.className='snr-feed-state '+tone}
function renderSnr(s){
 const zones=s.snr_zones||[],lines=s.snr_lines||[];
 const visible=zones.filter(z=>z.status!=='expired'),active=visible.filter(z=>z.status!=='stopped'),touched=active.filter(z=>z.touched_at),armed=active.filter(z=>!z.touched_at),paused=visible.filter(z=>z.status==='stopped');
 const list=(id,records,card,empty)=>{$(id).innerHTML=records.length?records.map(card).join(''):'<div class="empty">'+empty+'</div>'};
 [['nsnrf',touched],['nsnra',armed],['nsnrl',lines]].forEach(([id,a])=>$(id).textContent=a.length);
 list('snrforming',touched,snrCard,'no zones have touched yet'); list('snrarmed',armed,snrCard,'draw a band to start'); list('snrstopped',paused,snrCard,'none paused');
 list('snrlines',lines,snrLineCard,'select Draw line on the chart to set an alert');
 const expired=zones.filter(z=>z.status==='expired');$('snrexpired').innerHTML=expired.length?'<details class="fold"><summary>'+expired.length+' expired zone(s)</summary>'+expired.map(snrCard).join('')+'</details>':'';
 const activeTF=s.snr_auto_tf||'5m';$('snrautotfs').innerHTML=['1m','3m','5m'].map(tf=>'<button type="button" class="chip'+(tf===activeTF?' on':'')+'" onclick="setSnrAutoTf(\''+tf+'\')">'+tf+'</button>').join('');
 $('snrautostate').textContent=s.snr_auto_on?activeTF+' reminder on':'Waiting for a zone touch';
 $('snrautobtn').textContent=s.snr_auto_on?'Stop auto reminder':'Start auto reminder';
 const unread=Number(s.snr_hit_seq||0)>Number(s.snr_acked_seq||0);
 $('fack').textContent=unread?'ACK ●':'ACK';$('fack').classList.toggle('on',unread);
 $('fauto').textContent=s.snr_auto_on?'AUTO ON':'AUTO OFF';$('fauto').classList.toggle('on',!!s.snr_auto_on);
 $('fpop').textContent=s.snr_pop_on!==false?'POP ON':'POP OFF';$('fpop').classList.toggle('on',s.snr_pop_on!==false);
 document.body.classList.toggle('hit',unread);
 $('localAlert').hidden=!unread||s.snr_pop_on===false;$('localAlert').textContent=unread?'Radar alert: a price zone or line has triggered. See Recent alerts.':'';
 const records=(s.alert_history||s.snr_alerts||[]).slice(-15).reverse();$('hist').replaceChildren();
 if(!records.length)$('hist').textContent='—';
 records.forEach(e=>{const div=document.createElement('div');div.textContent=typeof e==='string'?e:((e.kind==='touch'?(e.line?'Line touched':'Zone touched'):e.kind==='reminder'?'Candle reminder '+(e.tf||''):'Alert')+' · '+fmt(e.price)+' · '+(e.at?myt(e.at):''));$('hist').append(div)});
 renderSnrZoneSelection();requestAnimationFrame(drawSnrChart);
}
function snrCard(z){
 const id=Number(z.id),side=z.bull?'<span class="side L">LONG</span>':'<span class="side S">SHORT</span>';
 const state=z.status==='expired'?'Expired':z.status==='stopped'?'Paused':z.touched_at?'Touched · alert fired':'Armed · waiting for price to enter';
 const e=z.latest_event||(z.events||[]).slice(-1)[0];
 return '<div class="card'+(z.touched_at?' hot':'')+'"><div class="row"><div>'+side+' <b>'+fmt(z.low)+' – '+fmt(z.high)+'</b></div><span class="why">#'+id+'</span></div><div class="snr-stage">'+state+'</div>'+(e?'<div class="snr-note">Touched at '+fmt(e.price)+'</div>':'')+
 '<div class="snr-tools">'+(z.status==='expired'?'':z.status==='stopped'?'<button class="b-keep" onclick="snrAction(\'snr_resume\','+id+')">Resume</button>':'<button class="b-mute" onclick="snrAction(\'snr_stop\','+id+')">Pause</button>')+'<button class="b-danger" onclick="dropSnrZone('+id+')">Delete</button></div><div class="snr-note">Move or resize the rectangle on the chart to re-arm it.</div></div>';
}
async function loadMacdChart(fit=false){
 if(activeMode!=='macd')return;
 const seq=++macdSeq, tf=macdTf;
 try{
  if(!macdChart){const L=window.LightweightCharts;macdChart=L.createChart($('macdChart'),{autoSize:true,layout:{background:{type:'solid',color:'#b9b9b9'},textColor:'#161616'},timeScale:{timeVisible:true,rightOffset:3}});macdSeries=macdChart.addSeries(L.CandlestickSeries,{upColor:'#f5f5f5',downColor:'#161616',borderUpColor:'#161616',borderDownColor:'#161616',wickUpColor:'#161616',wickDownColor:'#161616'})}
  const res=await jsonRequest('/api/snr/candles?tf='+encodeURIComponent(tf));
  if(seq!==macdSeq||tf!==macdTf)return;
  macdSeries.setData(res.bars||[]);if(fit)macdChart.timeScale().fitContent();
 }catch(error){$('board').textContent=error.message}
}
function setMacdTf(tf){macdTf=tf;$('chartTf').textContent=tf;$('chartchips').querySelectorAll('button').forEach(b=>b.classList.toggle('on',b.textContent===tf));loadMacdChart(true)}
async function algorithmDemo(){
 const result=await action({action:'algorithm_demo'});if(!result)return;
 $('algorithmStatus').textContent='Fictional detector run completed.';
 const box=$('algorithmEvents');box.replaceChildren();
 for(const c of result.cases||[]){const title=document.createElement('b');title.textContent='Swing '+c.side+' · fictional sequence';box.append(title);for(const e of c.events||[]){const row=document.createElement('div');row.textContent=e.kind+' at '+fmt(e.price)+' · bar '+e.bar;box.append(row)}}
}
async function refresh(fit=false){
 const seq=++refreshSeq;
 try{
  const s=await jsonRequest('/api/state');if(seq!==refreshSeq)return;
  snrState=s;mode=s.mode||s.meta?.mode||mode;
  if(s.feed_setup)setFeedStatus(s.feed_setup);
  const price=s.meta?.snr_chart_price??s.meta?.live_price;setPrice(fmt(price));
  const age=s.meta?.snr_chart_age,feed=s.meta?.snr_chart_feed||'Local replay';
  const maxAge=s.feed_setup?.quoteMaxAgeSeconds??180;
  const streaming=s.feed_setup?.stream==='streaming'&&age!=null&&age<=maxAge;
  $('pulse').classList.toggle('stale',mode==='disconnected');$('sub').textContent=mode==='disconnected'?'XAU/USD · awaiting market data':feed+' · '+(s.snr_zones||[]).length+' zones'+(mode==='replay'?' · fictional data':streaming?' · live stream':' · REST polling');
  const ready=mode==='live'&&s.feed_setup?.status==='connected'&&age!=null&&age<=maxAge;
  const unavailable=mode==='live'&&s.feed_setup?.status==='unavailable';
  setSnrFeedState(mode==='replay'?'DEMO':ready?(streaming?'LIVE':'LIVE POLL'):mode==='disconnected'?'CONNECT DATA':unavailable?'UNAVAILABLE':'WAITING',mode==='replay'||ready?'ok':unavailable?'bad':'warn');
  document.body.classList.toggle('stale',unavailable||mode==='live'&&!ready);
  renderReplay();renderSnr(s);if(activeMode==='macd'&&window.refreshMacd)await window.refreshMacd();
  const key=[mode,radarNow(),price].join(':');
  if(fit||lastLoadedKey!==key){lastLoadedKey=key;if(activeMode==='snr')await loadSnrCandles(fit);else await loadMacdChart(fit)}
 }catch(error){$('pulse').classList.add('stale');$('sub').textContent='Local server unavailable';setSnrFeedState('OFFLINE','bad')}
}
if(FLOAT)document.body.classList.add('float');
const tf=readLocal(SNR_TF_KEY,snrTf);if(SNR_DISPLAY_TFS.includes(tf))snrTf=tf;
SNR_DISPLAY_TFS.forEach(v=> $('stf'+v).className='chip'+(v===snrTf?' on':''));
$('snrTf').textContent=snrTf;$('snrtfchip').textContent=snrTf;
window.addEventListener('resize',()=>requestAnimationFrame(drawSnrChart));
document.addEventListener('fullscreenchange',syncSnrFullscreen);
showMode(FLOAT||location.hash==='#snr'?'snr':'macd');
jsonRequest('/api/feed').then(setFeedStatus).catch(error=>$('feedMessage').textContent=error.message);
jsonRequest('/api/tv').then(renderTv).catch(error=>uiMessage(error.message,'error'));
refresh(true);setInterval(()=>{if(!document.hidden&&!busy&&!snrDrag)refresh()},2000);
