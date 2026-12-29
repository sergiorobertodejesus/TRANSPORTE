from io import BytesIO
from datetime import date
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.styles import (
    Font,
    PatternFill,
    Alignment
)
from openpyxl.utils import get_column_letter


AZUL = "153B50"
CLARO = "F1F5F9"

FORMATO_MOEDA = '"R$" #,##0.00;[Red]-"R$" #,##0.00'


def escrever_linha(
    aba, linha, valores, *,
    moedas=(), datas=()
):

    for coluna, valor in enumerate(valores, start=1):

        celula = aba.cell(linha, coluna)

        if coluna in moedas:

            celula.value = Decimal(valor) / Decimal(100)
            celula.number_format = FORMATO_MOEDA

        elif coluna in datas:

            celula.value = date.fromisoformat(valor)
            celula.number_format = "dd/mm/yyyy"

        else:

            celula.value = valor

            if isinstance(valor, str):
                celula.data_type = "s"

        celula.alignment = Alignment(
            vertical="center",
            wrap_text=True
        )

        if linha % 2 == 0 and linha >= 4:
            celula.fill = PatternFill(
                "solid", fgColor=CLARO
            )


def configurar_aba(
    aba, titulo, cabecalhos, larguras, relatorio
):

    ultima = get_column_letter(len(cabecalhos))

    aba.merge_cells(f"A1:{ultima}1")

    celula = aba["A1"]
    celula.value = f"ER TRANSPORTE — {titulo}"

    celula.fill = PatternFill("solid", fgColor=AZUL)
    celula.font = Font(
        color="FFFFFF",
        bold=True,
        size=15
    )

    celula.alignment = Alignment(
        vertical="center"
    )

    aba.row_dimensions[1].height = 30

    aba.merge_cells(f"A2:{ultima}2")

    inicio = date.fromisoformat(
        relatorio["inicio"]
    ).strftime("%d/%m/%Y")

    fim = date.fromisoformat(
        relatorio["fim"]
    ).strftime("%d/%m/%Y")

    aba["A2"] = f"Período: {inicio} a {fim}"

    escrever_linha(aba, 3, cabecalhos)

    for celula in aba[3]:

        celula.fill = PatternFill(
            "solid", fgColor=AZUL
        )

        celula.font = Font(
            color="FFFFFF",
            bold=True
        )

    aba.row_dimensions[3].height = 30

    for coluna, largura in enumerate(
        larguras, start=1
    ):
        aba.column_dimensions[
            get_column_letter(coluna)
        ].width = largura

    aba.freeze_panes = "A4"

    aba.sheet_view.showGridLines = False


def finalizar_aba(aba):
    ultima = get_column_letter(aba.max_column)

    if aba.max_row > 3:

        aba.auto_filter.ref = (
            f"A3:{ultima}{aba.max_row}"
        )


