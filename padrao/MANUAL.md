# Empresas no padrão · manual único

Atualizado em 15/12/2026. Substitui os 4 manuais que existiam aqui (`PADRAO-DADOS-POR-EMPRESA.md`,
`NOVA-EMPRESA-PASSO-A-PASSO.md`, `CRIAR-EMPRESA-DO-ZERO.md`, `COMO-PADRONIZAR.md`), que diziam a mesma coisa
três vezes e já tinham trechos vencidos. Todo número aqui é saída real de comando, não estimativa.

---

## 1. A ideia em uma linha

Cada empresa é **uma pasta com um `config.yaml` e 10 planilhas CSV**. Um programa só (`carregador.py`) lê a pasta,
recusa dado errado e monta o texto que vai no prompt da IA. Se ele diz `NAO PODE SUBIR`, a empresa não entra no ar —
de propósito.

```
padrao/
  carregador.py          <- o único programa que lê regra. Trava o que estiver errado
  MANUAL.md              <- este arquivo
  scripts/               <- 10 ferramentas de linha de comando (seção 9)
  empresas/
    _modelo/             <- cópia em branco: o molde de toda empresa nova
    exemplo/             <- empresa fictícia completa que passa limpa, para tirar dúvida de formato
    ancore/
      config.yaml        <- nome exato no CRM, funil, tags, analistas
      manifesto.json     <- gerado: quantas linhas tem cada bloco e o que falta
      regras/            <- os CSV
    valle/
```

**Dado de empresa nenhuma é emprestado.** Nenhum bloco é lido da pasta de outra empresa, nem por configuração.
Duas empresas podem ter tabelas parecidas, mas "parecidas" não é "iguais", e dado emprestado faz o robô conferir o
card de uma empresa com a tabela da outra sem ninguém ver — o erro só aparece no cadastro errado.

---

## 2. Criar uma empresa nova: quatro comandos

```
1)  python -I padrao/scripts/nova_empresa.py padrao/empresas protegecar "PROTEGE CAR PROTEÇÃO VEICULAR"
2)  python -I padrao/scripts/formulario_empresa.py padrao/empresas protegecar FORMULARIO-PROTEGECAR.xlsx
        -> manda a planilha para o gestor da empresa nova preencher
3)  python -I padrao/scripts/importar_formulario.py FORMULARIO-PROTEGECAR.xlsx padrao/empresas protegecar
4)  python -I padrao/carregador.py padrao/empresas protegecar --prompt
```

O comando 3 já roda o 4 sozinho e diz na hora se a empresa pode subir. O 4 separado só serve para ver o texto que
vai no prompt. Nenhum desses passos mexe no CRM e nenhum depende da IA.

Entre o 2 e o 3 está a única parte que não é técnica: **alguém da empresa precisa responder os dados.** É aí que o
processo demora, e é por isso que a planilha existe — ela é a lista de perguntas.

```
nova_empresa.py        cria a pasta vazia no padrão          (segundos)
formulario_empresa.py  gera a planilha de perguntas          (segundos)
   ↓
o gestor preenche no Excel                                   ← aqui está o tempo de verdade
   ↓
importar_formulario.py grava os CSV e já confere              (segundos)
   ↓
PODE SUBIR / NÃO PODE SUBIR, com o motivo linha a linha
```

### O que o gestor recebe no comando 2

- uma aba **LEIA-ME** com a ordem de preenchimento e quem costuma ter cada dado;
- uma aba por bloco, com as colunas certas já na linha 1;
- **um comentário em cada título de coluna** dizendo o que preencher e quais valores são aceitos — esse texto é lido
  das travas do próprio programa, então nunca fica desatualizado;
- duas ou três **linhas de exemplo em amarelo** em cada aba, que o importador joga fora sozinho.

Ele preenche no Excel, como já está acostumado. Ninguém abre CSV, ninguém mexe em banco.

### Como o comando 3 reage a erro (saída real)

