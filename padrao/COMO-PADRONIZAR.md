# Como criar uma empresa nova, e como padronizar as que já rodam

Atualizado em 14/12/2026. Tudo aqui foi rodado de verdade contra os dados da ANCORE em produção; os
números deste documento são a saída real dos comandos, não estimativa.

> **Se a pergunta for "como eu crio uma empresa nova, na prática?", leia antes
> [CRIAR-EMPRESA-DO-ZERO.md](CRIAR-EMPRESA-DO-ZERO.md).** Ele traz os quatro comandos na ordem, a
> lista do que é preciso ter em mãos e quem costuma ter cada dado, e o formulário em Excel que o
> gestor da empresa nova preenche (`formulario_empresa.py` + `importar_formulario.py`), para ninguém
> precisar abrir CSV.

## A ideia em uma linha

Cada empresa é **uma pasta com um `config.yaml` e 10 planilhas CSV**. Um único programa (`carregador.py`)
lê essa pasta, recusa dado errado e monta o texto que vai no prompt da IA. Se o carregador diz
"NAO PODE SUBIR", a empresa não entra no ar — de propósito.

```
padrao/
  carregador.py                 <- o único programa que lê regra. Trava o que estiver errado.
  empresas/
    _modelo/                    <- cópia em branco: o molde de toda empresa nova
    ancore/
      config.yaml               <- nome exato no CRM, funil, tags, analistas
      manifesto.json            <- gerado: quantas linhas tem cada bloco e o que falta
      regras/                   <- 10 CSV: aceitacao, precos, cotas, tabelas_crm, regional,
                                   vencimentos, escolha_tabela, ajustes, excecoes, coberturas
    valle/
      config.yaml               <- aponta para a ANCORE nos blocos que são iguais
      regras/vencimentos.csv    <- só o que é mesmo da Valle
```

## Os três comandos

### 1. Criar a empresa nova

```
python -I scripts/nova_empresa.py padrao/empresas <slug> "<NOME EXATO NA TELA DO CRM>"
```

Cria a pasta com o `config.yaml` preenchido e os 10 CSV **só com o cabeçalho**, sem linha de exemplo.
Nada é inventado: tudo nasce vazio e o carregador recusa a empresa até alguém preencher.

Quando a empresa nova é parecida com uma que já roda (o caso da Valle com a ANCORE):

```
python -I scripts/nova_empresa.py padrao/empresas <slug> "<NOME>" --partir-de ancore
```

Isso **não empresta dado nenhum**: cada empresa tem os dados dela (15/12/2026, decisão do Patrik). Escreve
uma linha no `config.yaml` dizendo de qual empresa o **formulário** sai pré-preenchido, para o gestor
corrigir o que difere em vez de digitar 1.623 linhas do zero. O que ele devolver vira CSV desta empresa, e
mexer na ANCORE depois não muda nada aqui.

Como a correção não se propaga sozinha, tabela que mudar para mais de uma empresa tem de ser mudada em cada
pasta. Para ver onde as duas estão diferentes (ou iguais demais):

```
python -I scripts/comparar_empresas.py padrao/empresas ancore valle
```

### 2. Conferir se a empresa pode subir

```
python -I padrao/carregador.py padrao/empresas <slug>
```

Mostra bloco a bloco quantas linhas entraram, o que falta e o custo em tokens do prompt. Sai com código
1 quando a empresa não pode subir — serve direto em script de deploy.

### 3. Trazer o que já existe em planilha para o padrão

```
python -I scripts/extrair_blocos.py "BASE REGRAS ROBO CADASTRO.xlsx" padrao/empresas/<slug>/regras <slug>
python -I scripts/vencimentos_csv.py <slug> <ABA> "VENCIMENTOS DAS ASSOCIAÇÕES.xlsx" padrao/empresas/<slug>/regras/vencimentos.csv
```

O primeiro converte as abas `TABELAS_CRM`, `REGIONAL`, `ESCOLHA_TABELA`, `EXCECOES` e `AJUSTES`. O
segundo converte uma aba do calendário de vencimentos. Os dois param de propósito se a aba não existir
ou vier vazia: arquivo pela metade é pior que arquivo nenhum.

## O que as travas pegam

