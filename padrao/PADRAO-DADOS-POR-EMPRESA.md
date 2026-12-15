# Padrão de dados por empresa · robô de cadastro PowerCRM

Versão 5 · 15/12/2026 · escrito a partir das 3 planilhas enviadas, do calendário de vencimentos da Valle
e do código em produção (`github.com/patrikmsd/auto_cadastros`, commit `f2177d9`).

*Mudou na versão 5:* **cada empresa tem os dados dela — nenhum bloco é lido da pasta de outra empresa.** Palavras do
Patrik: *"os dados que usamos na ancore não são exatamente os mesmos da valle, então tem que ter essa diferença"* e
*"todos os dados de cada uma das empresas que vamos colocar hoje e mais tarde tem que ter os dados únicos"*. A versão 4
tinha posto a Valle apontando para os CSV da ANCORE (`mesmas_regras_de` + `herdar_blocos`); isso foi desfeito. No lugar
entra **ponto de partida** (`partir_de:`): o formulário da empresa nova chega pré-preenchido com as linhas de uma
empresa parecida, o gestor corrige o que difere, e o que ele devolve vira CSV **daquela** empresa. A diferença fica à
vista em dois lugares: o carregador avisa quando um bloco ficou igual linha por linha ao da outra, e
`scripts/comparar_empresas.py` mostra campo a campo o que mudou.

*Mudou na versão 4 (revogado na 5):* ANCORE e Valle usariam a mesma tabela de preço e de aceitação, com herança
declarada. Ficou valendo só a parte de que `robo/precos.py` lê arquivos chamados "VALLE TABELA PREÇO" para conferir
cards da ANCORE (ver 4.5) — o que hoje é um nome enganoso de arquivo, não uma regra compartilhada.

*Mudou na versão 3:* **o que se repete entre empresas é a configuração técnica.** Dentro do CRM muda só qual empresa
se escolhe depois do login; todo o resto da configuração continua igual.

*Mudou na versão 2:* bloco 9 (vencimentos) preenchido para a Valle, com a coluna `excecao` para as antecipações;
seção 8, com duas correções no leitor de vencimentos.

**Para que serve:** hoje as regras de negócio do robô estão espalhadas em PDFs de 16 MB, planilhas soltas na raiz
e um arquivo de texto digitado à mão. Isso funciona para uma empresa só (a ANCORE). Para entrar uma segunda empresa,
cada dado precisa ter um lugar com nome fixo, formato fixo e data de validade. Este documento define esse lugar.

Nada do projeto foi alterado. Esta pasta é uma proposta pronta para revisão.

---

## 1. Como fica a pasta

```
empresas/
  _modelo/                  <- copie esta pasta para criar uma empresa nova
    config.yaml
    regras/
      aceitacao.csv
      precos.csv
      cotas.csv
      tabelas_crm.csv
      escolha_tabela.csv
      excecoes.csv
      ajustes.csv
      regional.csv
      vencimentos.csv
      coberturas.csv
  ancore/                   <- já gerada a partir das 3 planilhas enviadas
    config.yaml
    manifesto.json
    regras/
      aceitacao.csv    515 linhas   <- só da ANCORE
      precos.csv       356 linhas
      cotas.csv        752 linhas
  valle/                    <- dados próprios; o resto está no formulário com o gestor
    config.yaml                     partir_de: ancore   (só pré-preenche o formulário e compara)
    regras/
      vencimentos.csv   24 linhas   <- já é da Valle: 7 linhas que a ANCORE não tem, 3 dela que a Valle não tem
```

### O que se repete e o que não se repete

| | Muda de empresa para empresa? | Onde fica |
|---|---|---|
| Nome escolhido na tela do CRM depois do login | **sim, e é só isso** | `config.yaml` → `empresa.nome` |
| Funil, tags, etapas de vistoria, analistas, filtro de data | não | `config.yaml` → resto |
| Preços, aceitação e cotas | **sim**: são dados de cada empresa, mesmo quando parecem iguais | `regras/*.csv` de cada empresa |
| Vencimentos | **sim**: cada associação tem o seu calendário | `regras/vencimentos.csv` de cada empresa |
| Tabelas do CRM, regional, ajustes, exceções, coberturas | **sim** | `regras/*.csv` de cada empresa |

