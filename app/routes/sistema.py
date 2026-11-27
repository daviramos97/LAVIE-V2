"""Rotas do módulo Sistema: integridade (esqueleto) e vitrine de componentes (dev)."""

from __future__ import annotations

from fastapi import APIRouter, Form, HTTPException, Query, Request, Response

import app.config
from app.enums import FormaPagamento, Genero, StatusEntrega, StatusPagamento, StatusVenda
from app.util.datas import hoje
from app.util.dinheiro import brl, para_centavos
from app.util.texto import normalizar
from app.web import (
    fechar_modal,
    fechar_offcanvas,
    render,
    resposta_erro_formulario,
    toast,
)

router = APIRouter(prefix="/sistema", tags=["sistema"])

_FORNECEDORES_DEMO = [
    {"id": 1, "nome": "NY Perfumes", "detalhe": "Essências"},
    {"id": 2, "nome": "Vidraçaria Real", "detalhe": "Frascos"},
    {"id": 3, "nome": "Gráfica La Vie", "detalhe": "Adesivos"},
    {"id": 4, "nome": "Distribuidora Sul", "detalhe": "Álcool e insumos"},
]

_ITENS_TABELA_DEMO = [
    {"codigo": f"LV-{i:03d}", "nome": f"Perfume Demo {i:02d} (100ml)", "genero": g, "preco_cent": 7990 + (i % 5) * 1000}
    for i, g in enumerate(
        [Genero.FEMININO, Genero.MASCULINO, Genero.UNISSEX] * 6,
        start=1,
    )
]


def _exigir_modo_dev() -> None:
    if app.config.settings.modo != "dev":
        raise HTTPException(status_code=404, detail="Disponível apenas em modo de desenvolvimento.")


def _contexto_formulario_padrao() -> dict[str, object]:
    return {
        "form": {
            "nome": "La Vie Belle 100ml",
            "valor": "149,90",
            "data_ref": hoje().isoformat(),
            "forma_pagamento": FormaPagamento.PIX.value,
            "genero": Genero.FEMININO.value,
            "fornecedor_id": "",
            "fornecedor_texto": "",
            "observacoes": "",
            "recebido_agora": True,
        },
        "erros": {},
        "resultado": None,
        "FormaPagamento": FormaPagamento,
        "Genero": Genero,
    }


def _filtrar_tabela_demo(q: str, genero: str, pagina: int) -> dict[str, object]:
    termo = normalizar(q)
    filtrados = [
        item for item in _ITENS_TABELA_DEMO
        if (not termo or termo in normalizar(item["nome"]) or termo in normalizar(item["codigo"]))
        and (not genero or item["genero"].value == genero)
    ]
    por_pagina = 6
    inicio = (pagina - 1) * por_pagina
    fatia = filtrados[inicio : inicio + por_pagina]
    tem_mais = inicio + por_pagina < len(filtrados)
    url_proxima = (
        f"/sistema/componentes/tabela?q={q}&genero={genero}&pagina={pagina + 1}"
        if tem_mais
        else None
    )
    return {"itens": fatia, "url_proxima": url_proxima}


@router.get("/integridade")
def integridade(request: Request) -> Response:
    """Página-esqueleto da verificação de integridade (Parte 11)."""
    return render(
        request,
        "componentes/em_construcao.html",
        {
            "titulo_pagina": "Integridade do Banco",
            "icone": "bi-shield-check",
            "descricao": "A verificação completa de invariantes, backup e diagnósticos será entregue na Parte 11.",
        },
    )


@router.get("/componentes")
def pagina_componentes(request: Request) -> Response:
    """Vitrine interativa dos componentes do design system (apenas MODO=dev)."""
    _exigir_modo_dev()
    contexto = {
        "titulo_pagina": "Componentes (Dev)",
        "badges_demo": [
            StatusPagamento.PAGO,
            StatusPagamento.PENDENTE,
            StatusPagamento.PARCIAL,
            StatusPagamento.ATRASADO,
            StatusPagamento.CANCELADO,
            StatusEntrega.ENTREGUE,
            StatusEntrega.A_ENTREGAR,
            StatusVenda.ATIVA,
            StatusVenda.CANCELADA,
        ],
        **_contexto_formulario_padrao(),
        **_filtrar_tabela_demo("", "", 1),
    }
    return render(request, "sistema/componentes.html", contexto)


@router.post("/componentes/toast/{tipo}")
def demo_toast(tipo: str) -> Response:
    _exigir_modo_dev()
    mensagens = {
        "sucesso": "Operação concluída com sucesso!",
        "erro": "Algo deu errado ao processar a ação.",
        "aviso": "Atenção: estoque abaixo do mínimo configurado.",
        "info": "Dica: use F2 no PDV para finalizar rapidamente.",
    }
    tipo_valido = tipo if tipo in mensagens else "info"
    return toast(Response(status_code=200), mensagens[tipo_valido], tipo=tipo_valido)


