/**
 * ERP La Vie en Parfum v2 — Script base da interface
 * Responsabilidades: tema, sidebar, toasts, modal/offcanvas, confirmacao e config HTMX.
 */
(function () {
    'use strict';

    const CHAVE_TEMA = 'lavie_tema';
    const CHAVE_SIDEBAR = 'lavie_sidebar';

    function temaAtual() {
        return document.documentElement.getAttribute('data-theme') === 'dark' ? 'dark' : 'light';
    }

    function atualizarBotaoTema(tema) {
        const btn = document.getElementById('btn-alternar-tema');
        if (!btn) return;
        const icone = btn.querySelector('i');
        const rotulo = btn.querySelector('[data-tema-rotulo]');
        if (tema === 'dark') {
            if (icone) icone.className = 'bi bi-sun-fill';
            if (rotulo) rotulo.textContent = 'Claro';
            btn.title = 'Mudar para tema claro';
            btn.setAttribute('aria-label', 'Mudar para tema claro');
        } else {
            if (icone) icone.className = 'bi bi-moon-stars-fill';
            if (rotulo) rotulo.textContent = 'Escuro';
            btn.title = 'Mudar para tema escuro';
            btn.setAttribute('aria-label', 'Mudar para tema escuro');
        }
    }

    function aplicarTema(tema, persistir) {
        const normalizado = tema === 'dark' ? 'dark' : 'light';
        document.documentElement.setAttribute('data-theme', normalizado);
        document.documentElement.setAttribute('data-bs-theme', normalizado);
        if (persistir) {
            try { localStorage.setItem(CHAVE_TEMA, normalizado); } catch (_) {}
        }
        atualizarBotaoTema(normalizado);
        window.dispatchEvent(new CustomEvent('lavie:tema-alterado', { detail: { tema: normalizado } }));
    }

    function alternarTema() {
        aplicarTema(temaAtual() === 'dark' ? 'light' : 'dark', true);
    }

    function alternarSidebar() {
        const recolhida = document.body.classList.toggle('sidebar-recolhida');
        try { localStorage.setItem(CHAVE_SIDEBAR, recolhida ? 'recolhida' : 'aberta'); } catch (_) {}
        const btn = document.getElementById('btn-toggle-sidebar');
        if (btn) btn.setAttribute('aria-expanded', String(!recolhida));
        window.dispatchEvent(new Event('resize'));
    }

    const ESTILOS_TOAST = {
        sucesso: { classe: 'text-bg-success', icone: 'bi-check-circle-fill' },
        erro:    { classe: 'text-bg-danger',  icone: 'bi-exclamation-octagon-fill' },
        aviso:   { classe: 'text-bg-warning', icone: 'bi-exclamation-triangle-fill' },
        info:    { classe: 'text-bg-info',    icone: 'bi-info-circle-fill' },
    };

    function mostrarToast(mensagem, tipo, opcoes) {
        const container = document.getElementById('container-toasts');
        if (!container || !mensagem) return;
        const estilo = ESTILOS_TOAST[tipo] || ESTILOS_TOAST.sucesso;
        const fundoClaro = (tipo === 'aviso' || tipo === 'info');
        const cfg = opcoes || {};

        const el = document.createElement('div');
        el.className = 'toast align-items-center border-0 ' + estilo.classe;
        el.setAttribute('role', 'alert');
        el.setAttribute('aria-live', 'assertive');
        el.setAttribute('aria-atomic', 'true');

        const corpo = document.createElement('div');
        corpo.className = 'd-flex align-items-center';

        const texto = document.createElement('div');
        texto.className = 'toast-body d-flex align-items-center gap-2 flex-grow-1';
        const icone = document.createElement('i');
        icone.className = 'bi ' + estilo.icone;
        const span = document.createElement('span');
        span.textContent = String(mensagem);
        texto.appendChild(icone);
        texto.appendChild(span);

        const delay = Number(cfg.duracao) > 0 ? Number(cfg.duracao) : 5000;
        const instancia = bootstrap.Toast.getOrCreateInstance(el, { delay });
        corpo.appendChild(texto);

        if (cfg.acao && cfg.acao.url) {
            const btnAcao = document.createElement('button');
            btnAcao.type = 'button';
            btnAcao.className = 'btn btn-sm py-0 px-2 fw-semibold ms-1 flex-shrink-0 ' +
                (fundoClaro ? 'btn-outline-dark' : 'btn-outline-light');
            btnAcao.textContent = String(cfg.acao.rotulo || 'Desfazer');
            btnAcao.addEventListener('click', () => {
                btnAcao.disabled = true;
                instancia.hide();
                if (!window.htmx) return;
                const offEl = document.getElementById('offcanvas-principal');
                const painel = offEl && offEl.classList.contains('show')
                    ? document.querySelector('#offcanvas-conteudo [data-offcanvas-url]')
                    : null;
                const usarOff = Boolean(
                    cfg.acao.offcanvas && painel && painel.getAttribute('data-offcanvas-url') === cfg.acao.offcanvas
                );
                window.htmx.ajax(cfg.acao.metodo || 'POST', cfg.acao.url, {
                    target: usarOff ? '#offcanvas-conteudo' : undefined,
                    swap: usarOff ? 'innerHTML' : 'none',
                    values: cfg.acao.dados || undefined,
                });
            }, { once: true });
            corpo.appendChild(btnAcao);
        }

        const fechar = document.createElement('button');
        fechar.type = 'button';
        fechar.className = 'btn-close me-2 ms-2 m-auto' + (fundoClaro ? '' : ' btn-close-white');
        fechar.setAttribute('data-bs-dismiss', 'toast');
        fechar.setAttribute('aria-label', 'Fechar');

        corpo.appendChild(fechar);
        el.appendChild(corpo);
        container.appendChild(el);

        el.addEventListener('hidden.bs.toast', () => el.remove(), { once: true });
        instancia.show();
    }

    function obterModal(id) {
        const el = document.getElementById(id || 'modal-principal');
        return el ? bootstrap.Modal.getOrCreateInstance(el) : null;
    }

    function obterOffcanvas(id) {
        const el = document.getElementById(id || 'offcanvas-principal');
        return el ? bootstrap.Offcanvas.getOrCreateInstance(el) : null;
    }

    function abrirModal(id) { const m = obterModal(id); if (m) m.show(); }
    function fecharModal(id) { const m = obterModal(id); if (m) m.hide(); }
    function abrirOffcanvas(id) { const o = obterOffcanvas(id); if (o) o.show(); }
    function fecharOffcanvas(id) { const o = obterOffcanvas(id); if (o) o.hide(); }

    function confirmar(opcoes) {
        window.dispatchEvent(new CustomEvent('lavie:abrir-confirmacao', { detail: opcoes || {} }));
    }

    function extrairMensagemToast(detalhe) {
        if (!detalhe) return null;
        if (typeof detalhe === 'string') return { mensagem: detalhe, tipo: 'sucesso' };
        if (typeof detalhe.mensagem === 'string') {
            return {
                mensagem: detalhe.mensagem,
                tipo: detalhe.tipo || 'sucesso',
                duracao: detalhe.duracao,
                acao: detalhe.acao,
            };
        }
        return null;
    }

    document.addEventListener('DOMContentLoaded', () => {
        atualizarBotaoTema(temaAtual());

        const btnTema = document.getElementById('btn-alternar-tema');
        if (btnTema) btnTema.addEventListener('click', alternarTema);

        const btnSidebar = document.getElementById('btn-toggle-sidebar');
        if (btnSidebar) {
            btnSidebar.setAttribute('aria-expanded', String(!document.body.classList.contains('sidebar-recolhida')));
            btnSidebar.addEventListener('click', alternarSidebar);
        }

        const sidebarEl = document.getElementById('sidebar');
        if (sidebarEl) {
            const salvarScrollSidebar = () => {
                try { sessionStorage.setItem('lavie_sidebar_scroll', String(sidebarEl.scrollTop)); } catch (_) {}
            };
            sidebarEl.addEventListener('scroll', salvarScrollSidebar, { passive: true });
            sidebarEl.addEventListener('click', (ev) => {
                if (ev.target.closest('a.lavie-nav-link')) salvarScrollSidebar();
            });
        }

        const btnSair = document.getElementById('btn-sair-sistema');
        if (btnSair) {
            btnSair.addEventListener('click', () => {
                confirmar({
                    titulo: 'Sair do sistema?',
                    texto: 'Deseja sair e fechar o ERP La Vie en Parfum? Todas as alterações pendentes serão sincronizadas automaticamente.',
                    textoBotao: 'Sim, sair e fechar',
                    aoConfirmar: async () => {
                        try {
                            const resp = await fetch('/sair-e-fechar', {
                                method: 'POST',
                                credentials: 'same-origin',
                            });
                            const dados = resp.ok ? await resp.json() : {};
                            window.close();
                            if (!dados.encerrando) {
                                window.location.href = '/login';
                            } else {
                                document.body.innerHTML = '<div class="d-flex vh-100 align-items-center justify-content-center text-center p-4"><div><h5 class="fw-bold mb-2">Sistema encerrado com segurança</h5><p class="text-muted mb-0">Você já pode fechar esta janela.</p></div></div>';
                            }
                        } catch (_) {
                            window.close();
                        }
                    },
                });
            });
        }

        const limparConteudoAoFechar = (idWrapper, idConteudo) => {
            const wrapper = document.getElementById(idWrapper);
            if (!wrapper) return;
            wrapper.addEventListener('hidden.bs.modal', () => {
                const alvo = document.getElementById(idConteudo);
                if (alvo) alvo.innerHTML = '';
                const dialog = wrapper.querySelector('.modal-dialog');
                if (dialog) {
                    dialog.classList.remove('modal-sm', 'modal-xl');
                    dialog.classList.add('modal-lg');
                }
            });
            wrapper.addEventListener('hidden.bs.offcanvas', () => {
                const alvo = document.getElementById(idConteudo);
                if (alvo) alvo.innerHTML = '';
            });
        };
        limparConteudoAoFechar('modal-principal', 'modal-conteudo');
        limparConteudoAoFechar('offcanvas-principal', 'offcanvas-conteudo');
    });

    // Ouvintes de eventos HX-Trigger (servidor -> interface)
    document.body.addEventListener('mostrarToast', (ev) => {
        const info = extrairMensagemToast(ev.detail);
        if (info) mostrarToast(info.mensagem, info.tipo, info);
    });
    document.body.addEventListener('toast', (ev) => {
        const info = extrairMensagemToast(ev.detail);
        if (info) mostrarToast(info.mensagem, info.tipo, info);
    });
    document.body.addEventListener('abrirModal', () => abrirModal());
    document.body.addEventListener('fecharModal', () => fecharModal());
    document.body.addEventListener('abrirOffcanvas', () => abrirOffcanvas());
    document.body.addEventListener('fecharOffcanvas', () => fecharOffcanvas());
    document.body.addEventListener('atualizarOffcanvas', (ev) => {
        if (!window.htmx) return;
        const offcanvasEl = document.getElementById('offcanvas-principal');
        if (!offcanvasEl || !offcanvasEl.classList.contains('show')) return;
        const painel = document.querySelector('#offcanvas-conteudo [data-offcanvas-url]');
        if (!painel) return;
        const urlAtual = painel.getAttribute('data-offcanvas-url');
        if (!urlAtual) return;
        const det = ev.detail;
        const alvo = typeof det === 'string' ? det : (det && (det.url || (typeof det.value === 'string' ? det.value : '')));
        if (alvo && alvo !== urlAtual) return;
        window.htmx.ajax('GET', urlAtual, { target: '#offcanvas-conteudo', swap: 'innerHTML' });
    });

    // Abertura automática de modal/offcanvas quando HTMX carrega conteúdo neles
    document.body.addEventListener('htmx:afterSwap', (ev) => {
        const alvo = ev.detail && ev.detail.target;
        if (!alvo) return;
        if (alvo.id === 'modal-conteudo' && alvo.innerHTML.trim() !== '') {
            const dialog = document.querySelector('#modal-principal .modal-dialog');
            if (dialog) {
                dialog.classList.remove('modal-sm', 'modal-lg', 'modal-xl');
                const tam = alvo.querySelector('[data-modal-tamanho]')?.getAttribute('data-modal-tamanho') || 'modal-lg';
                dialog.classList.add(tam);
            }
            abrirModal();
        }
        if (alvo.id === 'offcanvas-conteudo' && alvo.innerHTML.trim() !== '') abrirOffcanvas();
    });

    // Tratamento de 422 (formulário com erro de validação) no HTMX
    document.body.addEventListener('htmx:beforeSwap', (ev) => {
        const xhr = ev.detail && ev.detail.xhr;
        if (!xhr || xhr.status !== 422) return;
        const tipo = (xhr.getResponseHeader('Content-Type') || '').toLowerCase();
        if (tipo.includes('application/json')) {
            ev.detail.shouldSwap = false;
            try {
                const corpo = JSON.parse(xhr.responseText);
                if (corpo && corpo.erro && !xhr.getResponseHeader('HX-Trigger')) {
                    mostrarToast(corpo.erro, 'erro');
                }
            } catch (_) {
                mostrarToast('Verifique os dados informados.', 'erro');
            }
            return;
        }
        ev.detail.shouldSwap = true;
        ev.detail.isError = false;
    });

    // Erro 500 ou falha de rede no HTMX -> toast amigável
    document.body.addEventListener('htmx:responseError', (ev) => {
        const xhr = ev.detail && ev.detail.xhr;
        if (!xhr) return;
        if (xhr.status === 401 && xhr.getResponseHeader('HX-Redirect')) return;
        if (xhr.getResponseHeader('HX-Trigger')) return;
        if (xhr.status >= 500) {
            mostrarToast('Erro inesperado. Detalhes no log.', 'erro');
        } else if (xhr.status === 404) {
            mostrarToast('Registro ou página não encontrado.', 'erro');
        }
    });

    document.body.addEventListener('htmx:sendError', () => {
        mostrarToast('Não foi possível conectar ao servidor.', 'erro');
    });

    // Delegação declarativa para abrir modal único de confirmação (atributos data-confirmar-*)
    document.addEventListener('click', (ev) => {
        const gatilho = ev.target.closest('[data-confirmar-titulo], [data-confirmar-texto]');
        if (!gatilho) return;
        ev.preventDefault();
        confirmar({
            titulo: gatilho.getAttribute('data-confirmar-titulo') || 'Confirmar ação',
            texto: gatilho.getAttribute('data-confirmar-texto') || 'Tem certeza que deseja continuar?',
            textoBotao: gatilho.getAttribute('data-confirmar-botao') || 'Confirmar',
            textoConfirmacao: gatilho.getAttribute('data-confirmar-digitar') || '',
            url: gatilho.getAttribute('data-confirmar-url') || '',
            metodo: gatilho.getAttribute('data-confirmar-metodo') || 'POST',
            alvo: gatilho.getAttribute('data-confirmar-alvo') || '',
            swap: gatilho.getAttribute('data-confirmar-swap') || 'none',
        });
    });

    // Componente Alpine do modal único de confirmação
    let callbackConfirmacao = null;
    document.addEventListener('alpine:init', () => {
        Alpine.data('confirmacaoModal', () => ({
            titulo: 'Confirmar ação',
            texto: '',
            textoBotao: 'Confirmar',
            textoConfirmacao: '',
            digitado: '',
            url: '',
            metodo: 'POST',
            alvo: '',
            swap: 'none',

            get podeConfirmar() {
                if (!this.textoConfirmacao) return true;
                return this.digitado.trim().toUpperCase() === this.textoConfirmacao.trim().toUpperCase();
            },

            abrir(opcoes) {
                this.titulo = opcoes.titulo || 'Confirmar ação';
                this.texto = opcoes.texto || 'Tem certeza que deseja continuar?';
                this.textoBotao = opcoes.textoBotao || 'Confirmar';
                this.textoConfirmacao = opcoes.textoConfirmacao || '';
                this.digitado = '';
                this.url = opcoes.url || '';
                this.metodo = (opcoes.metodo || 'POST').toUpperCase();
                this.alvo = opcoes.alvo || '';
                this.swap = opcoes.swap || 'none';
                callbackConfirmacao = typeof opcoes.aoConfirmar === 'function' ? opcoes.aoConfirmar : null;
                abrirModal('modal-confirmacao');
            },

            executar() {
                if (!this.podeConfirmar) return;
                const fn = callbackConfirmacao;
                callbackConfirmacao = null;
                fecharModal('modal-confirmacao');
                if (fn) {
                    fn();
                    return;
                }
                if (this.url && window.htmx) {
                    const cfg = { swap: this.swap || 'none' };
                    if (this.alvo) cfg.target = this.alvo;
                    if (this.textoConfirmacao) {
                        cfg.values = { confirmacao_numero: this.digitado.trim() };
                    }
                    window.htmx.ajax(this.metodo, this.url, cfg);
                }
            },
        }));
    });

    window.LaVie = {
        alternarTema,
        aplicarTema,
        alternarSidebar,
        mostrarToast,
        abrirModal,
        fecharModal,
        abrirOffcanvas,
        fecharOffcanvas,
        confirmar,
    };
})();
