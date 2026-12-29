import unittest

import test_caixa_fechamento

from caixa_servico import (
    registrar_movimentacao,
    registrar_estorno
)

from caixa_relatorio import consultar_relatorio_caixa


class TestCaixaRelatorio(unittest.TestCase):

    def setUp(self):
        ambiente = (
            test_caixa_fechamento.TestCaixaFechamento()
        )

        ambiente.setUp()

        self.addCleanup(ambiente.doCleanups)

        self.db = ambiente.db

    def categoria_id(self, codigo):
        return self.db.execute("""
            SELECT id FROM caixa_categorias
            WHERE codigo = ?
        """, (codigo,)).fetchone()[0]

    def lancar(self, tipo, valor, data, **opcoes):

        dados = {
            "categoria": "Teste",
            "descricao": "Movimentação de teste",
            "administrador_id": 1,

            "origem": (
                "BANCO" if tipo != "ENTRADA" else None
            ),

            "destino": (
                "BANCO" if tipo == "ENTRADA"
                else "ESPECIE" if tipo == "TRANSFERENCIA"
                else None
            )
        }

        dados.update(opcoes)

        with self.db:

            return registrar_movimentacao(
                self.db,
                tipo=tipo,
                valor_centavos=valor,
                data_movimento=data,
                **dados
            )

    def estornar(self, identificador, data):

        with self.db:

            return registrar_estorno(
                self.db,
                movimentacao_id=identificador,
                administrador_id=1,
                motivo="Correção de teste",
                data_movimento=data
            )

    def relatorio(
        self,
        inicio="2025-01-06",
        fim="2025-01-12",
        agrupamento="dia"
    ):
        return consultar_relatorio_caixa(
            self.db,
            inicio=inicio,
            fim=fim,
            agrupamento=agrupamento
        )

    def test_resumo_liquido_e_transferencias(self):

        self.lancar(
            "ENTRADA", 80000, "2025-01-06"
        )

        entrada = self.lancar(
            "ENTRADA", 20000, "2025-01-06"
        )

        self.lancar(
            "SAIDA", 30000, "2025-01-07"
        )

        saida = self.lancar(
            "SAIDA", 10000, "2025-01-07"
        )

        self.lancar(
            "TRANSFERENCIA", 25000, "2025-01-08"
        )

        transferencia = self.lancar(
            "TRANSFERENCIA", 5000, "2025-01-08"
        )

        self.estornar(entrada, "2025-01-09")
        self.estornar(saida, "2025-01-09")
        self.estornar(transferencia, "2025-01-10")

        resumo = self.relatorio()["resumo"]

        self.assertEqual(
            resumo["entradas_brutas_centavos"], 100000
        )

        self.assertEqual(
            resumo["estornos_entradas_centavos"], 20000
        )

        self.assertEqual(
            resumo["entradas_liquidas_centavos"], 80000
        )

        self.assertEqual(
            resumo["saidas_brutas_centavos"], 40000
        )

        self.assertEqual(
            resumo["estornos_saidas_centavos"], 10000
        )

        self.assertEqual(
            resumo["saidas_liquidas_centavos"], 30000
        )

        self.assertEqual(
            resumo["transferencias_liquidas_centavos"],
            25000
        )

        self.assertEqual(
            resumo["resultado_liquido_centavos"], 50000
        )

        self.assertEqual(
            resumo["saldo_inicial_centavos"], 120000
        )

        self.assertEqual(
            resumo["saldo_final_centavos"], 170000
        )

    def test_dias_sem_movimentacao(self):

        self.lancar(
            "ENTRADA", 5000, "2025-01-08"
        )

        dias = self.relatorio()["periodos"]

        self.assertEqual(len(dias), 7)

        self.assertEqual(
            dias[0]["quantidade_movimentacoes"], 0
        )

        self.assertEqual(
            dias[2]["resultado_liquido_centavos"], 5000
        )

        self.assertEqual(
            dias[-1]["saldo_final_centavos"], 125000
        )

    def test_agrupamento_semanal(self):

        self.lancar(
            "ENTRADA", 100, "2025-01-12"
        )

        self.lancar(
            "ENTRADA", 200, "2025-01-13"
        )

        semanas = self.relatorio(
            inicio="2025-01-08",
            fim="2025-01-19",
            agrupamento="semana"
        )["periodos"]

        self.assertEqual(len(semanas), 2)

        self.assertEqual(
            semanas[0]["inicio"], "2025-01-08"
        )

        self.assertEqual(
            semanas[0]["fim"], "2025-01-12"
        )

        self.assertEqual(
            semanas[1]["inicio"], "2025-01-13"
        )

        self.assertEqual(
            semanas[0]["resultado_liquido_centavos"], 100
        )

        self.assertEqual(
            semanas[1]["resultado_liquido_centavos"], 200
        )

    def test_agrupamento_mensal(self):

        self.lancar(
            "ENTRADA", 100, "2025-01-31"
        )

        self.lancar(
            "ENTRADA", 200, "2025-02-01"
        )

        meses = self.relatorio(
            inicio="2025-01-30",
            fim="2025-02-02",
            agrupamento="mes"
        )["periodos"]

        self.assertEqual(len(meses), 2)

        self.assertEqual(
            meses[0]["fim"], "2025-01-31"
        )

        self.assertEqual(
            meses[1]["inicio"], "2025-02-01"
        )

        self.assertEqual(
            meses[0]["resultado_liquido_centavos"], 100
        )

        self.assertEqual(
            meses[1]["resultado_liquido_centavos"], 200
        )

    def test_categorias_padronizadas_e_legadas(self):

        categoria_id = self.categoria_id(
            "RECEBIMENTO_UBER"
        )

        original = self.lancar(
            "ENTRADA", 1000, "2025-01-06",
            categoria_id=categoria_id
        )

        self.lancar(
            "ENTRADA", 2000, "2025-01-07",
            categoria_id=categoria_id
        )

        self.lancar(
            "ENTRADA", 300, "2025-01-07",
            categoria="Recebimento Uber"
        )

        self.estornar(original, "2025-01-08")

        categorias = self.relatorio()["categorias"]

        self.assertEqual(len(categorias), 2)

        padronizada = next(
            c for c in categorias if not c["legado"]
        )

        antiga = next(
            c for c in categorias if c["legado"]
        )

        self.assertEqual(
            padronizada["resultado_liquido_centavos"],
            2000
        )

        self.assertEqual(
            antiga["resultado_liquido_centavos"], 300
        )

    def test_relatorio_veiculos_e_motoristas(self):

        with self.db:

            motorista = self.db.execute("""
                INSERT INTO motoristas (nome)
                VALUES ('Motorista teste')
            """).lastrowid

            veiculo = self.db.execute("""
                INSERT INTO veiculos (nome)
                VALUES ('Veículo teste')
            """).lastrowid

        original = self.lancar(
            "ENTRADA", 10000, "2025-01-06",
            motorista_id=motorista,
            veiculo_id=veiculo
        )

        self.lancar(
            "SAIDA", 2000, "2025-01-07",
            veiculo_id=veiculo
        )

        self.lancar(
            "ENTRADA", 3000, "2025-01-08"
        )

        self.estornar(original, "2025-01-09")

        relatorio = self.relatorio()

        veiculos = {
            v["id"]: v for v in relatorio["veiculos"]
        }

        motoristas = {
            m["id"]: m for m in relatorio["motoristas"]
        }

        self.assertEqual(
            veiculos[veiculo]["resultado_liquido_centavos"],
            -2000
        )

        self.assertEqual(
            veiculos[None]["resultado_liquido_centavos"],
            3000
        )

        self.assertEqual(
            motoristas[motorista]["resultado_liquido_centavos"],
            0
        )

        self.assertEqual(
            motoristas[None]["resultado_liquido_centavos"],
            1000
        )

    def test_estorno_em_periodo_posterior(self):

        original = self.lancar(
            "ENTRADA", 10000, "2025-01-05"
        )

        self.estornar(original, "2025-01-07")

        resumo = self.relatorio()["resumo"]

        self.assertEqual(
            resumo["entradas_brutas_centavos"], 0
        )

        self.assertEqual(
            resumo["entradas_liquidas_centavos"], -10000
        )

        self.assertEqual(
            resumo["saldo_inicial_centavos"], 130000
        )

        self.assertEqual(
            resumo["saldo_final_centavos"], 120000
        )

    def test_abertura_nao_e_receita(self):

        resumo = self.relatorio(
            inicio="2025-01-01",
            fim="2025-01-05"
        )["resumo"]

        self.assertEqual(
            resumo["saldo_inicial_centavos"], 120000
        )

        self.assertEqual(
            resumo["entradas_brutas_centavos"], 0
        )

        self.assertEqual(
            resumo["resultado_liquido_centavos"], 0
        )

        self.assertEqual(
            resumo["saldo_final_centavos"], 120000
        )

    def test_periodos_invalidos(self):

        cenarios = [
            ("2025-01-12", "2025-01-06", "dia"),
            ("2025-13-01", "2025-01-12", "dia"),
            ("2025-01-06", "2025-01-12", "invalido"),
            ("2024-12-31", "2025-01-12", "dia"),
            ("2025-01-01", "2026-01-02", "mes")
        ]

        for inicio, fim, agrupamento in cenarios:

            with self.subTest(
                inicio=inicio,
                fim=fim,
                agrupamento=agrupamento
            ):

                with self.assertRaises(ValueError):

                    self.relatorio(
                        inicio=inicio,
                        fim=fim,
                        agrupamento=agrupamento
                    )

    def test_limites_inclusivos(self):

        for dia in (
            "2025-01-05",
            "2025-01-06",
            "2025-01-12",
            "2025-01-13"
        ):
            self.lancar(
                "ENTRADA", 1000, dia
            )

        resumo = self.relatorio()["resumo"]

        self.assertEqual(
            resumo["saldo_inicial_centavos"], 121000
        )

        self.assertEqual(
            resumo["entradas_brutas_centavos"], 2000
        )

        self.assertEqual(
            resumo["saldo_final_centavos"], 123000
        )
