"""
Plano B do /free: faz o mesmo que a ferramenta MCP, mas pela linha de comando.

Serve para sessões do Claude Code que já estavam abertas antes do servidor MCP
ser registrado (elas só carregam servidores MCP ao iniciar).

Uso (a pergunta vem pela entrada padrão, para não ter problema com aspas):
  .venv/Scripts/python free_cli.py [auto|rapido|fusion] <<'FIM'
  sua pergunta aqui
  FIM
"""

import logging
import sys

logging.disable(logging.INFO)  # esconde os logs "HTTP Request: ..." do SDK

from servidor_mcp import perguntar_modelos_gratis  # noqa: E402

if __name__ == "__main__":
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    modo = sys.argv[1] if len(sys.argv) > 1 else "auto"
    if modo not in ("auto", "rapido", "fusion"):
        sys.exit(f"Modo inválido: {modo}. Use auto, rapido ou fusion.")
    pergunta = sys.stdin.read().strip()
    if not pergunta:
        sys.exit("Pergunta vazia: mande o texto pela entrada padrão.")
    print(perguntar_modelos_gratis(pergunta, modo))
