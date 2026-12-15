# Dar start numa empresa nova — passo a passo

Lista literal de **todo** dado necessário, na ordem em que precisa existir. Cada passo diz: **o dado**, **quem fornece**,
**onde ele entra hoje**, **o que quebra sem ele**.

Modelo mantido: **tudo continua indo no prompt da IA**. Nada aqui tira decisão da IA. O que muda é só isto: existe uma
lista fechada, e dá para rodar um comando que diz em que passo você está.

> Conferir a qualquer momento:
> `python -I checklist_empresa.py <raiz do projeto> "<nome da associação no card>"`
> Ele percorre os 23 passos abaixo e marca `[ok]` / `[FALTA]`. Não imprime senha nem chave, só "preenchido" ou "VAZIO".

---

## Resumo: 4 blocos, 23 passos

| Bloco | Passos | Sem ele | Quem resolve |
|---|---|---|---|
| 1 · Acesso | 1 a 4 | o robô não entra no CRM | TI + administrador do PowerCRM |
| 2 · Configuração do CRM | 5 a 11 | ele entra e não acha card | quem administra o funil |
| 3 · Regras de negócio | 12 a 21 | ele acha o card e não sabe conferir | gestor comercial + analista experiente |
| 4 · Validação | 22 a 23 | ninguém sabe se está certo | analista experiente |

Tempo honesto: blocos 1 e 2 saem em **um dia**. O bloco 3 é o que leva semanas, porque depende de gente responder.
O passo 12 (tabelas do CRM) sozinho trava todos os outros.

```
  acesso ──► configuração ──► regras ──► validação ──► produção
  1 dia       1 dia         semanas      2 a 3 dias
                               ▲
                     é aqui que o start empaca
```

---

## BLOCO 1 — ACESSO

### Passo 1 — Nome da empresa, letra por letra, como aparece na tela "selecione a empresa"
- **Quem fornece:** print da tela do CRM depois do login.
- **Onde entra:** `.env` → `empresa=`
- **Formato:** o texto exato, com acento e maiúscula. Ex.: `ANCORE PROTEÇÃO VEICULAR`.
- **Sem ele:** o robô não passa da tela de seleção. Ele clica procurando **texto exato** (`get_by_text(empresa, exact=True)`);
  um acento ou um espaço a mais e o login falha, com a foto da tela em `robo/saida/logs/login_falhou-*.png`.
- **Como conferir:** `/admin` mostra a sessão do CRM depois de um login bem-sucedido.

### Passo 2 — Usuário e senha de um login que tenha acesso a essa empresa
- **Quem fornece:** TI / administrador do PowerCRM.
- **Onde entra:** `.env` → `login=` e `password=` (fora do Git, nunca no chat).
- **Sem ele:** nada roda.
- **Atenção:** tem de ser um login que **veja as duas empresas**, senão trocar de empresa exige trocar de usuário.

### Passo 3 — Endereço do PowerCRM
- **Quem fornece:** já é conhecido, igual para todas as empresas.
- **Onde entra:** `.env` → `powercrm=` (padrão `https://app.powercrm.com.br/`), e `powercrm_beta=` para teste.
- **Nada a coletar.**

### Passo 4 — Chaves de IA e senha do /admin
- **Quem fornece:** já existem, **não mudam por empresa**.
- **Onde entra:** `.env` → `api_gpt`, `anthropic_api_key`, `apigoogle`, `admin_senha`.
- **Sem `admin_senha`:** a página `/admin` fica desligada (responde 503).

---

## BLOCO 2 — CONFIGURAÇÃO DO CRM

### Passo 5 — Código do funil de vendas da empresa
- **Quem fornece:** a própria URL do funil no CRM: `/company/pipeline?...&funnel=<código>`.
- **Onde entra:** `robo/config.py` → `FUNIL_VENDAS` (hoje `5018e464-ff6a-4663-a928-553468fc9228`).
- **Sem ele:** o robô lê o funil errado ou nenhum.
- **Limite de hoje, importante:** esse código está **fixo no código**, um só. Para rodar uma segunda empresa ele precisa
  sair do `config.py` e ir para o `.env` (ou para a pasta da empresa). É uma linha de código, não é reforma.

