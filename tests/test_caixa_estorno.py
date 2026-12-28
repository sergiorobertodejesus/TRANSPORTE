import re
import sqlite3
import tempfile
import unittest

from pathlib import Path
from contextlib import closing
from datetime import datetime
from zoneinfo import ZoneInfo

from flask import Flask
from flask_wtf.csrf import CSRFProtect

from caixa_db import inicializar_caixa
from caixa_rotas import criar_blueprint_caixa
from caixa_servico import (
    abrir_caixa,
    registrar_movimentacao,
    consultar_movimentacao,
    consultar_saldos
)


class TestCaixaEstorno(unittest.TestCase):

    def conectar(self):
        db = sqlite3.connect(self.caminho_db)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        return db

    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)

        self.caminho_db = Path(pasta.name) / "caixa_teste.db"

        hoje = datetime.now(
            ZoneInfo("America/Sao_Paulo")
        ).date().isoformat()

        with closing(self.conectar()) as db, db:

            db.execute("""
                CREATE TABLE administradores (
                    id INTEGER PRIMARY KEY,
                    ativo INTEGER NOT NULL,
                    usuario TEXT NOT NULL UNIQUE
                )
            """)

            db.execute("""
                CREATE TABLE motoristas (
                    id INTEGER PRIMARY KEY,
                    nome TEXT DEFAULT 'Motorista teste',
                    ativo INTEGER DEFAULT 1
                )
            """)

            db.execute("""
                CREATE TABLE veiculos (
                    id INTEGER PRIMARY KEY,
                    nome TEXT DEFAULT 'Veículo teste',
                    placa TEXT,
                    ativo INTEGER DEFAULT 1
                )
            """)

            for tabela in ("jornadas", "despesas"):
                db.execute(
                    f"CREATE TABLE {tabela} "
                    "(id INTEGER PRIMARY KEY)"
                )

            db.execute("""
                INSERT INTO administradores
                    (id, ativo, usuario)
                VALUES (1, 1, 'admin_teste')
            """)

            inicializar_caixa(db)

            abrir_caixa(
                db,
                saldo_banco_centavos=0,
                saldo_especie_centavos=0,
                data_abertura=hoje,
                descricao="Abertura de teste",
                administrador_id=1
            )

            self.movimentacao_id = registrar_movimentacao(
                db,
                tipo="ENTRADA",
                valor_centavos=50000,
                data_movimento=hoje,
                categoria="TESTE",
                descricao="Entrada de teste",
                administrador_id=1,
                destino="BANCO"
            )

        templates = (
            Path(__file__).resolve().parent.parent
            / "templates"
        )

        self.app = Flask(
            __name__,
            template_folder=str(templates)
        )

        self.app.config.update(
            TESTING=True,
            SECRET_KEY="chave-exclusiva-para-testes",
            WTF_CSRF_ENABLED=True
        )

        CSRFProtect(self.app)

        @self.app.route("/login_admin")
        def login_admin():
            return "Login administrativo"

        self.app.register_blueprint(
            criar_blueprint_caixa(self.conectar)
        )

        self.cliente = self.app.test_client()

        self.url = (
            f"/caixa/movimentacoes/"
            f"{self.movimentacao_id}/estorno"
        )

    def autenticar(self):
        with self.cliente.session_transaction() as sessao:
            sessao["administrador_id"] = 1

    def obter_token(self):
        resposta = self.cliente.get(self.url)

        self.assertEqual(resposta.status_code, 200)

        token = re.search(
            r'name="csrf_token"\s+value="([^"]+)"',
            resposta.get_data(as_text=True)
        )

        self.assertIsNotNone(token)

        return token.group(1)

    def total_estornos(self):
        with closing(self.conectar()) as db:
            return db.execute("""
                SELECT COUNT(*)
                FROM caixa_movimentacoes
                WHERE tipo = 'ESTORNO'
            """).fetchone()[0]

    def test_acesso_sem_autenticacao(self):
        resposta = self.cliente.get(self.url)

        self.assertEqual(resposta.status_code, 302)
        self.assertIn("/login_admin", resposta.location)

    def test_tela_confirmacao(self):
        self.autenticar()

        resposta = self.cliente.get(self.url)
        texto = resposta.get_data(as_text=True)

        self.assertEqual(resposta.status_code, 200)
        self.assertIn("R$ 500,00", texto)
        self.assertIn("Confirmar estorno", texto)

    def test_protecao_csrf(self):
        self.autenticar()

        resposta = self.cliente.post(
            self.url,
            data={"motivo": "Teste sem token"}
        )

        self.assertEqual(resposta.status_code, 400)
        self.assertEqual(self.total_estornos(), 0)

    def test_motivo_obrigatorio(self):
        self.autenticar()
        token = self.obter_token()

        resposta = self.cliente.post(
            self.url,
            data={
                "csrf_token": token,
                "motivo": ""
            }
        )

        self.assertEqual(resposta.status_code, 400)
        self.assertEqual(self.total_estornos(), 0)

    def test_estorno_valido(self):
        self.autenticar()
        token = self.obter_token()

        resposta = self.cliente.post(
            self.url,
            data={
                "csrf_token": token,
                "motivo": "Correção de lançamento"
            },
            follow_redirects=True
        )

        self.assertEqual(resposta.status_code, 200)
        self.assertIn(
            "Movimentação estornada com sucesso",
            resposta.get_data(as_text=True)
        )

        self.assertEqual(self.total_estornos(), 1)

        with closing(self.conectar()) as db:

            original = consultar_movimentacao(
                db, self.movimentacao_id
            )

            self.assertTrue(original["estornado"])

            saldos = {
                conta["codigo"]: conta["saldo_centavos"]
                for conta in consultar_saldos(db)
            }

            self.assertEqual(saldos["BANCO"], 0)

    def test_estorno_duplicado(self):
        self.autenticar()
        token = self.obter_token()

        dados = {
            "csrf_token": token,
            "motivo": "Correção de lançamento"
        }

        primeira = self.cliente.post(self.url, data=dados)
        segunda = self.cliente.post(self.url, data=dados)

        self.assertEqual(primeira.status_code, 302)
        self.assertEqual(segunda.status_code, 400)
        self.assertEqual(self.total_estornos(), 1)

    def test_movimentacao_inexistente(self):
        self.autenticar()

        resposta = self.cliente.get(
            "/caixa/movimentacoes/999999/estorno"
        )

        self.assertEqual(resposta.status_code, 404)


if __name__ == "__main__":
    unittest.main()
