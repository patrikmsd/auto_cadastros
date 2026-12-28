"""Mesa de revisão, fase 2: grava no CRM, COM O LOGIN DA PRÓPRIA ANALISTA, os campos que ela aprovou.

Como funciona:
1. A analista entra uma vez com o e-mail e a senha dela do PowerCRM (`entrar`). O robô faz o login num navegador sem
   janela, escolhe a empresa deste servidor e guarda SÓ a sessão (cookies) em `sessoes_crm/`. A senha não é gravada em
   lugar nenhum nem aparece no log; some quando a função termina.
2. TRAVA: sem essa sessão (nunca entrou, saiu ou a sessão venceu) nada é enviado. O servidor recusa o pedido de
   gravação, e a sessão de uma analista nunca é usada para outra. A sessão do robô (login do .env) nunca grava.
3. `gravar(codigo, quem)` monta o plano a partir das marcas da revisão: ✓ certo grava o valor do robô (só onde o robô
   sugeriu um valor simples), ✎ corrigido grava o valor que a analista escreveu. Pendência e campo sem marca ficam
   como estão. Campos que mexem no preço/cotação (tabela, FIPE, modelo, cidade...) não entram: são gravados à mão.
4. Abre o card com a sessão dela, preenche aba por aba e clica em Salvar. A trava de gravação abre só durante o clique
   e só para pedidos que citam este card. Depois LÊ O CARD DE NOVO e confere campo a campo o que ficou gravado.
5. Tudo vai para a tabela `gravacoes` do assistente.db (quem, e-mail do CRM, antes, pedido, depois, resultado).

Cards liberados: só o card de teste (`CARD_TESTE`) até o Patrik liberar os outros com `gravar_cards=` no .env
(`todos` ou códigos separados por vírgula).
"""
import hashlib
import json
import re
import threading
import time
import unicodedata
from datetime import datetime
from urllib.parse import urlparse

from . import config, formatar

CARD_TESTE = "62qVR7BlEy"
# Campos que a gravação preenche. Fora daqui (preço, tabela, FIPE, modelo, cidade/estado, placa...) a analista grava
# à mão: mudar um deles recalcula a cotação no CRM.
GRAVAVEIS = {
    "clntFullName", "clntRegistration", "clntRG", "clntExpdt", "clntExpdtDate", "clntBirthdate", "clntGender",
    "clntCNH", "clntCNHCategory", "clntCNHExpir", "clntfrstQual", "clntEmail", "clntPhoneMobile1", "clntPhoneMobile2",
    "clntAddressZipcode", "clntAddress", "clntAddressNumber", "clntAddressComplement", "clntAddressNeighborhood",
    "vhclClr", "vhclEngnNmbr", "vhclFbrctnYr", "vhclKmtr", "vhclChassi", "vhclRenavam",
}
ORDEM_ABAS = ["Contato", "Cotações"]
ENDERECO_AUTOMATICO = {"clntAddress", "clntAddressNeighborhood"}  # o CEP digitado traz rua e bairro dos Correios

_trava = threading.Lock()
_ENTRANDO = threading.Lock()  # um login de analista por vez (cada um abre um navegador)
GRAVACOES = {}  # codigo → {estado: rodando|pronto|erro, etapa, inicio, fim, por, itens, pulados, erro}


def _a():
    from . import revisao

    return revisao._a()


def _pasta():
    p = _a().PASTA / "sessoes_crm"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _arquivos(quem):
    """Sessão e dados (e-mail, desde) de UMA analista. O nome do arquivo não traz o nome dela."""
    h = hashlib.sha256(f"{config.EMPRESA_SLUG}|{quem}".encode()).hexdigest()[:20]
    return _pasta() / f"{h}.json", _pasta() / f"{h}.meta.json"


def cards_liberados():
    v = (config.ENV.get("gravar_cards") or "").strip()
    if v.lower() == "todos":
        return None  # todos
    return {CARD_TESTE} | {c.strip() for c in v.split(",") if c.strip()}


def liberado(codigo):
    lista = cards_liberados()
    return lista is None or codigo in lista


