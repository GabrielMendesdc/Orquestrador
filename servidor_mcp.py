"""
Servidor MCP: a "tomada" que liga o Claude Code ao orquestrador.

O Claude Code inicia este arquivo sozinho (ver .mcp.json) e ganha a ferramenta
`perguntar_modelos_gratis`, que manda a pergunta para os modelos GRÁTIS do
freellmapi. Nunca usa o Claude pago.

Modos:
  auto   -> o roteador decide: SIMPLES = Gemini Flash Lite (MODELO_SIMPLES),
            DIFICIL = Hydrogen 4 (MODELO_DIFICIL); se falharem, auto:smart / fusion
  rapido -> pula o roteador e usa o modelo simples (MODELO_SIMPLES)
  dificil -> pula o roteador e vai direto no Hydrogen 4 (MODELO_DIFICIL)
  fusion -> vários modelos grátis + um juiz (melhor qualidade, ~1 min)

Cada chamada grava a latência em latencias.jsonl; a ferramenta `ver_latencias`
resume esse histórico para o Claude decidir se delegar compensa a espera.

IMPORTANTE: nada de print() aqui. No MCP o stdout é o canal de conversa com o
Claude Code; um print solto quebra a conexão.
"""

import json
import time
from pathlib import Path
from typing import Literal

import anthropic
from mcp.server.mcpserver import MCPServer

import orquestrador as o

servidor = MCPServer(
    name="modelos-gratis",
    instructions=(
        "Envia perguntas para modelos de IA gratuitos via freellmapi (Gemini, Llama, "
        "Qwen, GPT-OSS etc.). Útil para delegar trabalho pesado e barato: resumir textos "
        "longos, traduzir, gerar rascunhos ou pedir uma segunda opinião."
    ),
)


ARQUIVO_LATENCIAS = Path(__file__).with_name("latencias.jsonl")


def _gravar_latencia(modo, decisao, modelo, segundos, ok, tokens_saida=0):
    """Anexa uma linha ao histórico. Nunca derruba a ferramenta se falhar."""
    try:
        with ARQUIVO_LATENCIAS.open("a", encoding="utf-8") as f:
            f.write(json.dumps({
                "quando": time.strftime("%Y-%m-%d %H:%M:%S"), "modo": modo, "decisao": decisao,
                "modelo": modelo, "segundos": round(segundos, 2), "ok": ok,
                "tokens_saida": tokens_saida,
            }, ensure_ascii=False) + "\n")
    except OSError:
        pass


def _cliente_gratis():
    if not o.FREELLMAPI_KEY:
        raise RuntimeError("Falta FREELLMAPI_KEY no arquivo .env da pasta do orquestrador.")
    return anthropic.Anthropic(base_url=o.FREELLMAPI_URL, api_key=o.FREELLMAPI_KEY)


@servidor.tool(structured_output=False)
def perguntar_modelos_gratis(
    pergunta: str,
    modo: Literal["auto", "rapido", "dificil", "fusion"] = "auto",
) -> str:
    """Manda uma pergunta ou tarefa para modelos de IA GRATUITOS (via freellmapi) e devolve a resposta.

    Use para tarefas que não precisam do Claude: resumos, traduções, rascunhos,
    perguntas factuais ou uma segunda opinião. A pergunta precisa conter todo o
    contexto necessário: os modelos grátis não veem esta conversa nem os arquivos.
    Não envie senhas, chaves ou dados sensíveis: os provedores grátis podem usar o texto.

    modo: "auto" (o roteador escolhe), "rapido" (modelo leve, poucos segundos),
    "dificil" (Hydrogen 4 direto, mais lento e mais forte) ou "fusion"
    (vários modelos + um juiz; melhor e mais lento, ~1 minuto).
    O rodapé informa quanto tempo levou; use `ver_latencias` para ver o histórico.
    """
    placar = o.Placar()
    inicio = time.monotonic()
    decisao = None
    try:
        gratis = _cliente_gratis()
        if modo == "auto":
            decisao = o.classificar(gratis, pergunta, placar)
            cabecalho = f"roteador: {decisao}"
        else:
            decisao = {"rapido": "SIMPLES", "dificil": "DIFICIL", "fusion": "FUSION"}[modo]
            cabecalho = f"modo: {modo}"
        if decisao == "SIMPLES":
            modelo, primeiro = o.MODELO_GRATIS, o.MODELO_SIMPLES
        elif decisao == "DIFICIL":
            modelo, primeiro = o.MODELO_DIFICIL_GRATIS, o.MODELO_DIFICIL
        else:  # fusion pedido de propósito continua fusion
            modelo, primeiro = "fusion", None
        texto = o.responder_gratis(gratis, pergunta, placar, modelo, primeiro=primeiro)
    except Exception as e:
        _gravar_latencia(modo, decisao, None, time.monotonic() - inicio, ok=False)
        return _mensagem_de_erro(e)

    segundos = time.monotonic() - inicio
    entrada = sum(c[2] for c in placar.chamadas)
    saida = sum(c[3] for c in placar.chamadas)
    quem = o.descrever_rota(placar.ultima_rota) or f"modelo: {placar.chamadas[-1][1]}"
    _gravar_latencia(modo, decisao, placar.chamadas[-1][1], segundos, ok=bool(texto), tokens_saida=saida)
    rodape = (
        f"\n\n---\n[{cabecalho} | {quem} | {segundos:.1f} s | {entrada} tokens in / {saida} out | "
        f"custo US$ 0,00 (no Opus seria ~US$ {placar.custo_se_fosse_opus:.4f})]"
    )
    return (texto or "(os modelos grátis devolveram uma resposta vazia)") + rodape


