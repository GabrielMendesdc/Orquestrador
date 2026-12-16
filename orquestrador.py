"""
Orquestrador simples: um ROTEADOR que decide qual modelo responde cada pergunta.

Fluxo de cada pergunta:
  1. Um modelo GRÁTIS (via freellmapi) lê a pergunta e diz: SIMPLES ou DIFICIL.
  2. SIMPLES -> um modelo grátis responde (custo zero).
     DIFICIL -> com USAR_CLAUDE=nao: o "fusion" do freellmapi (vários modelos
                grátis respondem e um juiz junta tudo numa resposta só).
                com USAR_CLAUDE=sim: o Claude Opus 5.5 de verdade (pago).
  3. No fim, mostra quanto custou e quanto custaria se tudo fosse no Opus.

Como rodar:
  python orquestrador.py --simular          (testa sem chave nenhuma)
  python orquestrador.py "sua pergunta"     (uma pergunta)
  python orquestrador.py                    (modo conversa; digite 'sair' para parar)
"""

import os
import sys
from pathlib import Path
from types import SimpleNamespace

try:
    import anthropic
except ImportError:  # só é obrigatório fora do modo --simular
    anthropic = None


# ============================================================================
#  AS PEÇAS  (mexa aqui à vontade; o resto do arquivo é a "fiação")
# ============================================================================

def carregar_env(caminho: str = ".env") -> None:
    """Lê o arquivo .env (CHAVE=valor por linha) sem precisar de biblioteca extra."""
    arquivo = Path(__file__).parent / caminho
    if not arquivo.exists():
        return
    for linha in arquivo.read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if linha and not linha.startswith("#") and "=" in linha:
            chave, valor = linha.split("=", 1)
            os.environ.setdefault(chave.strip(), valor.strip())


carregar_env()

# Onde o freellmapi está rodando e a chave única dele (página Keys do painel).
FREELLMAPI_URL = os.environ.get("FREELLMAPI_URL", "http://localhost:3001")
FREELLMAPI_KEY = os.environ.get("FREELLMAPI_KEY", "")

# Nomes de modelo que o freellmapi entende. O roteador fica FIXO num modelo
# rápido e obediente: com "auto:fast" o freellmapi sorteava modelos que
# "pensam em voz alta" e não respondiam só SIMPLES/DIFICIL.
# "auto:smart" deixa o freellmapi escolher o melhor modelo grátis disponível.
MODELO_ROTEADOR = os.environ.get("MODELO_ROTEADOR", "gemini-flash-lite")
MODELO_GRATIS = os.environ.get("MODELO_GRATIS", "auto:smart")
# Perguntas DIFICEIS sem Claude: "fusion" manda a pergunta para vários modelos
# grátis ao mesmo tempo e um modelo "juiz" junta tudo numa resposta só.
# Mais lento (~1 min) e gasta mais cota grátis. Use "auto:smart" para um modelo só.
MODELO_DIFICIL_GRATIS = os.environ.get("MODELO_DIFICIL_GRATIS", "fusion")
# Modelos tentados PRIMEIRO em cada tipo de pergunta. Se falharem (cota acabou,
# erro, resposta vazia), cai na reserva acima (MODELO_GRATIS / MODELO_DIFICIL_GRATIS).
# Deixe vazio no .env para ir direto na reserva.
MODELO_SIMPLES = os.environ.get("MODELO_SIMPLES", "gemini-flash-lite")      # leve e rápido
MODELO_DIFICIL = os.environ.get("MODELO_DIFICIL", "gemini-4-hydrogen")     # Hydrogen 4

# O modelo forte e pago, chamado direto na Anthropic.
MODELO_FORTE = os.environ.get("MODELO_FORTE", "claude-opus-5-5")
# "medium" é o padrão do Opus 5.5; "high" pensa mais e gasta mais.
ESFORCO_FORTE = os.environ.get("ESFORCO_FORTE", "high")
# "nao" = 100% grátis: perguntas difíceis também vão para o freellmapi.
USAR_CLAUDE = os.environ.get("USAR_CLAUDE", "sim").lower() in ("sim", "s", "yes", "1", "true")

