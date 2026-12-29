"""Teste dos anexos em PDF: um com senha e um estragado não podem derrubar o card, e o PDF bom que vem depois é lido.
Arquivos inventados, numa pasta temporária, sem IA e sem CRM.

Uso:  python -m robo.testar_anexos
"""
import io
import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import unquote

import pypdf

from .explorar import baixar_anexos_cotacao


def pdf(senha=None):
    w, saida = pypdf.PdfWriter(), io.BytesIO()
    w.add_blank_page(200, 200)
    if senha:
        w.encrypt(senha, algorithm="RC4-128")
    w.write(saida)
    return saida.getvalue()


def main():
    arquivos = {"com senha.pdf": pdf("segredo"), "estragado.pdf": b"%PDF-1.4 quebrado", "bom.pdf": pdf()}

    def get(url):
        corpo = arquivos.get(unquote(url.split("&f=")[1]), b"")
        return SimpleNamespace(ok=bool(corpo), body=lambda: corpo, headers={"content-type": "application/pdf"})

    ctx = SimpleNamespace(request=SimpleNamespace(get=get))
    falhas = 0
    for aba, lista in (("Cotações", "fetchQuotationAttachment"), ("Contato", "fetchAssociatedAttachment")):
        rede = [{"url": f"https://x/{lista}?companyId=1&negotiationCode=N&quotationId=Q", "json": [{"text": n} for n in arquivos]}]
        with tempfile.TemporaryDirectory() as tmp:
            nao_lidos = []
            indice = baixar_anexos_cotacao(ctx, rede, Path(tmp), 5, aba=aba, nao_lidos=nao_lidos)
            certo = ([f["rotulo"] for f in indice] == [f"Anexo ({aba}): bom.pdf"] and indice[0]["arquivo"].startswith("06_")
                     and (Path(tmp) / indice[0]["arquivo"]).exists()
                     and [(x["arquivo"], x["aba"]) for x in nao_lidos] == [("com senha.pdf", aba), ("estragado.pdf", aba)]
                     and "senha" in nao_lidos[0]["motivo"] and "estragado" in nao_lidos[1]["motivo"])
        print(("ok    " if certo else "FALHOU ") + aba + ("" if certo else f": {json.dumps([indice, nao_lidos], ensure_ascii=False)}"))
        falhas += not certo
    return falhas


if __name__ == "__main__":
    sys.exit(main())
