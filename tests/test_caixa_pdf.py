import re
import unittest
from unittest.mock import patch

import test_caixa_relatorio

from caixa_pdf import gerar_pdf_caixa, moeda


class TestCaixaPDF(unittest.TestCase):

    def setUp(self):
        self.ambiente = (
            test_caixa_relatorio.TestCaixaRelatorio()
        )

        self.ambiente.setUp()
        self.addCleanup(self.ambiente.doCleanups)

    def gerar(self, **filtros):

        relatorio = self.ambiente.relatorio(**filtros)

        with gerar_pdf_caixa(relatorio) as arquivo:
            dados = arquivo.read()

        self.assertTrue(dados.startswith(b"%PDF-"))
        self.assertTrue(dados.rstrip().endswith(b"%%EOF"))

        return dados

    def quantidade_paginas(self, dados):
        return len(re.findall(
            rb"/Type\s*/Page\b", dados
        ))

    def test_formatacao_monetaria(self):

        self.assertEqual(moeda(0), "R$ 0,00")
        self.assertEqual(moeda(123456), "R$ 1.234,56")
        self.assertEqual(moeda(-3000), "-R$ 30,00")

    def test_pdf_sem_movimentacoes(self):

        dados = self.gerar()

        self.assertEqual(
            self.quantidade_paginas(dados), 3
        )

    def test_pdf_com_movimentacoes(self):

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

        with patch("reportlab.rl_config.pageCompression", 0):
            dados = self.gerar()

        self.assertEqual(
            self.quantidade_paginas(dados), 3
        )

        self.assertIn(b"R$ 1.900,00", dados)
        self.assertIn(b"R$ 700,00", dados)
        self.assertIn(b"R$ 300,00", dados)

    def test_pdf_periodo_extenso(self):

        dados = self.gerar(
            inicio="2025-01-06",
            fim="2025-04-05",
            agrupamento="dia"
        )

        self.assertGreater(
            self.quantidade_paginas(dados), 3
        )
