"""Helpers da camada web: Jinja2, filtros, menu, HTMX, toasts e modais."""

from __future__ import annotations

import json
from enum import StrEnum
from pathlib import Path
from typing import Any

from fastapi import Request, Response
from fastapi.templating import Jinja2Templates

from app.config import settings
from app.enums import ROTULOS, rotulo
from app.services.insumos import formatar_custo_unitario
from app.util.datas import formatar_data, formatar_data_hora, formatar_pedido
from app.util.dinheiro import brl
from app.util.texto import formatar_cpf, formatar_telefone

APP_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = APP_DIR / "templates"

MENU_GRUPOS: list[dict[str, Any]] = [
    {
        "grupo": "Início",
        "itens": [
            {"titulo": "Dashboard", "url": "/", "icone": "bi-speedometer2", "exato": True},
        ],
    },
    {
        "grupo": "Vendas",
        "itens": [
            {"titulo": "PDV", "url": "/pdv", "icone": "bi-cart-plus"},
            {"titulo": "Pedidos", "url": "/pedidos", "icone": "bi-receipt-cutoff"},
        ],
    },
    {
        "grupo": "Produção",
        "itens": [
            {"titulo": "Fórmulas", "url": "/producao/formulas", "icone": "bi-eyedropper"},
            {"titulo": "Lotes & Bancada", "url": "/producao/lotes", "icone": "bi-clipboard2-check"},
            {"titulo": "Insumos & Embalagens", "url": "/producao/insumos", "icone": "bi-droplet-half"},
            {"titulo": "Engenharia de Custos", "url": "/producao/custos", "icone": "bi-calculator"},
        ],
    },
    {
        "grupo": "Cadastros",
        "itens": [
            {"titulo": "Produtos", "url": "/produtos", "icone": "bi-box-seam"},
            {"titulo": "Estoque", "url": "/estoque", "icone": "bi-boxes"},
            {"titulo": "Clientes", "url": "/clientes", "icone": "bi-people"},
            {"titulo": "Vendedores", "url": "/vendedores", "icone": "bi-person-badge"},
            {"titulo": "Fornecedores", "url": "/fornecedores", "icone": "bi-truck"},
        ],
    },
    {
        "grupo": "Financeiro",
        "itens": [
            {"titulo": "Despesas", "url": "/despesas", "icone": "bi-wallet2"},
            {"titulo": "Contas a pagar", "url": "/financeiro/pagar", "icone": "bi-arrow-up-right-circle"},
            {"titulo": "Contas a receber", "url": "/financeiro/receber", "icone": "bi-arrow-down-left-circle"},
            {"titulo": "Fluxo de caixa", "url": "/financeiro/fluxo", "icone": "bi-cash-stack"},
            {"titulo": "Previsão mensal", "url": "/financeiro/previsao", "icone": "bi-calendar-check"},
            {"titulo": "Contas bancárias", "url": "/financeiro/contas", "icone": "bi-bank"},
            {"titulo": "Cartões", "url": "/financeiro/cartoes", "icone": "bi-credit-card"},
            {"titulo": "Custos fixos", "url": "/custos-fixos", "icone": "bi-arrow-repeat"},
            {"titulo": "Comissões", "url": "/comissoes", "icone": "bi-percent"},
        ],
    },
    {
        "grupo": "Sistema",
        "itens": [
            {"titulo": "Configurações", "url": "/config", "icone": "bi-gear"},
            {"titulo": "Integridade", "url": "/sistema/integridade", "icone": "bi-shield-check"},
            {"titulo": "Componentes", "url": "/sistema/componentes", "icone": "bi-palette2", "apenas_dev": True},
        ],
    },
]


def opcoes_select(opcoes: Any) -> list[tuple[str, str]]:
    """Normaliza opcoes para lista de pares (valor, rotulo) usada em campo_select.

    Aceita classe StrEnum, lista de StrEnum, dict ou lista de pares (valor, rotulo).
    """
    if isinstance(opcoes, type) and issubclass(opcoes, StrEnum):
        mapa = ROTULOS.get(opcoes, {})
        return [(str(m.value), mapa.get(m, str(m.value))) for m in opcoes]
    if isinstance(opcoes, dict):
        return [(str(k.value if isinstance(k, StrEnum) else k), str(v)) for k, v in opcoes.items()]
    resultado: list[tuple[str, str]] = []
    for item in opcoes or ():
        if isinstance(item, StrEnum):
            resultado.append((str(item.value), rotulo(item)))
        elif isinstance(item, (tuple, list)) and len(item) >= 2:
            chave = item[0].value if isinstance(item[0], StrEnum) else item[0]
            resultado.append((str(chave), str(item[1])))
        else:
            resultado.append((str(item), str(item)))
    return resultado


