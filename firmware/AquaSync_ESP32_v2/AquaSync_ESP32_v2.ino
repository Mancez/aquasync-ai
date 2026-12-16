/*
  ============================================================
   AquaSync AI  -  ESP32 firmware v2.2  (own web dashboard, no Blynk)
   Group 4: Muhammad Akmal Fahmi Bin Mohd Fairus, Muhammad Ikhwan Bin Azhar (IIUM)
  ============================================================
   What changed from v1:
     - Blynk removed. The ESP32 now serves its OWN dashboard.
     - It creates its own Wi-Fi network:  AquaSync-AI  (password below)
       Connect a phone/laptop to it, open  http://192.168.4.1
     - Optional: it can ALSO join your phone hotspot (fill HOTSPOT_SSID).
       Then open the IP shown in Serial Monitor, or http://aquasync.local
     - Works with NO internet. The dashboard runs on the ESP32 itself.
     - NEW v2.1: phone alarm push via the free ntfy app (only when joined
       to a hotspot with internet, and only if NTFY_TOPIC is filled in).
     - NEW v2.1: dashboard keeps 24 h history, alarm log and CSV export.
     - NEW v2.2: TEST MODE (simulated pH + turbidity, REAL pumps/aerator)
       for demos when a sensor is not ready, and pH CALIBRATION from the
       dashboard (capture 6.86 / 4.01 buffers, saved in flash, no reflash).
     - pH limits and the learned AI gain are saved in flash (kept after power off).

   Control logic is the same as v1:
     - pH kept between pH LOW and pH HIGH (default 6.5 - 8.5)
     - Pulse dosing: short pump pulse, then 10 s mixing wait
     - Adaptive dosing: learns "pH change per second of pumping"
     - Aerator speed follows turbidity: dirty = fast, clear = slow
     - Fault detection: 3 pulses with no pH response = stop + alarm
     - Safety: emergency stop, hourly dose limit, sensor checks
     - No turbidity signal: aerator holds a safe fixed 100%

   Libraries: NONE to install. Uses only the ESP32 core
              (WiFi, WebServer, ESPmDNS, Preferences, HTTPClient).
   Board:     ESP32 Dev Module (esp32 by Espressif)
  ============================================================
*/

#include <WiFi.h>
#include <WebServer.h>
#include <ESPmDNS.h>
#include <Preferences.h>
#include <WiFiClientSecure.h>
#include <HTTPClient.h>

// ---------- 1. WI-FI ----------
// The ESP32's own network (always on). Password must be 8+ characters.
const char* AP_SSID = "AquaSync-AI";
const char* AP_PASS = "CHANGE-ME-123";   // set your own (8+ characters) before uploading

// Optional: also join your phone hotspot (2.4 GHz). Leave "" to skip.
const char* HOTSPOT_SSID = "";
const char* HOTSPOT_PASS = "";

// Optional: phone alarms with the free "ntfy" app (Android/iPhone).
// 1) Install ntfy, tap +, subscribe to a private topic name (e.g. the one
//    shown in the dashboard's "Phone alerts" card).  2) Paste it here.
// Alarms are sent only while the ESP32 is joined to a hotspot with internet.
const char* NTFY_TOPIC = "";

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
// (Calibrating from the dashboard overrides these two and saves to flash.)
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
const int   AER_MIN_PCT        = 90;   // pump stalls below ~75%, works well from 90% (tested 16 Dec)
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

// ---------- test mode: simulated tank, REAL pumps + aerator ----------
const bool  TEST_MODE_AT_BOOT = false;   // true = start in test mode
const float SIM_PH_PER_S      = 0.20;    // simulated pH change per second of pumping
bool  testMode = TEST_MODE_AT_BOOT;
float simPh = 7.1, simTurb = 20, simTurbTarget = 20;
bool  simBaseEmpty = false;
unsigned long lastSimMs = 0;

// ---------- calibration helper: last 5 s of pH millivolts ----------
float mvWin[25]; int mvWinN = 0, mvWinI = 0;
float calDef686 = 1650, calDef401 = 1880;   // values from this file, kept for 'reset'
bool  sensorFault = false, turbFault = false;

unsigned long lastControlMs = 0, lastTelemetryMs = 0, lastHistMs = 0, lastStaTry = 0;

// phone alarm push (ntfy)
bool aWasFault = false, aWasSensor = false, aWasStop = false, aWasTurb = false, aWasLegal = false;
unsigned long legalOutSince = 0;
String pushTitle = "", pushMsg = ""; int pushPrio = 4; bool pushPending = false;
unsigned long lastPushMs = 0;

WebServer server(80);
Preferences prefs;

// ---------- dashboard page (served at http://192.168.4.1) ----------
const char DASHBOARD_HTML[] PROGMEM = R"rawliteral(<!doctype html>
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