def situacao(quem):
    sessao, meta = _arquivos(quem)
    if not (sessao.exists() and meta.exists()):
        return {"conectada": False, "cards_liberados": sorted(cards_liberados() or ["todos"])}
    m = json.loads(meta.read_text(encoding="utf-8"))
    return {"conectada": True, "email": m.get("email"), "desde": m.get("desde"),
            "cards_liberados": sorted(cards_liberados() or ["todos"])}


def sair(quem):
    for arq in _arquivos(quem):
        arq.unlink(missing_ok=True)
    print(f"{datetime.now():%H:%M:%S} · {quem} saiu do CRM na mesa de revisão")


# ------------------------------------------------------------------ login da analista

ERRO_LOGIN = re.compile(r"(senha|e-?mail|usu[aá]rio|login|credencia)[^\n]{0,60}(inv[aá]lid|incorret|errad|n[aã]o confere)"
                        r"|(inv[aá]lid|incorret)[^\n]{0,40}(senha|e-?mail|usu[aá]rio|credencia)", re.I)


def entrar(quem, email, senha):
    """Login do PowerCRM com o e-mail e a senha da analista. Guarda só a sessão; a senha não sai desta função."""
    email = (email or "").strip()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) or not senha:
        raise ValueError("escreva o seu e-mail e a sua senha do PowerCRM")
    if len(email) > 120 or len(senha) > 200:
        raise ValueError("e-mail ou senha grandes demais")
    from playwright.sync_api import sync_playwright

    from .sessao import EMPRESA, dispensar_avisos, esperar

    with _ENTRANDO, sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            ctx = browser.new_context(viewport={"width": 1500, "height": 900})
            dispensar_avisos(ctx)
            page = ctx.new_page()
            esperar(page, lambda: page.goto(f"{config.BASE_URL}/company/dashboard", wait_until="domcontentloaded",
                                            timeout=45_000), maximo=3000)
            if "/company/" not in page.url:
                try:
                    page.locator("input[type=email], input[name*=mail i], input[placeholder*=mail i]").first.fill(email, timeout=15_000)
                    page.locator("input[type=password]").first.fill(senha)
                    page.get_by_role("button", name=re.compile("acessar", re.I)).first.click()
                except Exception as e:
                    raise RuntimeError(f"a tela de login do PowerCRM não apareceu como esperado ({str(e).splitlines()[0][:80]})")
                page = _esperar_entrada(ctx, EMPRESA)
            page.wait_for_timeout(2000)
            sessao, meta = _arquivos(quem)
            ctx.storage_state(path=str(sessao))
            meta.write_text(json.dumps({"email": email, "desde": f"{datetime.now():%d/%m/%Y %H:%M}", "analista": quem},
                                       ensure_ascii=False), encoding="utf-8")
        finally:
            senha = None  # noqa: F841 (não guarda a senha nem por acidente)
            browser.close()
    print(f"{datetime.now():%H:%M:%S} · {quem} entrou no CRM na mesa de revisão ({email})")
    return situacao(quem)


def _esperar_entrada(ctx, empresa, segundos=90):
    """Chega ao CRM (clicando na empresa deste servidor, se o CRM perguntar) ou devolve o motivo de não ter entrado."""
    fim, clicou, sem_empresa = time.time() + segundos, set(), False
    while time.time() < fim:
        for aba in ctx.pages:
            if "/company/" in aba.url:
                return aba
            if "changeCompany" in aba.url and aba.url not in clicou:
                try:
                    aba.get_by_text(empresa, exact=True).first.click(timeout=8_000)
                    clicou.add(aba.url)
                except Exception:  # a lista ainda carregando; se nunca aparecer, o tempo acaba com o motivo abaixo
                    sem_empresa = True
            try:
                texto = aba.inner_text("body", timeout=2_000)
            except Exception:
                texto = ""
            if ERRO_LOGIN.search(texto):
                raise ValueError("o PowerCRM recusou o e-mail ou a senha")
        ctx.pages[-1].wait_for_timeout(1000)
    if sem_empresa:
        raise ValueError(f"o PowerCRM pediu a empresa e a {empresa} não apareceu na lista do seu usuário")
    raise ValueError("não entrou no PowerCRM em 90 segundos: confira o e-mail e a senha")


