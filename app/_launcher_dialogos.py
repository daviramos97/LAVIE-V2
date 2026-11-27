"""Diálogos gráficos (tkinter) usados pelo launcher desktop em alertas e conflitos."""

from __future__ import annotations

from pathlib import Path

from app.sync import InfoBanco, ResultadoInicio, StatusTrava


def mostrar_alerta(titulo: str, mensagem: str, *, erro: bool = True) -> None:
    """Exibe caixa de diálogo de erro ou aviso sem janela principal visível."""
    import tkinter as tk
    from tkinter import messagebox

    raiz = tk.Tk()
    raiz.withdraw()
    raiz.attributes("-topmost", True)
    try:
        if erro:
            messagebox.showerror(titulo, mensagem, parent=raiz)
        else:
            messagebox.showwarning(titulo, mensagem, parent=raiz)
    finally:
        raiz.destroy()


def dialogo_opcoes(
    titulo: str,
    mensagem: str,
    opcoes: list[tuple[str, str]],
    *,
    padrao: str,
    icone: Path | None = None,
) -> str:
    """Exibe diálogo modal centralizado com botões explícitos em PT-BR."""
    import tkinter as tk

    escolha = {"valor": padrao}
    janela = tk.Tk()
    janela.title(titulo)
    janela.resizable(False, False)
    janela.attributes("-topmost", True)
    if icone is not None and icone.is_file():
        try:
            janela.iconbitmap(str(icone))
        except tk.TclError:
            pass

    quadro = tk.Frame(janela, padx=20, pady=16)
    quadro.pack(fill="both", expand=True)

    tk.Label(
        quadro,
        text=mensagem,
        justify="left",
        anchor="w",
        wraplength=480,
        font=("Segoe UI", 10),
    ).pack(fill="x", pady=(0, 16))

    barra = tk.Frame(quadro)
    barra.pack(fill="x", anchor="e")

    def _escolher(valor: str) -> None:
        escolha["valor"] = valor
        janela.destroy()

    for codigo, rotulo in opcoes:
        eh_padrao = codigo == padrao
        btn = tk.Button(
            barra,
            text=rotulo,
            padx=12,
            pady=5,
            default="active" if eh_padrao else "normal",
            command=lambda c=codigo: _escolher(c),
        )
        btn.pack(side="right", padx=(8, 0))
        if eh_padrao:
            btn.focus_set()

    janela.bind("<Escape>", lambda _e: _escolher(padrao))
    janela.protocol("WM_DELETE_WINDOW", lambda: _escolher(padrao))
    janela.update_idletasks()
    x = (janela.winfo_screenwidth() - janela.winfo_width()) // 2
    y = (janela.winfo_screenheight() - janela.winfo_height()) // 2
    janela.geometry(f"+{max(0, x)}+{max(0, y)}")
    janela.mainloop()
    return escolha["valor"]


def formatar_info_banco(titulo: str, info: InfoBanco) -> str:
    """Formata metadados de um banco SQLite para exibição em diálogo de conflito."""
    if not info.existe:
        return f"{titulo}: arquivo ausente"
    maquina = info.sync_ultima_maquina or "não informada"
    envio = info.sync_ultimo_envio or "não informado"
    mod = info.modificado_em or "não informada"
    return (
        f"{titulo}:\n"
        f"  • Versão (sync_seq): {info.sync_seq}\n"
        f"  • Último computador: {maquina}\n"
        f"  • Último envio: {envio}\n"
        f"  • Data do arquivo: {mod}"
    )


def perguntar_trava_ativa(trava: StatusTrava, *, icone: Path | None = None) -> bool:
    """Mostra qual PC está com o sistema aberto e pergunta se o usuário quer forçar."""
    minutos = trava.minutos_desde_heartbeat
    tempo_txt = "menos de 1 minuto" if minutos < 1 else f"{minutos} minuto(s)"
    alvo = "neste computador" if trava.mesma_maquina else f"no computador '{trava.maquina}'"
    msg = (
        f"O La Vie en Parfum parece estar aberto {alvo} "
        f"(usuário '{trava.usuario or 'desconhecido'}', último sinal há {tempo_txt}).\n\n"
        "Usar o sistema em dois lugares ao mesmo tempo pode gerar conflitos de dados.\n"
        "Feche a outra janela antes de continuar."
    )
    resp = dialogo_opcoes(
        "La Vie en Parfum — Sistema em uso",
        msg,
        [("forcar", "Abrir mesmo assim (forçar)"), ("cancelar", "Cancelar")],
        padrao="cancelar",
        icone=icone,
    )
    return resp == "forcar"


def perguntar_conflito(resultado: ResultadoInicio, *, icone: Path | None = None) -> str:
    """Pergunta ao usuário qual versão manter em caso de CONFLITO_LOCAL_MAIS_NOVO."""
    msg = (
        "A cópia local deste computador está mais recente do que a versão no Google Drive "
        "(por exemplo, o computador foi desligado sem internet no último uso).\n\n"
        f"{formatar_info_banco('Cópia local (este PC)', resultado.local)}\n\n"
        f"{formatar_info_banco('Versão no Google Drive', resultado.drive)}\n\n"
        "Qual versão deseja manter? A cópia descartada será salva automaticamente "
        "na pasta backups/ do Google Drive."
    )
    return dialogo_opcoes(
        "La Vie en Parfum — Conflito de sincronização",
        msg,
        [
            ("local", "Manter cópia local"),
            ("drive", "Baixar do Drive"),
            ("cancelar", "Cancelar"),
        ],
        padrao="cancelar",
        icone=icone,
    )
