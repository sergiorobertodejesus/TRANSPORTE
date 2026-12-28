import sqlite3
import unittest

from caixa_db import inicializar_caixa
from caixa_servico import (
    registrar_movimentacao,
    consultar_saldos,
    abrir_caixa
)


class TestCaixa(unittest.TestCase):

    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)

        self.db.execute("PRAGMA foreign_keys = ON")

        self.db.execute("""
            CREATE TABLE administradores (
                id INTEGER PRIMARY KEY,
                ativo INTEGER NOT NULL,
                usuario TEXT NOT NULL UNIQUE
            )
        """)

        self.db.execute("""
            CREATE TABLE motoristas (
                id INTEGER PRIMARY KEY,
                nome TEXT DEFAULT 'Motorista teste',
                ativo INTEGER DEFAULT 1
            )
        """)

        self.db.execute("""
            CREATE TABLE veiculos (
                id INTEGER PRIMARY KEY,
                nome TEXT DEFAULT 'Veículo teste',
                placa TEXT,
                ativo INTEGER DEFAULT 1
            )
        """)

        for tabela in ("jornadas", "despesas"):
            self.db.execute(
                f"CREATE TABLE {tabela} (id INTEGER PRIMARY KEY)"
            )

        self.db.execute(
            "INSERT INTO administradores (id, ativo, usuario) VALUES (1, 1, 'admin_teste')"
        )

        inicializar_caixa(self.db)

        abrir_caixa(
            self.db,
            saldo_banco_centavos=0,
            saldo_especie_centavos=0,
            data_abertura="2026-12-01",
            descricao="Abertura de teste",
            administrador_id=1
        )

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

    def test_abertura_duplicada(self):
        with self.assertRaises(ValueError):
            abrir_caixa(
                self.db,
                saldo_banco_centavos=50000,
                saldo_especie_centavos=10000,
                data_abertura="2026-12-17",
                descricao="Nova tentativa",
                administrador_id=1
            )

    def test_bloqueio_sem_abertura(self):
        self.db.execute("DELETE FROM caixa_abertura")

        with self.assertRaises(ValueError):
            self.lancar("ENTRADA", 1000, destino="BANCO")

    def test_abertura_banco_negativo(self):
        self.db.execute("DELETE FROM caixa_abertura")

        abrir_caixa(
            self.db,
            saldo_banco_centavos=-50000,
            saldo_especie_centavos=10000,
            data_abertura="2026-12-17",
            descricao="Saldo bancário devedor",
            administrador_id=1
        )

        saldos = {
            c["codigo"]: c["saldo_centavos"]
            for c in consultar_saldos(self.db)
        }

        self.assertEqual(saldos["BANCO"], -50000)
        self.assertEqual(saldos["ESPECIE"], 10000)
        self.assertEqual(sum(saldos.values()), -40000)

    def test_abertura_especie_negativa(self):
        self.db.execute("DELETE FROM caixa_abertura")

        with self.assertRaises(ValueError):
            abrir_caixa(
                self.db,
                saldo_banco_centavos=0,
                saldo_especie_centavos=-10000,
                data_abertura="2026-12-17",
                descricao="Caixa negativo",
                administrador_id=1
            )

    def estornar(self, movimentacao_id):
        from caixa_servico import registrar_estorno

        return registrar_estorno(
            self.db,
            movimentacao_id=movimentacao_id,
            administrador_id=1,
            motivo="Correção de lançamento",
            data_movimento="2026-12-17"
        )

    def test_estorno_entrada(self):
        original = self.lancar("ENTRADA", 10000, destino="BANCO")
        estorno = self.estornar(original)

        saldos = consultar_saldos(self.db)
        self.assertEqual(sum(c["saldo_centavos"] for c in saldos), 0)

        registro = self.db.execute("""
            SELECT tipo, valor_centavos, estorno_de_id
            FROM caixa_movimentacoes WHERE id = ?
        """, (estorno,)).fetchone()

        self.assertEqual(registro, ("ESTORNO", 10000, original))

    def test_estorno_saida(self):
        self.lancar("ENTRADA", 10000, destino="ESPECIE")
        original = self.lancar("SAIDA", 4000, origem="ESPECIE")

        self.estornar(original)

        saldos = {
            c["codigo"]: c["saldo_centavos"]
            for c in consultar_saldos(self.db)
        }

        self.assertEqual(saldos["ESPECIE"], 10000)

    def test_estorno_transferencia(self):
        self.lancar("ENTRADA", 20000, destino="BANCO")

        original = self.lancar(
            "TRANSFERENCIA", 5000,
            origem="BANCO", destino="ESPECIE"
        )

        self.estornar(original)

        saldos = {
            c["codigo"]: c["saldo_centavos"]
            for c in consultar_saldos(self.db)
        }

        self.assertEqual(saldos["BANCO"], 20000)
        self.assertEqual(saldos["ESPECIE"], 0)

    def test_estorno_duplicado(self):
        original = self.lancar("ENTRADA", 1000, destino="BANCO")
        estorno = self.estornar(original)

        with self.assertRaises(ValueError):
            self.estornar(original)

        with self.assertRaises(ValueError):
            self.estornar(estorno)

        total = self.db.execute("""
            SELECT COUNT(*) FROM caixa_movimentacoes
        """).fetchone()[0]

        self.assertEqual(total, 2)

    def test_servico_rejeita_vinculos_invalidos(self):
        for vinculos in (
            {"motorista_id": 999999},
            {"veiculo_id": 999999},
            {"motorista_id": -1},
            {"veiculo_id": "1"}
        ):
            with self.subTest(vinculos=vinculos):

                with self.assertRaises(ValueError):
                    self.lancar(
                        "ENTRADA",
                        1000,
                        destino="BANCO",
                        **vinculos
                    )

    def test_estorno_preserva_vinculos(self):

        self.db.execute(
            "INSERT INTO motoristas (id) VALUES (1)"
        )

        self.db.execute(
            "INSERT INTO veiculos (id) VALUES (1)"
        )

        original = self.lancar(
            "ENTRADA",
            1000,
            destino="BANCO",
            motorista_id=1,
            veiculo_id=1
        )

        estorno = self.estornar(original)

        registros = self.db.execute("""
            SELECT motorista_id, veiculo_id
            FROM caixa_movimentacoes
            WHERE id IN (?, ?)
            ORDER BY id
        """, (original, estorno)).fetchall()

        self.assertEqual(registros, [(1, 1), (1, 1)])