Formulário preenchido à mão com dois enganos de propósito: o gestor esqueceu o nome curto da empresa em duas linhas
e escreveu o código da tabela como `1` em vez de `01`.

```
  aceitacao            2 linhas (+3 de exemplo descartadas)
  ...
  abas entregues em branco: coberturas
9 arquivo(s) gravado(s) em padrao\empresas\protegecar
======================================================================
ERRO: regras/tabelas_crm.csv linha 2 recusada (CHECK constraint failed:
      length(codigo) = 2 AND codigo GLOB '[0-9][0-9]'): DENTRO · 1 · LEVES
ERRO: tabelas_crm: a regional 'DENTRO' vale para 3 cidade(s) em regional.csv e não tem
      NENHUMA tabela do CRM cadastrada.

NAO PODE SUBIR: 2 erro(s), 1 aviso(s)
```

Três coisas aconteceram sozinhas: as 27 linhas de exemplo foram descartadas, as duas linhas sem o nome curto foram
carimbadas, e o código `1` foi **recusado** com o número da linha e o conteúdo. O erro seguinte mostra o estrago em
cascata: sem aquela tabela, as 3 cidades DENTRO ficam sem tabela nenhuma para escolher. Corrigido para `01` e
reimportado: `PODE SUBIR: 0 erro(s), 1 aviso(s)` — o aviso que sobra é o bloco opcional de coberturas em branco.

### A empresa `exemplo`, quando a dúvida for "mas preenchido como?"

```
EMPRESA exemplo · "EXEMPLO PROTEÇÃO VEICULAR" no CRM · carregada em 26 ms
  [ok] aceitacao 10 · precos 16 · cotas 10 · tabelas_crm 8 · regional 6
  [ok] vencimentos 25 · escolha_tabela 8 · ajustes 4 · excecoes 3 · coberturas 12
Total de linhas de regra: 102
PODE SUBIR: 0 erro(s), 0 aviso(s)
```

**102 linhas bem preenchidas já fazem uma empresa inteira subir.** O volume da ANCORE (1.930 linhas) é tamanho de
catálogo, não exigência do padrão. Uma empresa que aceita 30 modelos e atende 10 cidades cabe em umas 120 linhas.
Os dados dela são inventados e marcados com `EXEMPLO FICTICIO` na coluna de origem; ela também é a fonte das linhas
amarelas do formulário (muda o exemplo, muda a planilha).

---

## 3. Tudo que precisa ser levantado, e quem tem

Conferir em que passo você está, a qualquer momento:

```
python -I padrao/scripts/checklist_empresa.py . "<nome da associação no card>"
```

Ele marca `[ok]` / `[FALTA]` passo a passo. Não imprime senha nem chave, só "preenchido" ou "VAZIO".
Hoje, rodado na raiz do projeto: **obrigatórios faltando 1** (o `PAGINA_PRECO`, seção 8) e **1 que pode vir depois**
(coberturas).

| Bloco | Sem ele | Quem resolve | Prazo honesto |
|---|---|---|---|
| 1 · Acesso | o robô não entra no CRM | TI + administrador do PowerCRM | 1 dia |
| 2 · Configuração do CRM | ele entra e não acha card | quem administra o funil | 1 dia |
| 3 · Regras de negócio | acha o card e não sabe conferir | gestor comercial + analista experiente | **semanas** |
| 4 · Validação | ninguém sabe se está certo | analista experiente | 2 a 3 dias |

O bloco 3 é o que empaca, porque depende de gente responder. Dentro dele, **`tabelas_crm` sozinho trava todos os
outros**: se for levantar um só primeiro, é esse.

### Bloco 1 — acesso