# ------------------------------------------------------------------ o que vai ser gravado

def _so(t):
    t = unicodedata.normalize("NFKD", str(t or "")).encode("ascii", "ignore").decode().upper()
    return re.sub(r"[^A-Z0-9]", "", t)


def _igual(campo, a, b):
    """O mesmo valor? No nome, letra por letra: "José" no card e "JOSE" pedido são diferentes, é essa a correção."""
    return " ".join(str(a or "").split()) == " ".join(str(b or "").split()) if campo == "clntFullName" else _so(a) == _so(b)


def plano(codigo):
    """(itens, pulados) a partir das marcas atuais da revisão. itens: campo, rotulo, aba, de, para, origem."""
    from . import revisao

    a = _a()
    res = a.resultado(codigo)
    t = a._trabalho(codigo)
    if not res or not t:
        raise ValueError("card não analisado")
    with a._banco() as db:
        marcas = {m["campo"]: m for m in revisao._marcas(db, res["codigo"], t.get("pasta"))}
    campos = {c["nome"]: c for c in res["campos"]}
    itens, pulados = [], []
    for nome, m in marcas.items():
        c = campos.get(nome)
        if not c or m["acao"] not in ("certo", "corrigido"):
            continue
        rot = c.get("rotulo") or nome
        if m["acao"] == "corrigido":
            valor, origem = m["valor_certo"], "corrigido pela analista"
        elif c.get("pode_preencher") or c.get("pode_trocar"):
            valor, origem = c.get("encontrado"), "sugestão do robô aprovada"
        else:
            continue  # ✓ num campo que já estava certo no card: nada a gravar
        valor = formatar.do_campo(nome, str(valor or "").strip())  # nome sempre em CAIXA ALTA e sem acento, até o que ela digitou
        if nome not in GRAVAVEIS:
            pulados.append({"rotulo": rot, "motivo": "mexe no preço ou na cotação: grave à mão no CRM"})
        elif not valor or "*" in valor or valor.lower().startswith("não encontrado"):
            pulados.append({"rotulo": rot, "motivo": "sem um valor para gravar"})
        elif _igual(nome, valor, c.get("atual")):
            pulados.append({"rotulo": rot, "motivo": "o card já está com esse valor"})
        else:
            itens.append({"campo": nome, "rotulo": rot, "aba": c.get("aba") or "Contato", "de": c.get("atual") or "",
                          "para": valor, "origem": origem})
    itens.sort(key=lambda i: (ORDEM_ABAS.index(i["aba"]) if i["aba"] in ORDEM_ABAS else 9))
    return res, t, itens, pulados


# ------------------------------------------------------------------ gravação

