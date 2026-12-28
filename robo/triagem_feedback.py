"""Triagem do feedback das analistas: um modelo lê tudo o que elas mandaram, compara com o que o robô já faz e decide,
caso a caso, se vira REGRA NO CÓDIGO (fixa, barata, sem IA), REGRA NO PROMPT (precisa de interpretação da IA), as duas,
ou se não vira regra (o robô já faz, erro pontual / dado do card, ou falta informação de negócio).

Ninguém aplica nada aqui: sai uma proposta para alguém aprovar.

Uso:
  python -m robo.triagem_feedback --feedback docs/feedback-barbara.txt --versao e71b0ff [--provedor gpt|claude]
    --provedor: gpt (padrão, o gpt-6-luna da produção) ou claude (claude_modelo do .env).
    --versao: commit do Git com o robô a usar como "o que já existe" (padrão: os arquivos de hoje).
  Saída em robo/saida/triagem/<data-hora>/: triagem.json (a resposta do modelo) e triagem.md (para ler).

O "o que já existe" é o código e os prompts do robô naquela versão (ARQUIVOS abaixo). Custo registrado em custos_ia.csv.
"""
import argparse
import json
import re
import subprocess
import time
from datetime import datetime

from . import config, custo_ia

MODELO_CLAUDE = config.ENV.get("claude_modelo", "claude-sonnet-5-5")

# Onde o robô decide o que confere e como: prompts das IAs, comparações por código, regras e a extensão.
ARQUIVOS = ["robo/assistente.py", "robo/analisar_fotos.py", "robo/regras.py", "robo/validar_docs.py", "robo/demo.py",
            "robo/lote.py", "robo/fipe.py", "robo/decidir_tabela.py", "robo/incertezas.py", "extensao/conteudo.js"]
ARQUIVOS_OCR = ["robo/ocr.py", "robo/ocr_teste.py"]  # o OCR mudou de nome em 15/12/2026

DECISOES = ["codigo", "prompt", "codigo_e_prompt", "ja_existe", "nao_e_regra", "falta_informacao"]
ETAPAS = ["documentos", "fotos_vistoria", "tabela", "fipe", "conferencia_por_codigo", "extensao", "dados_da_empresa"]

SISTEMA = """Você faz a triagem do feedback das analistas de cadastro sobre um robô que confere cards de proteção veicular
no PowerCRM. O robô lê o card, faz OCR local dos documentos, usa IA para ler documentos e fotos da vistoria, confere a
FIPE e a tabela, e mostra o resultado campo a campo para a analista, que decide e salva.

Para CADA feedback, decida o que fazer, comparando com o código e os prompts do robô que estão abaixo (é o que já existe):

- codigo: vira regra fixa no código, sem IA. Use quando a regra é verificável de forma determinística: comparação,
  normalização (acento, sigla, apelido), formato (e-mail, telefone), dígito verificador, data/tabela/planilha, lista fixa.
  É o mais barato e o mais confiável: prefira sempre que der.
- prompt: vira instrução no prompt de uma IA. Use quando depende de interpretar imagem ou texto que o código não consegue
  (o que aparece numa foto, como ler um documento, como classificar um dano).
- codigo_e_prompt: a IA precisa passar a extrair ou devolver um dado novo E o código precisa usar/comparar esse dado.
- ja_existe: o robô já faz isso; o feedback não pede mudança (diga onde está no código).
- nao_e_regra: caso pontual que não generaliza (erro de leitura de uma foto, dado errado no card, engano no feedback).
- falta_informacao: a regra de negócio não está clara; escreva a pergunta para a analista.

Regras da triagem:
- Leia o código de verdade antes de decidir: diga em qual função/arquivo está o comportamento atual (ou que ele não existe).
- Agrupe os feedbacks que pedem a mesma coisa (mesmo id de grupo) e decida igual.
- Para "codigo", escreva a regra como linha declarativa: campo, quando (condição), ação (confere/conferir/diverge/
  normalizar) e mensagem. Para "prompt", escreva o texto exato a acrescentar e em qual etapa.
- Uma regra nunca contradiz as regras da empresa (aceitação, preço, cota, regional): se o feedback pede isso, é
  dados_da_empresa e falta_informacao ou correção do dado, não exceção no prompt.
- Seja honesto sobre a confiança: baixa quando o feedback é ambíguo ou depende de dado que você não tem.
"""

