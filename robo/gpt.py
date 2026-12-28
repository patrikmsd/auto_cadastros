"""Chamada ao ChatGPT (API da OpenAI) com resposta em JSON e registro do custo. Chave: API_GPT no .env.

Teste:  python -m robo.gpt                  (lê chassi e painel do card de teste PKD6E70)
        python -m robo.gpt --modelo gpt-4.1-mini
"""
import argparse
import base64
import json
import time
import urllib.error
import urllib.request

from . import config, custo_ia

MODELO = config.ENV.get("gpt_modelo", "gpt-6-luna")


TENTATIVAS = 4  # erro passageiro (limite de uso, servidor da OpenAI, rede): tenta de novo com espera crescente
PASSAGEIROS = (408, 409, 429, 500, 502, 503, 504)


def _enviar(tarefa, corpo, espera=300):
    """espera = quantos segundos a OpenAI tem para responder, em TODAS as tentativas (a pausa entre elas é outra conta)."""
    req = urllib.request.Request("https://api.openai.com/v1/chat/completions", data=json.dumps(corpo).encode(),
                                 headers={"Authorization": f"Bearer {config.ENV.get('api_gpt', '')}",
                                          "Content-Type": "application/json"})
    for tentativa in range(1, TENTATIVAS + 1):
        try:
            with urllib.request.urlopen(req, timeout=espera) as r:
                resposta = json.loads(r.read())
            break
        except urllib.error.HTTPError as e:
            detalhe = e.read().decode(errors="replace")[:400]
            if "insufficient_quota" in detalhe:  # também vem como 429, mas esperar não resolve
                raise SystemExit("a conta da OpenAI está sem crédito: recarregue em platform.openai.com (Billing)")
            if e.code not in PASSAGEIROS or tentativa == TENTATIVAS:
                raise SystemExit(f"OpenAI respondeu {e.code}: {detalhe}")
            pausa = float(e.headers.get("Retry-After") or 0) or 5 * 2 ** (tentativa - 1)
            print(f"   ⏳ {tarefa}: OpenAI respondeu {e.code}, nova tentativa em {pausa:.0f}s ({tentativa}/{TENTATIVAS - 1})")
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            if tentativa == TENTATIVAS:
                raise SystemExit(f"OpenAI fora de alcance depois de {TENTATIVAS} tentativas: {e}")
            pausa = 5 * 2 ** (tentativa - 1)
            print(f"   ⏳ {tarefa}: sem resposta da OpenAI ({e}), nova tentativa em {pausa:.0f}s ({tentativa}/{TENTATIVAS - 1})")
        time.sleep(min(pausa, 60))
    u = resposta["usage"]
    raciocinio = (u.get("completion_tokens_details") or {}).get("reasoning_tokens", 0)
    custo_ia.registrar(tarefa, resposta["model"], u["prompt_tokens"], u["completion_tokens"] - raciocinio,
                       cache=(u.get("prompt_tokens_details") or {}).get("cached_tokens", 0), raciocinio=raciocinio)
    config.ENV["gpt_modelo_usado"] = resposta["model"]
    return json.loads(resposta["choices"][0]["message"]["content"])


def perguntar_gpt_json(tarefa, sistema, conteudo, esquema, modelo=None, esforco=None, espera=300):
    """Instrução fixa (sistema) + pergunta → dict no formato do esquema. A OpenAI reaproveita sozinha o começo
    repetido do prompt (cache automático acima de 1.024 tokens), por isso as regras vêm sempre primeiro e iguais."""
    corpo = {"model": modelo or MODELO,
             "messages": [{"role": "system", "content": sistema}, {"role": "user", "content": conteudo}],
             "response_format": {"type": "json_schema", "json_schema": {"name": "resposta", "schema": esquema, "strict": False}}}
    if esforco:
        corpo["reasoning_effort"] = esforco
    return _enviar(tarefa, corpo, espera)