def preparar_banco():
    with _a()._banco() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS gravacoes (
            id INTEGER PRIMARY KEY AUTOINCREMENT, data_hora TEXT, codigo TEXT, placa TEXT, pasta TEXT, campo TEXT,
            rotulo TEXT, valor_antes TEXT, valor_pedido TEXT, valor_depois TEXT, resultado TEXT, detalhe TEXT,
            analista TEXT, email_crm TEXT)""")


def andamento(codigo):
    with _trava:
        g = GRAVACOES.get(codigo)
        return dict(g) if g else None


def _atualizar(codigo, **kw):
    with _trava:
        GRAVACOES.setdefault(codigo, {}).update(kw)


def gravar(codigo, quem):
    """Confere a trava e começa a gravação em segundo plano. Devolve o plano (o que vai e o que fica)."""
    sessao, meta = _arquivos(quem)
    if not (sessao.exists() and meta.exists()):
        raise PermissionError("entre com o seu e-mail e a sua senha do PowerCRM antes de gravar")
    res, t, itens, pulados = plano(codigo)
    codigo = res["codigo"]
    if not liberado(codigo):
        raise PermissionError(f"por enquanto a gravação no CRM só está liberada no card de teste {CARD_TESTE}")
    if not itens:
        raise ValueError("nenhum campo aprovado para gravar (marque ✓ certo ou ✎ corrigido)")
    with _trava:
        if (GRAVACOES.get(codigo) or {}).get("estado") == "rodando":
            raise ValueError("este card já está sendo gravado")
        GRAVACOES[codigo] = {"estado": "rodando", "etapa": "abrindo o PowerCRM com o seu login", "inicio": time.time(),
                             "por": quem, "itens": itens, "pulados": pulados, "erro": ""}
    email = json.loads(meta.read_text(encoding="utf-8")).get("email", "")
    threading.Thread(target=_rodar, args=(codigo, res, t, itens, quem, email), daemon=True, name=f"gravar-{codigo}").start()
    return andamento(codigo)


def _rodar(codigo, res, t, itens, quem, email):
    try:
        feitos = _executar(codigo, res, itens, quem)
        _registrar(res, t, feitos, quem, email)
        ok = sum(f["resultado"] == "gravado" for f in feitos)
        _atualizar(codigo, estado="pronto", etapa="", itens=feitos, fim=time.time())
        print(f"{datetime.now():%H:%M:%S} · {quem} gravou {res.get('placa') or codigo} no CRM: {ok} de {len(feitos)} campos")
    except Exception as e:
        motivo = str(e).splitlines()[0][:300] if str(e) else type(e).__name__
        _atualizar(codigo, estado="erro", erro=motivo, fim=time.time())
        print(f"{datetime.now():%H:%M:%S} · gravação de {codigo} por {quem} falhou: {motivo}")


def _registrar(res, t, feitos, quem, email):
    with _a()._banco() as db:
        for f in feitos:
            linha = {"data_hora": f"{datetime.now():%d/%m/%Y %H:%M:%S}", "codigo": res["codigo"], "placa": res.get("placa"),
                     "pasta": t.get("pasta"), "campo": f["campo"], "rotulo": f["rotulo"], "valor_antes": f["de"],
                     "valor_pedido": f["para"], "valor_depois": f.get("depois", ""), "resultado": f["resultado"],
                     "detalhe": f.get("detalhe", ""), "analista": quem, "email_crm": email}
            db.execute(f"INSERT INTO gravacoes ({', '.join(linha)}) VALUES ({', '.join('?' * len(linha))})", tuple(linha.values()))


class Trava:
    """Só leitura no CRM, como o robô, com uma porta: durante o clique em Salvar passam os pedidos que citam o card."""

    def __init__(self):
        self.codigos, self.gravados, self.bloqueados = None, [], []

    def __call__(self, route, request):
        from .sessao import leitura_permitida

        host = urlparse(request.url).hostname or ""
        if request.method in ("GET", "HEAD", "OPTIONS") or not host.endswith("powercrm.com.br") or leitura_permitida(request.url):
            return route.continue_()
        texto = request.url + (request.post_data or "")
        if self.codigos and any(c and c in texto for c in self.codigos):
            self.gravados.append({"metodo": request.method, "url": request.url})
            return route.continue_()
        self.bloqueados.append({"metodo": request.method, "url": request.url})
        return route.abort()


JS_VALOR = """e => e.tagName === 'SELECT' ? [...e.selectedOptions].map(o => o.text.trim()).join(', ') : e.value"""

# lista (select) do CRM: escolhe pela opção com o mesmo texto; Categoria da CNH (select múltiplo com fSelect): clica nas letras
JS_ESCOLHER = r"""(el, valor) => {
  const so = t => (t || '').normalize('NFKD').replace(/[̀-ͯ]/g, '').toUpperCase().replace(/[^A-Z0-9]/g, '');
  const avisar = e => { for (const t of ['input', 'change', 'chosen:updated']) e.dispatchEvent(new Event(t, {bubbles: true})); e.dispatchEvent(new Event('blur')); };
  if (el.multiple) {
    const quer = new Set(so(valor).split(''));
    const wrap = el.closest('.fs-wrap') || el.parentElement.querySelector(':scope > .fs-wrap');
    if (wrap) for (const op of wrap.querySelectorAll('.fs-options .fs-option')) {
      const letra = so(op.querySelector('.fs-option-label')?.textContent);
      if (quer.has(letra) !== op.classList.contains('selected')) op.click();
    }
    const tem = [...el.selectedOptions].map(o => so(o.text)).sort().join('');
    if (tem !== [...quer].sort().join('')) { for (const o of el.options) o.selected = quer.has(so(o.text)); avisar(el); }
    return true;
  }
  const ops = [...el.options];
  const op = ops.find(o => so(o.text) === so(valor)) || ops.find(o => so(valor) && so(o.text).includes(so(valor)));
  if (!op) return false;
  el.value = op.value; avisar(el);
  return true;
}"""


def _abrir_card(page, codigo):
    from .explorar import buscar_card
    from .sessao import esperar

    if not any(c["codigo"] == codigo for c in buscar_card(page, codigo)):
        raise RuntimeError(f"o card {codigo} não apareceu na busca do funil com o seu login")
    clicar = page.locator(f"section.pwrcrm-card[id='{codigo}'] .vehicle-title").first
    esperar(page, lambda: clicar.click(), maximo=8000, pronto=lambda: page.locator("div.modal:visible").count() > 0)
    modal = page.locator("div.modal:visible").filter(has_text=f"ID: {codigo}").last
    modal.wait_for(timeout=20_000)
    return modal


def _ir_para_aba(page, modal, aba, campo, ao_trocar):
    alvo = modal.locator(f"#{campo}, [name={campo}]").first
    for t in modal.get_by_text(aba, exact=True).all():
        if t.is_visible():
            t.click()
            page.wait_for_timeout(1500)
            ao_trocar()
            page.wait_for_timeout(2500)
            if alvo.is_visible():
                return True
    return alvo.is_visible()


def _fechar_duplicata(page):
    """"Possível duplicata" ao digitar CPF/nome: Cancelar (nunca "Escolher", que trocaria o cliente do card)."""
    aviso = page.locator("div.modal:visible, [role=dialog]:visible").filter(has_text="Possível duplicata")
    if aviso.count():
        aviso.last.get_by_role("button", name="Cancelar", exact=True).first.click()
        page.wait_for_timeout(800)


def _executar(codigo, res, itens, quem):
    from playwright.sync_api import sync_playwright

    from .explorar import gravar_rede
    from .sessao import dispensar_avisos, esperar

    sessao, _ = _arquivos(quem)
    trava = Trava()
    feitos = [dict(i) for i in itens]
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            ctx = browser.new_context(storage_state=str(sessao), viewport={"width": 1500, "height": 900})
            ctx.route("**/*", trava)
            dispensar_avisos(ctx)
            rede = gravar_rede(ctx)
            page = ctx.new_page()
            esperar(page, lambda: page.goto(f"{config.BASE_URL}/company/dashboard", wait_until="domcontentloaded",
                                            timeout=45_000), maximo=3000)
            if "/company/" not in page.url:
                sair(quem)
                raise PermissionError("a sua sessão do PowerCRM venceu: entre de novo com o seu e-mail e a sua senha")
            _atualizar(codigo, etapa="abrindo o card")
            modal = _abrir_card(page, codigo)

            def codigos():
                cot = {m.group(1) for r in rede for m in [re.search(r"cardId=(\d+)", r["url"])] if m and "fetchQuotationCard" in r["url"]}
                return {codigo} | cot

            def salvar_aviso():  # "Salvar informações" ao trocar de aba com alteração não salva
                aviso = page.locator("#pcrmModalChangesOverlay")
                if aviso.count() and aviso.first.is_visible():
                    trava.codigos = codigos()
                    try:
                        aviso.first.get_by_role("button", name="Salvar", exact=True).first.click()
                        page.wait_for_timeout(4000)
                    finally:
                        trava.codigos = None

            for aba in dict.fromkeys(f["aba"] for f in feitos):
                da_aba = [f for f in feitos if f["aba"] == aba]
                _atualizar(codigo, etapa=f"preenchendo a aba {aba}")
                if not _ir_para_aba(page, modal, aba, da_aba[0]["campo"], salvar_aviso):
                    for f in da_aba:
                        f.update(resultado="falhou", detalhe=f"a aba {aba} não abriu")
                    continue
                for f in da_aba:
                    _preencher(page, modal, f)
                if not any(f.get("preenchido") for f in da_aba):
                    continue
                _atualizar(codigo, etapa=f"salvando a aba {aba}")
                trava.codigos = codigos()
                try:
                    _fechar_duplicata(page)
                    modal.get_by_role("button", name="Salvar", exact=True).last.click()
                    page.wait_for_timeout(3000)
                    if page.locator("div.modal:visible, [role=dialog]:visible").filter(has_text="Possível duplicata").count():
                        _fechar_duplicata(page)
                        modal.get_by_role("button", name="Salvar", exact=True).last.click()
                    page.wait_for_timeout(4000)
                    _fechar_duplicata(page)
                    salvar_aviso()
                finally:
                    trava.codigos = None
            if not trava.gravados:
                for f in feitos:
                    if f.get("preenchido"):
                        f.update(resultado="falhou", detalhe="o CRM não recebeu nenhum envio ao clicar em Salvar")

            # Confere: abre o card de novo, do zero, e lê o que ficou gravado
            _atualizar(codigo, etapa="lendo o card de novo para conferir")
            page.close()
            page = ctx.new_page()
            esperar(page, lambda: page.goto(f"{config.BASE_URL}/company/dashboard", wait_until="domcontentloaded",
                                            timeout=45_000), maximo=3000)
            modal = _abrir_card(page, codigo)
            for aba in dict.fromkeys(f["aba"] for f in feitos):
                da_aba = [f for f in feitos if f["aba"] == aba]
                _ir_para_aba(page, modal, aba, da_aba[0]["campo"], lambda: None)
                for f in da_aba:
                    el = modal.locator(f"#{f['campo']}, [name={f['campo']}]").first
                    try:
                        f["depois"] = el.evaluate(JS_VALOR).strip() if el.count() else ""
                    except Exception:
                        f["depois"] = ""
                    if f.get("resultado") == "falhou":
                        continue
                    if _bate(f["campo"], f["depois"], f["para"]):
                        f.update(resultado="gravado", detalhe="conferido relendo o card")
                    elif f.get("preenchido"):
                        f.update(resultado="falhou", detalhe=f"depois de salvar o card mostra '{f['depois']}'")
        finally:
            browser.close()
    for f in feitos:
        f.pop("preenchido", None)
        f.setdefault("resultado", "falhou")
    return feitos


def _bate(campo, lido, pedido):
    if _igual(campo, lido, pedido):
        return True
    return campo == "clntCNHCategory" and sorted(_so(lido)) == sorted(_so(pedido))  # "A, B" × "AB"


def _preencher(page, modal, f):
    el = modal.locator(f"#{f['campo']}, [name={f['campo']}]").first
    if not el.count():
        f.update(resultado="falhou", detalhe="o campo não está na tela do card")
        return
    try:
        tag = el.evaluate("e => e.tagName")
        if tag == "SELECT":
            if not el.evaluate(JS_ESCOLHER, f["para"]):
                f.update(resultado="falhou", detalhe=f"a lista do CRM não tem a opção '{f['para']}'")
                return
        else:
            if not el.is_visible():
                f.update(resultado="falhou", detalhe="o campo está escondido na tela do card")
                return
            ja = el.evaluate(JS_VALOR).strip()
            if f["campo"] in ENDERECO_AUTOMATICO and ja and _so(ja) != _so(f["de"]) and _bate(f["campo"], ja, f["para"]):
                f["preenchido"] = True  # o CEP já trouxe o mesmo valor
                return
            el.click()
            el.fill("")
            el.press_sequentially(f["para"], delay=35)  # campos com máscara (CPF, datas, CEP): digita como uma pessoa
            el.press("Tab")
            page.wait_for_timeout(400)
            _fechar_duplicata(page)
            if f["campo"] == "clntAddressZipcode":
                page.wait_for_timeout(3500)  # o CRM busca o endereço do CEP
        lido = el.evaluate(JS_VALOR).strip()
        if _bate(f["campo"], lido, f["para"]):
            f["preenchido"] = True
        else:
            f.update(resultado="falhou", detalhe=f"a tela aceitou '{lido}' no lugar de '{f['para']}'")
    except Exception as e:
        f.update(resultado="falhou", detalhe=f"erro ao preencher: {str(e).splitlines()[0][:120]}")
