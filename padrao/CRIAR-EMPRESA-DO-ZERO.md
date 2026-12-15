# Criar uma empresa nova, do zero

Este documento responde duas perguntas: **o que eu preciso ter em mãos** e **quais comandos eu dou**.
Tudo que está aqui foi rodado de verdade; as saídas são copiadas da tela, não inventadas.

---

## 1. A resposta curta: são quatro comandos

```
1)  python -I scripts/nova_empresa.py padrao/empresas protegecar "PROTEGE CAR PROTEÇÃO VEICULAR"
2)  python -I scripts/formulario_empresa.py padrao/empresas protegecar FORMULARIO-PROTEGECAR.xlsx
        -> manda a planilha para o gestor da empresa nova preencher
3)  python -I scripts/importar_formulario.py FORMULARIO-PROTEGECAR.xlsx padrao/empresas protegecar
4)  python -I padrao/carregador.py padrao/empresas protegecar --prompt
```

O comando 3 já roda o 4 sozinho e diz na hora se a empresa pode subir. O comando 4 separado só serve
para ver o texto que vai no prompt da IA.

Entre o 2 e o 3 está a única parte que não é técnica: **alguém da empresa precisa responder os dados.**
É aí que o processo demora, e é por isso que a planilha existe: ela é a lista de perguntas.

---

## 2. O que você precisa ter em mãos

São dez blocos de informação. Oito travam a subida; dois não.

| # | Bloco | O que é, em uma frase | Quem costuma ter | Trava? |
|---|---|---|---|---|
| 1 | `regional` | quais cidades são DENTRO da área e quais estados são FORA | diretoria | **sim** |
| 2 | `tabelas_crm` | a lista de tabelas que existem no PowerCRM, código de 2 dígitos + nome exato | quem administra o CRM | **sim** |
| 3 | `escolha_tabela` | a ordem das perguntas que decide a tabela | você, junto com o gestor | **sim** |
| 4 | `aceitacao` | marca, modelo e faixa de ano que a empresa aceita, e em que tabela cai | gestor de aceitação | **sim** |
| 5 | `precos` | mensalidade ouro/prata/bronze por faixa, e entrada mínima | comercial | **sim** |
| 6 | `cotas` | cota de participação por faixa | comercial | **sim** |
| 7 | `vencimentos` | liberado a partir de tal dia vence em tal data; antecipação marcada | financeiro | **sim** |
| 8 | `ajustes` | os combinados que não estão em tabela nenhuma | gestores | **sim** |
| 9 | `excecoes` | o que fazer quando dois dados brigam entre si | gestores, por escrito | **sim** |
| 10 | `coberturas` | o que cada plano cobre | comercial | não |

Além dos dez blocos, **um dado é obrigatório e só se consegue olhando a tela**: o nome da empresa
exatamente como aparece em "selecione a empresa" no PowerCRM, letra por letra, com acento e espaço.
O robô clica nesse texto. Errou uma letra, ele entra na empresa errada ou não entra.

O resto da configuração (funil, tags de entrada, etapas de vistoria, lista de analistas) já vem
copiado do modelo e é igual em todas as empresas. Você não precisa levantar nada disso.

---

## 3. Os quatro comandos, com a saída real

### Comando 1 — criar a pasta

```
$ python -I scripts/nova_empresa.py padrao/empresas protegecar "PROTEGE CAR PROTEÇÃO VEICULAR"
criado padrao\empresas\protegecar
  config.yaml com nome "PROTEGE CAR PROTEÇÃO VEICULAR"
  10 CSV vazios para preencher: aceitacao, precos, cotas, tabelas_crm, regional, vencimentos,
  escolha_tabela, ajustes, excecoes, coberturas
```

Nasce tudo vazio de propósito. Nenhuma regra é chutada a partir de outra empresa.

### Comando 2 — gerar a planilha de perguntas

```
$ python -I scripts/formulario_empresa.py padrao/empresas protegecar FORMULARIO-PROTEGECAR.xlsx
gerado FORMULARIO-PROTEGECAR.xlsx
  10 abas + LEIA-ME, cabeçalhos lidos do _modelo e travas lidas do carregador
  exemplos copiados de padrao\empresas\exemplo
```

O que o gestor recebe:

- uma aba **LEIA-ME** com a ordem de preenchimento e quem costuma ter cada dado;
- uma aba por bloco, com as colunas certas já na linha 1;
- **um comentário em cada título de coluna** dizendo o que preencher e quais valores são aceitos —
  e esse texto é lido das travas do próprio programa, então nunca fica desatualizado;
- duas ou três **linhas de exemplo em amarelo** em cada aba, que o importador joga fora sozinho.

Ele preenche no Excel, como já está acostumado. Ninguém abre CSV, ninguém mexe em banco.

### Comando 3 — importar o que ele devolveu

Saída real de um formulário preenchido à mão, com dois enganos de propósito: o gestor esqueceu o
nome curto da empresa em duas linhas e escreveu o código da tabela como `1` em vez de `01`.

