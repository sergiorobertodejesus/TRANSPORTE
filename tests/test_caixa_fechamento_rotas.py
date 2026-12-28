import re
import sqlite3
import tempfile
import unittest

from pathlib import Path
from contextlib import closing

from flask import Flask
from flask_wtf.csrf import CSRFProtect

from caixa_db import inicializar_caixa
from caixa_rotas import criar_blueprint_caixa
from caixa_servico import (
    abrir_caixa,
    registrar_movimentacao,
    consultar_fechamentos
)


class TestCaixaFechamentoRotas(unittest.TestCase):

    inicio = "2025-01-06"
    fim = "2025-01-12"
    url = "/caixa/fechamentos/novo"

    def conectar(self):
        db = sqlite3.connect(self.caminho_db)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        return db

    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)

        self.caminho_db = Path(pasta.name) / "teste.db"

        with closing(self.conectar()) as db, db:

            db.execute("""
                CREATE TABLE administradores (
                    id INTEGER PRIMARY KEY,
                    ativo INTEGER NOT NULL,
                    usuario TEXT NOT NULL UNIQUE
                )
            """)

            for tabela in (
                "motoristas", "veiculos",
                "jornadas", "despesas"
            ):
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
                saldo_banco_centavos=100000,
                saldo_especie_centavos=20000,
                data_abertura="2025-01-01",
                descricao="Abertura de teste",
                administrador_id=1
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
            SECRET_KEY="chave-exclusiva-teste-fechamento",
            WTF_CSRF_ENABLED=True
        )

        CSRFProtect(self.app)

        @self.app.route("/login_admin")
        def login_admin():
            return "Login"

        @self.app.route("/painel_admin")
        def painel_admin():
            return "Painel administrativo"

        self.app.register_blueprint(
            criar_blueprint_caixa(self.conectar)
        )

        self.cliente = self.app.test_client()

    def autenticar(self):
        with self.cliente.session_transaction() as sessao:
            sessao["administrador_id"] = 1

    def extrair_token(self, resposta, campo):
        token = re.search(
            rf'name="{campo}"\s+value="([^"]+)"',
            resposta.get_data(as_text=True)
        )

        self.assertIsNotNone(token)

        return token.group(1)

    def preparar_formulario(self):
        resposta = self.cliente.get(
            self.url,
            query_string={
                "inicio": self.inicio,
                "fim": self.fim
            }
        )

        self.assertEqual(resposta.status_code, 200)

        return {
            "inicio": self.inicio,
            "fim": self.fim,
            "csrf_token": self.extrair_token(
                resposta, "csrf_token"
            ),
            "preview_token": self.extrair_token(
                resposta, "preview_token"
            ),
            "saldo_BANCO": "1000,00",
            "saldo_ESPECIE": "200,00",
            "justificativa": ""
        }

    def historico(self):
        with closing(self.conectar()) as db:
            return consultar_fechamentos(db)

    def lancar(self, data):
        with closing(self.conectar()) as db, db:
            registrar_movimentacao(
                db,
                tipo="ENTRADA",
                valor_centavos=5000,
                data_movimento=data,
                categoria="TESTE",
                descricao="Receita de teste",
                administrador_id=1,
                destino="BANCO"
            )

    def test_acesso_sem_autenticacao(self):
        resposta = self.cliente.get(self.url)

        self.assertEqual(resposta.status_code, 302)
        self.assertIn("/login_admin", resposta.location)

    def test_tela_preview(self):
        self.autenticar()

        resposta = self.cliente.get(
            self.url,
            query_string={
                "inicio": self.inicio,
                "fim": self.fim
            }
        )

        texto = resposta.get_data(as_text=True)

        self.assertEqual(resposta.status_code, 200)
        self.assertIn("R$ 1.000,00", texto)
        self.assertIn("R$ 200,00", texto)
        self.assertIn("Registrar fechamento", texto)

    def test_protecao_csrf(self):
        self.autenticar()
        dados = self.preparar_formulario()

        dados.pop("csrf_token")

        resposta = self.cliente.post(self.url, data=dados)

        self.assertEqual(resposta.status_code, 400)
        self.assertEqual(len(self.historico()), 0)

    def test_token_preview_adulterado(self):
        self.autenticar()
        dados = self.preparar_formulario()

        dados["preview_token"] += "adulterado"

        resposta = self.cliente.post(self.url, data=dados)

        self.assertEqual(resposta.status_code, 400)
        self.assertEqual(len(self.historico()), 0)

    def test_fechamento_valido(self):
        self.autenticar()
        dados = self.preparar_formulario()

        resposta = self.cliente.post(
            self.url,
            data=dados,
            follow_redirects=True
        )

        self.assertEqual(resposta.status_code, 200)
        self.assertIn(
            "Fechamento registrado com sucesso",
            resposta.get_data(as_text=True)
        )

        self.assertEqual(len(self.historico()), 1)

    def test_divergencia_exige_justificativa(self):
        self.autenticar()
        dados = self.preparar_formulario()

        dados["saldo_ESPECIE"] = "170,00"

        resposta = self.cliente.post(self.url, data=dados)

        self.assertEqual(resposta.status_code, 400)
        self.assertEqual(len(self.historico()), 0)

        dados["justificativa"] = "Diferença em investigação"

        resposta = self.cliente.post(self.url, data=dados)

        self.assertEqual(resposta.status_code, 302)
        self.assertEqual(len(self.historico()), 1)

    def test_lancamento_retroativo_invalida_preview(self):
        self.autenticar()
        dados = self.preparar_formulario()

        self.lancar("2025-01-08")

        resposta = self.cliente.post(self.url, data=dados)

        self.assertEqual(resposta.status_code, 400)
        self.assertIn(
            "A conciliação foi alterada",
            resposta.get_data(as_text=True)
        )
        self.assertEqual(len(self.historico()), 0)

        dados = self.preparar_formulario()
        dados["saldo_BANCO"] = "1050,00"

        resposta = self.cliente.post(self.url, data=dados)

        self.assertEqual(resposta.status_code, 302)
        self.assertEqual(len(self.historico()), 1)

    def test_lancamento_posterior_nao_invalida_preview(self):
        self.autenticar()
        dados = self.preparar_formulario()

        self.lancar("2025-01-13")

        resposta = self.cliente.post(self.url, data=dados)

        self.assertEqual(resposta.status_code, 302)
        self.assertEqual(len(self.historico()), 1)

    def test_fechamento_simultaneo(self):
        self.autenticar()
        dados = self.preparar_formulario()

        primeira = self.cliente.post(self.url, data=dados)
        segunda = self.cliente.post(self.url, data=dados)

        self.assertEqual(primeira.status_code, 302)
        self.assertEqual(segunda.status_code, 400)
        self.assertEqual(len(self.historico()), 1)

    def test_revisao_valida(self):
        self.autenticar()

        dados = self.preparar_formulario()
        primeira = self.cliente.post(self.url, data=dados)

        self.assertEqual(primeira.status_code, 302)

        dados = self.preparar_formulario()
        dados["justificativa"] = "Nova conferência administrativa"

        segunda = self.cliente.post(self.url, data=dados)

        self.assertEqual(segunda.status_code, 302)

        historico = self.historico()

        self.assertEqual(len(historico), 2)
        self.assertEqual(historico[0]["versao"], 2)
        self.assertEqual(historico[1]["versao"], 1)

    def test_periodo_invalido(self):
        self.autenticar()

        resposta = self.cliente.get(
            self.url,
            query_string={
                "inicio": self.fim,
                "fim": self.inicio
            }
        )

        self.assertEqual(resposta.status_code, 400)

    def test_saldo_nao_informado(self):
        self.autenticar()
        dados = self.preparar_formulario()

        dados["saldo_BANCO"] = ""

        resposta = self.cliente.post(self.url, data=dados)

        self.assertEqual(resposta.status_code, 400)
        self.assertEqual(len(self.historico()), 0)


if __name__ == "__main__":
    unittest.main()
