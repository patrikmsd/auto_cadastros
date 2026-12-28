"""Compara a triagem do modelo com o que foi feito de verdade nos 26 casos da Barbara (30/11/2026, commit 4512b18;
detalhe em docs/diagnostico-feedback-barbara.md, seções 2, 3 e 7).

Uso: python -m robo.testar_triagem [robo/saida/triagem/<pasta>/triagem.json]   (sem argumento: a triagem mais recente)

Duas notas:
- exata: a mesma decisão (codigo, prompt, codigo_e_prompt, ja_existe, nao_e_regra, falta_informacao);
- vira regra?: acertou se vira regra (codigo/prompt/ambos) ou não vira agora (já existe, não é regra, falta informação),
  e, quando vira, se o lado do código e o lado do prompt batem (codigo_e_prompt contra codigo vale meio ponto).
"""
import json
import sys
from pathlib import Path

from . import config

# O que foi feito com cada caso. "codigo_e_prompt": a IA passou a devolver um dado novo e o código passou a usar.
GABARITO = {
    1: ("codigo_e_prompt", "tipo rg na leitura dos documentos + campo RG confere com o RG lido"),
    2: ("nao_e_regra", "o card estava errado (YBR 150); a IA estava certa"),
    3: ("codigo", "apelidos de marca (MMC = Mitsubishi)"),
    4: ("codigo", "diferença de ano lida pela IA ou só pelo chassi vira 'conferir'"),
    5: ("prompt", "tipo de dano na pergunta das fotos (quebrado/faltando peça = grave)"),
    6: ("codigo", "modelo igual ao nome da FIPE e à versão da IA = confere"),
    7: ("codigo", "problema_email: espaço"),
    8: ("codigo", "_so_letras tira acento (Citroën = CITROEN)"),
    9: ("codigo", "renavam com zeros à esquerda; nota fiscal não vale para renavam"),
    10: ("codigo", "vencimento pela data do card; planilha vencida segue o padrão, com aviso"),
    11: ("codigo", "problema_email: acento, sem @, final errado"),
    12: ("codigo", "telefone informado pelo consultor confere; só número de enfeite diverge"),
    13: ("falta_informacao", "veículo em oficina: pergunta à Barbara"),
    14: ("falta_informacao", "brindes/mensalidade: pergunta à Barbara"),
    15: ("prompt", "chassi_completo na pergunta das fotos (depois visto como não confiável)"),
    16: ("prompt", "vidros abertos na pergunta das fotos"),
    17: ("codigo_e_prompt", "placa_padrao na foto + conversão antiga x Mercosul no código"),
    18: ("codigo", "outro dia liberado não fica vermelho (extensão) + vencimento"),
    19: ("codigo", "problema_email"),
    20: ("codigo_e_prompt", "placa/chassi/renavam sempre na tela; chassi e renavam no schema do CRLV"),
    21: ("codigo", "caracteres parecidos (O/Q, I/1) = conferir, não diverge"),
    22: ("codigo_e_prompt", "prompt: nome letra por letra; código: contraprova pela sequência inteira no OCR"),
    23: ("falta_informacao", "redução de cota: pergunta à Barbara"),
    24: ("codigo_e_prompt", "igual ao #17"),
    25: ("codigo_e_prompt", "igual ao #20"),
    26: ("prompt", "igual ao #16"),
}
VIRA = {"codigo", "prompt", "codigo_e_prompt"}


def ponto(certo, dado):
    if certo == dado:
        return 1.0
    if certo in VIRA and dado in VIRA:  # vira regra nos dois, mas o lado difere
        return 0.5 if "codigo_e_prompt" in (certo, dado) else 0.0
    return 1.0 if certo not in VIRA and dado not in VIRA else 0.0


def main():
    arq = Path(sys.argv[1]) if len(sys.argv) > 1 else max((config.PASTA_SAIDA / "triagem").glob("*/triagem.json"))
    tri = json.loads(arq.read_text(encoding="utf-8"))
    por_n = {c["n"]: c for c in tri["casos"]}
    exatas, pontos, linhas = 0, 0.0, []
    for n, (certo, oque) in GABARITO.items():
        dado = por_n.get(n, {}).get("decisao", "—")
        p = ponto(certo, dado)
        exatas += certo == dado
        pontos += p
        marca = "✅" if p == 1 else "🟡" if p else "❌"
        linhas.append(f"{marca} #{n:<2} feito: {certo:<17} modelo: {dado:<17} ({por_n.get(n, {}).get('confianca', '')}) · {oque}")
    print(f"Triagem: {arq}\nModelo: {tri.get('meta', {}).get('modelo')} · custo US$ {tri.get('meta', {}).get('custo_usd') or 0:.3f}\n")
    print("\n".join(linhas))
    print(f"\nDecisão exata: {exatas}/26 · vira regra? e de que lado: {pontos:g}/26")


if __name__ == "__main__":
    main()