| O dado | Onde entra | Sem ele |
|---|---|---|
| **Nome da empresa letra por letra**, como aparece em "selecione a empresa" | `.env` → `empresa=` e `config.yaml` → `empresa.nome` | o robô não passa da tela de seleção. Ele clica por **texto exato**; um acento ou espaço a mais e o login falha, com a foto em `robo/saida/logs/login_falhou-*.png` |
| Usuário e senha com acesso a essa empresa | `.env` → `login=`, `password=` | nada roda. Tem de ser um login que **veja as duas empresas**, senão trocar de empresa exige trocar de usuário |
| Endereço do PowerCRM | `.env` → `powercrm=` (padrão `https://app.powercrm.com.br/`) | já é conhecido, igual para todas |
| Chaves de IA e senha do /admin | `.env` → `api_gpt`, `anthropic_api_key`, `apigoogle`, `admin_senha` | já existem e **não mudam por empresa**. Sem `admin_senha` o `/admin` responde 503 |

### Bloco 2 — configuração do CRM

Tudo isto sai da própria URL do funil filtrado no CRM.

| O dado | Onde entra | Valor de hoje | Sem ele |
|---|---|---|---|
| Código do funil de vendas | `robo/config.py` → `FUNIL_VENDAS` | `5018e464-ff6a-...` | lê o funil errado ou nenhum |
| Tags que definem quais cards olhar | `robo/config.py` → `TAGS_ANALISAR` | `26770` PENDÊNCIAS LEVES, `26990` CADASTRO COMPLETO | "nenhum card encontrado" em todo pedido |
| Etapas de vistoria | `robo/config.py` → `VISTORIA` | `3` Em aprovação, `4` Retornadas | — |
| Nome de **todas** as analistas | `robo/config.py` → `NOMES_ANALISTAS` | 18 nomes | analista nova fora da lista → **o robô abre os cards dela**, porque não reconhece a tag como "card de analista". Toda contratação mexe aqui |
| Quais analistas o robô atende | `robo/config.py` → `ANALISTAS_LIBERADAS` | `BARBARA`, `CINTIA` | comece com uma ou duas na empresa nova, por algumas semanas |
| Nome exato dos espaços de foto da vistoria | `robo/regras.py` → `FOTOS_OBRIGATORIAS` | 7 espaços | se a empresa chamar de "CNH" em vez de "Documento CNH", **todo card** sai com "faltando: Documento CNH". Falso erro em 100% dos casos |
| Nome da associação no campo **Cooperativa** do card | não é configuração, é a chave de ligação: o nome da aba da planilha de vencimentos precisa estar **contido** nesse texto | — | a conferência de vencimento simplesmente não acontece |

> **Limite de hoje:** os quatro primeiros estão **fixos no `config.py`**, um valor só. Rodar uma segunda empresa
> exige tirá-los de lá e pôr no `.env` ou na pasta da empresa. É uma linha de código cada, não é reforma.

### Bloco 3 — as regras de negócio (os 10 CSV)

Vai **inteiro para o prompt da IA**. Acrescentar uma empresa não dobra esse número: só troca o conteúdo.

| # | Arquivo | O que é, em uma frase | Quem costuma ter | Trava? |
|---|---|---|---|:---:|
| 1 | `tabelas_crm.csv` | as tabelas que existem no PowerCRM: código de 2 dígitos + nome exato + cota % | quem administra o CRM | **sim** |
| 2 | `regional.csv` | quais cidades são DENTRO, quais estados são FORA, quais negar | diretoria / gestor comercial | **sim** |
| 3 | `escolha_tabela.csv` | a ordem das perguntas que decide a tabela (é moto? é aplicativo? que regional? que faixa de ano?) | você, junto com o gestor | **sim** |
| 4 | `aceitacao.csv` | que modelo entra em que categoria (normal/especial/flat) e a cota dele | gestor de aceitação | **sim** |
| 5 | `precos.csv` | mensalidade Ouro/Prata/Bronze por faixa e regional, e a entrada mínima | comercial | **sim** |
| 6 | `cotas.csv` | cota de participação por faixa (valor fixo nas baixas, % nas altas) | comercial | **sim** |
| 7 | `vencimentos.csv` | liberado a partir de tal dia vence em tal data, com a antecipação marcada | financeiro | **sim** |
| 8 | `ajustes.csv` | os combinados que não estão em tabela nenhuma, **com data de início e fim** | gestores | **sim** |
| 9 | `excecoes.csv` | o que fazer quando dois dados brigam entre si | gestores, por escrito | **sim** |
| 10 | `coberturas.csv` | o que cada plano cobre | comercial | não |