def gerar_excel_caixa(relatorio):

    wb = Workbook()

    resumo = wb.active
    resumo.title = "Resumo"

    r = relatorio["resumo"]

    configurar_aba(
        resumo,
        "Resumo financeiro",
        ["Indicador", "Valor", "Observação"],
        [35, 22, 65],
        relatorio
    )

    indicadores = [
        (
            "Saldo inicial",
            r["saldo_inicial_centavos"],
            "Saldo registrado antes do período."
        ),
        (
            "Entradas registradas",
            r["entradas_brutas_centavos"],
            ""
        ),
        (
            "Estornos de entradas",
            r["estornos_entradas_centavos"],
            ""
        ),
        (
            "Entradas líquidas",
            r["entradas_liquidas_centavos"],
            ""
        ),
        (
            "Saídas registradas",
            r["saidas_brutas_centavos"],
            ""
        ),
        (
            "Estornos de saídas",
            r["estornos_saidas_centavos"],
            ""
        ),
        (
            "Saídas líquidas",
            r["saidas_liquidas_centavos"],
            ""
        ),
        (
            "Transferências registradas",
            r["transferencias_brutas_centavos"],
            ""
        ),
        (
            "Estornos de transferências",
            r["estornos_transferencias_centavos"],
            ""
        ),
        (
            "Transferências líquidas",
            r["transferencias_liquidas_centavos"],
            "Não alteram o saldo consolidado."
        ),
        (
            "Movimento líquido",
            r["resultado_liquido_centavos"],
            "Não representa lucro contábil."
        ),
        (
            "Saldo final calculado",
            r["saldo_final_centavos"],
            "Saldo apurado pelas movimentações registradas."
        )
    ]

    for linha, registro in enumerate(
        indicadores, start=4
    ):
        escrever_linha(
            resumo, linha, registro, moedas=(2,)
        )

    linha = resumo.max_row + 1

    escrever_linha(
        resumo,
        linha,
        [
            "Quantidade de movimentações",
            r["quantidade_movimentacoes"],
            ""
        ]
    )

    escrever_linha(
        resumo,
        linha + 1,
        [
            "Quantidade de estornos",
            r["quantidade_estornos"],
            ""
        ]
    )

    contas = wb.create_sheet("Contas")

    configurar_aba(
        contas,
        "Saldos por conta",
        [
            "Conta",
            "Saldo inicial",
            "Créditos",
            "Débitos",
            "Saldo final"
        ],
        [30, 22, 22, 22, 22],
        relatorio
    )

    for linha, c in enumerate(
        relatorio["contas"], start=4
    ):
        escrever_linha(
            contas,
            linha,
            [
                c["nome"],
                c["saldo_inicial_centavos"],
                c["creditos_centavos"],
                c["debitos_centavos"],
                c["saldo_calculado_centavos"]
            ],
            moedas=range(2, 6)
        )

    periodos = wb.create_sheet("Períodos")

    configurar_aba(
        periodos,
        "Evolução por período",
        [
            "Início",
            "Fim",
            "Saldo inicial",
            "Entradas registradas",
            "Estornos de entradas",
            "Entradas líquidas",
            "Saídas registradas",
            "Estornos de saídas",
            "Saídas líquidas",
            "Transferências líquidas",
            "Movimento líquido",
            "Saldo final"
        ],
        [15, 15] + [23] * 10,
        relatorio
    )

    for linha, p in enumerate(
        relatorio["periodos"], start=4
    ):
        escrever_linha(
            periodos,
            linha,
            [
                p["inicio"],
                p["fim"],
                p["saldo_inicial_centavos"],
                p["entradas_brutas_centavos"],
                p["estornos_entradas_centavos"],
                p["entradas_liquidas_centavos"],
                p["saidas_brutas_centavos"],
                p["estornos_saidas_centavos"],
                p["saidas_liquidas_centavos"],
                p["transferencias_liquidas_centavos"],
                p["resultado_liquido_centavos"],
                p["saldo_final_centavos"]
            ],
            datas=(1, 2),
            moedas=range(3, 13)
        )

    categorias = wb.create_sheet("Categorias")

    configurar_aba(
        categorias,
        "Movimentações por categoria",
        [
            "Categoria",
            "Tipo",
            "Código",
            "Classificação",
            "Registrado",
            "Estornado",
            "Líquido"
        ],
        [30, 20, 28, 22, 22, 22, 22],
        relatorio
    )

    tipos = {
        "ENTRADA": (
            "Entrada",
            "entradas_brutas_centavos",
            "estornos_entradas_centavos",
            "entradas_liquidas_centavos"
        ),
        "SAIDA": (
            "Saída",
            "saidas_brutas_centavos",
            "estornos_saidas_centavos",
            "saidas_liquidas_centavos"
        ),
        "TRANSFERENCIA": (
            "Transferência",
            "transferencias_brutas_centavos",
            "estornos_transferencias_centavos",
            "transferencias_liquidas_centavos"
        )
    }

    for linha, c in enumerate(
        relatorio["categorias"], start=4
    ):

        nome_tipo, bruto, estorno, liquido = tipos[c["tipo"]]

        escrever_linha(
            categorias,
            linha,
            [
                c["nome"],
                nome_tipo,
                c["codigo"] or "",
                "Sem catálogo" if c["legado"] else "Padronizada",
                c[bruto],
                c[estorno],
                c[liquido]
            ],
            moedas=(5, 6, 7)
        )

    for nome, registros in (
        ("Veículos", relatorio["veiculos"]),
        ("Motoristas", relatorio["motoristas"])
    ):

        aba = wb.create_sheet(nome)

        configurar_aba(
            aba,
            f"Movimentações por {nome.lower()}",
            [
                "Identificação",
                "Entradas líquidas",
                "Saídas líquidas",
                "Transferências líquidas",
                "Movimento líquido",
                "Movimentações",
                "Estornos"
            ],
            [30, 23, 23, 25, 23, 18, 15],
            relatorio
        )

        for linha, registro in enumerate(
            registros, start=4
        ):
            escrever_linha(
                aba,
                linha,
                [
                    registro["nome"],
                    registro["entradas_liquidas_centavos"],
                    registro["saidas_liquidas_centavos"],
                    registro["transferencias_liquidas_centavos"],
                    registro["resultado_liquido_centavos"],
                    registro["quantidade_movimentacoes"],
                    registro["quantidade_estornos"]
                ],
                moedas=(2, 3, 4, 5)
            )

    for aba in wb.worksheets:
        finalizar_aba(aba)

    arquivo = BytesIO()

    wb.save(arquivo)
    wb.close()

    arquivo.seek(0)

    return arquivo
