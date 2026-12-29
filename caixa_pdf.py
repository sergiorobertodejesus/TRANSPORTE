from io import BytesIO
from datetime import date
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
    PageBreak
)


AZUL = colors.HexColor("#153B50")
VERDE = colors.HexColor("#166534")
VERMELHO = colors.HexColor("#B91C1C")
CLARO = colors.HexColor("#F1F5F9")
TEXTO = colors.HexColor("#334155")
BRANCO = colors.white

AREA = 510


def moeda(centavos):
    sinal = "-" if centavos < 0 else ""
    inteiro, fracao = divmod(abs(centavos), 100)
    inteiro = f"{inteiro:,}".replace(",", ".")
    return f"{sinal}R$ {inteiro},{fracao:02d}"


def data_br(valor):
    return date.fromisoformat(valor).strftime("%d/%m/%Y")


def paragrafo(
    texto, tamanho=10, cor=TEXTO,
    negrito=False, alinhamento=0,
    manter=False
):
    estilo = ParagraphStyle(
        "CaixaPDF",
        fontName=(
            "Helvetica-Bold" if negrito else "Helvetica"
        ),
        fontSize=tamanho,
        leading=tamanho * 1.25,
        textColor=cor,
        alignment=alinhamento,
        keepWithNext=manter
    )

    return Paragraph(escape(str(texto)), estilo)


def titulo(texto):
    return paragrafo(
        texto, 15, AZUL, True, manter=True
    )


def nota(texto):
    return paragrafo(texto, 9, TEXTO)


def indicador(rotulo, valor, cor=AZUL, fundo=CLARO):
    cor_rotulo = BRANCO if fundo == AZUL else TEXTO

    return [
        paragrafo(rotulo, 10, cor_rotulo),
        Spacer(1, 5),
        paragrafo(moeda(valor), 17, cor, True)
    ]


def painel_indicadores(itens, larguras):
    t = Table(
        [[item[0] for item in itens]],
        colWidths=larguras
    )

    comandos = [
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 12),
        ("RIGHTPADDING", (0, 0), (-1, -1), 12),
        ("TOPPADDING", (0, 0), (-1, -1), 12),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 12),
        ("BOX", (0, 0), (-1, -1), 1, BRANCO),
        ("INNERGRID", (0, 0), (-1, -1), 4, BRANCO)
    ]

    for i, (_, fundo) in enumerate(itens):
        comandos.append(
            ("BACKGROUND", (i, 0), (i, 0), fundo)
        )

    t.setStyle(TableStyle(comandos))
    return t


def tabela(cabecalhos, registros, larguras, monetarias=()):

    if not registros:
        return nota("Nenhuma movimentação neste período.")

    linhas = [[
        paragrafo(
            campo, 9, BRANCO, True,
            alinhamento=2 if i in monetarias else 0
        )
        for i, campo in enumerate(cabecalhos)
    ]]

    for registro in registros:
        linha = []

        for i, valor in enumerate(registro):
            if i in monetarias:
                linha.append(
                    paragrafo(
                        moeda(valor),
                        9,
                        VERMELHO if valor < 0 else TEXTO,
                        alinhamento=2
                    )
                )
            else:
                linha.append(paragrafo(valor, 9))

        linhas.append(linha)

    t = Table(
        linhas,
        colWidths=larguras,
        repeatRows=1,
        hAlign="CENTER"
    )

    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), AZUL),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1),
         [CLARO, BRANCO]),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LINEBELOW", (0, -1), (-1, -1), 0.5, CLARO)
    ]))

    return t


def secao(historia, nome):
    historia.extend([
        titulo(nome),
        Spacer(1, 8)
    ])


