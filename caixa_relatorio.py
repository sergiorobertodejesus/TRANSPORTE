from datetime import date, timedelta

from caixa_servico import consultar_conciliacao


CAMPOS = {
    "ENTRADA": (
        "entradas_brutas_centavos",
        "estornos_entradas_centavos"
    ),

    "SAIDA": (
        "saidas_brutas_centavos",
        "estornos_saidas_centavos"
    ),

    "TRANSFERENCIA": (
        "transferencias_brutas_centavos",
        "estornos_transferencias_centavos"
    )
}


def novo_total(**campos):
    return {
        **campos,

        "entradas_brutas_centavos": 0,
        "estornos_entradas_centavos": 0,

        "saidas_brutas_centavos": 0,
        "estornos_saidas_centavos": 0,

        "transferencias_brutas_centavos": 0,
        "estornos_transferencias_centavos": 0,

        "quantidade_movimentacoes": 0,
        "quantidade_estornos": 0
    }


def acumular(total, tipo_base, estorno, valor):

    if tipo_base not in CAMPOS:
        raise ValueError(
            "Movimentação financeira inconsistente."
        )

    campo = CAMPOS[tipo_base][1 if estorno else 0]

    total[campo] += valor

    total["quantidade_movimentacoes"] += 1

    if estorno:
        total["quantidade_estornos"] += 1


def finalizar(total):

    total["entradas_liquidas_centavos"] = (
        total["entradas_brutas_centavos"]
        - total["estornos_entradas_centavos"]
    )

    total["saidas_liquidas_centavos"] = (
        total["saidas_brutas_centavos"]
        - total["estornos_saidas_centavos"]
    )

    total["transferencias_liquidas_centavos"] = (
        total["transferencias_brutas_centavos"]
        - total["estornos_transferencias_centavos"]
    )

    total["resultado_liquido_centavos"] = (
        total["entradas_liquidas_centavos"]
        - total["saidas_liquidas_centavos"]
    )

    return total


def chave_periodo(dia, agrupamento):

    if agrupamento == "semana":
        return dia - timedelta(days=dia.weekday())

    if agrupamento == "mes":
        return dia.replace(day=1)

    return dia


def preparar_periodos(inicio, fim, agrupamento):

    periodos = {}
    dia = inicio

    while dia <= fim:

        chave = chave_periodo(dia, agrupamento)

        if chave not in periodos:
            periodos[chave] = novo_total(
                inicio=dia.isoformat(),
                fim=dia.isoformat()
            )
        else:
            periodos[chave]["fim"] = dia.isoformat()

        if dia == fim:
            break

        dia += timedelta(days=1)

    return periodos