def eh_menu_ativo(caminho_atual: str, item: dict[str, Any]) -> bool:
    """Indica se um item da sidebar corresponde à rota atual."""
    url = item["url"]
    if item.get("exato") or url == "/":
        return caminho_atual == url
    return caminho_atual == url or caminho_atual.startswith(url + "/")


def centavos_input(cent: int | None) -> str:
    """Formata centavos inteiros para campo de entrada BR (ex.: '1.234,56')."""
    if cent is None:
        return "0,00"
    sinal = "-" if cent < 0 else ""
    reais, centavos = divmod(abs(int(cent)), 100)
    reais_fmt = f"{reais:,}".replace(",", ".")
    return f"{sinal}{reais_fmt},{centavos:02d}"


def classe_colecao(colecao: str | None, genero: str | None = None) -> str:
    """Retorna a classe CSS oficial (cores do catálogo) para a coleção e gênero."""
    col = (colecao or "").strip().upper()
    fem = (genero or "").strip().upper() == "FEMININO"
    if col == "SIGNATURE":
        return "badge-colecao badge-col-signature"
    if col == "STRONG":
        return "badge-colecao badge-col-strong"
    if col == "CRUSH":
        return "badge-colecao badge-col-crush"
    if col == "DREAM":
        return "badge-colecao badge-col-dream"
    if col == "SOFT":
        return "badge-colecao badge-col-soft-fem" if fem else "badge-colecao badge-col-soft"
    if col == "JOY":
        return "badge-colecao badge-col-joy-fem" if fem else "badge-colecao badge-col-joy"
    return "badge-colecao badge-col-default"


templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
templates.env.auto_reload = settings.modo == "dev"
templates.env.filters["brl"] = brl
templates.env.filters["centavos_input"] = centavos_input
templates.env.filters["data"] = formatar_data
templates.env.filters["data_hora"] = formatar_data_hora
templates.env.filters["pedido"] = formatar_pedido
templates.env.filters["rotulo"] = rotulo
templates.env.filters["telefone"] = formatar_telefone
templates.env.filters["cpf"] = formatar_cpf
templates.env.filters["custo_unit"] = formatar_custo_unitario
templates.env.globals["MENU_GRUPOS"] = MENU_GRUPOS
templates.env.globals["eh_menu_ativo"] = eh_menu_ativo
templates.env.globals["opcoes_select"] = opcoes_select
templates.env.globals["classe_colecao"] = classe_colecao
def _eh_modo_dev() -> bool:
    import app.config

    return app.config.settings.modo == "dev"


_ASSET_URL_CACHE: dict[str, str] = {}


def asset_url(caminho: str) -> str:
    """Retorna /static/<caminho>?v=<mtime> (em cache na memória em prod)."""
    limpo = caminho.lstrip("/")
    if not _eh_modo_dev() and limpo in _ASSET_URL_CACHE:
        return _ASSET_URL_CACHE[limpo]
    arq = APP_DIR / "static" / limpo
    try:
        url = f"/static/{limpo}?v={int(arq.stat().st_mtime)}"
    except OSError:
        url = f"/static/{limpo}"
    if not _eh_modo_dev():
        _ASSET_URL_CACHE[limpo] = url
    return url


def _obter_sync_inicial(request: Request) -> dict[str, Any]:
    from app.routes.sistema import _obter_contexto_sync

    return _obter_contexto_sync(request)


def _obter_att_inicial() -> Any:
    from app.services.atualizacao import obter_status_atualizacao

    return obter_status_atualizacao(forcar=False, assincrono=True)


templates.env.globals["modo_dev"] = _eh_modo_dev
templates.env.globals["asset_url"] = asset_url
templates.env.globals["obter_sync_inicial"] = _obter_sync_inicial
templates.env.globals["obter_att_inicial"] = _obter_att_inicial


def eh_htmx(request: Request) -> bool:
    """Retorna True se a requisição veio do HTMX (header HX-Request)."""
    return request.headers.get("HX-Request", "").lower() == "true"


