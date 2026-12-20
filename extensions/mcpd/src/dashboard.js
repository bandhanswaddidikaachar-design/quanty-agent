// Zero-dependency status dashboard, served at /.
export function dashboardHtml() {
  return `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>mcpd</title>
<style>
  :root { color-scheme: dark; }
  * { box-sizing: border-box; margin: 0; }
  body { background:#0d1117; color:#e6edf3; font:14px/1.5 ui-monospace,SFMono-Regular,Menlo,monospace; padding:2rem; max-width:860px; margin:0 auto; }
  h1 { font-size:1.1rem; margin-bottom:.25rem; }
  .sub { color:#8b949e; margin-bottom:1.5rem; }
  table { width:100%; border-collapse:collapse; }
  th { text-align:left; color:#8b949e; font-weight:normal; padding:.4rem .6rem; border-bottom:1px solid #21262d; }
  td { padding:.5rem .6rem; border-bottom:1px solid #21262d; }
  .dot { display:inline-block; width:8px; height:8px; border-radius:50%; margin-right:.5rem; }
  .on { background:#3fb950; } .off { background:#484f58; }
  .dim { color:#8b949e; }
  button { background:#21262d; color:#e6edf3; border:1px solid #30363d; border-radius:6px; padding:.15rem .6rem; cursor:pointer; font:inherit; font-size:12px; }
  button:hover { background:#30363d; }
  .total { margin-top:1rem; color:#8b949e; }
</style>
</head>
<body>
<h1>mcpd</h1>
<div class="sub" id="sub">loading…</div>
<table>
  <thead><tr><th>server</th><th>status</th><th>memory</th><th>calls</th><th>last used</th><th></th></tr></thead>
  <tbody id="rows"></tbody>
</table>
<div class="total" id="total"></div>
<script>
function ago(ts){ if(!ts) return "—"; const s=(Date.now()-ts)/1000;
  if(s<60) return Math.floor(s)+"s ago"; if(s<3600) return Math.floor(s/60)+"m ago"; return Math.floor(s/3600)+"h ago"; }
async function refresh(){
  const r = await fetch("/api/status"); const d = await r.json();
  document.getElementById("sub").textContent =
    "daemon pid " + d.pid + " · port " + d.port + " · up " + Math.floor(d.uptimeMs/60000) + "m";
  const rows = d.servers.map(s => "<tr>" +
    "<td>" + s.name + "</td>" +
    "<td><span class='dot " + (s.running?"on":"off") + "'></span>" + (s.running?("pid "+s.pid):"idle") + "</td>" +
    "<td>" + (s.running ? (s.rssKb/1024).toFixed(1)+" MB" : "<span class='dim'>—</span>") + "</td>" +
    "<td>" + s.callCount + "</td>" +
    "<td class='dim'>" + ago(s.lastUsed) + "</td>" +
    "<td>" + (s.running ? "<button onclick=\\"stop('"+s.name+"')\\">stop</button>" : "") + "</td>" +
    "</tr>").join("");
  document.getElementById("rows").innerHTML = rows || "<tr><td colspan=6 class='dim'>no servers configured — mcpd add &lt;name&gt; -- &lt;command&gt;</td></tr>";
  const totalKb = d.servers.reduce((a,s)=>a+(s.rssKb||0),0);
  document.getElementById("total").textContent =
    d.servers.filter(s=>s.running).length + "/" + d.servers.length + " running · total " + (totalKb/1024).toFixed(1) + " MB";
}
async function stop(name){ await fetch("/api/servers/"+name+"/stop",{method:"POST"}); refresh(); }
refresh(); setInterval(refresh, 2000);
</script>
</body>
</html>`;
}
