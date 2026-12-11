/*
  ============================================================
   AquaSync AI  -  ESP32 firmware v2.0  (own web dashboard, no Blynk)
   Group 4: Muhammad Akmal Fahmi Bin Mohd Fairus, Muhammad Ikhwan Bin Azhar (IIUM)
  ============================================================
   What changed from v1:
     - Blynk removed. The ESP32 now serves its OWN dashboard.
     - It creates its own Wi-Fi network:  AquaSync-AI  (password below)
       Connect a phone/laptop to it, open  http://192.168.4.1
     - Optional: it can ALSO join your phone hotspot (fill HOTSPOT_SSID).
       Then open the IP shown in Serial Monitor, or http://aquasync.local
     - Works with NO internet. Nothing is sent to any cloud.
     - pH limits and the learned AI gain are saved in flash (kept after power off).

   Control logic is the same as v1:
     - pH kept between pH LOW and pH HIGH (default 6.5 - 8.5)
     - Pulse dosing: short pump pulse, then 10 s mixing wait
     - Adaptive dosing: learns "pH change per second of pumping"
     - Aerator speed follows turbidity: dirty = fast, clear = slow
     - Fault detection: 3 pulses with no pH response = stop + alarm
     - Safety: emergency stop, hourly dose limit, sensor checks
     - No turbidity signal: aerator holds a safe fixed 60%

   Libraries: NONE to install. Uses only the ESP32 core
              (WiFi, WebServer, ESPmDNS, Preferences).
   Board:     ESP32 Dev Module (esp32 by Espressif)
  ============================================================
*/

#include <WiFi.h>
#include <WebServer.h>
#include <ESPmDNS.h>
#include <Preferences.h>

// ---------- 1. WI-FI ----------
// The ESP32's own network (always on). Password must be 8+ characters.
const char* AP_SSID = "AquaSync-AI";
const char* AP_PASS = "CHANGE-ME-123";   // set your own (8+ characters) before uploading

// Optional: also join your phone hotspot (2.4 GHz). Leave "" to skip.
const char* HOTSPOT_SSID = "";
const char* HOTSPOT_PASS = "";

// ---------- 2. PINS (same wiring as before) ----------
const int PIN_PH   = 35;   // D35: pH board Po   -> 10k/20k divider
const int PIN_TURB = 34;   // D34: Turbidity AO  -> 10k/20k divider
const int PIN_ACID = 2;    // D2:  Relay IN1 -> acid pump
const int PIN_BASE = 4;    // D4:  Relay IN2 -> base pump
const int PIN_AER  = 13;   // D13: MOSFET SIG -> aerator
// GPIO2 is a boot pin: if upload fails, unplug the D2 wire, upload, plug back.

// ---------- 3. CALIBRATION ----------
const bool RELAY_ACTIVE_LOW = true;   // blue relay boards: ON when IN is LOW
float PH_MV_AT_686 = 1650.0;          // reading in pH 6.86 buffer
float PH_MV_AT_401 = 1880.0;          // reading in pH 4.00/4.01 buffer
float TURB_MV_CLEAR = 2800.0;         // probe in clean water
float TURB_MV_DIRTY = 1000.0;         // probe in very cloudy water
const float PUMP_ML_PER_S = 1.5;      // measured pump flow

// ---------- 4. CONTROL SETTINGS ----------
const float PULSE_MIN_S        = 0.4;
const float PULSE_MAX_S        = 3.0;
const float MIX_WAIT_S         = 10.0;
const float GAIN_START         = 0.30;
const float MIN_RESPONSE_PH    = 0.05;
const int   NO_RESPONSE_LIMIT  = 3;
const float MAX_PUMP_S_PER_HR  = 90.0;
const int   AER_MIN_PCT        = 30;
const int   AER_MAX_PCT        = 100;
const float MANUAL_DOSE_MAX_S  = 3.0;

// ---------- 5. STATE ----------
float phLow = 6.5, phHigh = 8.5;
bool  autoMode = true, eStop = false, fault = false;
String faultMsg = "";
int   manualPct = 50;

enum State { ST_IDLE, ST_DOSING, ST_MIXING };
enum Pump  { PUMP_NONE, PUMP_ACID, PUMP_BASE };
State state = ST_IDLE;
Pump  activePump = PUMP_NONE, lastPump = PUMP_NONE;

unsigned long phaseEndMs = 0, pumpStartMs = 0;
bool  manualPulse = false;
float pulseLenS = 0, phAtPulseStart = 0, gain = GAIN_START;
int   noResponseCount = 0;
float acidMl = 0, baseMl = 0, pumpSecondsThisHour = 0;
unsigned long hourStartMs = 0;

float phNow = 7.0;  bool phReady = false;
float turbLoadPct = 0;
int   phMv = 0, turbMv = 0, aerPwm = 0;
bool  sensorFault = false, turbFault = false;

unsigned long lastControlMs = 0, lastTelemetryMs = 0, lastHistMs = 0, lastStaTry = 0;

WebServer server(80);
Preferences prefs;

