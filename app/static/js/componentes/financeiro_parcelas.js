/**
 * Componente Alpine de seleção em lote para Contas a Pagar e Contas a Receber.
 * Nenhum cálculo monetário é feito no navegador.
 */
(function () {
    'use strict';

    document.addEventListener('alpine:init', () => {
        Alpine.data('selecaoParcelas', (hojeIso) => ({
            selecionados: [],
            pagoEm: hojeIso || '',
            contaId: '',

            init() {
                document.body.addEventListener('limparSelecaoParcelas', () => this.limpar());
                document.body.addEventListener('htmx:afterSwap', (ev) => {
                    if (ev.detail && ev.detail.target && ev.detail.target.id === 'lista-parcelas-container') {
                        this.limpar();
                    }
                });
            },

            sincronizar() {
                const marcados = Array.from(
                    document.querySelectorAll('#lista-parcelas-container input.chk-parcela:checked')
                );
                this.selecionados = marcados.map((el) => el.value);
                const mestre = document.getElementById('chk-selecionar-todas-parcelas');
                const todos = document.querySelectorAll('#lista-parcelas-container input.chk-parcela');
                if (mestre) {
                    mestre.checked = todos.length > 0 && marcados.length === todos.length;
                    mestre.indeterminate = marcados.length > 0 && marcados.length < todos.length;
                }
            },

            alternarTodos(marcar) {
                document.querySelectorAll('#lista-parcelas-container input.chk-parcela').forEach((el) => {
                    el.checked = Boolean(marcar);
                });
                this.sincronizar();
            },

            limpar() {
                document.querySelectorAll('#lista-parcelas-container input.chk-parcela').forEach((el) => {
                    el.checked = false;
                });
                const mestre = document.getElementById('chk-selecionar-todas-parcelas');
                if (mestre) {
                    mestre.checked = false;
                    mestre.indeterminate = false;
                }
                this.selecionados = [];
            },

            pagarLote() {
                if (!this.selecionados.length || !window.htmx) return;
                window.htmx.ajax('POST', '/financeiro/parcelas/pagar-lote', {
                    swap: 'none',
                    values: {
                        parcela_ids: this.selecionados,
                        pago_em: this.pagoEm,
                        conta_id: this.contaId,
                    },
                });
            },
        }));
    });
})();
