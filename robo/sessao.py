"""Abre o navegador com sessão salva e instala a trava de só leitura."""
import os
import re
import sys
import threading
import time
import unicodedata
from urllib.parse import urlparse

from playwright.sync_api import Error as PWErro

from . import config

BLOQUEADOS = []
# Vários cards ao mesmo tempo no assistente: um navegador por vez entra no CRM (e faz login, se a sessão venceu).
# Assim dois cards não fazem login em dobro nem gravam o arquivo da sessão ao mesmo tempo. Depois de entrar,
# cada card segue no navegador dele, em paralelo.
_ENTRANDO = threading.RLock()

# O PowerCRM usa POST até para LER. Só estes caminhos (mapeados em 28/10/2026) podem passar;
# qualquer outro POST/PUT/PATCH/DELETE é cancelado e registrado.
LEITURA_PERMITIDA = [re.compile(p) for p in (
    r"^/company/(initialConfigPipeline|fetchFavoriteFilters|fetchNegotiationCard|fetchQuotationCard|fetchCompanyTagGroups"
    r"|fetchAssociatedAttachment|fetchQuotationAttachment|companyImplements)$",
    r"^/company/quoteAdjustments/all$",
    r"^/internal/pipeline/(countNegotiations|fetchNegotiations)$",
    r"^/internal/history/find/[\w-]+$",
    r"^/api/activities/negotiation/[\w-]+$",
    r"^/api/proposals/history/[\w-]+$",
    r"^/api/negotiations/[\w-]+/stage-times$",
    r"^/api/(funnels/detailed|notifications/count)$",
    r"^/hivovaVisto/(fetchInspectionData|fetchInspectionFilesData)/\d+/[\w-]+$",
    r"^/powercrm/(relatedSalesman|companyInspectors|userCooperatives)$",
    r"^/(city/ct|vhclTypBdy|cb|bmy|cmby|cdn-cgi/rum)$",
    r"^/cdn-cgi/challenge-platform/",  # verificação da Cloudflare (não é dado do CRM): bloquear faz o site desconfiar do robô
)]

