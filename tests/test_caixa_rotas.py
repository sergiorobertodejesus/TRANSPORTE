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

    def categoria_id(self, codigo):
        with closing(self.database.conectar()) as db:
            return str(db.execute("""
                SELECT id FROM caixa_categorias
                WHERE codigo = ?
            """, (codigo,)).fetchone()[0])

    def dados_padrao(self, token):
        return {
            "csrf_token": token,
            "tipo": "ENTRADA",
            "data_movimento": "2026-12-21",
            "valor": "1000,00",
            "categoria_id": self.categoria_id("OUTRAS_ENTRADAS"),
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

            categorias = {
                "ENTRADA": "OUTRAS_ENTRADAS",
                "SAIDA": "OUTRAS_SAIDAS",
                "TRANSFERENCIA": "TRANSFERENCIA_INTERNA"
            }

            dados["categoria_id"] = self.categoria_id(
                categorias[dados["tipo"]]
            )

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
            {"categoria_id": ""},
            {"descricao": ""},
            {"data_movimento": "2026-13-01"},
            {"destino": "INEXISTENTE"},
            {"tipo": "INVALIDO"},
            {
                "tipo": "TRANSFERENCIA",
                "origem": "BANCO",
                "categoria_id": self.categoria_id(
                    "TRANSFERENCIA_INTERNA"
                )
            }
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

    def test_formulario_catalogo_categorias(self):
        self.acessar_caixa()

        resposta = self.cliente.get(
            "/caixa/movimentacoes/nova"
        )

        texto = resposta.get_data(as_text=True)

        self.assertIn('name="categoria_id"', texto)
        self.assertIn('data-tipo="ENTRADA"', texto)
        self.assertIn('data-tipo="SAIDA"', texto)
        self.assertIn('data-tipo="TRANSFERENCIA"', texto)
        self.assertNotIn('name="categoria"', texto)

    def test_categoria_obrigatoria_na_rota(self):
        token = self.acessar_caixa()

        for categoria in (
            None,
            "",
            "abc",
            "999999",
            self.categoria_id("MANUTENCAO")
        ):
            with self.subTest(categoria=categoria):

                dados = self.dados_padrao(token)

                if categoria is None:
                    dados.pop("categoria_id")
                else:
                    dados["categoria_id"] = categoria

                dados["categoria"] = "Categoria avulsa"

                resposta = self.cliente.post(
                    "/caixa/movimentacoes/nova",
                    data=dados
                )

                self.assertEqual(resposta.status_code, 400)
                self.conferir_total(0)

    def test_categoria_padronizada_na_rota(self):
        token = self.acessar_caixa()

        categoria_id = self.categoria_id("RECEBIMENTO_UBER")

        dados = self.dados_padrao(token)

        dados.update({
            "categoria_id": categoria_id,
            "categoria": "Nome incorreto"
        })

        resposta = self.cliente.post(
            "/caixa/movimentacoes/nova", data=dados
        )

        self.assertEqual(resposta.status_code, 302)

        with closing(self.database.conectar()) as db:

            registro = db.execute("""
                SELECT categoria, categoria_id
                FROM caixa_movimentacoes
                WHERE tipo = 'ENTRADA'
            """).fetchone()

            self.assertEqual(
                registro[0], "Recebimento Uber"
            )

            self.assertEqual(
                registro[1], int(categoria_id)
            )

    def test_categoria_inativa_na_rota(self):
        categoria_id = self.categoria_id("RECEBIMENTO_UBER")

        with closing(self.database.conectar()) as db, db:

            db.execute("""
                UPDATE caixa_categorias
                SET ativo = 0
                WHERE id = ?
            """, (categoria_id,))

        token = self.acessar_caixa()

        pagina = self.cliente.get(
            "/caixa/movimentacoes/nova"
        )

        self.assertNotIn(
            "Recebimento Uber",
            pagina.get_data(as_text=True)
        )

        dados = self.dados_padrao(token)
        dados["categoria_id"] = categoria_id

        resposta = self.cliente.post(
            "/caixa/movimentacoes/nova", data=dados
        )

        self.assertEqual(resposta.status_code, 400)
        self.conferir_total(0)

    def test_extrato_filtro_categoria(self):
        from caixa_servico import (
            registrar_movimentacao,
            registrar_estorno
        )

        token = self.acessar_caixa()

        uber = self.categoria_id("RECEBIMENTO_UBER")
        noventa_nove = self.categoria_id("RECEBIMENTO_99")

        for categoria, descricao in (
            (uber, "LANCAMENTO_UBER"),
            (noventa_nove, "LANCAMENTO_99")
        ):

            dados = self.dados_padrao(token)

            dados.update({
                "categoria_id": categoria,
                "descricao": descricao
            })

            resposta = self.cliente.post(
                "/caixa/movimentacoes/nova", data=dados
            )

            self.assertEqual(resposta.status_code, 302)

        with closing(self.database.conectar()) as db, db:

            registrar_movimentacao(
                db,
                tipo="ENTRADA",
                valor_centavos=100,
                data_movimento="2026-12-21",
                categoria="Categoria histórica",
                descricao="LANCAMENTO_LEGADO",
                administrador_id=self.admin_id,
                destino="BANCO"
            )

            original = db.execute("""
                SELECT id FROM caixa_movimentacoes
                WHERE categoria_id = ?
            """, (uber,)).fetchone()[0]

            registrar_estorno(
                db,
                movimentacao_id=original,
                administrador_id=self.admin_id,
                motivo="CORRECAO_UBER",
                data_movimento="2026-12-22"
            )

        resposta = self.cliente.get(
            "/caixa/extrato",
            query_string={"categoria_id": uber}
        )

        texto = resposta.get_data(as_text=True)

        self.assertEqual(resposta.status_code, 200)
        self.assertIn("LANCAMENTO_UBER", texto)
        self.assertIn("CORRECAO_UBER", texto)
        self.assertNotIn("LANCAMENTO_99", texto)
        self.assertNotIn("LANCAMENTO_LEGADO", texto)

        resposta = self.cliente.get(
            "/caixa/extrato",
            query_string={
                "categoria_id": "SEM_CATEGORIA"
            }
        )

        texto = resposta.get_data(as_text=True)

        self.assertEqual(resposta.status_code, 200)
        self.assertIn("LANCAMENTO_LEGADO", texto)
        self.assertNotIn("LANCAMENTO_UBER", texto)
        self.assertNotIn("LANCAMENTO_99", texto)

    def test_extrato_filtro_categoria_invalida(self):
        self.acessar_caixa()

        for categoria in ("abc", "-1", "9999999999999999999"):

            resposta = self.cliente.get(
                "/caixa/extrato",
                query_string={"categoria_id": categoria}
            )

            self.assertEqual(resposta.status_code, 400)

    def test_paginacao_preserva_categoria(self):
        from caixa_servico import registrar_movimentacao

        self.acessar_caixa()

        categoria_id = int(
            self.categoria_id("RECEBIMENTO_UBER")
        )

        with closing(self.database.conectar()) as db, db:

            for numero in range(51):

                registrar_movimentacao(
                    db,
                    tipo="ENTRADA",
                    valor_centavos=100,
                    data_movimento="2026-12-21",
                    categoria="",
                    categoria_id=categoria_id,
                    descricao=f"Recebimento {numero + 1}",
                    administrador_id=self.admin_id,
                    destino="BANCO"
                )

        resposta = self.cliente.get(
            "/caixa/extrato",
            query_string={
                "categoria_id": categoria_id
            }
        )

        texto = resposta.get_data(as_text=True)

        self.assertEqual(resposta.status_code, 200)
        self.assertIn("Próxima", texto)
        self.assertIn(
            f"categoria_id={categoria_id}", texto
        )

    def test_relatorio_gerencial_protegido(self):

        resposta = self.cliente.get("/caixa/relatorio")

        self.assertEqual(resposta.status_code, 302)
        self.assertIn("login_admin", resposta.location)

    def test_relatorio_gerencial_com_movimentacoes(self):

        from caixa_servico import (
            registrar_movimentacao,
            registrar_estorno
        )

        self.acessar_caixa()

        categorias = {
            codigo: int(self.categoria_id(codigo))
            for codigo in (
                "RECEBIMENTO_UBER",
                "MANUTENCAO",
                "RECARGA_ELETRICA",
                "TRANSFERENCIA_INTERNA"
            )
        }

        with closing(self.database.conectar()) as db, db:

            motorista = db.execute("""
                INSERT INTO motoristas (nome)
                VALUES ('Motorista Relatório')
            """).lastrowid

            veiculo = db.execute("""
                INSERT INTO veiculos (nome)
                VALUES ('Veículo Relatório')
            """).lastrowid

            def lancar(tipo, valor, categoria, origem=None,
                       destino=None):

                return registrar_movimentacao(
                    db,
                    tipo=tipo,
                    valor_centavos=valor,
                    data_movimento="2026-12-21",
                    categoria="",
                    categoria_id=categorias[categoria],
                    descricao="Movimentação de relatório",
                    administrador_id=self.admin_id,
                    motorista_id=motorista,
                    veiculo_id=veiculo,
                    origem=origem,
                    destino=destino
                )

            lancar(
                "ENTRADA", 80000, "RECEBIMENTO_UBER",
                destino="BANCO"
            )

            lancar(
                "SAIDA", 35000, "MANUTENCAO",
                origem="BANCO"
            )

            recarga = lancar(
                "SAIDA", 6500, "RECARGA_ELETRICA",
                origem="BANCO"
            )

            lancar(
                "TRANSFERENCIA", 10000,
                "TRANSFERENCIA_INTERNA",
                origem="BANCO",
                destino="ESPECIE"
            )

            registrar_estorno(
                db,
                movimentacao_id=recarga,
                administrador_id=self.admin_id,
                motivo="Correção de recarga",
                data_movimento="2026-12-22"
            )

        resposta = self.cliente.get(
            "/caixa/relatorio",
            query_string={
                "inicio": "2026-12-21",
                "fim": "2026-12-27",
                "agrupamento": "semana"
            }
        )

        texto = resposta.get_data(as_text=True)

        self.assertEqual(resposta.status_code, 200)

        for informacao in (
            "R$ 800,00",
            "R$ 415,00",
            "R$ 65,00",
            "R$ 350,00",
            "R$ 450,00",
            "Motorista Relatório",
            "Veículo Relatório",
            "Manutenção",
            "Recebimento Uber"
        ):
            self.assertIn(informacao, texto)

    def test_relatorio_gerencial_vazio(self):

        self.acessar_caixa()

        resposta = self.cliente.get(
            "/caixa/relatorio",
            query_string={
                "inicio": "2026-12-20",
                "fim": "2026-12-28",
                "agrupamento": "semana"
            }
        )

        texto = resposta.get_data(as_text=True)

        self.assertEqual(resposta.status_code, 200)
        self.assertIn("Nenhuma movimentação no período", texto)
        self.assertIn("R$ 0,00", texto)
        self.assertIn("21/12/2026", texto)
        self.assertIn("27/12/2026", texto)

    def test_relatorio_gerencial_periodo_invalido(self):

        self.acessar_caixa()

        cenarios = [
            {
                "inicio": "2026-12-27",
                "fim": "2026-12-21"
            },
            {
                "inicio": "2026-12-01",
                "fim": "2026-12-31",
                "agrupamento": "invalido"
            },
            {
                "inicio": "2026-13-01",
                "fim": "2026-12-31"
            }
        ]

        for filtros in cenarios:

            with self.subTest(filtros=filtros):

                resposta = self.cliente.get(
                    "/caixa/relatorio",
                    query_string=filtros
                )

                self.assertEqual(resposta.status_code, 400)

    def test_relatorio_gerencial_sem_abertura(self):

        self.acessar_caixa()

        with closing(self.database.conectar()) as db, db:

            db.execute("DELETE FROM caixa_abertura")

        resposta = self.cliente.get("/caixa/relatorio")

        self.assertEqual(resposta.status_code, 302)
        self.assertIn("/caixa/abertura", resposta.location)

    def test_relatorio_gerencial_link_painel(self):

        self.acessar_caixa()

        resposta = self.cliente.get("/caixa/")

        texto = resposta.get_data(as_text=True)

        self.assertEqual(resposta.status_code, 200)
        self.assertIn("Relatório gerencial", texto)
        self.assertIn('href="/caixa/relatorio"', texto)

    def test_excel_financeiro_protegido(self):

        resposta = self.cliente.get(
            "/caixa/relatorio/excel"
        )

        self.assertEqual(resposta.status_code, 302)
        self.assertIn("login_admin", resposta.location)

    def test_excel_financeiro_download(self):

        from io import BytesIO
        from openpyxl import load_workbook

        token = self.acessar_caixa()

        resposta = self.cliente.post(
            "/caixa/movimentacoes/nova",
            data=self.dados_padrao(token)
        )

        self.assertEqual(resposta.status_code, 302)

        resposta = self.cliente.get(
            "/caixa/relatorio/excel",
            query_string={
                "inicio": "2026-12-21",
                "fim": "2026-12-27",
                "agrupamento": "semana"
            }
        )

        self.assertEqual(resposta.status_code, 200)

        self.assertIn(
            "spreadsheetml.sheet",
            resposta.content_type
        )

        self.assertIn(
            "attachment",
            resposta.headers["Content-Disposition"]
        )

        self.assertIn(
            "no-store",
            resposta.headers["Cache-Control"]
        )

        wb = load_workbook(BytesIO(resposta.data))

        self.addCleanup(wb.close)

        valores = {
            linha[0]: linha[1]
            for linha in wb["Resumo"].iter_rows(
                min_row=4,
                values_only=True
            )
        }

        self.assertEqual(
            valores["Entradas líquidas"], 1000
        )

        self.assertEqual(
            valores["Saldo final calculado"], 1000
        )

    def test_excel_financeiro_periodo_invalido(self):

        self.acessar_caixa()

        resposta = self.cliente.get(
            "/caixa/relatorio/excel",
            query_string={
                "inicio": "2026-12-27",
                "fim": "2026-12-21",
                "agrupamento": "dia"
            }
        )

        self.assertEqual(resposta.status_code, 400)

    def test_excel_financeiro_sem_abertura(self):

        self.acessar_caixa()

        with closing(self.database.conectar()) as db, db:
            db.execute("DELETE FROM caixa_abertura")

        resposta = self.cliente.get(
            "/caixa/relatorio/excel"
        )

        self.assertEqual(resposta.status_code, 302)
        self.assertIn("/caixa/abertura", resposta.location)


    def test_pdf_financeiro_protegido(self):

        resposta = self.cliente.get(
            "/caixa/relatorio/pdf"
        )

        self.assertEqual(resposta.status_code, 302)
        self.assertIn("login_admin", resposta.location)

    def test_pdf_financeiro_download(self):

        token = self.acessar_caixa()

        resposta = self.cliente.post(
            "/caixa/movimentacoes/nova",
            data=self.dados_padrao(token)
        )

        self.assertEqual(resposta.status_code, 302)

        resposta = self.cliente.get(
            "/caixa/relatorio/pdf",
            query_string={
                "inicio": "2026-12-21",
                "fim": "2026-12-27",
                "agrupamento": "semana"
            }
        )

        self.addCleanup(resposta.close)

        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.mimetype, "application/pdf")

        self.assertIn(
            "attachment",
            resposta.headers["Content-Disposition"]
        )

        self.assertIn(
            "ER_Transporte_Caixa_2026-12-21_a_2026-12-27.pdf",
            resposta.headers["Content-Disposition"]
        )

        self.assertIn(
            "no-store",
            resposta.headers["Cache-Control"]
        )

        self.assertTrue(resposta.data.startswith(b"%PDF-"))

    def test_pdf_financeiro_periodo_invalido(self):

        self.acessar_caixa()

        resposta = self.cliente.get(
            "/caixa/relatorio/pdf",
            query_string={
                "inicio": "2026-12-27",
                "fim": "2026-12-21",
                "agrupamento": "dia"
            }
        )

        self.assertEqual(resposta.status_code, 400)

    def test_pdf_financeiro_sem_abertura(self):

        self.acessar_caixa()

        with closing(self.database.conectar()) as db, db:
            db.execute("DELETE FROM caixa_abertura")

        resposta = self.cliente.get(
            "/caixa/relatorio/pdf"
        )

        self.assertEqual(resposta.status_code, 302)
        self.assertIn("/caixa/abertura", resposta.location)

    def test_pdf_financeiro_link_relatorio(self):

        from html import unescape
        from urllib.parse import urlsplit, parse_qs
        import re

        self.acessar_caixa()

        filtros = {
            "inicio": "2026-12-21",
            "fim": "2026-12-27",
            "agrupamento": "semana"
        }

        resposta = self.cliente.get(
            "/caixa/relatorio",
            query_string=filtros
        )

        self.assertEqual(resposta.status_code, 200)

        texto = resposta.get_data(as_text=True)

        self.assertIn("Exportar PDF", texto)

        link = re.search(
            r'href="(/caixa/relatorio/pdf\?[^"]+)"',
            texto
        )

        self.assertIsNotNone(link)

        parametros = parse_qs(
            urlsplit(unescape(link.group(1))).query
        )

        self.assertEqual(
            parametros,
            {campo: [valor] for campo, valor in filtros.items()}
        )
