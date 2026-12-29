import unittest

import test_caixa_relatorio

from openpyxl import load_workbook
from caixa_excel import gerar_excel_caixa


class TestCaixaExcel(unittest.TestCase):

    def setUp(self):

        self.ambiente = (
            test_caixa_relatorio.TestCaixaRelatorio()
        )

        self.ambiente.setUp()

        self.addCleanup(self.ambiente.doCleanups)

        self.db = self.ambiente.db

    def abrir_excel(self):

        relatorio = self.ambiente.relatorio()

        arquivo = gerar_excel_caixa(relatorio)

        self.addCleanup(arquivo.close)

        workbook = load_workbook(arquivo)

        self.addCleanup(workbook.close)

        return workbook

    def test_excel_abas_e_formatos(self):

        wb = self.abrir_excel()

        self.assertEqual(
            wb.sheetnames,
            [
                "Resumo",
                "Contas",
                "Períodos",
                "Categorias",
                "Veículos",
                "Motoristas"
            ]
        )

        resumo = wb["Resumo"]

        self.assertEqual(resumo["B4"].value, 1200)
        self.assertEqual(resumo["B4"].data_type, "n")

        self.assertIn(
            "R$", resumo["B4"].number_format
        )

        periodos = wb["Períodos"]

        self.assertTrue(periodos["A4"].is_date)

        self.assertEqual(
            periodos["A4"].value.date().isoformat(),
            "2025-01-06"
        )

        self.assertEqual(
            periodos.freeze_panes, "A4"
        )

    def test_excel_valores_conferem(self):

        lancar = self.ambiente.lancar

        lancar(
            "ENTRADA", 100000, "2025-01-06",
            categoria_id=self.ambiente.categoria_id(
                "RECEBIMENTO_UBER"
            )
        )

        lancar(
            "SAIDA", 30000, "2025-01-07",
            categoria_id=self.ambiente.categoria_id(
                "MANUTENCAO"
            )
        )

        original = lancar(
            "SAIDA", 10000, "2025-01-07",
            categoria_id=self.ambiente.categoria_id(
                "RECARGA_ELETRICA"
            )
        )

        self.ambiente.estornar(
            original, "2025-01-08"
        )

        lancar(
            "TRANSFERENCIA", 10000, "2025-01-08",
            categoria_id=self.ambiente.categoria_id(
                "TRANSFERENCIA_INTERNA"
            )
        )

        wb = self.abrir_excel()

        valores = {
            linha[0]: linha[1]
            for linha in wb["Resumo"].iter_rows(
                min_row=4,
                values_only=True
            )
        }

        self.assertEqual(
            valores["Entradas líquidas"], 1000
        )

        self.assertEqual(
            valores["Saídas registradas"], 400
        )

        self.assertEqual(
            valores["Estornos de saídas"], 100
        )

        self.assertEqual(
            valores["Saídas líquidas"], 300
        )

        self.assertEqual(
            valores["Transferências líquidas"], 100
        )

        self.assertEqual(
            valores["Movimento líquido"], 700
        )

        self.assertEqual(
            valores["Saldo final calculado"], 1900
        )

        saldo_contas = sum(
            linha[4]
            for linha in wb["Contas"].iter_rows(
                min_row=4,
                values_only=True
            )
        )

        self.assertEqual(saldo_contas, 1900)

        categorias = {
            linha[0]: linha[6]
            for linha in wb["Categorias"].iter_rows(
                min_row=4,
                values_only=True
            )
        }

        self.assertEqual(
            categorias["Manutenção"], 300
        )

        self.assertEqual(
            categorias["Recarga elétrica"], 0
        )

    def test_excel_preserva_textos_como_texto(self):

        with self.db:

            veiculo = self.db.execute("""
                INSERT INTO veiculos (nome)
                VALUES ('=1+1')
            """).lastrowid

            motorista = self.db.execute("""
                INSERT INTO motoristas (nome)
                VALUES ('=2+2')
            """).lastrowid

        self.ambiente.lancar(
            "ENTRADA", 1000, "2025-01-06",
            categoria="=3+3",
            veiculo_id=veiculo,
            motorista_id=motorista
        )

        wb = self.abrir_excel()

        for aba, valor in (
            ("Veículos", "=1+1"),
            ("Motoristas", "=2+2"),
            ("Categorias", "=3+3")
        ):

            celula = wb[aba]["A4"]

            self.assertEqual(celula.value, valor)
            self.assertEqual(celula.data_type, "s")
