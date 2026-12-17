import sqlite3
import unittest

from caixa_db import inicializar_caixa
from caixa_servico import (
    registrar_movimentacao,
    consultar_saldos
)


class TestCaixa(unittest.TestCase):

    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)

        self.db.execute("PRAGMA foreign_keys = ON")

        self.db.execute("""
            CREATE TABLE administradores (
                id INTEGER PRIMARY KEY,
                ativo INTEGER NOT NULL
            )
        """)

        for tabela in (
            "motoristas", "veiculos",
            "jornadas", "despesas"
        ):
            self.db.execute(
                f"CREATE TABLE {tabela} (id INTEGER PRIMARY KEY)"
            )

        self.db.execute(
            "INSERT INTO administradores VALUES (1, 1)"
        )

        inicializar_caixa(self.db)

    def lancar(self, tipo, valor, **contas):
        return registrar_movimentacao(
            self.db,
            tipo=tipo,
            valor_centavos=valor,
            data_movimento="2026-12-17",
            categoria="TESTE",
            descricao="Movimentação de teste",
            administrador_id=1,
            **contas
        )

    def test_inicializacao(self):
        inicializar_caixa(self.db)

        total = self.db.execute(
            "SELECT COUNT(*) FROM caixa_contas"
        ).fetchone()[0]

        self.assertEqual(total, 2)

    def test_movimentacoes(self):
        self.lancar("ENTRADA", 100000, destino="BANCO")
        self.lancar("ENTRADA", 20000, destino="ESPECIE")

        self.lancar(
            "TRANSFERENCIA", 15000,
            origem="BANCO",
            destino="ESPECIE"
        )

        self.lancar("SAIDA", 7500, origem="ESPECIE")

        saldos = {
            c["codigo"]: c["saldo_centavos"]
            for c in consultar_saldos(self.db)
        }

        self.assertEqual(saldos["BANCO"], 85000)
        self.assertEqual(saldos["ESPECIE"], 27500)
        self.assertEqual(sum(saldos.values()), 112500)

    def test_valor_invalido(self):
        with self.assertRaises(ValueError):
            self.lancar("ENTRADA", 0, destino="BANCO")

    def test_transferencia_mesma_conta(self):
        with self.assertRaises(ValueError):
            self.lancar(
                "TRANSFERENCIA", 1000,
                origem="BANCO",
                destino="BANCO"
            )

    def test_conta_inexistente(self):
        with self.assertRaises(ValueError):
            self.lancar(
                "ENTRADA", 1000,
                destino="INEXISTENTE"
            )