### Passo 6 — Códigos das tags que definem quais cards o robô olha
- **Quem fornece:** a URL do funil já filtrado: `&tagDynamic=26770,26990`.
- **Onde entra:** `robo/config.py` → `TAGS_ANALISAR` (hoje `26770` = PENDÊNCIAS LEVES, `26990` = CADASTRO COMPLETO).
- **Formato:** números, em texto. São ids internos do CRM, **não** o nome da tag.
- **Sem ele:** "nenhum card encontrado" em todo pedido.

### Passo 7 — Códigos das etapas de vistoria
- **Quem fornece:** mesma URL: `&inspection=3,4`.
- **Onde entra:** `robo/config.py` → `VISTORIA` (hoje `3` = Em aprovação, `4` = Retornadas).

### Passo 8 — Nome de **todas** as analistas da empresa
- **Quem fornece:** a lista de tags de analista no CRM.
- **Onde entra:** `robo/config.py` → `NOMES_ANALISTAS` (hoje 18 nomes).
- **Sem ele:** analista nova que não está na lista → **o robô abre os cards dela**, porque não reconhece a tag como
  "card de analista". É o jeito mais fácil de o robô fazer trabalho que não devia.
- **Manutenção:** toda contratação e todo desligamento mexe aqui. Vale um lembrete mensal.

### Passo 9 — Quais analistas o robô pode atender
- **Quem fornece:** decisão da gestão.
- **Onde entra:** `robo/config.py` → `ANALISTAS_LIBERADAS` (hoje `BARBARA`, `CINTIA`).
- **Comece pequeno:** uma ou duas analistas na empresa nova, por algumas semanas.

### Passo 10 — Nome exato dos espaços de foto da vistoria
- **Quem fornece:** a tela de vistoria do CRM **daquela empresa**.
- **Onde entra:** `robo/regras.py` → `FOTOS_OBRIGATORIAS` (7 espaços: Documento CNH, Documento do veículo,
  Comprovante de endereço, Número do chassi, Frente, Traseira, Painel com registro e km).
- **Sem ele:** se a empresa nova chamar o espaço de "CNH" em vez de "Documento CNH", **todo card** sai com
  "faltando: Documento CNH". Falso erro em 100% dos casos.

### Passo 11 — Nome da associação como aparece no campo "Cooperativa" do card
- **Quem fornece:** abrir um card da empresa e ler o campo.
- **Onde entra:** não é configuração, é **a chave de ligação**: o nome da aba da planilha de vencimentos precisa estar
  **contido** nesse texto (`sem_acento(aba) in sem_acento(cooperativa)`).
- **Sem ele:** a conferência de vencimento simplesmente não acontece (passo 21).

---

## BLOCO 3 — REGRAS DE NEGÓCIO

Tudo deste bloco vai **inteiro para o prompt da IA**, do jeito que você decidiu. Hoje são 50.381 caracteres
(~12.600 tokens) por card. Acrescentar uma empresa não dobra esse número: só troca o conteúdo.

### Passo 12 — Lista das tabelas cadastradas no CRM: regional, código, nome exato, cota %
- **Quem fornece:** o próprio CRM. Abrir um card, abrir o select **Cotações → Planos** e copiar a lista inteira,
  **uma vez por regional**.
- **Onde entra:** aba `TABELAS_CRM` da `BASE REGRAS ROBO CADASTRO.xlsx` (hoje 86 linhas).
- **Formato:** `Regional | Código | Nome da tabela | Cota % | Variação | Situação`.
- **Sem ele:** **para tudo.** É a única aba que o código confere de verdade (`decidir_tabela.py:258`). A IA não tem para
  qual código apontar, e nada pode ser validado.
- **Este é o passo que trava o start.** Se for fazer um só primeiro, é este.

