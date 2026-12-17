// Fala com os servidores do assistente. A página do CRM nunca acessa um servidor direto.
//
// UM SERVIDOR POR EMPRESA (0.16.0): cada empresa tem o servidor dela (ANCORE na 8780, VALLE na 8781). As opções
// guardam a lista {servidor, chave}; cada servidor diz em /api/quem de qual empresa é (número do CRM, rótulo, cor).
// Todo pedido vem da aba com o número da empresa aberta no CRM (window.currentCompanyId, lido por empresa_main.js),
// e vai SÓ para o servidor daquela empresa. Sem servidor da empresa, ou sem saber a empresa da aba com mais de um
// servidor configurado, o pedido é recusado: card da Valle nunca é analisado com as regras da ANCORE.
const PADRAO = "http://127.0.0.1:8780";
const limpa = s => String(s || "").trim().replace(/\/+$/, "");
const cabecalho = s => ({"X-Assistente": "1", "X-Chave": s.chave || ""});

async function servidores() {
  // versão antiga guardava um servidor só ({servidor, chave}): vira a lista de um item
  const c = await chrome.storage.local.get({servidores: null, servidor: PADRAO, chave: ""});
  const lista = Array.isArray(c.servidores) && c.servidores.length ? c.servidores : [{servidor: c.servidor || PADRAO, chave: c.chave || ""}];
  return lista.map(s => ({servidor: limpa(s.servidor), chave: s.chave || ""})).filter(s => s.servidor);
}

// imagem como data: URL (a página do CRM é https; assim não depende de http local)
async function comoDados(r) {
  const bytes = new Uint8Array(await r.arrayBuffer());
  let bin = "";
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return `data:${r.headers.get("Content-Type") || "image/jpeg"};base64,${btoa(bin)}`;
}

async function json(r) {
  try { return await r.json(); } catch { return {erro: `resposta inválida do servidor (${r.status})`}; }
}

// De qual empresa é cada servidor: perguntado a /api/quem e guardado 60 s (trocar as opções limpa).
const INFO = new Map();
chrome.storage.onChanged.addListener(() => INFO.clear());

async function info(s, forcar) {
  const guardado = INFO.get(s.servidor);
  if (!forcar && guardado && Date.now() - guardado.quando < 60_000) return guardado;
  let novo;
  try {
    const r = await fetch(`${s.servidor}/api/quem`, {headers: cabecalho(s), cache: "no-store"});
    novo = {status: r.status, dados: await json(r)};
  } catch {
    novo = {status: 0, erro: `servidor fora do ar (${s.servidor})`};
  }
  novo.quando = Date.now();
  INFO.set(s.servidor, novo);
  return novo;
}

const empresaDe = i => i.dados?.empresa || null;

async function escolher(aba) {
  const infos = await Promise.all((await servidores()).map(async s => ({s, i: await info(s)})));
  if (!infos.length) return {erro: "Nenhum servidor do assistente configurado. Clique no ícone da extensão."};
  const comEmpresa = infos.filter(x => empresaDe(x.i)?.id_crm);
  const semEmpresa = infos.filter(x => !empresaDe(x.i)?.id_crm);  // servidor antigo ou fora do ar
  if (aba) {
    const certo = comEmpresa.find(x => String(empresaDe(x.i).id_crm) === String(aba));
    if (certo) return certo;
    if (!comEmpresa.length && semEmpresa.length === 1) return semEmpresa[0];  // um servidor só, de antes da 0.16: como sempre foi
    const fora = infos.filter(x => x.i.status === 0).map(x => x.s.servidor);
    const outros = comEmpresa.map(x => empresaDe(x.i).rotulo).join(", ");
    return {erro: `Nenhum servidor do assistente para a empresa aberta nesta aba (empresa nº ${aba} no CRM). ` +
      (outros ? `Servidores configurados: ${outros}. ` : "") +
      (fora.length ? `Fora do ar: ${fora.join(", ")}. ` : "") +
      "Confira as opções da extensão (ícone da extensão)."};
  }
  if (infos.length === 1) return infos[0];
  return {erro: "Não deu para saber de qual empresa é esta aba do CRM (recarregue a página com F5). " +
    "Com mais de um servidor configurado, o assistente não analisa sem saber a empresa."};
}

async function chamar(msg) {
  if (msg.tipo === "opcoes") { chrome.runtime.openOptionsPage(); return {status: 200}; }
  if (msg.tipo === "quem-todos") {  // janelinha de conexão: situação de cada servidor configurado
    const lista = await servidores();
    return {status: 200, dados: await Promise.all(lista.map(async s => ({servidor: s.servidor, ...(await info(s, true))})))};
  }
  const alvo = await escolher(msg.empresa);
  if (alvo.erro) return {status: 409, erro: alvo.erro, dados: {erro: alvo.erro, empresa_errada: true}};
  const {s} = alvo, SERVIDOR = s.servidor, H = cabecalho(s), empresa = empresaDe(alvo.i);
  try {
    let r;
    if (msg.tipo === "quem") r = await fetch(`${SERVIDOR}/api/quem`, {headers: H, cache: "no-store"});
    else if (msg.tipo === "situacoes")  // selos em cima dos cards do funil
      r = await fetch(`${SERVIDOR}/api/situacoes?c=${msg.codigos.map(encodeURIComponent).join(",")}`, {headers: H, cache: "no-store"});
    else if (msg.tipo === "resultado")
      r = await fetch(`${SERVIDOR}/api/resultado/${encodeURIComponent(msg.chave)}`, {headers: H, cache: "no-store"});
    else if (msg.tipo === "analisar")
      r = await fetch(`${SERVIDOR}/api/analisar`, {method: "POST", headers: {...H, "Content-Type": "application/json"},
                                                    body: JSON.stringify({codigo: msg.chave})});
    else if (msg.tipo === "observacao")
      r = await fetch(`${SERVIDOR}/api/observacao`, {method: "POST", headers: {...H, "Content-Type": "application/json"},
                                                     body: JSON.stringify(msg.dados)});
    else if (msg.tipo === "imagem") {
      r = await fetch(`${SERVIDOR}/api/imagem/${encodeURIComponent(msg.chave)}?r=${encodeURIComponent(msg.rotulo)}${msg.mini ? "&mini=1" : ""}${msg.campo ? `&c=${encodeURIComponent(msg.campo)}` : ""}`, {headers: H});
      return r.ok ? {status: 200, dados: await comoDados(r), empresa} : {status: r.status, empresa};
    } else if (msg.tipo === "miniatura" || msg.tipo === "tela") {  // fotos e telas do card durante a análise
      r = await fetch(`${SERVIDOR}/api/${msg.tipo}/${encodeURIComponent(msg.pedido)}/${msg.i}`, {headers: H, cache: "no-store"});
      return r.ok ? {status: 200, dados: await comoDados(r), empresa} : {status: r.status, empresa};
    } else return {status: 400};
    return {status: r.status, dados: await json(r), empresa};
  } catch (e) {
    INFO.delete(SERVIDOR);
    return {status: 0, empresa, erro: `servidor do assistente${empresa ? ` da ${empresa.rotulo}` : ""} fora do ar (${SERVIDOR}). Confira o endereço nas opções da extensão.`};
  }
}

chrome.runtime.onMessage.addListener((msg, _remetente, responder) => {
  chamar(msg).then(responder);
  return true;  // resposta assíncrona
});