def calcular_relatorio(db, inicio, fim, agrupamento):

    contas = consultar_conciliacao(
        db,
        inicio=inicio.isoformat(),
        fim=fim.isoformat()
    )

    resumo = novo_total()

    periodos = preparar_periodos(
        inicio, fim, agrupamento
    )

    categorias = {}
    veiculos = {}
    motoristas = {}

    cursor = db.execute("""
        SELECT
            m.data_movimento,
            m.tipo,

            CASE
                WHEN m.tipo = 'ESTORNO'
                    THEN original.tipo
                ELSE m.tipo
            END AS tipo_base,

            m.valor_centavos,
            m.categoria_id,
            COALESCE(c.nome, m.categoria),
            c.codigo,

            m.veiculo_id,
            v.nome,

            m.motorista_id,
            motorista.nome

        FROM caixa_movimentacoes m

        LEFT JOIN caixa_movimentacoes original
            ON original.id = m.estorno_de_id

        LEFT JOIN caixa_categorias c
            ON c.id = m.categoria_id

        LEFT JOIN veiculos v
            ON v.id = m.veiculo_id

        LEFT JOIN motoristas motorista
            ON motorista.id = m.motorista_id

        WHERE m.data_movimento BETWEEN ? AND ?
          AND m.tipo <> 'SALDO_INICIAL'

        ORDER BY m.data_movimento, m.id

    """, (inicio.isoformat(), fim.isoformat()))

    for linha in cursor:

        (
            data_movimento,
            tipo,
            tipo_base,
            valor,
            categoria_id,
            categoria_nome,
            categoria_codigo,
            veiculo_id,
            veiculo_nome,
            motorista_id,
            motorista_nome
        ) = linha

        estorno = tipo == "ESTORNO"

        dia = date.fromisoformat(data_movimento)

        chave = chave_periodo(dia, agrupamento)

        categoria_chave = (
            tipo_base,
            categoria_id,
            categoria_nome if categoria_id is None else None
        )

        categoria = categorias.setdefault(
            categoria_chave,

            novo_total(
                categoria_id=categoria_id,
                codigo=categoria_codigo,
                nome=categoria_nome,
                tipo=tipo_base,
                legado=categoria_id is None
            )
        )

        veiculo = veiculos.setdefault(
            veiculo_id,

            novo_total(
                id=veiculo_id,
                nome=veiculo_nome or "Sem vínculo"
            )
        )

        motorista = motoristas.setdefault(
            motorista_id,

            novo_total(
                id=motorista_id,
                nome=motorista_nome or "Sem vínculo"
            )
        )

        for total in (
            resumo,
            periodos[chave],
            categoria,
            veiculo,
            motorista
        ):
            acumular(
                total,
                tipo_base,
                estorno,
                valor
            )

    finalizar(resumo)

    resumo["saldo_inicial_centavos"] = sum(
        c["saldo_inicial_centavos"] for c in contas
    )

    resumo["saldo_final_centavos"] = sum(
        c["saldo_calculado_centavos"] for c in contas
    )

    if (
        resumo["saldo_inicial_centavos"]
        + resumo["resultado_liquido_centavos"]
        != resumo["saldo_final_centavos"]
    ):
        raise ValueError(
            "O resultado do relatório não confere com os saldos."
        )

    saldo = resumo["saldo_inicial_centavos"]

    for periodo in periodos.values():

        finalizar(periodo)

        periodo["saldo_inicial_centavos"] = saldo

        saldo += periodo["resultado_liquido_centavos"]

        periodo["saldo_final_centavos"] = saldo

    return {
        "inicio": inicio.isoformat(),
        "fim": fim.isoformat(),
        "agrupamento": agrupamento,

        "resumo": resumo,

        "contas": contas,

        "periodos": list(periodos.values()),

        "categorias": sorted(
            [finalizar(c) for c in categorias.values()],
            key=lambda c: (
                c["tipo"],
                c["nome"].casefold()
            )
        ),

        "veiculos": sorted(
            [finalizar(v) for v in veiculos.values()],
            key=lambda v: (
                v["id"] is None,
                v["nome"].casefold()
            )
        ),

        "motoristas": sorted(
            [finalizar(m) for m in motoristas.values()],
            key=lambda m: (
                m["id"] is None,
                m["nome"].casefold()
            )
        )
    }


def consultar_relatorio_caixa(
    db, *,
    inicio,
    fim,
    agrupamento="dia"
):

    if agrupamento not in ("dia", "semana", "mes"):
        raise ValueError("Agrupamento inválido.")

    try:
        data_inicio = date.fromisoformat(inicio)
        data_fim = date.fromisoformat(fim)

    except (ValueError, TypeError):
        raise ValueError("Informe datas válidas.")

    if (
        data_inicio.isoformat() != inicio
        or data_fim.isoformat() != fim
    ):
        raise ValueError("Formato de data inválido.")

    if data_inicio > data_fim:
        raise ValueError("Período inválido.")

    if (data_fim - data_inicio).days > 365:
        raise ValueError(
            "Selecione um período de até 366 dias."
        )

    if db.in_transaction:

        return calcular_relatorio(
            db, data_inicio, data_fim, agrupamento
        )

    with db:

        db.execute("BEGIN")

        return calcular_relatorio(
            db, data_inicio, data_fim, agrupamento
        )