Trocar de empresa no robô é trocar **uma linha**: `empresa=` no `.env` (hoje `ANCORE PROTEÇÃO VEICULAR`).
O robô clica nesse texto na tela "selecione a empresa", com casamento **exato** — um acento ou um espaço
a mais e ele não encontra a empresa, e o card dá erro de login.

### Dado de empresa nenhuma é emprestado: `partir_de` é só ponto de partida

Cada empresa tem os dados dela. Duas empresas podem ter tabelas parecidas, mas "parecidas" não é "iguais", e dado
emprestado faz o robô conferir o card de uma empresa com a tabela da outra sem ninguém ver — o erro só aparece no
cadastro errado. Por isso **nenhum bloco é lido da pasta de outra empresa**, nem por configuração.

O que existe no lugar é um atalho de digitação, declarado no `config.yaml`:

```yaml
regras:
  partir_de: ancore     # o formulário desta empresa sai pré-preenchido com as linhas da ANCORE
```

| Peça | O que faz |
|---|---|
| `scripts/formulario_empresa.py` | as abas chegam ao gestor **preenchidas** com as linhas da outra empresa, em laranja, com o slug já trocado. Ele corrige o que difere e apaga o que não existe lá. O que a empresa já tem de seu (ex.: o vencimento da Valle) vem na frente e não é sobrescrito |
| `scripts/importar_formulario.py` | grava o que voltou como CSV **desta** empresa. Nada fica ligado à outra: mexer na ANCORE depois não muda nada na Valle |
| `padrao/carregador.py` | no relatório, cada bloco mostra `difere de ancore: N só aqui, M só lá`; quando o bloco está **igual linha por linha**, sai um aviso pedindo que o gestor confirme que é mesmo igual, e não cópia que ninguém revisou |
| `scripts/comparar_empresas.py` | `python -I scripts/comparar_empresas.py padrao/empresas ancore valle` mostra, bloco a bloco, o que só existe em uma, o que só existe na outra e o que mudou campo a campo |
| `scripts/resolver_empresa.py` | mostra se cada bloco é PRÓPRIO ou FALTA, e **sai com erro** se faltar algum |

Como a correção não se propaga mais sozinha, **mudança de tabela que vale para mais de uma empresa tem de ser feita em
cada pasta** — e o `comparar_empresas.py` é o jeito de conferir se ficou faltando alguma. É o preço de cada empresa ter
o dado dela, e foi a escolha do dono do projeto.

E o laudo diz a origem do número: "tabela de preço VALLE, versão tal" — a da empresa do card, nunca a de outra.

Regras do padrão, válidas para todos os arquivos:

| Regra | Por quê |
|---|---|
| CSV com vírgula, UTF-8, cabeçalho na 1ª linha | abre no Excel e no Google Sheets, e o Git mostra o que mudou linha por linha |
| Coluna `empresa_slug` em toda linha | o mesmo arquivo pode ser lido junto com o de outra empresa sem misturar |
| Nome de coluna sem acento e sem espaço | evita o problema de `Pág. PDF` virar nome quebrado no código |
| Percentual sempre decimal (4% = `0.04`) | a planilha de aceitação enviada já faz assim; dinheiro fica em reais com ponto |
| Faixa sempre em duas colunas numéricas `_de` e `_ate` | hoje a faixa é texto (`"R$15.001 à R$20 MIL"`) e precisa ser adivinhada por expressão regular |
| Data sempre `AAAA-MM-DD` | a planilha de vencimentos tem hoje 17 abas em 6 formatos diferentes de data |
| Uma linha = um fato | nada de célula com duas informações nem de coluna que só existe em algumas abas |
| Coluna `fonte` e `atualizado_em` | o laudo pode dizer de onde saiu o número e de quando ele é |

---

## 2. Os 10 blocos de dados de uma empresa