Detalhes que custam caro se passarem batido:

- **`tabelas_crm`** sai do próprio CRM: abrir um card, abrir o select **Cotações → Planos** e copiar a lista inteira,
  **uma vez por regional**. É a única aba que o código confere de verdade.
- **`aceitacao`** precisa vir **com as faixas de ano**, não só os modelos: `HILUX (2004 acima)` → PICK-UPS NORMAIS 6%
  e `HILUX (ATÉ 2003)` → TABELA FLAT 4%. Mesmo nome, resultado oposto. E precisa de uma linha
  **"TODOS OS OUTROS"** por segmento, senão modelo fora da lista não tem resposta.
- **`ajustes` sem a data** de validade: ninguém sabe se o ajuste ainda vale e o robô confere contra preço velho.
- **`vencimentos`**: pedir o calendário **do ano inteiro** de uma vez, já com as antecipações, em vez de mês a mês.
  Antecipação é **exceção**, não é o vencimento do período — só vale com autorização da diretoria, print anexado e a
  frase no contrato. Ela fica no arquivo porque o analista precisa saber que existe, mas não entra na conta do
  vencimento normal (coluna `excecao` = `ANTECIPACAO`).

### Regras numéricas que estão **dentro do código**, não em planilha

Para a empresa nova alguém precisa **confirmar se cada uma vale igual**. Se não valer, é alteração de código.

| Regra | Valor hoje | Onde |
|---|---|---|
| Estados negados | AC, AP, AM, PA, RO, RR | `regras.py` → `UF_NEGADAS` |
| Cidades de PE isentas de rastreador | 28 cidades | `regras.py` → `PE_ISENTAS` |
| Cilindrada que obriga rastreador | acima de 501 cc | `regras.py` |
| Idade máxima do veículo | 20 anos (30 para caminhão) | `regras.py` |
| Valor que obriga rastreador | acima de R$ 150 mil (R$ 75 mil no SP2 FORA) | `regras.py` |
| Exceção de marca | BYD sempre com rastreador | `regras.py` |
| Limite de depreciação | 30% abaixo da FIPE | `regras.py` |

### Bloco 4 — validação, antes de ligar

1. **Cards reais já conferidos à mão**, com o resultado esperado: marca, modelo, ano, combustível, câmbio,
   aplicativo, cidade/UF, FIPE, **tabela esperada, cota esperada, mensalidade esperada**. Hoje há 20 casos na ANCORE;
   a meta é **30 a 50 por empresa**. É o passo que as pessoas pulam e depois custa caro: sem ele o robô roda e
   ninguém consegue dizer se está certo.
2. `python -m robo.testar_feedback` — regressão, **36 casos, roda sem IA**. Tem de dar 36/36.
3. `python -m robo.lote` — 10 cards reais da empresa, **só leitura**, comparados um a um com o que a analista decidiria.
4. Gravação **só** em `https://beta.powercrm.com.br` (`robo_modo=teste`).
5. Com tudo ok: trocar `empresa=` no `.env` e reiniciar o serviço.

---

## 4. As regras do formato

| Regra | Por quê |
|---|---|
| CSV com **vírgula**, UTF-8, cabeçalho na 1ª linha | abre no Excel e no Sheets, e o Git mostra o que mudou linha por linha |
| Coluna `empresa_slug` em toda linha | o mesmo arquivo pode ser lido junto com o de outra empresa sem misturar |
| Nome de coluna sem acento e sem espaço | evita `Pág. PDF` virar nome quebrado no código |
| Percentual sempre decimal (4% = `0.04`) | dinheiro fica em reais com ponto |
| Faixa sempre em duas colunas numéricas `_de` e `_ate` | antes a faixa era texto (`"R$15.001 à R$20 MIL"`) e precisava ser adivinhada por expressão regular |
| Data sempre `AAAA-MM-DD` | a planilha de vencimentos tem 17 abas em 6 formatos diferentes de data |
| Uma linha = um fato | nada de célula com duas informações nem coluna que só existe em algumas abas |
| Coluna `fonte` e `atualizado_em` | o laudo pode dizer de onde saiu o número e de quando ele é |