// ---------- dashboard page (served at http://192.168.4.1) ----------
const char DASHBOARD_HTML[] PROGMEM = R"rawliteral(
<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>AquaSync AI · Control Dashboard</title>
<style>
:root{--bg:#071722;--panel:#0B2533;--line:rgba(127,179,196,.22);--ink:#EAF4F8;--mut:#86A6B4;--mint:#5FE0BC;--cyan:#3BC4E8;--amb:#F2B45A;--red:#F0605A}
*{box-sizing:border-box}html,body{margin:0;background:var(--bg);color:var(--ink);font-family:system-ui,-apple-system,"Segoe UI",Roboto,Arial,sans-serif}
.mono{font-family:ui-monospace,"SFMono-Regular",Menlo,Consolas,monospace}
body{background-image:linear-gradient(rgba(95,224,188,.03) 1px,transparent 1px),linear-gradient(90deg,rgba(95,224,188,.03) 1px,transparent 1px);background-size:40px 40px}
header{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:14px 22px;border-bottom:1px solid var(--line);position:sticky;top:0;background:rgba(7,23,34,.94);backdrop-filter:blur(6px);z-index:5}
.brand{display:flex;align-items:center;gap:12px}.brand b{font-size:20px;letter-spacing:.5px}.brand b span{color:var(--mint)}
.brand small{font-size:12px;letter-spacing:2px;color:var(--mut)}
.hr{display:flex;align-items:center;gap:10px;font-size:12px;letter-spacing:1.5px;color:var(--mut)}
.pill{display:inline-flex;align-items:center;gap:8px;padding:6px 12px;border-radius:99px;border:1px solid var(--line);font-size:12px;letter-spacing:1.5px}
.pill i{width:8px;height:8px;border-radius:50%;background:var(--mut)}
.pill.live i{background:var(--mint);box-shadow:0 0 0 4px rgba(95,224,188,.18)}.pill.demo{color:var(--amb)}.pill.demo i{background:var(--amb)}.pill.off{color:var(--red)}.pill.off i{background:var(--red)}
#banner{display:none;margin:14px 22px 0;padding:10px 14px;border:1px dashed var(--amb);border-radius:8px;color:var(--amb);font-size:13px}
main{padding:18px 22px 28px;display:grid;grid-template-columns:repeat(12,1fr);gap:14px;max-width:1500px;margin:0 auto}
.card{background:rgba(11,37,51,.82);border:1px solid var(--line);border-radius:10px;padding:16px 18px}
.lab{font-size:11px;letter-spacing:2px;color:var(--mut);text-transform:uppercase}
.big{font-size:52px;font-weight:800;letter-spacing:-1px;line-height:1.05;margin-top:6px}
.unit{font-size:16px;color:var(--mut);font-weight:600;margin-left:6px}
.c3{grid-column:span 3}.c4{grid-column:span 4}.c5{grid-column:span 5}.c6{grid-column:span 6}.c7{grid-column:span 7}.c8{grid-column:span 8}.c12{grid-column:span 12}
.status{font-size:22px;font-weight:700;margin-top:8px}
.ok{color:var(--mint)}.warn{color:var(--amb)}.bad{color:var(--red)}
.scale{position:relative;height:12px;border-radius:6px;margin-top:14px;background:linear-gradient(90deg,#E5484D,#F2994A 22%,#F2C94C 38%,#46E0B5 50%,#3BA3D9 66%,#5B5BD6 82%,#8E4EC6)}
.band{position:absolute;top:-4px;height:20px;border:2px solid #fff;border-radius:6px}
.needle{position:absolute;top:-7px;width:4px;height:26px;margin-left:-2px;background:#fff;border-radius:2px;transition:left .5s}
.ticks{display:flex;justify-content:space-between;font-size:11px;color:var(--mut);margin-top:6px}
.bar{height:10px;border-radius:5px;background:rgba(127,179,196,.18);overflow:hidden;margin-top:12px}.bar>div{height:100%;background:var(--cyan);transition:width .5s}
.sub{font-size:13px;color:var(--mut);margin-top:8px}
.pumps{display:flex;gap:10px;margin-top:10px}
.pump{flex:1;border:1px solid var(--line);border-radius:8px;padding:10px 12px;display:flex;justify-content:space-between;align-items:center}
.pump b{font-size:15px}.dot{width:12px;height:12px;border-radius:50%;background:rgba(127,179,196,.3)}
.pump.on{border-color:var(--mint)}.pump.on .dot{background:var(--mint);box-shadow:0 0 0 5px rgba(95,224,188,.2)}
canvas{width:100%;height:260px;display:block;margin-top:10px}
.kv{display:grid;grid-template-columns:1fr auto;gap:8px 12px;margin-top:10px;font-size:14px}.kv span:nth-child(odd){color:var(--mut)}.kv span:nth-child(even){font-weight:700;text-align:right}
.ctrls{display:flex;flex-wrap:wrap;gap:10px;margin-top:12px}
button{font:inherit;cursor:pointer;border-radius:8px;border:1px solid var(--line);background:rgba(127,179,196,.08);color:var(--ink);padding:11px 14px;font-weight:700;font-size:14px;min-height:44px}
button:hover{border-color:var(--mint)}button:disabled{opacity:.4;cursor:not-allowed}
button.sel{background:var(--mint);color:#06283A;border-color:var(--mint)}
.estop{width:100%;background:#B3261E;border-color:#F0605A;color:#fff;font-size:18px;letter-spacing:1px;padding:16px}
.estop.active{background:#3a1110;color:#F0605A}
.row{display:flex;gap:10px;align-items:center;margin-top:12px;flex-wrap:wrap}
label{font-size:13px;color:var(--mut)}
input[type=number]{width:84px;font:inherit;padding:9px 10px;border-radius:8px;border:1px solid var(--line);background:#06202C;color:var(--ink)}
input[type=range]{flex:1;accent-color:var(--mint)}
#log{margin-top:10px;max-height:260px;overflow:auto;font-size:12.5px;line-height:1.55}
#log div{padding:6px 0;border-bottom:1px solid rgba(127,179,196,.1)}#log b{color:var(--mut);font-weight:600;margin-right:8px}
.flt{color:var(--red)}
footer{padding:6px 22px 22px;color:var(--mut);font-size:12px;text-align:center}
@media (max-width:1100px){.c3{grid-column:span 6}.c4,.c5,.c7,.c8{grid-column:span 12}.c6{grid-column:span 12}}
@media (max-width:620px){.c3{grid-column:span 12}.big{font-size:42px}header{flex-wrap:wrap}.hr .clk{display:none}}
</style></head><body>
<header>
 <div class="brand"><svg width="30" height="36" viewBox="0 0 100 124" aria-hidden="true"><path d="M50 2 C63 21 92 50 92 80 A42 42 0 0 1 8 80 C8 50 37 21 50 2 Z" fill="#13A0C6"/><path d="M19 80 C28 67 37 67 46 80 C55 93.5 63.5 94 70.9 81.3" fill="none" stroke="#fff" stroke-width="7.5" stroke-linecap="round"/><circle cx="75.2" cy="73.6" r="6.2" fill="none" stroke="#fff" stroke-width="5"/></svg>
 <div><b>AQUASYNC <span>AI</span></b><br><small class="mono">CONTROL DASHBOARD · GROUP 4</small></div></div>
 <div class="hr mono"><span class="clk" id="clk">--:--:--</span><span class="pill" id="conn"><i></i><span id="connT">CONNECTING</span></span></div>
</header>
<div id="banner" class="mono">DEMO MODE · simulated tank. Connect to the "AquaSync-AI" Wi-Fi and open 192.168.4.1 for the real controller.</div>
<main>
 <section class="card c4"><p class="lab mono">pH level</p><p class="big"><span id="ph">--</span></p>
  <div class="scale"><div class="band" id="band"></div><div class="needle" id="needle"></div></div>
  <div class="ticks mono"><span>0</span><span>7</span><span>14</span></div>
  <p class="status" id="status">Waiting for data</p></section>
 <section class="card c4"><p class="lab mono">Turbidity load</p><p class="big"><span id="turb">--</span><span class="unit">%</span></p>
  <div class="bar"><div id="turbBar" style="width:0"></div></div><p class="sub mono" id="turbMv">sensor -- mV</p>
  <p class="lab mono" style="margin-top:16px">Aerator speed</p><p class="big" style="font-size:40px"><span id="aer">--</span><span class="unit">%</span></p>
  <div class="bar"><div id="aerBar" style="width:0;background:var(--mint)"></div></div></section>
 <section class="card c4"><p class="lab mono">Dosing pumps</p>
  <div class="pumps"><div class="pump" id="pA"><b>Acid</b><span class="dot"></span></div><div class="pump" id="pB"><b>Base</b><span class="dot"></span></div></div>
  <div class="kv mono"><span>Acid dosed</span><span id="acidMl">-- mL</span><span>Base dosed</span><span id="baseMl">-- mL</span><span>Pump time this hour</span><span id="pumpS">-- / 90 s</span></div>
  <div class="bar"><div id="budget" style="width:0;background:var(--amb)"></div></div></section>

 <section class="card c8"><p class="lab mono">pH over time · safe band shaded</p><canvas id="chart" width="1200" height="320"></canvas></section>
 <section class="card c4"><p class="lab mono">AI dosing brain</p>
  <div class="kv mono"><span>Learned gain</span><span id="gain">--</span><span>Last pulse</span><span id="lastP">--</span><span>Next pulse (predicted)</span><span id="nextP">--</span><span>No-response count</span><span id="noResp">--</span><span>Controller state</span><span id="cstate">--</span></div>
  <p class="sub">After every pulse the controller measures how far pH moved and updates its gain (pH per second of pumping). The next pulse is sized from that, so it lands in the band without overshooting.</p></section>

 <section class="card c5"><p class="lab mono">Control</p>
  <div class="ctrls"><button id="bAuto">Automatic</button><button id="bMan">Manual</button><button id="bAck" disabled>Acknowledge fault</button></div>
  <div class="row"><label>Manual dose</label><button id="dA1">Acid 1 s</button><button id="dB1">Base 1 s</button></div>
  <div class="row"><label style="width:90px">Aerator</label><input type="range" id="aerSl" min="0" max="100" value="50"><span class="mono" id="aerSlV">50%</span></div>
  <div class="row"><label>pH low</label><input type="number" id="lo" step="0.1" min="4" max="7"><label>pH high</label><input type="number" id="hi" step="0.1" min="7" max="10"><button id="bSet">Save limits</button></div>
  <div class="row" style="margin-top:16px"><button class="estop" id="bStop">EMERGENCY STOP</button></div></section>
 <section class="card c7"><p class="lab mono">Event log</p><div id="log" class="mono"></div></section>
</main>
<footer class="mono">AquaSync AI · ESP32 controller · AIMS 2026 · Group 4 · data never leaves the device</footer>
<script>
const $=id=>document.getElementById(id);
let mode='connecting',S=null,hist=[],logId=0,fails=0;
// ---------- demo simulator (same logic as firmware) ----------
const SIM=(()=>{let ph=5.2,turb=35,turbT=35,auto=true,estop=false,fault=false,faultMsg='',lo=6.5,hi=8.5,gain=0.30,st='idle',pump=null,end=0,pulse=0,ph0=0,noResp=0,acid=0,base=0,pumpS=0,mpwm=50,last=0,logs=[],id=0,t0=Date.now(),manualEnd=0,disturb=Date.now()+25000,pulseRate=0;
 const log=m=>{logs.push({id:++id,t:Math.floor((Date.now()-t0)/1000),m});if(logs.length>40)logs.shift()};
 log('Demo controller started. Pumps off.');
 function step(){const now=Date.now();
  if(now>disturb&&st==='idle'&&!pump){ph+=(Math.random()<.5?-1:1)*(1.6+Math.random());ph=Math.max(2.5,Math.min(11.5,ph));turbT=20+Math.random()*70;log('Disturbance: new batch from the dye line (pH '+ph.toFixed(2)+').');disturb=now+40000+Math.random()*20000}
  turb+=(turbT-turb)*0.02;
  if(pump){ph+=(pump==='base'?1:-1)*0.33*0.2*0.6;}else ph+=(7.2-ph)*0.0006;
  const aer=estop?0:auto?Math.round(30+70*turb/100):mpwm;
  if(pump&&now>=end){const ran=pulse;(pump==='acid')?acid+=ran*1.5:base+=ran*1.5;pumpS+=ran;pump=null;if(st==='dosing'){st='mixing';end=now+10000}}
  if(estop||!auto||fault){if(pump&&!(!auto&&!estop&&now<manualEnd)){pump=null}if(st!=='idle'&&auto===false)st='idle';}
  else if(st==='mixing'&&now>=end){const moved=last==='base'?ph-ph0:ph0-ph;if(moved<0.05){noResp++;log('pH moved only '+moved.toFixed(2)+' ('+noResp+'/3 with no response).');if(noResp>=3){fault=true;faultMsg='pH not responding';log('FAULT: pH not responding. Dosing stopped, operator alerted.')}}else{noResp=0;gain=Math.max(0.02,Math.min(3,0.7*gain+0.3*moved/pulse));log('Response '+moved.toFixed(2)+' pH in '+pulse.toFixed(1)+' s. Learned gain now '+gain.toFixed(2)+' pH/s.')}st='idle'}
  else if(st==='idle'&&(ph<lo||ph>hi)){const err=Math.abs((lo+hi)/2-ph);pulse=Math.max(0.4,Math.min(3,err/gain*0.6));last=pump=ph<lo?'base':'acid';ph0=ph;end=now+pulse*1000;st='dosing';log('pH '+ph.toFixed(2)+(pump==='base'?' below '+lo.toFixed(1)+'. Base':' above '+hi.toFixed(1)+'. Acid')+' pulse '+pulse.toFixed(1)+' s.')}
  const status=estop?'EMERGENCY STOP':fault?'FAULT: '+faultMsg:!auto?'Manual mode':st==='dosing'?'Dosing '+pump+' '+pulse.toFixed(1)+' s':st==='mixing'?'Mixing, checking response':ph<lo?'pH low':ph>hi?'pH high':'pH in band';
  return {ph,phMv:Math.round(1650-(ph-6.86)*80.7),turb:Math.round(turb),turbMv:Math.round(2800-turb*18),aerPct:aer,acid:pump==='acid',base:pump==='base',state:st,status,auto,estop,fault,faultMsg,sensorFault:false,phLow:lo,phHigh:hi,gain,noResp,noRespLimit:3,pumpS,pumpLimit:90,acidMl:acid,baseMl:base,lastPulse:pulse,nextPulse:(ph<lo||ph>hi)?Math.max(0.4,Math.min(3,Math.abs((lo+hi)/2-ph)/gain*0.6)):0,uptime:Math.floor((now-t0)/1000),logId:id}}
 let cur=step();setInterval(()=>{cur=step()},200);
 return {state:()=>cur,log:since=>logs.filter(l=>l.id>since),cmd:q=>{const p=new URLSearchParams(q);
  if(p.has('mode')){const a=p.get('mode')==='auto';if(a&&!auto&&fault){fault=false;noResp=0;log('Operator acknowledged fault. Dosing re-enabled.')}auto=a;log(auto?'Automatic control on.':'Manual mode. Pumps held off.')}
  if(p.has('estop')){estop=p.get('estop')==='1';if(estop)pump=null;log(estop?'EMERGENCY STOP pressed.':'Emergency stop released.')}
  if(p.has('ack')){fault=false;noResp=0;log('Operator acknowledged fault. Dosing re-enabled.')}
  if(p.has('low'))lo=+p.get('low');if(p.has('high'))hi=+p.get('high');if(p.has('low')||p.has('high'))log('pH limits set to '+lo.toFixed(1)+' to '+hi.toFixed(1)+'.');
  if(p.has('aer'))mpwm=+p.get('aer');
  if(p.has('dose')&&!auto&&!estop){pulse=+p.get('s')||1;pump=p.get('dose');end=Date.now()+pulse*1000;manualEnd=end;log('Manual '+pump+' dose '+pulse.toFixed(1)+' s.')}
  return cur;}}})();
// ---------- transport ----------
async function api(path){if(mode==='demo'){if(path.startsWith('/api/state'))return SIM.state();if(path.startsWith('/api/log'))return SIM.log(+(new URLSearchParams(path.split('?')[1]).get('since')||0));if(path.startsWith('/api/history'))return {ph:[]};if(path.startsWith('/api/cmd'))return SIM.cmd(path.split('?')[1]||'')}
 const r=await fetch(path,{cache:'no-store'});if(!r.ok)throw new Error(r.status);return r.json()}
function setConn(m){const c=$('conn');c.className='pill '+(m==='live'?'live':m==='demo'?'demo':'off');$('connT').textContent=m==='live'?'LIVE · ESP32':m==='demo'?'DEMO':'OFFLINE';$('banner').style.display=m==='demo'?'block':'none'}
async function poll(){try{const s=await api('/api/state');fails=0;if(mode==='connecting'){mode=mode==='demo'?'demo':'live';try{const h=await api('/api/history');hist=(h.ph||[]).map(v=>({ph:v}))}catch(e){}}setConn(mode);S=s;render(s);hist.push({ph:s.ph});if(hist.length>300)hist.shift();draw();if(s.logId>logId)loadLog()}
 catch(e){fails++;if(mode==='connecting'&&fails>=2){mode='demo';setConn('demo');}else if(mode==='live'&&fails>=3)setConn('off')}}
async function loadLog(){try{const L=await api('/api/log?since='+logId);const box=$('log');L.forEach(l=>{const d=document.createElement('div');if(/FAULT|EMERGENCY/.test(l.m))d.className='flt';const b=document.createElement('b');b.textContent='t+'+l.t+'s';d.appendChild(b);d.appendChild(document.createTextNode(l.m));box.prepend(d);logId=Math.max(logId,l.id)});while(box.children.length>60)box.lastChild.remove()}catch(e){}}
// ---------- render ----------
function render(s){$('ph').textContent=s.ph.toFixed(2);$('needle').style.left=(s.ph/14*100)+'%';$('band').style.left=(s.phLow/14*100)+'%';$('band').style.width=((s.phHigh-s.phLow)/14*100)+'%';
 const st=$('status');st.textContent=s.status;st.className='status '+(s.estop||s.fault||s.sensorFault?'bad':(s.ph<s.phLow||s.ph>s.phHigh||s.state!=='idle')?'warn':'ok');
 $('turb').textContent=s.turb;$('turbBar').style.width=s.turb+'%';$('turbMv').textContent='sensor '+s.turbMv+' mV · pH probe '+s.phMv+' mV';
 $('aer').textContent=s.aerPct;$('aerBar').style.width=s.aerPct+'%';
 $('pA').classList.toggle('on',!!s.acid);$('pB').classList.toggle('on',!!s.base);
 $('acidMl').textContent=s.acidMl.toFixed(1)+' mL';$('baseMl').textContent=s.baseMl.toFixed(1)+' mL';$('pumpS').textContent=s.pumpS.toFixed(1)+' / '+s.pumpLimit+' s';$('budget').style.width=Math.min(100,s.pumpS/s.pumpLimit*100)+'%';
 $('gain').textContent=s.gain.toFixed(2)+' pH/s';$('lastP').textContent=s.lastPulse?s.lastPulse.toFixed(1)+' s':'--';$('nextP').textContent=s.nextPulse?s.nextPulse.toFixed(1)+' s':'in band';$('noResp').textContent=s.noResp+' / '+s.noRespLimit;$('cstate').textContent=s.state.toUpperCase();
 $('bAuto').classList.toggle('sel',s.auto);$('bMan').classList.toggle('sel',!s.auto);$('bAck').disabled=!s.fault;
 $('dA1').disabled=$('dB1').disabled=s.auto||s.estop;$('aerSl').disabled=s.auto||s.estop;
 const e=$('bStop');e.classList.toggle('active',s.estop);e.textContent=s.estop?'RELEASE EMERGENCY STOP':'EMERGENCY STOP';
 if(document.activeElement!==$('lo'))$('lo').value=s.phLow.toFixed(1);if(document.activeElement!==$('hi'))$('hi').value=s.phHigh.toFixed(1);
 const u=s.uptime;$('clk').textContent='UPTIME '+String(Math.floor(u/3600)).padStart(2,'0')+':'+String(Math.floor(u/60)%60).padStart(2,'0')+':'+String(u%60).padStart(2,'0')}
function draw(){const c=$('chart'),x=c.getContext('2d'),W=c.width,H=c.height,L=44,R=10,T=10,B=26;x.clearRect(0,0,W,H);
 const Y=p=>T+(14-p)/14*(H-T-B),X=i=>L+i/(299)*(W-L-R);x.font='14px ui-monospace,monospace';x.fillStyle='#86A6B4';
 for(let p=0;p<=14;p+=2){x.strokeStyle='rgba(127,179,196,.12)';x.beginPath();x.moveTo(L,Y(p));x.lineTo(W-R,Y(p));x.stroke();x.fillText(p,12,Y(p)+5)}
 if(S){x.fillStyle='rgba(95,224,188,.14)';x.fillRect(L,Y(S.phHigh),W-L-R,Y(S.phLow)-Y(S.phHigh));x.strokeStyle='rgba(95,224,188,.6)';x.setLineDash([6,5]);x.strokeRect(L,Y(S.phHigh),W-L-R,Y(S.phLow)-Y(S.phHigh));x.setLineDash([])}
 if(hist.length>1){const off=300-hist.length;x.strokeStyle='#EAF4F8';x.lineWidth=2.5;x.beginPath();hist.forEach((h,i)=>{const px=X(i+off),py=Y(h.ph);i?x.lineTo(px,py):x.moveTo(px,py)});x.stroke();x.lineWidth=1;const lst=hist[hist.length-1];x.fillStyle='#5FE0BC';x.beginPath();x.arc(X(299),Y(lst.ph),5,0,7);x.fill()}
 x.fillStyle='#86A6B4';x.fillText('last 5 min',W-R-90,H-6)}
// ---------- controls ----------
async function cmd(q){try{const s=await api('/api/cmd?'+q);if(s&&s.ph!==undefined){S=s;render(s)}setTimeout(loadLog,150)}catch(e){alertBox('Command failed. Check the Wi-Fi connection.')}}
function alertBox(m){const d=document.createElement('div');d.className='flt';d.textContent=m;$('log').prepend(d)}
$('bAuto').onclick=()=>cmd('mode=auto');$('bMan').onclick=()=>cmd('mode=manual');$('bAck').onclick=()=>cmd('ack=1');
$('dA1').onclick=()=>cmd('dose=acid&s=1');$('dB1').onclick=()=>cmd('dose=base&s=1');
$('aerSl').oninput=e=>{$('aerSlV').textContent=e.target.value+'%'};$('aerSl').onchange=e=>cmd('aer='+e.target.value);
$('bSet').onclick=()=>{const lo=+$('lo').value,hi=+$('hi').value;if(!(lo>=4&&hi<=10&&hi-lo>=0.5)){alertBox('Limits must be 4.0–10.0 and at least 0.5 apart.');return}cmd('low='+lo.toFixed(1)+'&high='+hi.toFixed(1))};
$('bStop').onclick=()=>cmd('estop='+(S&&S.estop?0:1));
poll();setInterval(poll,1000);setInterval(()=>{if(mode!=='connecting')loadLog()},2500);
</script></body></html>

)rawliteral";

// ---------- event log (ring buffer for the dashboard) ----------
const int LOG_N = 40;
String logMsgs[LOG_N];
unsigned long logT[LOG_N];
unsigned long logIds[LOG_N];
unsigned long logCounter = 0;

// ---------- pH history for the chart (every 1 s, last 5 min) ----------
const int HIST_N = 300;
float hist[HIST_N];
int histHead = 0, histCount = 0;

// ============================================================
//  Helpers
// ============================================================
void logMsg(const String &msg) {
  Serial.print("[t+"); Serial.print(millis() / 1000); Serial.print("s] "); Serial.println(msg);
  int i = logCounter % LOG_N;
  logCounter++;
  logMsgs[i] = msg; logT[i] = millis() / 1000; logIds[i] = logCounter;
}

String jsonEscape(const String &s) {
  String o; o.reserve(s.length() + 8);
  for (unsigned int i = 0; i < s.length(); i++) {
    char c = s[i];
    if (c == '"' || c == '\\') { o += '\\'; o += c; }
    else if (c == '\n') o += "\\n";
    else if ((uint8_t)c >= 0x20) o += c;
  }
  return o;
}

int readMv(int pin) {                       // median-filtered millivolts
  const int N = 21; int v[N];
  for (int i = 0; i < N; i++) { v[i] = analogReadMilliVolts(pin); delayMicroseconds(300); }
  for (int i = 1; i < N; i++) { int k = v[i], j = i - 1; while (j >= 0 && v[j] > k) { v[j + 1] = v[j]; j--; } v[j + 1] = k; }
  long sum = 0; for (int i = 5; i < N - 5; i++) sum += v[i];
  return sum / (N - 10);
}

void relayWrite(int pin, bool on) {
  bool level = RELAY_ACTIVE_LOW ? !on : on;
  digitalWrite(pin, level ? HIGH : LOW);
}

void stopPump() {
  if (activePump != PUMP_NONE) {
    float ran = (millis() - pumpStartMs) / 1000.0;
    if (activePump == PUMP_ACID) acidMl += ran * PUMP_ML_PER_S; else baseMl += ran * PUMP_ML_PER_S;
    pumpSecondsThisHour += ran;
  }
  relayWrite(PIN_ACID, false); relayWrite(PIN_BASE, false);
  activePump = PUMP_NONE; manualPulse = false;
}

void startPump(Pump p, float seconds) {
  stopPump();
  activePump = p; lastPump = p;
  pumpStartMs = millis();
  phaseEndMs = millis() + (unsigned long)(seconds * 1000);
  relayWrite(p == PUMP_ACID ? PIN_ACID : PIN_BASE, true);
}

void setFault(const String &msg) {
  stopPump(); state = ST_IDLE; fault = true; faultMsg = msg;
  logMsg("FAULT: " + msg + " Dosing stopped, operator alerted.");
}

void clearFault() {
  fault = false; faultMsg = ""; noResponseCount = 0;
  logMsg("Operator acknowledged fault. Dosing re-enabled.");
}

float predictedPulse() {
  if (phNow >= phLow && phNow <= phHigh) return 0;
  float err = fabs((phLow + phHigh) / 2.0 - phNow);
  return constrain(err / gain * 0.6, PULSE_MIN_S, PULSE_MAX_S);
}

String statusText() {
  if (eStop)       return "EMERGENCY STOP";
  if (sensorFault) return "FAULT: check pH probe";
  if (fault)       return "FAULT: " + faultMsg;
  if (!autoMode)   return manualPulse ? String("Manual ") + (activePump == PUMP_ACID ? "acid" : "base") + " dose" : "Manual mode";
  if (turbFault && state == ST_IDLE) return "Check turbidity wiring (aerator fixed 60%)";
  if (state == ST_DOSING) return String(activePump == PUMP_ACID ? "Dosing acid " : "Dosing base ") + String(pulseLenS, 1) + " s";
  if (state == ST_MIXING) return "Mixing, checking response";
  if (phNow < phLow)  return "pH low";
  if (phNow > phHigh) return "pH high";
  return "pH in band";
}

void saveSettings() {
  prefs.putFloat("lo", phLow); prefs.putFloat("hi", phHigh); prefs.putFloat("gain", gain);
}

// ============================================================
//  Control loop (every 200 ms)
// ============================================================
void controlTick() {
  phMv = readMv(PIN_PH); turbMv = readMv(PIN_TURB);

  float rawPh = 6.86 + (phMv - PH_MV_AT_686) * (6.86 - 4.01) / (PH_MV_AT_686 - PH_MV_AT_401);
  rawPh = constrain(rawPh, 0.0, 14.0);
  if (!phReady) { phNow = rawPh; phReady = true; }
  phNow = 0.7 * phNow + 0.3 * rawPh;

  turbLoadPct = constrain((TURB_MV_CLEAR - turbMv) * 100.0 / (TURB_MV_CLEAR - TURB_MV_DIRTY), 0.0, 100.0);
  sensorFault = (phMv < 300 || phMv > 3100);
  turbFault   = (turbMv < 300);                 // no turbidity signal: wiring or board power

  if (millis() - hourStartMs >= 3600000UL) { hourStartMs = millis(); pumpSecondsThisHour = 0; }

  // aerator
  if (eStop) aerPwm = 0;
  else if (autoMode && turbFault) aerPwm = map(60, 0, 100, 0, 255);   // safe fixed 60%
  else if (autoMode) aerPwm = map(AER_MIN_PCT + (int)((AER_MAX_PCT - AER_MIN_PCT) * turbLoadPct / 100.0), 0, 100, 0, 255);
  else aerPwm = map(manualPct, 0, 100, 0, 255);
  analogWrite(PIN_AER, aerPwm);

  // manual dose (manual mode only)
  if (manualPulse) {
    if (eStop || autoMode || millis() >= phaseEndMs) { stopPump(); logMsg("Manual dose finished."); }
    return;
  }

  if (eStop || !autoMode || fault || sensorFault) {
    if (activePump != PUMP_NONE) { stopPump(); logMsg("Pump stopped (" + statusText() + ")."); }
    state = ST_IDLE;
    return;
  }

  switch (state) {
    case ST_DOSING:
      if (millis() >= phaseEndMs) { stopPump(); state = ST_MIXING; phaseEndMs = millis() + (unsigned long)(MIX_WAIT_S * 1000); }
      break;

    case ST_MIXING:
      if (millis() >= phaseEndMs) {
        float moved = (lastPump == PUMP_BASE) ? (phNow - phAtPulseStart) : (phAtPulseStart - phNow);
        if (moved < MIN_RESPONSE_PH) {
          noResponseCount++;
          logMsg("pH moved only " + String(moved, 2) + " after pulse (" + String(noResponseCount) + "/" + String(NO_RESPONSE_LIMIT) + " with no response).");
          if (noResponseCount >= NO_RESPONSE_LIMIT)
            setFault(String("pH not responding to ") + (lastPump == PUMP_BASE ? "base" : "acid") + ". Check chemical tank and tubing.");
        } else {
          noResponseCount = 0;
          gain = constrain(0.7 * gain + 0.3 * (moved / pulseLenS), 0.02, 3.0);
          prefs.putFloat("gain", gain);
          logMsg("Response " + String(moved, 2) + " pH in " + String(pulseLenS, 1) + " s. Learned gain now " + String(gain, 2) + " pH/s.");
        }
        state = ST_IDLE;
      }
      break;

    case ST_IDLE:
      if (phNow < phLow || phNow > phHigh) {
        if (pumpSecondsThisHour >= MAX_PUMP_S_PER_HR) { setFault("Hourly dose limit reached."); break; }
        float len = predictedPulse();
        Pump p = (phNow < phLow) ? PUMP_BASE : PUMP_ACID;
        pulseLenS = len; phAtPulseStart = phNow;
        logMsg("pH " + String(phNow, 2) + (p == PUMP_BASE ? " below " + String(phLow, 1) + ". Base" : " above " + String(phHigh, 1) + ". Acid") + " pulse " + String(len, 1) + " s.");
        startPump(p, len);
        state = ST_DOSING;
      }
      break;
  }
}

// ============================================================
//  Web API
// ============================================================
String stateJson() {
  String j = "{";
  j += "\"ph\":" + String(phNow, 2);
  j += ",\"phMv\":" + String(phMv);
  j += ",\"turb\":" + String((int)turbLoadPct);
  j += ",\"turbMv\":" + String(turbMv);
  j += ",\"aerPct\":" + String((int)round(aerPwm * 100.0 / 255.0));
  j += ",\"acid\":" + String(activePump == PUMP_ACID ? "true" : "false");
  j += ",\"base\":" + String(activePump == PUMP_BASE ? "true" : "false");
  j += ",\"state\":\"" + String(state == ST_DOSING ? "dosing" : state == ST_MIXING ? "mixing" : "idle") + "\"";
  j += ",\"status\":\"" + jsonEscape(statusText()) + "\"";
  j += ",\"auto\":" + String(autoMode ? "true" : "false");
  j += ",\"estop\":" + String(eStop ? "true" : "false");
  j += ",\"fault\":" + String(fault ? "true" : "false");
  j += ",\"faultMsg\":\"" + jsonEscape(faultMsg) + "\"";
  j += ",\"sensorFault\":" + String(sensorFault ? "true" : "false");
  j += ",\"turbFault\":" + String(turbFault ? "true" : "false");
  j += ",\"phLow\":" + String(phLow, 1) + ",\"phHigh\":" + String(phHigh, 1);
  j += ",\"gain\":" + String(gain, 3);
  j += ",\"noResp\":" + String(noResponseCount) + ",\"noRespLimit\":" + String(NO_RESPONSE_LIMIT);
  j += ",\"pumpS\":" + String(pumpSecondsThisHour, 1) + ",\"pumpLimit\":" + String((int)MAX_PUMP_S_PER_HR);
  j += ",\"acidMl\":" + String(acidMl, 1) + ",\"baseMl\":" + String(baseMl, 1);
  j += ",\"lastPulse\":" + String(pulseLenS, 2) + ",\"nextPulse\":" + String(predictedPulse(), 2);
  j += ",\"uptime\":" + String(millis() / 1000);
  j += ",\"logId\":" + String(logCounter);
  j += ",\"rssi\":" + String(WiFi.status() == WL_CONNECTED ? WiFi.RSSI() : 0);
  j += "}";
  return j;
}

void handleRoot() { server.send(200, "text/html", DASHBOARD_HTML); }

void handleState() { server.sendHeader("Cache-Control", "no-store"); server.send(200, "application/json", stateJson()); }

void handleLog() {
  unsigned long since = server.hasArg("since") ? strtoul(server.arg("since").c_str(), nullptr, 10) : 0;
  String j = "[";
  bool first = true;
  unsigned long start = logCounter > LOG_N ? logCounter - LOG_N : 0;
  for (unsigned long n = start; n < logCounter; n++) {
    int i = n % LOG_N;
    if (logIds[i] <= since) continue;
    if (!first) j += ",";
    first = false;
    j += "{\"id\":" + String(logIds[i]) + ",\"t\":" + String(logT[i]) + ",\"m\":\"" + jsonEscape(logMsgs[i]) + "\"}";
  }
  j += "]";
  server.send(200, "application/json", j);
}

void handleHistory() {
  String j = "{\"ph\":[";
  for (int k = 0; k < histCount; k++) {
    int i = (histHead - histCount + k + HIST_N) % HIST_N;
    if (k) j += ",";
    j += String(hist[i], 2);
  }
  j += "]}";
  server.send(200, "application/json", j);
}

void handleCmd() {
  if (server.hasArg("mode")) {
    bool wantAuto = server.arg("mode") == "auto";
    if (wantAuto && !autoMode && fault) clearFault();
    if (wantAuto != autoMode) { autoMode = wantAuto; if (manualPulse) stopPump(); logMsg(autoMode ? "Automatic control on." : "Manual mode. Pumps held off."); }
  }
  if (server.hasArg("estop")) {
    bool s = server.arg("estop") == "1";
    if (s != eStop) { eStop = s; if (eStop) { stopPump(); state = ST_IDLE; analogWrite(PIN_AER, 0); } logMsg(eStop ? "EMERGENCY STOP pressed." : "Emergency stop released."); }
  }
  if (server.hasArg("ack") && fault) clearFault();
  if (server.hasArg("low") || server.hasArg("high")) {
    float lo = server.hasArg("low") ? server.arg("low").toFloat() : phLow;
    float hi = server.hasArg("high") ? server.arg("high").toFloat() : phHigh;
    if (lo >= 4.0 && hi <= 10.0 && hi - lo >= 0.5) { phLow = lo; phHigh = hi; saveSettings(); logMsg("pH limits set to " + String(phLow, 1) + " to " + String(phHigh, 1) + "."); }
    else logMsg("Rejected pH limits (must be 4.0-10.0, 0.5 apart).");
  }
  if (server.hasArg("aer")) manualPct = constrain(server.arg("aer").toInt(), 0, 100);
  if (server.hasArg("dose")) {
    float s = server.hasArg("s") ? server.arg("s").toFloat() : 1.0;
    s = constrain(s, 0.2, MANUAL_DOSE_MAX_S);
    if (autoMode)                 logMsg("Manual dose refused: switch to Manual first.");
    else if (eStop)               logMsg("Manual dose refused: emergency stop is on.");
    else if (activePump != PUMP_NONE) logMsg("Manual dose refused: a pump is already running.");
    else if (pumpSecondsThisHour + s > MAX_PUMP_S_PER_HR) logMsg("Manual dose refused: hourly dose limit.");
    else {
      Pump p = server.arg("dose") == "acid" ? PUMP_ACID : PUMP_BASE;
      pulseLenS = s; startPump(p, s); manualPulse = true;
      logMsg(String("Manual ") + (p == PUMP_ACID ? "acid" : "base") + " dose " + String(s, 1) + " s.");
    }
  }
  if (server.hasArg("reset")) { acidMl = baseMl = 0; logMsg("Dose totals reset."); }
  handleState();
}

// ============================================================
//  Setup + loop
// ============================================================
void setup() {
  relayWrite(PIN_ACID, false); relayWrite(PIN_BASE, false);      // pumps OFF first
  pinMode(PIN_ACID, OUTPUT); pinMode(PIN_BASE, OUTPUT);
  relayWrite(PIN_ACID, false); relayWrite(PIN_BASE, false);

  Serial.begin(115200); delay(300);
  pinMode(PIN_AER, OUTPUT); analogWrite(PIN_AER, 0);
  analogReadResolution(12);
  analogSetPinAttenuation(PIN_PH, ADC_11db);
  analogSetPinAttenuation(PIN_TURB, ADC_11db);

  prefs.begin("aquasync", false);
  phLow  = prefs.getFloat("lo", 6.5);
  phHigh = prefs.getFloat("hi", 8.5);
  gain   = prefs.getFloat("gain", GAIN_START);

  logMsg("AquaSync AI v2 starting. Pumps off.");

  WiFi.mode(WIFI_AP_STA);
  WiFi.softAP(AP_SSID, AP_PASS);
  logMsg("Dashboard Wi-Fi: " + String(AP_SSID) + "  ->  open http://" + WiFi.softAPIP().toString());
  if (strlen(HOTSPOT_SSID) > 0) { WiFi.begin(HOTSPOT_SSID, HOTSPOT_PASS); lastStaTry = millis(); }

  if (MDNS.begin("aquasync")) MDNS.addService("http", "tcp", 80);

  server.on("/", HTTP_GET, handleRoot);
  server.on("/api/state", HTTP_GET, handleState);
  server.on("/api/log", HTTP_GET, handleLog);
  server.on("/api/history", HTTP_GET, handleHistory);
  server.on("/api/cmd", HTTP_ANY, handleCmd);
  server.onNotFound([]() { server.send(404, "text/plain", "Not found"); });
  server.begin();

  hourStartMs = millis();
}

void loop() {
  server.handleClient();
  unsigned long now = millis();

  if (now - lastControlMs >= 200) { lastControlMs = now; controlTick(); }

  if (now - lastHistMs >= 1000) {
    lastHistMs = now;
    hist[histHead] = phNow; histHead = (histHead + 1) % HIST_N; if (histCount < HIST_N) histCount++;
  }

  if (now - lastTelemetryMs >= 1000) {           // Serial line for calibration
    lastTelemetryMs = now;
    Serial.print("pH "); Serial.print(phNow, 2);
    Serial.print(" | pH mV "); Serial.print(phMv);
    Serial.print(" | turb mV "); Serial.print(turbMv);
    Serial.print(" | load "); Serial.print(turbLoadPct, 0); Serial.print("%");
    Serial.print(" | aer PWM "); Serial.print(aerPwm);
    Serial.print(" | "); Serial.println(statusText());
  }

  // hotspot: report IP once, retry every 30 s if dropped (never mid-pulse)
  static bool staShown = false;
  if (strlen(HOTSPOT_SSID) > 0) {
    if (WiFi.status() == WL_CONNECTED) {
      if (!staShown) { staShown = true; logMsg("Joined hotspot. Dashboard also at http://" + WiFi.localIP().toString() + "  or  http://aquasync.local"); }
    } else {
      staShown = false;
      if (activePump == PUMP_NONE && now - lastStaTry > 30000) { lastStaTry = now; WiFi.begin(HOTSPOT_SSID, HOTSPOT_PASS); }
    }
  }
}
