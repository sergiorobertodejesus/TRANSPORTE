from contextlib import closing

from ambiente_flask import AmbienteFlask, extrair_csrf
from caixa_servico import consultar_saldos


class TestCaixaRotas(AmbienteFlask):

    def setUp(self):
        super().setUp()

        with closing(self.database.conectar()) as db:
            with db:
                self.admin_id = db.execute("""
                    INSERT INTO administradores
                    (usuario, senha_hash, ativo)
                    VALUES ('admin_caixa_teste', 'hash_teste', 1)
                """).lastrowid

    def acessar_caixa(self):
        with self.cliente.session_transaction() as sessao:
            sessao["administrador_id"] = self.admin_id
            sessao["nome_administrador"] = "Administrador Teste"

        pagina = self.cliente.get("/caixa/movimentacoes/nova")

        self.assertEqual(pagina.status_code, 200)
        self.assertIn(b"Nova movimenta", pagina.data)

        return extrair_csrf(pagina.data)

    def dados_padrao(self, token):
        return {
            "csrf_token": token,
            "tipo": "ENTRADA",
            "data_movimento": "2026-12-21",
            "valor": "1000,00",
            "categoria": "Teste",
            "descricao": "Movimentação automatizada",
            "origem": "",
            "destino": "BANCO"
        }

    def conferir_total(self, quantidade):
        with closing(self.database.conectar()) as db:
            total = db.execute(
                "SELECT COUNT(*) FROM caixa_movimentacoes"
            ).fetchone()[0]

            self.assertEqual(total, quantidade)

    def test_protecao_administrativa(self):
        for rota in (
            "/caixa/",
            "/caixa/movimentacoes/nova"
        ):
            resposta = self.cliente.get(rota)
            self.assertEqual(resposta.status_code, 302)
            self.assertIn("login_admin", resposta.headers["Location"])

    def test_protecao_csrf(self):
        self.acessar_caixa()

        dados = self.dados_padrao("")
        dados.pop("csrf_token")

        resposta = self.cliente.post(
            "/caixa/movimentacoes/nova", data=dados
        )

        self.assertEqual(resposta.status_code, 400)
        self.conferir_total(0)

    def test_fluxo_de_movimentacoes(self):
        token = self.acessar_caixa()

        operacoes = [
            {"tipo": "ENTRADA", "valor": "1000,00",
             "origem": "", "destino": "BANCO"},

            {"tipo": "TRANSFERENCIA", "valor": "200,00",
             "origem": "BANCO", "destino": "ESPECIE"},

            {"tipo": "SAIDA", "valor": "50,00",
             "origem": "ESPECIE", "destino": ""}
        ]

        for operacao in operacoes:
            dados = self.dados_padrao(token)
            dados.update(operacao)

            resposta = self.cliente.post(
                "/caixa/movimentacoes/nova", data=dados
            )

            self.assertEqual(resposta.status_code, 302)
            self.assertTrue(
                resposta.headers["Location"].endswith("/caixa/")
            )

        self.conferir_total(3)

        with closing(self.database.conectar()) as db:
            saldos = {
                c["codigo"]: c["saldo_centavos"]
                for c in consultar_saldos(db)
            }

            self.assertEqual(saldos["BANCO"], 80000)
            self.assertEqual(saldos["ESPECIE"], 15000)
            self.assertEqual(sum(saldos.values()), 95000)

            responsaveis = db.execute("""
                SELECT DISTINCT administrador_id
                FROM caixa_movimentacoes
            """).fetchall()

            self.assertEqual(
                [r[0] for r in responsaveis],
                [self.admin_id]
            )

        painel = self.cliente.get("/caixa/")

        self.assertEqual(painel.status_code, 200)
        self.assertIn(b"R$ 950,00", painel.data)

    def test_movimentacoes_invalidas(self):
        token = self.acessar_caixa()

        cenarios = [
            {"valor": "0"},
            {"valor": "-100"},
            {"valor": "NaN"},
            {"valor": "10,001"},
            {"valor": ""},
            {"categoria": ""},
            {"descricao": ""},
            {"data_movimento": "2026-13-01"},
            {"destino": "INEXISTENTE"},
            {"tipo": "INVALIDO"},
            {"tipo": "TRANSFERENCIA", "origem": "BANCO"}
        ]

        for alteracao in cenarios:
            with self.subTest(alteracao=alteracao):
                dados = self.dados_padrao(token)
                dados.update(alteracao)

                resposta = self.cliente.post(
                    "/caixa/movimentacoes/nova",
                    data=dados
                )

                self.assertEqual(resposta.status_code, 400)
                self.conferir_total(0)