**CSV é o único dono do dado.** O banco SQLite é cópia de trabalho, feita na memória a cada carga (menos de 1 s) e
jogada fora. Os `.md` são só para gente ler.

### Bloco vazio de propósito: `sem_dados:`

Empresa que de fato não tem nenhum ajuste combinado nem exceção registrada ficava travada: para o carregador,
"arquivo vazio" e "ninguém preencheu" eram a mesma coisa. Agora dá para declarar no `config.yaml`:

```yaml
regras:
  sem_dados: [ajustes, excecoes]
```

- o bloco vira **aviso**, não erro, e não impede subir;
- no prompt ele aparece **escrito**: `## AJUSTES (0 linhas) — esta empresa não tem nenhuma regra deste tipo`.
  Omitir seria pior: buraco no texto a IA completa com o que costuma existir;
- CSV com linha contrariando a declaração é **erro**: ou o arquivo ou o `config.yaml` está errado.

---

## 5. O que as travas pegam

As travas estão no próprio banco (`CHECK`, `UNIQUE`), então valem para qualquer caminho de escrita, não só para quem
lembrar de validar. `teste_carregador.py` planta um erro de cada tipo e confere se foi barrado:
**17 de 17 barrados, e a empresa intacta passa com 0 linhas recusadas.**

| Erro plantado | |
|---|:---:|
| Faixa de ano invertida (de 2030 até 2026) | barrado |
| Cota de 400% (digitou `4` em vez de `0,04`) | barrado |
| Segmento escrito errado (`LEVE` em vez de `LEVES_PICKUPS`) | barrado |
| Modelo em branco | barrado |
| Mensalidade ouro menor que a prata | barrado |
| Mensalidade negativa | barrado |
| Código de tabela do CRM com 1 dígito | barrado |
| Cota da tabela do CRM acima de 100% | barrado |
| UF com 3 letras | barrado |
| Nível CIDADE sem cidade | barrado |
| Vencimento em dia que não existe (dia 15) | barrado |
| Vencimento antes da liberação | barrado |
| Operação de ajuste inventada (`dobrar`) | barrado |
| Dois ajustes com o mesmo id | barrado |
| Bloco de aceitação apagado | barrado |
| Bloco de tabelas do CRM apagado | barrado |
| `config.yaml` apagado | barrado |

Além das travas de linha, quatro conferências que só aparecem olhando a empresa inteira — são as que pegam furo caro:

1. **Calendário de vencimento vencido** — se a última data liberada já passou, não sobe.
2. **Regional sem nenhuma tabela do CRM** — cidade cujo card não teria tabela para escolher.
3. **Nenhuma cidade marcada como DENTRO** — toda cotação cairia como FORA.
4. **Tabela do CRM sem cota e sem explicação** — campo em branco que a IA recebe em branco.

**Erro grave × erro de completude.** Linha torta (um `4` onde devia ser `0.04`) é recusada e some da carga.
Empresa incompleta (calendário vencido, regional sem tabela) impede **subir empresa nova**, mas não derruba a carga:
a planilha antiga tem os mesmos furos sem avisar, e derrubar tudo deixaria o robô pior do que está.

---

## 6. Empresa parecida com uma que já roda

Nada é emprestado, mas dá para poupar digitação:

```
python -I padrao/scripts/nova_empresa.py padrao/empresas valle2 "NOME NO CRM" --partir-de ancore
```

