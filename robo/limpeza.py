"""Limpeza das fotos e documentos antigos (dado pessoal e disco).

A cada card o robô baixa as fotos da vistoria e os documentos do associado (CNH, CRLV, comprovante, selfie com
documento) para testes/amostras/<placa ou código>, e guarda prints das telas do CRM em robo/saida. Até aqui nada
disso era apagado.

Este módulo apaga os arquivos de IMAGEM e PDF com mais de N dias (pela data do arquivo):
- em robo/saida, de todas as empresas (análises do assistente, demo, lote, fotos de falha de login);
- em testes/amostras (fotos baixadas do CRM).

Ficam os textos: resultado.json, índice, banco de revisões e observações, custos, incertezas. A lista de análises,
a acurácia e o histórico continuam funcionando. A foto apagada some do painel e da mesa de revisão (a /api/imagem
responde 404); analisar o card de novo baixa as fotos outra vez.

Nunca apaga:
- nada numa pasta que tenha um arquivo `.manter` (nela ou em uma pasta acima, dentro das duas raízes);
- as amostras de teste: pasta de testes/amostras com gabarito.json, e a PKD6E70 (usada por testes e comparadores).

Uso:
  python -m robo.limpeza --dias 90            # só mostra o que sairia; não apaga nada
  python -m robo.limpeza --dias 90 --apagar   # apaga
No servidor, `limpeza_dias=90` no .env liga a limpeza no assistente: roda ao ligar o servidor e depois uma vez
por dia. Sem essa linha, nada é apagado sozinho.
"""
import argparse
import os
import threading
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

from . import config

EXTENSOES = {".jpg", ".jpeg", ".png", ".webp", ".pdf"}
AMOSTRAS_DE_TESTE = {"PKD6E70"}
MARCA_MANTER = ".manter"
MINIMO_DIAS = 7  # trava contra "--dias 0" por engano: apagaria as fotos dos cards que estão sendo revisados


def raizes():
    return [config.RAIZ / "robo" / "saida", config.PASTA_AMOSTRAS]


def _amostra_de_teste(pasta_card):
    return pasta_card.name in AMOSTRAS_DE_TESTE or (pasta_card / "gabarito.json").exists()


def candidatos(dias, agora=None):
    """(arquivo, tamanho) de cada imagem/PDF com mais de `dias` dias, fora das pastas protegidas."""
    limite = (agora or time.time()) - dias * 86400
    for raiz in raizes():
        if not raiz.is_dir():
            continue
        protegidas = []
        for pasta, subpastas, arquivos in os.walk(raiz):  # não segue atalhos (symlinks) para fora
            pasta = Path(pasta)
            if (pasta / MARCA_MANTER).exists() or (raiz == config.PASTA_AMOSTRAS and pasta.parent == raiz
                                                    and _amostra_de_teste(pasta)):
                protegidas.append(pasta)
                subpastas.clear()  # nada abaixo dela é olhado
                continue
            for nome in arquivos:
                arq = pasta / nome
                if arq.suffix.lower() not in EXTENSOES or arq.is_symlink():
                    continue
                try:
                    st = arq.stat()
                except OSError:
                    continue
                if st.st_mtime < limite:
                    yield arq, st.st_size


def _grupo(arq):
    """Onde o arquivo está, para o resumo: "testes/amostras/ABC1D23", "robo/saida/assistente"..."""
    rel = arq.relative_to(config.RAIZ).parts
    return "/".join(rel[:5] if rel[2:3] == ("empresas",) else rel[:3])


def limpar(dias, apagar=False):
    """Apaga (ou, sem apagar=True, só conta) as imagens e PDFs antigos. Devolve o resumo."""
    if dias < MINIMO_DIAS:
        raise ValueError(f"mínimo de {MINIMO_DIAS} dias (pedido: {dias})")
    resumo = {"dias": dias, "apagou": apagar, "arquivos": 0, "bytes": 0, "falhas": 0, "grupos": Counter()}
    for arq, tamanho in candidatos(dias):
        if apagar:
            try:
                arq.unlink(missing_ok=True)  # outro servidor (outra empresa) pode ter apagado antes
            except OSError:
                resumo["falhas"] += 1
                continue
        resumo["arquivos"] += 1
        resumo["bytes"] += tamanho
        resumo["grupos"][_grupo(arq)] += tamanho
    return resumo


def _mb(n):
    return f"{n / 1_048_576:,.1f} MB".replace(",", "X").replace(".", ",").replace("X", ".")


def dias_do_env():
    """`limpeza_dias=` do .env, ou None (desligada). Valor inválido também desliga, com aviso."""
    valor = (config.ENV.get("limpeza_dias") or "").strip()
    if not valor:
        return None
    try:
        dias = int(valor)
        if dias < MINIMO_DIAS:
            raise ValueError
        return dias
    except ValueError:
        print(f"   limpeza_dias={valor} no .env não vale (número inteiro, mínimo {MINIMO_DIAS}): limpeza desligada")
        return None


def ligar_automatico():
    """Chamado pelo assistente ao ligar: com limpeza_dias= no .env, limpa agora e depois a cada 24 h."""
    dias = dias_do_env()
    if not dias:
        return None

    def ciclo():
        while True:
            try:
                r = limpar(dias, apagar=True)
                print(f"{datetime.now():%H:%M:%S} · limpeza: {r['arquivos']} foto(s)/documento(s) com mais de {dias} dias "
                      f"apagado(s), {_mb(r['bytes'])}" + (f", {r['falhas']} não deu para apagar" if r["falhas"] else ""))
            except Exception as e:  # limpeza nunca derruba o servidor
                print(f"{datetime.now():%H:%M:%S} · limpeza falhou: {str(e)[:200]}")
            time.sleep(24 * 3600)

    threading.Thread(target=ciclo, daemon=True, name="limpeza").start()
    return dias


def main():
    ap = argparse.ArgumentParser(description="Apaga fotos e documentos (imagem/PDF) com mais de N dias.")
    ap.add_argument("--dias", type=int, default=dias_do_env() or 90, help="idade mínima do arquivo (padrão: "
                    "limpeza_dias do .env, ou 90)")
    ap.add_argument("--apagar", action="store_true", help="apaga de verdade (sem isso só mostra o que sairia)")
    args = ap.parse_args()
    if args.dias < MINIMO_DIAS:
        ap.error(f"--dias precisa ser pelo menos {MINIMO_DIAS}")
    r = limpar(args.dias, apagar=args.apagar)
    acao = "Apagados" if args.apagar else "Sairiam (nada foi apagado; use --apagar)"
    print(f"{acao}: {r['arquivos']} arquivo(s) com mais de {args.dias} dias, {_mb(r['bytes'])}")
    for grupo, tamanho in r["grupos"].most_common(15):
        print(f"   {_mb(tamanho):>10}  {grupo}")
    if len(r["grupos"]) > 15:
        print(f"   ... e mais {len(r['grupos']) - 15} pasta(s)")
    if r["falhas"]:
        print(f"Não deu para apagar {r['falhas']} arquivo(s) (em uso ou sem permissão).")


if __name__ == "__main__":
    main()
