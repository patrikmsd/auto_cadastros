# Assistente de conferência de cadastro · PowerCRM

Confere os cards de cadastro no PowerCRM: lê o card, baixa as fotos e os documentos, faz OCR local, usa IA para fotos,
FIPE, tabela e documentos, e mostra o resultado **dentro do card**, por uma extensão do Chrome. **No CRM o robô só
lê.** Quem preenche e salva é o analista.

Detalhes técnicos e histórico de mudanças: [CLAUDE.md](CLAUDE.md).

---

## 1. Testar no próprio PC (Windows)

Precisa do **Python 3.12 ou mais novo** e do **Google Chrome**.

### Instalar (uma vez)

No PowerShell, na pasta do projeto:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\pip install -r robo\requirements.txt
.venv\Scripts\python -m playwright install chromium
```

### Arquivo `.env`

O `.env` fica na raiz do projeto e **não vai para o Git**, porque tem senhas. Peça uma cópia a quem já usa o robô ou
crie um com estas linhas:

```
powercrm=https://app.powercrm.com.br/
login=usuario-do-robo-no-powercrm
password=senha-do-robo
empresa=ANCORE PROTEÇÃO VEICULAR
api_gpt=chave-da-openai
admin_senha=senha-da-tela-de-administracao
limpeza_dias=90
```

`limpeza_dias` apaga sozinho, uma vez por dia, as fotos e os documentos dos cards com mais desses dias.
Sem a linha, nada é apagado. Para ver antes o que sairia: `python -m robo.limpeza --dias 90`.

### Rodar

```powershell
$env:PYTHONIOENCODING="utf-8"
.venv\Scripts\python -m robo.assistente
```

- Abre a página do assistente em http://127.0.0.1:8780.
- A tela de administração fica em http://127.0.0.1:8780/admin e usa a senha `admin_senha` do `.env`. Por ela se
  criam as chaves dos analistas e se acompanham a fila, a análise automática, o terminal e as observações dos analistas.
- O robô entra sozinho no PowerCRM com o `login` e o `password` do `.env` e escolhe a empresa.
- Com a fila vazia, ele **analisa sozinho** os cards do filtro que têm **só a tag de uma analista liberada**
  (a lista está em `analistas: liberadas:`, no `config.yaml` da empresa; sem `--empresa`, vale `ANALISTAS_LIBERADAS` em
  `robo/config.py`). Card sem tag ou de outra analista é pulado. O filtro pega os cards criados desde 01/01/2020 (dá para
  mudar com `filtro_desde=` no `.env`), com as tags PENDENCIAS LEVES ou CADASTRO COMPLETO e vistoria Em aprovação ou
  Retornada. A análise automática pode ser desligada na tela /admin.
- `--local` atende só este PC, sem receber conexões da rede. `Ctrl+C` encerra.

### Extensão do Chrome

1. Abra `chrome://extensions` e ligue o **Modo do desenvolvedor**, no canto de cima.
2. Clique em **Carregar sem compactação** e escolha a pasta `extensao/`.
3. Clique no ícone da extensão. Em **Servidor**, coloque `http://127.0.0.1:8780`; a chave pode ficar vazia no próprio
   PC. Clique em **Conectar**. A bolinha verde indica que está funcionando.
4. Abra o funil no PowerCRM. Os cards já analisados mostram um selo ("✓ Analisado 14:32 · …"). Ao abrir um card, o
   painel do assistente aparece ao lado.

Depois de atualizar o código (`git pull`), recarregue a extensão em `chrome://extensions` (botão ↻).

---

## 2. Servidor da empresa (Ubuntu sem tela)

```bash
git clone https://github.com/patrikmsd/auto_cadastros.git assistente
cd assistente
# copie o .env do PC de desenvolvimento para esta pasta (ele não vem no git)
bash servidor/instalar.sh
```

O instalador:
- instala as dependências e o Chromium;
- cria o serviço `assistente-powercrm`, que liga junto com a máquina e volta sozinho se cair;
- libera a porta 8780 só para a rede interna;
- no fim, mostra os endereços para a extensão e para a tela /admin.

Em cada PC de analista:
1. Carregue a extensão, como no passo 1.
2. Coloque o endereço do servidor, por exemplo `http://192.168.0.50:8780`.
3. Cole a chave criada para esse analista na tela /admin.

| Para | Comando no servidor |
|---|---|
| Atualizar | `git pull && bash servidor/instalar.sh` |
| Ver se está rodando | `sudo systemctl status assistente-powercrm` |
| Reiniciar | `sudo systemctl restart assistente-powercrm` |
| Acompanhar o log | `journalctl -u assistente-powercrm -f`, ou o terminal da tela /admin |

A porta 8780 é HTTP sem criptografia: **use só na rede interna, nunca aberta para a internet.**

---

## 3. Como as pastas estão organizadas

| Pasta | O que tem dentro |
|---|---|
| `robo/` | o robô. `assistente.py` é a produção; `ocr.py` é o OCR local (RapidOCR, de graça); `explorar.py` lê o card; `gpt.py` fala com a IA; `regras.py` e `decidir_tabela.py` aplicam as regras; `arbitro.py` decide se uma leitura tem prova; `formatar.py` põe nome e combustível no formato do sistema; `evals.py` mede o acerto |
| `padrao/` | **as regras de cada empresa em CSV** e o validador. Comece por [`padrao/MANUAL.md`](padrao/MANUAL.md) |
| `extensao/` | a extensão do Chrome que mostra o resultado dentro do card |
| `servidor/` | o instalador do serviço no Ubuntu |
| `testes/amostras/` | vistorias reais usadas nos testes (fora do Git) |
| `docs/` | o diagnóstico do feedback das analistas e os documentos de origem das regras (`docs/fontes/`) |