def _imagem_para_ia(img):
    """(tipo, base64) que a OpenAI aceita, pelo CONTEÚDO do arquivo, não pela extensão. Uma imagem que ela não
    consegue abrir derruba o pedido inteiro (400 image_parse_error). Em 16/12/2026 o card B2N9qQQPDq tinha um
    PNG "CgBI" (formato só de iPhone) salvo como .jpg: a resposta inteira dos documentos caiu por causa dele.
    - JPEG de verdade: vai como está; se traz a rotação embutida (EXIF), vai já girado, porque a IA pode não olhar a etiqueta;
    - PNG: fundo branco (o PNG do app CDT tem fundo transparente e a IA vê tudo preto);
    - outro formato que o OpenCV abre (webp, bmp...): vira JPEG;
    - não abre: vai uma imagem branca escrita "imagem ilegível", no mesmo lugar (a ordem das fotos não muda)."""
    import cv2
    import numpy as np

    from .ocr import giro_embutido, ler_imagem

    inicio = open(img, "rb").read(8)
    if inicio[:3] == b"\xff\xd8\xff" and giro_embutido(img) is None:
        return "jpeg", base64.b64encode(open(img, "rb").read()).decode()
    aberta = ler_imagem(img)
    if aberta is not None:
        if inicio.startswith(b"\x89PNG"):
            return "png", base64.b64encode(cv2.imencode(".png", aberta)[1].tobytes()).decode()
        return "jpeg", base64.b64encode(cv2.imencode(".jpg", aberta, [cv2.IMWRITE_JPEG_QUALITY, 92])[1].tobytes()).decode()
    print(f"   ⚠️  imagem que não abre (formato não suportado ou arquivo estragado), vai como 'ilegível': {img}")
    branca = np.full((300, 900, 3), 255, np.uint8)
    cv2.putText(branca, "IMAGEM ILEGIVEL", (60, 140), cv2.FONT_HERSHEY_SIMPLEX, 2, (0, 0, 0), 4)
    cv2.putText(branca, "formato nao suportado ou arquivo estragado", (60, 210), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 0), 2)
    return "jpeg", base64.b64encode(cv2.imencode(".jpg", branca)[1].tobytes()).decode()


def perguntar_gpt(tarefa, texto, imagens=(), modelo=None, detalhe="high", esforco=None):
    """texto + imagens (caminhos) → dict. Mostra e registra o custo da chamada."""
    modelo = modelo or MODELO
    conteudo = [{"type": "text", "text": texto}]
    for img in imagens:
        tipo, b64 = _imagem_para_ia(img)
        conteudo.append({"type": "image_url", "image_url": {"url": f"data:image/{tipo};base64,{b64}", "detail": detalhe}})
    corpo = {"model": modelo, "response_format": {"type": "json_object"}, "messages": [{"role": "user", "content": conteudo}]}
    if esforco:  # quanto o modelo "pensa" antes de responder (low, medium, high): é o que mais pesa no custo
        corpo["reasoning_effort"] = esforco
    return _enviar(tarefa, corpo)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--modelo", default=None)
    p.add_argument("--esforco", choices=["low", "medium", "high"], default=None)
    p.add_argument("--desvirar", action="store_true", help="gira a foto do chassi 180° antes de mandar")
    args = p.parse_args()
    pasta = config.PASTA_AMOSTRAS / "PKD6E70"
    fotos = [pasta / "24_numero_do_chassi_do_veiculo.jpg", pasta / "27_painel_com_registro_e_km_do_veiculo.jpg"]
    if args.desvirar:
        import cv2

        from .ocr import ler_imagem

        girada = config.PASTA_SAIDA / "chassi_desvirado.jpg"  # imwrite não aceita caminho com acento: grava os bytes
        girada.write_bytes(cv2.imencode(".jpg", cv2.rotate(ler_imagem(fotos[0]), cv2.ROTATE_180))[1].tobytes())
        fotos[0] = girada
    pergunta = ("Foto 1: número do chassi (VIN, 17 caracteres) gravado no veículo; a foto pode estar de ponta-cabeça. "
                "Foto 2: painel. Responda em JSON: "
                '{"chassi": "...", "chassi_legivel": true/false, "km": "...", "observacoes": "..."}')
    tarefa = "teste chassi+painel" + (f" esforço {args.esforco}" if args.esforco else "") + (" desvirado" if args.desvirar else "")
    print(json.dumps(perguntar_gpt(tarefa, pergunta, fotos, args.modelo, esforco=args.esforco), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
