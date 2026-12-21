from contextlib import closing

from ambiente_jornadas import AmbienteJornadas


class TestRegrasObrigatorias(AmbienteJornadas):

    CAMPOS_FINANCEIROS = (
        "uber_total", "uber_promocao",
        "uber_dinheiro", "uber_pix",
        "99_total", "99_promocao",
        "99_dinheiro", "99_pix",
        "corridas_particulares", "particulares_dinheiro",
        "particulares_pix", "pix_empresa",
        "recarga", "combustivel", "outras_despesas"
    )

    def dados_inicio(self, token, km="1150"):
        dados = {
            "acao": "iniciar",
            "csrf_token": token,
            "km_inicial": km,
            "bateria_inicial": "80",
            "foto_km_inicial": self.foto_teste()
        }

        for item in (
            "retrovisores", "farol_alto", "seta_dianteira",
            "seta_traseira", "luz_freio", "brake_light",
            "pneus", "avarias_bancos", "avarias_painel",
            "riscos_portas", "outras_avarias"
        ):
            dados[item] = "sim"

        return dados

    def conferir_bloqueio(self, dados, mensagem):
        resposta = self.cliente.post("/jornada", data=dados)
        self.assertEqual(resposta.status_code, 302)
        self.assertTrue(
            resposta.headers["Location"].endswith("/motorista")
        )

        with self.cliente.session_transaction() as sessao:
            avisos = sessao.pop("_flashes", [])

            self.assertTrue(
                any(mensagem in texto for _, texto in avisos),
                avisos
            )

    def conferir_jornada_aberta(self):
        with closing(self.database.conectar()) as db:
            jornada = db.execute(
                "SELECT id, status, foto_km_final FROM jornadas "
                "WHERE motorista_id = ?",
                (self.motoristas[0],)
            ).fetchone()

            self.assertEqual(jornada["status"], "EM_ANDAMENTO")
            self.assertIsNone(jornada["foto_km_final"])

            for tabela in ("ganhos", "despesas"):
                total = db.execute(
                    f"SELECT COUNT(*) FROM {tabela} "
                    "WHERE jornada_id = ?",
                    (jornada["id"],)
                ).fetchone()[0]

                self.assertEqual(total, 0)

    def conferir_segundo_sem_jornada(self):
        with closing(self.database.conectar()) as db:
            total = db.execute(
                "SELECT COUNT(*) FROM jornadas WHERE motorista_id = ?",
                (self.motoristas[1],)
            ).fetchone()[0]

            self.assertEqual(total, 0)

    def test_campos_financeiros_obrigatorios(self):
        token = self.acessar_motorista(1)

        for campo in self.CAMPOS_FINANCEIROS:
            for ausente in (False, True):
                with self.subTest(campo=campo, ausente=ausente):
                    dados = self.dados_encerramento(token)

                    if ausente:
                        dados.pop(campo)
                    else:
                        dados[campo] = ""

                    self.conferir_bloqueio(
                        dados, "Confira os valores financeiros"
                    )

                    self.conferir_jornada_aberta()

    def test_valores_zero_permitidos(self):
        token = self.acessar_motorista(1)
        dados = self.dados_encerramento(token)

        for campo in self.CAMPOS_FINANCEIROS:
            dados[campo] = "0"

        dados["bateria_final"] = "0"
        dados["observacoes"] = "Uso pessoal autorizado"

        resposta = self.cliente.post("/jornada", data=dados)

        self.assertEqual(resposta.status_code, 302)

        with closing(self.database.conectar()) as db:
            jornada = db.execute(
                "SELECT * FROM jornadas WHERE motorista_id = ?",
                (self.motoristas[0],)
            ).fetchone()

            self.assertEqual(jornada["status"], "ENCERRADA")
            self.assertEqual(jornada["bateria_final"], 0)
            self.assertEqual(jornada["observacoes"], "Uso pessoal autorizado")
            self.assertTrue(jornada["foto_km_final"])

    def test_foto_final_obrigatoria(self):
        token = self.acessar_motorista(1)
        dados = self.dados_encerramento(token)
        dados.pop("foto_km_final")

        self.conferir_bloqueio(dados, "foto final")
        self.conferir_jornada_aberta()

    def test_foto_inicial_obrigatoria(self):
        self.encerrar_jornada_padrao()
        token = self.acessar_motorista(2)

        dados = self.dados_inicio(token)
        dados.pop("foto_km_inicial")

        self.conferir_bloqueio(dados, "foto inicial")
        self.conferir_segundo_sem_jornada()

    def test_historico_km_por_veiculo(self):
        self.encerrar_jornada_padrao()
        token = self.acessar_motorista(2)

        for km in ("1100", "11500"):
            with self.subTest(km=km):
                dados = self.dados_inicio(token, km)

                self.conferir_bloqueio(
                    dados, "Quilometragem incompatível"
                )

                self.conferir_segundo_sem_jornada()

        dados = self.dados_inicio(token, "1150")
        resposta = self.cliente.post("/jornada", data=dados)

        self.assertEqual(resposta.status_code, 302)

        with closing(self.database.conectar()) as db:
            jornada = db.execute(
                "SELECT * FROM jornadas WHERE motorista_id = ?",
                (self.motoristas[1],)
            ).fetchone()

            self.assertIsNotNone(jornada)
            self.assertEqual(jornada["status"], "EM_ANDAMENTO")
            self.assertEqual(jornada["km_inicial"], 1150)
            self.assertTrue(jornada["foto_km_inicial"])

    def test_bateria_obrigatoria(self):
        token = self.acessar_motorista(1)
        dados = self.dados_encerramento(token)
        dados["bateria_final"] = ""

        self.conferir_bloqueio(dados, "bateria finais")
        self.conferir_jornada_aberta()

        self.encerrar_jornada_padrao()
        token = self.acessar_motorista(2)
        dados = self.dados_inicio(token)
        dados["bateria_inicial"] = ""

        self.conferir_bloqueio(dados, "bateria inicial")
        self.conferir_segundo_sem_jornada()

    def test_deslocamento_sem_justificativa(self):
        token = self.acessar_motorista(1)
        dados = self.dados_encerramento(token)

        for campo in self.CAMPOS_FINANCEIROS:
            dados[campo] = "0"

        self.conferir_bloqueio(dados, "Justifique o deslocamento")
        self.conferir_jornada_aberta()

    def test_regularizacao_preserva_historico(self):
        self.encerrar_jornada_padrao()

        with closing(self.database.conectar()) as db:
            with db:
                jornada = db.execute(
                    "SELECT id FROM jornadas WHERE motorista_id = ?",
                    (self.motoristas[0],)
                ).fetchone()

                admin = db.execute("""
                    INSERT INTO administradores
                    (usuario, senha_hash, ativo)
                    VALUES ('admin_regularizacao', 'hash_teste', 1)
                """).lastrowid

                db.execute("""
                    INSERT INTO km_regularizacoes
                    (veiculo_id, jornada_referencia_id,
                     km_anterior, km_regularizado,
                     motivo, administrador_id)
                    VALUES (?, ?, 1150, 1200, ?, ?)
                """, (
                    self.veiculo_id, jornada["id"],
                    "Uso pessoal autorizado", admin
                ))

        token = self.acessar_motorista(2)

        self.conferir_bloqueio(
            self.dados_inicio(token, "1150"),
            "Quilometragem incompatível"
        )

        self.conferir_segundo_sem_jornada()

        resposta = self.cliente.post(
            "/jornada", data=self.dados_inicio(token, "1200")
        )

        self.assertEqual(resposta.status_code, 302)

        with closing(self.database.conectar()) as db:
            anterior = db.execute(
                "SELECT km_final FROM jornadas WHERE motorista_id = ?",
                (self.motoristas[0],)
            ).fetchone()

            atual = db.execute(
                "SELECT km_inicial, status FROM jornadas WHERE motorista_id = ?",
                (self.motoristas[1],)
            ).fetchone()

            self.assertEqual(anterior["km_final"], 1150)
            self.assertEqual(atual["km_inicial"], 1200)
            self.assertEqual(atual["status"], "EM_ANDAMENTO")
