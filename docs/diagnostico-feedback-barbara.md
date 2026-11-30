# Diagnóstico do feedback da Barbara (26 casos)

Data: 27/11/2026. Fonte: `feedback-barbara.txt` (raiz do projeto). Nada de código mudou nesta etapa.

Limitação: só o card ROP8F19 (`JE8xVn8QEz`) tem resultado gravado no PC de desenvolvimento (`robo/saida/assistente/20261118-152741-JE8xVn8QEz`).
Os outros cards estão só no servidor Ubuntu. Onde a confiança é média ou baixa, falta o `resultado.json`/`documentos_ia.json`/`fipe.json` daquele card.

Reproduzido com as funções reais (`.venv`, sem IA):
`_so_letras('Citroën')` × `CITROEN` → diferente · `Mitsubishi` × `MMC` → diferente · `_palavras` do nome com "DE" → diferente ·
`validar_docs.no_ocr('JOSE JOAO DE ALBUQUERQUE…', texto da CNH)` → **True** (o OCR "confirma" o DE inventado) ·
`incertezas.iguais_parecidos('ROW7I93','RQW7193')` → True · `regras.vencimento_liberado('ANCORE…', 19/11/2026)` → `('10','10/12', 22/10/2026)`.

## 1. Resumo do fluxo (Passo 1)

**Ponta a ponta** (`robo/assistente.py:685-752`, `analisar`):
1. Entrada: fila → Playwright abre o CRM (só leitura, `sessao.proteger`) → `explorar.buscar_card` → `ler_card` grava `card_contato.json`,
   `card_cotacoes.json`, `rede_json.json` e baixa as fotos (`fotos.json`).
2. Conferência (`robo/lote.py:130-217`, `conferir_card`):
   - OCR local RapidOCR nas fotos de documento: `demo.ocr_documentos` (`robo/demo.py:75-141`), com regex de placa, chassi, CPF e renavam (`robo/ocr_teste.py:20-26`) × card.
   - IA nas fotos (uma chamada por foto): `analisar_fotos.analisar` + `resumir` (`robo/analisar_fotos.py:23-46`, `92-155`).
   - FIPE oficial do mês da cotação + luna decide a versão: `fipe.conferir` (`robo/fipe.py:212-396`).
   - IA decide a tabela: `decidir_tabela.perguntar_ao_modelo` + `conferir` (`robo/decidir_tabela.py:255-290`).
   - IA compara as linhas do CRLV com o card: `decidir_tabela.analisar_documentos` (`robo/decidir_tabela.py:172-212`).
   - Regras por código: `regras.verificar` (`robo/regras.py:120-211`) + `lote._itens_ocr` (`robo/lote.py:105-127`).
3. Montagem campo a campo: `assistente.montar` (`robo/assistente.py:194-509`). Faz uma chamada da luna com todas as fotos que podem ser documento
   (`documentos_ia`, `:95-118`, pergunta `PERGUNTA_DOCS` `:47-61`), escolhe qual imagem vale para cada documento (`escolher_documentos`, `:121-170`),
   compara com `avaliar` (`:248-266`) e faz a contraprova OCR × IA (`validar_docs.checar`, `robo/validar_docs.py:133-149`).
4. Saída: `resultado.json` (`guardar`, `:518`). Ao entregar, passa por `fipe_igual_confere` (`:945-961`). A extensão (`extensao/conteudo.js`) mostra o selo de cada campo.
   **Atenção:** um campo "sugerido" vira "diverge" **na tela** se o analista puser outro valor (`extensao/conteudo.js:103`).

**Onde cada campo é comparado**

