def inicializar_caixa(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS caixa_contas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            codigo TEXT NOT NULL UNIQUE,
            nome TEXT NOT NULL,
            ativo INTEGER NOT NULL DEFAULT 1
                CHECK (ativo IN (0, 1))
        )
    """)


    db.execute("""
        CREATE TABLE IF NOT EXISTS caixa_categorias (
            id INTEGER PRIMARY KEY AUTOINCREMENT,

            codigo TEXT NOT NULL UNIQUE,
            nome TEXT NOT NULL,

            tipo TEXT NOT NULL CHECK (
                tipo IN ('ENTRADA', 'SAIDA', 'TRANSFERENCIA')
            ),

            ativo INTEGER NOT NULL DEFAULT 1
                CHECK (ativo IN (0, 1)),

            UNIQUE (tipo, nome)
        )
    """)

    db.executemany("""
        INSERT INTO caixa_categorias (codigo, nome, tipo)
        VALUES (?, ?, ?)
        ON CONFLICT(codigo) DO NOTHING
    """, [
        ("RECEBIMENTO_UBER", "Recebimento Uber", "ENTRADA"),
        ("RECEBIMENTO_99", "Recebimento 99", "ENTRADA"),
        ("REPASSE_MOTORISTA", "Repasse de motorista", "ENTRADA"),
        ("APORTE", "Aporte", "ENTRADA"),
        ("REEMBOLSO_RECEBIDO", "Reembolso recebido", "ENTRADA"),
        ("AJUSTE_CREDITO", "Ajuste a crédito", "ENTRADA"),
        ("OUTRAS_ENTRADAS", "Outras entradas", "ENTRADA"),

        ("ABASTECIMENTO", "Abastecimento", "SAIDA"),
        ("RECARGA_ELETRICA", "Recarga elétrica", "SAIDA"),
        ("COMISSAO_MOTORISTA", "Comissão de motorista", "SAIDA"),
        ("MANUTENCAO", "Manutenção", "SAIDA"),
        ("MULTAS", "Multas", "SAIDA"),
        ("SEGUROS", "Seguros", "SAIDA"),
        ("IPVA", "IPVA", "SAIDA"),
        ("LICENCIAMENTO", "Licenciamento", "SAIDA"),
        ("INSUMOS", "Insumos", "SAIDA"),
        ("DESPESAS_ADMIN", "Despesas administrativas", "SAIDA"),
        ("PEDAGIO_ESTACIONAMENTO", "Pedágio e estacionamento", "SAIDA"),
        ("REEMBOLSO_PAGO", "Reembolso pago", "SAIDA"),
        ("RETIRADA", "Retirada", "SAIDA"),
        ("AJUSTE_DEBITO", "Ajuste a débito", "SAIDA"),
        ("OUTRAS_SAIDAS", "Outras saídas", "SAIDA"),

        ("TRANSFERENCIA_INTERNA", "Transferência interna", "TRANSFERENCIA")
    ])

    db.execute("""
        CREATE TABLE IF NOT EXISTS caixa_movimentacoes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,

            tipo TEXT NOT NULL CHECK (
                tipo IN (
                    'ENTRADA',
                    'SAIDA',
                    'TRANSFERENCIA',
                    'SALDO_INICIAL',
                    'ESTORNO'
                )
            ),

            valor_centavos INTEGER NOT NULL CHECK (
                typeof(valor_centavos) = 'integer'
                AND valor_centavos > 0
            ),

            data_movimento TEXT NOT NULL,
            criado_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

            categoria TEXT NOT NULL,
            descricao TEXT NOT NULL,

            conta_origem_id INTEGER,
            conta_destino_id INTEGER,

            administrador_id INTEGER NOT NULL,
            motorista_id INTEGER,
            veiculo_id INTEGER,
            jornada_id INTEGER,
            despesa_id INTEGER,

            estorno_de_id INTEGER UNIQUE,

            FOREIGN KEY (conta_origem_id)
                REFERENCES caixa_contas(id),

            FOREIGN KEY (conta_destino_id)
                REFERENCES caixa_contas(id),

            FOREIGN KEY (administrador_id)
                REFERENCES administradores(id),

            FOREIGN KEY (motorista_id)
                REFERENCES motoristas(id),

            FOREIGN KEY (veiculo_id)
                REFERENCES veiculos(id),

            FOREIGN KEY (jornada_id)
                REFERENCES jornadas(id),

            FOREIGN KEY (despesa_id)
                REFERENCES despesas(id),

            FOREIGN KEY (estorno_de_id)
                REFERENCES caixa_movimentacoes(id),

            CHECK (
                conta_origem_id IS NOT NULL
                OR conta_destino_id IS NOT NULL
            ),

            CHECK (
                conta_origem_id IS NULL
                OR conta_destino_id IS NULL
                OR conta_origem_id <> conta_destino_id
            ),

            CHECK (
                (tipo = 'ENTRADA'
                    AND conta_origem_id IS NULL
                    AND conta_destino_id IS NOT NULL)

                OR (tipo = 'SAIDA'
                    AND conta_origem_id IS NOT NULL
                    AND conta_destino_id IS NULL)

                OR (tipo = 'TRANSFERENCIA'
                    AND conta_origem_id IS NOT NULL
                    AND conta_destino_id IS NOT NULL)

                OR (tipo = 'SALDO_INICIAL'
                    AND (conta_origem_id IS NULL
                         OR conta_destino_id IS NULL))

                OR tipo = 'ESTORNO'
            ),

            CHECK (
                (tipo = 'ESTORNO' AND estorno_de_id IS NOT NULL)
                OR
                (tipo <> 'ESTORNO' AND estorno_de_id IS NULL)
            )
        )
    """)


    colunas = {
        linha[1]
        for linha in db.execute(
            "PRAGMA table_info(caixa_movimentacoes)"
        ).fetchall()
    }

    if "categoria_id" not in colunas:
        db.execute("""
            ALTER TABLE caixa_movimentacoes
            ADD COLUMN categoria_id INTEGER
                REFERENCES caixa_categorias(id)
        """)

    db.execute("""
        CREATE INDEX IF NOT EXISTS idx_caixa_categoria
        ON caixa_movimentacoes (categoria_id)
    """)

    db.executemany("""
        INSERT INTO caixa_contas (codigo, nome)
        VALUES (?, ?)
        ON CONFLICT(codigo) DO NOTHING
    """, [
        ("BANCO", "Conta bancária"),
        ("ESPECIE", "Caixa físico")
    ])

    db.execute("""
        CREATE INDEX IF NOT EXISTS idx_caixa_data
        ON caixa_movimentacoes (data_movimento)
    """)

    db.execute("""
        CREATE INDEX IF NOT EXISTS idx_caixa_veiculo
        ON caixa_movimentacoes (veiculo_id)
    """)

    db.execute("""
        CREATE TABLE IF NOT EXISTS caixa_abertura (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            data_abertura TEXT NOT NULL,

            saldo_banco_centavos INTEGER NOT NULL
                CHECK (typeof(saldo_banco_centavos) = 'integer'),

            saldo_especie_centavos INTEGER NOT NULL
                CHECK (
                    typeof(saldo_especie_centavos) = 'integer'
                    AND saldo_especie_centavos >= 0
                ),

            descricao TEXT NOT NULL,
            administrador_id INTEGER NOT NULL,
            criado_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

            FOREIGN KEY (administrador_id)
                REFERENCES administradores(id)
        )
    """)


    db.execute("""
        CREATE TABLE IF NOT EXISTS caixa_fechamentos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,

            data_inicio TEXT NOT NULL,
            data_fim TEXT NOT NULL,

            versao INTEGER NOT NULL
                CHECK (versao >= 1),

            administrador_id INTEGER NOT NULL,

            justificativa TEXT NOT NULL DEFAULT '',

            ultimo_movimento_id INTEGER NOT NULL
                CHECK (ultimo_movimento_id >= 0),

            criado_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

            CHECK (data_inicio <= data_fim),

            UNIQUE (data_inicio, data_fim, versao),

            FOREIGN KEY (administrador_id)
                REFERENCES administradores(id)
        )
    """)

    db.execute("""
        CREATE TABLE IF NOT EXISTS caixa_fechamento_contas (
            fechamento_id INTEGER NOT NULL,
            conta_id INTEGER NOT NULL,

            saldo_inicial_centavos INTEGER NOT NULL
                CHECK (typeof(saldo_inicial_centavos) = 'integer'),

            creditos_centavos INTEGER NOT NULL
                CHECK (
                    typeof(creditos_centavos) = 'integer'
                    AND creditos_centavos >= 0
                ),

            debitos_centavos INTEGER NOT NULL
                CHECK (
                    typeof(debitos_centavos) = 'integer'
                    AND debitos_centavos >= 0
                ),

            saldo_calculado_centavos INTEGER NOT NULL
                CHECK (typeof(saldo_calculado_centavos) = 'integer'),

            saldo_conferido_centavos INTEGER NOT NULL
                CHECK (typeof(saldo_conferido_centavos) = 'integer'),

            PRIMARY KEY (fechamento_id, conta_id),

            CHECK (
                saldo_calculado_centavos =
                    saldo_inicial_centavos
                    + creditos_centavos
                    - debitos_centavos
            ),

            FOREIGN KEY (fechamento_id)
                REFERENCES caixa_fechamentos(id),

            FOREIGN KEY (conta_id)
                REFERENCES caixa_contas(id)
        )
    """)