ESQUEMA = {
    "type": "object", "additionalProperties": False, "required": ["casos", "grupos"],
    "properties": {
        "casos": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["n", "grupo", "decisao", "etapa", "o_que_existe_hoje", "proposta", "por_que", "confianca", "pergunta"],
            "properties": {
                "n": {"type": "integer"},
                "grupo": {"type": "string", "description": "id curto do grupo, ex.: G-email"},
                "decisao": {"type": "string", "enum": DECISOES},
                "etapa": {"type": "string", "enum": ETAPAS},
                "o_que_existe_hoje": {"type": "string", "description": "onde e como o robô trata isso hoje (função/arquivo), ou que não existe"},
                "proposta": {"type": "string", "description": "regra declarativa (codigo) ou texto do prompt (prompt); vazio se não vira regra"},
                "por_que": {"type": "string"},
                "confianca": {"type": "string", "enum": ["alta", "media", "baixa"]},
                "pergunta": {"type": "string", "description": "pergunta para a analista, se precisar; senão vazio"},
            }}},
        "grupos": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["grupo", "casos", "resumo"],
            "properties": {"grupo": {"type": "string"}, "casos": {"type": "array", "items": {"type": "integer"}},
                           "resumo": {"type": "string"}}}},
    },
}


def ler_feedback(caminho):
    """O texto exportado do /admin: um bloco por observação, começando por "dd/mm/aaaa hh:mm:ss<TAB>PLACA"."""
    texto = open(caminho, encoding="utf-8").read()
    blocos = re.split(r"\n(?=\d{2}/\d{2}/\d{4} \d{2}:\d{2}:\d{2}\t)", texto.strip())
    casos = []
    for i, b in enumerate(blocos, 1):
        linhas = b.strip().splitlines()
        data, placa = linhas[0].split("\t")
        analista, _, obs = linhas[2].partition("\t")
        extra = [l for l in linhas[3:] if l.strip()]
        casos.append({"n": i, "data": data, "placa": placa, "card": linhas[1].strip(), "analista": analista,
                      "observacao": obs.strip(), "marcou_errado": [l for l in extra if l.startswith("Marcou errado")],
                      "ia_preencheu": [l for l in extra if l.startswith("A IA preencheu")]})
    return casos


def conteudo(arquivo, versao):
    if versao:
        r = subprocess.run(["git", "show", f"{versao}:{arquivo}"], cwd=config.RAIZ, capture_output=True)
        return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else None
    p = config.RAIZ / arquivo
    return p.read_text(encoding="utf-8") if p.exists() else None


def contexto(versao):
    partes = []
    for arq in ARQUIVOS + ARQUIVOS_OCR:
        texto = conteudo(arq, versao)
        if texto:
            partes.append(f"### {arq} (versão {versao or 'atual'})\n```\n{texto}\n```")
    return "\n\n".join(partes)