| Campo | Onde | Como compara | Fonte |
|---|---|---|---|
| Marca | `assistente.py:356-359` | `_so_letras` (tira `\W`, **não tira acento**) contido um no outro | IA lendo o CRLV, senão FIPE oficial |
| Modelo | `assistente.py:364-372` | **não compara**: o status é o status da FIPE inteira (`fipe.py:384-385`) | CRLV (IA) + versão da IA/FIPE |
| Ano modelo | `assistente.py:360-363` | igualdade `_so_letras` | `ano_modelo` do CRLV (IA), senão ano pelo chassi (`fipe.py:205-209`) |
| Placa / Chassi / Renavam | `assistente.py:423-432` (`CRLV_CAMPO` `:76`) | resultado do OCR (`demo.py:117-121`, igualdade exata); **só se alguma foto foi reconhecida como CRLV** (`demo.py:113`) **e** teve um "OK" | OCR local |
| Nome | `assistente.py:288-289` | `_palavras` (sem acento) igual, palavra por palavra | IA lendo a CNH |
| CPF | `assistente.py:290-296` | dígitos | IA CNH + `cpf_valido` |
| RG | `assistente.py:300` | **compara com o CPF** ("RG não é mais usado: padrão é o CPF"); o RG da CNH só entra se não houver CPF | IA CNH |
| Datas/registro CNH | `assistente.py:299-308` | dígitos | IA CNH + `validar_docs.contas` |
| E-mail (`clntEmail`) | **em lugar nenhum** (o campo é lido em `card_contato.json`, mas nenhum código o usa) | — | — |
| Telefone celular | `assistente.py:316-330` | procura o número do card nos documentos; não achou → "conferir" | IA + OCR |
| Telefone celular 2 | `assistente.py:229-230`, `demo.py:289-290` | regra interna: vazio → sugere `00000000000` | regra |
| Dia de vencimento | `demo.py:203-209` (sugestão) e `regras.py:151-162` (item) | planilha `VENCIMENTOS DAS ASSOCIAÇÕES (1).xlsx`, última `DATA LIBERAÇÃO ≤ hoje` (`regras.py:54-77`) | planilha |
| Km | `assistente.py:434-439` | não compara; sugere `painel["km"][0]` **como veio da IA** | IA nas fotos (`analisar_fotos.py:34`, `"km": ""`) |

**Regra fixa no código × decisão do LLM**
- Regra fixa: toda comparação de `montar`, `regras.verificar`, `_itens_ocr`, a eliminação de versões da FIPE (`fipe.py:265-344`), `validar_docs.contas`,
  os dígitos verificadores (`incertezas.py`, `ocr_teste.py:43-57`) e o vencimento.
- O LLM decide: o que cada foto é e a leitura dos documentos (`PERGUNTA_DOCS`, JSON livre via `json_object`, `gpt.py:62-77`, **sem schema**),
  a análise de cada foto (`analisar_fotos.PERGUNTA`, também **sem schema**), a versão da FIPE (`fipe.SISTEMA`/`ESQUEMA`, `fipe.py:399-423`, com schema
  `json_schema` em `gpt.py:51-56`, não estrito), a tabela (`decidir_tabela.ESQUEMA`) e a comparação dos documentos (`ESQUEMA_DOCS`).

**Normalização que já existe**
- `regras.sem_acento` (`regras.py:32-33`): NFKD + ASCII + maiúsculas. É usada em `_palavras` (`assistente.py:184`), mas **não** em `_so_letras` (`:188`).
- `fipe._norm` (`fipe.py:44-47`): sem acento, maiúsculas, espaços. `fipe.APELIDOS` (`:37-38`): VW, GM, MERCEDES… (sentido nome→sigla, só para achar a marca na FIPE; **não tem MMC**).
- `incertezas.PARECIDOS`/`iguais_parecidos` (`incertezas.py:15`, `67-70`): troca O/0, I/1, Q/0, T/1… **Não é usada na placa.**
- `ENFEITE` (`assistente.py:46`): "...", "-", "0", "S/N" no endereço.

---

## 2. Tabela de casos