| # | Arquivo | O que é | Pronto para a ANCORE | Pronto para a VALLE |
|---|---|---|:---:|:---:|
| 1 | `regras/aceitacao.csv` | que modelo entra em que categoria (normal / especial / flat) e a cota dele | ✓ | ✓ |
| 2 | `regras/precos.csv` | mensalidade Ouro / Prata / Bronze por faixa, por regional | ✓ | ✓ |
| 3 | `regras/cotas.csv` | cota de participação por faixa (valor fixo nas faixas baixas, % nas altas) | ✓ | ✓ |
| 4 | `regras/tabelas_crm.csv` | os códigos de tabela cadastrados no CRM da empresa (01, 02, ... 99) | ✓ | — |
| 5 | `regras/escolha_tabela.csv` | a ordem de decisão: que critério manda em que | ✓ | — |
| 6 | `regras/excecoes.csv` | casos em que documento e tabela se contradizem, e quem ganha | ✓ | vazio |
| 7 | `regras/ajustes.csv` | ajustes de gestor, com data de início e fim | ✓ | vazio |
| 8 | `regras/regional.csv` | cidades e estados: qual regional, quais negar, onde entra +1% | ✓ | — |
| 9 | `regras/vencimentos.csv` | data de cadastro → data de vencimento | ✓ | ✓ |
| 10 | `regras/coberturas.csv` | o que cada plano cobre | — | — |
| 11 | `config.yaml` | nome no CRM, funil, tags, analistas | ✓ | ✓ |

**Mudou em 15/12/2026.** Os blocos 1, 2 e 3 passaram a valer para a Valle também: as três planilhas enviadas
foram mandadas *por ela* (a coluna `fonte` de cada linha traz `VALLE_TABELA_*.xlsx`), então são dado da Valle,
ainda que o conteúdo seja igual ao da ANCORE linha por linha — e o carregador avisa essa igualdade em toda carga,
para ninguém confundir "é mesmo igual" com "ninguém revisou". A antiga leitura ("são da ANCORE por dentro") valia
para a conclusão de conteúdo, não para a origem do arquivo.

### Bloco vazio de propósito: `sem_dados:` no `config.yaml`

Empresa que de fato não tem nenhum ajuste combinado nem exceção registrada ficava travada: para o carregador,
"arquivo vazio" e "ninguém preencheu" eram a mesma coisa. Agora dá para declarar:

```yaml
regras:
  sem_dados: [ajustes, excecoes]
```

- bloco declarado vira **aviso**, não erro, e não impede subir;
- no prompt ele aparece **escrito**: `## AJUSTES (0 linhas) — esta empresa não tem nenhuma regra deste tipo`.
  Omitir o bloco seria pior: buraco no texto a IA completa com o que costuma existir;
- se o CSV tiver linha contrariando a declaração, aí sim é **erro**: ou o arquivo ou o `config.yaml` está errado.

**Resumo: a Valle hoje tem 1.647 das ~1.934 linhas** (aceitação 515, cotas 752, preços 356, vencimentos 24) e
ainda trava em 3 blocos que só ela pode dar: o 4 (os códigos de tabela do CRM dela), o 8 (as cidades dela) e o 5,
que depende do 8. Sem o bloco 4 a IA não tem para que código apontar, e sem o 8 o robô não sabe se a cidade do
card é DENTRO ou FORA.

---

## 3. As três tabelas já geradas

### `aceitacao.csv` — 515 linhas

```
empresa_slug,segmento,fabricante,modelo,ano_de,ano_ate,tabela_aceitacao,
cota_tipo,cota_valor,taxa_risco_mes,observacoes,atualizado_em,fonte,pagina_origem
```

- `segmento`: `LEVES_PICKUPS` (395) · `MOTOS` (93) · `IMPLEMENTOS` (15) · `CAMINHOES` (12)
- `cota_tipo`: `PCT` (430 linhas) · `VERIFICAR_TABELA_PRECO` (85 linhas, as motos, que são cotadas por cilindrada)
- `ano_de` / `ano_ate` preenchidos em 107 linhas, extraídos do texto do modelo (`A1 (2013 - 2026)`)

### `precos.csv` — 356 linhas (178 por regional)

```
empresa_slug,regional,categoria,tabela,base_faixa,faixa_de,faixa_ate,
ouro,prata,bronze,entrada_minima_rs,entrada_minima_com_rastreador_rs,atualizado_em,fonte,aba_origem
```

- `regional`: `DENTRO` · `FORA`
- `categoria`: `LEVES` · `PICKUPS` · `LEVES_PICKUPS` · `MOTOS` · `CAMINHAO_REBOCADOR` · `REBOQUE_SEMIREBOQUE`
- `tabela`: `NORMAL` · `ESPECIAL` · `FLAT`
- `base_faixa`: `VALOR` (a faixa é o valor protegido) ou `CILINDRADA` (motos normais e flat são cotadas por cc)