def triar(casos, versao, provedor="gpt"):
    sistema = SISTEMA + "\n\n# O QUE JÁ EXISTE: código e prompts do robô\n\n" + contexto(versao)
    pedido = ("Feedbacks das analistas (todos os que chegaram, sem filtro):\n" +
              json.dumps(casos, ensure_ascii=False, indent=1) + "\n\nFaça a triagem de todos, um por um.")
    inicio = time.time()
    if provedor == "gpt":
        from . import gpt

        antes = len(custo_ia.DESTA_EXECUCAO)
        tri = gpt.perguntar_gpt_json("triagem do feedback", sistema, pedido, ESQUEMA, esforco="high",
                                       espera=900)  # 26 casos com o código inteiro: leva minutos
        custo = sum(d or 0 for _, _, d in custo_ia.DESTA_EXECUCAO[antes:])
        return tri, {"segundos": round(time.time() - inicio), "custo_usd": custo,
                     "modelo": config.ENV.get("gpt_modelo_usado", gpt.MODELO)}
    import anthropic

    chave = config.ENV.get("anthropic_api_key")
    client = anthropic.Anthropic(api_key=chave) if chave else anthropic.Anthropic()
    with client.beta.messages.stream(  # resposta longa: a biblioteca exige streaming acima de ~10 min possíveis
        model=MODELO_CLAUDE, max_tokens=32000,
        output_config={"effort": "high", "format": {"type": "json_schema", "schema": ESQUEMA}},
        system=[{"type": "text", "text": sistema, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": pedido}],
    ) as fluxo:
        resposta = fluxo.get_final_message()
    if resposta.stop_reason in ("refusal", "max_tokens"):
        raise SystemExit(f"Resposta incompleta: {resposta.stop_reason}")
    u = resposta.usage
    entrada = u.input_tokens + (u.cache_creation_input_tokens or 0) + (u.cache_read_input_tokens or 0)
    custo = custo_ia.registrar("triagem do feedback", MODELO_CLAUDE, entrada, u.output_tokens, cache=u.cache_read_input_tokens or 0)
    texto = next(b.text for b in resposta.content if b.type == "text")
    return json.loads(texto), {"segundos": round(time.time() - inicio), "tokens_entrada": entrada,
                               "tokens_saida": u.output_tokens, "custo_usd": custo, "modelo": MODELO_CLAUDE}


def relatorio(casos, tri, meta, versao):
    por_n = {c["n"]: c for c in tri["casos"]}
    linhas = [f"# Triagem do feedback · {datetime.now():%d/%m/%Y %H:%M}", "",
              f"Modelo {meta['modelo']} · robô na versão `{versao or 'atual'}` · {len(casos)} feedbacks · "
              f"{meta['segundos']} s · US$ {meta['custo_usd'] or 0:.3f}", "", "## Grupos", ""]
    for g in tri["grupos"]:
        linhas.append(f"- **{g['grupo']}** ({', '.join(f'#{n}' for n in g['casos'])}): {g['resumo']}")
    linhas += ["", "## Casos", ""]
    for c in casos:
        t = por_n.get(c["n"], {})
        linhas += [f"### #{c['n']} {c['placa']} · {t.get('decisao', '?')} · {t.get('etapa', '')} · confiança {t.get('confianca', '')}",
                   f"> {c['observacao']}", "", f"- Hoje: {t.get('o_que_existe_hoje', '')}",
                   f"- Proposta: {t.get('proposta', '') or '—'}", f"- Por quê: {t.get('por_que', '')}"]
        if t.get("pergunta"):
            linhas.append(f"- Pergunta: {t['pergunta']}")
        linhas.append("")
    return "\n".join(linhas)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--feedback", required=True)
    ap.add_argument("--versao", default="", help="commit do Git usado como 'o que já existe' (padrão: arquivos de hoje)")
    ap.add_argument("--provedor", choices=["gpt", "claude"], default="gpt")
    args = ap.parse_args()
    casos = ler_feedback(args.feedback)
    print(f"{len(casos)} feedbacks · contexto: robô na versão {args.versao or 'atual'} · provedor {args.provedor}")
    tri, meta = triar(casos, args.versao, args.provedor)
    pasta = config.PASTA_SAIDA / "triagem" / f"{datetime.now():%Y%m%d-%H%M%S}"
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / "triagem.json").write_text(json.dumps({"meta": meta, "versao": args.versao, "feedback": casos, **tri},
                                                   ensure_ascii=False, indent=1), encoding="utf-8")
    (pasta / "triagem.md").write_text(relatorio(casos, tri, meta, args.versao), encoding="utf-8")
    print(f"pronto em {meta['segundos']} s · saída em {pasta}")


if __name__ == "__main__":
    main()
