from contextlib import closing

from ambiente_flask import AmbienteFlask, extrair_csrf
from caixa_servico import consultar_abertura, consultar_saldos


class TestCaixaAbertura(AmbienteFlask):

    def setUp(self):
        super().setUp()

        with closing(self.database.conectar()) as db:
            with db:
                admin_id = db.execute("""
                    INSERT INTO administradores
                    (usuario, senha_hash, ativo)
                    VALUES ('admin_abertura_teste', 'hash_teste', 1)
                """).lastrowid

        with self.cliente.session_transaction() as sessao:
            sessao["administrador_id"] = admin_id
            sessao["nome_administrador"] = "Teste"

    def dados_abertura(self):
        pagina = self.cliente.get("/caixa/abertura")
        self.assertEqual(pagina.status_code, 200)

        return {
            "csrf_token": extrair_csrf(pagina.data),
            "data_abertura": "2026-12-21",
            "saldo_banco": "-100,00",
            "saldo_especie": "20,00",
            "descricao": "Abertura de teste"
        }

    def test_abertura_e_saldo(self):
        dados = self.dados_abertura()

        resposta = self.cliente.post(
            "/caixa/abertura", data=dados
        )
        self.assertEqual(resposta.status_code, 302)

        with closing(self.database.conectar()) as db:
            abertura = consultar_abertura(db)
            self.assertEqual(abertura["saldo_banco_centavos"], -10000)
            self.assertEqual(abertura["saldo_especie_centavos"], 2000)

            saldos = consultar_saldos(db)
            self.assertEqual(
                sum(c["saldo_centavos"] for c in saldos),
                -8000
            )

        resposta = self.cliente.post(
            "/caixa/abertura", data=dados
        )
        self.assertEqual(resposta.status_code, 400)

    def test_abertura_zero(self):
        dados = self.dados_abertura()
        dados["saldo_banco"] = "0"
        dados["saldo_especie"] = "0"

        resposta = self.cliente.post(
            "/caixa/abertura", data=dados
        )
        self.assertEqual(resposta.status_code, 302)

        with closing(self.database.conectar()) as db:
            self.assertIsNotNone(consultar_abertura(db))

            total = db.execute(
                "SELECT COUNT(*) FROM caixa_movimentacoes"
            ).fetchone()[0]

            self.assertEqual(total, 0)

        pagina = self.cliente.get("/caixa/movimentacoes/nova")
        self.assertEqual(pagina.status_code, 200)

    def test_especie_negativa(self):
        dados = self.dados_abertura()
        dados["saldo_especie"] = "-50"

        resposta = self.cliente.post(
            "/caixa/abertura", data=dados
        )
        self.assertEqual(resposta.status_code, 400)

        with closing(self.database.conectar()) as db:
            self.assertIsNone(consultar_abertura(db))

    def test_movimentacao_bloqueada(self):
        resposta = self.cliente.get("/caixa/movimentacoes/nova")

        self.assertEqual(resposta.status_code, 302)
        self.assertTrue(
            resposta.headers["Location"].endswith("/caixa/abertura")
        )