### `cotas.csv` — 752 linhas

```
empresa_slug,regional,categoria,tabela,base_faixa,faixa_de,faixa_ate,
grupo,coluna,cota_tipo,cota_valor,atualizado_em,fonte,aba_origem
```

Uma linha por faixa **e por coluna de cota**, porque a mesma faixa tem até 5 cotas diferentes
(a aba Flat tem `Leves - Cota 4% / 6% / 8%` e `Pick-ups - Cota 6% / 8%`).
`cota_tipo` separa os dois jeitos de cobrar: `FIXO_RS` nas 132 linhas de faixa baixa e `PCT` nas 620 restantes.

**É exatamente esse dado que o robô não tem hoje.** Em `robo/decidir_tabela.py` a conferência de cota é desligada
quando o valor é baixo ou é moto, com a mensagem "faixa de cota em valor fixo: conferir na tabela de preço" —
porque o leitor de PDF não extrai cota nenhuma.

### `vencimentos.csv` — 24 linhas (Valle, ano de 2026)

```
empresa_slug,liberado_desde,vencimento,dia,excecao,observacao,fonte
```

- `liberado_desde`: a partir deste **dia de cadastro** vale este vencimento (é a DATA LIBERAÇÃO da planilha).
  Quem manda é a data de criação do card, não o dia da análise.
- `vencimento`: data cheia do 1º vencimento. Na planilha ela vem sem o ano (`10/01`), o que é ambíguo na virada:
  cadastro de 22/11/2026 vence em **10/01/2027**. Aqui o ano já está resolvido.
- `dia`: `10` ou `25`.
- `excecao`: vazio no calendário normal; `ANTECIPACAO` nas 3 linhas que a planilha marca em vermelho.

**Antecipação é exceção, não é o vencimento do período.** As 3 linhas marcadas (21/01, 21/03 e 21/08 de 2026)
só valem com autorização da diretoria, com o print anexado e a frase no contrato. Elas ficam no arquivo
porque o analista precisa saber que existem, mas não entram na conta do vencimento normal.

| liberado desde | vencimento normal | antecipação aberta |
|---|---|---|
| 10/01/2026 | 25/02/2026 | — |
| 21/01/2026 | (continua 25/02) | 10/03/2026 |
| 10/02/2026 | 25/03/2026 | — |
| ... | ... | — |
| 22/12/2026 | 10/02/2027 | — |

---

## 4. O que a conferência mostrou

Rodei o leitor de PDF de produção (`python -m robo.precos`) nos PDFs reais do repositório e comparei com o padrão gerado.

**4.1 A tabela de aceitação enviada é igual à que está em produção, mas melhor.**
Comparando com `robo/regras/tabela_aceitacao_22-05-2026.txt` (a transcrição digitada à mão):
515 de 515 linhas da planilha foram encontradas no texto, zero divergência de tabela ou de cota.
As 56 linhas do texto que não aparecem na planilha são cabeçalhos, legendas de cor e notas quebradas em pedaços.
A planilha pode substituir o arquivo de texto sem perder nada, e ganha `ano_de` / `ano_ate` em colunas próprias.

**4.2 Onde o leitor de PDF acerta, ele acerta exatamente — mas ele só lê 7 das 18 tabelas.**

| | tabelas que existem | que o leitor de PDF enxerga |
|---|---|---|
| DENTRO | 9 | 4 |
| FORA | 9 | 3 |

As 7 que ele lê saíram idênticas, faixa por faixa e centavo por centavo, às do `precos.csv` gerado. As 11 perdidas:
pick-ups normal (34 faixas), motos normal (8), caminhão e rebocador (25), reboque e semi-reboque (12),
motos flat (8) — nas duas regionais — e também leves/pick-ups especial na regional FORA.
O leitor descarta a página em silêncio quando não encontra três colunas de preço com diferença constante entre elas.

**4.3 Hoje a conferência de mensalidade está praticamente desligada.**
Em `robo/regras.py:124` está escrito:

```python
PAGINA_PRECO = {"01": 1}  # código da tabela do CRM → página do PDF de preço
```

Só a tabela 01 está ligada a uma página de PDF. Qualquer outro código de tabela devolve
"preço ainda não mapeado no PDF" e a mensalidade não é conferida. Com `precos.csv` isso deixa de ser
um número de página e passa a ser uma busca por regional + categoria + tabela + faixa, que não quebra
quando um PDF novo tem as páginas em outra ordem.

