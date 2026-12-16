"""
Servidor MCP: a "tomada" que liga o Claude Code ao orquestrador.

O Claude Code inicia este arquivo sozinho (ver .mcp.json) e ganha a ferramenta
`perguntar_modelos_gratis`, que manda a pergunta para os modelos GRÁTIS do
freellmapi. Nunca usa o Claude pago.

Modos:
  auto   -> o roteador decide: SIMPLES = Gemini Flash Lite (MODELO_SIMPLES),
            DIFICIL = Hydrogen 4 (MODELO_DIFICIL); se falharem, auto:smart / fusion
  rapido -> pula o roteador e usa o modelo simples (MODELO_SIMPLES)
  fusion -> vários modelos grátis + um juiz (melhor qualidade, ~1 min)

IMPORTANTE: nada de print() aqui. No MCP o stdout é o canal de conversa com o
Claude Code; um print solto quebra a conexão.
"""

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


def _cliente_gratis():
    if not o.FREELLMAPI_KEY:
        raise RuntimeError("Falta FREELLMAPI_KEY no arquivo .env da pasta do orquestrador.")
    return anthropic.Anthropic(base_url=o.FREELLMAPI_URL, api_key=o.FREELLMAPI_KEY)


@servidor.tool(structured_output=False)
def perguntar_modelos_gratis(
    pergunta: str,
    modo: Literal["auto", "rapido", "fusion"] = "auto",
) -> str:
    """Manda uma pergunta ou tarefa para modelos de IA GRATUITOS (via freellmapi) e devolve a resposta.

    Use para tarefas que não precisam do Claude: resumos, traduções, rascunhos,
    perguntas factuais ou uma segunda opinião. A pergunta precisa conter todo o
    contexto necessário: os modelos grátis não veem esta conversa nem os arquivos.
    Não envie senhas, chaves ou dados sensíveis: os provedores grátis podem usar o texto.

    modo: "auto" (o roteador escolhe), "rapido" (um modelo só) ou "fusion"
    (vários modelos + um juiz; melhor e mais lento, ~1 minuto).
    """
    placar = o.Placar()
    try:
        gratis = _cliente_gratis()
        if modo == "auto":
            decisao = o.classificar(gratis, pergunta, placar)
            cabecalho = f"roteador: {decisao}"
        else:
            decisao = {"rapido": "SIMPLES", "fusion": "FUSION"}[modo]
            cabecalho = f"modo: {modo}"
        if decisao == "SIMPLES":
            modelo, primeiro = o.MODELO_GRATIS, o.MODELO_SIMPLES
        elif decisao == "DIFICIL":
            modelo, primeiro = o.MODELO_DIFICIL_GRATIS, o.MODELO_DIFICIL
        else:  # fusion pedido de propósito continua fusion
            modelo, primeiro = "fusion", None
        texto = o.responder_gratis(gratis, pergunta, placar, modelo, primeiro=primeiro)
    except anthropic.APIConnectionError:
        return f"ERRO: o freellmapi não está rodando em {o.FREELLMAPI_URL}. Ligue com o iniciar.cmd."
    except anthropic.AuthenticationError:
        return "ERRO: o freellmapi recusou a chave. Confira FREELLMAPI_KEY no .env."
    except anthropic.RateLimitError:
        return "ERRO: as cotas grátis acabaram por agora. Tente de novo mais tarde."
    except anthropic.APIStatusError as e:
        return f"ERRO {e.status_code} do freellmapi: {e.message}"
    except RuntimeError as e:
        return f"ERRO: {e}"

    entrada = sum(c[2] for c in placar.chamadas)
    saida = sum(c[3] for c in placar.chamadas)
    quem = o.descrever_rota(placar.ultima_rota) or f"modelo: {placar.chamadas[-1][1]}"
    rodape = (
        f"\n\n---\n[{cabecalho} | {quem} | {entrada} tokens in / {saida} out | custo US$ 0,00 "
        f"(no Opus seria ~US$ {placar.custo_se_fosse_opus:.4f})]"
    )
    return (texto or "(os modelos grátis devolveram uma resposta vazia)") + rodape


if __name__ == "__main__":
    servidor.run()  # stdio: o Claude Code conversa com este processo pela entrada/saída padrão
