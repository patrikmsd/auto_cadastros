"""O OCR local (RapidOCR), um documento por vez para o processo inteiro.

Cada RapidOCR já usa todos os núcleos do processador. Com vários cards em paralelo no assistente, vários OCR
ao mesmo tempo só brigariam pelos mesmos núcleos (decidido em 16/12/2026: deixar um só, em série). Por isso o
motor é um só, carregado uma vez, e cada leitura espera a vez. Quem chama não muda nada: `RapidOCR()(imagem)`.
"""
import threading

_trava = threading.Lock()
_motor = None
# a foto é virada de cabeça para baixo quando a leitura virada fica boa E bem melhor: a certeza virada (0 a 1) + o quanto ela subiu
# passa disto. Medido em 28/12/2026: 94 documentos de cabeça para baixo deram 1,02 ou mais; 204 em pé, no máximo 0,30; e 23
# espelhados, como sai a selfie de alguns celulares, no máximo 0,95 (virar não adianta: o texto continua ilegível)
VIRAR = 1


def _pronto():
    """O motor, carregado na primeira vez. Só chamar com a trava na mão."""
    global _motor
    if _motor is None:
        from rapidocr_onnxruntime import RapidOCR as Motor

        _motor = Motor()
    return _motor


class RapidOCR:
    def __call__(self, *args, **kwargs):
        with _trava:
            return _pronto()(*args, **kwargs)


def linhas_de(img):
    """[(texto, nitidez de 0 a 1)] do que o OCR leu nessa imagem."""
    return [(texto, round(float(conf), 3)) for _, texto, conf in (RapidOCR()(img)[0] or [])]


def _forma(caixa):
    """(comprimento em alturas, altura) da caixa de uma linha: 10 = linha de umas 20 letras; menos de 1 = texto deitado."""
    larg, alt = (max(p[i] for p in caixa) - min(p[i] for p in caixa) for i in (0, 1))
    return larg / max(alt, 1), alt


def _certezas(motor, foto, caixas):
    """Lê 8 linhas como estão e de cabeça para baixo: (certeza como está, certeza virada). O classificador que vem no RapidOCR não
    serve: errou em linha comprida e virou um contrato que estava certo."""
    import cv2

    medias = [c for c in caixas if _forma(c)[0] <= 15] or caixas  # a comprida demora e não ajuda
    linhas = motor.get_crop_img_list(foto, sorted(medias, key=lambda c: -_forma(c)[1])[:8])
    certeza = lambda recortes: sum(float(conf) for _, conf in motor.text_rec(recortes)[0]) / len(recortes)
    return certeza(linhas), certeza([cv2.rotate(x, cv2.ROTATE_180) for x in linhas])


def giros(img):
    """Os giros (do OpenCV) que podem deixar o texto em pé; None = já está. Procura o texto numa cópia pequena, como veio e girada
    para a esquerda: vale a posição com mais texto na horizontal. Depois lê umas linhas para saber se está de cabeça para baixo.
    Contar as letras lidas em cada giro não servia: o OCR também lê texto deitado, e de 117 documentos reais (28/12/2026) o robô
    virou de lado 16 que estavam em pé e deixou 4 deitados. Era assim que a IA os recebia."""
    import cv2

    k = min(1300 / max(img.shape[:2]), 1)
    pequena = cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if k < 1 else img
    ESQUERDA, DIREITA = cv2.ROTATE_90_COUNTERCLOCKWISE, cv2.ROTATE_90_CLOCKWISE
    girar = lambda foto, giro: foto if giro is None else cv2.rotate(foto, giro)
    with _trava:
        motor = _pronto()
        caixas = {g: [c / k for c in motor.auto_text_det(girar(pequena, g))[0] or [] if _forma(c)[0] >= 1.5] for g in (None, ESQUERDA)}
        texto = {g: sum(_forma(c)[0] for c in cs) for g, cs in caixas.items()}
        if sum(map(len, caixas.values())) < 6:  # quase sem texto (chassi gravado, selfie): vale o lado que der mais letras
            return [None, DIREITA, ESQUERDA]
        saida = []
        if texto[None] * 2 > texto[ESQUERDA]:  # na dúvida ficam as duas posições: CNH deitada na tela de um celular em pé
            como_esta, virada = _certezas(motor, img, caixas[None])
            saida.append(cv2.ROTATE_180 if virada + (virada - como_esta) > VIRAR else None)
        if texto[ESQUERDA] * 2 > texto[None]:  # deitada não tem lado mais provável: vale o que ler melhor
            como_esta, virada = _certezas(motor, girar(img, ESQUERDA), caixas[ESQUERDA])
            saida.append(DIREITA if virada > como_esta else ESQUERDA)
    return saida


def ler_girando(img):
    """Lê a foto com o texto em pé. Devolve (linhas, foto nesse lado). Na dúvida entre dois lados, vale o que deu mais letras,
    contando só as linhas em pé."""
    import cv2

    melhor, mais = None, -1
    for giro in giros(img):
        foto = img if giro is None else cv2.rotate(img, giro)
        lido = RapidOCR()(foto)[0] or []
        letras = sum(len(texto) * float(conf) for caixa, texto, conf in lido if _forma(caixa)[0] >= 1)
        if letras > mais:
            melhor, mais = ([(texto, round(float(conf), 3)) for _, texto, conf in lido], foto), letras
    return melhor


def ler_de_novo(img):
    """Segunda leitura, para a foto que deixou dúvida: ampliada (letra miúda) e de cabeça para baixo."""
    import cv2

    lado = max(img.shape[:2])
    vezes = 2 if lado < 1500 else 1.5 if lado < 2200 else 1
    maior = [cv2.resize(img, None, fx=vezes, fy=vezes, interpolation=cv2.INTER_CUBIC)] if vezes > 1 else []
    return [linha for g in maior + [cv2.rotate(img, cv2.ROTATE_180)] for linha in linhas_de(g)]
