# orquestrador

Roteador de perguntas em Python: manda as perguntas simples para modelos de IA gratuitos (via freellmapi) e só usa um modelo combinado ou pago quando a pergunta é difícil. Também funciona como servidor MCP, para um assistente de código delegar tarefas baratas.

## Como funciona

Para cada pergunta, o `orquestrador.py`:

1. **Classifica**: um modelo gratuito (via freellmapi, um proxy local compatível com a API da Anthropic que agrega provedores gratuitos como Gemini, Llama, Qwen e GPT-OSS) diz se a pergunta é `SIMPLES` ou `DIFICIL`.
2. **Roteia**:
   - `SIMPLES`: um modelo gratuito responde (custo zero).
   - `DIFICIL` com `USAR_CLAUDE=nao`: usa o modo `fusion` do freellmapi (vários modelos gratuitos respondem e um juiz junta tudo numa resposta só).
   - `DIFICIL` com `USAR_CLAUDE=sim`: usa o Claude Opus da Anthropic (pago).
3. **Tem reserva**: tenta primeiro `MODELO_SIMPLES` / `MODELO_DIFICIL`. Se falharem (cota, erro, resposta vazia), cai em `MODELO_GRATIS` / `MODELO_DIFICIL_GRATIS`.
4. **Mostra o custo**: no fim, quanto custou e quanto custaria se tudo fosse no Opus.

| Arquivo | Para que serve |
|---|---|
| `orquestrador.py` | Roteador, CLI e modo conversa |
| `servidor_mcp.py` | Servidor MCP (stdio) com a ferramenta `perguntar_modelos_gratis` |
| `free_cli.py` | O mesmo que a ferramenta MCP, pela linha de comando |
| `.env.example` | Modelo de configuração |

## Requisitos

- Python 3.10+
- freellmapi rodando localmente (para os modelos gratuitos)
- Opcional: chave da Anthropic, se for usar `USAR_CLAUDE=sim`

## Instalação

Linux / macOS:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Windows (PowerShell):

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

## Configuração (`.env`)

| Variável | Exemplo | O que é |
|---|---|---|
| `FREELLMAPI_URL` | `http://localhost:3001` | Endereço do freellmapi |
| `FREELLMAPI_KEY` | | Chave do painel do freellmapi (página Keys) |
| `MODELO_ROTEADOR` | `gemini-flash-lite` | Modelo que classifica SIMPLES/DIFICIL |
| `MODELO_SIMPLES` | `gemini-flash-lite` | Primeira tentativa para perguntas simples |
| `MODELO_DIFICIL` | `gemini-4-hydrogen` | Primeira tentativa para perguntas difíceis |
| `MODELO_GRATIS` | `auto:smart` | Reserva para perguntas simples |
| `MODELO_DIFICIL_GRATIS` | `fusion` | Reserva para perguntas difíceis (sem Claude) |
| `USAR_CLAUDE` | `sim` / `nao` | Se perguntas difíceis vão para o modelo pago |
| `MODELO_FORTE` | `claude-opus-5-5` | Modelo pago |
| `ESFORCO_FORTE` | `high` | `low`, `medium`, `high`, `xhigh` ou `max` |

A chave da Anthropic **não** fica no `.env`: defina `ANTHROPIC_API_KEY` nas variáveis do sistema (ou rode `ant auth login`).

## Uso

```bash
python orquestrador.py --simular          # testa o fluxo sem chave e sem rede
python orquestrador.py "sua pergunta"     # uma pergunta
python orquestrador.py                    # modo conversa (digite 'sair' para parar)
```

## Uso como servidor MCP

`servidor_mcp.py` expõe a ferramenta `perguntar_modelos_gratis(pergunta, modo)`. Ela **nunca** usa o modelo pago.

- `auto`: o roteador escolhe o modelo
- `rapido`: pula o roteador e usa o modelo simples
- `fusion`: vários modelos gratuitos + um juiz (melhor e mais lento, ~1 min)

A resposta termina com uma linha entre colchetes dizendo quem respondeu, os tokens e o custo.

Exemplo de `.mcp.json` no projeto onde você quer usar a ferramenta:

```json
{
  "mcpServers": {
    "modelos-gratis": {
      "command": "/caminho/para/orquestrador/.venv/bin/python",
      "args": ["/caminho/para/orquestrador/servidor_mcp.py"]
    }
  }
}
```

No Windows, use `C:\\caminho\\para\\orquestrador\\.venv\\Scripts\\python.exe`.

## Plano B pela linha de comando

Se o cliente MCP não carregou o servidor, `free_cli.py` faz o mesmo pelo terminal. A pergunta vem pela entrada padrão (sem problema com aspas):

```bash
python free_cli.py auto <<'FIM'
Resuma este texto: ...
FIM
```

## Custos

- Perguntas simples, `fusion`, `servidor_mcp.py` e `free_cli.py`: só freellmapi, custo US$ 0,00.
- Só perguntas difíceis no `orquestrador.py` com `USAR_CLAUDE=sim` são cobradas na sua conta da Anthropic.

## Privacidade

- Não mande senhas, chaves ou dados sensíveis para os modelos gratuitos: os provedores podem usar o texto.
- Nunca faça commit do `.env` (já está no `.gitignore`).

## Licença

MIT. Veja [LICENSE](LICENSE).
