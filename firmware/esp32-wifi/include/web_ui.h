#pragma once
#include <Arduino.h>

// Dark-mode TH3D Studio undead-arcade Operator Web Deck (`/`)
static const char NECRO_INDEX_HTML[] PROGMEM = R"HTML(<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>NecroClaw by TH3D Studio</title>
<style>
:root{--bg:#0d1110;--card:#151d1a;--line:#26362f;--acid:#39ff6a;--warn:#ff9b3d;--bad:#ff4559;--txt:#e6f5ea;--mut:#8ba896}
*{box-sizing:border-box}body{margin:0;background:radial-gradient(circle at top,#16261e,var(--bg));color:var(--txt);font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif}
header{display:flex;align-items:center;justify-content:space-between;padding:14px 20px;border-bottom:1px solid var(--line);background:rgba(13,17,16,.9)}
h1{margin:0;font-size:1.25rem;letter-spacing:.08em;color:var(--acid)}h1 span{color:var(--mut);font-weight:400;font-size:.85rem}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:16px;padding:18px;max-width:1180px;margin:auto}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px;box-shadow:0 8px 24px rgba(0,0,0,.35)}
.badge{display:inline-block;padding:3px 9px;border-radius:99px;font-size:.75rem;font-weight:700;background:#1e3328;color:var(--acid);border:1px solid var(--acid)}
.badge.bad{background:#33151a;color:var(--bad);border-color:var(--bad)}
.dpad{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;max-width:260px;margin:12px auto}
button{background:#1f2e28;color:var(--txt);border:1px solid #355246;border-radius:8px;padding:12px;font-weight:700;cursor:pointer}
button:hover{border-color:var(--acid);color:var(--acid)}button.drop{background:#39ff6a;color:#08120c;border-color:#39ff6a}
button.estop{background:#ff4559;color:#fff;border-color:#ff4559;width:100%}
input,select{width:100%;padding:8px 10px;border-radius:6px;border:1px solid var(--line);background:#0c110f;color:var(--txt);margin:4px 0 10px}
label{font-size:.8rem;color:var(--mut)}.row{display:flex;gap:8px}.row>*{flex:1}
pre{background:#0b0f0e;border:1px solid var(--line);border-radius:8px;padding:10px;font-size:.78rem;overflow:auto;max-height:170px;margin:8px 0 0}
a{color:var(--acid)}
</style>
</head>
<body>
<header>
  <h1>NECROCLAW <span>// Six Dead Enders. One Undead Arcade. &bull; TH3D Studio</span></h1>
  <div id="pill" class="badge">CONNECTING</div>
</header>
<div class="grid">
  <div class="card">
    <h3>Machine Control</h3>
    <label>API Key (stored locally in browser)</label>
    <input id="key" type="password" placeholder="Paste X-API-Key (if auth enabled)">
    <div class="dpad">
      <div></div><button onclick="mv('forward')">&#9650; FWD</button><div></div>
      <button onclick="mv('left')">&#9664; LEFT</button>
      <button class="drop" onclick="act('/api/v1/drop',{user:'operator'})">DROP</button>
      <button onclick="mv('right')">RIGHT &#9654;</button>
      <div></div><button onclick="mv('back')">&#9660; BACK</button><div></div>
    </div>
    <div class="row" style="margin-top:8px">
      <button onclick="act('/api/v1/home',{})">HOME ALL</button>
      <button class="estop" onclick="act('/api/v1/estop',{})">E-STOP</button>
    </div>
    <pre id="st">Loading telemetry...</pre>
  </div>
  <div class="card">
    <h3>Queue &amp; Streamlabs Overlay</h3>
    <div class="row">
      <input id="quser" placeholder="viewer_name">
      <button style="max-width:110px;height:35px;margin-top:4px" onclick="act('/api/v1/queue/join',{user:quser.value})">+ Join</button>
    </div>
    <div class="row">
      <button onclick="act('/api/v1/queue/clear',{})">Clear Queue</button>
      <button onclick="window.open('/overlay','_blank')">Open OBS Overlay</button>
    </div>
    <pre id="qlist">[]</pre>
    <p style="font-size:.82rem;color:var(--mut)">Add <code>http://necroclaw.local/overlay</code> as a Browser Source in Streamlabs OBS. Download winners: <a href="/api/v1/winners">/api/v1/winners</a></p>
  </div>
  <div class="card">
    <h3>Tuning &amp; Wi-Fi Setup</h3>
    <div class="row">
      <div><label>Drop Depth (mm)</label><input id="dropmm" type="number" min="20" max="220" value="216"></div>
      <div><label>Grip Current (mA)</label><input id="gripma" type="number" min="250" max="950" value="450"></div>
    </div>
    <div class="row">
      <div><label>Step Size (mm)</label><input id="stepmm" type="number" min="5" max="60" value="20"></div>
      <div><label>Turn Seconds</label><input id="turnsec" type="number" min="15" max="120" value="45"></div>
    </div>
    <div class="row">
      <div><label>USB Stick Policy</label><select id="stickpol"><option value="queue_respect">Queue Respect</option><option value="operator_override">Operator Override</option></select></div>
      <div><label>Arcade Hold Drop</label><select id="arcadehold"><option value="0">Standard Hold</option><option value="1">Two-Stage Arcade</option></select></div>
    </div>
    <button style="width:100%;margin-bottom:14px" onclick="saveCfg()">Save Tuning</button>
    <label>Wi-Fi SSID</label><input id="ssid" placeholder="Network name">
    <label>Wi-Fi Password</label><input id="wpass" type="password" placeholder="Password">
    <button style="width:100%" onclick="act('/api/v1/wifi',{ssid:ssid.value,password:wpass.value})">Save Wi-Fi &amp; Reboot</button>
  </div>
</div>
<script>
const keyEl=document.getElementById('key');
keyEl.value=localStorage.getItem('nc_key')||'';
keyEl.onchange=()=>localStorage.setItem('nc_key',keyEl.value.trim());
async function act(path,body){
  const r=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json','X-API-Key':keyEl.value.trim()},body:JSON.stringify(body)});
  const j=await r.json().catch(()=>({ok:false}));
  if(!r.ok) alert(j.error||('HTTP '+r.status));
  poll();
}
function mv(dir){act('/api/v1/move',{user:'operator',dir});}
function saveCfg(){act('/api/v1/config',{drop_mm:+dropmm.value,grip_ma:+gripma.value,step_mm:+stepmm.value,turn_seconds:+turnsec.value,stick_policy:stickpol.value,arcade_hold:+arcadehold.value});}
async function poll(){
  try{
    const s=await (await fetch('/api/v1/status')).json();
    pill.textContent=s.mode+(s.stm32_online?'':' (STM32 OFFLINE)');
    pill.className='badge'+((s.mode==='FAULT'||!s.stm32_online)?' bad':'');
    st.textContent=JSON.stringify({x:s.x,d:s.d,y:s.y,homed:s.homed,can_drop:s.can_drop,phase:s.phase,player:s.player,time_left:s.time_left,wins:s.wins,plays:s.plays,usb_stick:s.usb_stick},null,2);
    qlist.textContent=JSON.stringify(s.queue,null,2);
  }catch(e){pill.textContent='OFFLINE';pill.className='badge bad';}
}
poll();setInterval(poll,800);
</script>
</body></html>)HTML";

// Transparent Streamlabs OBS Browser-Source Overlay (`/overlay`)
static const char NECRO_OVERLAY_HTML[] PROGMEM = R"HTML(<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"><title>NecroClaw OBS Overlay</title>
<style>
html,body{margin:0;background:transparent;overflow:hidden;font-family:system-ui,Segoe UI,sans-serif;color:#eaffef}
.hud{position:fixed;bottom:20px;left:20px;background:rgba(10,16,13,.82);border:2px solid #39ff6a;border-radius:14px;padding:12px 18px;min-width:290px;box-shadow:0 0 24px rgba(57,255,106,.28)}
.title{font-size:.75rem;letter-spacing:.14em;color:#39ff6a;font-weight:800;margin-bottom:4px}
.player{font-size:1.5rem;font-weight:900;white-space:nowrap}
.barwrap{height:8px;background:#1c2d25;border-radius:99px;margin:8px 0;overflow:hidden}
.bar{height:100%;background:linear-gradient(90deg,#39ff6a,#caff6a);width:100%;transition:width .25s linear}
.meta{display:flex;justify-content:space-between;font-size:.82rem;color:#9cc2a8}
.win{position:fixed;top:18%;left:50%;transform:translateX(-50%) scale(0);background:rgba(8,22,12,.92);border:3px solid #39ff6a;border-radius:20px;padding:24px 44px;text-align:center;box-shadow:0 0 60px rgba(57,255,106,.6);transition:transform .28s cubic-bezier(.2,1.5,.4,1)}
.win.show{transform:translateX(-50%) scale(1)}
.win h2{margin:0;font-size:2.4rem;color:#39ff6a;letter-spacing:.1em}.win p{margin:6px 0 0;font-size:1.4rem;font-weight:700}
</style>
</head>
<body>
<div class="hud">
  <div class="title">NECROCLAW &bull; TH3D STUDIO</div>
  <div class="player" id="pl">TYPE !PLAY TO JOIN</div>
  <div class="barwrap"><div class="bar" id="bar"></div></div>
  <div class="meta"><span id="q">QUEUE: 0</span><span id="tm">--s</span><span id="st">ATTRACT</span></div>
</div>
<div class="win" id="wb"><h2>WINNER!</h2><p id="wn"></p></div>
<script>
async function poll(){
  try{
    const s=await (await fetch('/api/v1/status')).json();
    const dispName=s.player?(s.player==='arcade_stick'?'P:ARCADE':s.player):'TYPE !PLAY TO JOIN';
    pl.textContent=dispName;
    q.textContent='QUEUE: '+s.queue.length;
    st.textContent=s.mode;
    tm.textContent=(s.mode==='PLAY')?(s.time_left+'s'):'--';
    const pct=s.turn_seconds?Math.min(100,(s.time_left/s.turn_seconds)*100):0;
    bar.style.width=(s.mode==='PLAY'?pct:0)+'%';
    if(s.mode==='WIN'){wn.textContent=(s.player==='arcade_stick'?'P:ARCADE':(s.player||'CHAMPION'));wb.classList.add('show');}
    else{wb.classList.remove('show');}
  }catch(e){}
}
poll();setInterval(poll,400);
</script>
</body></html>)HTML";