**4.4 Os 3 arquivos dizem ANCORE por dentro.**
O "Leia-me" das duas planilhas de preço começa com *"TABELA DE PREÇOS ANCORE"*, e a planilha de aceitação,
embora escreva VALLE no título, veio do PDF `TABELA ACEITAÇÃO ANCORE 2026 - 22-05-2026.pdf` e tem o mesmo conteúdo
da transcrição da ANCORE que está em produção. Por isso a pasta gerada se chama `ancore`.
Como as regras são próprias de cada empresa, isso quer dizer que **esses três arquivos não valem para a Valle**:
são o nome de uma empresa com o conteúdo de outra. Falta pedir à Valle a tabela de aceitação e as duas de preço dela;
com elas em planilha no mesmo formato, o conversor gera a pasta da Valle em um comando
(`python -I scripts/padronizar.py valle <pasta das planilhas> <pasta de saída>`).

---

## 5. Entrar uma empresa nova: lista de verificação

1. Copiar `empresas/_modelo/` para `empresas/<slug>/`.
2. No `config.yaml`, trocar **só** `empresa.slug`, `empresa.nome` e `empresa.apelidos`. Funil, tags, vistoria,
   analistas e filtro de data vêm iguais da empresa que já roda. Copiar o nome letra por letra da tela
   "selecione a empresa" do CRM: o robô clica por texto exato.
3. Receber da empresa o PDF ou a planilha de **aceitação** e de **preços** (dentro e fora) e rodar o conversor.
   Nunca aproveitar os de outra empresa, mesmo que os valores pareçam iguais.
4. Tirar do CRM da empresa a lista de **tabelas cadastradas** (`tabelas_crm.csv`) — é o bloco mais fácil de esquecer
   e o que trava tudo.
5. Escrever `escolha_tabela.csv` e `regional.csv` com um gestor da empresa.
6. Passar os **vencimentos** da empresa para `vencimentos.csv` com `scripts/vencimentos_csv.py`, conferindo
   se a aba da planilha vai até o fim do ano e marcando as linhas de **antecipação** na coluna `excecao`.
7. Preencher `coberturas.csv` olhando o quadro de planos — nas planilhas de preço enviadas ele **não veio**,
   porque no PDF é imagem.
8. Rodar as três travas abaixo antes de ligar a empresa em produção.

### Três travas que não podem faltar

| Trava | O que faz |
|---|---|
| **Validação que para na hora** | ao carregar a empresa, conferir que todo arquivo existe, que não há faixa sobreposta nem buraco entre faixas, que todo código usado em `escolha_tabela.csv` existe em `tabelas_crm.csv` e que nenhuma data de atualização está vencida. Faltando algo, a empresa não sobe — em vez de o robô conferir com dado pela metade |
| **Conjunto de casos conhecidos** | 30 a 50 cards reais já conferidos à mão por empresa, rodados a cada mudança de regra. A aba `CASOS_TESTE` da planilha atual já tem 20 casos: é o começo disso |
| **Carimbo de versão no laudo** | cada laudo grava qual versão das regras usou (`regras.versao` do `config.yaml`). Sem isso não se sabe se um erro antigo foi de regra errada ou de regra velha |

---

## 6. O que ainda está em aberto

- Os rótulos "Leves" e "Pick-ups" nas colunas de cota das abas **Especial** e **Flat** foram deduzidos pelo
  agrupamento dos cabeçalhos do PDF. O próprio "Leia-me" pede conferência. Isso afeta 5 colunas de cota.
- As planilhas de preço são de **04/04/2023** (motos especiais, 01/08/2024). A aba `AJUSTES` do projeto registra
  diferenças de R$ 5 e R$ 6 entre o CRM e o PDF, o que sugere tabela desatualizada. Vale confirmar a versão vigente
  antes de usar esses números como verdade.
- Os quadros de cobertura por plano não existem em nenhum dos arquivos enviados.
- Caminhão/rebocador, reboque/semirreboque, motos especiais e leves+pick-ups flat têm valores **iguais** em DENTRO e
  FORA. Pode ser correto (preço único) ou pode ser uma página repetida no PDF: confirmar com um gestor.

---