### Passo 13 — Tabela de aceitação
- **Quem fornece:** a empresa (PDF ou planilha oficial).
- **Onde entra:** `robo/regras/tabela_aceitacao_<data>.txt` (hoje 572 linhas, 515 regras, 81 marcas).
- **Formato:** segmento (leves/pick-ups/motos), marca, modelo, faixa de ano, categoria (NORMAIS/ESPECIAIS/FLAT), cota.
- **Cuidado que custa caro:** a faixa de ano é o que decide. `HILUX (2004 acima)` → PICK-UPS NORMAIS 6% e
  `HILUX (ATÉ 2003)` → TABELA FLAT 4%. Mesmo nome, resultado oposto. Precisa vir **com** as faixas, não só os modelos.
- **Precisa de linha "TODOS OS OUTROS"** por segmento, senão modelo fora da lista não tem resposta.

### Passo 14 — Tabela de preço DENTRO
- **Quem fornece:** a empresa.
- **Onde entra:** PDF na raiz do projeto, com nome que case com `*TABELA PREÇO DENTRO*.pdf`.
- **Formato:** faixa de valor × Ouro / Prata / Bronze, mais a entrada mínima.

### Passo 15 — Tabela de preço FORA
- Igual ao passo 14, nome casando com `*TABELA PREÇO FORA*.pdf`.
- **Nota de hoje:** os PDFs chamados "VALLE" têm o conteúdo da ANCORE. O nome só aparece como fonte no resultado,
  não muda a conta — mas confunde quem for mexer.

### Passo 16 — De que página do PDF sai cada código de tabela
- **Quem fornece:** conferência manual, uma vez por PDF.
- **Onde entra:** `robo/regras.py` → `PAGINA_PRECO`.
- **Situação real:** `{"01": 1}`. **Só a tabela 01 tem página mapeada.** Nas outras, a mensalidade não é conferida —
  fica "não verificável" em silêncio. É um buraco que já existe na ANCORE, e vai junto para a empresa nova.

### Passo 17 — Regional: cidades DENTRO, estados aceitos, cidades não cobertas
- **Quem fornece:** gestor comercial.
- **Onde entra:** aba `REGIONAL` (hoje 152 linhas). É a **outra** aba lida em código (`regras.py:47`).
- **Formato:** cidade, UF, regional (DENTRO / FORA / PERNAMBUCO / SP FORA / SP2 FORA / RIBEIRÃO PRETO / CAMINHÕES / NEGAR).

### Passo 18 — Ordem de decisão: qual critério manda em qual
- **Quem fornece:** gestor comercial + analista experiente, conversando.
- **Onde entra:** aba `ESCOLHA_TABELA` (hoje 26 linhas).
- **O que é:** a sequência de perguntas que leva do card até a tabela (é moto? é aplicativo? que regional? que faixa de ano?).
- **Sem ele:** a IA inventa a própria ordem e acerta mais ou menos.

### Passo 19 — Exceções já decididas
- **Quem fornece:** analista experiente.
- **Onde entra:** aba `EXCECOES` (hoje 6 linhas).
- **O que é:** o caso em que o documento vale mais que a tabela de aceitação. Ex.: GEELY EX5, que não está na aceitação.

### Passo 20 — Ajustes dos gestores, **com data de início e fim**
- **Quem fornece:** comunicados da gestão.
- **Onde entra:** aba `AJUSTES` (hoje 18 linhas).
- **Ex.:** motos +R$ 5, leves +R$ 6.
- **Sem a data:** ninguém sabe se o ajuste ainda vale, e o robô confere contra um preço velho.

### Passo 21 — Calendário de vencimentos da associação, com as antecipações marcadas
- **Quem fornece:** financeiro da empresa.
- **Onde entra:** uma aba nova na `VENCIMENTOS DAS ASSOCIAÇÕES*.xlsx`, com o nome **contido** no campo Cooperativa (passo 11).
- **Formato:** uma linha por mês: data de corte → dia de vencimento, e a marca de antecipação onde houver.
- **Situação real:** a aba VALLE vai até **22/10/2026**, ou seja, já venceu. Quando a planilha acaba, o robô deduz pelo
  padrão mensal e avisa "deduzido · atualize a planilha". Funciona, mas é dedução, não regra.
- **Vale a pena:** pedir o calendário **do ano inteiro** de uma vez, já com as antecipações, em vez de mês a mês.

