# Reconciliação de pedidos: log de eventos (origem) x tabela analítica (destino)
#
# Como rodar: python reconciliar.py
# Lê pedidos_origem.csv e pedidos_destino.csv (na mesma pasta) e gera:
#   - relatorio_divergencias.csv: uma linha por divergência encontrada
#   - estado_reconstruido.csv: o estado atual de cada pedido segundo o log
#   - um resumo no terminal com os números do RESUMO.md
# Usa só a biblioteca padrão do Python. As decisões estão explicadas no DECISOES.md.

import csv
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

PASTA = Path(__file__).resolve().parent
ARQ_ORIGEM = PASTA / "pedidos_origem.csv"
ARQ_DESTINO = PASTA / "pedidos_destino.csv"
ARQ_RELATORIO = PASTA / "relatorio_divergencias.csv"
ARQ_ESTADO = PASTA / "estado_reconstruido.csv"

# Regras de negócio que podem mudar ficam aqui em cima
TOLERANCIA_VALOR = Decimal("0.01")                    # diferença de até 1 centavo é arredondamento
STATUS_FATURADOS = ["PAGO", "ENVIADO", "ENTREGUE"]    # status que contam como faturamento
ZERO = Decimal("0")

# Tipos de divergência, do mais grave para o menos grave (é a ordem do relatório)
TIPOS = [
    "AUSENTE_NO_DESTINO",
    "EXCLUIDO_NA_ORIGEM_PRESENTE_NO_DESTINO",
    "DESTINO_DESATUALIZADO",
    "VALOR_NULO_GRAVADO_COMO_ZERO",
    "VALOR_DIVERGENTE",
    "STATUS_DIVERGENTE",
    "CLIENTE_DIVERGENTE",
    "DUPLICADO_NO_DESTINO",
    "DATA_ATUALIZACAO_DIVERGENTE",
    "INCONCLUSIVO_EMPATE_NA_ORIGEM",
]


# ==================================================================== PARTE 1: ler e limpar os dados

# ' pago ' -> 'PAGO' (o destino grava o status com espaços e letras minúsculas)
def normalizar_status(texto):
    return texto.strip().upper()


# Uso Decimal para dinheiro porque float tem erro de arredondamento (0.1 + 0.2 = 0.30000000000000004).
# Valor vazio vira None, e não zero: vazio quer dizer "não sei" / "não mudou".
def ler_valor(texto):
    if texto.strip() == "":
        return None
    return Decimal(texto)


# A origem grava com fuso (-03:00). Converto para UTC e tiro a marca de fuso para poder
# comparar com o destino, que grava sem fuso (em UTC; o main confere isso).
def momento_origem_utc(texto):
    momento = datetime.fromisoformat(texto)
    momento = momento.astimezone(timezone.utc)
    return momento.replace(tzinfo=None)


def momento_destino(texto):
    return datetime.strptime(texto.strip(), "%Y-%m-%d %H:%M:%S")


def fmt_valor(valor):
    if valor is None:
        return ""
    return f"{valor:.2f}"


def fmt_momento(momento):
    return momento.strftime("%Y-%m-%d %H:%M:%S")


# Lê o log de eventos e agrupa por pedido: {"10064": [evento1, evento2, ...]}
# A fila pode entregar o mesmo evento duas vezes, então descarto as linhas idênticas.
def carregar_origem():
    eventos = {}
    linhas_vistas = set()
    duplicados = 0
    with open(ARQ_ORIGEM, encoding="utf-8", newline="") as arquivo:
        for linha in csv.DictReader(arquivo):
            chave = tuple(linha.values())
            if chave in linhas_vistas:
                duplicados += 1
                continue
            linhas_vistas.add(chave)

            evento = {
                "id_cliente": linha["id_cliente"],
                "status": normalizar_status(linha["status"]),
                "valor": ler_valor(linha["valor_total"]),
                "momento": momento_origem_utc(linha["atualizado_em"]),
                "operacao": linha["operacao"].strip().upper(),
            }
            id_pedido = linha["id_pedido"]
            if id_pedido not in eventos:
                eventos[id_pedido] = []
            eventos[id_pedido].append(evento)
    return eventos, duplicados


