"""Robô de meme coins SÓ DE SIMULAÇÃO: não usa carteira nem chave privada."""
import json, os, time
import requests

SALDO_INICIAL = 50.0        # dólares fictícios
VALOR = 2.0                 # dólares por compra
MAX_POSICOES = 3
TAXA = 0.10                 # Fomo: fixa por lado em ordens abaixo de US$ 5
SLIPPAGE = 0.02             # estimativa em cada lado
STOP = 0.15                 # vende se cair 15% da entrada
TRAILING = 0.15             # vende se recuar 15% do topo (depois de subir 15%)
TEMPO_MAX = 60 * 60         # segundos
LIQ_MIN = 20_000
VOL5_MIN = 5_000
ALTA5_MIN, ALTA5_MAX = 5, 40   # % em 5 min
DURACAO, INTERVALO = 240, 20

DEX = "https://api.dexscreener.com"
RUG = "https://api.rugcheck.xyz/v1/tokens"
WEBHOOK = os.getenv("DISCORD_WEBHOOK")
ARQ = "estado.json"

def get(url):
    try:
        r = requests.get(url, timeout=10)
        r.raise_for_status()
        return r.json()
    except (requests.RequestException, ValueError) as e:
        print("erro:", e)
        return None

def avisar(msg):
    print(msg)
    if WEBHOOK:
        try:
            requests.post(WEBHOOK, json={"content": "🧪 SIMULAÇÃO | " + msg}, timeout=10)
        except requests.RequestException as e:
            print("discord:", e)

def carregar():
    if os.path.exists(ARQ):
        with open(ARQ) as f:
            return json.load(f)
    return {"saldo": SALDO_INICIAL, "abertas": {}, "vistas": [],
            "lista": [], "vitorias": 0, "derrotas": 0}

def salvar(e):
    with open(ARQ, "w") as f:
        json.dump(e, f, indent=1)

def pares(mints):
    """Par de maior liquidez de cada moeda."""
    melhor = {}
    for i in range(0, len(mints), 30):
        for p in get(f"{DEX}/tokens/v1/solana/{','.join(mints[i:i+30])}") or []:
            m = p["baseToken"]["address"]
            liq = (p.get("liquidity") or {}).get("usd", 0)
            if m in mints and liq >= melhor.get(m, (-1, None))[0]:
                melhor[m] = (liq, p)
    return {m: v[1] for m, v in melhor.items()}

def sinal(p):
    liq = (p.get("liquidity") or {}).get("usd", 0)
    vol = (p.get("volume") or {}).get("m5", 0)
    alta = (p.get("priceChange") or {}).get("m5", 0)
    tx = (p.get("txns") or {}).get("m5", {})
    return (liq >= LIQ_MIN and vol >= VOL5_MIN and ALTA5_MIN <= alta <= ALTA5_MAX
            and tx.get("buys", 0) > tx.get("sells", 0))

def segura(mint):
    """Na dúvida (dado faltando), reprova."""
    r = get(f"{RUG}/{mint}/report")
    s = get(f"{RUG}/{mint}/report/summary")
    if not r or not s or r.get("rugged") or not r.get("token") or not r.get("topHolders"):
        return False
    if r["token"].get("mintAuthority") or r["token"].get("freezeAuthority"):
        return False
    if (s.get("lpLockedPct") or 0) < 90:
        return False
    conhecidas = r.get("knownAccounts") or {}
    pools = {k for k, v in conhecidas.items() if v.get("type") == "AMM"}
    top10 = [h["pct"] for h in r["topHolders"]
             if h.get("owner") not in pools and h.get("address") not in pools][:10]
    return sum(top10) <= 30

def vender(e, mint, preco, motivo):
    pos = e["abertas"].pop(mint)
    volta = (pos["valor"] - TAXA) * preco * (1 - SLIPPAGE) / pos["entrada"]
    volta = max(volta - TAXA, 0)
    lucro = volta - pos["valor"]
    e["saldo"] += volta
    e["vitorias" if lucro > 0 else "derrotas"] += 1
    total = e["vitorias"] + e["derrotas"]
    preso = sum(x["valor"] for x in e["abertas"].values())
    avisar(f"VENDA {pos['nome']} ({motivo}): {lucro:+.2f} USD | patrimônio "
           f"{e['saldo'] + preso:.2f} | acerto {e['vitorias']}/{total}")

def rodada(e):
    agora = time.time()
    dados = pares(list(e["abertas"]))
    for mint, pos in list(e["abertas"].items()):
        velha = agora - pos["quando"] > TEMPO_MAX
        if mint not in dados or not dados[mint].get("priceUsd"):
            if velha:
                vender(e, mint, 0, "sem preço, conta como perda total")
            continue
        preco = float(dados[mint]["priceUsd"])
        pos["topo"] = max(pos["topo"], preco)
        if preco <= pos["entrada"] * (1 - STOP):
            vender(e, mint, preco, "stop")
        elif pos["topo"] >= pos["entrada"] * 1.15 and preco <= pos["topo"] * (1 - TRAILING):
            vender(e, mint, preco, "recuou do topo")
        elif velha:
            vender(e, mint, preco, "tempo máximo")

    novos = get(f"{DEX}/token-profiles/latest/v1") or []
    mints = [t["tokenAddress"] for t in novos if t.get("chainId") == "solana"]
    e["lista"] = list(dict.fromkeys(mints + e["lista"]))[:90]
    candidatas = [m for m in e["lista"] if m not in e["vistas"]]
    for mint, p in pares(candidatas).items():
        if len(e["abertas"]) >= MAX_POSICOES or e["saldo"] < VALOR:
            break
        if not p.get("priceUsd") or not sinal(p) or not segura(mint):
            continue
        preco = float(p["priceUsd"]) * (1 + SLIPPAGE)
        nome = "$" + p["baseToken"]["symbol"]
        e["saldo"] -= VALOR
        e["abertas"][mint] = {"nome": nome, "entrada": preco, "topo": preco,
                              "valor": VALOR, "quando": agora}
        e["vistas"] = (e["vistas"] + [mint])[-500:]
        avisar(f"COMPRA {nome}: {VALOR:.2f} USD a {preco:.8f}\n{p.get('url', '')}")

if __name__ == "__main__":
    estado = carregar()
    fim = time.time() + DURACAO
    while time.time() < fim:
        rodada(estado)
        salvar(estado)
        time.sleep(INTERVALO)
