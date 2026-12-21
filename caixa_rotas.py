from contextlib import closing

from flask import (
    Blueprint,
    redirect,
    render_template,
    session,
    url_for
)

from caixa_servico import consultar_saldos


def formatar_reais(centavos):
    sinal = "-" if centavos < 0 else ""
    inteiro, fracao = divmod(abs(centavos), 100)
    inteiro = f"{inteiro:,}".replace(",", ".")

    return f"{sinal}R$ {inteiro},{fracao:02d}"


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

            saldo_total = sum(
                conta["saldo_centavos"]
                for conta in contas
            )

        return render_template(
            "caixa_painel.html",
            contas=contas,
            saldo_total=saldo_total,
            formatar_reais=formatar_reais
        )

    return bp