# Lê a tabela do destino e agrupa por pedido.
# Aqui NÃO descarto linhas repetidas: pedido duplicado no destino é uma divergência.
def carregar_destino():
    linhas_por_pedido = {}
    with open(ARQ_DESTINO, encoding="utf-8", newline="") as arquivo:
        for linha in csv.DictReader(arquivo):
            registro = {
                "id_cliente": linha["id_cliente"],
                "status_bruto": linha["status"],   # guardo o original para simular um filtro pelo texto exato
                "status": normalizar_status(linha["status"]),
                "valor": ler_valor(linha["valor_total"]),
                "momento": momento_destino(linha["atualizado_em"]),
            }
            id_pedido = linha["id_pedido"]
            if id_pedido not in linhas_por_pedido:
                linhas_por_pedido[id_pedido] = []
            linhas_por_pedido[id_pedido].append(registro)
    return linhas_por_pedido


# ==================================================================== PARTE 2: reconstruir o estado atual

# Aplica um evento sobre o estado anterior do pedido e devolve o estado novo.
#   I = cria o pedido, U = atualiza, D = exclui
#   Um I ou U depois de um D faz o pedido voltar a existir.
#   Valor vazio = o valor não mudou: mantenho o anterior e marco valor_veio_vazio.
def aplicar_evento(estado, evento):
    # dict(estado) faz uma CÓPIA. Se eu alterasse o mesmo dicionário, as versões
    # antigas guardadas no histórico mudariam junto.
    if estado is None:
        novo = {"valor": None}
    else:
        novo = dict(estado)

    novo["momento"] = evento["momento"]
    novo["valor_veio_vazio"] = False

    if evento["operacao"] == "D":
        novo["existe"] = False
        return novo

    novo["existe"] = True
    novo["id_cliente"] = evento["id_cliente"]
    novo["status"] = evento["status"]
    if evento["valor"] is not None:
        novo["valor"] = evento["valor"]
    elif evento["operacao"] == "U":
        novo["valor_veio_vazio"] = True
    return novo


# Passa por todos os eventos de um pedido, do mais antigo para o mais novo.
# Ordeno pela data do evento, e não pela ordem do arquivo (que é a ordem de chegada da fila).
# Eventos do mesmo instante são aplicados sobre o mesmo estado anterior. Se o último instante
# gerar dois estados diferentes, é um empate: não dá para saber qual é o real.
def reconstruir(eventos):
    eventos = sorted(eventos, key=lambda e: e["momento"])

    # separo os eventos em grupos do mesmo instante
    grupos = []
    for evento in eventos:
        if len(grupos) > 0 and grupos[-1][0]["momento"] == evento["momento"]:
            grupos[-1].append(evento)
        else:
            grupos.append([evento])

    estado = None
    versoes = []        # histórico: todos os estados pelos quais o pedido passou
    candidatos = []
    for grupo in grupos:
        candidatos = []
        for evento in grupo:
            candidatos.append(aplicar_evento(estado, evento))
        versoes.extend(candidatos)
        estado = candidatos[-1]

    # dois eventos iguais no mesmo instante não são empate: fico só com os diferentes
    distintos = []
    resumos_vistos = []
    for c in candidatos:
        resumo = (c["existe"], c.get("status"), c.get("valor"), c.get("id_cliente"))
        if resumo not in resumos_vistos:
            resumos_vistos.append(resumo)
            distintos.append(c)

    teve_insert = False
    for evento in eventos:
        if evento["operacao"] == "I":
            teve_insert = True

    return {"final": estado, "candidatos": distintos, "versoes": versoes, "teve_insert": teve_insert}


# ==================================================================== PARTE 3: comparar com o destino

def valores_iguais(a, b):
    if a is None or b is None:
        return a is None and b is None
    return abs(a - b) <= TOLERANCIA_VALOR


