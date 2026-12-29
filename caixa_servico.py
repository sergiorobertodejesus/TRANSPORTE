def consultar_saldos(db):
    linhas = db.execute("""
        SELECT
            c.id,
            c.codigo,
            c.nome,
            COALESCE(SUM(
                CASE
                    WHEN m.conta_destino_id = c.id
                        THEN m.valor_centavos
                    WHEN m.conta_origem_id = c.id
                        THEN -m.valor_centavos
                    ELSE 0
                END
            ), 0) AS saldo_centavos

        FROM caixa_contas c

        LEFT JOIN caixa_movimentacoes m
            ON m.conta_origem_id = c.id
            OR m.conta_destino_id = c.id

        GROUP BY c.id, c.codigo, c.nome
        ORDER BY c.id
    """).fetchall()

    return [
        {
            "id": linha[0],
            "codigo": linha[1],
            "nome": linha[2],
            "saldo_centavos": linha[3]
        }
        for linha in linhas
    ]


def registrar_movimentacao(
    db, *,
    tipo,
    valor_centavos,
    data_movimento,
    categoria,
    descricao,
    administrador_id,
    origem=None,
    destino=None,
    motorista_id=None,
    veiculo_id=None,
    categoria_id=None
):
    from datetime import date

    if tipo not in ("ENTRADA", "SAIDA", "TRANSFERENCIA"):
        raise ValueError("Tipo de movimentação inválido.")

    if type(valor_centavos) is not int or valor_centavos <= 0:
        raise ValueError("Informe um valor positivo em centavos.")

    if date.fromisoformat(data_movimento).isoformat() != data_movimento:
        raise ValueError("Data inválida.")

    abertura = consultar_abertura(db)

    if abertura is None:
        raise ValueError("Realize a abertura do caixa primeiro.")

    if data_movimento < abertura["data_abertura"]:
        raise ValueError("Não é permitido lançar antes da abertura do caixa.")


    if categoria_id is not None:

        if (
            type(categoria_id) is not int
            or not 1 <= categoria_id <= 2**63 - 1
        ):
            raise ValueError("Categoria inválida.")

        registro_categoria = db.execute("""
            SELECT nome FROM caixa_categorias
            WHERE id = ?
              AND tipo = ?
              AND ativo = 1
        """, (categoria_id, tipo)).fetchone()

        if registro_categoria is None:
            raise ValueError(
                "Categoria inválida para este tipo de movimentação."
            )

        categoria = registro_categoria[0]

    if not categoria.strip() or not descricao.strip():
        raise ValueError("Categoria e descrição são obrigatórias.")

    def obter_conta(codigo):
        if codigo is None:
            return None

        conta = db.execute("""
            SELECT id FROM caixa_contas
            WHERE codigo = ? AND ativo = 1
        """, (codigo,)).fetchone()

        if conta is None:
            raise ValueError("Conta inválida ou inativa.")

        return conta[0]

    origem_id = obter_conta(origem)
    destino_id = obter_conta(destino)

    for tabela, identificador, nome in (
        ("motoristas", motorista_id, "Motorista"),
        ("veiculos", veiculo_id, "Veículo")
    ):
        if identificador is None:
            continue

        if (
            type(identificador) is not int
            or not 1 <= identificador <= 2**63 - 1
        ):
            raise ValueError(f"{nome} inválido.")

        registro = db.execute(
            f"SELECT id FROM {tabela} WHERE id = ?",
            (identificador,)
        ).fetchone()

        if registro is None:
            raise ValueError(f"{nome} não encontrado.")


    if tipo == "ENTRADA":
        if origem_id is not None or destino_id is None:
            raise ValueError("Entrada exige somente conta de destino.")

    elif tipo == "SAIDA":
        if origem_id is None or destino_id is not None:
            raise ValueError("Saída exige somente conta de origem.")

    elif tipo == "TRANSFERENCIA":
        if (
            origem_id is None
            or destino_id is None
            or origem_id == destino_id
        ):
            raise ValueError("Informe duas contas diferentes.")

    administrador = db.execute("""
        SELECT id FROM administradores
        WHERE id = ? AND ativo = 1
    """, (administrador_id,)).fetchone()

    if administrador is None:
        raise ValueError("Administrador inválido ou inativo.")

    cursor = db.execute("""
        INSERT INTO caixa_movimentacoes (
            tipo,
            valor_centavos,
            data_movimento,
            categoria,
            categoria_id,
            descricao,
            conta_origem_id,
            conta_destino_id,
            administrador_id,
            motorista_id,
            veiculo_id
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        tipo,
        valor_centavos,
        data_movimento,
        categoria.strip(),
        categoria_id,
        descricao.strip(),
        origem_id,
        destino_id,
        administrador_id,
        motorista_id,
        veiculo_id
    ))

    return cursor.lastrowid


def consultar_movimentacoes(
    db, *,
    inicio=None,
    fim=None,
    tipo=None,
    conta=None,
    motorista_id=None,
    veiculo_id=None,
    categoria_id=None,
    sem_categoria=False,
    limite=51,
    deslocamento=0
):
    from datetime import date

    for valor in (inicio, fim):
        if valor and date.fromisoformat(valor).isoformat() != valor:
            raise ValueError("Data inválida.")

    if inicio and fim and inicio > fim:
        raise ValueError("A data inicial não pode superar a final.")

    if tipo and tipo not in (
        "ENTRADA", "SAIDA", "TRANSFERENCIA",
        "SALDO_INICIAL", "ESTORNO"
    ):
        raise ValueError("Tipo de movimentação inválido.")

    if type(limite) is not int or not 1 <= limite <= 101:
        raise ValueError("Limite inválido.")

    if type(deslocamento) is not int or not 0 <= deslocamento <= 5000000:
        raise ValueError("Página inválida.")

    filtros = []
    parametros = []

    if inicio:
        filtros.append("m.data_movimento >= ?")
        parametros.append(inicio)

    if fim:
        filtros.append("m.data_movimento <= ?")
        parametros.append(fim)

    if tipo:
        filtros.append("m.tipo = ?")
        parametros.append(tipo)

    if conta:
        filtros.append("(origem.codigo = ? OR destino.codigo = ?)")
        parametros.extend((conta, conta))


    for campo, identificador in (
        ("motorista_id", motorista_id),
        ("veiculo_id", veiculo_id)
    ):
        if identificador is not None:

            if (
                type(identificador) is not int
                or not 1 <= identificador <= 2**63 - 1
            ):
                raise ValueError("Vínculo inválido.")

            filtros.append(f"m.{campo} = ?")
            parametros.append(identificador)


    if categoria_id is not None:

        if (
            type(categoria_id) is not int
            or not 1 <= categoria_id <= 2**63 - 1
        ):
            raise ValueError("Categoria inválida.")

        filtros.append("m.categoria_id = ?")
        parametros.append(categoria_id)

    if sem_categoria:

        if categoria_id is not None:
            raise ValueError("Filtros de categoria incompatíveis.")

        filtros.append(
            "m.categoria_id IS NULL "
            "AND m.tipo <> 'SALDO_INICIAL'"
        )

    condicao = ""
    if filtros:
        condicao = "WHERE " + " AND ".join(filtros)

    cursor = db.execute(f"""
        SELECT
            m.id,
            m.estorno_de_id,
            EXISTS (
                SELECT 1 FROM caixa_movimentacoes e
                WHERE e.estorno_de_id = m.id
            ) AS estornado,
            m.tipo,
            m.data_movimento,
            m.valor_centavos,
            m.categoria,
            m.categoria_id,
            m.descricao,
            origem.nome AS origem,
            destino.nome AS destino,
            a.usuario AS administrador,
            m.motorista_id,
            m.veiculo_id,
            motorista.nome AS motorista,
            veiculo.nome AS veiculo

        FROM caixa_movimentacoes m

        LEFT JOIN caixa_contas origem
            ON origem.id = m.conta_origem_id

        LEFT JOIN caixa_contas destino
            ON destino.id = m.conta_destino_id


        LEFT JOIN motoristas motorista
            ON motorista.id = m.motorista_id

        LEFT JOIN veiculos veiculo
            ON veiculo.id = m.veiculo_id

        JOIN administradores a
            ON a.id = m.administrador_id

        {condicao}

        ORDER BY m.data_movimento DESC, m.id DESC

        LIMIT ? OFFSET ?
    """, (*parametros, limite, deslocamento))

    colunas = [coluna[0] for coluna in cursor.description]

    return [
        dict(zip(colunas, linha))
        for linha in cursor.fetchall()
    ]


def consultar_abertura(db):
    cursor = db.execute("""
        SELECT * FROM caixa_abertura WHERE id = 1
    """)

    linha = cursor.fetchone()

    if linha is None:
        return None

    colunas = [coluna[0] for coluna in cursor.description]
    return dict(zip(colunas, linha))


def abrir_caixa(
    db, *,
    saldo_banco_centavos,
    saldo_especie_centavos,
    data_abertura,
    descricao,
    administrador_id
):
    from datetime import date

    if consultar_abertura(db) is not None:
        raise ValueError("O caixa já foi aberto.")

    if db.execute("""
        SELECT COUNT(*) FROM caixa_movimentacoes
    """).fetchone()[0]:
        raise ValueError("Existem movimentações anteriores à abertura.")

    if type(saldo_banco_centavos) is not int:
        raise ValueError("Saldo bancário inválido.")

    if type(saldo_especie_centavos) is not int or saldo_especie_centavos < 0:
        raise ValueError("O caixa físico não aceita saldo negativo.")

    if max(abs(saldo_banco_centavos), saldo_especie_centavos) > 99999999999999:
        raise ValueError("Saldo acima do limite permitido.")

    if date.fromisoformat(data_abertura).isoformat() != data_abertura:
        raise ValueError("Data de abertura inválida.")

    if not descricao.strip() or len(descricao) > 250:
        raise ValueError("Informe a descrição da abertura.")

    admin = db.execute("""
        SELECT id FROM administradores
        WHERE id = ? AND ativo = 1
    """, (administrador_id,)).fetchone()

    if admin is None:
        raise ValueError("Administrador inválido.")

    contas = {
        linha[0]: linha[1]
        for linha in db.execute("""
            SELECT codigo, id FROM caixa_contas
            WHERE ativo = 1
        """)
    }

    if not {"BANCO", "ESPECIE"}.issubset(contas):
        raise ValueError("Contas obrigatórias não encontradas.")

    db.execute("""
        INSERT INTO caixa_abertura (
            id, data_abertura, saldo_banco_centavos,
            saldo_especie_centavos, descricao, administrador_id
        )
        VALUES (1, ?, ?, ?, ?, ?)
    """, (
        data_abertura,
        saldo_banco_centavos,
        saldo_especie_centavos,
        descricao.strip(),
        administrador_id
    ))

    for codigo, saldo in (
        ("BANCO", saldo_banco_centavos),
        ("ESPECIE", saldo_especie_centavos)
    ):
        if saldo == 0:
            continue

        origem = contas[codigo] if saldo < 0 else None
        destino = contas[codigo] if saldo > 0 else None

        db.execute("""
            INSERT INTO caixa_movimentacoes (
                tipo, valor_centavos, data_movimento,
                categoria, descricao,
                conta_origem_id, conta_destino_id,
                administrador_id
            )
            VALUES ('SALDO_INICIAL', ?, ?, 'ABERTURA', ?, ?, ?, ?)
        """, (
            abs(saldo),
            data_abertura,
            descricao.strip(),
            origem,
            destino,
            administrador_id
        ))


def consultar_movimentacao(db, movimentacao_id):
    cursor = db.execute("""
        SELECT
            m.*,
            origem.nome AS origem,
            destino.nome AS destino,
            a.usuario AS administrador,
            motorista.nome AS motorista,
            veiculo.nome AS veiculo,
            EXISTS (
                SELECT 1 FROM caixa_movimentacoes e
                WHERE e.estorno_de_id = m.id
            ) AS estornado

        FROM caixa_movimentacoes m

        LEFT JOIN caixa_contas origem
            ON origem.id = m.conta_origem_id

        LEFT JOIN caixa_contas destino
            ON destino.id = m.conta_destino_id


        LEFT JOIN motoristas motorista
            ON motorista.id = m.motorista_id

        LEFT JOIN veiculos veiculo
            ON veiculo.id = m.veiculo_id

        JOIN administradores a
            ON a.id = m.administrador_id

        WHERE m.id = ?
    """, (movimentacao_id,))

    linha = cursor.fetchone()

    if linha is None:
        return None

    colunas = [coluna[0] for coluna in cursor.description]
    return dict(zip(colunas, linha))


def registrar_estorno(
    db, *,
    movimentacao_id,
    administrador_id,
    motivo,
    data_movimento
):
    from datetime import date

    if consultar_abertura(db) is None:
        raise ValueError("O caixa ainda não foi aberto.")

    if not motivo.strip() or len(motivo) > 250:
        raise ValueError("Informe o motivo do estorno.")

    if date.fromisoformat(data_movimento).isoformat() != data_movimento:
        raise ValueError("Data inválida.")

    original = consultar_movimentacao(db, movimentacao_id)

    if original is None:
        raise ValueError("Movimentação não encontrada.")

    if original["tipo"] not in (
        "ENTRADA", "SAIDA", "TRANSFERENCIA"
    ):
        raise ValueError("Este tipo não permite estorno.")

    if original["estornado"]:
        raise ValueError("Movimentação já estornada.")

    if data_movimento < original["data_movimento"]:
        raise ValueError("A data do estorno não pode ser anterior ao lançamento.")

    administrador = db.execute("""
        SELECT id FROM administradores
        WHERE id = ? AND ativo = 1
    """, (administrador_id,)).fetchone()

    if administrador is None:
        raise ValueError("Administrador inválido.")

    cursor = db.execute("""
        INSERT INTO caixa_movimentacoes (
            tipo, valor_centavos, data_movimento,
            categoria, categoria_id, descricao,
            conta_origem_id, conta_destino_id,
            administrador_id, motorista_id, veiculo_id,
            jornada_id, despesa_id, estorno_de_id
        )
        VALUES (
            'ESTORNO', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
        )
    """, (
        original["valor_centavos"],
        data_movimento,
        original["categoria"],
        original["categoria_id"],
        motivo.strip(),
        original["conta_destino_id"],
        original["conta_origem_id"],
        administrador_id,
        original["motorista_id"],
        original["veiculo_id"],
        original["jornada_id"],
        original["despesa_id"],
        original["id"]
    ))

    return cursor.lastrowid


def consultar_conciliacao(db, *, inicio, fim):
    from datetime import date

    for valor in (inicio, fim):
        if date.fromisoformat(valor).isoformat() != valor:
            raise ValueError("Data inválida.")

    if inicio > fim:
        raise ValueError("O início não pode superar o fim.")

    abertura = consultar_abertura(db)

    if abertura is None:
        raise ValueError("O caixa ainda não foi aberto.")

    if inicio < abertura["data_abertura"]:
        raise ValueError(
            "O período não pode começar antes da abertura."
        )

    linhas = db.execute("""
        SELECT
            c.id,
            c.codigo,
            c.nome,

            COALESCE(SUM(
                CASE
                    WHEN m.data_movimento < ?
                         OR m.tipo = 'SALDO_INICIAL'
                    THEN
                        CASE
                            WHEN m.conta_destino_id = c.id
                                THEN m.valor_centavos
                            WHEN m.conta_origem_id = c.id
                                THEN -m.valor_centavos
                            ELSE 0
                        END
                    ELSE 0
                END
            ), 0) AS saldo_inicial,

            COALESCE(SUM(
                CASE
                    WHEN m.data_movimento >= ?
                         AND m.tipo <> 'SALDO_INICIAL'
                         AND m.conta_destino_id = c.id
                    THEN m.valor_centavos
                    ELSE 0
                END
            ), 0) AS creditos,

            COALESCE(SUM(
                CASE
                    WHEN m.data_movimento >= ?
                         AND m.tipo <> 'SALDO_INICIAL'
                         AND m.conta_origem_id = c.id
                    THEN m.valor_centavos
                    ELSE 0
                END
            ), 0) AS debitos

        FROM caixa_contas c

        LEFT JOIN caixa_movimentacoes m
            ON (
                m.conta_origem_id = c.id
                OR m.conta_destino_id = c.id
            )
            AND m.data_movimento <= ?

        GROUP BY c.id, c.codigo, c.nome

        ORDER BY c.id
    """, (inicio, inicio, inicio, fim)).fetchall()

    return [
        {
            "id": linha[0],
            "codigo": linha[1],
            "nome": linha[2],
            "saldo_inicial_centavos": linha[3],
            "creditos_centavos": linha[4],
            "debitos_centavos": linha[5],
            "saldo_calculado_centavos": (
                linha[3] + linha[4] - linha[5]
            )
        }
        for linha in linhas
    ]


def registrar_fechamento(
    db, *,
    inicio,
    fim,
    saldos_conferidos,
    administrador_id,
    justificativa=""
):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    hoje = datetime.now(
        ZoneInfo("America/Sao_Paulo")
    ).date().isoformat()

    if fim > hoje:
        raise ValueError("Não é permitido fechar um período futuro.")

    if not isinstance(justificativa, str):
        raise ValueError("Justificativa inválida.")

    justificativa = justificativa.strip()

    if len(justificativa) > 250:
        raise ValueError("Justificativa muito longa.")

    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")

    contas = consultar_conciliacao(
        db, inicio=inicio, fim=fim
    )

    administrador = db.execute("""
        SELECT id FROM administradores
        WHERE id = ? AND ativo = 1
    """, (administrador_id,)).fetchone()

    if administrador is None:
        raise ValueError("Administrador inválido ou inativo.")

    if (
        not isinstance(saldos_conferidos, dict)
        or set(saldos_conferidos) != {
            conta["codigo"] for conta in contas
        }
    ):
        raise ValueError("Informe os saldos de todas as contas.")

    tem_divergencia = False

    for conta in contas:
        saldo = saldos_conferidos[conta["codigo"]]

        if type(saldo) is not int:
            raise ValueError("Informe valores válidos em centavos.")

        if conta["codigo"] == "ESPECIE" and saldo < 0:
            raise ValueError("O caixa físico não pode ser negativo.")

        if saldo != conta["saldo_calculado_centavos"]:
            tem_divergencia = True

    versao = db.execute("""
        SELECT COALESCE(MAX(versao), 0) + 1
        FROM caixa_fechamentos
        WHERE data_inicio = ? AND data_fim = ?
    """, (inicio, fim)).fetchone()[0]

    if (tem_divergencia or versao > 1) and not justificativa:
        raise ValueError(
            "Informe uma justificativa para divergência ou revisão."
        )

    ultimo_movimento = db.execute("""
        SELECT COALESCE(MAX(id), 0)
        FROM caixa_movimentacoes
    """).fetchone()[0]

    cursor = db.execute("""
        INSERT INTO caixa_fechamentos (
            data_inicio,
            data_fim,
            versao,
            administrador_id,
            justificativa,
            ultimo_movimento_id
        )
        VALUES (?, ?, ?, ?, ?, ?)
    """, (
        inicio,
        fim,
        versao,
        administrador_id,
        justificativa,
        ultimo_movimento
    ))

    fechamento_id = cursor.lastrowid

    db.executemany("""
        INSERT INTO caixa_fechamento_contas (
            fechamento_id,
            conta_id,
            saldo_inicial_centavos,
            creditos_centavos,
            debitos_centavos,
            saldo_calculado_centavos,
            saldo_conferido_centavos
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, [
        (
            fechamento_id,
            conta["id"],
            conta["saldo_inicial_centavos"],
            conta["creditos_centavos"],
            conta["debitos_centavos"],
            conta["saldo_calculado_centavos"],
            saldos_conferidos[conta["codigo"]]
        )
        for conta in contas
    ])

    return fechamento_id


def consultar_fechamentos(
    db, *,
    fechamento_id=None,
    limite=None,
    deslocamento=0
):
    if limite is not None and (
        type(limite) is not int or not 1 <= limite <= 101
    ):
        raise ValueError("Limite inválido.")

    if type(deslocamento) is not int or deslocamento < 0:
        raise ValueError("Deslocamento inválido.")

    cursor = db.execute("""
        SELECT
            f.*,
            a.usuario AS administrador,

            EXISTS (
                SELECT 1
                FROM caixa_fechamento_contas fc
                WHERE fc.fechamento_id = f.id
                  AND fc.saldo_conferido_centavos
                      <> fc.saldo_calculado_centavos
            ) AS tem_divergencia,

            NOT EXISTS (
                SELECT 1
                FROM caixa_fechamentos posterior
                WHERE posterior.data_inicio = f.data_inicio
                  AND posterior.data_fim = f.data_fim
                  AND posterior.versao > f.versao
            ) AS versao_atual,

            EXISTS (
                SELECT 1
                FROM caixa_movimentacoes m
                WHERE m.id > f.ultimo_movimento_id
                  AND m.data_movimento <= f.data_fim
            ) AS revisao_necessaria

        FROM caixa_fechamentos f

        JOIN administradores a
            ON a.id = f.administrador_id

        WHERE (? IS NULL OR f.id = ?)

        ORDER BY f.data_fim DESC, f.versao DESC, f.id DESC

        LIMIT ? OFFSET ?
    """, (
        fechamento_id,
        fechamento_id,
        limite if limite is not None else -1,
        deslocamento
    ))

    colunas = [
        coluna[0] for coluna in cursor.description
    ]

    return [
        dict(zip(colunas, linha))
        for linha in cursor.fetchall()
    ]



def consultar_fechamento(db, fechamento_id):
    registros = consultar_fechamentos(
        db,
        fechamento_id=fechamento_id,
        limite=1
    )

    if not registros:
        return None

    fechamento = registros[0]

    cursor = db.execute("""
        SELECT
            c.codigo,
            c.nome,
            fc.*,
            (
                fc.saldo_conferido_centavos
                - fc.saldo_calculado_centavos
            ) AS diferenca_centavos

        FROM caixa_fechamento_contas fc

        JOIN caixa_contas c
            ON c.id = fc.conta_id

        WHERE fc.fechamento_id = ?

        ORDER BY c.id
    """, (fechamento_id,))

    colunas = [
        coluna[0] for coluna in cursor.description
    ]

    fechamento["contas"] = [
        dict(zip(colunas, linha))
        for linha in cursor.fetchall()
    ]

    return fechamento



def consultar_categorias(db, *, tipo=None, somente_ativas=True):

    if tipo is not None and tipo not in (
        "ENTRADA", "SAIDA", "TRANSFERENCIA"
    ):
        raise ValueError("Tipo de categoria inválido.")

    linhas = db.execute("""
        SELECT id, codigo, nome, tipo, ativo
        FROM caixa_categorias
        WHERE (? IS NULL OR tipo = ?)
          AND (? = 0 OR ativo = 1)
        ORDER BY tipo, nome COLLATE NOCASE
    """, (tipo, tipo, int(somente_ativas))).fetchall()

    return [
        {
            "id": linha[0],
            "codigo": linha[1],
            "nome": linha[2],
            "tipo": linha[3],
            "ativo": linha[4]
        }
        for linha in linhas
    ]
