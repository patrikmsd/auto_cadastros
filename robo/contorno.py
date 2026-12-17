"""Onde, na foto do documento, está cada valor lido (para a extensão contornar o campo).

A IA diz o valor (CPF 060.414.553-50), mas não onde ele está; o OCR local sabe onde está cada pedaço de texto.
Aqui se procura o valor nas caixas do OCR. Achou = o valor está mesmo escrito ali (prova para a analista conferir num
olhar). Não achou = o OCR não conseguiu ler aquele ponto (letra borrada, foto torta): não quer dizer que a IA errou.

Testado em 6 cards reais (16/12/2026): ~80% dos campos contornados; os que faltam são, quase sempre, chassi borrado,
documento de lado ou foto de celular com reflexo. Valor curto (UF, categoria) só vale com a caixa exatamente igual,
senão o "D" da categoria grudava em "HABILITAÇÃO".
"""
import re
import unicodedata
from difflib import SequenceMatcher

import cv2

from .motor_ocr import RapidOCR
from .ocr import ler_imagem

NOTA_MINIMA = 0.7


def _norm(s):
    return re.sub(r"[^A-Z0-9]", "", str(s or "").upper())


def _vizinhas(a, b):
    """b começa logo à direita de a, na mesma linha (um valor que o OCR partiu em duas caixas)."""
    ha = max(a[0][2][1] - a[0][0][1], 4)
    cya, cyb = (a[0][0][1] + a[0][2][1]) / 2, (b[0][0][1] + b[0][2][1]) / 2
    return abs(cya - cyb) < ha * 0.6 and 0 <= b[0][0][0] - a[0][1][0] < ha * 3


def _achar(valor, caixas):
    """Melhor caixa (ou até 3 vizinhas na mesma linha) com o valor. Devolve (pontos, nota 0-1)."""
    alvo = _norm(valor)
    if not alvo:
        return None, 0
    melhor = (None, 0)
    for i, primeira in enumerate(caixas):
        grupo = [primeira]
        for j in range(3):
            if j:
                prox = next((c for c in caixas if _vizinhas(grupo[-1], c)), None)
                if not prox:
                    break
                grupo = grupo + [prox]
            texto = _norm("".join(c[1] for c in grupo))
            if len(alvo) <= 3:  # UF, categoria, marca curta: só a caixa igual, ou palavra inteira numa caixa curta ("VW/POLO")
                bruto = primeira[1].upper()
                nota = (1.0 if texto == alvo else 0.9 if alvo in re.split(r"[^A-Z0-9]+", bruto) and len(bruto) <= 15 else 0) if j == 0 else 0
            elif alvo in texto:  # a mais justa ganha: menos texto sobrando, menos caixas juntas
                nota = 0.9 + 0.1 * len(alvo) / len(texto) - 0.01 * j
            elif len(alvo) >= 6:  # um caractere lido diferente pelo OCR (O × 0) ainda conta, com nota menor
                m = SequenceMatcher(None, alvo, texto).find_longest_match(0, len(alvo), 0, len(texto))
                nota = 0.85 * m.size / len(alvo)
            else:
                nota = 0
            if nota > melhor[1]:
                melhor = ([p for c in grupo for p in c[0]], nota)
    return melhor


def _caixas(img, giro):
    """Caixas do OCR na foto girada, com os pontos devolvidos para a foto original."""
    h, w = img.shape[:2]
    if giro == 90:
        g, volta = cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE), lambda x, y: (y, h - 1 - x)
    elif giro == 270:
        g, volta = cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE), lambda x, y: (w - 1 - y, x)
    else:
        g, volta = img, lambda x, y: (x, y)
    resultado, _ = RapidOCR()(g)
    return [([volta(*p) for p in caixa], texto) for caixa, texto, _ in (resultado or [])]


def candidatos(valor):
    """O valor mostrado no painel às vezes junta fontes: "CRLV: POLO · IA/FIPE: Polo 1.0", "Maranhão (CRLV)".
    Procura-se cada pedaço, sem o "CRLV:" e sem o "(CRLV)"."""
    pedacos = [str(valor or "")] + str(valor or "").split(" · ")
    limpos = [re.sub(r"\s*\([^)]*\)\s*$", "", re.sub(r"^[\w/ ]{2,12}:\s*", "", p)).strip() for p in pedacos]
    return list(dict.fromkeys(p for p in pedacos + limpos if _norm(p)))