As travas estão no próprio banco (`CHECK`, `UNIQUE`), então valem para qualquer caminho de escrita, não
só para quem lembrar de validar. `teste_carregador.py` planta um erro de cada tipo e confere se foi
barrado: **17 de 17 barrados, e a empresa intacta passa com 0 linhas recusadas.**

| Erro plantado | Resultado |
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

Além das travas de linha, o carregador faz quatro conferências que só aparecem olhando a empresa
inteira, e que são as que pegam furo caro:

1. **Calendário de vencimento vencido** — se a última data liberada já passou, não sobe.
2. **Regional sem nenhuma tabela do CRM** — cidade cujo card não teria tabela para escolher.
3. **Nenhuma cidade marcada como DENTRO** — toda cotação cairia como FORA.
4. **Tabela do CRM sem cota e sem explicação** — campo em branco que a IA recebe em branco hoje.

## O que isso encontrou na ANCORE, que já está rodando

Rodando o carregador contra os dados de produção de hoje: **1.930 linhas de regra em 9 blocos, 0 linhas
recusadas, mas 2 motivos de não subir.**

| O que o carregador apontou | Gravidade |
|---|---|
| **O calendário de vencimento da ANCORE terminou em 22/10/2026.** Faz 53 dias. Todo cadastro novo está caindo na dedução automática do robô, sem conferência contra a tabela. | bloqueia |
| **A regional `SP2 FORA` vale para 7 cidades e não tem nenhuma tabela do CRM cadastrada.** A planilha só tem um lembrete "a confirmar – lista não vista" no lugar das tabelas. | bloqueia |
| 6 linhas de `CAMINHÕES FLAT` (códigos 24 e 25) sem cota nenhuma, em 3 regionais. Ou a cota vem da tabela de preço e isso precisa estar escrito, ou ninguém preencheu. | aviso |
| 24 linhas de tabela do CRM marcadas como "lista PARCIAL – completar". | aviso |
| 4 ajustes ainda com status "a confirmar", e o robô aplica assim mesmo. | aviso |
| Nenhum arquivo de coberturas dos planos existe (Ouro/Prata/Bronze). | aviso |

O calendário vencido é o mesmo problema que a Valle tem, e é o mais urgente: é o único da lista que
erra **hoje**, em card real.

## Quanto custa o prompt depois de padronizar

| | caracteres | ~tokens por card |
|---|---:|---:|
| Hoje em produção (5 abas + txt de aceitação) | 50.381 | 12.600 |
| **Padronizado, com os 9 blocos completos** | **59.422** | **14.855** |
| Se mandasse também preço e cota | 144.533 | 36.133 |

Preço e cota ficam **fora** do prompt de propósito: são 1.108 linhas, custariam 21 mil tokens por card, e
a IA não precisa delas para escolher a tabela — o robô confere mensalidade e cota em código, comparando
número com número. Trocar a planilha pelo padrão custa **+18% de prompt** e entrega dado completo e
conferido, em vez de 3 blocos soltos.

## Em que pé estão as duas empresas

| Bloco | ANCORE | VALLE |
|---|---|---|
| aceitacao | 515 linhas | 515 (da ANCORE) |
| precos | 356 linhas | 356 (da ANCORE) |
| cotas | 752 linhas | 752 (da ANCORE) |
| tabelas_crm | 85 linhas | falta |
| regional | 152 linhas | falta |
| vencimentos | 20 linhas (vencido) | 24 linhas |
| escolha_tabela | 26 linhas | falta |
| ajustes | 18 linhas | falta |
| excecoes | 6 linhas | falta |
| coberturas | falta | falta |

A Valle saiu de 1 bloco para 4 com **uma linha de configuração**, sem copiar nenhum arquivo. Os 5 que
faltam são exatamente as perguntas que ainda estão abertas com você: se as tabelas do CRM, a lista de
cidades e os ajustes da Valle são iguais aos da ANCORE.

## O que ainda não está feito

- **Nada disso está ligado no robô.** O `carregador.py` roda por fora; `decidir_tabela.montar_regras()`
  continua lendo a planilha direto. Trocar um pelo outro é mexer em código de produção e precisa da sua
  aprovação, conforme a regra do projeto.
- **`coberturas.csv` não existe para nenhuma empresa.** O que cada plano cobre não está escrito em lugar
  nenhum do projeto, só na cabeça das analistas.
- **A lista de cidades da Valle não foi conferida.** Herdar `regional` da ANCORE seria chute.