#alarmBar{display:none;margin:14px 22px 0;padding:12px 16px;border-radius:10px;background:#3a1110;border:1px solid var(--red);color:#FFD9D6;align-items:center;gap:14px;flex-wrap:wrap}
#alarmBar.on{display:flex}#alarmBar b{color:#fff;font-size:15px}#alarmBar .sp{flex:1}
#alarmBar.blink{animation:blk 1s steps(2) infinite}@keyframes blk{50%{border-color:transparent}}
.seg{display:inline-flex;border:1px solid var(--line);border-radius:8px;overflow:hidden}.seg button{border:0;border-radius:0;min-height:34px;padding:6px 12px;font-size:12px}
.hhead{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap}
#hchart{height:300px;cursor:crosshair}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:10px;margin-top:12px}
.stat{border:1px solid var(--line);border-radius:8px;padding:10px 12px}.stat b{display:block;font-size:22px;margin-top:4px}
#hover{font-size:12px;color:var(--mut);min-height:18px;margin-top:6px}
.alist{margin-top:10px;max-height:300px;overflow:auto;font-size:12.5px}
.arow{display:grid;grid-template-columns:118px 1fr auto;gap:10px;padding:8px 0;border-bottom:1px solid rgba(127,179,196,.1);align-items:start}
.sev{font-size:10.5px;letter-spacing:1px;padding:2px 7px;border-radius:5px;font-weight:700;white-space:nowrap}
.sev.crit{background:rgba(240,96,90,.18);color:var(--red)}.sev.warn{background:rgba(242,180,90,.16);color:var(--amb)}
.arow .clr{color:var(--mut);font-size:11.5px}.arow.act{background:rgba(240,96,90,.06)}
input[type=text]{font:inherit;padding:9px 10px;border-radius:8px;border:1px solid var(--line);background:#06202C;color:var(--ink);flex:1;min-width:160px}
.tog{display:flex;align-items:center;gap:8px;font-size:13px;color:var(--ink);cursor:pointer}.tog input{width:18px;height:18px;accent-color:var(--mint)}
.note{font-size:12.5px;color:var(--mut);line-height:1.55;margin-top:10px}.note a{color:var(--cyan)}
.small{min-height:36px;padding:7px 11px;font-size:13px}
footer{padding:6px 22px 22px;color:var(--mut);font-size:12px;text-align:center}
@media (max-width:1100px){.c3{grid-column:span 6}.c4,.c5,.c7,.c8{grid-column:span 12}.c6{grid-column:span 12}}
@media (max-width:620px){.c3{grid-column:span 12}.big{font-size:42px}header{flex-wrap:wrap}.hr .clk{display:none}}
</style></head><body>
<header>
 <div class="brand"><svg width="30" height="36" viewBox="0 0 100 124" aria-hidden="true"><path d="M50 2 C63 21 92 50 92 80 A42 42 0 0 1 8 80 C8 50 37 21 50 2 Z" fill="#13A0C6"/><path d="M19 80 C28 67 37 67 46 80 C55 93.5 63.5 94 70.9 81.3" fill="none" stroke="#fff" stroke-width="7.5" stroke-linecap="round"/><circle cx="75.2" cy="73.6" r="6.2" fill="none" stroke="#fff" stroke-width="5"/></svg>
 <div><b>AQUASYNC <span>AI</span></b><br><small class="mono">CONTROL DASHBOARD · GROUP 4</small></div></div>
 <div class="hr mono"><span class="clk" id="clk">--:--:--</span><span class="pill" id="conn"><i></i><span id="connT">CONNECTING</span></span></div>
</header>
<div id="banner" class="mono">DEMO MODE · simulated factory tank with 24 h of simulated history. Connect to the "AquaSync-AI" Wi-Fi and open 192.168.4.1 for the real controller.</div>
<div id="alarmBar" class="mono"><span style="font-size:20px">⚠</span><div><b id="abT">ALARM</b><div id="abM"></div></div><span class="sp"></span><button class="small" id="abMute">Silence</button></div>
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
 <section class="card c8"><div class="hhead"><p class="lab mono">History · pH (line) and turbidity (shaded) <span id="hsrc"></span></p>
  <div class="seg mono"><button data-h="1">1 h</button><button data-h="6">6 h</button><button data-h="24" class="sel">24 h</button></div></div>
  <canvas id="hchart" width="1400" height="360"></canvas><div id="hover" class="mono">Hover or tap the chart to read a value.</div>
  <div class="stats mono"><div class="stat"><span class="lab">In target band</span><b id="stBand">--</b></div><div class="stat"><span class="lab">Within legal limit</span><b id="stLegal">--</b></div><div class="stat"><span class="lab">Alarms</span><b id="stAl">--</b></div><div class="stat"><span class="lab">Acid used</span><b id="stAcid">--</b></div><div class="stat"><span class="lab">Base used</span><b id="stBase">--</b></div><div class="stat"><span class="lab">Avg aerator</span><b id="stAer">--</b></div></div>
  <div class="row"><button class="small" id="csvH">Download history (CSV)</button><button class="small" id="csvA">Download alarms (CSV)</button><button class="small" id="clrH">Clear saved history</button></div></section>
 <section class="card c4"><p class="lab mono">Phone alerts</p>
  <label class="tog" style="margin-top:12px"><input type="checkbox" id="pushOn"> Send alarms to my phone (ntfy)</label>
  <div class="row"><input type="text" id="topic" class="mono" spellcheck="false" aria-label="ntfy topic"><button class="small" id="topicNew">New</button></div>
  <div class="row"><button class="small" id="pushTest">Send test alert</button><button class="small" id="notifOn">Alerts on this screen</button></div>
  <p class="note"><b style="color:var(--ink)">Set up once:</b> install the free <b>ntfy</b> app (Android / iPhone), tap <b>+</b>, and subscribe to the topic above (server <span class="mono">ntfy.sh</span>). Or open <a id="topicLink" target="_blank" rel="noopener">this link</a> on your phone. Keep the topic private: anyone who knows it can read your alerts.</p>
  <p class="note" id="pushStat"></p></section>
 <section class="card c8"><p class="lab mono">Alarm history</p><div id="alist" class="alist mono"></div></section>
 <section class="card c4"><p class="lab mono">Demo scenarios</p>
  <p class="note" id="scNote">Trigger a real-world problem and watch the controller react and alert your phone.</p>
  <div class="ctrls"><button class="small" id="testBtn">Test mode: OFF</button></div>
  <div class="ctrls"><button class="small" data-sc="spill">Strong acid spill</button><button class="small" data-sc="empty">Base tank runs empty</button><button class="small" data-sc="probe">pH probe failure</button><button class="small" data-sc="refill">Refill tank &amp; reset</button></div></section>
 <section class="card c12"><p class="lab mono">pH sensor &amp; calibration</p>
  <div class="stats mono"><div class="stat"><span class="lab">Probe signal</span><b id="cMv">--</b></div><div class="stat"><span class="lab">Stability (5 s)</span><b id="cStab">--</b></div><div class="stat"><span class="lab">pH 6.86 point</span><b id="c7">--</b></div><div class="stat"><span class="lab">pH 4.01 point</span><b id="c4">--</b></div><div class="stat"><span class="lab">Buffer gap</span><b id="cGap">--</b></div></div>
  <div class="row"><button class="small" data-cal="7">Capture pH 6.86</button><button class="small" data-cal="4">Capture pH 4.01</button><button class="small" data-cal="9">Check with pH 9.18</button><button class="small" data-cal="reset">Reset to code values</button></div>
  <p class="note" id="calNote">Put the probe in the buffer, wait until Stability says STABLE, then press Capture. Rinse with distilled water between buffers. A healthy probe gives a buffer gap of 100–700 mV. Results appear in the event log and are saved on the ESP32.</p></section>
</main>
<footer class="mono">AquaSync AI · ESP32 controller · AIMS 2026 · Group 4 · alarms can reach your phone via ntfy</footer>
<script>
const $=id=>document.getElementById(id);
const LS={get(k,d){try{const v=localStorage.getItem(k);return v===null?d:JSON.parse(v)}catch(e){return d}},set(k,v){try{localStorage.setItem(k,JSON.stringify(v))}catch(e){}}};
let mode='connecting',S=null,hist=[],logId=0,fails=0,boot=Date.now();
let H=[],ALM=[],hRange=24,lastSample=0;            // H: history samples, ALM: alarm records
const LEGAL_LO=5.5,LEGAL_HI=9.0,LEGAL_HOLD=60e3,SAMPLE_MS=30e3,KEEP_MS=24*3600e3;
const fmtT=t=>{const d=new Date(t);return d.toLocaleTimeString([], {hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false})};
const fmtD=t=>{const d=new Date(t);return d.toLocaleDateString([], {day:'2-digit',month:'short'})+' '+fmtT(t)};

// ---------- simulator: same control logic as the firmware, on a virtual clock ----------
function makeSim(startT){let vt=startT,t0=startT;
 let ph=7.1,turb=25,turbT=25,auto=true,estop=false,fault=false,faultMsg='',lo=6.5,hi=8.5,gain=0.30,st='idle',pump=null,end=0,pulse=0,ph0=0,noResp=0,acid=0,base=0,pumpS=0,hourT=startT,mpwm=50,last=0,logs=[],id=0,manualEnd=0;
 let buf=1,baseEmpty=false,acidEmpty=false,probeUntil=0,fast=false,nextBatch=startT+20*60e3;
 const log=m=>{logs.push({id:++id,t:Math.floor((vt-t0)/1000),m});if(logs.length>40)logs.shift()};
 const hourOf=t=>new Date(t).getHours();
 function schedule(){if(fast){nextBatch=vt+40e3+Math.random()*25e3;return}const h=hourOf(vt),day=h>=8&&h<18;nextBatch=vt+(day?(22+Math.random()*30):(110+Math.random()*120))*60e3}
 function batch(sev){const dir=Math.random()<.55?-1:1;ph+=dir*(sev||1.3+Math.random()*1.6);ph=Math.max(2,Math.min(12,ph));turbT=18+Math.random()*65;log('New batch from the dye line: pH '+ph.toFixed(2)+'.');}
 log('Controller started. Pumps off.');
 function step(dt){vt+=dt;const now=vt;
  if(now>=nextBatch&&st==='idle'&&!pump){batch();schedule()}
  if(now-hourT>=3600e3){hourT=now;pumpS=0}
  turb+=(turbT-turb)*0.02*dt/200;turbT+=(22-turbT)*0.0004*dt/200;
  const sensorFault=now<probeUntil;
  if(pump){const dead=(pump==='base'&&baseEmpty)||(pump==='acid'&&acidEmpty);if(!dead)ph+=(pump==='base'?1:-1)*0.0396*buf*dt/200;}buf+=(1-buf)*0.00006*dt/200;
  ph+=(7.15-ph)*0.00008*dt/200+(Math.random()-.5)*0.004;
  const aer=estop?0:auto?Math.round(30+70*turb/100):mpwm;
  if(pump&&now>=end){const ran=pulse;(pump==='acid')?acid+=ran*1.5:base+=ran*1.5;pumpS+=ran;pump=null;if(st==='dosing'){st='mixing';end=now+10000}}
  if(estop||!auto||fault||sensorFault){if(pump&&!(!auto&&!estop&&now<manualEnd))pump=null;if(st!=='idle'&&(!auto||sensorFault||estop))st='idle';}
  else if(st==='mixing'&&now>=end){const moved=last==='base'?ph-ph0:ph0-ph;if(moved<0.05){noResp++;log('pH moved only '+moved.toFixed(2)+' after pulse ('+noResp+'/3 with no response).');if(noResp>=3){fault=true;faultMsg='pH not responding to '+last+'. Check chemical tank and tubing.';log('FAULT: '+faultMsg+' Dosing stopped, operator alerted.')}}else{noResp=0;gain=Math.max(0.02,Math.min(3,0.7*gain+0.3*moved/pulse));log('Response '+moved.toFixed(2)+' pH in '+pulse.toFixed(1)+' s. Learned gain now '+gain.toFixed(2)+' pH/s.')}st='idle'}
  else if(st==='idle'&&(ph<lo||ph>hi)){if(pumpS>=90){fault=true;faultMsg='Hourly dose limit reached.';log('FAULT: Hourly dose limit reached. Dosing stopped, operator alerted.')}else{const err=Math.abs((lo+hi)/2-ph);pulse=Math.max(0.4,Math.min(3,err/gain*0.6));last=pump=ph<lo?'base':'acid';ph0=ph;end=now+pulse*1000;st='dosing';log('pH '+ph.toFixed(2)+(pump==='base'?' below '+lo.toFixed(1)+'. Base':' above '+hi.toFixed(1)+'. Acid')+' pulse '+pulse.toFixed(1)+' s.')}}
  const status=estop?'EMERGENCY STOP':sensorFault?'FAULT: check pH probe':fault?'FAULT: '+faultMsg:!auto?'Manual mode':st==='dosing'?'Dosing '+pump+' '+pulse.toFixed(1)+' s':st==='mixing'?'Mixing, checking response':ph<lo?'pH low':ph>hi?'pH high':'pH in band';
  return {ph:sensorFault?0:ph,phMv:sensorFault?0:Math.round(1650-(ph-6.86)*80.7),turb:Math.round(turb),turbMv:Math.round(2800-turb*18),aerPct:aer,acid:pump==='acid',base:pump==='base',state:st,status,auto,estop,fault,faultMsg,sensorFault,turbFault:false,phLow:lo,phHigh:hi,gain,noResp,noRespLimit:3,pumpS,pumpLimit:90,acidMl:acid,baseMl:base,lastPulse:pulse,nextPulse:(ph<lo||ph>hi)?Math.max(0.4,Math.min(3,Math.abs((lo+hi)/2-ph)/gain*0.6)):0,uptime:Math.floor((now-t0)/1000),logId:id,t:now}}
 const api={step,log:since=>logs.filter(l=>l.id>since),get t(){return vt},setFast(f){fast=f;schedule()},
  hold(){nextBatch=Math.max(nextBatch,vt+150e3)},
  ev:{spill(){ph=2.3;turbT=88;buf=0.3;log('Strong acid spill entered the tank: pH '+ph.toFixed(2)+'.')},empty(){baseEmpty=true;ph=Math.min(ph,4.6);log('New acidic batch arrived (pH '+ph.toFixed(2)+'). Base tank is empty.')},probe(ms){probeUntil=vt+(ms||60e3);log('pH probe signal lost.')},probeOff(){probeUntil=0},refill(){baseEmpty=acidEmpty=false;if(fault){fault=false;noResp=0;log('Operator refilled the chemical tank and acknowledged the fault.')}else log('Chemical tanks refilled.')},estop(on){estop=on;if(on)pump=null;log(on?'EMERGENCY STOP pressed (maintenance check).':'Emergency stop released.')}},
  cmd(q){const p=new URLSearchParams(q);
  if(p.has('mode')){const a=p.get('mode')==='auto';if(a&&!auto&&fault){fault=false;noResp=0;log('Operator acknowledged fault. Dosing re-enabled.')}auto=a;log(auto?'Automatic control on.':'Manual mode. Pumps held off.')}
  if(p.has('estop'))api.ev.estop(p.get('estop')==='1');
  if(p.has('ack')){fault=false;noResp=0;log('Operator acknowledged fault. Dosing re-enabled.')}
  if(p.has('low'))lo=+p.get('low');if(p.has('high'))hi=+p.get('high');if(p.has('low')||p.has('high'))log('pH limits set to '+lo.toFixed(1)+' to '+hi.toFixed(1)+'.');
  if(p.has('aer'))mpwm=+p.get('aer');
  if(p.has('dose')&&!auto&&!estop){pulse=+p.get('s')||1;pump=p.get('dose');end=vt+pulse*1000;manualEnd=end;log('Manual '+pump+' dose '+pulse.toFixed(1)+' s.')}
  return null}};
 return api}

// ---------- alarm detector (shared by live and demo) ----------
function makeDetector(onRaise){const act={};let legalSince=0;
 function upd(key,on,t,sev,msg){if(on&&!act[key]){const a={id:t+'-'+key,t,key,sev,msg,cleared:null};act[key]=a;ALM.push(a);onRaise(a)}else if(!on&&act[key]){act[key].cleared=t;delete act[key]}}
 return {check(s,t){upd('estop',s.estop,t,'crit','Emergency stop pressed');
  upd('probe',s.sensorFault,t,'crit','pH probe fault: dosing blocked');
  upd('fault',s.fault&&!s.sensorFault,t,'crit','FAULT: '+(s.faultMsg||'controller fault'));
  upd('turb',!!s.turbFault,t,'warn','Turbidity sensor lost: aerator fixed at 100%');
  const out=!s.sensorFault&&(s.ph<LEGAL_LO||s.ph>LEGAL_HI);if(out){if(!legalSince)legalSince=t}else legalSince=0;
  upd('legal',out&&t-legalSince>=LEGAL_HOLD,t,'warn','Tank pH '+s.ph.toFixed(1)+' outside legal limit (5.5–9.0) for over 1 min');},active:()=>Object.values(act)}}

// ---------- notifications ----------
let topic=LS.get('aqs_topic',null);if(!topic){topic='aquasync-'+Math.random().toString(36).slice(2,8)+Math.random().toString(36).slice(2,8);LS.set('aqs_topic',topic)}
(()=>{try{const q=new URLSearchParams(location.search),tp=(q.get('topic')||'').replace(/[^A-Za-z0-9_-]/g,'').slice(0,64);if(tp.length>=6){topic=tp;LS.set('aqs_topic',tp)}if(q.get('alerts')==='1')LS.set('aqs_push',true)}catch(e){}})();
let pushOn=LS.get('aqs_push',false),muted=false,lastPush={},audioCtx=null;
function beep(){if(muted)return;try{audioCtx=audioCtx||new (window.AudioContext||window.webkitAudioContext)();const o=audioCtx.createOscillator(),g=audioCtx.createGain();o.type='square';o.frequency.value=880;g.gain.value=0.05;o.connect(g);g.connect(audioCtx.destination);o.start();o.stop(audioCtx.currentTime+0.25)}catch(e){}}
async function pushPhone(title,msg,prio,tags){if(!pushOn||!topic)return false;try{await fetch('https://ntfy.sh/',{method:'POST',body:JSON.stringify({topic,title,message:msg,priority:prio||4,tags:tags||['rotating_light'],click:location.href.split('#')[0]})});$('pushStat').textContent='Last alert sent '+fmtT(Date.now())+'.';return true}catch(e){$('pushStat').textContent='Could not reach ntfy.sh (no internet on this device?).';return false}}
function raised(a){if(Date.now()-a.t>60e3)return;          // history replay: no alerts
 beep();const ttl=(a.sev==='crit'?'AquaSync ALARM':'AquaSync warning')+(mode==='demo'?' (demo)':'');
 if(!lastPush[a.key]||Date.now()-lastPush[a.key]>60e3){lastPush[a.key]=Date.now();pushPhone(ttl,a.msg+' · '+fmtT(a.t),a.sev==='crit'?5:4,a.sev==='crit'?['rotating_light']:['warning'])}
 try{if('Notification' in window&&Notification.permission==='granted')new Notification(ttl,{body:a.msg})}catch(e){}
 if(navigator.vibrate)try{navigator.vibrate([200,100,200])}catch(e){}}
const DET=makeDetector(raised);

// ---------- demo: build 24 h of history, then run live ----------
let SIM=null;
function buildDemo(){const now=Date.now(),start=now-KEEP_MS;SIM=makeSim(start);
 const inc=[[now-19.2*3600e3,()=>SIM.ev.empty()],[now-19.0*3600e3,()=>SIM.ev.refill()],[now-9.5*3600e3,()=>SIM.ev.probe(150e3)],[now-5.2*3600e3,()=>SIM.ev.spill()],[now-2.1*3600e3,()=>SIM.ev.estop(true)],[now-2.08*3600e3,()=>SIM.ev.estop(false)]];
 let k=0,s,nextS=start,nextC=start;H=[];ALM=[];
 while(SIM.t<now-200){s=SIM.step(200);const t=s.t;
  while(k<inc.length&&t>=inc[k][0]){inc[k][1]();k++}
  if(t>=nextC){DET.check(s,t);nextC=t+1000}
  if(t>=nextS){H.push(sample(s,t));nextS=t+SAMPLE_MS}}
 SIM.setFast(true);lastSample=now;boot=start}
function sample(s,t){return {t,ph:s.sensorFault?null:+s.ph.toFixed(2),turb:s.turb,aer:s.aerPct,acid:+s.acidMl.toFixed(1),base:+s.baseMl.toFixed(1),lo:s.phLow,hi:s.phHigh,flt:(s.fault||s.sensorFault||s.estop)?1:0}}

// ---------- transport ----------
async function api(path){if(mode==='demo'){if(path.startsWith('/api/state'))return SIM.cur;if(path.startsWith('/api/log'))return SIM.log(+(new URLSearchParams(path.split('?')[1]).get('since')||0));if(path.startsWith('/api/history'))return {ph:[]};if(path.startsWith('/api/cmd')){SIM.cmd(path.split('?')[1]||'');return SIM.cur}}
 const r=await fetch(path,{cache:'no-store'});if(!r.ok)throw new Error(r.status);return r.json()}
const BANNER_DEMO=$('banner').textContent;
function setConn(m){const c=$('conn');c.className='pill '+(m==='live'?'live':m==='demo'?'demo':'off');$('connT').textContent=m==='live'?'LIVE · ESP32':m==='demo'?'DEMO':'OFFLINE';$('banner').style.display=m==='demo'?'block':'none';
 $('hsrc').textContent=m==='demo'?'· simulated':m==='live'?'· saved on this device':'';
 liveCtl()}
function liveCtl(){const m=mode,t=!!(S&&S.test);
 document.querySelectorAll('[data-sc]').forEach(b=>b.disabled=m==='demo'?false:!(m==='live'&&t&&b.dataset.sc!=='probe'));
 $('testBtn').disabled=m!=='live';$('testBtn').textContent=m!=='live'?'Test mode (on the ESP32 only)':t?'Test mode: ON · tap to use real sensors':'Test mode: OFF · tap to simulate pH';$('testBtn').classList.toggle('sel',t);
 $('scNote').textContent=m==='demo'?'Trigger a real-world problem and watch the controller react and alert your phone.':t?'TEST MODE: pH and turbidity are simulated, the pumps and aerator are real. Trigger a scenario and watch the real hardware respond.':'Turn on Test mode to run these scenarios on the real pumps and aerator with a simulated pH (useful if a sensor is not ready).';
 if(m==='live'){$('banner').style.display=t?'block':'none';$('banner').textContent='TEST MODE · simulated pH and turbidity · real pumps and aerator';$('connT').textContent=t?'LIVE · TEST MODE':'LIVE · ESP32'}else if(m==='demo'){$('banner').textContent=BANNER_DEMO}
 const calOk=m==='live'&&!t;document.querySelectorAll('[data-cal]').forEach(b=>b.disabled=!calOk);
 if(S&&m==='live'){const st=S.mvSpan;$('cMv').textContent=(S.mvAvg??'--')+' mV';$('cStab').textContent=(S.mvN<25)?'collecting':st<=8?'STABLE':'settling ('+st+' mV)';$('cStab').style.color=(S.mvN>=25&&st<=8)?'var(--mint)':'var(--amb)';$('c7').textContent=(S.cal686??'--')+' mV';$('c4').textContent=(S.cal401??'--')+' mV';const g=Math.abs((S.cal401||0)-(S.cal686||0));$('cGap').textContent=g+' mV';$('cGap').style.color=(g>=100&&g<=700)?'var(--mint)':'var(--amb)'}
 else if(m==='demo'){['cMv','cStab','c7','c4','cGap'].forEach(i=>$(i).textContent='--');$('calNote').textContent='Calibration works on the real controller: join the AquaSync-AI Wi-Fi and open 192.168.4.1. Put the probe in each buffer, wait for STABLE, then press Capture.'}}
function startDemo(){mode='demo';buildDemo();SIM.cur=SIM.step(0);setInterval(()=>{SIM.cur=SIM.step(200)},200);setConn('demo');renderAlarms();drawH()}
async function poll(){try{const s=await api('/api/state');fails=0;
 if(mode==='connecting'){mode='live';H=LS.get('aqs_hist',[]).filter(x=>Date.now()-x.t<KEEP_MS);ALM=LS.get('aqs_alm',[]).filter(x=>Date.now()-x.t<KEEP_MS);try{const h=await api('/api/history');hist=(h.ph||[]).map(v=>({ph:v}))}catch(e){}}
 setConn(mode);S=s;if(mode==='live')boot=Date.now()-s.uptime*1000;render(s);liveCtl();hist.push({ph:s.sensorFault?null:s.ph});if(hist.length>300)hist.shift();draw();
 const now=Date.now();DET.check(s,now);
 if(now-lastSample>=SAMPLE_MS){lastSample=now;H.push(sample(s,now));while(H.length&&now-H[0].t>KEEP_MS)H.shift();if(mode==='live'){LS.set('aqs_hist',H);LS.set('aqs_alm',ALM.slice(-300))}drawH()}
 renderAlarms();if(s.logId>logId)loadLog()}
 catch(e){fails++;if(mode==='connecting'&&fails>=2){startDemo()}else if(mode==='live'&&fails>=3)setConn('off')}}
async function loadLog(){try{const L=await api('/api/log?since='+logId);const box=$('log');L.forEach(l=>{const d=document.createElement('div');if(/FAULT|EMERGENCY|lost|empty|spill/.test(l.m))d.className='flt';const b=document.createElement('b');b.textContent=fmtT(boot+l.t*1000);d.appendChild(b);d.appendChild(document.createTextNode(l.m));box.prepend(d);logId=Math.max(logId,l.id)});while(box.children.length>60)box.lastChild.remove()}catch(e){}}

// ---------- render live cards ----------
function render(s){$('ph').textContent=s.sensorFault?'--':s.ph.toFixed(2);$('needle').style.left=(s.ph/14*100)+'%';$('band').style.left=(s.phLow/14*100)+'%';$('band').style.width=((s.phHigh-s.phLow)/14*100)+'%';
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
 $('clk').textContent=fmtT(Date.now())}
function draw(){const c=$('chart'),x=c.getContext('2d'),W=c.width,Hh=c.height,L=44,R=10,T=10,B=26;x.clearRect(0,0,W,Hh);
 const Y=p=>T+(14-p)/14*(Hh-T-B),X=i=>L+i/(299)*(W-L-R);x.font='14px ui-monospace,monospace';x.fillStyle='#86A6B4';
 for(let p=0;p<=14;p+=2){x.strokeStyle='rgba(127,179,196,.12)';x.beginPath();x.moveTo(L,Y(p));x.lineTo(W-R,Y(p));x.stroke();x.fillText(p,12,Y(p)+5)}
 if(S){x.fillStyle='rgba(95,224,188,.14)';x.fillRect(L,Y(S.phHigh),W-L-R,Y(S.phLow)-Y(S.phHigh));x.strokeStyle='rgba(95,224,188,.6)';x.setLineDash([6,5]);x.strokeRect(L,Y(S.phHigh),W-L-R,Y(S.phLow)-Y(S.phHigh));x.setLineDash([])}
 if(hist.length>1){const off=300-hist.length;x.strokeStyle='#EAF4F8';x.lineWidth=2.5;x.beginPath();let pen=false;hist.forEach((h,i)=>{if(h.ph===null){pen=false;return}const px=X(i+off),py=Y(h.ph);pen?x.lineTo(px,py):x.moveTo(px,py);pen=true});x.stroke();x.lineWidth=1;const lst=hist[hist.length-1];if(lst.ph!==null){x.fillStyle='#5FE0BC';x.beginPath();x.arc(X(299),Y(lst.ph),5,0,7);x.fill()}}
 x.fillStyle='#86A6B4';x.fillText('last 5 min',W-R-90,Hh-6)}

// ---------- history chart ----------
let hGeo=null;
function inRange(){const t0=Date.now()-hRange*3600e3;return H.filter(p=>p.t>=t0)}
function drawH(){const c=$('hchart'),x=c.getContext('2d'),W=c.width,Hh=c.height,L=48,R=48,T=12,B=30;x.clearRect(0,0,W,Hh);
 const now=Date.now(),t0=now-hRange*3600e3,P=inRange(),Xt=t=>L+(t-t0)/(now-t0)*(W-L-R),Y=p=>T+(14-p)/14*(Hh-T-B),Yt=v=>Hh-B-v/100*(Hh-T-B);hGeo={L,R,W,t0,now,P};
 x.font='15px ui-monospace,monospace';
 for(let p=0;p<=14;p+=2){x.strokeStyle='rgba(127,179,196,.12)';x.beginPath();x.moveTo(L,Y(p));x.lineTo(W-R,Y(p));x.stroke();x.fillStyle='#86A6B4';x.fillText(p,14,Y(p)+5)}
 x.fillStyle='rgba(59,196,232,.7)';[0,50,100].forEach(v=>x.fillText(v+'%',W-R+6,Yt(v)+5));
 const lo=S?S.phLow:6.5,hi=S?S.phHigh:8.5;x.fillStyle='rgba(95,224,188,.12)';x.fillRect(L,Y(hi),W-L-R,Y(lo)-Y(hi));
 x.strokeStyle='rgba(242,180,90,.75)';x.setLineDash([8,6]);[LEGAL_LO,LEGAL_HI].forEach(v=>{x.beginPath();x.moveTo(L,Y(v));x.lineTo(W-R,Y(v));x.stroke()});x.setLineDash([]);
 x.fillStyle='rgba(242,180,90,.85)';x.fillText('legal 5.5',W-R-92,Y(LEGAL_LO)+18);x.fillText('legal 9.0',W-R-92,Y(LEGAL_HI)-7);
 const step=hRange<=1?600e3:hRange<=6?3600e3:3*3600e3;x.fillStyle='#86A6B4';for(let t=Math.ceil(t0/step)*step;t<now;t+=step){const px=Xt(t);x.strokeStyle='rgba(127,179,196,.08)';x.beginPath();x.moveTo(px,T);x.lineTo(px,Hh-B);x.stroke();const d=new Date(t);x.fillText(String(d.getHours()).padStart(2,'0')+':'+String(d.getMinutes()).padStart(2,'0'),px-22,Hh-8)}
 if(P.length>1){x.beginPath();x.moveTo(Xt(P[0].t),Yt(0));P.forEach(p=>x.lineTo(Xt(p.t),Yt(p.turb)));x.lineTo(Xt(P[P.length-1].t),Yt(0));x.closePath();x.fillStyle='rgba(59,196,232,.16)';x.fill();
  x.lineWidth=2.2;let prev=null;P.forEach(p=>{if(p.ph===null){prev=null;return}if(prev&&p.t-prev.t<3*SAMPLE_MS){x.strokeStyle=(p.flt||p.ph<LEGAL_LO||p.ph>LEGAL_HI)?'#F0605A':'#EAF4F8';x.beginPath();x.moveTo(Xt(prev.t),Y(prev.ph));x.lineTo(Xt(p.t),Y(p.ph));x.stroke()}prev=p});x.lineWidth=1}
 ALM.filter(a=>a.t>=t0).forEach(a=>{const px=Xt(a.t);x.strokeStyle=a.sev==='crit'?'rgba(240,96,90,.8)':'rgba(242,180,90,.8)';x.beginPath();x.moveTo(px,T);x.lineTo(px,Hh-B);x.stroke();x.fillStyle=x.strokeStyle;x.beginPath();x.moveTo(px-7,T);x.lineTo(px+7,T);x.lineTo(px,T+11);x.fill()});
 if(!P.length){x.fillStyle='#86A6B4';x.fillText('History builds up while this dashboard is open (one point every 30 s).',L+20,Hh/2)}
 const n=P.length||1,inB=P.filter(p=>p.ph!==null&&p.ph>=p.lo&&p.ph<=p.hi).length,inL=P.filter(p=>p.ph!==null&&p.ph>=LEGAL_LO&&p.ph<=LEGAL_HI&&!p.flt).length;
 $('stBand').textContent=P.length?Math.round(inB/n*100)+'%':'--';$('stLegal').textContent=P.length?Math.round(inL/n*100)+'%':'--';$('stAl').textContent=ALM.filter(a=>a.t>=t0).length;
 $('stAcid').textContent=P.length>1?Math.max(0,P[P.length-1].acid-P[0].acid).toFixed(0)+' mL':'--';$('stBase').textContent=P.length>1?Math.max(0,P[P.length-1].base-P[0].base).toFixed(0)+' mL':'--';
 $('stAer').textContent=P.length?Math.round(P.reduce((a,p)=>a+p.aer,0)/n)+'%':'--'}
function hoverAt(ev){if(!hGeo||!hGeo.P.length)return;const c=$('hchart'),r=c.getBoundingClientRect(),cx=(ev.clientX-r.left)/r.width*hGeo.W;const t=hGeo.t0+(cx-hGeo.L)/(hGeo.W-hGeo.L-hGeo.R)*(hGeo.now-hGeo.t0);let b=hGeo.P[0];hGeo.P.forEach(p=>{if(Math.abs(p.t-t)<Math.abs(b.t-t))b=p});$('hover').textContent=fmtD(b.t)+' · pH '+(b.ph===null?'-- (probe fault)':b.ph.toFixed(2))+' · turbidity '+b.turb+'% · aerator '+b.aer+'%'+(b.flt?' · FAULT/STOP':'')}
$('hchart').addEventListener('mousemove',hoverAt);$('hchart').addEventListener('click',hoverAt);
document.querySelectorAll('[data-h]').forEach(b=>b.onclick=()=>{hRange=+b.dataset.h;document.querySelectorAll('[data-h]').forEach(o=>o.classList.toggle('sel',o===b));drawH()});

// ---------- alarm list + banner ----------
function renderAlarms(){const box=$('alist'),list=ALM.slice(-80).reverse();box.innerHTML='';
 if(!list.length){box.innerHTML='<div class="note">No alarms in the last 24 hours.</div>'}
 list.forEach(a=>{const d=document.createElement('div');d.className='arow'+(a.cleared?'':' act');const dur=a.cleared?Math.max(1,Math.round((a.cleared-a.t)/60e3))+' min':'ACTIVE';
  d.innerHTML='<span>'+fmtD(a.t)+'</span><span><span class="sev '+a.sev+'">'+(a.sev==='crit'?'ALARM':'WARN')+'</span> </span><span class="clr">'+dur+'</span>';d.children[1].appendChild(document.createTextNode(a.msg));box.appendChild(d)});
 const act=DET.active(),bar=$('alarmBar');if(act.length){const a=act.sort((p,q)=>(p.sev==='crit'?0:1)-(q.sev==='crit'?0:1))[0];bar.className='mono on'+(muted?'':' blink');$('abT').textContent=(a.sev==='crit'?'ALARM':'WARNING')+(act.length>1?' (+'+(act.length-1)+' more)':'');$('abM').textContent=a.msg+' · since '+fmtT(a.t)}else{bar.className='mono';muted=false}}
$('abMute').onclick=()=>{muted=true;$('alarmBar').classList.remove('blink')};

// ---------- CSV ----------
function dl(name,rows){const csv=rows.map(r=>r.map(v=>{v=String(v);return /[",\n]/.test(v)?'"'+v.replace(/"/g,'""')+'"':v}).join(',')).join('\n');const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([csv],{type:'text/csv'}));a.download=name;document.body.appendChild(a);a.click();setTimeout(()=>{URL.revokeObjectURL(a.href);a.remove()},500)}
const iso=t=>{const d=new Date(t),z=n=>String(n).padStart(2,'0');return d.getFullYear()+'-'+z(d.getMonth()+1)+'-'+z(d.getDate())+' '+z(d.getHours())+':'+z(d.getMinutes())+':'+z(d.getSeconds())};
$('csvH').onclick=()=>dl('aquasync_history'+(mode==='demo'?'_demo':'')+'.csv',[['time','ph','turbidity_pct','aerator_pct','acid_ml_total','base_ml_total','band_low','band_high','fault_or_stop']].concat(H.map(p=>[iso(p.t),p.ph,p.turb,p.aer,p.acid,p.base,p.lo,p.hi,p.flt])));
$('csvA').onclick=()=>dl('aquasync_alarms'+(mode==='demo'?'_demo':'')+'.csv',[['raised','severity','message','cleared','minutes']].concat(ALM.map(a=>[iso(a.t),a.sev,a.msg,a.cleared?iso(a.cleared):'active',a.cleared?((a.cleared-a.t)/60e3).toFixed(1):''])));
$('clrH').onclick=()=>{if(mode==='demo'){buildDemo();SIM.cur=SIM.step(0);logId=0;$('log').innerHTML=''}else{H=[];ALM=ALM.filter(a=>!a.cleared);LS.set('aqs_hist',[]);LS.set('aqs_alm',ALM)}renderAlarms();drawH()};

// ---------- phone alert settings ----------
function showTopic(){$('topic').value=topic;$('topicLink').href='https://ntfy.sh/'+encodeURIComponent(topic);$('topicLink').textContent='ntfy.sh/'+topic;$('pushOn').checked=pushOn}
showTopic();$('pushStat').textContent=pushOn?'Phone alerts ON → ntfy.sh/'+topic:'Phone alerts are OFF on this browser.';
$('topic').onchange=e=>{const v=e.target.value.trim().replace(/[^A-Za-z0-9_-]/g,'').slice(0,64);if(v.length>=6){topic=v;LS.set('aqs_topic',topic)}showTopic()};
$('topicNew').onclick=()=>{topic='aquasync-'+Math.random().toString(36).slice(2,8)+Math.random().toString(36).slice(2,8);LS.set('aqs_topic',topic);showTopic()};
$('pushOn').onchange=e=>{pushOn=e.target.checked;LS.set('aqs_push',pushOn);$('pushStat').textContent=pushOn?'Phone alerts on. Alarms will be sent to ntfy.sh/'+topic+'.':'Phone alerts off.'};
$('pushTest').onclick=async()=>{const was=pushOn;pushOn=true;const ok=await pushPhone('AquaSync test alert','If you can read this, alarms will reach your phone. pH now '+(S?S.ph.toFixed(2):'--')+'.',3,['white_check_mark']);pushOn=was;if(ok)$('pushStat').textContent='Test sent to ntfy.sh/'+topic+' at '+fmtT(Date.now())+'. Check your phone.'};
$('notifOn').onclick=async()=>{try{audioCtx=audioCtx||new (window.AudioContext||window.webkitAudioContext)()}catch(e){}if(!('Notification' in window)){$('pushStat').textContent='This browser cannot show notifications. Use the ntfy app instead.';return}const p=await Notification.requestPermission();$('pushStat').textContent=p==='granted'?'This screen will show alarm pop-ups and beep.':'Pop-ups were not allowed on this screen.'};
$('testBtn').onclick=()=>{if(mode==='live')cmd('test='+(S&&S.test?0:1))};
document.querySelectorAll('[data-cal]').forEach(b=>b.onclick=()=>{if(mode==='live')cmd('cal='+b.dataset.cal)});
document.querySelectorAll('[data-sc]').forEach(b=>b.onclick=()=>{const k=b.dataset.sc;
 if(mode==='live'){const map={spill:'acid',empty:'empty',refill:'refill'};if(!(S&&S.test)||!map[k])return;
  if(pushOn&&k!=='refill')pushPhone('AquaSync ALARM (test mode)',(k==='spill'?'Acidic batch arrived: pH 4.2. Dosing base now.':'Acidic batch arrived and base tank looks empty. Watching the pH response.')+' · '+fmtT(Date.now()),5,['rotating_light']);cmd('sim='+map[k]);return}
 if(mode!=='demo')return;SIM.hold();const MSG={spill:['AquaSync ALARM (demo)','Strong acid spill detected: tank pH 2.3. Dosing base now.',5],empty:['AquaSync ALARM (demo)','Acidic batch arrived and base tank looks empty. Watching the pH response.',5],probe:['AquaSync ALARM (demo)','pH probe signal lost: dosing blocked.',5]};if(MSG[k]){if(!pushOn)$('pushStat').textContent='Phone alerts are OFF on this browser. Tick "Send alarms to my phone" first.';else pushPhone(MSG[k][0],MSG[k][1]+' · '+fmtT(Date.now()),MSG[k][2],['rotating_light']);beep()}
 if(k==='spill')SIM.ev.spill();if(k==='empty')SIM.ev.empty();if(k==='probe')SIM.ev.probe(45e3);if(k==='refill'){SIM.ev.refill();SIM.ev.probeOff()}setTimeout(loadLog,250)});

// ---------- controls ----------
async function cmd(q){try{const s=await api('/api/cmd?'+q);if(s&&s.ph!==undefined){S=s;render(s)}setTimeout(loadLog,150)}catch(e){alertBox('Command failed. Check the Wi-Fi connection.')}}
function alertBox(m){const d=document.createElement('div');d.className='flt';d.textContent=m;$('log').prepend(d)}
$('bAuto').onclick=()=>cmd('mode=auto');$('bMan').onclick=()=>cmd('mode=manual');$('bAck').onclick=()=>{cmd('ack=1');if(mode==='demo')SIM.ev.refill()};
$('dA1').onclick=()=>cmd('dose=acid&s=1');$('dB1').onclick=()=>cmd('dose=base&s=1');
$('aerSl').oninput=e=>{$('aerSlV').textContent=e.target.value+'%'};$('aerSl').onchange=e=>cmd('aer='+e.target.value);
$('bSet').onclick=()=>{const lo=+$('lo').value,hi=+$('hi').value;if(!(lo>=4&&hi<=10&&hi-lo>=0.5)){alertBox('Limits must be 4.0–10.0 and at least 0.5 apart.');return}cmd('low='+lo.toFixed(1)+'&high='+hi.toFixed(1))};
$('bStop').onclick=()=>cmd('estop='+(S&&S.estop?0:1));
setInterval(()=>{if(mode!=='connecting')drawH()},10000);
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
  if (turbFault && state == ST_IDLE) return "Check turbidity wiring (aerator fixed 100%)";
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
//  Test mode + calibration helpers
// ============================================================
void simStep() {
  unsigned long now = millis();
  float dt = lastSimMs ? (now - lastSimMs) / 1000.0 : 0.2; lastSimMs = now;
  if (activePump == PUMP_BASE && !simBaseEmpty) simPh += SIM_PH_PER_S * dt;
  if (activePump == PUMP_ACID)                   simPh -= SIM_PH_PER_S * dt;
  simPh += (7.15 - simPh) * 0.0005 * dt;         // tank drifts very slowly on its own
  simPh = constrain(simPh, 1.0, 13.0);
  simTurb += (simTurbTarget - simTurb) * 0.15 * dt;
  simTurbTarget += (20 - simTurbTarget) * 0.012 * dt;   // aeration slowly clears the water
}

float mvWindow(float &span) {
  if (!mvWinN) { span = 9999; return 0; }
  float lo = 1e9, hi = -1e9, s = 0;
  for (int i = 0; i < mvWinN; i++) { s += mvWin[i]; if (mvWin[i] < lo) lo = mvWin[i]; if (mvWin[i] > hi) hi = mvWin[i]; }
  span = hi - lo; return s / mvWinN;
}

String calCheck() {
  float d = fabs(PH_MV_AT_401 - PH_MV_AT_686);
  if (d < 100) return " Difference " + String(d, 0) + " mV is small: capture the other buffer, or the probe may be dry/old (soak 1 h).";
  if (d > 700) return " Difference " + String(d, 0) + " mV is unusually large: check the buffers.";
  return " Difference " + String(d, 0) + " mV: looks good.";
}

// ============================================================
//  Control loop (every 200 ms)
// ============================================================
void controlTick() {
  phMv = readMv(PIN_PH); turbMv = readMv(PIN_TURB);
  mvWin[mvWinI] = phMv; mvWinI = (mvWinI + 1) % 25; if (mvWinN < 25) mvWinN++;
  if (testMode) simStep();

  float calD = PH_MV_AT_686 - PH_MV_AT_401; if (fabs(calD) < 20) calD = (calD >= 0) ? 20 : -20;
  float rawPh = testMode ? simPh : 6.86 + (phMv - PH_MV_AT_686) * (6.86 - 4.01) / calD;
  rawPh = constrain(rawPh, 0.0, 14.0);
  if (!phReady) { phNow = rawPh; phReady = true; }
  phNow = 0.7 * phNow + 0.3 * rawPh;

  turbLoadPct = testMode ? simTurb : constrain((TURB_MV_CLEAR - turbMv) * 100.0 / (TURB_MV_CLEAR - TURB_MV_DIRTY), 0.0, 100.0);
  sensorFault = !testMode && (phMv < 300 || phMv > 3100);
  turbFault   = !testMode && (turbMv < 300);    // no turbidity signal: wiring or board power

  if (millis() - hourStartMs >= 3600000UL) { hourStartMs = millis(); pumpSecondsThisHour = 0; }

  // aerator
  if (eStop) aerPwm = 0;
  else if (autoMode && turbFault) aerPwm = map(100, 0, 100, 0, 255);   // safe fixed 100% (pump needs 75%+, best at 90%+)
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
  float span; float avg = mvWindow(span);
  j += ",\"test\":" + String(testMode ? "true" : "false");
  j += ",\"mvAvg\":" + String(avg, 0) + ",\"mvSpan\":" + String(span > 9000 ? -1 : span, 0) + ",\"mvN\":" + String(mvWinN);
  j += ",\"cal686\":" + String(PH_MV_AT_686, 0) + ",\"cal401\":" + String(PH_MV_AT_401, 0);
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
  if (server.hasArg("test")) {
    bool t = server.arg("test") == "1";
    if (t != testMode) {
      testMode = t; stopPump(); state = ST_IDLE; noResponseCount = 0; if (fault) clearFault();
      simPh = 7.1; simTurb = simTurbTarget = 20; simBaseEmpty = false; phReady = false;
      logMsg(t ? "TEST MODE ON: simulated pH and turbidity, real pumps and aerator." : "Test mode off: using the real sensors.");
    }
  }
  if (server.hasArg("sim")) {
    String s = server.arg("sim");
    if (!testMode) logMsg("Scenario refused: turn test mode on first.");
    else if (s == "acid")   { simPh = 4.2;  simTurbTarget = 78; logMsg("Test: acidic factory batch arrives (pH 4.20)."); }
    else if (s == "alkali") { simPh = 10.0; simTurbTarget = 60; logMsg("Test: alkaline batch arrives (pH 10.00)."); }
    else if (s == "empty")  { simBaseEmpty = true; if (simPh > 4.6) simPh = 4.6; simTurbTarget = 60; logMsg("Test: acidic batch arrives and the base tank is empty."); }
    else if (s == "refill") { simBaseEmpty = false; if (fault) clearFault(); logMsg("Test: chemical tanks refilled."); }
  }
  if (server.hasArg("cal")) {
    String c = server.arg("cal");
    if (testMode) logMsg("Calibration refused: turn test mode off first.");
    else if (c == "reset") {
      PH_MV_AT_686 = calDef686; PH_MV_AT_401 = calDef401; prefs.remove("c686"); prefs.remove("c401"); phReady = false;
      logMsg("pH calibration reset to the values in the code.");
    } else {
      float span; float m = mvWindow(span);
      if (mvWinN < 25)               logMsg("Calibration: still collecting readings, wait 5 s.");
      else if (span > 8)             logMsg("Calibration: reading not stable yet (moving " + String(span, 0) + " mV). Wait, then try again.");
      else if (m < 300 || m > 3050)  logMsg("Calibration: signal at the limit (" + String(m, 0) + " mV). Check wiring, or turn the BNC-side knob.");
      else if (c == "7") { PH_MV_AT_686 = m; prefs.putFloat("c686", m); phReady = false; logMsg("Captured pH 6.86 = " + String(m, 0) + " mV." + calCheck()); }
      else if (c == "4") { PH_MV_AT_401 = m; prefs.putFloat("c401", m); phReady = false; logMsg("Captured pH 4.01 = " + String(m, 0) + " mV." + calCheck()); }
      else if (c == "9") {
        float d = PH_MV_AT_686 - PH_MV_AT_401; if (fabs(d) < 20) d = 20;
        float ph = 6.86 + (m - PH_MV_AT_686) * (6.86 - 4.01) / d, e = ph - 9.18;
        logMsg("Check: pH 9.18 buffer reads " + String(ph, 2) + " (error " + String(e, 2) + "). " + (fabs(e) <= 0.2 ? "PASS." : fabs(e) <= 0.5 ? "OK for the demo." : "FAIL: redo the calibration."));
      }
    }
  }
  handleState();
}

// ============================================================
//  Phone alarms (ntfy.sh). Queued, then sent only when no pump is running,
//  so a slow network can never stretch a dosing pulse.
// ============================================================
void queuePush(const String &title, const String &msg, int prio) {
  if (strlen(NTFY_TOPIC) == 0) return;
  if (pushPending && pushPrio > prio) return;      // keep the more urgent one
  pushTitle = testMode ? title + " (test mode)" : title; pushMsg = msg; pushPrio = prio; pushPending = true;
}

void checkAlarms() {
  bool legalOut = !sensorFault && (phNow < 5.5 || phNow > 9.0);
  if (legalOut) { if (!legalOutSince) legalOutSince = millis(); } else legalOutSince = 0;
  bool legal = legalOut && millis() - legalOutSince > 60000UL;
  if (eStop && !aWasStop)            queuePush("AquaSync ALARM", "Emergency stop pressed.", 5);
  if (sensorFault && !aWasSensor)    queuePush("AquaSync ALARM", "pH probe fault: dosing blocked. Check the probe and board.", 5);
  if (fault && !aWasFault)           queuePush("AquaSync ALARM", "FAULT: " + faultMsg, 5);
  if (turbFault && !aWasTurb)        queuePush("AquaSync warning", "Turbidity sensor lost: aerator fixed at 100%.", 4);
  if (legal && !aWasLegal)           queuePush("AquaSync warning", "Tank pH " + String(phNow, 1) + " outside legal limit (5.5-9.0) for over 1 min.", 4);
  aWasStop = eStop; aWasSensor = sensorFault; aWasFault = fault; aWasTurb = turbFault; aWasLegal = legal;
}

void sendPushIfDue() {
  if (!pushPending || activePump != PUMP_NONE) return;
  if (WiFi.status() != WL_CONNECTED) return;          // no internet route: keep it queued
  if (millis() - lastPushMs < 15000UL) return;        // do not flood the phone
  lastPushMs = millis();
  WiFiClientSecure client; client.setInsecure();      // ntfy.sh over HTTPS
  HTTPClient http; http.setTimeout(4000);
  if (http.begin(client, String("https://ntfy.sh/") + NTFY_TOPIC)) {
    http.addHeader("Title", pushTitle);
    http.addHeader("Priority", String(pushPrio));
    http.addHeader("Tags", pushPrio >= 5 ? "rotating_light" : "warning");
    int code = http.POST(pushMsg);
    http.end();
    if (code > 0 && code < 300) { pushPending = false; logMsg("Phone alert sent: " + pushMsg); }
    else logMsg("Phone alert failed (HTTP " + String(code) + "). Will retry.");
  }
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
  calDef686 = PH_MV_AT_686; calDef401 = PH_MV_AT_401;          // keep the code values for 'reset'
  PH_MV_AT_686 = prefs.getFloat("c686", PH_MV_AT_686);         // dashboard calibration wins
  PH_MV_AT_401 = prefs.getFloat("c401", PH_MV_AT_401);
  if (testMode) logMsg("Started in TEST MODE (simulated pH).");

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

  if (now - lastControlMs >= 200) { lastControlMs = now; controlTick(); checkAlarms(); }
  sendPushIfDue();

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