# Origem e destino dizem a mesma coisa? (status, valor com tolerância e cliente)
def bate(estado, linha):
    if estado.get("status") != linha["status"]:
        return False
    if not valores_iguais(estado.get("valor"), linha["valor"]):
        return False
    return estado.get("id_cliente") == linha["id_cliente"]


# Texto legível de um estado da origem ou de uma linha do destino, para o relatório
def descrever(item):
    if item.get("existe") is False:
        return "EXCLUIDO"
    return f"{item['status']} | {fmt_valor(item['valor'])} | cliente {item['id_cliente']}"


def juntar(itens):
    textos = []
    for item in itens:
        textos.append(descrever(item))
    return " || ".join(textos)


# Quantos campos (status, valor, cliente) são diferentes entre a origem e uma linha do destino
def contar_diferencas(estado, linha):
    diferencas = 0
    if estado["status"] != linha["status"]:
        diferencas += 1
    if not valores_iguais(estado["valor"], linha["valor"]):
        diferencas += 1
    if estado["id_cliente"] != linha["id_cliente"]:
        diferencas += 1
    return diferencas


# Devolve a lista de divergências de um pedido. A ordem das checagens importa.
def comparar(id_pedido, rec, linhas_destino):
    divs = []

    def add(tipo, campo, valor_origem, valor_destino, observacao=""):
        divs.append({"id_pedido": id_pedido, "tipo_divergencia": tipo, "campo": campo,
                     "valor_origem": valor_origem, "valor_destino": valor_destino, "observacao": observacao})

    final = None
    existe_origem = False
    if rec is not None:
        final = rec["final"]
        existe_origem = final["existe"]

    # 1) Empate no último instante: não sei o estado real (nem se o pedido existe). Paro aqui.
    if rec is not None and len(rec["candidatos"]) > 1:
        algum_bate = False
        for c in rec["candidatos"]:
            for linha in linhas_destino:
                if bate(c, linha):
                    algum_bate = True
        if algum_bate:
            obs = "O destino bate com um dos candidatos: não afirmamos que está errado."
        else:
            obs = "O destino não bate com nenhum candidato."
        add("INCONCLUSIVO_EMPATE_NA_ORIGEM", "status/valor_total", juntar(rec["candidatos"]),
            juntar(linhas_destino), "Dois eventos diferentes no mesmo instante. " + obs)
        return divs

    # 2) O pedido existe só de um lado
    if len(linhas_destino) == 0:
        if existe_origem:
            add("AUSENTE_NO_DESTINO", "pedido", descrever(final), "",
                "Pedido ativo na origem que não chegou à tabela analítica.")
        return divs
    if rec is None:
        add("EXCLUIDO_NA_ORIGEM_PRESENTE_NO_DESTINO", "pedido", "SEM EVENTOS NA ORIGEM",
            juntar(linhas_destino), "Pedido no destino sem nenhum evento no log.")
        return divs
    if not existe_origem:
        add("EXCLUIDO_NA_ORIGEM_PRESENTE_NO_DESTINO", "pedido", f"EXCLUIDO em {fmt_momento(final['momento'])} UTC",
            juntar(linhas_destino), "Exclusão (D) não foi propagada para a tabela analítica.")
        return divs

    # 3) O mesmo pedido aparece mais de uma vez no destino (reporto uma vez só)
    if len(linhas_destino) > 1:
        add("DUPLICADO_NO_DESTINO", "id_pedido", "1 linha",
            f"{len(linhas_destino)} linhas: " + juntar(linhas_destino),
            "O mesmo pedido aparece mais de uma vez: contagens e somas do relatório podem dobrar.")

    # Para comparar os campos, uso a linha do destino mais parecida com a origem,
    # para a duplicação não gerar uma segunda divergência.
    linha = linhas_destino[0]
    for outra in linhas_destino[1:]:
        if contar_diferencas(final, outra) < contar_diferencas(final, linha):
            linha = outra

    # O destino é uma "foto antiga" do pedido? Procuro uma versão anterior do histórico
    # com o mesmo horário e os mesmos dados.
    antiga = None
    for versao in rec["versoes"][:-1]:
        if versao["existe"] and versao["momento"] == linha["momento"] and bate(versao, linha):
            antiga = versao
            break
    obs_antiga = ""
    if antiga is not None:
        obs_antiga = (f"O destino reflete o evento de {fmt_momento(antiga['momento'])} UTC; "
                      f"o último evento é de {fmt_momento(final['momento'])} UTC.")

    # 4) Campo a campo. Quando sei a causa exata, uso o tipo mais específico.
    teve_divergencia_de_campo = False

    if final["status"] != linha["status"]:
        teve_divergencia_de_campo = True
        if antiga is not None:
            add("DESTINO_DESATUALIZADO", "status", final["status"], linha["status"], obs_antiga)
        else:
            add("STATUS_DIVERGENTE", "status", final["status"], linha["status"])

    if not valores_iguais(final["valor"], linha["valor"]):
        teve_divergencia_de_campo = True
        valor_origem = fmt_valor(final["valor"])
        valor_destino = fmt_valor(linha["valor"])
        if final["valor_veio_vazio"] and linha["valor"] == 0:
            add("VALOR_NULO_GRAVADO_COMO_ZERO", "valor_total", valor_origem, valor_destino,
                "O último evento veio sem valor (só mudou o status); o destino gravou 0,00 "
                "em vez de manter o valor anterior.")
        elif antiga is not None:
            add("DESTINO_DESATUALIZADO", "valor_total", valor_origem, valor_destino, obs_antiga)
        else:
            diferenca = fmt_valor(linha["valor"] - final["valor"])
            add("VALOR_DIVERGENTE", "valor_total", valor_origem, valor_destino,
                f"Diferença de {diferenca}; não corresponde a nenhum evento do log.")

    if final["id_cliente"] != linha["id_cliente"]:
        teve_divergencia_de_campo = True
        add("CLIENTE_DIVERGENTE", "id_cliente", final["id_cliente"], linha["id_cliente"],
            "O cliente nunca teve esse id no log deste pedido.")

    # 5) Se nenhum campo divergiu, confiro só a data (não mexe no dinheiro)
    if not teve_divergencia_de_campo and linha["momento"] != final["momento"]:
        data_de_algum_evento = False
        for versao in rec["versoes"]:
            if versao["momento"] == linha["momento"]:
                data_de_algum_evento = True
        if data_de_algum_evento:
            obs = "Dados corretos, mas o destino guarda a data de um evento anterior com os mesmos valores."
        else:
            obs = "Dados corretos, mas a data do destino não corresponde a nenhum evento do log."
        add("DATA_ATUALIZACAO_DIVERGENTE", "atualizado_em", fmt_momento(final["momento"]) + " UTC",
            fmt_momento(linha["momento"]), obs)

    return divs


