"""O OCR local (RapidOCR), um documento por vez para o processo inteiro.

Cada RapidOCR já usa todos os núcleos do processador. Com vários cards em paralelo no assistente, vários OCR
ao mesmo tempo só brigariam pelos mesmos núcleos (decidido em 16/12/2026: deixar um só, em série). Por isso o
motor é um só, carregado uma vez, e cada leitura espera a vez. Quem chama não muda nada: `RapidOCR()(imagem)`.
"""
import threading

_trava = threading.Lock()
_motor = None


class RapidOCR:
    def __call__(self, *args, **kwargs):
        global _motor
        with _trava:
            if _motor is None:
                from rapidocr_onnxruntime import RapidOCR as Motor

                _motor = Motor()
            return _motor(*args, **kwargs)