Escreve `partir_de: ancore` no `config.yaml`. A partir daí o formulário sai **pré-preenchido** com as linhas da
ANCORE, em laranja, com o slug já trocado. O gestor confere linha por linha, corrige o que difere e apaga o que não
existe lá. O que a empresa já tem de seu (o calendário da Valle, por exemplo) vem na frente e **não é sobrescrito**.
O que voltar preenchido vira CSV **desta** empresa: mexer na ANCORE depois não muda nada aqui.

Para ver o que ficou diferente — e o que ficou igual demais:

```
python -I padrao/scripts/comparar_empresas.py padrao/empresas ancore valle
```

O carregador também avisa, em toda carga, quando um bloco ficou **igual linha por linha** ao da outra empresa:
ou alguém confirma que é mesmo igual, ou é cópia que ninguém revisou.

Como a correção **não se propaga sozinha**, tabela que mudar para mais de uma empresa tem de ser mudada em cada
pasta, e o `comparar_empresas.py` é o jeito de conferir se ficou faltando alguma. É o preço de cada empresa ter o
dado dela.

### Formulário parcial, para empresa no meio do caminho

Empresa que já tem metade dos blocos não deve receber as 10 abas de novo por cima do que já está certo:

```
python -I padrao/scripts/formulario_empresa.py padrao/empresas valle FALTA.xlsx --so regional,tabelas_crm,escolha_tabela
python -I padrao/scripts/importar_formulario.py FALTA.xlsx padrao/empresas valle --parcial
```

`--so` gera só as abas pedidas; `--parcial` aceita planilha sem todas as abas, e a aba que não vem fica exatamente
como estava. **Sem `--parcial`, aba obrigatória faltando continua sendo erro**, porque o caso comum é o gestor ter
apagado sem querer.

---

## 7. Trocar de empresa no robô

```mermaid
flowchart LR
    A[".env<br/>empresa= NOME"] --> B["login automático"]
    B --> C["tela<br/>selecione a empresa"]
    C -->|"clica no texto exato"| D["funil, tags e cards<br/>daquela empresa"]
    D --> E["sessão salva<br/>já com a empresa escolhida"]
    E -.->|"próxima execução<br/>não passa mais pela tela"| D
```

Trocar de empresa é trocar **uma linha**: `empresa=` no `.env` da raiz (padrão `ANCORE PROTEÇÃO VEICULAR`).
Funil, tags, vistoria e analistas continuam iguais, então nada mais no código precisa mudar.

**O nome tem de ser copiado letra por letra.** O robô clica com casamento exato
(`get_by_text(empresa, exact=True)`). Acento, espaço duplo ou "PROTECAO" sem cedilha e a empresa não é encontrada.
Na tela do CRM a Valle é `VALLE PROTECAO VEICULAR` — **sem acento nenhum**, não "arrumar" a grafia.
Vale conferir no `/admin`, que mostra qual empresa está configurada.

**A sessão é por servidor e por empresa.** Antes era um arquivo só por servidor, e como a sessão do PowerCRM já traz
a empresa escolhida dentro dela, trocar `empresa=` **não trocava de empresa**: enquanto a sessão antiga valesse, o
robô continuava lendo os cards da ANCORE, sem erro e sem aviso. Hoje o arquivo é
`app.powercrm.com.br-valle-protecao-veicular.json`. Efeito colateral da correção: um login a mais na primeira
execução, porque o nome do arquivo mudou.

**Duas empresas ao mesmo tempo pedem duas instalações.** O `.env` tem um `empresa=` só e o serviço
`assistente-powercrm` é um só. Rodar ANCORE e Valle em paralelo quer dizer duas pastas, dois `.env`, duas portas e
dois serviços — ou passar a empresa junto do pedido, que é mudança de estrutura e precisa de aprovação antes.

### De onde o robô lê a regra: `regras_fonte=` no `.env`

