import re

from contextlib import closing
from datetime import datetime
from zoneinfo import ZoneInfo

from flask import (
    Blueprint,
    abort,
    flash,
    redirect,
    render_template,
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
    registrar_estorno
)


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
            "categoria": "",
            "descricao": "",
            "origem": "",
            "destino": ""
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

            if request.method == "POST":

                formulario = {
                    campo: request.form.get(campo, "").strip()
                    for campo in formulario
                }

                try:
                    if len(formulario["categoria"]) > 80:
                        raise ValueError("Categoria muito longa.")

                    if len(formulario["descricao"]) > 250:
                        raise ValueError("Descrição muito longa.")

                    valor_centavos = converter_centavos(
                        formulario["valor"]
                    )

                    with db:
                        registrar_movimentacao(
                            db,
                            tipo=formulario["tipo"],
                            valor_centavos=valor_centavos,
                            data_movimento=formulario["data_movimento"],
                            categoria=formulario["categoria"],
                            descricao=formulario["descricao"],
                            administrador_id=session["administrador_id"],
                            origem=formulario["origem"] or None,
                            destino=formulario["destino"] or None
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
            formulario=formulario,
            erro=erro
        ), 400 if erro else 200

    @bp.route("/extrato", methods=["GET"])
    def extrato():
        filtros = {
            campo: request.args.get(campo, "").strip()
            for campo in ("inicio", "fim", "tipo", "conta")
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

            try:
                movimentacoes = consultar_movimentacoes(
                    db,
                    **filtros,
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

    return bp