## 7. Como foi gerado

```
python -I scripts/padronizar.py ancore <pasta das 3 planilhas> <pasta de saída>
python -I scripts/vencimentos_csv.py valle VALLE "<planilha de vencimentos>.xlsx" empresas/valle/regras/vencimentos.csv
```

Os dois conversores **param com erro** se uma coluna mudar de nome, uma aba inesperada aparecer ou nenhuma linha
for lida, em vez de gerar arquivo pela metade. É o mesmo princípio da trava de validação do item 5.
O de vencimentos ainda avisa quando o calendário já terminou.

---

## 8. Duas falhas corrigidas no leitor de vencimentos (14/12/2026)

Achadas ao conferir o calendário da Valle contra `robo/regras.py`. **A correção está no clone local, não no servidor.**

**8.1 A antecipação estava sendo lida como se fosse o vencimento normal.**
`vencimento_liberado()` pegava a última DATA LIBERAÇÃO antes do cadastro, sem olhar a marcação ANTECIPAÇÃO ao lado.
Resultado, na Valle: quem cadastrasse entre 21/01 e 09/02/2026 recebia "liberado 10/03 (dia 10)" em vez de
"25/02 (dia 25)". A conferência ficava invertida — o cadastro certo virava alerta e a antecipação sem autorização
passava como certa. São 3 janelas no ano de 2026 (21/01–09/02, 21/03–09/04, 21/08–09/09), cerca de 60 dias.

Agora a linha marcada sai do calendário normal, não entra no padrão mensal deduzido, e vira um aviso no laudo:
*"a planilha marca ANTECIPAÇÃO desde 21/01/2026 → 10/03, que só vale com autorização da diretoria anexada ao contrato"*.

**8.2 Duas abas devolviam lixo e uma quebrava a leitura.**
Em MASTER e PLENA quem digitou `25/02` sem o ano fez o Sheets guardar a data inteira (`2025-02-25`), e o robô
devolvia `2025-02-25 00:00:00` como se fosse o dia do vencimento — nunca igual a 10 nem a 25, então todo card
dessas empresas daria divergência. Agora vale só o dia e o mês. Em PLENA e 7 MARES uma linha totalmente vazia
estourava a leitura com erro. Com as duas correções, as 11 abas que têm calendário respondem, e todas as 11
concordam no mesmo resultado em 14/12/2026: dia 25, vencimento 25/01.

Regressão: `python -m robo.testar_feedback` → **29 de 29 certos**, incluindo os 3 casos de vencimento.

---

## 9. Trocar de empresa no robô (14/12/2026)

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

**9.1 A sessão salva estava presa à empresa anterior — corrigido.**
`robo/sessao.py` guardava **um arquivo de sessão por servidor** (`app.powercrm.com.br.json`), e a sessão do
PowerCRM já traz a empresa escolhida dentro dela. Resultado: trocar `empresa=` para a Valle e reiniciar o serviço
**não trocava de empresa** — enquanto a sessão antiga valesse, o robô continuaria lendo os cards da ANCORE,
sem erro e sem aviso. A tela de seleção só reaparece quando a sessão vence.

Agora o arquivo é um por servidor **e por empresa** (`app.powercrm.com.br-valle-protecao-veicular.json`).
Trocar a empresa passa a cair numa sessão que não existe, o robô faz login e escolhe a empresa certa.
Efeito colateral de subir essa correção: o robô faz **um login a mais** na primeira execução, porque o nome
do arquivo antigo mudou. Depois disso, nada muda.

**9.2 O nome tem de ser copiado letra por letra.**
O robô clica com casamento exato (`get_by_text(empresa, exact=True)`). Acento, espaço duplo ou
"PROTECAO" sem cedilha e a empresa não é encontrada: o card dá erro de login e a foto da tela fica em
`robo/saida/logs/login_falhou-*.png`. Vale conferir o nome no `/admin`, que mostra qual empresa está configurada.

**9.3 Duas empresas ao mesmo tempo pedem duas instalações.**
Hoje o `.env` tem um `empresa=` só, e o serviço `assistente-powercrm` é um só. Rodar ANCORE e Valle em paralelo
quer dizer duas pastas, dois `.env`, duas portas e dois serviços — ou passar a empresa a ser lida junto do pedido,
que é mudança de estrutura e precisa de aprovação antes.