@router.post("/componentes/confirmar-demo")
def demo_confirmacao() -> Response:
    _exigir_modo_dev()
    return toast(Response(status_code=200), "Ação confirmada pelo usuário!", tipo="sucesso")


@router.get("/componentes/modal-demo")
def demo_modal_get(request: Request) -> Response:
    _exigir_modo_dev()
    return render(request, "sistema/_demo_modal.html")


@router.post("/componentes/modal-demo")
def demo_modal_post(request: Request, apelido: str = Form(default="")) -> Response:
    _exigir_modo_dev()
    limpo = apelido.strip()
    if not limpo:
        return resposta_erro_formulario(
            request,
            "sistema/_demo_modal.html",
            {"apelido": apelido, "erro": "Informe um nome de teste."},
        )
    return fechar_modal(mensagem=f"Modal salvo para '{limpo}'!", tipo="sucesso")


@router.get("/componentes/offcanvas-demo")
def demo_offcanvas_get(request: Request) -> Response:
    _exigir_modo_dev()
    return render(request, "sistema/_demo_offcanvas.html")


@router.post("/componentes/fechar-offcanvas")
def demo_offcanvas_fechar() -> Response:
    _exigir_modo_dev()
    return fechar_offcanvas(mensagem="Painel lateral fechado pelo servidor.", tipo="info")


@router.post("/componentes/formulario")
def demo_formulario_post(
    request: Request,
    nome: str = Form(default=""),
    valor: str = Form(default=""),
    data_ref: str = Form(default=""),
    forma_pagamento: str = Form(default=""),
    genero: str = Form(default=""),
    fornecedor_id: str = Form(default=""),
    fornecedor_id_texto: str = Form(default=""),
    observacoes: str = Form(default=""),
    recebido_agora: str | None = Form(default=None),
) -> Response:
    _exigir_modo_dev()
    erros: dict[str, str] = {}
    if not nome.strip():
        erros["nome"] = "Informe o nome do item."

    centavos = 0
    try:
        centavos = para_centavos(valor)
        if centavos <= 0:
            erros["valor"] = "Informe um valor maior que zero."
    except ValueError as exc:
        erros["valor"] = str(exc)

    if not forma_pagamento:
        erros["forma_pagamento"] = "Selecione uma forma de pagamento."

    form_dados = {
        "nome": nome,
        "valor": valor,
        "data_ref": data_ref,
        "forma_pagamento": forma_pagamento,
        "genero": genero,
        "fornecedor_id": fornecedor_id,
        "fornecedor_texto": fornecedor_id_texto,
        "observacoes": observacoes,
        "recebido_agora": bool(recebido_agora),
    }

    if erros:
        return resposta_erro_formulario(
            request,
            "sistema/_demo_formulario.html",
            {
                "form": form_dados,
                "erros": erros,
                "resultado": None,
                "FormaPagamento": FormaPagamento,
                "Genero": Genero,
            },
            mensagem_toast="Corrija os campos destacados.",
        )

    fornecedor_info = (
        f" · fornecedor #{fornecedor_id} ({fornecedor_id_texto})"
        if fornecedor_id
        else (f" · novo fornecedor '{fornecedor_id_texto}'" if fornecedor_id_texto.strip() else "")
    )
    resultado = f"Convertido no servidor: {brl(centavos)} ({centavos} centavos){fornecedor_info}."
    resp = render(
        request,
        "sistema/_demo_formulario.html",
        {
            "form": form_dados,
            "erros": {},
            "resultado": resultado,
            "FormaPagamento": FormaPagamento,
            "Genero": Genero,
        },
    )
    return toast(resp, "Formulário validado no servidor!", tipo="sucesso")


@router.get("/componentes/autocomplete")
def demo_autocomplete(
    request: Request,
    q: str = Query(default=""),
    permitir_criar: int = Query(default=0),
) -> Response:
    _exigir_modo_dev()
    termo = q.strip()
    termo_norm = normalizar(termo)
    itens = [
        item for item in _FORNECEDORES_DEMO
        if not termo_norm or termo_norm in normalizar(item["nome"]) or termo_norm in normalizar(item["detalhe"])
    ]
    existe_exato = any(normalizar(item["nome"]) == termo_norm for item in _FORNECEDORES_DEMO)
    return render(
        request,
        "componentes/autocomplete_lista.html",
        {
            "itens": itens,
            "termo": termo,
            "permitir_criar": bool(permitir_criar),
            "existe_exato": existe_exato,
        },
    )


@router.get("/componentes/tabela")
def demo_tabela(
    request: Request,
    q: str = Query(default=""),
    genero: str = Query(default=""),
    pagina: int = Query(default=1, ge=1),
) -> Response:
    _exigir_modo_dev()
    return render(request, "sistema/_demo_linhas.html", _filtrar_tabela_demo(q, genero, pagina))