# Preço em dólares por 1 milhão de tokens: (entrada, saída).
PRECOS = {
    "claude-opus-5-5": (4.00, 20.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
}
PRECO_REFERENCIA = PRECOS["claude-opus-5-5"]  # "quanto custaria se fosse tudo Opus"

INSTRUCAO_ROTEADOR = """Você é um classificador de perguntas. Leia a pergunta do usuário e responda
com UMA palavra só:
- SIMPLES: fatos rápidos, definições, conversa, traduções curtas, contas fáceis.
- DIFICIL: raciocínio em várias etapas, código, análise, planejamento, textos longos,
  ou qualquer coisa em que um erro custaria caro.
Na dúvida, responda DIFICIL."""


# ============================================================================
#  A FIAÇÃO
# ============================================================================

class Placar:
    """Soma tokens e custo da sessão inteira."""

    def __init__(self):
        self.custo_real = 0.0
        self.custo_se_fosse_opus = 0.0
        self.chamadas = []
        self.ultima_rota = None  # cabeçalho X-Routed-Via da última resposta grátis

    def registrar(self, etapa, modelo_pedido, resposta, pago):
        entrada = getattr(resposta.usage, "input_tokens", 0) or 0
        saida = getattr(resposta.usage, "output_tokens", 0) or 0
        if pago:
            preco_in, preco_out = PRECOS.get(modelo_pedido, PRECO_REFERENCIA)
            custo = (entrada * preco_in + saida * preco_out) / 1_000_000
        else:
            custo = 0.0
        referencia = (entrada * PRECO_REFERENCIA[0] + saida * PRECO_REFERENCIA[1]) / 1_000_000
        self.custo_real += custo
        self.custo_se_fosse_opus += referencia
        # resposta.model diz quem respondeu DE VERDADE (no freellmapi pode ser outro).
        self.chamadas.append((etapa, resposta.model, entrada, saida, custo))
        return custo

    def imprimir_pergunta(self, inicio):
        for etapa, modelo, entrada, saida, custo in self.chamadas[inicio:]:
            print(f"   · {etapa:<9} {modelo:<32} {entrada:>6} in / {saida:>6} out   US$ {custo:.5f}")

    def imprimir_total(self):
        economia = self.custo_se_fosse_opus - self.custo_real
        print("\n=== Total da sessão ===")
        print(f"   Custo real:              US$ {self.custo_real:.5f}")
        print(f"   Se tudo fosse no Opus:   US$ {self.custo_se_fosse_opus:.5f}")
        print(f"   Economia:                US$ {economia:.5f}")


def texto_da_resposta(resposta) -> str:
    """Junta só os blocos de texto (ignora blocos de pensamento etc.)."""
    return "".join(b.text for b in resposta.content if getattr(b, "type", "") == "text").strip()


def criar_clientes(simular: bool):
    if simular:
        return ClienteSimulado(), (ClienteSimulado() if USAR_CLAUDE else None)
    if anthropic is None:
        sys.exit("Falta instalar o SDK: pip install -r requirements.txt")
    if not FREELLMAPI_KEY:
        sys.exit("Falta FREELLMAPI_KEY no arquivo .env (copie de .env.example).")
    # O freellmapi fala o mesmo "idioma" da API da Anthropic em /v1/messages,
    # então usamos o mesmo SDK, só apontando para outro endereço.
    gratis = anthropic.Anthropic(base_url=FREELLMAPI_URL, api_key=FREELLMAPI_KEY)
    # O cliente pago aponta explicitamente para a Anthropic, mesmo que você tenha
    # ANTHROPIC_BASE_URL apontando para o freellmapi (ex.: para o Claude Code).
    # A credencial vem de `ant auth login` ou da variável ANTHROPIC_API_KEY.
    pago = anthropic.Anthropic(base_url="https://api.anthropic.com") if USAR_CLAUDE else None
    return gratis, pago


def chamar_gratis(gratis, modelo_reserva, primeiro=None, **pedido):
    """Chama o freellmapi tentando `primeiro` antes do modelo de reserva.

    Devolve (resposta, rota, modelo_usado). A rota é o cabeçalho X-Routed-Via.
    """
    modelos = [modelo_reserva]
    if primeiro and primeiro != modelo_reserva:
        modelos.insert(0, primeiro)
    erros = (anthropic.APIStatusError,) if anthropic else ()
    for i, modelo in enumerate(modelos):
        ultimo = i == len(modelos) - 1
        try:
            if not hasattr(gratis.messages, "with_raw_response"):  # modo simulado
                resposta, rota = gratis.messages.create(model=modelo, **pedido), None
            else:
                # A versão "raw" também devolve os cabeçalhos; o X-Routed-Via conta
                # quais modelos o freellmapi usou de verdade (no fusion, o painel e o juiz).
                bruto = gratis.messages.with_raw_response.create(model=modelo, **pedido)
                resposta, rota = bruto.parse(), bruto.headers.get("x-routed-via")
        except erros:
            if ultimo:
                raise
            continue  # primeiro indisponível (cota, erro) -> tenta a reserva
        if not texto_da_resposta(resposta) and not ultimo:
            continue  # resposta vazia -> tenta a reserva
        return resposta, rota, modelo


def classificar(gratis, pergunta, placar) -> str:
    resposta, _, modelo = chamar_gratis(
        gratis,
        MODELO_ROTEADOR,
        # Folga para modelos que escrevem antes de decidir; o normal é usar ~3 tokens.
        max_tokens=300,
        system=INSTRUCAO_ROTEADOR,
        messages=[{"role": "user", "content": pergunta}],
    )
    placar.registrar("roteador", modelo, resposta, pago=False)
    texto = texto_da_resposta(resposta).upper()
    # Vale a ÚLTIMA palavra-chave que aparecer (a decisão vem no fim, se ele "pensou").
    pos_simples, pos_dificil = texto.rfind("SIMPLES"), texto.rfind("DIFIC")
    if pos_simples > pos_dificil:
        return "SIMPLES"
    return "DIFICIL"  # sem decisão clara -> joga seguro


def responder_gratis(gratis, pergunta, placar, modelo, primeiro=None) -> str:
    """Responde com `primeiro` se der; senão com `modelo` (a reserva)."""
    resposta, rota, _ = chamar_gratis(
        gratis, modelo, primeiro=primeiro,
        max_tokens=4000, messages=[{"role": "user", "content": pergunta}],
    )
    placar.registrar("resposta", modelo, resposta, pago=False)
    placar.ultima_rota = rota
    # Sem print aqui: o servidor MCP reusa esta função, e lá o stdout é do protocolo.
    return texto_da_resposta(resposta)


def descrever_rota(rota) -> str:
    """Transforma o cabeçalho X-Routed-Via em texto legível."""
    if not rota:
        return ""
    if rota.startswith("fusion("):
        painel, _, juiz = rota.removeprefix("fusion(").removesuffix(")").partition(" -> ")
        return f"fusion: painel = {painel.replace('+', ', ')} | juiz = {juiz}"
    return f"modelo: {rota}"


def responder_forte(pago, pergunta, placar) -> str:
    resposta = pago.beta.messages.create(
        model=MODELO_FORTE,
        max_tokens=16000,
        output_config={"effort": ESFORCO_FORTE},
        # Se o Opus recusar por regra de segurança, a própria API tenta outro modelo.
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        messages=[{"role": "user", "content": pergunta}],
    )
    placar.registrar("resposta", MODELO_FORTE, resposta, pago=True)
    if resposta.stop_reason == "refusal":
        return "(O Claude recusou esta pergunta.)"
    if resposta.stop_reason == "max_tokens":
        return texto_da_resposta(resposta) + "\n(... resposta cortada: aumente max_tokens)"
    return texto_da_resposta(resposta)


def orquestrar(pergunta, gratis, pago, placar) -> str:
    inicio = len(placar.chamadas)
    rota = classificar(gratis, pergunta, placar)
    if rota == "SIMPLES":
        print(f"\n[roteador: SIMPLES -> grátis ({MODELO_SIMPLES or MODELO_GRATIS})]")
        texto = responder_gratis(gratis, pergunta, placar, MODELO_GRATIS, primeiro=MODELO_SIMPLES)
    elif pago is None:
        print(f"\n[roteador: DIFICIL -> grátis ({MODELO_DIFICIL or MODELO_DIFICIL_GRATIS})]")
        texto = responder_gratis(gratis, pergunta, placar, MODELO_DIFICIL_GRATIS, primeiro=MODELO_DIFICIL)
        if placar.ultima_rota:
            print(f"   [{descrever_rota(placar.ultima_rota)}]")
    else:
        print("\n[roteador: DIFICIL -> Claude (pago)]")
        texto = responder_forte(pago, pergunta, placar)
    print(texto)
    placar.imprimir_pergunta(inicio)
    return texto


def perguntar_com_tratamento(pergunta, gratis, pago, placar):
    if anthropic is None:  # modo simulado sem o SDK instalado
        return orquestrar(pergunta, gratis, pago, placar)
    try:
        return orquestrar(pergunta, gratis, pago, placar)
    except anthropic.APIConnectionError:
        print("Não consegui conectar. O freellmapi está rodando em", FREELLMAPI_URL, "?")
    except anthropic.AuthenticationError:
        print("Chave recusada. Confira FREELLMAPI_KEY, ou rode `ant auth login` para o Claude.")
    except anthropic.RateLimitError:
        print("Limite atingido (as cotas grátis acabaram ou a Anthropic pediu calma). Tente mais tarde.")
    except (anthropic.BadRequestError, anthropic.NotFoundError) as e:
        print(f"Pedido recusado: {e.message}\nDica: troque MODELO_ROTEADOR/MODELO_GRATIS no .env.")
    except anthropic.APIStatusError as e:
        print(f"Erro {e.status_code} do servidor: {e.message}")


# ============================================================================
#  MODO SIMULADO: finge os modelos para testar a fiação sem chave nem internet
# ============================================================================

class ClienteSimulado:
    def __init__(self):
        self.messages = self
        self.beta = SimpleNamespace(messages=self)

    def create(self, model, messages, system=None, **_):
        pergunta = messages[-1]["content"]
        if system == INSTRUCAO_ROTEADOR:
            dificil = len(pergunta) > 60 or any(
                p in pergunta.lower() for p in ("código", "codigo", "plano", "analise", "análise", "explique")
            )
            texto = "DIFICIL" if dificil else "SIMPLES"
            modelo_real = "llama-3.3-70b (simulado)"
        elif model.startswith("claude"):
            texto = f"[resposta caprichada do {model} para: {pergunta!r}]"
            modelo_real = model
        else:
            texto = f"[resposta rápida grátis para: {pergunta!r}]"
            modelo_real = "gemini-2.5-flash (simulado)"
        entrada = len(pergunta) // 4 + (120 if system else 20)
        saida = 2 if system == INSTRUCAO_ROTEADOR else len(texto) // 4 + 300
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text=texto)],
            usage=SimpleNamespace(input_tokens=entrada, output_tokens=saida),
            model=modelo_real,
            stop_reason="end_turn",
        )


# ============================================================================

def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # acentos no terminal do Windows
    argumentos = [a for a in sys.argv[1:] if a != "--simular"]
    simular = "--simular" in sys.argv

    gratis, pago = criar_clientes(simular)
    placar = Placar()

    if simular and not argumentos:
        argumentos = [
            "Qual a capital da Austrália?",
            "Escreva um plano de 3 etapas para migrar um sistema de pedidos para filas, com riscos.",
        ]

    if argumentos:
        for pergunta in argumentos:
            print(f"\n>>> {pergunta}")
            perguntar_com_tratamento(pergunta, gratis, pago, placar)
    else:
        print("Modo conversa. Digite 'sair' para terminar.")
        while True:
            pergunta = input("\nVocê: ").strip()
            if pergunta.lower() in ("sair", "exit", "quit"):
                break
            if pergunta:
                perguntar_com_tratamento(pergunta, gratis, pago, placar)

    placar.imprimir_total()


if __name__ == "__main__":
    main()
