import re

from contextlib import closing
from datetime import datetime, timedelta, date
from zoneinfo import ZoneInfo
from itsdangerous import BadSignature, URLSafeSerializer

from flask import (
    Blueprint,
    current_app,
    abort,
    flash,
    redirect,
    render_template,
    send_file,
    request,
    session,
    url_for
)

from caixa_servico import (
    consultar_saldos,
    consultar_abertura,
    abrir_caixa,
    consultar_movimentacoes,
    registrar_movimentacao,
    consultar_movimentacao,
    registrar_estorno,
    consultar_conciliacao,
    registrar_fechamento,
    consultar_fechamentos,
    consultar_fechamento,
    consultar_categorias
)


from caixa_relatorio import consultar_relatorio_caixa
from caixa_pdf import gerar_pdf_caixa
from caixa_excel import gerar_excel_caixa


def formatar_reais(centavos):
    sinal = "-" if centavos < 0 else ""
    inteiro, fracao = divmod(abs(centavos), 100)
    inteiro = f"{inteiro:,}".replace(",", ".")

    return f"{sinal}R$ {inteiro},{fracao:02d}"


def converter_centavos(valor):
    valor = valor.strip().replace(",", ".")

    if not re.fullmatch(r"[0-9]{1,12}(\.[0-9]{1,2})?", valor):
        raise ValueError("Informe um valor monetário válido.")

    inteiro, _, fracao = valor.partition(".")

    centavos = int(inteiro) * 100 + int(fracao.ljust(2, "0"))

    if centavos <= 0:
        raise ValueError("O valor deve ser maior que zero.")

    return centavos


def converter_saldo(texto, permitir_negativo=False):
    texto = texto.strip().replace(",", ".")

    if not re.fullmatch(r"-?[0-9]{1,12}([.][0-9]{1,2})?", texto):
        raise ValueError("Informe um saldo válido.")

    negativo = texto.startswith("-")

    if negativo and not permitir_negativo:
        raise ValueError("O saldo físico não pode ser negativo.")

    inteiro, _, fracao = texto.lstrip("-").partition(".")
    centavos = int(inteiro) * 100 + int(fracao.ljust(2, "0"))

    return -centavos if negativo else centavos




def formatar_data(valor):
    return date.fromisoformat(valor).strftime("%d/%m/%Y")


def formatar_data_hora(valor):
    instante = datetime.fromisoformat(valor)

    if instante.tzinfo is None:
        instante = instante.replace(tzinfo=ZoneInfo("UTC"))

    return instante.astimezone(
        ZoneInfo("America/Sao_Paulo")
    ).strftime("%d/%m/%Y às %H:%M")




def converter_vinculo(valor):
    if not valor:
        return None

    if not re.fullmatch(r"[1-9][0-9]{0,18}", valor):
        raise ValueError("Vínculo inválido.")

    identificador = int(valor)

    if identificador > 2**63 - 1:
        raise ValueError("Vínculo inválido.")

    return identificador