# Servidor sem tela (Ubuntu headless): nunca abre janela; se o login automático falhar, o card dá erro com o motivo.
# ROBO_SEM_TELA=1 força esse modo em qualquer sistema.
SEM_TELA = os.environ.get("ROBO_SEM_TELA") == "1" or (
    sys.platform.startswith("linux") and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")))
EMPRESA = config.ENV.get("empresa", "ANCORE PROTEÇÃO VEICULAR")  # card clicado na tela "selecione a empresa" depois do login


def leitura_permitida(url):
    caminho = urlparse(url).path
    return any(p.match(caminho) for p in LEITURA_PERMITIDA)


def esperar(page, acao=None, maximo=8000, quieto=700, pronto=None):
    """Faz a ação e espera o CRM terminar de responder, no lugar das pausas fixas.
    Segue quando nenhuma requisição está pendente há `quieto` ms (e `pronto()`, se vier, é verdadeiro).
    No pior caso espera `maximo` ms depois da ação, o mesmo tempo fixo de antes."""
    pendentes = set()
    eventos = {"request": lambda r: pendentes.add(r), "requestfinished": lambda r: pendentes.discard(r),
               "requestfailed": lambda r: pendentes.discard(r)}
    for nome, f in eventos.items():
        page.on(nome, f)
    try:
        if acao:
            acao()
        fim = time.monotonic() + maximo / 1000
        quieto_desde = time.monotonic()
        while time.monotonic() < fim:
            page.wait_for_timeout(100)
            if pendentes:
                quieto_desde = time.monotonic()
            elif time.monotonic() - quieto_desde >= quieto / 1000:
                try:
                    if not pronto or pronto():
                        return
                except Exception:  # a tela ainda está trocando: tenta de novo
                    pass
    finally:
        for nome, f in eventos.items():
            page.remove_listener(nome, f)


def _apelido_arquivo(texto):
    """"ANCORE PROTEÇÃO VEICULAR" -> "ancore-protecao-veicular" (vira parte de nome de arquivo)."""
    sem_acento = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", sem_acento.lower())).strip("-") or "empresa"


def arquivo_sessao():
    """Uma sessão por servidor E POR EMPRESA. A sessão guarda a empresa já escolhida: um arquivo só para todas
    faria o robô trocar de empresa no .env e continuar lendo os cards da empresa anterior, sem avisar."""
    return config.PASTA_SESSAO / f"{urlparse(config.BASE_URL).hostname}-{_apelido_arquivo(EMPRESA)}.json"


class SessaoExpirada(Exception):
    """O painel inicial abre com a sessão salva, mas o funil mostra "Seu acesso expirou!" e esconde tudo."""


def acesso_expirou(page):
    return page.get_by_text("Seu acesso expirou").first.is_visible()


def esquecer_sessao(carregada_em=None):
    """Apaga a sessão vencida: o próximo abrir() cai no login com janela.
    carregada_em (time.time() de antes de abrir): se outro card já salvou uma sessão nova depois disso, ela fica."""
    with _ENTRANDO:
        arquivo = arquivo_sessao()
        try:
            if carregada_em and arquivo.stat().st_mtime > carregada_em:
                return
        except OSError:
            return
        arquivo.unlink(missing_ok=True)


def _login_automatico(page):
    """Preenche e-mail e senha do .env (login / password) e clica em Acessar."""
    page.locator("input[type=email], input[name*=mail i], input[placeholder*=mail i]").first.fill(config.ENV["login"])
    page.locator("input[type=password]").first.fill(config.ENV["password"])
    page.get_by_role("button", name=re.compile("acessar", re.I)).first.click()


def _esperar_login(ctx, minutos=15, empresa=None):
    """Espera alguma aba chegar em /company/. Com empresa: na tela "selecione a empresa" (/internal/changeCompany)
    clica nela sozinho (a escolha pode trocar ou abrir outra aba)."""
    fim, clicou = time.time() + minutos * 60, set()
    while time.time() < fim:
        if not ctx.pages:
            raise SystemExit("A janela do navegador foi fechada antes do login terminar. Rode de novo e não feche a janela.")
        for aba in ctx.pages:
            if "/company/" in aba.url:
                return aba
            if empresa and "changeCompany" in aba.url and aba.url not in clicou:
                try:
                    aba.get_by_text(empresa, exact=True).first.click(timeout=10_000)
                    clicou.add(aba.url)
                    print(f"   empresa escolhida: {empresa}", flush=True)
                except Exception:  # a lista ainda está carregando: tenta na próxima volta
                    pass
        try:
            ctx.pages[-1].wait_for_timeout(1000)
        except Exception:  # a aba fechou durante a espera: confere as que sobraram
            pass
    raise SystemExit(f"Login não concluído em {minutos:g} minutos.")


def empresa_aberta(page, segundos=15):
    """window.currentCompanyId da aba (ANCORE 147, VALLE 967), como texto; None se a página não disser em `segundos`
    (logo depois do domcontentloaded a variável ainda pode não existir)."""
    fim = time.time() + segundos
    while True:
        try:
            valor = page.evaluate("window.currentCompanyId ?? window.powercrmTenantId ?? null")
        except Exception:  # navegando: tenta de novo
            valor = None
        if valor not in (None, ""):
            return str(valor)
        if time.time() >= fim:
            return None
        page.wait_for_timeout(500)


def garantir_empresa(page, empresa=None, id_esperado=None):
    """Confere se o CRM abriu na empresa deste servidor e, se não, troca pela tela /internal/changeCompany.

    18/12/2026: a sessão da Valle venceu, o login automático entrou SEM passar pela tela "selecione a empresa" (o
    PowerCRM caiu direto na ANCORE, a última usada pelo mesmo login) e o servidor da Valle passou a buscar os cards
    no funil da ANCORE: todo pedido deu "nenhum card encontrado". Devolve True se trocou de empresa (é preciso
    salvar a sessão de novo). Sem id esperado (servidor sem --empresa) não confere nada."""
    empresa = empresa or EMPRESA
    id_esperado = id_esperado or config.EMPRESA_VISUAL.get("id_crm")
    if not id_esperado:
        return False
    atual = empresa_aberta(page)
    if atual == id_esperado:
        return False
    print(f"   CRM aberto na empresa {atual}, não na {id_esperado} ({empresa}): trocando de empresa", flush=True)
    page.goto(f"{config.BASE_URL}/internal/changeCompany", wait_until="domcontentloaded", timeout=60_000)
    page.get_by_text(empresa, exact=True).first.click(timeout=20_000)
    fim = time.time() + 60
    while time.time() < fim:
        aba = next((a for a in page.context.pages if "/company/" in a.url), None)
        if aba and empresa_aberta(aba, segundos=2) == id_esperado:
            if aba is not page:  # a escolha abriu outra aba: segue nela
                page.goto(aba.url, wait_until="domcontentloaded", timeout=60_000)
            break
        page.wait_for_timeout(1000)
    if "/company/" not in page.url:
        page.goto(f"{config.BASE_URL}/company/dashboard", wait_until="domcontentloaded", timeout=60_000)
        page.wait_for_timeout(2000)
    atual = empresa_aberta(page)
    if atual != id_esperado:
        raise SystemExit(f"O PowerCRM continua na empresa {atual} depois de escolher {empresa} ({id_esperado}): "
                         "o login do robô tem acesso a ela?")
    print(f"   empresa trocada: {empresa}", flush=True)
    return True


AVISO_CONFIRMAR_EMAIL = "#emailConfirmationPrompt"


def _fechar_aviso_email(page):
    """Clica em "Agora não" (ou no X); se não der, tira o modal da página. Só fecha a janela: não confirma nada."""
    aviso = page.locator(AVISO_CONFIRMAR_EMAIL)
    try:
        botao = aviso.get_by_role("button", name=re.compile(r"agora n[ãa]o", re.I))
        if botao.count() == 0:
            botao = aviso.locator("button.close, [data-dismiss=modal], [aria-label*=lose i]")
        botao.first.click(timeout=5_000, no_wait_after=True)
        aviso.wait_for(state="hidden", timeout=5_000)
    except Exception:
        page.evaluate("""() => {
            document.querySelector('#emailConfirmationPrompt')?.remove();
            document.querySelectorAll('.modal-backdrop').forEach(e => e.remove());
            if (!document.querySelector('.modal.in, .modal.show')) document.body.classList.remove('modal-open');
        }""")


def dispensar_avisos(ctx):
    """22/12/2026: o PowerCRM passou a abrir o modal "Confirme seu e-mail" (#emailConfirmationPrompt) logo depois do
    login, por cima de tudo: a escolha da empresa e o clique nos cards ficaram bloqueados ("subtree intercepts
    pointer events") e as análises pararam nas duas empresas. Registra em toda aba deste contexto (inclusive as que a
    escolha de empresa abrir depois) um handler que fecha o modal sempre que ele aparecer na frente de uma ação."""

    def registrar(page):
        try:
            page.add_locator_handler(page.locator(AVISO_CONFIRMAR_EMAIL), _fechar_aviso_email)
        except Exception:
            pass

    for page in ctx.pages:
        registrar(page)
    ctx.on("page", registrar)


def tem_credenciais():
    return bool(config.ENV.get("login") and config.ENV.get("password"))


def _falhou_sem_tela(ctx, motivo):
    """Sem tela não há janela de socorro: guarda a foto da página para entender o que houve e para o card com o motivo."""
    foto = config.PASTA_SAIDA / "logs" / f"login_falhou-{time.strftime('%Y%m%d-%H%M%S')}.png"
    try:
        foto.parent.mkdir(parents=True, exist_ok=True)
        ctx.pages[-1].screenshot(path=str(foto))
    except Exception:
        foto = None
    raise SystemExit(f"Login automático do PowerCRM falhou ({motivo})" + (f": veja {foto}" if foto else "")
                     + ". Confira login/password/empresa no .env.")


def abrir(playwright, headless=True, login_automatico=False, _sem_janela_tentado=False):
    with _ENTRANDO:
        return _abrir(playwright, headless, login_automatico, _sem_janela_tentado)


def _abrir(playwright, headless=True, login_automatico=False, _sem_janela_tentado=False):
    """Usa a sessão salva, sem janela (headless). Sessão vencida ou ausente:
    - login_automatico (e login/password no .env): entra sozinho SEM janela, escolhe a empresa do .env (empresa=,
      padrão ANCORE PROTEÇÃO VEICULAR) e salva a sessão. Se em 3 minutos não chegar ao CRM: no servidor sem tela
      (SEM_TELA) o card dá erro com o motivo; no PC com tela abre a janela para alguém terminar;
    - senão: abre a janela para o login manual (sem tela: erro)."""
    estado = arquivo_sessao()
    automatico = login_automatico and tem_credenciais()
    headless = headless or SEM_TELA
    browser = playwright.chromium.launch(headless=headless)
    ctx = browser.new_context(
        storage_state=str(estado) if estado.exists() else None,
        viewport={"width": 1500, "height": 900},
        accept_downloads=True,
    )
    dispensar_avisos(ctx)
    page = ctx.new_page()
    # O PowerCRM (ou a Cloudflare na frente dele) às vezes demora mais de 30 s para abrir (01/12/2026 08:52):
    # tenta 3 vezes antes de dar erro no card. Cada tentativa numa aba nova: repetir o goto na mesma aba, com a
    # navegação anterior ainda pendente, dá net::ERR_ABORTED.
    for tentativa in range(3):
        try:
            esperar(page, lambda: page.goto(f"{config.BASE_URL}/company/dashboard", wait_until="domcontentloaded",
                                            timeout=45_000), maximo=3000)
            break
        except PWErro as e:  # timeout ou erro de rede (TimeoutError é filho de Error)
            motivo = str(e).splitlines()[0][:120]
            if tentativa == 2:
                browser.close()
                raise SystemExit(f"PowerCRM não abriu em 3 tentativas (site lento ou fora do ar): {motivo}")
            print(f"   PowerCRM não abriu ({motivo}), tentando de novo ({tentativa + 2}/3)", flush=True)
            page.close()
            page = ctx.new_page()
    if "/company/" not in page.url:
        if not automatico:
            if SEM_TELA:
                browser.close()
                raise SystemExit("Sessão do PowerCRM vencida e servidor sem tela: ponha login e password no .env.")
            if headless:  # login manual precisa de janela
                browser.close()
                return abrir(playwright, headless=False, login_automatico=login_automatico, _sem_janela_tentado=True)
        elif headless and _sem_janela_tentado and not SEM_TELA:  # o automático sem janela já falhou: janela
            browser.close()
            return abrir(playwright, headless=False, login_automatico=login_automatico, _sem_janela_tentado=True)

        def socorro(motivo):
            if SEM_TELA:
                _falhou_sem_tela(ctx, motivo)
            print(f"   {motivo}: abrindo a janela para terminar o login", flush=True)
            browser.close()
            return abrir(playwright, headless=False, login_automatico=login_automatico, _sem_janela_tentado=True)

        if automatico:
            print(">>> Sessão do PowerCRM vencida: entrando com o login do .env" + (" (sem janela)" if headless else ""), flush=True)
            try:
                _login_automatico(page)
            except Exception as e:  # a tela de login mudou
                if headless:
                    return socorro(f"não achou os campos de login: {str(e)[:120]}")
        if headless:
            try:
                page = _esperar_login(ctx, minutos=3, empresa=EMPRESA)
            except SystemExit:
                return socorro("não chegou ao CRM em 3 minutos (senha errada? empresa não encontrada?)")
        else:
            print(">>> Aguardando o login (selecionar a empresa, se pedir). Até 15 minutos. Não feche a janela.", flush=True)
            page = _esperar_login(ctx, empresa=EMPRESA if automatico else None)
        page.wait_for_timeout(3000)
        garantir_empresa(page)
        config.PASTA_SESSAO.mkdir(parents=True, exist_ok=True)
        ctx.storage_state(path=str(estado))
        print(f"Sessão salva em {estado}")
    elif garantir_empresa(page):  # sessão salva aberta na empresa errada (de antes desta conferência)
        config.PASTA_SESSAO.mkdir(parents=True, exist_ok=True)
        ctx.storage_state(path=str(estado))
        print(f"Sessão salva em {estado}")
    return browser, ctx, page


# Gravação liberada só durante o clique em Salvar do card de teste, e só se a requisição citar esse card.
# {"codigos": {"62qVR7BlEy", "45669780"}} enquanto liberado; None no resto do tempo.
LIBERAR_CARD = {"codigos": None}
GRAVADOS = []


def _do_card_liberado(request):
    codigos = LIBERAR_CARD["codigos"]
    if not codigos:
        return False
    texto = request.url + (request.post_data or "")
    return any(c in texto for c in codigos)


def proteger(ctx):
    """Cancela gravações no powercrm (fora a lista de leitura), exceto no beta em modo teste."""

    def handler(route, request):
        host = urlparse(request.url).hostname or ""
        grava = request.method not in ("GET", "HEAD", "OPTIONS")
        if grava and host.endswith("powercrm.com.br") and _do_card_liberado(request):
            GRAVADOS.append({"metodo": request.method, "url": request.url, "corpo": (request.post_data or "")[:5000]})
            print(f"  [GRAVANDO no card de teste] {request.method} {request.url[:120]}")
            return route.continue_()
        if grava and host.endswith("powercrm.com.br") and not config.PODE_GRAVAR and not leitura_permitida(request.url):
            BLOQUEADOS.append({"metodo": request.method, "url": request.url, "corpo": (request.post_data or "")[:5000]})
            print(f"  [bloqueado] {request.method} {request.url[:120]}")
            return route.abort()
        return route.continue_()

    ctx.route("**/*", handler)
