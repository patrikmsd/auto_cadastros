# Robô de conferência de cadastro · PowerCRM

Confere cards de cadastro de proteção veicular no PowerCRM: lê o card, baixa as fotos da vistoria, faz OCR local dos
documentos, usa IA (OpenAI `gpt-6-luna`) para fotos, FIPE, tabela e documentos, e aplica as regras da planilha
`BASE REGRAS ROBO CADASTRO.xlsx`. **No CRM o robô só lê**: quem preenche e salva é o analista.

## Peças

| Comando | Para quê |
|---|---|
| `python -m robo.assistente --rede` | **Produção.** Servidor com fila (porta 8780) + extensão do Chrome (`extensao/`) que mostra o resultado dentro do card |
| `python -m robo.lote` | Confere em lote os cards da semana no filtro das analistas (só leitura) |
| `python -m robo.evals` | Mede se o robô acertou, contra o que ficou salvo no CRM (só leitura, sem IA). No servidor roda sozinho às 12:30 e 19:00; resultado em `/admin#evals` |
| `python -m robo.demo` | Um card, etapa por etapa, com painel ao vivo (http://127.0.0.1:8765). Grava só no card de teste `62qVR7BlEy` |
| `python -m robo.painel robo/saida/<pasta>` | Revê uma execução gravada |
| `comparar_mistral`, `comparar_ocr_llm`, `testar_casos` | Comparações antigas (Mistral × RapidOCR, OCR × IA). Guardadas porque justificam a escolha do OCR de hoje; nada em produção chama |

**`robo/ocr.py` é o OCR de produção** (RapidOCR local, de graça): `ler_imagem`, `cpf_valido`, `renavam_valido` e os
regex de placa/chassi/CPF/renavam. Chamam-no `assistente`, `demo`, `gpt`, `regras`, `validar_docs` e `extrair`.
Chamava-se `ocr_teste.py` até 15/12/2026 e o nome fazia parecer sobra de teste. `robo/mistral.py` é o OCR **pago** da
Mistral, usado só pelo comparador. `gpt.py` e `explorar.py` também são de produção (IA e leitura do card).

Rode sempre com `.venv\Scripts\python.exe` a partir da raiz, com `PYTHONIOENCODING=utf-8`.

## Servidor (produção)

Roda num **servidor Ubuntu sem tela** (headless) da rede local, como serviço systemd. Não existe janela de login:
o robô entra sozinho com `login`/`password` do `.env` e clica na empresa (`empresa=` no `.env`, padrão
`ANCORE PROTEÇÃO VEICULAR`, a que tem o funil de vendas `FUNIL_VENDAS`). Se o login falhar, o card dá erro com o motivo
e a foto da página fica em `robo/saida/logs/login_falhou-*.png`.

Requisitos: Ubuntu 24.04 (Python 3.12+; no 22.04 o instalador explica como pôr o 3.12), usuário comum com sudo.

1. Copiar o projeto (`git clone` ou cópia) e o `.env` (fora do Git) para o servidor.
2. Da raiz, com o usuário do serviço: `bash servidor/instalar.sh`. Ele instala as bibliotecas do sistema, o `.venv`, o
   Chromium do Playwright, cria e liga o serviço `assistente-powercrm` (religa sozinho 10 s depois de cair e liga junto com
   o servidor) e, se o `ufw` estiver ativo, libera a porta 8780 só para redes internas. Para atualizar o código, rode de novo.
3. Administração: `http://IP_DO_SERVIDOR:8780/admin`, com a senha `admin_senha=` do `.env` (sem ela a página fica
   desligada). Lá se cria e revoga a chave de cada analista, se vê a fila, a sessão do CRM, o custo de IA do dia, os erros,
   o log e as **observações dos analistas**. Reserva pela linha de comando: `--nova-chave "Nome"` / `--chaves`.
   As chaves ficam em `robo/saida/assistente/analistas.json`.
4. Extensão em cada PC: `chrome://extensions` → Modo do desenvolvedor → Carregar sem compactação → pasta `extensao/`.
   O ícone da extensão abre a janelinha de conexão: endereço do servidor (ex.: `http://192.168.0.50:8780`) e a chave.

Comandos: `sudo systemctl status|restart|stop assistente-powercrm` · `journalctl -u assistente-powercrm -f`.
No PC de desenvolvimento (Windows) o mesmo código roda com tela; `ROBO_SEM_TELA=1` força o modo do servidor.

Logs: `robo/saida/logs/assistente-AAAAMMDD.log` (tudo o que sai no terminal, com hora). Custos de IA: `robo/saida/custos_ia.csv`.
Incertezas: `robo/saida/incertezas.csv`. Observações dos analistas: banco SQLite `robo/saida/assistente/assistente.db`
(tabela `observacoes`; o `observacoes.csv` continua como cópia). A porta 8780 é HTTP sem criptografia: **nunca abrir para a internet**.

## Regras que não podem quebrar

- **Só leitura no CRM.** `robo/sessao.py` cancela todo POST/PUT/PATCH/DELETE fora da lista `LEITURA_PERMITIDA` (o PowerCRM
  usa POST até para ler). Gravação só no beta (`ROBO_MODO=teste`), no card de teste durante o clique em Salvar, ou pela
  mesa de revisão (`robo/gravar_crm.py`) **com o login da própria analista**, só dos campos que ela aprovou e só nos cards
  liberados (`gravar_cards=` no `.env`; sem ele, só o card de teste `62qVR7BlEy`). Sem o login dela, nada é enviado.
- Toda chamada de IA registra o custo (`robo/custo_ia.py`); modelo novo precisa entrar em `PRECOS`.
- Toda leitura sem certeza vai para `incertezas.anotar(...)`.
- O robô só preenche e só acusa erro **com prova** (`robo/arbitro.py`). Nome (CAIXA ALTA, sem acento) e combustível ("Flex")
  saem de `robo/formatar.py`, nunca da IA.
- FIPE: a do mês em que a cotação foi feita.
- Antes de mover ou refatorar estrutura, explicar em linguagem simples e esperar aprovação.

## Configuração (`.env` na raiz, fora do Git)

`powercrm`, `login`, `password` (login automático do robô), `api_gpt`, `api_mistral`, `apigoogle`, `anthropic_api_key`,
`admin_senha` (página /admin), `fipe_api` (fipe.api.br), opcionais `gravar_cards` (fase 2: `todos` ou códigos), `empresa`, `gpt_modelo`, `fipe_modelo`, `dolar`, `robo_modo`, `limpeza_dias` (apaga fotos e documentos antigos; ver abaixo).

Dados que mudam e precisam ser atualizados à mão: `robo/regras/tabela_aceitacao_22-05-2026.txt`, `NOMES_ANALISTAS` em
`robo/config.py` (analista nova sem nome ali → o robô abre os cards dela), as planilhas da raiz e o preço do `gpt-6-luna`
em `robo/custo_ia.py` (marcado como não confirmado: conferir na fatura).

## Histórico de mudanças

### 2026-12-28 · só preenche e só acusa com prova, nome e Flex por script, evals (extensão 0.18.0) · **branch `regras-por-empresa`, fora de produção**

Origem: 20 observações da Barbara e da Cintia (09 a 21/12), 6 problemas. Causa principal: uma leitura só (da IA ou do OCR)
valia como verdade, para preencher e para acusar.
- **`robo/arbitro.py`** junta todas as leituras de um campo (texto do PDF, faixa do verso da CNH, OCR com a nitidez, IA,
  chassi gravado) e decide `ok`, `sugerido`, `diverge` ou `conferir`. Prova = texto do PDF, faixa da CNH, OCR nítido, dígito
  verificador que fecha ou duas origens iguais. Leitura impossível nem entra. Sem prova: `conferir`, com botão no próprio
  campo, fora do "Preencher tudo". `arbitro.validar(campos)` é a última coisa do `montar`: campo vazio nunca sai "certo" e
  valor sem prova nunca entra no "Preencher tudo". **Mudou uma regra que decide valor? Mude a data em `arbitro.VERSAO`.**
- Datas da CNH: a IA troca uma pela outra e o OCR "confirmava", porque a data está mesmo escrita no documento.
  `datas_da_cnh` só aceita a data que o OCR também leu e que combina com as outras três (18 anos, ordem, validade até 10 anos).
- Segunda fonte: km = OCR do painel ou outra foto; câmbio = nome na FIPE; sexo = faixa da CNH ou outra foto. Km, câmbio,
  categoria e sexo que só a IA leu ganham botão próprio. Card de empresa (CNPJ): CNH do responsável, menos o nome e o CPF.
- **`robo/formatar.py`**, sem IA: nome em CAIXA ALTA e sem acento; álcool/etanol + gasolina = "Flex". Vale também para o que
  já está no card (`substitui`: troca campo preenchido, letra por letra) e para o que a analista digita na mesa de revisão.
- **Documento chegava deitado à IA (já acontecia em produção)**: o lado era escolhido por quem desse mais letras, e o
  RapidOCR também lê texto deitado. De 117 documentos principais, 21 iam na posição errada, 16 deles virados pelo próprio robô.
  `motor_ocr.giros` agora procura o texto na foto como veio e girada, e lê uma amostra nos dois sentidos. Conferido em 119
  documentos reais chegando em 3 posições: 118 saem sempre do mesmo lado; o outro, quase sem texto, só falha se chegar de cabeça
  para baixo. A selfie nunca é girada para a IA.
- **Print de iPhone (PNG de 16 bits por cor; também em produção)**: o OCR lia chuvisco e a cópia girada ia branca para a IA, que
  respondia "ilegível" (CNH-e e CRLV-e do CNX9282, CNH-e do TXH6G67). Eram 6 imagens em 4 de 61 cards. `ocr.ler_imagem`
  converte para 8 bits, e também gira a foto que traz a rotação só anotada no arquivo (EXIF).
- **Número da casa (também em produção)**: o robô juntava todos os dígitos do campo ("656 AP 1" virava 6561, "S/N, CASA - 01"
  virava 1). `formatar.numero_da_casa` pega só o número, e "S/N" no comprovante confirma o "0" ou "00" do card. Prova = o número
  na linha da rua (`validar_docs.numero_no_ocr`): um "12" solto aparece em qualquer data. Em `no_ocr`, valor com número no meio
  ("RUA 5", RG curto) só é confirmado inteiro, na mesma linha.
- **Evals** (`robo/evals.py`, `/admin#evals`): 12:30 e 19:00 (`servidor.evals_horarios` no config.yaml > `evals_horarios=` no
  `.env`; "não" desliga; com `--local` só no botão). Sem IA. Roda os casos fixos e reabre no CRM, só leitura, até 30 cards que
  saíram do filtro das analistas. Tabelas `evals` e `evals_campos` no assistente.db, `salvo_no_crm.json` na pasta do card.
  "difere do documento" (o robô tinha prova e ficou salvo outro valor) sai da conta e aparece em lista própria. Nos 7 casos
  reais o errado era o card: 5 conferidos a olho no documento, 2 câmbios pelo nome da FIPE e pela foto.
- Extensão 0.18.0 e mesa de revisão: "certo" e "precisa olhar" no lugar de "confere" e "conferir", que se confundiam; campo
  que ficou vazio na tela mostra "vazio"; "está errado" virou "o robô errou" e "o card estava errado".
- `gpt.py`: da 2ª tentativa em diante a OpenAI só tinha 5 a 20 s para responder (a mesma variável servia para a pausa e para
  o limite). Conta sem crédito falha na hora, com o motivo, e o card sai com o que o OCR leu. `incertezas.cnh_valida` recusava
  algumas CNHs válidas.
- **Medido** em 38 cards terminados, contra o que ficou salvo no CRM (mesmas fotos e mesma leitura da IA, código antigo × novo):
  acerto 97,6% → 99,7%; inventado no "Preencher tudo" 11 → 0; acusou à toa 7 → 1; deixou passar 4 → 0. Erros que sobraram: cor
  (TGE3G19) e categoria (UHA8I52) lidas só pela IA, e a tabela do TGE3G19.
- Testes sem CRM e sem IA: `testar_arbitro` 81, `testar_evals` 52, `testar_giro` 15, `testar_feedback` 36 (4 conferências
  apontadas para o árbitro). Extensão no Chromium do Playwright com um card inventado: 23 de 23.
- **Não testado**: leitura nova pela IA com os documentos em pé (a chave da OpenAI deste PC está sem crédito) e a extensão no
  Chrome das analistas. Ao subir: recarregar a extensão em cada PC.

### 2026-12-28 · limpeza do que não era usado

- Apagada `docs/diagramas/` (4 desenhos de outubro, desatualizados; continuam no histórico do Git, commit `6952405`).
- `TABELA ACEITAÇÃO ANCORE 2026 - 22-05-2026.pdf` foi da raiz para `docs/fontes/`: o robô lê o `.txt` de `robo/regras/`.
- `docs/fontes/valle/` e `docs/feedback-barbara.txt` entraram no `.gitignore`: têm dado pessoal e o repositório é público.

### 2026-12-18 · triagem do feedback das analistas por IA (`robo/triagem_feedback.py`) · teste, nada em produção

- Ideia do Patrik: um modelo lê tudo o que as analistas mandam, compara com o que o robô já faz e decide se cada
  caso vira regra no código (barata, fixa), regra no prompt (precisa de interpretação), as duas, ou não vira regra
  (já existe, caso pontual, falta informação). Sai uma proposta; ninguém aplica nada sozinho.
- `python -m robo.triagem_feedback --feedback docs/feedback-barbara.txt --versao e71b0ff [--provedor gpt|claude]`:
  o "o que já existe" é o código e os prompts do robô na versão pedida do Git (ARQUIVOS no topo do script).
  Saída em `robo/saida/triagem/<data-hora>/` (`triagem.json` e `triagem.md`). Custo registrado.
- Teste: `python -m robo.testar_triagem` compara com o que foi feito de verdade nos 26 casos da Barbara (gabarito
  tirado do diagnóstico). `e71b0ff` é o robô de 27/11, antes das correções: o modelo julga como se fosse aquele dia.
- `gpt.perguntar_gpt_json` aceita `espera=` (padrão 300 s, como antes); `claude-sonnet-5-5` entrou em `PRECOS`.
- **Ainda não rodado**: a rede do ambiente de teste bloqueia a OpenAI e a Anthropic. Rodar no PC.

### 2026-12-18 · limpeza das fotos e documentos antigos (`robo/limpeza.py`)

- Problema: as fotos e os documentos de cada card (CNH, CRLV, comprovante, selfie com documento) nunca eram apagados.
  Ficam em `testes/amostras/<placa>` (o robô de produção baixa ali, junto com as amostras de teste) e em `robo/saida`.
  Neste PC já eram 545 MB + 224 MB. Dado pessoal guardado sem prazo, e disco enchendo.
- `python -m robo.limpeza --dias 90` mostra o que sairia; com `--apagar`, apaga. Só imagem e PDF com mais de N dias.
  Os textos ficam (resultado.json, índice, banco, custos, incertezas): histórico e acurácia continuam.
  Foto apagada some do painel e da mesa de revisão; analisar o card de novo baixa outra vez.
- Nunca apaga: pasta com arquivo `.manter`, amostra com `gabarito.json` e a `PKD6E70`. Mínimo de 7 dias.
- Automático: `limpeza_dias=90` no `.env` do servidor. O assistente limpa ao ligar e depois a cada 24 h, e escreve
  o resumo no log. Sem a linha, nada é apagado sozinho.
- O prazo (90 dias?) é decisão do negócio. Antes da primeira limpeza neste PC, pôr `.manter` em
  `robo/saida/prints-feedback-barbara-20261127/` se os prints devem ficar.
- Junto: `assistente.py` voltou a abrir no Python 3.10 (uma f-string da análise automática só abria no 3.12) e
  saíram 11 imports e f-strings sem uso. Testes: `testar_limpeza` 10/10, `testar_feedback` 36/36,
  `teste_fonte_regras` 16/16. Não testado: rodando dentro do serviço no Ubuntu.
- Raiz arrumada: as 2 páginas salvas do PowerCRM foram para `docs/fontes/valle/` e o `feedback-barbara.txt` para
  `docs/`. Apagados `Extensão V5.zip` (sai de novo compactando `extensao/`) e `FORMULARIO-VALLE-O-QUE-FALTA.xlsx`
  (cópia em `Shared/padrao-dados-powercrm/`).

### 2026-12-17 · mesa de revisão fase 2: gravar no CRM com o login da analista · **branch `regras-por-empresa`, fora de produção**

- Pedido: gravar no card os campos validados, "com uma trava no envio se não colocar e-mail e senha".
  `robo/gravar_crm.py` + rotas `POST /api/revisao/crm/entrar|sair`, `POST /api/revisao/gravar`,
  `GET /api/revisao/crm` (conectada?) e `GET /api/revisao/gravacao/<codigo>` (plano + andamento).
- Login: a analista põe o e-mail e a senha DELA do PowerCRM na mesa de revisão; o robô entra num navegador sem janela,
  escolhe a empresa do servidor e guarda só a sessão em `robo/saida/.../assistente/sessoes_crm/` (arquivo com hash da
  empresa + nome da chave). A senha não é gravada nem aparece no log. "sair do CRM" apaga a sessão.
- **Trava**: sem sessão dela o botão aparece "🔒 Gravar no CRM" e abre o login; o servidor recusa (403 `precisa_login`).
  Sessão vencida no meio → apagada e pede login de novo. Card fora de `gravar_cards` → recusado (padrão: só
  `62qVR7BlEy`). A sessão do robô (login do .env) nunca grava por aqui.
- O que vai: ✓ certo em sugestão do robô (`pode_preencher`/`pode_trocar`) grava o valor do robô; ✎ corrigido grava o
  valor da analista. Pendência, campo sem marca, valor mascarado ou igual ao card ficam de fora. Só campos de
  `GRAVAVEIS` (contato, endereço, CNH, cor, motor, ano de fabricação, km, chassi, renavam); tabela, FIPE, modelo,
  cidade/estado, placa, vencimento e afins ficam de fora ("mexe no preço ou na cotação: grave à mão").
- Gravação: abre o card com a sessão dela, preenche aba por aba (Contato, depois Cotações; digitando nos campos com
  máscara, como a demo), clica em Salvar com a porta da trava aberta só para pedidos que citam o card, fecha "Possível
  duplicata" com Cancelar. Depois **abre o card de novo e confere** campo a campo. Tabela `gravacoes` no assistente.db
  (quem, e-mail do CRM, antes, pedido, depois, resultado, detalhe).
- Testado sem CRM: trava sem login (403), e-mail/senha vazios (400), card não liberado (403), plano (sugestão aprovada,
  corrigido, campo de preço de fora), trava de envio 7/7 (GET e leitura passam; gravação só com o código do card e
  durante o Salvar; DELETE e outro card bloqueados), telas no Chromium (botão travado, login, plano; 0 erros).
  **Não testado: o login real e o Salvar no PowerCRM** (precisa da senha de uma analista: teste no card `62qVR7BlEy`).

### 2026-12-17 · FIPE pela fipe.api.br (extensão 0.17.2) · **branch `regras-por-empresa`, fora de produção**

- O Patrik conseguiu uma chave da fipe.api.br (`fipe_api=` no `.env`). `robo/fipe.py` pergunta a ela primeiro
  (`https://fipe.parallelum.com.br/api/v2`, cabeçalho `X-Subscription-Token`) e devolve a resposta no formato do site
  oficial, então o resto da conferência não mudou. Falhou (rede, limite, erro do servidor) → site oficial, com aviso no
  log. "Não achou" no código FIPE do card ou no valor é confirmado no site oficial antes de virar DIVERGENTE; lista
  vazia de modelos de um combustível vale como veio. Sem a chave: só o site oficial, como antes.
- Mesmos códigos da FIPE (tabela do mês: 338 = outubro/2026; marca; código; ano-combustível) e meses antigos pelo
  `reference`. Conferido contra o cache do site oficial: 40/40 valores, 6/6 listas de marcas, 15/15 listas de modelos e
  os anos de 40 códigos iguais (muda só o rótulo, "2025" × "2025 Flex", que o robô não usa para decidir).
- A fipe.api.br não tem o código de autenticação da FIPE: painel, demo e extensão mostram "fonte fipe.api.br" no lugar.
- Limite visto nos cabeçalhos: 50 (`x-throttle-limit`); o site fala em 1.000 consultas/dia no plano grátis. O cache
  (`fipe_cache.json`) segura a maior parte; ~10-20 consultas por card novo. Consulta por placa existe (alfa, 10/mês no
  grátis) e não foi ligada.

### 2026-12-17 · tema claro, visor de imagens e resumo com detalhe ao passar o mouse

- Pedido: "cores ruins, tema claro, conferir melhor as imagens (zoom, giro), texto grande demais, resumo e detalhe no
  mouse". O modo escuro automático saiu de `admin.html`, `assistente.html` e `painel.html` (agora sempre claro).
- `robo/revisao.html` refeita: paleta clara neutra, letra 13 px, linhas compactas. Texto longo aparece cortado e o
  completo surge ao passar o mouse (`data-dica`), assim como a nota e a fonte do robô (selo com ⓘ). Avisos e
  conferência da lateral ficam numa linha cada, com o detalhe no mouse.
- Visor de tela cheia (clicar no recorte ou em "🖼 fotos"): zoom na roda do mouse no ponto apontado, arrastar para
  mover, duplo clique aproxima, botões − + ajustar 1:1 ⟲ ⟳ ‹ ›, teclas Esc ← → + - 0 1 r, contorno liga/desliga e a
  tira com todas as fotos do card. Testado no Chromium do Playwright (zoom, giro, troca de foto, Esc; 0 erros no console).
  Não testado num Chrome real.

### 2026-12-17 · revisão do visual (extensão 0.17.1)

- Pedido: "tudo mal formatado, com quebras de linha sem sentido". Revisado com print de todas as telas (Playwright,
  antes × depois; o painel da extensão desenhado numa página que imita o card, com as chamadas desviadas ao servidor local).
- Página inicial: código, data e resultado sem quebrar; "6 sugestões · R$ 0,11" (era "sugestão(ões) · 36 campo(s) ·
  R$ 0,1121" em 3 linhas); atalhos para Mesa de revisão e Administração no topo.
- Extensão: título do item numa linha só (o botão "ver no doc" empurrava a aba "Contato" para baixo), painel 370 → 400 px.
- Mesa de revisão: cabeçalhos sem quebra, botões ✓/✎/⚠ numa linha; a coluna lateral (avisos, conferência) só fica ao
  lado em tela ≥ 1700 px, abaixo da tabela no resto (cortava os botões em 1366 px).
- Plurais escritos ("1 linha", "2 sugestões", "3 possíveis avarias") no lugar de "(s)/(ões)/(is)" em todas as telas.

### 2026-12-17 · mesa de revisão `/revisao` (fase 1: não grava no CRM) · **branch `regras-por-empresa`, fora de produção**

- Ideia do Patrik: cards com uma tag "IA" analisados sozinhos e conferidos **fora do CRM**, numa tela "antes → de onde
  veio → depois"; a analista só corrige o que deu errado; daí sai a acurácia. Combinado em 3 fases: (1) tela de revisão,
  sem gravar no CRM; (2) gravar no CRM os campos aprovados **com o login da própria analista** (cada uma tem o seu; o
  mesmo login vale em ANCORE, Valle, BR Truck...; só e-mail e senha), guardando só a sessão e descartando a senha, e
  relendo o card depois de salvar; HTTPS dispensado pelo Patrik (roda só na rede local); (3) pendências ligadas ao CRM.
- Fase 1 feita: `robo/revisao.html` + `robo/revisao.py`, rotas `/revisao` e `/api/revisao/*` (cards, card, marcar,
  acuracia, pendencias, exportar CSV). Entra com a chave da analista (a mesma da extensão). Por campo: ✓ certo,
  ✎ corrigido (valor certo obrigatório), ⚠ pendência (motivo obrigatório), desfazer; pendência do card inteiro
  (`campo = "_card"`); botão "marcar os 'confere' como certos". Linha mostra o **recorte** do documento em volta do
  campo com o contorno (`contorno.recorte`, `&recorte=1` na `/api/imagem`); clicar abre o documento inteiro.
- Banco: tabela `revisoes` no `assistente.db` (uma linha por marca, nunca apaga; vale a mais recente do campo naquela
  análise = `pasta`). Acurácia = certos ÷ (certos + corrigidos), só da análise atual de cada card; pendência fica fora.
  Por campo (com exemplos do erro), documento, situação dada pelo robô e analista.
- Armadilha: o servidor roda como `__main__`; `import robo.assistente` dentro de outro módulo cria uma cópia vazia
  (fila e índice vazios). `revisao.ligar(sys.modules[__name__])` no início do servidor resolve.
- Falta da fase 1: a tag "IA" (o Patrik vai criar no CRM; depois ler o id de cada empresa, só leitura, e pôr no filtro
  da análise automática). Testado: rotas com o servidor local (marcar, validações, acurácia, pendências, CSV) e a página
  no Chromium do Playwright (lista com 37 cards, card com recortes, corrigir, zoom, acurácia; 0 erros no console).
  As 3 marcas de teste foram apagadas do banco local. `testar_feedback` 36/36.

### 2026-12-16 · contorno de onde cada campo foi lido no documento (extensão 0.17.0) · **branch `regras-por-empresa`, fora de produção**

- Pedido do Patrik: "contornar o campo de onde a informação foi retirada". A IA dá o valor mas não a posição (e o
  modelo erra coordenada); o OCR local sabe onde está cada texto. `robo/contorno.py` procura o valor do campo nas
  caixas do OCR (caixa sozinha ou até 3 vizinhas na mesma linha; valor de até 3 letras só com a caixa igual, senão o
  "D" da categoria grudava em "HABILITAÇÃO"; foto de lado tenta girada). `assistente._contornar` põe em cada campo
  vindo de documento a `caixa` (fração 0-1 da foto), com cache em `contornos.json` na pasta do card. Falha aqui nunca
  derruba o card. Custo: zero de IA, ~6-14 s de OCR por card (uma foto por vez, trava do `motor_ocr`).
- `/api/imagem/<card>?r=<foto>&c=<campo>` devolve a foto com o campo marcado (marca-texto amarelo + borda vermelha +
  nome do campo). Extensão: campo com contorno tem o botão **"ver no doc"** (no lugar de "foto"), que abre a central de
  fotos com o contorno e a faixa "contornado: onde o robô leu X".
- Sem contorno ≠ IA errou: o OCR não leu aquele ponto (foto escura, chassi borrado, campo que no painel é texto
  composto como "Carro ou utilitário pequeno"). Testado em 6 cards gravados: ~75-80% dos campos de documento
  contornados; a CNH do UHA8I52 (escura, de lado) ficou sem nenhum.
- **Bug achado no caminho** (`robo/ocr.py`): o CRLV do BVT8A66 é um JPEG com o fim cortado (falta 1 byte) e o OpenCV
  devolvia nada: o OCR daquele documento nunca rodou, sem aviso. `ler_imagem` agora tenta o PIL (aceitando arquivo
  cortado) quando o OpenCV falha. Não se sabe se o corte vem do CRM ou do download do robô.
- Testado: `testar_feedback` 36/36; servidor local respondendo a foto contornada (CPF na CNH, chassi no CRLV cortado).
  Não testado: o botão desenhado num Chrome real e um card novo do começo ao fim (os resultados testados receberam o
  contorno depois de prontos).

### 2026-12-16 · vários cards ao mesmo tempo (um por analista) e busca que pegava o card errado · **branch `regras-por-empresa`, fora de produção**

- **Busca do card pegava outro card** (já existia; com vários navegadores ficou frequente): `buscar_card` lia a tela logo
  depois do Enter, com o CRM ainda filtrando, e pegava o primeiro card do funil inteiro. No teste, pedido `JE8xVn8QEz`
  analisou o `yDmVLBOz2R` e entregou como "pronto". Agora só vale card cujo **código ou placa é exatamente o pedido**,
  esperando até 20 s; não apareceu = "nenhum card encontrado", nunca outro. Busca por nome/CPF deixa de achar.
  Não dá para saber daqui se já aconteceu em produção (o índice local só tinha o do teste).
- `robo/assistente.py`: no lugar do trabalhador único, cada analista tem a **faixa** dela (os cards dela em ordem, sem
  esperar os de outra analista) e a análise automática é mais uma faixa, que só pega vaga quando nenhuma analista está
  esperando. Máximo `servidor.simultaneos` do config.yaml (`simultaneos=` no `.env`; padrão 4), cada card com seu
  navegador. Posição na fila e "agora: X" na extensão passam a ser da faixa de quem pediu.
- **OCR um por vez** (decisão do Patrik: "deixa só 1 mesmo, ele lê em série"): `robo/motor_ocr.py`, um RapidOCR só,
  carregado uma vez, com trava. Cada RapidOCR já usa todos os núcleos; vários juntos só brigariam.
- `robo/por_card.py`: custo de IA (`custo_ia.DESTA_EXECUCAO`) e incertezas (`incertezas.ANOTADAS`) por card
  (contextvars; as fotos em paralelo levam o card junto com `por_card.levar`). Fora do assistente, lista única como antes.
  Andamento na tela (etapa, documentos, fotos) vai para o card certo. Travas na gravação de `custos_ia.csv`,
  `incertezas.csv`, cache da FIPE, `tabelas_preco.json` e regras da empresa.
- Login/abrir o CRM um card por vez (`sessao._ENTRANDO`); `esquecer_sessao(carregada_em=)` não apaga sessão que
  outro card acabou de renovar.
- Testado: sem CRM, 25/25 (faixas, limite de vagas, erro não trava a faixa, automático só com vaga livre, custo e
  incertezas separados com 8 threads de foto, OCR nunca 2 ao mesmo tempo); no PowerCRM real (só leitura) 3 cards de
  3 faixas juntos: card certo, incertezas e custo de cada um só dele (169-285 s cada, ~170-300 s os três).
  `testar_feedback` 36/36, `teste_fonte_regras` 16/16, `teste_carregador` 17/17. Não testado no Ubuntu (memória com 4 navegadores).
- **Imagem que a OpenAI não abre derrubava o card** (Valle, `B2N9qQQPDq`): o app de vistoria mandou o aviso "execução
  não realizada" como PNG "CgBI" (formato só de iPhone) com nome `.jpg`, e a chamada dos documentos voltava 400
  `image_parse_error`. `gpt._imagem_para_ia` decide pelo conteúdo do arquivo: JPEG vai como está, PNG ganha fundo
  branco, outro formato vira JPEG, e o que não abre vai como imagem branca "IMAGEM ILEGIVEL" no mesmo lugar.
- Card pulado (tag de outra analista) ou com erro: o servidor manda `motivo` e o painel mostra (extensão 0.16.1);
  antes voltava para "ainda não foi analisado" e parecia que tinha travado.

### 2026-12-16 · um servidor por empresa, empresa visível e trava de empresa trocada (extensão 0.16.0) · **branch `regras-por-empresa`, fora de produção**

- `--empresa <slug>` (ou `ROBO_EMPRESA`) no assistente, demo e lote: lido em `robo/config.py` na importação. Nome
  clicado no CRM, funil, tags, vistoria, analistas (nomes e liberadas), porta, rótulo/cor e `id_crm` vêm de
  `padrao/empresas/<slug>/config.yaml` (seções novas `servidor:`, `visual:` e `crm.id_empresa`); regras só dos CSV
  (`regras_fonte=padrao` forçado). Pasta de saída: ANCORE continua em `robo/saida`; outra empresa em
  `robo/saida/empresas/<slug>/` (resultados, fila, chaves, observações, log, custos, incertezas, caches).
  `empresa=` no `.env` que bata com um `config.yaml` também escolhe a empresa. Sem nada disso: igual a antes.
- **Config do CRM da Valle lida no CRM (só leitura, login do robô)**: não é a da ANCORE. Empresa nº 967 (ANCORE 147,
  `window.currentCompanyId`), funil "Vendas" `a2e8ee14-635a-4426-96bf-a111519fb98f`, tags 27232 (ANALISAR - CADASTRO COM
  PENDENCIAS LEVES) e 26498 (ANALISAR - CONTRATO COMPLETO); a 27233 (REANALISE) ficou fora até confirmarem. Tags de
  analista de lá: GEOVANNA ALVES e ESTER SENA. Com o funil da ANCORE o CRM da Valle redirecionava e nada era achado;
  com os dados novos o filtro achou 39 cards.
- API: `/api/quem`, `/api/resultado` e `/api/admin/situacao` devolvem `empresa` {slug, nome, rotulo, cor, id_crm}.
  `/admin`: rótulo grande com a cor da empresa, borda no topo e título da aba.
- Extensão 0.16.0: `empresa_main.js` (world MAIN) põe o `currentCompanyId` da aba em `<html data-asx-empresa>`; todo
  pedido leva esse número e o `background.js` manda só para o servidor daquela empresa. Sem servidor dela, ou sem saber
  a empresa com mais de um servidor configurado → recusa (409) com o motivo. Um servidor só, antigo (sem `empresa`):
  funciona como antes. Opções: lista de servidores (um por empresa, cada um com a chave dele). Painel e selos do funil
  com o rótulo e a cor da empresa. Testado no Node contra os dois servidores locais: 8/8 casos.
- `servidor/instalar.sh ancore valle` cria `assistente-powercrm@<slug>` (modelo systemd, porta do config.yaml) e
  desliga o `assistente-powercrm` antigo (mesma porta 8780); sem argumentos, instala como antes.
- Testes: `testar_feedback` 36/36, `teste_fonte_regras` 16/16, `teste_carregador` 17/17, conferência 12/12.
  Não testado: o painel desenhado num Chrome real e a instalação dos dois serviços no Ubuntu.
- Pedido manual de quem está em `config.IGNORAM_TAGS` (`{"PATRIK"}`; por empresa: `analistas.ignoram_tags` no
  config.yaml) abre qualquer card, com ou sem tag de analista (`explorar.ler_card(ignorar_tags=True)`). Vale pelo
  NOME da chave no servidor (sem acento/maiúscula); a análise automática continua só com `ANALISTAS_LIBERADAS`.
- Decidir antes do deploy: análise automática da Valle (padrão ligado no servidor novo; desligada neste PC em
  `robo/saida/empresas/valle/assistente/auto.json`) e se a 27233 (REANALISE) entra nas tags da Valle.

### 2026-12-16 · Valle destravada: tabelas do CRM sem código, `escolha_tabela` opcional · **branch `regras-por-empresa`, fora de produção**

- A análise responde três perguntas: aceito? (`aceitacao`) → regional? (`regional`) → tabela e % de cota?
  (`tabelas_crm`/`cotas`). Essa ordem agora está escrita uma vez só em `INSTRUCOES_MOLDE` (`robo/decidir_tabela.py`),
  e `escolha_tabela.csv` virou **opcional**: a ANCORE mantém o dela, a Valle não tem. Regra geral nova no prompt:
  tabela especial de 10% nunca é escolhida sozinha.
- `valle/regras/tabelas_crm.csv`: 61 linhas da tela "Tabelas de Preços" do PowerCRM da Valle (páginas salvas pelo
  Patrik, hoje em `docs/fontes/valle/(12) Power CRM (16_12_2026 ...).html`; o "+N" da coluna Regionais está no `data-content` do HTML).
  Regionais: DENTRO 20, FORA 20, PERNAMBUCO 19, CAMINHÕES 2. FORA = DENTRO + 1% nas tabelas comuns. PERNAMBUCO
  não tem LEVES híbrido. Não tem Commander, implemento, Caminhões 5% nem Uber especial.
- **A Valle não numera as tabelas** ("LEVES (7%) (HIBRIDO)", não "01 - LEVES (4%)"): `codigo` aceita vazio no
  carregador, e `decidir_tabela.conferir()` compara por `nome_base()` + % quando a IA não devolve código (a ANCORE
  continua pelo código). `regras._conferir_mensalidade` trata "LEVES (4%/5%)" sem código como a tabela 01.
- `valle/regras/regional.csv`: estados aceitos são padrão (Patrik); cópia da ANCORE com SP FORA, SP2 FORA e
  RIBEIRÃO PRETO virando FORA ("tudo que não é dentro é fora"), a regra antiga na coluna `observacao`.
  Consequência: a regra de rastreador de Ribeirão/SP2 FORA (`regras.py`) não vale na Valle.
- Valle: **0 erros** no carregador. ANCORE igual a antes (os mesmos 2 erros de dado). Testes: `testar_feedback`
  36/36, `teste_fonte_regras` 16/16, `teste_carregador` 17/17 na ANCORE (só roda em empresa com todos os blocos),
  12 casos de conferência por nome (Valle) e por código (ANCORE).
- Falta para o piloto: calendário 2027 (o da Valle termina em 22/12/2026), confirmar se aceitação/preço/cota são
  iguais aos da ANCORE e ver no primeiro card real como o nome da tabela aparece no campo do card.

### 2026-12-15 · regras por empresa em CSV (`padrao/`), lidas pelo robô · **branch `regras-por-empresa`, fora de produção**

Commitado na branch `regras-por-empresa`, a pedido ("sobe um commit com tudo que alteramos"). O `master` continua em
`f2177d9` e o servidor Ubuntu também: **nada disto roda em produção** enquanto o merge e o deploy não forem aprovados.

- `padrao/empresas/<slug>/` guarda as regras de cada empresa em 10 CSV (aceitação, preços, cotas, tabelas do CRM,
  regional, escolha de tabela, exceções, ajustes, vencimentos, coberturas) + `config.yaml` com o nome exato clicado na
  tela "selecione a empresa". `padrao/carregador.py` lê os CSV, trava dado errado com `CHECK`/`UNIQUE` do SQLite em
  memória e monta o texto compacto do prompt. CSV é o único dono do dado; o banco é cópia de trabalho.
- `robo/regras_empresa.py` (novo) entrega as regras da empresa do `.env` (`empresa=`) a partir desses CSV.
  `regras_fonte=` no `.env`: `auto` (padrão: usa os CSV e, em qualquer problema, **volta sozinho** para a planilha
  `BASE REGRAS ROBO CADASTRO.xlsx` com aviso no log), `padrao` (obriga os CSV: card dá erro em vez de conferir com
  regra pela metade) ou `planilha` (comportamento de antes). `decidir_tabela.montar_regras()`, `decidir_tabela.conferir()`
  e `regras._regional_planilha()` passaram a usar a mesma fonte, para o que vai no prompt e o que é conferido em código
  nunca divergirem. O painel do demo mostra de onde as regras vieram.
- Erro de empresa **incompleta** (calendário vencido, regional sem tabela) ficou separado de linha torta: continua
  impedindo subir empresa nova, mas não derruba a carga, porque a planilha antiga tem os mesmos furos sem avisar.
- **Cada empresa tem os dados dela**: nenhum bloco é lido da pasta de outra empresa. A Valle chegou a apontar para os
  CSV da ANCORE (`mesmas_regras_de` + `herdar_blocos`); desfeito em 15/12 a pedido ("os dados que usamos na ancore não
  são exatamente os mesmos da valle"). No lugar entra `partir_de:`, que só pré-preenche o formulário da empresa nova com
  as linhas de uma empresa parecida e serve de base de comparação; o carregador avisa quando um bloco ficou igual linha
  por linha ao da outra, e `padrao/scripts/comparar_empresas.py` mostra campo a campo o que difere.
- Dados: `regional.csv` da ANCORE teve 107 linhas corrigidas (a padronização tinha deixado a regra em MAIÚSCULA, e esse
  texto aparece para a analista). Prompt do CSV × planilha: 61.002 × 51.837 caracteres (+17,7%, ~2.300 tokens por card),
  todo o crescimento na aceitação e no bloco `vencimentos`, que o prompt antigo não tinha.
- Testado sem CRM e sem IA: `python -m robo.testar_feedback` 29/29; `padrao/scripts/teste_fonte_regras.py` 16/16
  (volta para a planilha quando a pasta some, quando a empresa do `.env` não tem pasta e quando uma linha é recusada);
  `padrao/scripts/teste_carregador.py` 17/17 erros plantados barrados; ANCORE carrega 1.930 linhas com 2 erros de
  completude reais (calendário terminou em 22/10/2026; `SP2 FORA` com 7 cidades e nenhuma tabela do CRM) e as duas
  fontes dão a mesma regional (125 × 125) e as mesmas tabelas do CRM (85 linhas; a 86ª da planilha é linha vazia).
  Formulário → importação → carregador refeito ponta a ponta numa empresa de teste.
- **VALLE, estado em 15/12 (fim do dia)**: nome na tela do CRM confirmado pelo Patrik como `VALLE PROTECAO
  VEICULAR` — **sem acento nenhum**, não "arrumar" a grafia (o clique é casamento exato). Já são dados próprios
  dela 1.647 das ~1.934 linhas: `vencimentos` (24, aba VALLE), `aceitacao` (515), `precos` (356) e `cotas` (752),
  estes três extraídos das planilhas que a própria Valle mandou (a coluna `fonte` de cada linha traz o nome do
  arquivo `VALLE_*.xlsx`); o conteúdo é igual ao da ANCORE linha por linha e o carregador avisa isso em toda carga.
  Novo `sem_dados:` no `config.yaml`: bloco declarado vazio **de propósito** vira aviso em vez de erro e entra no
  prompt escrito ("esta empresa não tem nenhuma regra deste tipo"), para a IA não supor regra no buraco; arquivo com
  linha contrariando a declaração é erro. A Valle declara `[ajustes, excecoes]` **a confirmar com o gestor** (os da
  ANCORE são dela: Dourados, consultores de Ceilândia, taxa de risco SP). Ainda travam 3 blocos que só a Valle tem:
  `tabelas_crm` (85), `regional` (152) e `escolha_tabela` (26, depende da regional). Enquanto travarem, com
  `regras_fonte=auto` ligar `empresa=VALLE PROTECAO VEICULAR` faz o robô **cair na planilha da ANCORE** com só uma
  linha de log: para piloto da Valle usar `regras_fonte=padrao`, que faz o card dar erro em vez de conferir errado.
- **Formulário parcial** (15/12, fim do dia): `formulario_empresa.py --so bloco,bloco` gera uma planilha só
  com as abas pedidas e `importar_formulario.py --parcial` aceita planilha sem todas as abas (aba que não vem
  fica como está; sem `--parcial`, aba obrigatória faltando continua sendo erro, porque o caso comum é o gestor
  ter apagado sem querer). Serve para empresa no meio do caminho não receber as 10 abas de novo por cima do que
  já está certo. Dois bugs de caminho no mesmo arquivo: o valor de `--partir-de`/`--so` era contado como
  argumento posicional e o script morria no modo de usar; e `importar_formulario.py` estourava
  `FileNotFoundError` ao checar se um bloco já tinha conteúdo quando o CSV ainda nem existia — justo o caso da
  empresa nova. `saida/FORMULARIO-VALLE-O-QUE-FALTA.xlsx` (3 abas: `regional` 152, `tabelas_crm` 85,
  `escolha_tabela` 26, pré-preenchidas com a ANCORE em laranja) está em `Shared/padrao-dados-powercrm/`.
  Ida e volta testada numa cópia descartável da Valle: os 3 blocos entram, a empresa vai a 1.910 linhas e sobra
  **1 erro real** — `SP2 FORA` com 7 cidades e nenhuma tabela do CRM, o mesmo furo que a ANCORE tem.
- **Faxina da raiz** (15/12): os 5 desenhos de fluxo que estavam soltos na raiz e em `docs/` foram para
  `docs/diagramas/`; as versões antigas do mesmo desenho (`fluxo-cadastro-powercrm.drawio` e `-v2`) saíram, ficou só a
  v3 com o nome limpo, e o `Cadastro processo.json` (que era um draw.io com extensão errada) virou
  `cadastro-processo-original.drawio`. Saíram também `extensao.zip` (sai de novo compactando a pasta `extensao/`) e os
  `__pycache__`. Nenhum código lia esses arquivos; `python -m robo.testar_feedback` continua 36/36.
  As planilhas e PDFs têm de **continuar na raiz**: `robo/precos.py` procura `VALLE TABELA PREÇO *.pdf` ali e
  `regras.py` procura as duas planilhas ali. Segunda rodada, a pedido ("pode tirar", "pode renomear", "faça um só"):
  - **`robo/ocr_teste.py` → `robo/ocr.py`**, com os 17 `import` e as citações dos documentos ajustados. O nome antigo
    fazia o OCR de produção parecer sobra de teste — tanto que ele entrou por engano numa lista de candidatos a
    remoção. É ele quem lê CRLV, CNH e comprovante (RapidOCR local); `robo/mistral.py` é o OCR **pago** da Mistral,
    usado só pelo comparador, e **fica onde está**: é o que justifica a escolha do OCR de hoje.
  - **Os 4 manuais do `padrao/` viraram um: `padrao/MANUAL.md`** (1.018 → 474 linhas). Saíram
    `PADRAO-DADOS-POR-EMPRESA.md`, `NOVA-EMPRESA-PASSO-A-PASSO.md`, `CRIAR-EMPRESA-DO-ZERO.md` e
    `COMO-PADRONIZAR.md`, que explicavam a mesma coisa para três públicos e já tinham trecho vencido (a Valle
    "herdando" da ANCORE, "nada está ligado no robô", `scripts/resolver_empresa.py`, que não existe). Cópia em
    `Shared/padrao-dados-powercrm/MANUAL.md`. **Atenção:** o `AGENTS.md` do agente Cadastrador de Empresas ainda
    manda ler os 3 manuais antigos pelo nome.
  - `PROCESSOS CADASTRAIS DAS ASSOCIAÇÕES (1).docx` e `ESTADOS ACEITOS ARX.xlsx` **não foram apagados**, apesar de
    autorizado: abertos antes de apagar, são fonte de regra, não sobra. O docx é o manual de processo das
    associações (TABELAS, REGULAMENTO, ACEITAÇÃO, DENTRO/FORA/RIBEIRÃO PRETO, VENCIMENTOS, PENDÊNCIAS, VISTORIA) e
    o xlsx tem 28 estados com `% de aumento de cota`. Foram para `docs/fontes/`.
  - `README.md`: ganhou o mapa das pastas e a seção das duas fontes de regra (`padrao/` × planilha, com o
    `regras_fonte=`). Antes não citava a pasta `padrao/` nenhuma vez. Corrigido também o `ANALISTAS_LIBERADAS`,
    que no texto era só BARBARA e no código é `{"BARBARA", "CINTIA"}`.
- Pendente do lado do negócio: calendário 2027 das duas, tabelas da `SP2 FORA`,
  24 linhas "lista PARCIAL", 4 ajustes "a confirmar" e `coberturas.csv` de ninguém. `regras.vencimento_liberado()`
  continua lendo `VENCIMENTOS DAS ASSOCIAÇÕES.xlsx` pela aba da **cooperativa do card** (MASTER, PLENA, 7 MARES),
  não pela empresa do `.env`: o bloco `vencimentos` do padrão hoje só alimenta o prompt.

### 2026-12-01 · PowerCRM lento ao abrir derrubava a análise do card

- Às 08:52 um card deu erro com `Page.goto: Timeout 30000ms exceeded`: o painel `/company/dashboard` não abriu em 30 s
  (padrão do Playwright) no `abrir()` de `robo/sessao.py`. Minutos depois o site respondia em 0,3 s: lentidão passageira
  do PowerCRM ou da Cloudflare, não sessão nem código.
- `abrir()` agora tenta abrir o painel até 3 vezes, 45 s cada, e cada tentativa usa uma aba nova (repetir o `goto` na
  mesma aba com a navegação anterior pendente dá `net::ERR_ABORTED`). Também pega erro de rede (`playwright.Error`), não
  só o timeout. Sem sucesso nas 3, fecha o navegador e o card dá erro "PowerCRM não abriu em 3 tentativas" com o motivo.
- Testado: servidor que nunca responde → 3 tentativas e a mensagem certa; 1ª tentativa forçada a estourar → a 2ª abre o
  PowerCRM real (só leitura) com 1 aba. Precisa reiniciar o serviço.

### 2026-11-27 · feedback da Barbara (26 casos) corrigido (extensão 0.15.0)

Diagnóstico e plano: `docs/diagnostico-feedback-barbara.md`. Regressão: `python -m robo.testar_feedback` (36 testes, sem IA).
- Marca: `_so_letras` tira acento (Citroën = CITROEN); `mesma_marca` com apelidos (MMC = Mitsubishi, VW, GM, M.BENZ, I/).
- Modelo: igual ao nome da FIPE e à versão da IA → confere, mesmo com a FIPE em dúvida por outro motivo (ano pelo chassi).
- Ano modelo: diferença lida pela IA ou só pelo chassi vira "conferir". FIPE: chassi com 1 ano de diferença, ou com o CRLV
  trazendo o ano do card, é ALERTA (não DIVERGENTE).
- Telefone (regra da Barbara): informado pelo consultor = confere; só número de enfeite (900000000, (00) 00000-0000) diverge.
  Celular 2 continua com a regra interna "tudo 0". E-mail (`problema_email`): espaço, acento, sem @, final errado (gmail.con).
- Vencimento: referência é a data de criação do card (`regras.data_do_card`), não o dia da análise. Planilha que acabou
  (ANCORE termina em 22/10/2026) segue o padrão mensal dela com aviso "deduzido · atualize a planilha" (19/11 → 25/12).
  Sugestão sai mesmo sem CRLV. Na extensão, outro dia escolhido fica laranja (`outro_valor`), não vermelho.
- Placa, chassi e renavam SEMPRE na tela (`conferir_placa_chassi_renavam`): OCR do documento + IA lendo o CRLV (chassi e
  renavam no schema, `VERSAO_DOCS` 4). Só caracteres parecidos (RQW7193 × ROW7I93) → conferir, não diverge. Renavam com zeros
  à esquerda. Nota fiscal (zero km) não vale para placa/renavam: o "RENAVAM" dela é o código do modelo.
- Placa física antiga nas fotos (FGS6056) × card/CRLV Mercosul (FGS6A56) → diverge "a placa física precisa ser trocada".
- RG: tipo `rg` na leitura dos documentos (associado manda identidade no lugar da CNH); campo RG confere com CPF ou RG lido.
- Nome: prompt pede o nome letra por letra; contraprova OCR pela sequência inteira (`validar_docs.nome_no_ocr`): o "DE"
  inventado não é mais "confirmado", e vale o nome impresso.
- Fotos (`analisar_fotos.PERGUNTA`): `km_total` número, vidros `abertos`, `placa_padrao`, `chassi_completo`, tipo de dano
  (quebrado/faltando peça = grave). Km só vira sugestão se for número claro (`km_numero`); texto livre vira "conferir".
- Chassi gravado lido pela IA: **não confiável** (27/11: errou 3 de 3 fotos reais, inclusive "incompleto" em foto nítida).
  Só confirma quando bate com o card; o resto vai para `incertezas`, sem mudar o campo.
- Testado no PowerCRM real (só leitura): 21 cards do feedback reanalisados no assistente local, verificados caso a caso e
  com prints da extensão (`robo/saida/prints-feedback-barbara-20261127/`). O RQC6C25 (nome) foi pulado: hoje tem tag PAMMELA.
- Fora do escopo até a Barbara responder: veículo em oficina, brindes/mensalidade, redução de cota.

### 2026-11-24 · card criado há mais de um mês dava "nenhum card encontrado"

- O `8DJZV8MbDd` (JOG4B51, tag BARBARA, em "Vendas concretizadas") foi pedido 8 vezes e sempre deu "nenhum card
  encontrado": sem data na URL, a busca do funil usa o padrão do CRM (cards criados no último mês) e o card era de 21/10.
- `buscar_card` (`robo/explorar.py`) agora abre o funil com `dateBegin=FILTRO_DESDE` até amanhã, sem filtro de tag ou
  vistoria; quem decide se o card é aberto continua sendo a tag da analista. Testado no PowerCRM real (só leitura) com
  `8DJZV8MbDd` e `lodMnL1KDV`. Precisa reiniciar o serviço.

### 2026-11-23 · disco cheio derrubava o navegador; página "Análises" no /admin

- Das 13:23 às 14:35 todo card dava "Page crashed"/"Target crashed" (403 erros no índice): o disco do servidor estava
  100% cheio e o Chromium caía por falta de espaço temporário ("ERR_INSUFFICIENT_RESOURCES"). Na mesma hora a leitura do
  filtro devolveu 11.693 cards (normal: ~130). A infra tinha aumentado o disco virtual para 300 GB, mas a partição
  continuava com 99 GB; depois do `growpart` + `resize2fs` o filtro voltou a 132 cards e o `X208bNxL2x` foi analisado.
  Ainda não se sabe o que ocupa os 92 GB (o robô usa menos de 2 GB).
- `/admin#analises`: página separada com o histórico de todas as análises (pedidas e automáticas; filtro por texto,
  situação e origem; totais e custo) e a tabela "Cards do filtro", que saiu da página principal. Rota nova
  `/api/admin/analises` (`analises_admin`), buscada só com a página aberta. Testado com servidor de teste e os dados
  reais do índice; precisa reiniciar o serviço para a rota nova valer.

### 2026-11-19 · card sem placa (zero km) é analisado

- O card `G2L8BYJ02w` (Saveiro 2027 sem placa) dava "nenhum card encontrado": a busca só reconhecia o card pela linha
  "PLACA - veículo". `JS_BUSCA` (`robo/explorar.py`) agora lê cada `section.pwrcrm-card` (código no `id`, veículo em
  `.vehicle-title`) e devolve `codigo`; `ler_card` clica pelo código. Sem placa, pasta do card e das fotos usam o código
  (`explorar.identificador`). Análise automática não exige mais placa. Card sem placa: CRLV/nota não é descartado por
  "outra placa" e a IA dos documentos é avisada de que placa vazia não é divergência. O lote continua pulando sem placa.
- FIPE: `fipe._norm` ignora espaços sobrando (a FIPE devolve "Saveiro Robust 1.6 Total Flex 16V " com espaço no fim, que
  dava "nome no card ≠ FIPE" DIVERGENTE).
- Testado no PowerCRM real (só leitura) com o `G2L8BYJ02w`: achado, aberto, 33 fotos, resultado montado.

### 2026-11-18 · FIPE igual ao card = confere

- `fipe_igual_confere(res)`, aplicado ao entregar o resultado (vale para os já gravados): Código FIPE igual ao do card,
  Valor FIPE batendo e dúvida da IA **só de versão** ("IA sem certeza") → "confere"; a dúvida fica na nota do item.
  IA × regras discordando do **modelo** (ex.: XTZ Lander × FZ25 Fazer) continua "conferir".
- Observações "que não chegavam": iam para o servidor antigo deste PC (127.0.0.1:8780, 7 observações no banco local),
  não para o Ubuntu. A extensão precisa apontar para o endereço do servidor.

### 2026-11-18 · endereço do comprovante sugerido (extensão 0.14.0)

- Endereço (CEP, logradouro, número, bairro): "...", "-", "0", "S/N" no card contam como vazio → vira **sugestão** com
  "preencher" (`ENFEITE` em `robo/assistente.py`). Card com endereço diferente do comprovante → "conferir" com o botão
  **usar o do documento** (campo `pode_trocar`; troca só na tela, o analista salva). Número: "00115" = "115".
- Testado refazendo 4 resultados gravados (casos "...", "S/N", "Rua Alpha6" × "RUA ALPHA", "00115").
- Diagnóstico da digitação: o Chrome do analista ainda rodava a 0.12 (a 0.13 não tinha sido recarregada). Depois de
  atualizar a pasta, é preciso clicar em ↻ em chrome://extensions.

### 2026-11-19 · só cards da BARBARA
- `config.ANALISTAS_LIBERADAS = {"BARBARA"}` fixo no código (o `.env` `analistas_liberadas` não é mais lido).
  `card_liberado` exige tag de analista e todas da lista: card **sem tag** ou com outra analista agora é pulado,
  no automático e no pedido manual ("card não está com a tag BARBARA").

### 2026-11-18 · cards da BARBARA também são analisados

- `config.ANALISTAS_LIBERADAS` (`.env`: `analistas_liberadas=BARBARA`, separado por vírgula; vazio = nenhuma; padrão
  BARBARA): card com tag **só** de analistas dessa lista é analisado pelo assistente (automático e pedido). Tag de
  qualquer outra analista (ou BARBARA + outra) continua pulada. Demo e lote não mudam.
- "pulado" não segura mais o card: quando uma analista é liberada, os cards dela entram na próxima leitura.
- Lista real nesse dia: 94 no filtro, 1 sem tag + 18 só BARBARA entram; 75 de outras analistas ficam de fora.

### 2026-11-18 · digitação no card real e FIPE "igual ao card" (extensão 0.13.0)

- Testado no PowerCRM real (Playwright, só leitura): o CRM usa jQuery 1.12.4 + Bootstrap 3.3.7, cujo enforceFocus é um
  listener de `focus` em captura no document; barrar no host não bastava (só entravam letras acentuadas). Agora o
  painel barra `focus`/`focusin` do próprio host já na captura da window. Depois: texto inteiro, foco na caixa, envio ok.
- "conferir" tem cor própria (laranja) e seção "Para conferir", separada de "Divergências" (vermelho). Antes as duas eram
  vermelhas na mesma seção e a FIPE com dúvida só de versão parecia divergente.
- Código FIPE igual ao do card: fonte "· igual ao card" e a nota explica que a dúvida é só a versão.

### 2026-11-18 · caixa "o que está errado" fixa no painel (extensão 0.12.0)

- O card do PowerCRM é modal Bootstrap com enforceFocus: o foco na observação era puxado de volta para o modal e não
  dava para digitar. O host do painel agora para focusin/focusout/teclas (menos Esc fora da caixa de texto).
- Redesenhar o painel não volta mais ao topo: guarda rolagem, foco/cursor e os `details` abertos.
- Caixa de retorno fixa no rodapé do painel (sem rolar): cada item marcado "está errado" entra na hora como etiqueta
  (IA sugeriu X; × tira); texto opcional; "Enviar (N itens)". Falhou → avisa o motivo e mantém o texto e as marcações.
- Campo "seu nome" removido: o nome vem da chave do analista no servidor.
- Testado numa página que imita o card (com enforceFocus): 0 roubos de foco, envio com o item vinculado, rolagem mantida.

### 2026-11-18 · filtro do sistema desde 01/01/2020

- `config.url_filtro_semana()` (usado pela análise automática, pelo lote e pela leitura do card) agora busca cards
  **criados desde 01/01/2020** até hoje, não mais só desde a segunda-feira da semana. Muda com `filtro_desde=` no `.env`
  (`2020-01-01` ou `01/01/2020`). Tags e vistoria continuam iguais. O lote ainda aceita `--inicio`.
- Contagem real nesse dia: 99 cards no filtro (74 Retornada, 25 Em aprovação), 3 com placa e sem tag de analista.

### 2026-11-18 · tabela de preço relida quando o PDF muda + README

- `robo/precos.py`: `tabelas_preco.json` guarda o nome, o tamanho e a data de cada PDF de preço; se algum mudar, os PDFs
  são lidos de novo sozinhos. Antes era preciso apagar o cache à mão. Testado: 1ª leitura 4 s, depois cache, PDF com
  data alterada → relido.
- Os PDFs "VALLE TABELA PREÇO" têm o conteúdo da ANCORE: o nome não muda a conta, só aparece como fonte no resultado.
- `README.md`: como testar no próprio PC (Windows) e como instalar no servidor.

### 2026-11-18 · análise automática dos cards do filtro

- Quando a fila dos analistas está vazia, o trabalhador do `robo/assistente.py` lê a lista do filtro das analistas
  (`lote.listar`, o mesmo filtro do lote; só lê o funil, não põe tag), analisa um card novo por vez (com placa e sem
  tag de nome de analista) e, ao acabar, lê a lista de novo; sem card novo, espera 2 min; sem conseguir ler a lista, 5 min.
- Pedido de analista passa sempre na frente (a fila dele é olhada antes de cada card automático).
- Card que deu erro é tentado no máximo 2 vezes; já analisado ou pulado não é refeito.
- **Card com tag de nome de analista não é analisado** (automático nem manual: fica "pulado"). Chegou a ser liberado no
  assistente (commit f1b2877) e voltou atrás no mesmo dia, a pedido.
- Selo em cima de cada card no funil (extensão 0.11.0): `section.pwrcrm-card` tem o código do card no `id`; a extensão
  pergunta `/api/situacoes?c=...` a cada 8 s e mostra "✓ Analisado 14:32 · conferir · 3 sugestões", "Robô analisando
  agora", "Na fila do robô" ou "deu erro". Card sem análise fica sem selo; servidor fora do ar → sem selo.
- Liga/desliga na tela /admin (guardado em `robo/saida/assistente/auto.json`; padrão ligado, `auto=0` no `.env` muda o padrão).
- Testado: ciclo com CRM simulado (ordem, prioridade, card novo na releitura, erro com 1 nova tentativa, desligado não
  roda) e leitura real da lista no PowerCRM sem tela (7 cards em 7 s, nenhum analisado).

### 2026-11-18 · página de administração e banco das observações

- `robo/admin.html` + rotas `/admin` e `/api/admin/*` em `robo/assistente.py`: senha no cabeçalho `X-Admin` (comparação em
  tempo constante; senha errada espera 1 s). Analistas (criar/mostrar/copiar/revogar chave), situação (rodando, fila,
  prontos hoje, custo de IA do dia, sessão do CRM, fotos de falha de login), observações (com filtro), erros e log.
- Observações dos analistas agora vão para o SQLite `robo/saida/assistente/assistente.db`; na primeira vez o que estava
  no `observacoes.csv` é trazido para o banco. O CSV continua sendo gravado.
- Rede virou o padrão (`--local` para atender só o próprio PC); `--rede` ainda é aceito.
- Testado com servidor de teste: senha errada/ausente → 403, sem `admin_senha` → 503, criar e revogar chave, observação
  gravada e lida do banco, caminho de foto inválido → 404. Página ainda não aberta num navegador do servidor real.

### 2026-11-18 · servidor Ubuntu sem tela

- **Login 100% sem janela** (`robo/sessao.py`): depois do e-mail e senha o PowerCRM mostra "selecione a empresa"
  (`/internal/changeCompany`); o robô agora clica na empresa do `.env` pela página. No servidor sem tela (`SEM_TELA`:
  Linux sem `DISPLAY`, ou `ROBO_SEM_TELA=1`) nunca tenta abrir janela: se não chegar ao CRM em 3 minutos, o card dá erro
  com o motivo e a foto da página. Testado no PowerCRM real: login + empresa em 10 s, reaproveitando a sessão em 3 s, e o
  caminho de falha (empresa inexistente) dando o erro certo.
- Trava de só leitura libera `/cdn-cgi/challenge-platform/` (verificação da Cloudflare, não é dado do CRM).
- `servidor/instalar.sh` + serviço systemd no lugar do `.bat`/`.ps1` do Windows (removidos).
- `robo/requirements.txt` com as versões fixadas; o instalador deixa só o `opencv-python-headless`.
- `robo/assistente.py`: uma f-string que só abria no Python 3.12 foi reescrita (todos os módulos abrem a partir do 3.10;
  as bibliotecas fixadas pedem 3.12).
- Não testado: a instalação completa num Ubuntu 24.04 (o WSL desta máquina é 22.04, sem sudo).

### 2026-11-18 · preparação para rodar no servidor

- **Login automático do CRM** (`robo/sessao.py`): com a sessão vencida, o robô entra sozinho, sem janela, com `login`/`password`
  do `.env`. Se em 2 minutos não chegar ao CRM (ex.: pediu para escolher a empresa), abre a janela com e-mail e senha já
  digitados para alguém terminar (até 15 min). Antes, a fila do assistente ficava parada 15 min esperando um login manual.
  Ligado no assistente e no lote; o demo continua com `--login-automatico` opcional.
- **Nova tentativa na OpenAI** (`robo/gpt.py`): erro passageiro (408, 409, 429, 5xx, rede fora, timeout) tenta de novo até
  4 vezes, com espera crescente (5, 10, 20 s ou o `Retry-After` da OpenAI). Vale para fotos, FIPE, tabela e documentos.
  Erro definitivo (chave inválida, pedido errado) falha na hora, como antes.
- **Lista de trabalhos com trava** (`robo/assistente.py`): `_trabalho`, a resposta "ainda analisando" de `/api/resultado` e a
  vigia de telas liam a lista sem a trava enquanto outra analista pedia um card. Às vezes isso dava erro e a extensão
  mostrava "resposta inválida".
- **Incertezas por card** (`robo/assistente.py`): a lista é limpa no início e no fim de cada card. Antes, as incertezas de um
  card que falhou no meio entravam no registro do próximo.
- **Memória do servidor com limite**: o cache de miniaturas recomeça ao passar de 600 imagens, e a lista de custos em memória
  é limpa a cada card (o custo já foi gravado no resultado e no `custos_ia.csv`).
- **Log em arquivo**: `robo/saida/logs/assistente-AAAAMMDD.log`.
- Pedido com `Content-Length` negativo recusado (antes travava a thread lendo o corpo).
- **Servidor**: `servidor/iniciar_assistente.bat` e `servidor/instalar_servidor.ps1` (Windows; trocados pelo Ubuntu na mudança acima).
- **Extensão 0.10.0**: o ícone da extensão abre uma janelinha de conexão (servidor + chave + situação da conexão). A mesma
  tela continua em "Opções da extensão".

Testado sem CRM real: nova tentativa com respostas falsas (429 → rede fora → sucesso; 400 falha na hora), os três caminhos
do login com navegador falso, 4 threads lendo enquanto outra escreve (0 erros), card com erro não deixa incerteza para trás,
servidor numa porta de teste (403 sem cabeçalho, 413 com tamanho negativo, log gravado).
**Ainda não testado na tela de login real do PowerCRM.**