def _mensagem_de_erro(e: Exception) -> str:
    if isinstance(e, anthropic.APIConnectionError):
        return f"ERRO: o freellmapi não está rodando em {o.FREELLMAPI_URL}. Ligue com o iniciar.cmd."
    if isinstance(e, anthropic.AuthenticationError):
        return "ERRO: o freellmapi recusou a chave. Confira FREELLMAPI_KEY no .env."
    if isinstance(e, anthropic.RateLimitError):
        return "ERRO: as cotas grátis acabaram por agora. Tente de novo mais tarde."
    if isinstance(e, anthropic.APIStatusError):
        return f"ERRO {e.status_code} do freellmapi: {e.message}"
    if isinstance(e, RuntimeError):
        return f"ERRO: {e}"
    return f"ERRO inesperado: {type(e).__name__}: {e}"


@servidor.tool(structured_output=False)
def ver_latencias(ultimas: int = 50) -> str:
    """Resume a latência das últimas chamadas aos modelos grátis, por modo e por modelo.

    Use antes de delegar algo com pressa: se o modo/modelo anda lento ou falhando,
    pode não compensar e é melhor fazer direto ou usar Haiku/Sonnet.
    """
    if not ARQUIVO_LATENCIAS.exists():
        return "Ainda não há histórico de latência (nenhuma chamada registrada)."
    linhas = ARQUIVO_LATENCIAS.read_text(encoding="utf-8").splitlines()[-max(1, ultimas):]
    registros = []
    for linha in linhas:
        try:
            registros.append(json.loads(linha))
        except ValueError:
            continue
    if not registros:
        return "Histórico de latência vazio."

    def resumo(chave):
        grupos = {}
        for r in registros:
            grupos.setdefault(r.get(chave) or "?", []).append(r)
        saida = []
        for nome, rs in sorted(grupos.items()):
            tempos = sorted(r["segundos"] for r in rs if r.get("ok"))
            falhas = sum(1 for r in rs if not r.get("ok"))
            if tempos:
                mediana = tempos[len(tempos) // 2]
                p90 = tempos[min(len(tempos) - 1, int(len(tempos) * 0.9))]
                saida.append(f"  {nome:<28} n={len(rs):<3} mediana {mediana:5.1f} s | p90 {p90:5.1f} s | falhas {falhas}")
            else:
                saida.append(f"  {nome:<28} n={len(rs):<3} sem sucesso | falhas {falhas}")
        return "\n".join(saida)

    return (
        f"Últimas {len(registros)} chamadas (desde {registros[0]['quando']}):\n"
        f"Por modo:\n{resumo('modo')}\nPor modelo que respondeu:\n{resumo('modelo')}"
    )


if __name__ == "__main__":
    servidor.run()  # stdio: o Claude Code conversa com este processo pela entrada/saída padrão