def adicionar_hx_trigger(response: Response, evento: str, dados: Any = True) -> Response:
    """Adiciona um evento ao header HX-Trigger preservando eventos já registrados."""
    atual = response.headers.get("HX-Trigger")
    payload: dict[str, Any] = {}
    if atual:
        try:
            carregado = json.loads(atual)
            if isinstance(carregado, dict):
                payload = carregado
        except json.JSONDecodeError:
            payload = {atual: True}

    payload[evento] = dados
    response.headers["HX-Trigger"] = json.dumps(payload, ensure_ascii=True)
    return response


def render(
    request: Request,
    nome_template: str,
    contexto: dict[str, Any] | None = None,
    parcial: str | None = None,
    status: int = 200,
) -> Response:
    """Renderiza template Jinja2, escolhendo a parcial automaticamente em requisições HTMX."""
    escolhido = parcial if (parcial and eh_htmx(request)) else nome_template
    dados = dict(contexto) if contexto else {}
    resp = templates.TemplateResponse(
        request=request,
        name=escolhido,
        context=dados,
        status_code=status,
    )
    sec_purpose = request.headers.get("Sec-Purpose", "").lower()
    if sec_purpose.startswith("prefetch"):
        resp.headers.setdefault("Cache-Control", "private, max-age=5")
    else:
        resp.headers.setdefault("Cache-Control", "no-store")
    return resp


def acao_desfazer(
    url: str,
    *,
    dados: dict[str, Any] | None = None,
    offcanvas: str | None = None,
    rotulo: str = "Desfazer",
) -> dict[str, Any]:
    """Monta payload de ação rápida (ex.: botão Desfazer) para o toast."""
    acao: dict[str, Any] = {"rotulo": rotulo, "url": url, "metodo": "POST"}
    if dados:
        acao["dados"] = dados
    if offcanvas:
        acao["offcanvas"] = offcanvas
    return acao


def toast(
    response: Response,
    mensagem: str,
    tipo: str = "sucesso",
    *,
    duracao: int | None = None,
    acao: dict[str, Any] | None = None,
) -> Response:
    """Adiciona evento de toast no header HX-Trigger."""
    payload: dict[str, Any] = {"mensagem": mensagem, "tipo": tipo}
    if duracao is not None:
        payload["duracao"] = int(duracao)
    elif acao is not None:
        payload["duracao"] = 5000
    if acao is not None:
        payload["acao"] = acao
    return adicionar_hx_trigger(response, "mostrarToast", payload)


def fechar_modal(
    response: Response | None = None,
    mensagem: str | None = None,
    tipo: str = "sucesso",
    eventos: dict[str, Any] | None = None,
    *,
    duracao: int | None = None,
    acao: dict[str, Any] | None = None,
) -> Response:
    """Anexa header HX-Trigger para fechar o modal principal (e exibir toast opcional)."""
    resp = response if response is not None else Response(status_code=200)
    adicionar_hx_trigger(resp, "fecharModal", True)
    if mensagem:
        toast(resp, mensagem, tipo=tipo, duracao=duracao, acao=acao)
    if eventos:
        for nome_ev, valor_ev in eventos.items():
            adicionar_hx_trigger(resp, nome_ev, valor_ev)
    return resp


def fechar_offcanvas(
    response: Response | None = None,
    mensagem: str | None = None,
    tipo: str = "sucesso",
    eventos: dict[str, Any] | None = None,
) -> Response:
    """Anexa header HX-Trigger para fechar o offcanvas lateral (e exibir toast opcional)."""
    resp = response if response is not None else Response(status_code=200)
    adicionar_hx_trigger(resp, "fecharOffcanvas", True)
    if mensagem:
        toast(resp, mensagem, tipo=tipo)
    if eventos:
        for nome_ev, valor_ev in eventos.items():
            adicionar_hx_trigger(resp, nome_ev, valor_ev)
    return resp


def resposta_erro_formulario(
    request: Request,
    nome_template: str,
    contexto: dict[str, Any] | None = None,
    mensagem_toast: str | None = None,
    status: int = 422,
) -> Response:
    """Renderiza formulário com erros de validação (status 422) e toast opcional."""
    resp = render(request, nome_template, contexto=contexto, status=status)
    if mensagem_toast:
        toast(resp, mensagem_toast, tipo="erro")
    return resp
