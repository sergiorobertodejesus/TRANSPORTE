from contextlib import closing

from ambiente_flask import AmbienteFlask, extrair_csrf
from caixa_servico import consultar_saldos, abrir_caixa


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

                abrir_caixa(
                    db,
                    saldo_banco_centavos=0,
                    saldo_especie_centavos=0,
                    data_abertura="2026-12-01",
                    descricao="Abertura de teste",
                    administrador_id=self.admin_id
                )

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

    def test_extrato_protegido(self):
        resposta = self.cliente.get("/caixa/extrato")

        self.assertEqual(resposta.status_code, 302)
        self.assertIn("login_admin", resposta.headers["Location"])

    def test_extrato_filtros(self):
        from caixa_servico import registrar_movimentacao

        self.acessar_caixa()

        operacoes = [
            ("ENTRADA", "2026-12-20", None, "BANCO", "EXTRATO_ENTRADA"),
            ("TRANSFERENCIA", "2026-12-21", "BANCO", "ESPECIE", "EXTRATO_TRANSFERENCIA"),
            ("SAIDA", "2026-12-22", "ESPECIE", None, "EXTRATO_SAIDA")
        ]

        with closing(self.database.conectar()) as db:
            with db:
                for tipo, data, origem, destino, descricao in operacoes:
                    registrar_movimentacao(
                        db,
                        tipo=tipo,
                        data_movimento=data,
                        valor_centavos=10000,
                        categoria="Teste",
                        descricao=descricao,
                        administrador_id=self.admin_id,
                        origem=origem,
                        destino=destino
                    )

        pagina = self.cliente.get("/caixa/extrato")
        self.assertEqual(pagina.status_code, 200)

        for _, _, _, _, descricao in operacoes:
            self.assertIn(descricao.encode(), pagina.data)

        pagina = self.cliente.get(
            "/caixa/extrato", query_string={"tipo": "SAIDA"}
        )

        self.assertIn(b"EXTRATO_SAIDA", pagina.data)
        self.assertNotIn(b"EXTRATO_ENTRADA", pagina.data)

        pagina = self.cliente.get(
            "/caixa/extrato", query_string={"conta": "BANCO"}
        )

        self.assertIn(b"EXTRATO_ENTRADA", pagina.data)
        self.assertIn(b"EXTRATO_TRANSFERENCIA", pagina.data)
        self.assertNotIn(b"EXTRATO_SAIDA", pagina.data)

        pagina = self.cliente.get(
            "/caixa/extrato",
            query_string={
                "inicio": "2026-12-20",
                "fim": "2026-12-21"
            }
        )

        self.assertIn(b"EXTRATO_ENTRADA", pagina.data)
        self.assertIn(b"EXTRATO_TRANSFERENCIA", pagina.data)
        self.assertNotIn(b"EXTRATO_SAIDA", pagina.data)

        self.conferir_total(3)

    def test_extrato_periodo_invalido(self):
        self.acessar_caixa()

        pagina = self.cliente.get(
            "/caixa/extrato",
            query_string={
                "inicio": "2026-12-22",
                "fim": "2026-12-20"
            }
        )

        self.assertEqual(pagina.status_code, 400)

    def test_extrato_paginacao(self):
        from caixa_servico import registrar_movimentacao

        self.acessar_caixa()

        with closing(self.database.conectar()) as db:
            with db:
                for numero in range(1, 52):
                    registrar_movimentacao(
                        db,
                        tipo="ENTRADA",
                        data_movimento="2026-12-21",
                        valor_centavos=100,
                        categoria="Teste",
                        descricao=f"REGISTRO_PAGINADO_{numero:03d}",
                        administrador_id=self.admin_id,
                        destino="BANCO"
                    )

        primeira = self.cliente.get("/caixa/extrato")

        self.assertEqual(primeira.status_code, 200)
        self.assertIn(b"REGISTRO_PAGINADO_051", primeira.data)
        self.assertNotIn(b"REGISTRO_PAGINADO_001", primeira.data)

        segunda = self.cliente.get(
            "/caixa/extrato", query_string={"pagina": 2}
        )

        self.assertEqual(segunda.status_code, 200)
        self.assertIn(b"REGISTRO_PAGINADO_001", segunda.data)
        self.assertNotIn(b"REGISTRO_PAGINADO_051", segunda.data)

        self.conferir_total(51)

    def test_vinculos_validos(self):
        with closing(self.database.conectar()) as db, db:
            motorista = db.execute("""
                INSERT INTO motoristas (nome, ativo)
                VALUES ('Motorista Histórico', 0)
            """).lastrowid

            veiculo = db.execute("""
                INSERT INTO veiculos (nome, placa, ativo)
                VALUES ('Veículo Teste', 'TES1A23', 1)
            """).lastrowid

        token = self.acessar_caixa()

        pagina = self.cliente.get(
            "/caixa/movimentacoes/nova"
        )

        texto = pagina.get_data(as_text=True)

        self.assertIn("Motorista Histórico", texto)
        self.assertIn("Veículo Teste", texto)
        self.assertIn("(inativo)", texto)

        dados = self.dados_padrao(token)

        dados.update({
            "motorista_id": str(motorista),
            "veiculo_id": str(veiculo)
        })

        resposta = self.cliente.post(
            "/caixa/movimentacoes/nova", data=dados
        )

        self.assertEqual(resposta.status_code, 302)

        with closing(self.database.conectar()) as db:

            registro = db.execute("""
                SELECT motorista_id, veiculo_id
                FROM caixa_movimentacoes
                WHERE tipo = 'ENTRADA'
            """).fetchone()

            self.assertEqual(registro[0], motorista)
            self.assertEqual(registro[1], veiculo)

    def test_vinculos_invalidos(self):
        token = self.acessar_caixa()

        cenarios = [
            {"motorista_id": "999999999"},
            {"veiculo_id": "999999999"},
            {"motorista_id": "-1"},
            {"veiculo_id": "abc"},
            {"veiculo_id": "9999999999999999999"}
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

    def test_movimentacao_sem_vinculos(self):
        token = self.acessar_caixa()

        resposta = self.cliente.post(
            "/caixa/movimentacoes/nova",
            data=self.dados_padrao(token)
        )

        self.assertEqual(resposta.status_code, 302)

        with closing(self.database.conectar()) as db:
            registro = db.execute("""
                SELECT motorista_id, veiculo_id
                FROM caixa_movimentacoes
                WHERE tipo = 'ENTRADA'
            """).fetchone()

            self.assertIsNone(registro[0])
            self.assertIsNone(registro[1])

    def test_extrato_filtra_vinculos(self):
        with closing(self.database.conectar()) as db, db:

            motorista_a = db.execute("""
                INSERT INTO motoristas (nome)
                VALUES ('Motorista Alfa')
            """).lastrowid

            motorista_b = db.execute("""
                INSERT INTO motoristas (nome)
                VALUES ('Motorista Beta')
            """).lastrowid

            veiculo_a = db.execute("""
                INSERT INTO veiculos (nome)
                VALUES ('Veículo Alfa')
            """).lastrowid

            veiculo_b = db.execute("""
                INSERT INTO veiculos (nome)
                VALUES ('Veículo Beta')
            """).lastrowid

        token = self.acessar_caixa()

        operacoes = [
            ("LANCAMENTO_A", motorista_a, veiculo_a),
            ("LANCAMENTO_B", motorista_a, veiculo_b),
            ("LANCAMENTO_C", motorista_b, veiculo_a),
            ("LANCAMENTO_LIVRE", "", "")
        ]

        for descricao, motorista, veiculo in operacoes:

            dados = self.dados_padrao(token)

            dados.update({
                "descricao": descricao,
                "motorista_id": str(motorista),
                "veiculo_id": str(veiculo)
            })

            resposta = self.cliente.post(
                "/caixa/movimentacoes/nova", data=dados
            )

            self.assertEqual(resposta.status_code, 302)

        cenarios = [
            (
                {"veiculo_id": veiculo_a},
                ("LANCAMENTO_A", "LANCAMENTO_C"),
                ("LANCAMENTO_B", "LANCAMENTO_LIVRE")
            ),
            (
                {"motorista_id": motorista_a},
                ("LANCAMENTO_A", "LANCAMENTO_B"),
                ("LANCAMENTO_C", "LANCAMENTO_LIVRE")
            ),
            (
                {
                    "motorista_id": motorista_a,
                    "veiculo_id": veiculo_a
                },
                ("LANCAMENTO_A",),
                (
                    "LANCAMENTO_B",
                    "LANCAMENTO_C",
                    "LANCAMENTO_LIVRE"
                )
            )
        ]

        for filtros, presentes, ausentes in cenarios:
            with self.subTest(filtros=filtros):

                resposta = self.cliente.get(
                    "/caixa/extrato",
                    query_string=filtros
                )

                self.assertEqual(resposta.status_code, 200)

                texto = resposta.get_data(as_text=True)

                for descricao in presentes:
                    self.assertIn(descricao, texto)

                for descricao in ausentes:
                    self.assertNotIn(descricao, texto)

    def test_extrato_filtros_vinculos_invalidos(self):
        self.acessar_caixa()

        for filtros in (
            {"motorista_id": "abc"},
            {"veiculo_id": "-1"},
            {"veiculo_id": "9999999999999999999"}
        ):
            with self.subTest(filtros=filtros):

                resposta = self.cliente.get(
                    "/caixa/extrato",
                    query_string=filtros
                )

                self.assertEqual(resposta.status_code, 400)

    def test_extrato_estorno_com_vinculos(self):
        from caixa_servico import registrar_estorno

        with closing(self.database.conectar()) as db, db:

            motorista = db.execute("""
                INSERT INTO motoristas (nome)
                VALUES ('Motorista Estorno')
            """).lastrowid

            veiculo = db.execute("""
                INSERT INTO veiculos (nome)
                VALUES ('Veículo Estorno')
            """).lastrowid

        token = self.acessar_caixa()

        dados = self.dados_padrao(token)

        dados.update({
            "motorista_id": str(motorista),
            "veiculo_id": str(veiculo),
            "descricao": "Lançamento original vinculado"
        })

        resposta = self.cliente.post(
            "/caixa/movimentacoes/nova", data=dados
        )

        self.assertEqual(resposta.status_code, 302)

        with closing(self.database.conectar()) as db:

            original = db.execute("""
                SELECT id FROM caixa_movimentacoes
                WHERE tipo = 'ENTRADA'
            """).fetchone()[0]

        resposta = self.cliente.get(
            f"/caixa/movimentacoes/{original}/estorno"
        )

        self.assertEqual(resposta.status_code, 200)

        texto = resposta.get_data(as_text=True)

        self.assertIn("Motorista Estorno", texto)
        self.assertIn("Veículo Estorno", texto)

        with closing(self.database.conectar()) as db, db:

            registrar_estorno(
                db,
                movimentacao_id=original,
                administrador_id=self.admin_id,
                motivo="Correção vinculada",
                data_movimento="2026-12-22"
            )

        resposta = self.cliente.get(
            "/caixa/extrato",
            query_string={
                "motorista_id": motorista,
                "veiculo_id": veiculo
            }
        )

        texto = resposta.get_data(as_text=True)

        self.assertEqual(resposta.status_code, 200)
        self.assertIn("Lançamento original vinculado", texto)
        self.assertIn("Correção vinculada", texto)
        self.assertIn("Estornado", texto)

    def test_paginacao_preserva_vinculos(self):
        from caixa_servico import registrar_movimentacao

        self.acessar_caixa()

        with closing(self.database.conectar()) as db, db:

            veiculo = db.execute("""
                INSERT INTO veiculos (nome)
                VALUES ('Veículo Paginação')
            """).lastrowid

            for numero in range(51):

                registrar_movimentacao(
                    db,
                    tipo="ENTRADA",
                    valor_centavos=100,
                    data_movimento="2026-12-21",
                    categoria="Teste",
                    descricao=f"Movimento {numero + 1}",
                    administrador_id=self.admin_id,
                    destino="BANCO",
                    veiculo_id=veiculo
                )

        resposta = self.cliente.get(
            "/caixa/extrato",
            query_string={"veiculo_id": veiculo}
        )

        self.assertEqual(resposta.status_code, 200)

        texto = resposta.get_data(as_text=True)

        self.assertIn("Próxima", texto)
        self.assertIn(f"veiculo_id={veiculo}", texto)