## 4. Regras de cadastro: duas fontes

Desde 15/12/2026 as regras de cada empresa vivem em **`padrao/empresas/<empresa>/regras/*.csv`** — 10 arquivos
(aceitação, preços, cotas, tabelas do CRM, regional, escolha de tabela, exceções, ajustes, vencimentos, coberturas)
mais um `config.yaml` com o nome exato que o robô clica na tela "selecione a empresa".

Quem escolhe a fonte é o `regras_fonte=` do `.env`:

| Valor | O que faz |
|---|---|
| `auto` (padrão) | usa os CSV e, em qualquer problema, **volta sozinho** para a planilha antiga, com aviso no log |
| `padrao` | obriga os CSV: o card dá erro em vez de conferir com regra pela metade |
| `planilha` | comportamento de antes dos CSV |

Criar uma empresa nova são quatro comandos e uma planilha em Excel que o gestor dela preenche.
Tudo explicado em **[`padrao/MANUAL.md`](padrao/MANUAL.md)**, inclusive o que precisa ser levantado e com quem.

### Arquivos que o código procura **na raiz, pelo nome**

Não podem ser movidos nem renomeados.

| Arquivo | Para quê | Quando mudar |
|---|---|---|
| `BASE REGRAS ROBO CADASTRO.xlsx` | A fonte antiga das regras, e o paraquedas do `regras_fonte=auto` | Troque o arquivo, com o mesmo nome. Ele é lido a cada card |
| `VENCIMENTOS DAS ASSOCIAÇÕES*.xlsx` | Dia de vencimento liberado, pela aba da **cooperativa do card** (o bloco `vencimentos` do padrão ainda só alimenta o prompt) | Troque o arquivo, mantendo o começo do nome. Ele é lido a cada card |
| `VALLE TABELA PREÇO DENTRO/FORA *.pdf` | Mensalidade por faixa de valor. O nome é "VALLE", mas o conteúdo é o da ANCORE | Troque o PDF, mantendo o começo do nome. O robô percebe e lê de novo sozinho |

A tabela de aceitação não é lida do PDF: a IA recebe o texto de `robo/regras/tabela_aceitacao_22-05-2026.txt`. Quando sair
uma nova, refaça o `.txt` a partir do PDF (o atual está em `docs/fontes/`) e atualize o nome em `ACEITACAO`
(`robo/decidir_tabela.py`).

---

## 5. O robô está acertando? (evals)

Duas vezes por dia, às **12:30 e às 19:00**, o servidor confere sozinho se o robô acertou. Não usa IA, então não custa nada,
e no CRM só lê. Cada rodada faz duas coisas:

1. **Casos fixos:** repete as reclamações das analistas, com dados inventados. Avisa se um erro antigo voltou.
2. **Cards terminados:** abre até 30 cards que já saíram do filtro das analistas e compara o que o robô disse com o que
   ficou salvo.

O resultado fica em **/admin**, na aba **Evals**: acerto por campo, lista dos erros e histórico. Um ponto vermelho na aba
avisa que há algo para olhar.

| Resultado | O que quer dizer |
|---|---|
| certo | ficou salvo o que o robô disse |
| inventou | o robô deu um valor e ficou salvo outro |
| acusou à toa | o robô apontou erro e a analista manteve o card |
| deixou passar | o robô disse "certo" e a analista mudou |
| difere do documento | o robô leu o valor no documento, com prova, e ficou salvo outro. **Olhe o documento:** o card pode estar errado |
| aceito sem prova | ficou salvo o que o robô disse, mas nada confirmava |
| não achou | o robô não achou o valor e a analista preencheu |

Só os quatro primeiros entram na conta do acerto.

| Para | Como |
|---|---|
| Rodar agora | botão "conferir agora" na aba Evals, ou `python -m robo.evals` |
| Ver só alguns cards | `python -m robo.evals --cards CODIGO1,CODIGO2` |
| Só os casos fixos, sem abrir o CRM | `python -m robo.evals --so-fixos` |
| Mudar o horário | `evals_horarios: "12:30, 19:00"` em `servidor:`, no `config.yaml` da empresa, ou `evals_horarios=` no `.env` |
| Desligar | o mesmo lugar, com `"não"` |

Com `--local` o horário não vale: só roda no botão ou no comando.

---

## 6. Testes

Rode antes de enviar uma mudança. Nenhum usa IA nem abre o CRM.

```powershell
$env:PYTHONIOENCODING="utf-8"
.venv\Scripts\python -m robo.testar_arbitro     # quando preencher, quando acusar e quando pedir para olhar
.venv\Scripts\python -m robo.testar_feedback    # as reclamações das analistas
.venv\Scripts\python -m robo.testar_evals       # a conta do acerto
.venv\Scripts\python -m robo.testar_giro        # foto deitada, de cabeça para baixo e print de iPhone
.venv\Scripts\python -m robo.testar_limpeza     # o que a limpeza apaga
.venv\Scripts\python padrao\scripts\teste_fonte_regras.py
.venv\Scripts\python padrao\scripts\teste_carregador.py padrao\empresas ancore
```
