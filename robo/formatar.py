"""Formato final do que vai para o CRM. Script fixo, SEM IA: a mesma entrada dá sempre a mesma saída.

Regras das analistas (28/12/2026):
- nome do associado: SEMPRE em CAIXA ALTA e sem acento nenhum, mesmo que o documento ou o card traga de outro jeito
  ("José da Silva" → "JOSE DA SILVA"). Vale só para o nome: endereço e bairro ficam como estão.
- combustível: álcool + gasolina é SEMPRE "Flex" (o sistema só exporta com "Flex"). Gasolina pura, etanol, diesel,
  elétrico e gasolina/elétrico não mudam.
- número da casa: só o número, como elas salvam ("21 AP 201" → 21). Casa sem número fica "0" ou "00" no card.

Usado no resultado do card (`arbitro.validar`), no preenchimento do demo, em `regras.verificar` e na gravação da mesa de
revisão. Quem compara valor desses campos com o card compara LETRA POR LETRA: "José" e "JOSE" são diferentes aqui.
"""

import re

from .regras import sem_acento

ASPAS = str.maketrans({"’": "'", "‘": "'", "´": "'", "`": "'"})  # D’Ávila, D´Ávila → D'AVILA


def nome(texto):
    """"José  da Silva " → "JOSE DA SILVA"."""
    return " ".join(sem_acento(str(texto or "").translate(ASPAS)).split())


def combustivel(texto):
    """"Alcool/Gasolina", "GASOLINA/ÁLCOOL", "Etanol/Gasolina" → "Flex". O resto volta exatamente como veio."""
    return "Flex" if opcao_combustivel(texto) == "Flex" else texto


def opcao_combustivel(texto):
    """O combustível escrito num texto (CRLV ou card), na opção da lista do CRM: "ALCOOL/GASOLINA" → "Flex".
    "" quando o texto não tem combustível. "ELETRIC" inteiro: o CRLV digital traz "documento eletrônico"."""
    t = sem_acento(str(texto or "")).replace(" ", "")
    gasolina, alcool, eletrico = "GASO" in t, "ALCO" in t or "ETANOL" in t, "ELETRIC" in t or "HIBRID" in t
    return ("Gasolina/Elétrico" if gasolina and eletrico else "Flex" if gasolina and alcool else "Diesel" if "DIESEL" in t else
            "Elétrico" if eletrico else "Flex" if "FLEX" in t else "Gasolina" if gasolina else "Etanol" if alcool else "")


def numero_da_casa(texto):
    """Só o número, sem o que vem junto no comprovante: "656 AP 1" → "656", "6 Nr. C-2 Casa-2" → "6", "Nº 00115" → "115".
    "" quando ele não começa pelo número da casa: "S/N, CASA - 01", "QD 10 LT 22", "C22"."""
    m = re.match(r"\W*(?:N(?:O|R|RO|UM|UMERO)?\W*)?(\d+(?:[.,]\d+)?)", sem_acento(str(texto or "")))
    return re.sub(r"\D", "", re.sub(r"[.,]0{1,2}$", "", m[1])).lstrip("0") if m else ""


def sem_numero(texto):
    """A casa não tem número: "S/N", "S/N, CASA - 01", "00", "...". Texto vazio não diz nada: False."""
    return bool(texto) and bool(re.match(r"\W*(?:S(?:EM)?\W*N(?:O|RO|UMERO)?\b|[\W0]*$)", sem_acento(str(texto))))


CAMPOS = {"clntFullName": nome, "vhclFuel": combustivel}  # campo da tela → quem formata


def do_campo(campo, valor):
    """O valor no formato certo para esse campo da tela (campo sem regra de formato: devolve como veio)."""
    return CAMPOS[campo](valor) if campo in CAMPOS and valor else valor


def fora_do_formato(campo, valor):
    """O valor no formato certo, quando o que está no card é diferente letra por letra; senão ""."""
    certo = do_campo(campo, valor)
    return certo if valor and certo and certo != valor else ""