# ==================================================================== PARTE 4: faturamento

# Quanto o pedido fatura segundo o log. Devolve (valor adotado, mínimo, máximo).
# No empate, adoto o candidato que bate com o destino (não acuso erro sem prova),
# e o mínimo e o máximo mostram quanto o empate pode mudar o número.
def faturamento_real_pedido(rec, linhas_destino):
    if rec is None:
        return ZERO, ZERO, ZERO

    valores = []
    for c in rec["candidatos"]:
        if c["existe"] and c["status"] in STATUS_FATURADOS and c["valor"] is not None:
            valores.append(c["valor"])
        else:
            valores.append(ZERO)

    adotado = valores[-1]
    for i in range(len(rec["candidatos"])):
        candidato_bate = False
        for linha in linhas_destino:
            if bate(rec["candidatos"][i], linha):
                candidato_bate = True
        if candidato_bate:
            adotado = valores[i]
            break
    return adotado, min(valores), max(valores)


# Soma como o relatório somaria: todas as linhas, inclusive as duplicadas.
# status_exato=True simula um relatório que filtra pelo texto exato e perde ' PAGO' ou 'pago'.
def faturamento_destino_pedido(linhas_destino, status_exato=False):
    total = ZERO
    for linha in linhas_destino:
        if status_exato:
            status = linha["status_bruto"]
        else:
            status = linha["status"]
        if status in STATUS_FATURADOS and linha["valor"] is not None:
            total += linha["valor"]
    return total