def gerar_pdf_caixa(relatorio):

    arquivo = BytesIO()

    documento = SimpleDocTemplate(
        arquivo,
        pagesize=A4,
        leftMargin=32,
        rightMargin=32,
        topMargin=35,
        bottomMargin=42,
        title="ER Transporte - Relatório executivo do caixa",
        author="ER Transporte"
    )

    referencia = (
        f"{data_br(relatorio['inicio'])} a "
        f"{data_br(relatorio['fim'])}"
    )

    r = relatorio["resumo"]

    historia = [
        paragrafo("ER TRANSPORTE", 23, AZUL, True),
        paragrafo("Relatório executivo do caixa", 15, AZUL),
        Spacer(1, 5),
        nota(f"Período: {referencia}"),
        Spacer(1, 12)
    ]

    # PRIMEIRA SEÇÃO: RESUMO EXECUTIVO

    historia.append(
        painel_indicadores([
            (
                indicador(
                    "Saldo inicial",
                    r["saldo_inicial_centavos"]
                ),
                CLARO
            ),
            (
                indicador(
                    "Entradas líquidas",
                    r["entradas_liquidas_centavos"],
                    VERDE
                ),
                CLARO
            ),
            (
                indicador(
                    "Saídas líquidas",
                    r["saidas_liquidas_centavos"],
                    VERMELHO
                ),
                CLARO
            )
        ], [170, 170, 170])
    )

    historia.append(Spacer(1, 6))

    historia.append(
        painel_indicadores([
            (
                indicador(
                    "Movimento líquido",
                    r["resultado_liquido_centavos"],
                    VERDE if r["resultado_liquido_centavos"] >= 0
                    else VERMELHO
                ),
                CLARO
            ),
            (
                indicador(
                    "Saldo final calculado",
                    r["saldo_final_centavos"],
                    BRANCO,
                    AZUL
                ),
                AZUL
            )
        ], [255, 255])
    )

    historia.append(Spacer(1, 18))

    secao(historia, "Movimentações financeiras")

    historia.append(tabela(
        ["Tipo", "Registrado", "Estornado", "Líquido"],
        [
            [
                "Entradas",
                r["entradas_brutas_centavos"],
                r["estornos_entradas_centavos"],
                r["entradas_liquidas_centavos"]
            ],
            [
                "Saídas",
                r["saidas_brutas_centavos"],
                r["estornos_saidas_centavos"],
                r["saidas_liquidas_centavos"]
            ],
            [
                "Transferências internas",
                r["transferencias_brutas_centavos"],
                r["estornos_transferencias_centavos"],
                r["transferencias_liquidas_centavos"]
            ]
        ],
        [180, 110, 110, 110],
        monetarias=(1, 2, 3)
    ))

    historia.extend([
        Spacer(1, 7),
        nota(
            "Transferências internas não alteram o saldo "
            "consolidado. Estornos são considerados na "
            "data em que foram registrados."
        ),
        Spacer(1, 18)
    ])

    secao(historia, "Saldos por conta")

    historia.append(tabela(
        [
            "Conta", "Saldo inicial", "Créditos",
            "Débitos", "Saldo final"
        ],
        [
            [
                c["nome"],
                c["saldo_inicial_centavos"],
                c["creditos_centavos"],
                c["debitos_centavos"],
                c["saldo_calculado_centavos"]
            ]
            for c in relatorio["contas"]
        ],
        [130, 95, 95, 95, 95],
        monetarias=(1, 2, 3, 4)
    ))

    historia.extend([
        Spacer(1, 14),
        nota(
            f"Movimentações registradas: "
            f"{r['quantidade_movimentacoes']} | "
            f"Estornos: {r['quantidade_estornos']}"
        ),
        Spacer(1, 6),
        nota(
            "Os valores representam o fluxo registrado "
            "no caixa, e não o lucro contábil da empresa."
        ),
        PageBreak()
    ])

    # SEGUNDA SEÇÃO: CATEGORIAS E EVOLUÇÃO

    secao(historia, "Movimentações por categoria")

    tipos = {
        "ENTRADA": ("Entrada", "entradas"),
        "SAIDA": ("Saída", "saidas"),
        "TRANSFERENCIA": (
            "Transferência", "transferencias"
        )
    }

    categorias = []

    for c in relatorio["categorias"]:
        nome, campo = tipos[c["tipo"]]

        categorias.append([
            c["nome"],
            nome,
            c[f"{campo}_brutas_centavos"],
            c[f"estornos_{campo}_centavos"],
            c[f"{campo}_liquidas_centavos"]
        ])

    historia.append(tabela(
        [
            "Categoria", "Tipo", "Registrado",
            "Estornado", "Líquido"
        ],
        categorias,
        [155, 85, 90, 90, 90],
        monetarias=(2, 3, 4)
    ))

    historia.append(Spacer(1, 20))

    secao(historia, "Evolução financeira")

    registros = []

    for p in relatorio["periodos"]:

        periodo = data_br(p["inicio"])

        if p["inicio"] != p["fim"]:
            periodo += f" a {data_br(p['fim'])}"

        registros.append([
            periodo,
            p["saldo_inicial_centavos"],
            p["entradas_liquidas_centavos"],
            p["saidas_liquidas_centavos"],
            p["resultado_liquido_centavos"],
            p["saldo_final_centavos"]
        ])

    historia.append(tabela(
        [
            "Período", "Saldo inicial", "Entradas",
            "Saídas", "Mov. líquido", "Saldo final"
        ],
        registros,
        [105, 81, 81, 81, 81, 81],
        monetarias=(1, 2, 3, 4, 5)
    ))

    historia.extend([
        Spacer(1, 8),
        nota("Entradas e saídas apresentadas após estornos."),
        PageBreak()
    ])

    # TERCEIRA SEÇÃO: VEÍCULOS E MOTORISTAS

    for nome, chave in (
        ("Movimentações por veículo", "veiculos"),
        ("Movimentações por motorista", "motoristas")
    ):

        secao(historia, nome)

        historia.append(tabela(
            [
                "Identificação", "Entradas", "Saídas",
                "Transferências", "Mov. líquido"
            ],
            [
                [
                    item["nome"],
                    item["entradas_liquidas_centavos"],
                    item["saidas_liquidas_centavos"],
                    item["transferencias_liquidas_centavos"],
                    item["resultado_liquido_centavos"]
                ]
                for item in relatorio[chave]
            ],
            [150, 90, 90, 90, 90],
            monetarias=(1, 2, 3, 4)
        ))

        historia.append(Spacer(1, 18))

    historia.append(nota(
        "Os agrupamentos por veículo e motorista são "
        "visões independentes das mesmas movimentações "
        "e não devem ser somados entre si."
    ))

    def rodape(canvas, doc):
        largura, _ = A4

        canvas.saveState()
        canvas.setStrokeColor(CLARO)
        canvas.line(32, 34, largura - 32, 34)

        canvas.setFillColor(TEXTO)
        canvas.setFont("Helvetica", 8)

        canvas.drawString(
            32, 21, f"ER Transporte | {referencia}"
        )

        canvas.drawRightString(
            largura - 32,
            21,
            f"Página {doc.page}"
        )

        canvas.restoreState()

    documento.build(
        historia,
        onFirstPage=rodape,
        onLaterPages=rodape
    )

    arquivo.seek(0)
    return arquivo