def criar_blueprint_caixa(conectar):

    bp = Blueprint(
        "caixa",
        __name__,
        url_prefix="/caixa"
    )

    @bp.before_request
    def exigir_administrador():
        if "administrador_id" not in session:
            return redirect(url_for("login_admin"))

    @bp.route("/", methods=["GET"])
    def painel():
        with closing(conectar()) as db:
            contas = consultar_saldos(db)
            abertura = consultar_abertura(db)

            saldo_total = sum(
                conta["saldo_centavos"]
                for conta in contas
            )

        return render_template(
            "caixa_painel.html",
            contas=contas,
            saldo_total=saldo_total,
            abertura=abertura,
            formatar_reais=formatar_reais
        )

    @bp.route("/movimentacoes/nova", methods=["GET", "POST"])
    def nova_movimentacao():

        formulario = {
            "tipo": "ENTRADA",
            "data_movimento": datetime.now(
                ZoneInfo("America/Sao_Paulo")
            ).date().isoformat(),
            "valor": "",
            "categoria_id": "",
            "descricao": "",
            "origem": "",
            "destino": "",
            "motorista_id": "",
            "veiculo_id": ""
        }

        erro = None

        with closing(conectar()) as db:

            if request.method == "GET" and consultar_abertura(db) is None:
                return redirect(url_for("caixa.abertura"))

            contas = db.execute("""
                SELECT codigo, nome
                FROM caixa_contas
                WHERE ativo = 1
                ORDER BY id
            """).fetchall()


            motoristas = db.execute("""
                SELECT id, nome, ativo
                FROM motoristas
                ORDER BY ativo DESC, nome COLLATE NOCASE
            """).fetchall()

            veiculos = db.execute("""
                SELECT id, nome, placa, ativo
                FROM veiculos
                ORDER BY ativo DESC, nome COLLATE NOCASE
            """).fetchall()

            categorias = consultar_categorias(db)

            if request.method == "POST":

                formulario = {
                    campo: request.form.get(campo, "").strip()
                    for campo in formulario
                }

                try:
                    if len(formulario["descricao"]) > 250:
                        raise ValueError("Descrição muito longa.")

                    categoria_id = converter_vinculo(
                        formulario["categoria_id"]
                    )

                    if categoria_id is None:
                        raise ValueError("Selecione uma categoria.")

                    valor_centavos = converter_centavos(
                        formulario["valor"]
                    )

                    with db:
                        registrar_movimentacao(
                            db,
                            tipo=formulario["tipo"],
                            valor_centavos=valor_centavos,
                            data_movimento=formulario["data_movimento"],
                            categoria="",
                            categoria_id=categoria_id,
                            descricao=formulario["descricao"],
                            administrador_id=session["administrador_id"],
                            origem=formulario["origem"] or None,
                            destino=formulario["destino"] or None,
                            motorista_id=converter_vinculo(
                                formulario["motorista_id"]
                            ),
                            veiculo_id=converter_vinculo(
                                formulario["veiculo_id"]
                            )
                        )

                except ValueError as exc:
                    erro = str(exc)

                else:
                    flash(
                        "Movimentação registrada com sucesso!",
                        "caixa_sucesso"
                    )

                    return redirect(url_for("caixa.painel"))

        return render_template(
            "caixa_movimentacao.html",
            contas=contas,
            categorias=categorias,
            motoristas=motoristas,
            veiculos=veiculos,
            formulario=formulario,
            erro=erro
        ), 400 if erro else 200

    @bp.route("/extrato", methods=["GET"])
    def extrato():
        filtros = {
            campo: request.args.get(campo, "").strip()
            for campo in ("inicio", "fim", "tipo", "conta", "motorista_id", "veiculo_id", "categoria_id")
        }

        pagina = request.args.get("pagina", 1, type=int)
        pagina = max(1, min(pagina, 100000))
        erro = None

        with closing(conectar()) as db:
            contas = db.execute("""
                SELECT codigo, nome
                FROM caixa_contas
                ORDER BY id
            """).fetchall()


            motoristas = db.execute("""
                SELECT id, nome, ativo
                FROM motoristas
                ORDER BY ativo DESC, nome COLLATE NOCASE
            """).fetchall()

            veiculos = db.execute("""
                SELECT id, nome, ativo
                FROM veiculos
                ORDER BY ativo DESC, nome COLLATE NOCASE
            """).fetchall()

            categorias = consultar_categorias(
                db, somente_ativas=False
            )

            try:
                filtros_consulta = {
                    **filtros,
                    "motorista_id": converter_vinculo(
                        filtros["motorista_id"]
                    ),
                    "veiculo_id": converter_vinculo(
                        filtros["veiculo_id"]
                    ),
                    "categoria_id": (
                        None
                        if filtros["categoria_id"] == "SEM_CATEGORIA"
                        else converter_vinculo(
                            filtros["categoria_id"]
                        )
                    ),
                    "sem_categoria": (
                        filtros["categoria_id"] == "SEM_CATEGORIA"
                    )
                }

                movimentacoes = consultar_movimentacoes(
                    db,
                    **filtros_consulta,
                    limite=51,
                    deslocamento=(pagina - 1) * 50
                )
            except ValueError:
                movimentacoes = []
                erro = "Confira as datas e os filtros informados."

        return render_template(
            "caixa_extrato.html",
            movimentacoes=movimentacoes[:50],
            filtros=filtros,
            contas=contas,
            categorias=categorias,
            motoristas=motoristas,
            veiculos=veiculos,
            pagina=pagina,
            tem_proxima=len(movimentacoes) > 50,
            erro=erro,
            formatar_reais=formatar_reais
        ), 400 if erro else 200

    @bp.route("/abertura", methods=["GET", "POST"])
    def abertura():

        formulario = {
            "data_abertura": datetime.now(
                ZoneInfo("America/Sao_Paulo")
            ).date().isoformat(),
            "saldo_banco": "",
            "saldo_especie": "",
            "descricao": ""
        }

        erro = None

        with closing(conectar()) as db:
            if request.method == "GET" and consultar_abertura(db):
                return redirect(url_for("caixa.painel"))

            if request.method == "POST":
                formulario = {
                    campo: request.form.get(campo, "").strip()
                    for campo in formulario
                }

                try:
                    with db:
                        db.execute("BEGIN IMMEDIATE")

                        abrir_caixa(
                            db,
                            saldo_banco_centavos=converter_saldo(
                                formulario["saldo_banco"],
                                permitir_negativo=True
                            ),
                            saldo_especie_centavos=converter_saldo(
                                formulario["saldo_especie"]
                            ),
                            data_abertura=formulario["data_abertura"],
                            descricao=formulario["descricao"],
                            administrador_id=session["administrador_id"]
                        )

                except ValueError as exc:
                    erro = str(exc)

                else:
                    flash("Caixa aberto com sucesso!", "caixa_sucesso")
                    return redirect(url_for("caixa.painel"))

        return render_template(
            "caixa_abertura.html",
            formulario=formulario,
            erro=erro
        ), 400 if erro else 200


    @bp.route(
        "/movimentacoes/<int:movimentacao_id>/estorno",
        methods=["GET", "POST"]
    )
    def estornar_movimentacao(movimentacao_id):

        motivo = ""
        erro = None

        data_movimento = datetime.now(
            ZoneInfo("America/Sao_Paulo")
        ).date().isoformat()

        with closing(conectar()) as db:

            if request.method == "POST":
                motivo = request.form.get("motivo", "").strip()

                try:
                    with db:
                        db.execute("BEGIN IMMEDIATE")

                        registrar_estorno(
                            db,
                            movimentacao_id=movimentacao_id,
                            administrador_id=session["administrador_id"],
                            motivo=motivo,
                            data_movimento=data_movimento
                        )

                except ValueError as exc:
                    erro = str(exc)

                else:
                    flash(
                        "Movimentação estornada com sucesso!",
                        "caixa_sucesso"
                    )
                    return redirect(url_for("caixa.extrato"))

            original = consultar_movimentacao(
                db, movimentacao_id
            )

            if original is None:
                abort(404)

            pode_estornar = (
                original["tipo"] in (
                    "ENTRADA", "SAIDA", "TRANSFERENCIA"
                )
                and not original["estornado"]
            )

            if not pode_estornar:
                erro = erro or "Esta movimentação não permite estorno."

        return render_template(
            "caixa_estorno.html",
            original=original,
            motivo=motivo,
            erro=erro,
            pode_estornar=pode_estornar,
            data_movimento=data_movimento,
            formatar_reais=formatar_reais
        ), 400 if erro else 200


    @bp.route("/fechamentos/novo", methods=["GET", "POST"])
    def novo_fechamento():

        hoje = datetime.now(
            ZoneInfo("America/Sao_Paulo")
        ).date()

        erro = None
        contas = []
        saldos = {}
        token = ""
        versao = 1

        justificativa = request.form.get(
            "justificativa", ""
        ).strip()

        serializador = URLSafeSerializer(
            current_app.secret_key,
            salt="caixa-conciliacao"
        )

        with closing(conectar()) as db:

            abertura = consultar_abertura(db)

            if abertura is None:
                return redirect(url_for("caixa.abertura"))

            data_abertura = date.fromisoformat(
                abertura["data_abertura"]
            )

            fim_padrao = hoje - timedelta(
                days=hoje.weekday() + 1
            )

            inicio_padrao = fim_padrao - timedelta(days=6)

            if data_abertura > fim_padrao:
                fim_padrao = hoje
                inicio_padrao = hoje - timedelta(
                    days=hoje.weekday()
                )

            inicio_padrao = max(
                inicio_padrao, data_abertura
            )

            fonte = (
                request.form if request.method == "POST"
                else request.args
            )

            inicio = fonte.get(
                "inicio", inicio_padrao.isoformat()
            ).strip()

            fim = fonte.get(
                "fim", fim_padrao.isoformat()
            ).strip()

            try:
                with db:
                    db.execute(
                        "BEGIN IMMEDIATE"
                        if request.method == "POST"
                        else "BEGIN"
                    )

                    contas = consultar_conciliacao(
                        db, inicio=inicio, fim=fim
                    )

                    if fim > hoje.isoformat():
                        raise ValueError(
                            "Não é permitido fechar período futuro."
                        )

                    versao = db.execute("""
                        SELECT COALESCE(MAX(versao), 0) + 1
                        FROM caixa_fechamentos
                        WHERE data_inicio = ? AND data_fim = ?
                    """, (inicio, fim)).fetchone()[0]

                    marcador = db.execute("""
                        SELECT COALESCE(MAX(id), 0)
                        FROM caixa_movimentacoes
                        WHERE data_movimento <= ?
                    """, (fim,)).fetchone()[0]

                    dados_preview = {
                        "inicio": inicio,
                        "fim": fim,
                        "administrador_id": session["administrador_id"],
                        "versao": versao,
                        "marcador": marcador
                    }

                    token = serializador.dumps(dados_preview)

                    if request.method == "POST":

                        saldos = {
                            conta["codigo"]: request.form.get(
                                "saldo_" + conta["codigo"], ""
                            ).strip()
                            for conta in contas
                        }

                        try:
                            dados_recebidos = serializador.loads(
                                request.form.get("preview_token", "")
                            )
                        except BadSignature:
                            raise ValueError(
                                "Consulta inválida. Confira os valores."
                            )

                        if dados_recebidos != dados_preview:
                            raise ValueError(
                                "A conciliação foi alterada. "
                                "Confira os valores atualizados."
                            )

                        saldos_centavos = {
                            codigo: converter_saldo(
                                valor,
                                permitir_negativo=(codigo == "BANCO")
                            )
                            for codigo, valor in saldos.items()
                        }

                        fechamento_id = registrar_fechamento(
                            db,
                            inicio=inicio,
                            fim=fim,
                            saldos_conferidos=saldos_centavos,
                            administrador_id=session["administrador_id"],
                            justificativa=justificativa
                        )

                        flash(
                            "Fechamento registrado com sucesso!",
                            "caixa_sucesso"
                        )

                        return redirect(url_for(
                            "caixa.detalhe_fechamento",
                            fechamento_id=fechamento_id
                        ))

            except ValueError as exc:
                erro = str(exc)

        return render_template(
            "caixa_fechamento.html",
            contas=contas,
            inicio=inicio,
            fim=fim,
            versao=versao,
            saldos=saldos,
            justificativa=justificativa,
            preview_token=token,
            erro=erro,
            formatar_reais=formatar_reais
        ), 400 if erro else 200


    @bp.route("/fechamentos", methods=["GET"])
    def fechamentos():

        pagina = request.args.get("pagina", 1, type=int)
        pagina = max(1, min(pagina, 100000))

        with closing(conectar()) as db:
            registros = consultar_fechamentos(
                db,
                limite=51,
                deslocamento=(pagina - 1) * 50
            )

        return render_template(
            "caixa_fechamentos.html",
            fechamento=None,
            fechamentos=registros[:50],
            pagina=pagina,
            tem_proxima=len(registros) > 50,
            formatar_data=formatar_data,
            formatar_data_hora=formatar_data_hora
        )

    @bp.route("/fechamentos/<int:fechamento_id>", methods=["GET"])
    def detalhe_fechamento(fechamento_id):

        with closing(conectar()) as db:
            fechamento = consultar_fechamento(
                db, fechamento_id
            )

        if fechamento is None:
            abort(404)

        return render_template(
            "caixa_fechamentos.html",
            fechamento=fechamento,
            formatar_data=formatar_data,
            formatar_data_hora=formatar_data_hora,
            formatar_reais=formatar_reais
        )


    @bp.route("/relatorio", methods=["GET"])
    def relatorio_gerencial():

        hoje = datetime.now(
            ZoneInfo("America/Sao_Paulo")
        ).date()

        erro = None
        relatorio = None

        with closing(conectar()) as db:

            abertura = consultar_abertura(db)

            if abertura is None:
                return redirect(url_for("caixa.abertura"))

            inicio_padrao = max(
                hoje.replace(day=1),
                date.fromisoformat(abertura["data_abertura"])
            )

            filtros = {
                "inicio": request.args.get(
                    "inicio", inicio_padrao.isoformat()
                ).strip(),

                "fim": request.args.get(
                    "fim", hoje.isoformat()
                ).strip(),

                "agrupamento": request.args.get(
                    "agrupamento", "dia"
                ).strip()
            }

            try:

                relatorio = consultar_relatorio_caixa(
                    db, **filtros
                )

            except ValueError as exc:

                erro = str(exc)

        return render_template(
            "caixa_relatorio.html",
            relatorio=relatorio,
            filtros=filtros,
            erro=erro,
            formatar_reais=formatar_reais,
            formatar_data=formatar_data
        ), 400 if erro else 200


    @bp.route("/relatorio/excel", methods=["GET"])
    def exportar_relatorio_excel():

        filtros = {
            campo: request.args.get(campo, "").strip()
            for campo in ("inicio", "fim", "agrupamento")
        }

        with closing(conectar()) as db:

            if consultar_abertura(db) is None:
                return redirect(url_for("caixa.abertura"))

            try:

                relatorio = consultar_relatorio_caixa(
                    db, **filtros
                )

            except ValueError as exc:

                abort(400, description=str(exc))

        arquivo = gerar_excel_caixa(relatorio)

        nome = (
            f"ER_Transporte_Caixa_"
            f"{relatorio['inicio']}_a_"
            f"{relatorio['fim']}.xlsx"
        )

        resposta = send_file(
            arquivo,
            mimetype=(
                "application/vnd.openxmlformats-officedocument."
                "spreadsheetml.sheet"
            ),
            as_attachment=True,
            download_name=nome
        )

        resposta.headers["Cache-Control"] = "private, no-store"

        return resposta


    @bp.route("/relatorio/pdf", methods=["GET"])
    def exportar_relatorio_pdf():

        filtros = {
            campo: request.args.get(campo, "").strip()
            for campo in ("inicio", "fim", "agrupamento")
        }

        with closing(conectar()) as db:

            if consultar_abertura(db) is None:
                return redirect(url_for("caixa.abertura"))

            try:

                relatorio = consultar_relatorio_caixa(
                    db, **filtros
                )

            except ValueError as exc:

                abort(400, description=str(exc))

        arquivo = gerar_pdf_caixa(relatorio)

        nome = (
            f"ER_Transporte_Caixa_"
            f"{relatorio['inicio']}_a_"
            f"{relatorio['fim']}.pdf"
        )

        resposta = send_file(
            arquivo,
            mimetype="application/pdf",
            as_attachment=True,
            download_name=nome
        )

        resposta.headers["Cache-Control"] = "private, no-store"

        return resposta


    return bp