| Valor | O que faz |
|---|---|
| `auto` (padrão) | usa os CSV e, **em qualquer problema, volta sozinho** para a `BASE REGRAS ROBO CADASTRO.xlsx`, com aviso no log |
| `padrao` | obriga os CSV: o card dá **erro** em vez de conferir com regra pela metade |
| `planilha` | comportamento de antes dos CSV |

`decidir_tabela.montar_regras()`, `decidir_tabela.conferir()` e `regras._regional_planilha()` usam a mesma fonte,
para o que vai no prompt e o que é conferido em código nunca divergirem. O painel do demo mostra de onde a regra veio.

> **Cuidado no piloto:** enquanto faltar bloco obrigatório, ligar a empresa com `regras_fonte=auto` faz o robô
> **cair na planilha da ANCORE** com só uma linha de log. Para piloto de empresa nova, usar `regras_fonte=padrao`.

---

## 8. Em que pé estão as duas empresas

| Bloco | ANCORE | VALLE |
|---|---|---|
| `aceitacao` | 515 | 515 |
| `precos` | 356 | 356 |
| `cotas` | 752 | 752 |
| `vencimentos` | 20 (**vencido em 22/10/2026**) | 24 (**vence em 22/12/2026**) |
| `tabelas_crm` | 85 | **falta** (85 linhas) |
| `regional` | 152 | **falta** (152 linhas) |
| `escolha_tabela` | 26 | **falta** (26 linhas, depende da regional) |
| `ajustes` | 18 | `sem_dados`, a confirmar com o gestor |
| `excecoes` | 6 | `sem_dados`, a confirmar com o gestor |
| `coberturas` | falta | falta |
| **Total** | **1.930 linhas** | **1.647 de ~1.934** |

Os três blocos que a Valle ainda não tem são os que **só ela pode dar**: sem `tabelas_crm` a IA não tem para que
código apontar, e sem `regional` o robô não sabe se a cidade do card é DENTRO ou FORA. As linhas de `aceitacao`,
`precos` e `cotas` dela vieram das planilhas que a própria Valle mandou (a coluna `fonte` traz `VALLE_*.xlsx`), e o
conteúdo é igual ao da ANCORE linha por linha — o carregador avisa isso em toda carga, para ninguém confundir
"é mesmo igual" com "ninguém revisou".

### O que o carregador aponta na ANCORE hoje

`NAO PODE SUBIR: 2 erro(s), 5 aviso(s)`

| O que apontou | Gravidade |
|---|---|
| **O calendário de vencimento terminou em 22/10/2026.** Todo cadastro novo cai na dedução automática do robô, sem conferência contra a tabela | bloqueia |
| **A regional `SP2 FORA` vale para 7 cidades e não tem nenhuma tabela do CRM cadastrada.** A planilha só tem o lembrete "a confirmar – lista não vista" | bloqueia |
| 6 linhas de `CAMINHÕES FLAT` (códigos 24 e 25) sem cota nenhuma, em 3 regionais | aviso |
| 24 linhas de tabela do CRM marcadas como "lista PARCIAL – completar" | aviso |
| 4 ajustes ainda "a confirmar", e o robô aplica assim mesmo | aviso |
| Nenhum arquivo de coberturas dos planos existe | aviso |

O calendário vencido é o mais urgente: é o único da lista que erra **hoje**, em card real.

### Quanto custa o prompt

| | caracteres | ~tokens por card |
|---|---:|---:|
| Antes, da planilha (5 abas + txt de aceitação) | 50.381 | 12.600 |
| **Padronizado, com os 9 blocos** | **59.422** | **14.855** |
| Se mandasse também preço e cota | 144.533 | 36.133 |

Preço e cota ficam **fora do prompt de propósito**: são 1.108 linhas, custariam 21 mil tokens por card, e a IA não
precisa delas para escolher a tabela — o robô confere mensalidade e cota em código, número contra número.
Trocar a planilha pelo padrão custa **+18% de prompt** e entrega dado completo e conferido.

---

## 9. As ferramentas

