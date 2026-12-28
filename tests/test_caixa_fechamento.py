import sqlite3
import unittest

from caixa_db import inicializar_caixa
from caixa_servico import (
    abrir_caixa,
    registrar_movimentacao,
    registrar_estorno,
    consultar_conciliacao,
    registrar_fechamento,
    consultar_fechamentos
)


class TestCaixaFechamento(unittest.TestCase):

    inicio = "2025-01-06"
    fim = "2025-01-12"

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

        self.db.execute("""
            INSERT INTO administradores
                (id, ativo, usuario)
            VALUES (1, 1, 'admin_teste')
        """)

        inicializar_caixa(self.db)

        abrir_caixa(
            self.db,
            saldo_banco_centavos=100000,
            saldo_especie_centavos=20000,
            data_abertura="2025-01-01",
            descricao="Abertura de teste",
            administrador_id=1
        )

        self.db.commit()

    def lancar(self, tipo, valor, data, **contas):
        with self.db:
            return registrar_movimentacao(
                self.db,
                tipo=tipo,
                valor_centavos=valor,
                data_movimento=data,
                categoria="TESTE",
                descricao="Movimentação de teste",
                administrador_id=1,
                **contas
            )

    def conciliar(self):
        return {
            c["codigo"]: c
            for c in consultar_conciliacao(
                self.db,
                inicio=self.inicio,
                fim=self.fim
            )
        }

    def fechar(self, banco=100000, especie=20000,
               justificativa=""):

        with self.db:
            return registrar_fechamento(
                self.db,
                inicio=self.inicio,
                fim=self.fim,
                saldos_conferidos={
                    "BANCO": banco,
                    "ESPECIE": especie
                },
                administrador_id=1,
                justificativa=justificativa
            )

    def test_creditos_debitos_por_periodo(self):
        self.lancar(
            "ENTRADA", 5000, "2025-01-02",
            destino="BANCO"
        )

        self.lancar(
            "ENTRADA", 10000, "2025-01-07",
            destino="BANCO"
        )

        self.lancar(
            "SAIDA", 3000, "2025-01-08",
            origem="ESPECIE"
        )

        self.lancar(
            "TRANSFERENCIA", 8000, "2025-01-09",
            origem="BANCO", destino="ESPECIE"
        )

        self.lancar(
            "ENTRADA", 9000, "2025-01-13",
            destino="BANCO"
        )

        contas = self.conciliar()

        banco = contas["BANCO"]
        especie = contas["ESPECIE"]

        self.assertEqual(
            banco["saldo_inicial_centavos"], 105000
        )
        self.assertEqual(banco["creditos_centavos"], 10000)
        self.assertEqual(banco["debitos_centavos"], 8000)
        self.assertEqual(
            banco["saldo_calculado_centavos"], 107000
        )

        self.assertEqual(
            especie["saldo_inicial_centavos"], 20000
        )
        self.assertEqual(especie["creditos_centavos"], 8000)
        self.assertEqual(especie["debitos_centavos"], 3000)
        self.assertEqual(
            especie["saldo_calculado_centavos"], 25000
        )

    def test_saldo_abertura_nao_e_receita(self):
        contas = consultar_conciliacao(
            self.db,
            inicio="2025-01-01",
            fim="2025-01-05"
        )

        self.assertEqual(
            sum(c["saldo_inicial_centavos"] for c in contas),
            120000
        )

        self.assertEqual(
            sum(c["creditos_centavos"] for c in contas),
            0
        )

    def test_estorno_compoe_conciliacao(self):
        movimentacao = self.lancar(
            "ENTRADA", 10000, "2025-01-07",
            destino="BANCO"
        )

        with self.db:
            registrar_estorno(
                self.db,
                movimentacao_id=movimentacao,
                administrador_id=1,
                motivo="Correção de teste",
                data_movimento="2025-01-08"
            )

        banco = self.conciliar()["BANCO"]

        self.assertEqual(banco["creditos_centavos"], 10000)
        self.assertEqual(banco["debitos_centavos"], 10000)
        self.assertEqual(
            banco["saldo_calculado_centavos"], 100000
        )

    def test_fechamento_normal(self):
        fechamento = self.fechar()

        historico = consultar_fechamentos(self.db)

        self.assertEqual(len(historico), 1)
        self.assertEqual(historico[0]["id"], fechamento)
        self.assertEqual(historico[0]["versao"], 1)

        total = self.db.execute("""
            SELECT COUNT(*)
            FROM caixa_fechamento_contas
            WHERE fechamento_id = ?
        """, (fechamento,)).fetchone()[0]

        self.assertEqual(total, 2)

    def test_divergencia_sem_justificativa(self):
        with self.assertRaises(ValueError):
            self.fechar(especie=19000)

        self.assertEqual(
            len(consultar_fechamentos(self.db)), 0
        )

    def test_divergencia_justificada(self):
        fechamento = self.fechar(
            especie=19000,
            justificativa="Diferença em investigação"
        )

        diferenca = self.db.execute("""
            SELECT SUM(
                saldo_conferido_centavos
                - saldo_calculado_centavos
            )
            FROM caixa_fechamento_contas
            WHERE fechamento_id = ?
        """, (fechamento,)).fetchone()[0]

        self.assertEqual(diferenca, -1000)

        self.assertEqual(
            self.conciliar()["ESPECIE"][
                "saldo_calculado_centavos"
            ],
            20000
        )

    def test_caixa_fisico_negativo(self):
        with self.assertRaises(ValueError):
            self.fechar(
                especie=-1000,
                justificativa="Teste"
            )

    def test_saldos_incompletos(self):
        with self.assertRaises(ValueError):
            with self.db:
                registrar_fechamento(
                    self.db,
                    inicio=self.inicio,
                    fim=self.fim,
                    saldos_conferidos={"BANCO": 100000},
                    administrador_id=1
                )

    def test_revisao_sem_justificativa(self):
        self.fechar()

        with self.assertRaises(ValueError):
            self.fechar()

        self.assertEqual(
            len(consultar_fechamentos(self.db)), 1
        )

    def test_lancamento_retroativo_e_revisao(self):
        original = self.fechar()

        self.lancar(
            "ENTRADA", 5000, "2025-01-08",
            destino="BANCO"
        )

        historico = consultar_fechamentos(self.db)

        self.assertTrue(historico[0]["revisao_necessaria"])

        revisao = self.fechar(
            banco=105000,
            justificativa="Receita identificada posteriormente"
        )

        self.assertNotEqual(original, revisao)

        historico = consultar_fechamentos(self.db)

        self.assertEqual(len(historico), 2)
        self.assertEqual(historico[0]["versao"], 2)
        self.assertTrue(historico[0]["versao_atual"])
        self.assertFalse(historico[0]["revisao_necessaria"])
        self.assertFalse(historico[1]["versao_atual"])

        saldo_original = self.db.execute("""
            SELECT SUM(saldo_calculado_centavos)
            FROM caixa_fechamento_contas
            WHERE fechamento_id = ?
        """, (original,)).fetchone()[0]

        self.assertEqual(saldo_original, 120000)

    def test_lancamento_posterior_nao_exige_revisao(self):
        self.fechar()

        self.lancar(
            "ENTRADA", 5000, "2025-01-13",
            destino="BANCO"
        )

        historico = consultar_fechamentos(self.db)

        self.assertFalse(historico[0]["revisao_necessaria"])

    def test_periodo_invalido(self):
        with self.assertRaises(ValueError):
            consultar_conciliacao(
                self.db,
                inicio=self.fim,
                fim=self.inicio
            )

        with self.assertRaises(ValueError):
            consultar_conciliacao(
                self.db,
                inicio="2024-12-30",
                fim=self.fim
            )


if __name__ == "__main__":
    unittest.main()
