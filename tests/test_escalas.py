"""Testes de atribuicao e reativacao de escalas."""

from ambiente_flask import AmbienteFlask, extrair_csrf
from werkzeug.security import generate_password_hash


class TestEscalas(AmbienteFlask):

    def setUp(self):
        super().setUp()

        db = self.database.conectar()

        try:
            with db:
                self.motorista_id = db.execute("""
                    INSERT INTO motoristas (nome, ativo)
                    VALUES ('Motorista Reativacao Teste', 1)
                """).lastrowid

                self.veiculo_id = db.execute("""
                    INSERT INTO veiculos (nome, ativo)
                    VALUES ('Veiculo Escala Teste', 1)
                """).lastrowid

                db.execute("""
                    INSERT INTO acessos
                    (motorista_id, usuario, senha_hash, ativo)
                    VALUES (?, 'reativacao_teste', 'hash_teste', 1)
                """, (self.motorista_id,))

                db.execute("""
                    INSERT INTO escalas
                    (motorista_id, veiculo_id,
                     hora_inicio, hora_fim, ativo)
                    VALUES (?, ?, '06:00', '14:00', 1)
                """, (self.motorista_id, self.veiculo_id))

                self.admin_id = db.execute("""
                    INSERT INTO administradores
                    (usuario, senha_hash, ativo)
                    VALUES (?, ?, 1)
                """, (
                    "admin_escalas_teste",
                    generate_password_hash("senha_teste")
                )).lastrowid

        finally:
            db.close()

    def consultar(self, sql, parametros=()):
        db = self.database.conectar()
        try:
            return db.execute(sql, parametros).fetchall()
        finally:
            db.close()

    def escalas_ativas(self):
        return self.consultar("""
            SELECT * FROM escalas
            WHERE motorista_id = ? AND ativo = 1
        """, (self.motorista_id,))

    def acessar_admin(self):
        with self.cliente.session_transaction() as sessao:
            sessao.clear()

        login = self.cliente.get("/login_admin")
        self.assertEqual(login.status_code, 200)

        resposta = self.cliente.post("/login_admin", data={
            "usuario": "admin_escalas_teste",
            "senha": "senha_teste",
            "csrf_token": extrair_csrf(login.data)
        })

        self.assertEqual(resposta.status_code, 302)
        self.assertTrue(
            resposta.headers["Location"].endswith("/painel_admin")
        )

        with self.cliente.session_transaction() as sessao:
            self.assertEqual(
                sessao.get("administrador_id"), self.admin_id
            )

        pagina = self.cliente.get("/painel_admin")
        self.assertEqual(pagina.status_code, 200)

        return extrair_csrf(pagina.data)

    def enviar(self, rota, dados):
        dados = dict(dados)
        dados["csrf_token"] = self.acessar_admin()

        resposta = self.cliente.post(rota, data=dados)
        self.assertEqual(resposta.status_code, 302)
        return resposta

    def desativar(self):
        self.enviar("/desativar_motorista", {
            "motorista_id": str(self.motorista_id)
        })

    def reativar(self):
        self.enviar("/reativar_motorista", {
            "motorista_id": str(self.motorista_id)
        })

    def salvar_escala(self, **alteracoes):
        dados = {
            "motorista_id": str(self.motorista_id),
            "veiculo_id": str(self.veiculo_id),
            "hora_inicio": "16:00",
            "hora_fim": "02:00"
        }
        dados.update(alteracoes)
        return self.enviar("/editar_escala", dados)

    def test_desativacao_remove_escala_ativa(self):
        self.desativar()
        self.assertEqual(len(self.escalas_ativas()), 0)

        motorista = self.consultar("""
            SELECT ativo FROM motoristas WHERE id = ?
        """, (self.motorista_id,))[0]

        self.assertEqual(motorista["ativo"], 0)

    def test_reativacao_sem_escala_aparece_painel(self):
        self.desativar()
        self.reativar()

        self.assertEqual(len(self.escalas_ativas()), 0)

        motorista = self.consultar("""
            SELECT ativo FROM motoristas WHERE id = ?
        """, (self.motorista_id,))[0]

        self.assertEqual(motorista["ativo"], 1)

        self.acessar_admin()
        pagina = self.cliente.get("/painel_admin")

        self.assertIn(
            b"Motorista Reativacao Teste", pagina.data
        )
        self.assertIn(
            b"Sem escala definida", pagina.data
        )

    def test_atribuir_nova_escala(self):
        self.desativar()
        self.reativar()
        self.salvar_escala()

        escalas = self.escalas_ativas()

        self.assertEqual(len(escalas), 1)
        self.assertEqual(
            escalas[0]["veiculo_id"], self.veiculo_id
        )
        self.assertEqual(escalas[0]["hora_inicio"], "16:00")
        self.assertEqual(escalas[0]["hora_fim"], "02:00")

    def test_edicao_nao_duplica_escala(self):
        self.salvar_escala()
        primeira = self.escalas_ativas()[0]["id"]

        self.salvar_escala(hora_inicio="17:00")

        escalas = self.escalas_ativas()

        self.assertEqual(len(escalas), 1)
        self.assertEqual(escalas[0]["id"], primeira)
        self.assertEqual(escalas[0]["hora_inicio"], "17:00")

    def test_motorista_inativo_rejeitado(self):
        self.desativar()
        self.salvar_escala()
        self.assertEqual(len(self.escalas_ativas()), 0)

        with self.cliente.session_transaction() as sessao:
            mensagens = sessao.get("_flashes", [])

            self.assertTrue(any(
                'Motorista ou veículo inativo ou inválido.' in aviso
                for _, aviso in mensagens
            ))


    def test_veiculo_inativo_rejeitado(self):
        self.desativar()
        self.reativar()

        db = self.database.conectar()
        try:
            with db:
                db.execute("""
                    UPDATE veiculos SET ativo = 0
                    WHERE id = ?
                """, (self.veiculo_id,))
        finally:
            db.close()

        self.salvar_escala()
        self.assertEqual(len(self.escalas_ativas()), 0)

        with self.cliente.session_transaction() as sessao:
            mensagens = sessao.get("_flashes", [])

            self.assertTrue(any(
                'Motorista ou veículo inativo ou inválido.' in aviso
                for _, aviso in mensagens
            ))


    def test_horario_invalido_rejeitado(self):
        self.desativar()
        self.reativar()
        self.salvar_escala(hora_inicio="25:00")
        self.assertEqual(len(self.escalas_ativas()), 0)

        with self.cliente.session_transaction() as sessao:
            mensagens = sessao.get("_flashes", [])

            self.assertTrue(any(
                'Informe horários válidos.' in aviso
                for _, aviso in mensagens
            ))


    def test_preservacao_do_historico(self):
        db = self.database.conectar()
        try:
            with db:
                jornada_id = db.execute("""
                    INSERT INTO jornadas
                    (motorista_id, veiculo_id,
                     data_inicio, data_fim,
                     km_inicial, km_final, status)
                    VALUES (?, ?, '2026-11-23T06:00:00',
                            '2026-11-23T14:00:00',
                            1000, 1200, 'ENCERRADA')
                """, (
                    self.motorista_id, self.veiculo_id
                )).lastrowid
        finally:
            db.close()

        antes = dict(self.consultar("""
            SELECT * FROM jornadas WHERE id = ?
        """, (jornada_id,))[0])

        self.desativar()
        self.reativar()
        self.salvar_escala()

        depois = dict(self.consultar("""
            SELECT * FROM jornadas WHERE id = ?
        """, (jornada_id,))[0])

        self.assertEqual(antes, depois)