### Passo 21b — Regras numéricas que hoje estão **dentro do código**
Não é planilha: é Python. Para a empresa nova, alguém precisa **confirmar se cada uma vale igual**. Se não valer,
é alteração de código, não de planilha.

| Regra | Valor hoje | Onde |
|---|---|---|
| Estados negados | AC, AP, AM, PA, RO, RR | `regras.py` → `UF_NEGADAS` |
| Cidades de PE isentas de rastreador | 28 cidades | `regras.py` → `PE_ISENTAS` |
| Cilindrada que obriga rastreador | acima de 501 cc | `regras.py` |
| Idade máxima do veículo | 20 anos (30 para caminhão) | `regras.py` |
| Valor que obriga rastreador | acima de R$ 150 mil (R$ 75 mil no SP2 FORA) | `regras.py` |
| Exceção de marca | BYD sempre com rastreador | `regras.py` |
| Limite de depreciação | 30% abaixo da FIPE | `regras.py` |

### Passo 21c — O que cada plano cobre (Ouro / Prata / Bronze)
- **Pode vir depois.** Não trava o start.
- **Hoje não existe lugar nenhum no robô para isso** — está só como imagem dentro do PDF de preço. O robô confere o
  preço do plano, não o que o plano cobre.

---

## BLOCO 4 — VALIDAÇÃO

### Passo 22 — Cards reais já conferidos à mão, com o resultado esperado
- **Quem fornece:** analista experiente da empresa nova.
- **Onde entra:** aba `CASOS_TESTE` (hoje 20 casos na ANCORE; **meta de 30 a 50 por empresa**).
- **Formato:** marca, modelo, ano, combustível, câmbio, aplicativo, cidade/UF, FIPE, **tabela esperada, cota esperada,
  mensalidade esperada**.
- **Sem ele:** o robô roda e ninguém consegue dizer se está certo. Este é o passo que as pessoas pulam e depois custa caro.

### Passo 23 — Rodar, comparar, só então ligar
1. `python -m robo.testar_feedback` — regressão, 29 casos, **roda sem IA**. Tem de dar 29/29.
2. `python -m robo.lote` — 10 cards reais da empresa, **só leitura**, comparados um a um com o que a analista decidiria.
3. Teste de gravação **só** em `https://beta.powercrm.com.br` (`robo_modo=teste`).
4. Com os três ok: trocar `empresa=` no `.env` e reiniciar o serviço.

---

## O que, hoje, não está pronto para a segunda empresa

Três coisas, pequenas, mas reais. Nenhuma é reforma de arquitetura.

| O quê | Por quê | Tamanho |
|---|---|---|
| `FUNIL_VENDAS`, `TAGS_ANALISAR`, `VISTORIA`, `NOMES_ANALISTAS` estão fixos no `config.py` | cabe **uma** empresa por vez | mover para o `.env`: poucas linhas |
| A planilha de regras é **uma só**, sem coluna de empresa | duas empresas = duas planilhas, ou uma coluna "empresa" | escolher um dos dois |
| A sessão do navegador | **já corrigido** no clone local: o arquivo de sessão agora é por servidor **e** por empresa. Sem isso, trocar de empresa reaproveitava a sessão da anterior e o robô lia os cards da empresa errada | feito, não subiu para o servidor |

---

## Verificação feita (14/12/2026)

`checklist_empresa.py` rodado contra o clone do projeto, associação `VALLE`:

- **18 de 23 passos ok.**
- Faltando: passos 1, 2 e 4 (**esperado**: o `.env` não está no Git, então o clone não tem; no servidor estão preenchidos),
  passo 16 (`PAGINA_PRECO` com um código só — **buraco real**) e passo 21 (aba VALLE vencida em 22/10/2026 — **real**).
- Pode vir depois: passo 21c (coberturas dos planos).

**Não verificado:** o estado do `.env` e do commit no servidor de produção (sem acesso por SSH daqui), e se o nome da
Valle na tela de seleção do CRM é exatamente `VALLE PROTEÇÃO VEICULAR`. O passo 1 depende de um print dessa tela.
