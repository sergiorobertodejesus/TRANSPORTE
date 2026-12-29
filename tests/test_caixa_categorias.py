import sqlite3
import unittest

import test_caixa
from caixa_db import inicializar_caixa

from caixa_servico import (
    consultar_categorias,
    registrar_movimentacao,
    registrar_estorno
)


class TestCaixaCategorias(unittest.TestCase):

    def setUp(self):
        ambiente = test_caixa.TestCaixa()
        ambiente.setUp()

        self.addCleanup(ambiente.doCleanups)
        self.db = ambiente.db

    def categoria(self, codigo):
        return self.db.execute("""
            SELECT id
            FROM caixa_categorias
            WHERE codigo = ?
        """, (codigo,)).fetchone()[0]

    def lancar(self, categoria_id=None):
        return registrar_movimentacao(
            self.db,
            tipo="ENTRADA",
            valor_centavos=10000,
            data_movimento="2026-12-17",
            categoria="Categoria anterior",
            categoria_id=categoria_id,
            descricao="Movimentação de teste",
            administrador_id=1,
            destino="BANCO"
        )

    def test_catalogo_idempotente(self):
        antes = consultar_categorias(self.db)

        inicializar_caixa(self.db)

        depois = consultar_categorias(self.db)

        self.assertEqual(antes, depois)

        self.assertTrue(
            consultar_categorias(self.db, tipo="ENTRADA")
        )

        self.assertTrue(
            consultar_categorias(self.db, tipo="SAIDA")
        )

        self.assertEqual(
            len(consultar_categorias(
                self.db, tipo="TRANSFERENCIA"
            )),
            1
        )

    def test_categoria_padronizada(self):
        categoria_id = self.categoria("RECEBIMENTO_UBER")

        movimentacao = self.lancar(categoria_id)

        registro = self.db.execute("""
            SELECT categoria, categoria_id
            FROM caixa_movimentacoes
            WHERE id = ?
        """, (movimentacao,)).fetchone()

        self.assertEqual(
            registro,
            ("Recebimento Uber", categoria_id)
        )

    def test_categoria_legada_preservada(self):
        movimentacao = self.lancar()

        registro = self.db.execute("""
            SELECT categoria, categoria_id
            FROM caixa_movimentacoes
            WHERE id = ?
        """, (movimentacao,)).fetchone()

        self.assertEqual(
            registro, ("Categoria anterior", None)
        )

    def test_categoria_tipo_incompativel(self):
        categoria_id = self.categoria("MANUTENCAO")

        with self.assertRaises(ValueError):
            self.lancar(categoria_id)

    def test_categoria_inativa(self):
        categoria_id = self.categoria("RECEBIMENTO_UBER")

        self.db.execute("""
            UPDATE caixa_categorias SET ativo = 0
            WHERE id = ?
        """, (categoria_id,))

        ativas = consultar_categorias(self.db)

        self.assertNotIn(
            categoria_id,
            [categoria["id"] for categoria in ativas]
        )

        with self.assertRaises(ValueError):
            self.lancar(categoria_id)

    def test_categoria_inexistente(self):
        with self.assertRaises(ValueError):
            self.lancar(999999)

    def test_estorno_preserva_categoria(self):
        categoria_id = self.categoria("RECEBIMENTO_UBER")

        original = self.lancar(categoria_id)

        self.db.execute("""
            UPDATE caixa_categorias SET ativo = 0
            WHERE id = ?
        """, (categoria_id,))

        estorno = registrar_estorno(
            self.db,
            movimentacao_id=original,
            administrador_id=1,
            motivo="Correção de teste",
            data_movimento="2026-12-18"
        )

        registro = self.db.execute("""
            SELECT categoria, categoria_id
            FROM caixa_movimentacoes
            WHERE id = ?
        """, (estorno,)).fetchone()

        self.assertEqual(
            registro,
            ("Recebimento Uber", categoria_id)
        )

    def test_migracao_preserva_registro_antigo(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)

        db.execute("""
            CREATE TABLE caixa_movimentacoes (
                id INTEGER PRIMARY KEY,
                data_movimento TEXT NOT NULL,
                categoria TEXT NOT NULL,
                veiculo_id INTEGER
            )
        """)

        db.execute("""
            INSERT INTO caixa_movimentacoes
                (id, data_movimento, categoria)
            VALUES (1, '2026-12-01', 'Categoria antiga')
        """)

        inicializar_caixa(db)

        registro = db.execute("""
            SELECT categoria, categoria_id
            FROM caixa_movimentacoes
            WHERE id = 1
        """).fetchone()

        self.assertEqual(
            registro, ("Categoria antiga", None)
        )