def localizar(caminho, valores):
    """{campo: valor} → {campo: [x1, y1, x2, y2]} em fração da largura/altura da foto (0-1). Campo não achado fica de fora.
    Tenta a foto como está e, se achar menos da metade, deitada para os dois lados (documento fotografado de lado)."""
    valores = {k: candidatos(v) for k, v in valores.items() if _norm(v)}
    img = ler_imagem(caminho) if valores else None
    if img is None:
        return {}
    h, w = img.shape[:2]
    melhor = {}
    for giro in (0, 90, 270):
        caixas = _caixas(img, giro)
        achados = {}
        for campo, opcoes in valores.items():
            pts, nota = max((_achar(v, caixas) for v in opcoes), key=lambda x: x[1])
            if pts and nota >= NOTA_MINIMA:
                xs, ys = [p[0] for p in pts], [p[1] for p in pts]
                achados[campo] = [round(max(0, min(xs) - 4) / w, 4), round(max(0, min(ys) - 4) / h, 4),
                                  round(min(w, max(xs) + 4) / w, 4), round(min(h, max(ys) + 4) / h, 4)]
        if len(achados) > len(melhor):
            melhor = achados
        if len(melhor) * 2 >= len(valores):
            break
    return melhor


def desenhar(caminho, caixa, legenda=""):
    """A foto em JPEG com o retângulo do campo (caixa em fração, como `localizar` devolve). None se não abrir."""
    img = ler_imagem(caminho)
    if img is None:
        return None
    h, w = img.shape[:2]
    x1, y1, x2, y2 = int(caixa[0] * w), int(caixa[1] * h), int(caixa[2] * w), int(caixa[3] * h)
    grossura = max(3, round(max(w, h) / 400))
    camada = img.copy()
    cv2.rectangle(camada, (x1, y1), (x2, y2), (0, 220, 255), -1)  # fundo amarelo meio transparente, como marca-texto
    img = cv2.addWeighted(camada, 0.25, img, 0.75, 0)
    cv2.rectangle(img, (x1, y1), (x2, y2), (0, 0, 230), grossura)
    if legenda:
        escala = max(0.5, max(w, h) / 2600)
        # a fonte do OpenCV não tem acento: "Expedição" vira "Expedicao"
        texto = unicodedata.normalize("NFKD", legenda).encode("ascii", "ignore").decode()[:40]
        (tw, th), _ = cv2.getTextSize(texto, cv2.FONT_HERSHEY_SIMPLEX, escala, 2)
        y = y1 - 8 if y1 - th - 12 > 0 else y2 + th + 8
        cv2.rectangle(img, (x1, y - th - 6), (x1 + tw + 8, y + 6), (0, 0, 230), -1)
        cv2.putText(img, texto, (x1 + 4, y), cv2.FONT_HERSHEY_SIMPLEX, escala, (255, 255, 255), 2)
    return cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tobytes()


def recorte(caminho, caixa, largura=420):
    """Pedaço da foto em volta do campo (com o contorno), para a linha da mesa de revisão. JPEG ou None."""
    img = ler_imagem(caminho)
    if img is None:
        return None
    h, w = img.shape[:2]
    x1, y1, x2, y2 = int(caixa[0] * w), int(caixa[1] * h), int(caixa[2] * w), int(caixa[3] * h)
    alt = max(y2 - y1, 12)
    # margem: 3 alturas em cima (o rótulo do campo costuma estar logo acima) e 2 embaixo; dos lados, metade da largura
    mx = max((x2 - x1) // 2, alt * 3)
    cx1, cy1, cx2, cy2 = max(0, x1 - mx), max(0, y1 - 3 * alt), min(w, x2 + mx), min(h, y2 + 2 * alt)
    pedaco = img[cy1:cy2, cx1:cx2].copy()
    grossura = max(2, round(alt / 10))
    camada = pedaco.copy()
    cv2.rectangle(camada, (x1 - cx1, y1 - cy1), (x2 - cx1, y2 - cy1), (0, 220, 255), -1)
    pedaco = cv2.addWeighted(camada, 0.25, pedaco, 0.75, 0)
    cv2.rectangle(pedaco, (x1 - cx1, y1 - cy1), (x2 - cx1, y2 - cy1), (0, 0, 230), grossura)
    escala = largura / max(pedaco.shape[1], 1)
    if escala < 1:
        pedaco = cv2.resize(pedaco, (largura, max(1, int(pedaco.shape[0] * escala))), interpolation=cv2.INTER_AREA)
    return cv2.imencode(".jpg", pedaco, [cv2.IMWRITE_JPEG_QUALITY, 85])[1].tobytes()
