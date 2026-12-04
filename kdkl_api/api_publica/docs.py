"""Playground HTML autocontido para a API pública v2."""

from __future__ import annotations

from .. import __version__

DOCS_HTML = r"""<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>KDKL API - Playground</title>
<style>
:root{color-scheme:dark;--bg:#0b0d12;--panel:#121722;--panel2:#181f2c;--line:#273144;--text:#eef3fb;--muted:#95a3b8;--accent:#7dd3fc;--ok:#4ade80;--bad:#fb7185;--warn:#fbbf24;--mono:ui-monospace,SFMono-Regular,Consolas,monospace}
*{box-sizing:border-box}body{margin:0;background:radial-gradient(1000px 500px at 15% -10%,#17233a 0,var(--bg) 55%);color:var(--text);font:14px/1.5 Inter,Segoe UI,Arial,sans-serif}
header{display:flex;align-items:center;justify-content:space-between;gap:16px;padding:20px 28px;border-bottom:1px solid var(--line)}
.brand{display:flex;align-items:center;gap:12px}.mark{width:36px;height:36px;border-radius:10px;background:linear-gradient(135deg,#38bdf8,#818cf8);display:grid;place-items:center;font-weight:800;color:#07111f}
h1{font-size:17px;margin:0;letter-spacing:.2px}.sub{color:var(--muted);font-size:12px}.pill{border:1px solid var(--line);border-radius:999px;padding:6px 10px;color:var(--muted);font:12px var(--mono)}
main{display:grid;grid-template-columns:270px 1fr;gap:20px;padding:22px 28px 40px;max-width:1400px;margin:auto}
aside{display:flex;flex-direction:column;gap:8px}
.ep{text-align:left;border:1px solid transparent;background:transparent;color:var(--muted);padding:10px 12px;border-radius:10px;cursor:pointer;font:12px/1.35 var(--mono)}
.ep strong{display:block;color:var(--text);font:600 13px Inter,Segoe UI,Arial,sans-serif;margin-bottom:3px}.ep:hover{background:var(--panel)}.ep.active{background:var(--panel2);border-color:var(--line);color:var(--accent)}
.card{background:linear-gradient(180deg,rgba(255,255,255,.03),transparent);border:1px solid var(--line);border-radius:16px;padding:20px}
.row{display:flex;align-items:center;gap:10px;flex-wrap:wrap}.method{font:700 11px var(--mono);color:#07111f;background:var(--accent);border-radius:6px;padding:4px 7px}
.path{font:600 15px var(--mono);word-break:break-all}.desc{color:var(--muted);margin:8px 0 18px}
.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}.field{display:flex;flex-direction:column;gap:5px}.field label{font-size:12px;color:var(--muted)}
input,select{width:100%;background:#0b111b;border:1px solid var(--line);color:var(--text);border-radius:9px;padding:9px 10px;font:13px var(--mono);outline:none}input:focus,select:focus{border-color:var(--accent)}
.actions{display:flex;gap:10px;flex-wrap:wrap;margin:16px 0 0}.btn{border:0;border-radius:9px;padding:9px 14px;font-weight:700;cursor:pointer}.btn.primary{background:var(--accent);color:#07111f}.btn.ghost{background:var(--panel2);color:var(--text);border:1px solid var(--line)}
.response{margin-top:18px;border:1px solid var(--line);border-radius:12px;background:#080c13;overflow:hidden}.rhead{display:flex;justify-content:space-between;gap:10px;padding:9px 12px;border-bottom:1px solid var(--line);color:var(--muted);font:12px var(--mono)}
pre{margin:0;padding:14px;max-height:520px;overflow:auto;font:12px/1.6 var(--mono);white-space:pre-wrap;word-break:break-word}.status{font-weight:700}.ok{color:var(--ok)}.bad{color:var(--bad)}.warn{color:var(--warn)}
.hint{color:var(--muted);font-size:12px;margin-top:14px}.hint code{color:var(--accent)}
@media(max-width:820px){main{grid-template-columns:1fr;padding:16px}header{padding:16px}.grid{grid-template-columns:1fr}}
</style>
</head>
<body>
<header>
  <div class="brand"><div class="mark">K</div><div><h1>KDKL API</h1><div class="sub">Console do contrato público v2</div></div></div>
  <div class="pill">v__VERSION__ · /v2</div>
</header>
<main>
  <aside id="lista"></aside>
  <section class="card">
    <div class="row"><span class="method" id="metodo">GET</span><span class="path" id="caminho">/health</span></div>
    <p class="desc" id="descricao">Estado resumido do serviço.</p>
    <div class="field" style="margin-bottom:12px">
      <label for="chave">API key (opcional se o servidor não exigir)</label>
      <input id="chave" type="password" autocomplete="off" placeholder="X-API-Key">
    </div>
    <div class="grid" id="campos"></div>
    <div class="actions">
      <button class="btn primary" id="executar">Executar</button>
      <button class="btn ghost" id="copiar">Copiar cURL</button>
      <button class="btn ghost" id="limpar">Limpar</button>
    </div>
    <div class="response"><div class="rhead"><span>Resposta</span><span id="resumo">aguardando</span></div><pre id="saida">Escolha um endpoint e clique em Executar.</pre></div>
    <p class="hint">A chave fica apenas em <code>sessionStorage</code> deste navegador. Especificação: <a href="/v2/openapi.json" target="_blank" rel="noreferrer" style="color:var(--accent)">/v2/openapi.json</a></p>
  </section>
</main>
<script>
const eps=[
 {id:"health",m:"GET",p:"/health",t:"Saúde",d:"Estado resumido do serviço.",f:[]},
 {id:"search",m:"GET",p:"/search",t:"Busca",d:"Busca unificada com cursor e cobertura opcional.",f:["q","limit","type","cursor","include"]},
 {id:"media",m:"GET",p:"/media/{type}/{id}",t:"Mídia",d:"Ficha canônica; use include para disponibilidade, reprodução e episódios.",f:["type","id","season","include"]},
 {id:"playback",m:"GET",p:"/media/{type}/{id}/playback",t:"Reprodução",d:"Melhor servidor e alternativas, sem nomes de provedores.",f:["type","id","season","episode","quality","audio"]},
 {id:"availability",m:"GET",p:"/media/{type}/{id}/availability",t:"Disponibilidade",d:"Cobertura agregada da mídia.",f:["type","id","season"]},
 {id:"resolve",m:"GET",p:"/resolve/{type}/{id}",t:"Resolver tudo",d:"Ficha + disponibilidade + reprodução em uma única chamada.",f:["type","id","season","episode","quality","audio"]}
];
const defs={
 q:{l:"Busca",ph:"matrix",v:"matrix"},limit:{l:"Limite",ph:"10",v:"10"},type:{l:"Tipo",sel:["movie","tv"],v:"movie"},
 id:{l:"TMDB ID",ph:"603",v:"603"},season:{l:"Temporada",ph:"1",v:""},episode:{l:"Episódio",ph:"1",v:""},
 quality:{l:"Qualidade",ph:"1080",v:""},audio:{l:"Áudio",ph:"dublado",v:""},cursor:{l:"Cursor",ph:"",v:""},include:{l:"Include",ph:"availability,playback",v:"availability"}
};
let atual=eps[0];
const lista=document.getElementById("lista"),campos=document.getElementById("campos"),saida=document.getElementById("saida");
const chave=document.getElementById("chave");chave.value=sessionStorage.getItem("kdkl_key")||"";chave.oninput=()=>sessionStorage.setItem("kdkl_key",chave.value);
function campo(nome){const d=defs[nome];return '<div class="field"><label for="f_'+nome+'">'+d.l+'</label>'+(d.sel?'<select id="f_'+nome+'">'+d.sel.map(v=>'<option>'+v+'</option>').join('')+'</select>':'<input id="f_'+nome+'" placeholder="'+d.ph+'" value="'+d.v+'">')+'</div>'}
function render(){lista.innerHTML="";eps.forEach(e=>{const b=document.createElement("button");b.className="ep"+(e.id===atual.id?" active":"");b.innerHTML="<strong>"+e.t+"</strong>"+e.m+" "+e.p;b.onclick=()=>{atual=e;render()};lista.appendChild(b)});document.getElementById("metodo").textContent=atual.m;document.getElementById("caminho").textContent=atual.p;document.getElementById("descricao").textContent=atual.d;campos.innerHTML=atual.f.map(campo).join("");document.getElementById("resumo").textContent="aguardando";document.getElementById("resumo").className="";}
function url(){let p=atual.p.replace("{type}",encodeURIComponent(document.getElementById("f_type")?.value||"movie")).replace("{id}",encodeURIComponent(document.getElementById("f_id")?.value||"603"));const u=new URL(location.origin+"/v2"+p);atual.f.filter(n=>!["type","id"].includes(n)).forEach(n=>{const el=document.getElementById("f_"+n);if(el&&el.value.trim())u.searchParams.set(n,el.value.trim())});return u}
function curl(){const u=url();const k=chave.value.trim();return "curl -s \""+u.toString()+"\""+(k?" -H \"X-API-Key: $KDKL_API_KEY\"":"")}
document.getElementById("executar").onclick=async()=>{const u=url();saida.textContent="Executando...";document.getElementById("resumo").textContent="...";const t=performance.now();try{const h={Accept:"application/json"};if(chave.value.trim())h["X-API-Key"]=chave.value.trim();const r=await fetch(u,{headers:h});const texto=await r.text();let dados;try{dados=JSON.parse(texto)}catch{dados={raw:texto}}const ms=Math.round(performance.now()-t);document.getElementById("resumo").textContent=r.status+" · "+ms+" ms";document.getElementById("resumo").className=r.ok?"ok":"bad";saida.textContent=JSON.stringify(dados,null,2)}catch(e){document.getElementById("resumo").textContent="falha";document.getElementById("resumo").className="bad";saida.textContent=String(e)}};
document.getElementById("copiar").onclick=async()=>{try{await navigator.clipboard.writeText(curl());document.getElementById("copiar").textContent="Copiado";setTimeout(()=>document.getElementById("copiar").textContent="Copiar cURL",1200)}catch{saida.textContent=curl()}};
document.getElementById("limpar").onclick=()=>{render();saida.textContent="Escolha um endpoint e clique em Executar."};
render();
</script>
</body>
</html>"""

DOCS_HTML = DOCS_HTML.replace("__VERSION__", __version__)