```
  aceitacao            2 linhas (+3 de exemplo descartadas)
  precos               2 linhas (+3 de exemplo descartadas)
  cotas                2 linhas (+3 de exemplo descartadas)
  tabelas_crm          2 linhas (+3 de exemplo descartadas)
  regional             4 linhas (+3 de exemplo descartadas)
  vencimentos          4 linhas (+3 de exemplo descartadas)
  escolha_tabela       2 linhas (+3 de exemplo descartadas)
  ajustes              1 linhas (+3 de exemplo descartadas)
  excecoes             1 linhas (+3 de exemplo descartadas)

  abas entregues em branco: coberturas

9 arquivo(s) gravado(s) em padrao\empresas\protegecar
======================================================================
EMPRESA protegecar · "PROTEGE CAR PROTEÇÃO VEICULAR" no CRM · carregada em 24 ms
...
ERRO: regras/tabelas_crm.csv linha 2 recusada (CHECK constraint failed:
      length(codigo) = 2 AND codigo GLOB '[0-9][0-9]'): DENTRO · 1 · LEVES
ERRO: tabelas_crm: a regional 'DENTRO' vale para 3 cidade(s) em regional.csv e não tem
      NENHUMA tabela do CRM cadastrada.

NAO PODE SUBIR: 2 erro(s), 1 aviso(s)
```

Três coisas aconteceram sozinhas:

1. as 27 linhas de exemplo foram descartadas (ele deixou as amarelas lá, e não deu em nada);
2. as duas linhas sem o nome curto da empresa foram carimbadas — `regional` ficou com as 4 linhas;
3. o código `1` foi **recusado**, com o número da linha e o conteúdo dela. E o erro seguinte mostra o
   estrago em cascata: sem aquela tabela, as 3 cidades DENTRO ficam sem tabela nenhuma para escolher.

Corrigido o `1` para `01` na planilha e reimportado:

```
PODE SUBIR: 0 erro(s), 1 aviso(s)
```

O aviso que sobrou é o bloco opcional de coberturas, em branco.

### Comando 4 — ver o que a IA vai receber

```
$ python -I padrao/carregador.py padrao/empresas protegecar --prompt
```

Sai o texto compacto com os sete blocos que a IA precisa ler. Preço e cota ficam fora de propósito:
o robô confere mensalidade e cota em código, número contra número.

---

## 4. Empresa parecida com uma que já roda

**Cada empresa tem os dados dela** (15/12/2026): nenhum bloco é lido da pasta de outra empresa. Mas quando
a empresa nova nasce parecida com uma que já roda — o caso da Valle com a ANCORE — dá para poupar a
digitação, com uma opção no comando 1:

```
python -I scripts/nova_empresa.py padrao/empresas valle2 "NOME NO CRM" --partir-de ancore
```

A partir daí o formulário sai **preenchido** com as linhas da ANCORE, em laranja, com o slug já trocado:

```
gerado FORMULARIO-VALLE.xlsx
  10 abas + LEIA-ME
  8 aba(s) pré-preenchidas com as linhas de ancore, para revisar: regional, tabelas_crm, ...
  1 aba(s) com o que valle já tem hoje: vencimentos
  nada fica ligado à outra empresa: o que voltar preenchido vira dado próprio de valle
```

O gestor confere linha por linha, corrige o que for diferente e apaga o que não existe na empresa dele.
O que a empresa já tem de seu (o calendário da Valle, por exemplo) vem na frente e não é sobrescrito.

Depois, para ver o que ficou diferente — e o que ficou igual demais:

```
python -I scripts/comparar_empresas.py padrao/empresas ancore valle
```

O carregador também avisa, no relatório, quando um bloco ficou **igual linha por linha** ao da outra
empresa: ou alguém confirma que é mesmo igual, ou é cópia que ninguém revisou.

---

## 5. A empresa `exemplo`, para olhar quando a dúvida for "mas preenchido como?"

Existe em `empresas/exemplo/` uma empresa fictícia completa, pequena e que **passa limpa**:

```
EMPRESA exemplo · "EXEMPLO PROTEÇÃO VEICULAR" no CRM · carregada em 26 ms
  [ok] aceitacao 10 · precos 16 · cotas 10 · tabelas_crm 8 · regional 6
  [ok] vencimentos 25 · escolha_tabela 8 · ajustes 4 · excecoes 3 · coberturas 12
Total de linhas de regra: 102
PODE SUBIR: 0 erro(s), 0 aviso(s)
```

Ou seja: **102 linhas bem preenchidas já fazem uma empresa inteira subir.** O volume da ANCORE
(1.930 linhas) é tamanho de catálogo, não exigência do padrão. Uma empresa que aceita 30 modelos e
atende 10 cidades cabe em umas 120 linhas.

Os dados dela são inventados e estão marcados com `EXEMPLO FICTICIO` na coluna de origem. Ela também
é a fonte das linhas amarelas do formulário: muda o exemplo, muda a planilha.

---

## 6. Resumo de uma tela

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

Nenhum desses passos mexe no CRM e nenhum depende da IA.

---

## 7. O que ainda não está pronto, para ficar claro

- **O robô já lê esses arquivos, mas só na cópia local.** `robo/regras_empresa.py` entrega as regras da
  empresa do `.env` a partir dos CSV, e `decidir_tabela.montar_regras()` usa esse texto; qualquer problema
  faz voltar sozinho para a planilha antiga (`regras_fonte=auto|padrao|planilha` no `.env`). Nada disso
  subiu para produção nem para o repositório: está esperando sua aprovação.
- **Não existe tela.** Tudo por linha de comando, no servidor ou na sua máquina. Uma tela web para o
  gestor preencher sem Excel é possível, mas as travas já estão dentro do banco — então essa tela usaria
  as mesmas conferências sem reescrever nada.
- **`coberturas` não está preenchido para nenhuma empresa real.** O que cada plano cobre não está
  escrito em lugar nenhum do projeto.
