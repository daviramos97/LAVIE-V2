/**
 * Componente Alpine de seleção em lote para Contas a Pagar e Contas a Receber.
 * Nenhum cálculo monetário é feito no navegador.
 */
(function () {
    'use strict';

    document.addEventListener('alpine:init', () => {
        Alpine.data('selecaoParcelas', (hojeIso) => ({
            selecionados: [],
            despesaIds: [],
            temComissao: false,
            temParcelada: false,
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
                this.despesaIds = Array.from(
                    new Set(marcados.map((el) => el.dataset.despesaId).filter(Boolean))
                );
                this.temComissao = marcados.some((el) => el.dataset.despesaTipo === 'COMISSAO');
                this.temParcelada = marcados.some((el) => Number(el.dataset.totalParcelas || 1) > 1);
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
                this.despesaIds = [];
                this.temComissao = false;
                this.temParcelada = false;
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

            confirmarCancelarDespesasLote() {
                if (!this.despesaIds.length || !window.LaVie) return;
                const ids = [...this.despesaIds];
                const qtd = ids.length;
                let texto = `Os valores de ${qtd} despesa(s) serão isentados das somas e os registros mantidos no histórico (despesas fixas não serão relançadas automaticamente).`;
                if (this.temComissao) {
                    texto = 'A seleção inclui despesa(s) de comissão. O sistema recusa cancelar comissões — desmarque-as ou reabra o fechamento de comissão.';
                } else if (this.temParcelada) {
                    texto += ' Atenção: uma ou mais parcelas pertencem a despesas parceladas — todas as parcelas dessas despesas serão canceladas.';
                }
                window.LaVie.confirmar({
                    titulo: `Cancelar ${qtd} despesa(s)?`,
                    texto,
                    textoBotao: 'Cancelar selecionadas',
                    aoConfirmar: () => {
                        if (!window.htmx) return;
                        window.htmx.ajax('POST', '/despesas/lote/cancelar', {
                            swap: 'none',
                            values: { despesa_ids: ids },
                        });
                    },
                });
            },
        }));
    });
})();
