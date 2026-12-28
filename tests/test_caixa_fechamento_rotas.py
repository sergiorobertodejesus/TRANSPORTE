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



    def test_historico_e_detalhes_protegidos(self):
        for rota in (
            "/caixa/fechamentos",
            "/caixa/fechamentos/1"
        ):
            resposta = self.cliente.get(rota)

            self.assertEqual(resposta.status_code, 302)
            self.assertIn("/login_admin", resposta.location)

    def test_historico_vazio(self):
        self.autenticar()

        resposta = self.cliente.get("/caixa/fechamentos")

        self.assertEqual(resposta.status_code, 200)
        self.assertIn(
            "Nenhum fechamento registrado",
            resposta.get_data(as_text=True)
        )

    def test_detalhe_fechamento_conciliado(self):
        self.autenticar()

        dados = self.preparar_formulario()

        resposta = self.cliente.post(
            self.url, data=dados
        )

        self.assertEqual(resposta.status_code, 302)

        fechamento = self.historico()[0]

        resposta = self.cliente.get(
            f"/caixa/fechamentos/{fechamento['id']}"
        )

        texto = resposta.get_data(as_text=True)

        self.assertEqual(resposta.status_code, 200)
        self.assertIn("R$ 1.000,00", texto)
        self.assertIn("R$ 200,00", texto)
        self.assertIn("Conciliado", texto)
        self.assertIn("Revisar período", texto)

    def test_divergencias_entre_contas_nao_se_anulam(self):
        self.autenticar()

        dados = self.preparar_formulario()

        dados["saldo_BANCO"] = "1030,00"
        dados["saldo_ESPECIE"] = "170,00"
        dados["justificativa"] = "Conferência em investigação"

        resposta = self.cliente.post(
            self.url, data=dados
        )

        self.assertEqual(resposta.status_code, 302)

        fechamento = self.historico()[0]

        self.assertTrue(fechamento["tem_divergencia"])

        resposta = self.cliente.get(
            f"/caixa/fechamentos/{fechamento['id']}"
        )

        texto = resposta.get_data(as_text=True)

        self.assertIn("Divergência registrada", texto)
        self.assertIn("R$ 30,00", texto)
        self.assertIn("-R$ 30,00", texto)
        self.assertIn("Conferência em investigação", texto)

    def test_retroativo_preserva_detalhe(self):
        self.autenticar()

        dados = self.preparar_formulario()

        self.cliente.post(self.url, data=dados)

        fechamento = self.historico()[0]

        self.lancar("2025-01-08")

        resposta = self.cliente.get("/caixa/fechamentos")

        self.assertIn(
            "Revisão necessária",
            resposta.get_data(as_text=True)
        )

        resposta = self.cliente.get(
            f"/caixa/fechamentos/{fechamento['id']}"
        )

        texto = resposta.get_data(as_text=True)

        self.assertIn("R$ 1.000,00", texto)
        self.assertNotIn("R$ 1.050,00", texto)

    def test_historico_versoes(self):
        self.autenticar()

        dados = self.preparar_formulario()
        self.cliente.post(self.url, data=dados)

        dados = self.preparar_formulario()
        dados["justificativa"] = "Segunda conferência"
        self.cliente.post(self.url, data=dados)

        registros = self.historico()

        resposta = self.cliente.get("/caixa/fechamentos")

        self.assertIn(
            "Versão anterior",
            resposta.get_data(as_text=True)
        )

        anterior = self.cliente.get(
            f"/caixa/fechamentos/{registros[1]['id']}"
        )

        atual = self.cliente.get(
            f"/caixa/fechamentos/{registros[0]['id']}"
        )

        self.assertNotIn(
            "Revisar período",
            anterior.get_data(as_text=True)
        )

        self.assertIn(
            "Revisar período",
            atual.get_data(as_text=True)
        )

    def test_detalhe_inexistente(self):
        self.autenticar()

        resposta = self.cliente.get(
            "/caixa/fechamentos/999999"
        )

        self.assertEqual(resposta.status_code, 404)

    def test_historico_paginacao(self):
        from caixa_servico import registrar_fechamento

        self.autenticar()

        with closing(self.conectar()) as db, db:

            for numero in range(51):
                registrar_fechamento(
                    db,
                    inicio=self.inicio,
                    fim=self.fim,
                    saldos_conferidos={
                        "BANCO": 100000,
                        "ESPECIE": 20000
                    },
                    administrador_id=1,
                    justificativa=f"Conferência {numero + 1}"
                )

        primeira = self.cliente.get(
            "/caixa/fechamentos?pagina=1"
        )

        segunda = self.cliente.get(
            "/caixa/fechamentos?pagina=2"
        )

        padrao = r'href="/caixa/fechamentos/[0-9]+"'

        self.assertEqual(
            len(re.findall(
                padrao, primeira.get_data(as_text=True)
            )),
            50
        )

        self.assertEqual(
            len(re.findall(
                padrao, segunda.get_data(as_text=True)
            )),
            1
        )


if __name__ == "__main__":
    unittest.main()