Classificação: FD = FALSO_DIVERGENTE · EI = ERRO_IA · NC = CAMPO_NAO_CONFERIDO · RN = REGRA_NEGOCIO · VV = VISAO_VISTORIA · EX = ESCOPO_INDEFINIDO

| # | Placa (card) | Campo | Classe | Causa raiz | Correção | Esf. | Conf. |
|---|---|---|---|---|---|---|---|
| 1 | OGU2A61 (62qVljv0Ey) | RG | NC | A IA só reconhece CNH: `tipo` sem "rg/identidade" (`assistente.py:51`). O campo RG é comparado com o **CPF** (`:300`, `validar_docs.py:18`). Um RG enviado vira "outro" e nada é lido | Pergunta: incluir o tipo `rg` em `PERGUNTA_DOCS` com nome/CPF/RG/órgão/data; `clntRG` compara com o RG lido (RG ou CNH), não com o CPF | M | média: confirmar se o associado mandou o RG (sem CNH) |
| 2 | SOH2F60 (8DJZ16beDd) | Modelo | FD? | O Modelo não compara card × documento: status = status da FIPE (`assistente.py:367`). CRLV "YBR150" e IA/FIPE "YBR 150" × card "YBR 125i" | Ver grupo G2. O caso em si precisa dos dados | — | **baixa**: o CRLV lido diz 150 e o card diz 125i. Falta o `documentos_ia.json`/`fipe.json` e perguntar à Barbara o que é "está correto" |
| 3 | JHZ6H62 (lEjYvwj82x) | Marca | FD | `MMC` (sigla do CRLV) × `Mitsubishi`: contém um no outro? Não (`assistente.py:359`). Não há tabela de apelidos de marca | Camada de normalização de marca: sem acento + apelidos (MMC→MITSUBISHI, VW→VOLKSWAGEN, GM/CHEV→CHEVROLET, M.BENZ/MB→MERCEDES-BENZ, prefixo `I/`) | P | alta |
| 4 | TGE3G19 (VoPav6BBDn) | Ano modelo | FD/EI | Igualdade estrita (`assistente.py:362`). A fonte é o `ano_modelo` lido pela IA ou o 10º caractere do chassi (`fipe.py:205-209`, `assistente.py:361-362`). Hipóteses: a IA leu o ano de fabricação, ou o fabricante codifica a fabricação no VIN | Pedir a IA `ano_fabricacao` e `ano_modelo` separados e já comparar os dois; ano pelo chassi diferente em 1 ano → "conferir" (não diverge) | P | **baixa**: precisa ver a fonte que aparece no resultado (CRLV ou "chassi indica") |
| 5 | KAS8H79 (mEZ5Nmgq2N) | Avaria lanterna | VV | `PERGUNTA` só pede `tipo` livre e uma gravidade (`analisar_fotos.py:35-41`); "quebrada" saiu como "trinca" | Enum de tipo de dano (trinca, quebrado, faltando, lascado) com regra "lanterna/farol com pedaço faltando = quebrado"; gravidade com critério | M | média |
| 6 | CNX9282 (gEBx4vNNDb) | Modelo | FD | Card "Palio ED 1.0 mpi 2p e 4p" = IA/FIPE idêntico, mas o campo herda o ALERTA da FIPE (`assistente.py:367`); `fipe_igual_confere` só corrige o Código FIPE (`:953`) | Modelo: card igual à versão escolhida/oficial (`fipe._norm`) → "ok", com a dúvida na nota; estender `fipe_igual_confere` ao `vhclModel` | P | alta |
| 7 | FHQ6J70 (REQaWPVbEB) | E-mail | NC+RN | E-mail não conferido (nenhum código usa `clntEmail`) | Validador por código (ver G4) | P | alta |
| 8 | FLK6D15 (r2xLpylv2l) | Marca | FD | `_so_letras` não tira acento: `CITROËN` ≠ `CITROEN` (reproduzido) | Normalização de marca (G1) | P | alta |
| 9 | UUP4G67 (lDe1LnyaDO) | Renavam | FD? | Comparação exata do OCR (`demo.py:121`) com o regex `\d{9,11}` (`ocr_teste.py:25`). O 062074440 **fecha** o dígito verificador; o "41900" do card não fecha e é curto demais para renavam | Comparar renavam por dígitos com zeros à esquerda (`zfill(11)`); renavam do card que não fecha o dígito → aviso próprio | P | **baixa**: um "41900" no card não bate com "está correto". Pode ser leitura errada do campo pela extensão. Precisa do `card_cotacoes.json` |
| 10 | FNO7D88 (8D404vwjDP) | Dia de vencimento | RN | Planilha desatualizada: a aba ANCORE termina em `22/10/2026 → 10/12`. Em 19/11 deveria existir `10/11/2026 → 25/12` (é o padrão das outras linhas). `vencimento_liberado` usa a última linha ≤ hoje sem avisar que a planilha "acabou" | (a) Atualizar a planilha (dado); (b) aviso quando a última liberação tiver mais de 16 dias; (c) data de referência: vistoria/cotação (ver perguntas) | P | alta |
| 11 | JKB1389 (lDzj7R5GDO) | E-mail | RN | Não conferido | G4: acento, espaço, sem "@", domínio (lista + "gmail.con" etc.) | P | alta |
| 12 | JKB1389 | Telefone | FD+RN | Exige o número nos documentos (`assistente.py:325-327`) | G4: preenchido e não placeholder → ok "informado pelo consultor"; placeholder → diverge | P | alta |
| 13 | QBJ5F75 (pDMBwmkZ2O) | Vistoria em oficina | EX | Não existe (nenhum código sobre oficina) | Pergunta à Barbara. Se for para fazer: campo `local_da_foto` (oficina/rua/garagem) na `PERGUNTA` → alerta | M | — |
| 14 | UHA8I52 (GDK8n3yK2Q) | Mensalidade/brindes | EX | A mensalidade só é conferida na tabela 01 (`regras.py:80-105`); brindes não existem no código | Pergunta à Barbara (de onde vem a regra dos brindes × laudo) | G | — |
| 15 | FRT3D50 (9onmlaOJEX) | Chassi incompleto na foto | VV+NC | O OCR só aceita chassi com 17 caracteres (`ocr_teste.py:23`): com um faltando, não acha nada e não avisa. `chassi_visivel` da IA não é usado | Foto "Número do chassi": pedir `chassi_visivel` + `caracteres_legiveis`/`completo`; menos de 17 ou diferente do card → "conferir: chassi incompleto na foto" | M | média |
| 16 | FGS6A56 (pDMB3yaj2O) | Vidros abertos | VV | `PERGUNTA` só pergunta dano em vidro (`analisar_fotos.py:25-26`, `38-39`) | Campo `vidros_abertos: [{vidro, certeza}]` + alerta no resultado | P-M | alta |
| 17 | FGS6A56 | Placa Mercosul × antiga | VV+RN | `placa_visivel` existe (`analisar_fotos.py:34`), mas o cruzamento só compara igualdade (`analisar_fotos.py:132-135`) e é só ALERTA na conferência geral | Pedir `modelo_placa: mercosul/antiga` na foto; código: a placa da foto convertida (antiga↔Mercosul: 2º dígito 0-9 ↔ A-J) = placa do card e com padrão diferente → divergência "placa física no padrão antigo" | M | média |
| 18 | FGS6A56 | Dia de vencimento | RN | O mesmo do #10. Mais isto: ao escolher 25 no lugar do 10 sugerido, a extensão pinta "diverge" (`conteudo.js:103`) | #10 + na extensão: valor diferente da sugestão, mas também liberado, não vira "diverge" | P | alta |
| 19 | TNU2G01 (gE6R8adZE4) | E-mail | NC | Não conferido | G4 | P | alta |
| 20 | BVT8A66 (gEBxzb9ADb) | Chassi, placa e renavam | NC | Os três só aparecem se o OCR achou "RENAVAM"/"CERTIFICADODEREGISTRO" (`demo.py:113`) **e** um valor igual (`assistente.py:424`). `PERGUNTA_DOCS` não pede chassi nem renavam do CRLV (`assistente.py:54-55`) | G5: os três sempre viram campo; fontes OCR + IA (pôr chassi/renavam no schema) + foto do chassi gravado; sem fonte → "conferir: não encontrado" | M | alta (o mesmo mecanismo do #25) |
| 21 | ROW7I93 (3EXar4jOoz) | Placa | FD | O OCR do CRLV leu "RQW7193" (O→Q, I→1) e a comparação exata deu "DIVERGENTE" (`demo.py:121`). A placa vista nas fotos bateu ("OK" no cruzamento, `analisar_fotos.py:132-135`): dois lugares dizendo coisas opostas | G5: placa com `iguais_parecidos` → "conferir: provável erro de OCR" (não diverge); a mesma conclusão no campo e no resumo | P | média-alta (falta o `conferencia.json`) |
| 22 | RQC6C25 (7Ep0yAOyEM) | Nome | EI | A IA pôs um "DE" que não existe. A contraprova OCR olha palavra solta e "DE" aparece em qualquer CNH ("NACIONAL DE HABILITAÇÃO"), então `no_ocr` = True (reproduzido, `validar_docs.py:100-106`). O card também tem um erro de digitação ("ALBUQUERUE"), então o "diverge" estava certo, só a sugestão estava errada | Prompt: "transcreva o nome exatamente como impresso, sem acrescentar DE/DA/DOS"; `no_ocr` para nome: a sequência inteira numa linha do OCR (fuzzy) e palavra curta só se estiver na mesma linha; sem isso → "só a IA leu" | P-M | alta |
| 23 | TCC2F04 (3EXaxLLOoz) | Redução de cota no valor protegido | EX | A cota é conferida como % do valor (`decidir_tabela.py:276-289`); não existe nada sobre "redução de cota" | Pergunta à Barbara | ? | — |
| 24 | TCC2F04 | Placa Mercosul × antiga | VV+RN | Igual ao #17 | Igual ao #17 | M | média |
| 25 | ROP8F19 (JE8xVn8QEz) | Chassi | NC | **Reproduzido no resultado local**: a foto "Documento do veículo - Aberto" ficou com `crlv: False` → a seção 2 (`assistente.py:423-432`) não roda e não há campo Placa, Chassi ou Renavam. A foto do chassi gravado leu 1 chassi que não foi comparado com nada | G5 | M | alta |
| 26 | ROP8F19 | Vidro do motorista aberto | VV | Igual ao #16. No resultado local, `vidros` só tem "possível película" | Igual ao #16 | P-M | alta |

**Logs "A IA preencheu"** (o analista clicou em "preencher" na sugestão):
- `clntPhoneMobile2=(00) 00000-0000`: é a **regra interna** de propósito (`assistente.py:229-230`, `demo.py:289-290`: "sem 2º celular, tudo 0"); o CRM aplica a máscara.
  Isso entra em conflito com a regra nova da Barbara (zeros = placeholder). Proposta: manter só no celular 2 e aplicar a regra do placeholder ao celular 1. Confirmar com ela.
- `vhclKmtr` com texto livre: `PERGUNTA` pede `"km": ""` como texto (`analisar_fotos.py:34`), sem schema (`gpt.py:77` usa `json_object`). `resumir` junta as strings
  (`analisar_fotos.py:109`) e `montar` sugere `painel["km"][0]` cru (`assistente.py:436-437`).
  Correção: (1) a pergunta pede `km_total: inteiro|null`, `km_tipo: total|parcial|velocimetro|nao_sei` e `km_certeza`;
  (2) um parser por código que só aceita o número quando o texto tem um número claro (regex `^\d{1,3}(\.\d{3})*|\d+$`); (3) só sugere se for `total`
  e a certeza for média ou alta; senão `incertezas.anotar` e "conferir" sem botão de preencher. Opcional: `perguntar_gpt` aceitar `json_schema` com imagem.

---

## 3. Grupos de correção (por casos resolvidos ÷ esforço)

| Ordem | Grupo | Casos | Esf. | Onde |
|---|---|---|---|---|
| 1 | **G4 Telefone + e-mail** (regras por código) | 7, 11, 12, 19 | P | `montar`: novo bloco `clntEmail`; celular 1 vira "ok (informado pelo consultor)" ou "diverge (placeholder)": todos os dígitos iguais depois do DDD, `9 0000-0000`, DDD 00 |
| 2 | **G1 Normalização de marca/texto** | 3, 8 | P | Um lugar só para `normalizar_marca` (sem acento + apelidos; aproveitar `fipe.APELIDOS` no sentido inverso); `_so_letras` passa a tirar acento |
| 3 | **G3 Vencimento** | 10, 18 | P | Atualizar a planilha (à mão, como manda o CLAUDE.md); aviso de "planilha sem liberação recente" em `regras.vencimento_liberado`; extensão: outro dia liberado não vira "diverge" |
| 4 | **G2 Modelo comparado de verdade** | 6 (+2) | P | `assistente.py:364-372` + `fipe_igual_confere` |
| 5 | **G7 Nome sem invenção** | 22 | P-M | `PERGUNTA_DOCS` (sobe `VERSAO_DOCS`) + `validar_docs.no_ocr` para nome |
| 6 | **G5 Placa/chassi/renavam sempre conferidos** | 20, 21, 25, 9, parte do 15 | M | `PERGUNTA_DOCS`: `chassi`, `renavam` no crlv; `montar` seção 2 independente do "OK" do OCR; comparação tolerante (`iguais_parecidos`, renavam `zfill`); foto do chassi gravado × card |
| 7 | **G6 Visão da vistoria com saída estruturada** | km (logs), 16, 26, 17, 24, 15, 5 | M-G | `analisar_fotos.PERGUNTA` + `resumir` + `montar` (km, vidros abertos, padrão da placa, chassi completo, gravidade). Cada campo novo de IA → `incertezas.anotar` |
| 8 | **G8 RG / identidade** | 1 | M | Depende da resposta da Barbara |
| 9 | **G9 Ano modelo** | 4 | P | Depende dos dados do servidor |
| — | **Escopo** | 13, 14, 23 (+2) | — | Perguntas para a Barbara |

Toda mudança em prompt sobe a versão do cache (`VERSAO_DOCS`) e continua registrando custo (`gpt.py` já registra). Um módulo novo de
normalização (ex.: `robo/normalizar.py`) é mudança de estrutura: pela regra do CLAUDE.md, explico e espero a aprovação antes de criar.

---

## 4. Casos de teste

Não existe suíte pytest. O padrão do projeto é `robo/testar_casos.py` (lista `CASOS` + `--sem-ia`). Proposta: `robo/testar_feedback.py`, no mesmo
estilo, com duas camadas:
- **Funções puras** (sem IA, sem CRM): uma linha por caso, `(nº, descrição, função, entrada, esperado)`.
- **`montar` sobre pastas gravadas**: `testes/feedback/<código>/` com `card_*.json`, `conferencia.json`, `documentos_ia.json`, `analise_fotos.json`
  e `fipe.json` copiados do servidor (fora do Git: têm CPF, como as `testes/amostras`), e o status esperado do campo. Há precedente: "Testado refazendo 4 resultados gravados".

| # | Entrada | Esperado |
|---|---|---|
| 3 | marca card `Mitsubishi`, doc `MMC` | ok |
| 8 | `Citroën` × `CITROEN` | ok |
| 6 | modelo card `Palio ED 1.0 mpi 2p e 4p`, versão IA idêntica, FIPE ALERTA só de versão | ok, com a dúvida na nota |
| 2 | card `YBR 125i FACTOR ED/FLEX`, CRLV `YBR150 FACTOR ED` | conferir/diverge (a definir com a Barbara) |
| 4 | card 2026, CRLV fab 2025/mod 2026 | ok; ano só pelo chassi 2025 → conferir |
| 9 | renavam card `00062074440` × OCR `062074440` | ok; card `41900` → conferir "renavam do card não fecha o dígito" |
| 21 | placa card `ROW7I93`, OCR `RQW7193`, fotos `ROW7I93` | conferir (provável OCR), nunca diverge |
| 17/24 | card/CRLV `ROW7I93`, foto `ROW7193` padrão antigo | diverge "placa física no padrão antigo" |
| 20/25 | ROP8F19 gravado (CRLV com `crlv: False`) | campos Placa, Chassi e Renavam presentes |
| 15 | foto do chassi com 16 caracteres | conferir "chassi incompleto na foto" |
| 22 | CNH IA `JOSE JOAO DE ALBUQUERQUE CHAVES JUNIOR`, OCR com a linha `JOSE JOAO ALBUQUERQUE CHAVES JUNIOR` | `no_ocr` = False → "só a IA leu"; o card `ALBUQUERUE` segue diverge |
| 12 | celular `(61) 99519-6170`, não está nos documentos | ok "informado pelo consultor" |
| 12b | `(61) 90000-0000`, `00000000000`, `(00) 00000-0000` | diverge |
| 7/11/19 | `joao @gmail.com`, `joaogmail.com`, `joão@gmail.com`, `joao@gmail.con`, `joao@hotmail.com` | diverge ×4, ok |
| 10/18 | ANCORE em 19/11/2026 com a linha `10/11/2026 → 25/12` | sugere 25; planilha sem ela → aviso "planilha de vencimentos sem liberação recente" |
| 18b | sugerido 25, analista põe 10 (também liberado) | não vira diverge (teste manual na extensão) |
| km | `"Aproximadamente 279.703 km"` → 279703; `"0 km/h; há também…"` → null + incerteza; `"256 km exibidos; não é possível…"` → null | |
| 16/26 | ROP8F19, foto do motorista com o vidro aberto | `vidros_abertos` não vazio (teste com IA, opcional) |
| 1 | RG enviado sem CNH | campos RG/órgão lidos do RG (depois da resposta) |

---

## 5. Perguntas para a Barbara
1. **YBR (SOH2F60):** o CRLV diz YBR 150 e o card diz YBR 125i. "Está correto" quer dizer que o card está certo? O CRLV que a IA leu é deste veículo?
2. **Ano (TGE3G19):** o CRLV diz fabricação 2025 / modelo 2026? Qual dos dois vai no campo "Ano modelo" do card?
3. **Renavam (UUP4G67):** o renavam no card é mesmo "41900"? Qual era o número certo?
4. **RG (OGU2A61):** o associado mandou RG em vez de CNH? O campo RG deve ter o número do RG ou continua sendo o CPF (como está hoje no código)?
5. **Vencimento:** a data de referência é a da vistoria, a da cotação ou o dia em que se analisa? A planilha `VENCIMENTOS DAS ASSOCIAÇÕES` tem versão nova
   (a nossa termina em 22/10/2026)? Escolher outro dia liberado (mais cedo) é aceito ou tem que ser sempre o último?
6. **Telefone 2:** continua a regra "sem 2º celular, preencher com zeros"? (Ela conflita com "zeros = placeholder" do celular 1.)
7. **E-mail:** quais domínios são aceitos? Domínio próprio de empresa (ex.: @empresa.com.br) vale?
8. **Veículo em oficina (QBJ5F75):** vistoria feita em oficina deve barrar, alertar ou só informar? Como se reconhece na foto?
9. **Brindes/mensalidade (UHA8I52):** onde está a regra dos brindes liberados "de acordo com o laudo"? Isso é para o robô fazer?
10. **Redução de cota (TCC2F04):** o que é redução de cota no valor protegido, como aparece no card e qual é a regra?
11. **Placa Mercosul × antiga:** é divergência que devolve o card (o associado tem que trocar a placa) ou só um aviso?
12. **Avarias:** quais avarias mudam a decisão (lanterna quebrada × trinca)? Dá para ter uma lista do que reprova e do que só anota?

---

## 6. Próximos passos
1. Trazer do servidor (`/opt/cadastro/robo/saida/assistente/`) as pastas dos cards #2, #4, #9 e #21 para subir a confiança.
2. Levar as perguntas da seção 5 para a Barbara.
3. Implementar grupo por grupo, na ordem da seção 3, com aprovação de cada grupo.

## 7. Situação depois da implementação (27/11/2026)

Os 21 cards foram reanalisados no PowerCRM real (só leitura), verificados um a um e fotografados com a extensão
(`robo/saida/prints-feedback-barbara-20261127/`, com `verificacao_final.txt`). Regressão: `python -m robo.testar_feedback` (36/36).

| # | Placa | Situação |
|---|---|---|
| 1 | OGU2A61 | ✅ RG enviado no lugar da CNH é reconhecido; campo RG confere com o número do RG |
| 2 | SOH2F60 | ✅ o card foi corrigido para YBR 150 (a IA estava certa); Modelo confere |
| 3 | JHZ6H62 | ✅ Marca confere (apelido MMC coberto no teste) |
| 4 | TGE3G19 | ✅ não diverge mais; sem CRLV (zero km) fica "conferir: não encontrado" |
| 5 | KAS8H79 | ✅ lanterna: "faltando peça (grave)" / "quebrado", além da trinca |
| 6 | CNX9282 | ✅ Modelo confere; o "chassi indica 2002" era outra sequência do OCR e o CRLV diz 1998 |
| 7 | FHQ6J70 | ✅ e-mail conferido; o card já foi corrigido (regra do espaço provada no teste) |
| 8 | FLK6D15 | ✅ Citroën × CITROEN confere |
| 9 | UUP4G67 | ✅ o documento é nota fiscal: renavam "conferir" (não diverge) |
| 10, 18 | FNO7D88, FGS6A56 | ✅ dia 25 confere (liberação 10/11 → 25/12) |
| 11, 19 | JKB1389, TNU2G01 | ✅ e-mail conferido |
| 12 | JKB1389 | ✅ telefone informado pelo consultor confere |
| 13, 14, 23 | QBJ5F75, UHA8I52, TCC2F04 | ➖ dependem da Barbara (oficina, brindes, redução de cota) |
| 15 | FRT3D50 | ➖ a IA não lê chassi gravado com confiança (3 de 3 fotos reais erradas): só registra incerteza |
| 16, 26 | FGS6A56, ROP8F19 | ✅ vidro aberto detectado |
| 17 | FGS6A56 | ✅ placa física antiga FGS6056 × Mercosul FGS6A56 → diverge |
| 20, 25 | BVT8A66, ROP8F19 | ✅ placa, chassi e renavam na tela e conferidos |
| 21 | ROW7I93 | ✅ card corrigido para RQW7I93; leitura parecida do OCR é alerta, não divergência |
| 22 | RQC6C25 | ⏳ não reanalisado: o card hoje tem tag PAMMELA (o assistente só abre BARBARA). Coberto pelo teste |
| 24 | TCC2F04 | ➖ as fotos atuais já mostram placa Mercosul: não há mais o que apontar (regra provada no #17) |

Pontos de melhoria vistos nos testes: a IA marcou "vidro aberto" numa foto com as portas abertas (CNX9282/ROP8F19, certeza média);
o prompt pode dizer que porta aberta não é vidro aberto.
