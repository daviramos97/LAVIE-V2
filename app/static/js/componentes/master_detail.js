/**
 * Helper reutilizável Master-Detail (Pedidos e Despesas).
 * - Seleção de linha + carga no painel direito via HTMX
 * - Filtros estilo Excel no cabeçalho (atualiza input hidden e dispara o form)
 * - Navegação por teclado (setas ↑ / ↓)
 * - Rolagem infinita confiável dentro de container com overflow-y: auto
 *   (IntersectionObserver + scroll fallback + clique direto na sentinela)
 */
(function () {
    'use strict';

    window.criarMasterDetail = function criarMasterDetail(cfg) {
        const {
            formId,
            listaId,
            tbodyId,
            painelId,
            hiddenSelId,
            rowPrefix,
            baseUrl,
            dataAttr,
            eventoAtualizado,
            textoVazio,
        } = cfg;

        let observer = null;
        const form = () => document.getElementById(formId);
        const lista = () => document.getElementById(listaId);
        const tbody = () => document.getElementById(tbodyId);
        const painel = () => document.getElementById(painelId);
        const hfSel = () => document.getElementById(hiddenSelId);
        const linhas = () => {
            const tb = tbody();
            return tb ? Array.from(tb.querySelectorAll(`tr[${dataAttr}]`)) : [];
        };

        function marcarLinha(id) {
            const sid = String(id || '');
            linhas().forEach((tr) => tr.classList.toggle('pedido-selecionado', tr.getAttribute(dataAttr) === sid));
            const h = hfSel();
            if (h) h.value = sid;
        }

        function selecionar(id, rolar) {
            if (!id || !painel()) return;
            marcarLinha(id);
            if (rolar) {
                const tr = document.getElementById(rowPrefix + id);
                if (tr) tr.scrollIntoView({ block: 'nearest' });
            }
            if (window.htmx) {
                window.htmx.ajax('GET', `${baseUrl}/${id}`, { target: `#${painelId}`, swap: 'innerHTML' });
            }
        }

        function aplicarFiltro(campo, valor) {
            const f = form();
            if (!f) return;
            const inp = f.querySelector(`[name="${campo}"]`);
            if (inp) inp.value = valor;
            if (window.htmx) window.htmx.trigger(f, 'submit');
            else f.submit();
        }

        function recarregarSeAtual(id) {
            const atual = hfSel() ? hfSel().value : '';
            if (atual && String(id) === String(atual) && window.htmx) {
                window.htmx.ajax('GET', `${baseUrl}/${atual}`, { target: `#${painelId}`, swap: 'innerHTML' });
            }
        }

        function dispararSentinela(tr) {
            if (!tr || tr.dataset.carregando === '1') return;
            const url = tr.dataset.proximaUrl;
            if (!url || !window.htmx) return;
            tr.dataset.carregando = '1';
            const sp = tr.querySelector('.spinner-border');
            const tx = tr.querySelector('.lavie-sentinela-txt');
            if (sp) sp.classList.remove('d-none');
            if (tx) tx.textContent = 'Carregando...';
            window.htmx.ajax('GET', url, { target: tr, swap: 'outerHTML' }).then(
                () => {
                    marcarLinha(hfSel() ? hfSel().value : '');
                    setTimeout(vincularRolagemInfinita, 0);
                },
                () => {
                    tr.dataset.carregando = '0';
                    if (sp) sp.classList.add('d-none');
                    if (tx) tx.textContent = 'Erro ao carregar — clique para tentar novamente';
                }
            );
        }

        function vincularRolagemInfinita() {
            if (observer) {
                observer.disconnect();
                observer = null;
            }
            const l = lista();
            if (!l) return;
            const wrap = l.querySelector('.pedidos-tbl-wrap');
            const sent = l.querySelector('tr.lavie-sentinela[data-proxima-url]');
            if (!wrap || !sent) return;

            sent.onclick = () => dispararSentinela(sent);

            if ('IntersectionObserver' in window) {
                observer = new IntersectionObserver(
                    (entries) => {
                        for (const ent of entries) {
                            if (ent.isIntersecting) {
                                dispararSentinela(ent.target);
                                break;
                            }
                        }
                    },
                    { root: wrap, rootMargin: '320px 0px', threshold: 0 }
                );
                observer.observe(sent);
            }

            // Fallback por evento scroll (garante disparo mesmo em containers recém-redimensionados)
            wrap.onscroll = () => {
                const s = l.querySelector('tr.lavie-sentinela[data-proxima-url]');
                if (!s || s.dataset.carregando === '1') return;
                if (wrap.scrollTop + wrap.clientHeight >= wrap.scrollHeight - 360) {
                    dispararSentinela(s);
                }
            };

            // Se a lista inicial já couber inteira com a sentinela perto do fundo, dispara logo
            if (wrap.scrollHeight <= wrap.clientHeight + 240) {
                dispararSentinela(sent);
            }
        }

        if (eventoAtualizado) {
            document.body.addEventListener(eventoAtualizado.nome, (ev) => {
                const val = ev.detail && ev.detail[eventoAtualizado.campo];
                if (val) recarregarSeAtual(val);
            });
        }

        const regexUrl = new RegExp(`^${baseUrl.replace('/', '\\/')}\\/(\\d+)$`);
        document.body.addEventListener('atualizarOffcanvas', (ev) => {
            const url = ev.detail && ev.detail.url;
            if (!url || !painel()) return;
            const m = String(url).match(regexUrl);
            if (m) recarregarSeAtual(m[1]);
        });

        document.body.addEventListener('htmx:afterSwap', (ev) => {
            const tgt = ev.detail && ev.detail.target;
            if (!tgt) return;
            if (tgt.id === listaId) {
                const atual = hfSel() ? hfSel().value : '';
                const todos = linhas();
                if (!todos.length) {
                    if (hfSel()) hfSel().value = '';
                    if (painel()) {
                        painel().innerHTML = `<div class="p-4 text-center text-muted small m-auto"><i class="bi bi-inbox fs-2 d-block mb-2 opacity-50"></i>${textoVazio || 'Nenhum registro no filtro atual.'}</div>`;
                    }
                } else {
                    const existe = atual && todos.some((tr) => tr.getAttribute(dataAttr) === atual);
                    if (!existe) selecionar(todos[0].getAttribute(dataAttr), false);
                    else marcarLinha(atual);
                }
                vincularRolagemInfinita();
            } else if (tgt.id === tbodyId || (tgt.closest && tgt.closest(`#${tbodyId}`))) {
                marcarLinha(hfSel() ? hfSel().value : '');
                vincularRolagemInfinita();
            }
        });

        document.body.addEventListener('htmx:afterSettle', () => {
            const l = lista();
            const sent = l && l.querySelector('tr.lavie-sentinela[data-proxima-url]');
            if (sent && !observer) vincularRolagemInfinita();
        });

        document.addEventListener('keydown', (ev) => {
            if (ev.key !== 'ArrowDown' && ev.key !== 'ArrowUp') return;
            const tag = (ev.target && ev.target.tagName) || '';
            if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
            if (document.querySelector('.modal.show, .offcanvas.show, .dropdown-menu.show')) return;
            const todos = linhas();
            if (!todos.length) return;
            ev.preventDefault();
            const atual = hfSel() ? hfSel().value : '';
            let idx = todos.findIndex((tr) => tr.getAttribute(dataAttr) === atual);
            idx = idx === -1 ? 0 : (ev.key === 'ArrowDown' ? Math.min(todos.length - 1, idx + 1) : Math.max(0, idx - 1));
            selecionar(todos[idx].getAttribute(dataAttr), true);
        });

        if (document.readyState === 'loading') {
            document.addEventListener('DOMContentLoaded', vincularRolagemInfinita);
        } else {
            vincularRolagemInfinita();
        }

        return { selecionar, aplicarFiltro, marcarLinha, vincularRolagemInfinita };
    };
})();
