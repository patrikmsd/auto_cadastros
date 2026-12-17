// Janelinha de conexão: um servidor por empresa. Cada um diz de qual empresa é (rótulo e cor vêm do servidor).
const $ = id => document.getElementById(id);
const PADRAO = "http://127.0.0.1:8780";
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));

function linha(s = {servidor: "", chave: ""}) {
  const div = document.createElement("div");
  div.className = "srv";
  div.innerHTML = `<div class="cab"><span class="empresa">?</span><span class="nome">servidor</span>
      <button class="tirar" title="tirar este servidor">remover</button></div>
    <label>Endereço</label><input class="servidor" placeholder="http://192.168.0.254:8780" value="${esc(s.servidor)}">
    <label>Sua chave neste servidor</label><input class="chave" type="password" placeholder="cole a chave que você recebeu" value="${esc(s.chave)}">
    <div class="estado"></div>`;
  div.querySelector(".tirar").addEventListener("click", () => { div.remove(); if (!$("lista").children.length) linha(); });
  for (const i of div.querySelectorAll("input")) i.addEventListener("keydown", e => e.key === "Enter" && salvar());
  $("lista").append(div);
  return div;
}

function normalizar(servidor) {
  servidor = servidor.trim().replace(/\/+$/, "");
  if (!servidor) return "";
  if (!/^https?:\/\//.test(servidor)) servidor = "http://" + servidor;
  if (!/:\d+$/.test(servidor)) servidor += ":8780";
  return servidor;
}

async function testar() {
  const r = await chrome.runtime.sendMessage({tipo: "quem-todos"});
  const por = new Map((r?.dados || []).map(x => [x.servidor, x]));
  const vistos = new Map();
  for (const div of $("lista").children) {
    const x = por.get(normalizar(div.querySelector(".servidor").value));
    const est = div.querySelector(".estado"), etq = div.querySelector(".empresa"), nome = div.querySelector(".nome");
    if (!x) { est.className = "estado"; continue; }
    const e = x.dados?.empresa;
    etq.textContent = e?.rotulo || "?";
    etq.style.background = e?.cor || "#b8bfd3";
    div.style.borderLeftColor = e?.cor || "#b8bfd3";
    nome.textContent = e?.nome || "servidor";
    if (x.status === 200) {
      const rod = x.dados.rodando_agora;
      const repetido = e?.id_crm && vistos.has(e.id_crm);
      if (e?.id_crm) vistos.set(e.id_crm, true);
      est.className = repetido ? "estado erro" : "estado ok";
      est.textContent = repetido ? `Já existe outro servidor da ${e.rotulo} na lista: deixe só um.`
        : `Conectado como ${x.dados.analista}. Fila: ${x.dados.na_fila} esperando${rod ? ` · analisando ${rod.placa || rod.pedido}` : ""}.` +
          (e?.id_crm ? "" : " Servidor antigo, sem empresa: só funciona se for o único da lista.");
    } else {
      est.className = "estado erro";
      est.textContent = x.dados?.erro === "proibido" || x.status === 403 ? "Chave recusada por este servidor." : (x.dados?.erro || x.erro || `erro ${x.status}`);
    }
  }
}

async function salvar() {
  const servidores = [...$("lista").children].map(div => {
    const inp = div.querySelector(".servidor");
    inp.value = normalizar(inp.value);
    return {servidor: inp.value, chave: div.querySelector(".chave").value.trim()};
  }).filter(s => s.servidor);
  await chrome.storage.local.set({servidores: servidores.length ? servidores : [{servidor: PADRAO, chave: ""}]});
  for (const e of document.querySelectorAll(".estado")) { e.className = "estado ok"; e.textContent = "testando…"; }
  testar();
}

chrome.storage.local.get({servidores: null, servidor: PADRAO, chave: ""}).then(c => {
  const lista = Array.isArray(c.servidores) && c.servidores.length ? c.servidores : [{servidor: c.servidor || PADRAO, chave: c.chave || ""}];
  lista.forEach(linha);
  testar();
});

$("mais").addEventListener("click", () => linha().querySelector(".servidor").focus());
$("salvar").addEventListener("click", salvar);