# ==================================================================== PARTE 5: juntar tudo

def main():
    eventos, n_dup_origem = carregar_origem()
    destino = carregar_destino()

    reconstruidos = {}
    for id_pedido in eventos:
        reconstruidos[id_pedido] = reconstruir(eventos[id_pedido])

    # todos os pedidos que aparecem em pelo menos um dos lados
    todos = sorted(set(reconstruidos) | set(destino))

    # Confiro o fuso: nas linhas que batem, quanto o horário do destino difere do horário
    # LOCAL (-03:00) da origem? Se der +3h, o destino está em UTC.
    diferencas_horas = {}
    for id_pedido in reconstruidos:
        final = reconstruidos[id_pedido]["final"]
        for linha in destino.get(id_pedido, []):
            if final["existe"] and bate(final, linha):
                horas = (linha["momento"] - final["momento"]).total_seconds() / 3600 + 3
                diferencas_horas[horas] = diferencas_horas.get(horas, 0) + 1
    print("Destino menos horário local da origem (horas -> nº de linhas):",
          dict(sorted(diferencas_horas.items(), key=lambda item: -item[1])))
    print("  -> +3h na quase totalidade: o destino grava em UTC; não é divergência.")

    # Comparo pedido a pedido e ordeno do tipo mais grave para o menos grave
    divergencias = []
    for id_pedido in todos:
        divergencias.extend(comparar(id_pedido, reconstruidos.get(id_pedido), destino.get(id_pedido, [])))
    divergencias.sort(key=lambda d: (TIPOS.index(d["tipo_divergencia"]), d["id_pedido"]))

    # utf-8-sig faz o Excel abrir os acentos corretamente
    with open(ARQ_RELATORIO, "w", encoding="utf-8-sig", newline="") as arquivo:
        escritor = csv.DictWriter(arquivo, fieldnames=["id_pedido", "tipo_divergencia", "campo",
                                                       "valor_origem", "valor_destino", "observacao"])
        escritor.writeheader()
        escritor.writerows(divergencias)

    with open(ARQ_ESTADO, "w", encoding="utf-8-sig", newline="") as arquivo:
        escritor = csv.writer(arquivo)
        escritor.writerow(["id_pedido", "existe", "id_cliente", "status", "valor_total",
                           "atualizado_em_utc", "empate_no_ultimo_evento", "captura_sem_insert"])
        for id_pedido in sorted(reconstruidos):
            rec = reconstruidos[id_pedido]
            e = rec["final"]
            existe = "SIM" if e["existe"] else "NAO (excluido)"
            empate = "SIM" if len(rec["candidatos"]) > 1 else ""
            sem_insert = "" if rec["teve_insert"] else "SIM"
            escritor.writerow([id_pedido, existe, e.get("id_cliente", ""), e.get("status", ""),
                               fmt_valor(e.get("valor")), fmt_momento(e["momento"]), empate, sem_insert])

    # ---------------------------------------------------------------- resumo no terminal
    total_eventos = n_dup_origem
    for lista in eventos.values():
        total_eventos += len(lista)
    ativos = 0
    for rec in reconstruidos.values():
        if rec["final"]["existe"]:
            ativos += 1
    total_linhas_destino = 0
    for lista in destino.values():
        total_linhas_destino += len(lista)

    print(f"\nEventos lidos: {total_eventos} ({n_dup_origem} duplicados descartados)")
    print(f"Pedidos no log: {len(reconstruidos)} | ativos hoje: {ativos} | excluídos: {len(reconstruidos) - ativos}")
    print(f"Linhas no destino: {total_linhas_destino} | pedidos distintos: {len(destino)}")

    # quais pedidos caíram em cada tipo (um pedido pode ter mais de uma linha no relatório)
    pedidos_por_tipo = {}
    for tipo in TIPOS:
        pedidos_por_tipo[tipo] = set()
    for d in divergencias:
        pedidos_por_tipo[d["tipo_divergencia"]].add(d["id_pedido"])

    print("\nPedidos por tipo de divergência:")
    for tipo in TIPOS:
        ids = sorted(pedidos_por_tipo[tipo])
        if len(ids) > 0:
            print(f"  {tipo:<40} {len(ids):>3}  {', '.join(ids)}")

    # Data errada e empate não mudam os números do relatório, então conto à parte
    afetam_numeros = set()
    for tipo in TIPOS:
        if tipo not in ("DATA_ATUALIZACAO_DIVERGENTE", "INCONCLUSIVO_EMPATE_NA_ORIGEM"):
            afetam_numeros = afetam_numeros | pedidos_por_tipo[tipo]
    so_data = pedidos_por_tipo["DATA_ATUALIZACAO_DIVERGENTE"] - afetam_numeros
    inconclusivos = pedidos_por_tipo["INCONCLUSIVO_EMPATE_NA_ORIGEM"]
    print(f"\nPedidos com divergência que afeta status/valor/cliente/existência: {len(afetam_numeros)} de {len(todos)}")
    print(f"Pedidos só com data de atualização divergente: {len(so_data)}")
    print(f"Pedidos inconclusivos (empate na origem): {len(inconclusivos)}")

    # Faturamento pedido a pedido. A diferença de cada pedido vai para o tipo mais grave dele
    # (o primeiro que aparece, porque a lista já está ordenada por gravidade).
    tipo_principal = {}
    for d in divergencias:
        if d["id_pedido"] not in tipo_principal:
            tipo_principal[d["id_pedido"]] = d["tipo_divergencia"]

    real = ZERO
    real_min = ZERO
    real_max = ZERO
    no_destino = ZERO
    no_destino_exato = ZERO
    a_mais = {}                 # tipo -> quanto o destino tem a mais
    a_menos = {}                # tipo -> quanto o destino tem a menos
    arredondamento = ZERO       # diferenças de centavo, dentro da tolerância
    for id_pedido in todos:
        linhas = destino.get(id_pedido, [])
        r, r_min, r_max = faturamento_real_pedido(reconstruidos.get(id_pedido), linhas)
        d = faturamento_destino_pedido(linhas)
        real += r
        real_min += r_min
        real_max += r_max
        no_destino += d
        no_destino_exato += faturamento_destino_pedido(linhas, status_exato=True)

        if d != r:
            if id_pedido in tipo_principal:
                tipo = tipo_principal[id_pedido]
                if tipo not in a_mais:
                    a_mais[tipo] = ZERO
                    a_menos[tipo] = ZERO
                if d > r:
                    a_mais[tipo] += d - r
                else:
                    a_menos[tipo] += d - r
            else:
                arredondamento += d - r

    print(f"\nFaturamento real (log):              R$ {real:>12,.2f}  "
          f"(faixa possível pelos empates: {real_min:,.2f} a {real_max:,.2f})")
    print(f"Faturamento no destino:              R$ {no_destino:>12,.2f}  -> diferença {no_destino - real:+,.2f}")
    print(f"Destino filtrando status exato:      R$ {no_destino_exato:>12,.2f}  "
          f"-> diferença {no_destino_exato - real:+,.2f}")
    print("\nDe onde vem a diferença (destino - real), por tipo:")
    for tipo in TIPOS:
        if tipo in a_mais:
            print(f"  {tipo:<40} a mais {a_mais[tipo]:>10,.2f} | a menos {a_menos[tipo]:>10,.2f}")
    print(f"  {'arredondamento (dentro da tolerância)':<40} {arredondamento:+,.2f}")
    print(f"\nArquivos gerados: {ARQ_RELATORIO.name}, {ARQ_ESTADO.name}")


if __name__ == "__main__":
    main()