Todas em `padrao/scripts/`, rodadas com `python -I` a partir da raiz do projeto.

| Script | Para quê |
|---|---|
| `nova_empresa.py` | cria a pasta da empresa com os 10 CSV só com cabeçalho |
| `formulario_empresa.py` | gera a planilha de perguntas (`--partir-de`, `--so`) |
| `importar_formulario.py` | grava o que o gestor devolveu como CSV e já confere (`--parcial`, `--forcar`) |
| `comparar_empresas.py` | mostra campo a campo o que difere entre duas empresas |
| `checklist_empresa.py` | percorre os passos da seção 3 e marca `[ok]` / `[FALTA]` |
| `extrair_blocos.py` | traz as abas `TABELAS_CRM`, `REGIONAL`, `ESCOLHA_TABELA`, `EXCECOES`, `AJUSTES` da planilha antiga |
| `vencimentos_csv.py` | converte uma aba da `VENCIMENTOS DAS ASSOCIAÇÕES.xlsx` |
| `padronizar.py` | converte as 3 planilhas de aceitação/preço de uma empresa |
| `teste_carregador.py` | planta os 17 erros e confere se foram barrados |
| `teste_fonte_regras.py` | confere o `regras_fonte=auto\|padrao\|planilha` (16 casos) |

Os conversores **param com erro** se uma coluna mudar de nome, uma aba inesperada aparecer ou nenhuma linha for
lida, em vez de gerar arquivo pela metade.

---

## 10. O que ainda não está pronto

- **Nada disto roda em produção.** Está commitado na branch `regras-por-empresa`; o `master` continua em `f2177d9`
  e o servidor Ubuntu também. Falta aprovar o merge e o deploy.
- **`PAGINA_PRECO = {"01": 1}`** em `robo/regras.py`: só a tabela 01 tem página de PDF mapeada. Em qualquer outro
  código a mensalidade **não é conferida**, fica "não verificável" em silêncio. É um buraco que já existe na ANCORE
  e vai junto para a empresa nova. Com `precos.csv` isso deixa de ser número de página e passa a ser busca por
  regional + categoria + tabela + faixa, que não quebra quando um PDF novo muda a ordem das páginas.
- **O leitor de PDF só lê 7 das 18 tabelas de preço** (DENTRO 4 de 9, FORA 3 de 9). As 7 que ele lê saíram idênticas
  ao `precos.csv`, centavo por centavo. Ele descarta a página em silêncio quando não encontra três colunas de preço
  com diferença constante.
- **`FUNIL_VENDAS`, `TAGS_ANALISAR`, `VISTORIA` e `NOMES_ANALISTAS` continuam fixos no `config.py`**: cabe uma
  empresa por vez.
- **`coberturas.csv` não existe para nenhuma empresa.** O que cada plano cobre não está escrito em lugar nenhum do
  projeto, só na cabeça das analistas — no PDF de preço é imagem.
- **Não existe tela.** Tudo por linha de comando. Uma tela web para o gestor preencher sem Excel é possível, e usaria
  as mesmas travas sem reescrever nada.
- Os rótulos "Leves" e "Pick-ups" nas colunas de cota das abas **Especial** e **Flat** foram deduzidos pelo
  agrupamento dos cabeçalhos do PDF; o próprio "Leia-me" pede conferência. Afeta 5 colunas de cota.
- As planilhas de preço são de **04/04/2023** (motos especiais, 01/08/2024), e a aba `AJUSTES` registra diferenças
  de R$ 5 e R$ 6 entre o CRM e o PDF, o que sugere tabela desatualizada.
- Caminhão/rebocador, reboque/semirreboque, motos especiais e leves+pick-ups flat têm valores **iguais** em DENTRO e
  FORA. Pode ser preço único ou página repetida no PDF: confirmar com um gestor.
- **Os PDFs "VALLE TABELA PREÇO" têm o conteúdo da ANCORE.** O nome não muda a conta, só aparece como fonte no
  resultado — mas confunde quem for mexer.
