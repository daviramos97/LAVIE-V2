/**
 * Componentes Alpine da tela de Despesas (seleção em lote + estado de UI do formulário).
 * Nenhum cálculo monetário é feito no navegador — todo cálculo roda no servidor via HTMX.
 */
(function () {
    'use strict';

    document.addEventListener('alpine:init', () => {
        Alpine.data('selecaoDespesas', (hojeIso) => ({
            selecionados: [],
            temComissao: false,
            pagoEm: hojeIso || '',
            contaId: '',

            init() {
                document.body.addEventListener('limparSelecaoDespesas', () => this.limpar());
                document.body.addEventListener('htmx:afterSwap', (ev) => {
                    if (ev.detail && ev.detail.target && ev.detail.target.id === 'lista-despesas-container') {
                        this.limpar();
                    }
                });
            },

            sincronizar() {
                const marcados = Array.from(
                    document.querySelectorAll('#lista-despesas-container input.chk-despesa:checked')
                );
                this.selecionados = marcados.map((el) => el.value);
                this.temComissao = marcados.some((el) => el.dataset.tipo === 'COMISSAO');
                const mestre = document.getElementById('chk-selecionar-todas-despesas');
                const todos = document.querySelectorAll('#lista-despesas-container input.chk-despesa');
                if (mestre) {
                    mestre.checked = todos.length > 0 && marcados.length === todos.length;
                    mestre.indeterminate = marcados.length > 0 && marcados.length < todos.length;
                }
            },

            alternarTodos(marcar) {
                document.querySelectorAll('#lista-despesas-container input.chk-despesa').forEach((el) => {
                    el.checked = Boolean(marcar);
                });
                this.sincronizar();
            },

            limpar() {
                document.querySelectorAll('#lista-despesas-container input.chk-despesa').forEach((el) => {
                    el.checked = false;
                });
                const mestre = document.getElementById('chk-selecionar-todas-despesas');
                if (mestre) {
                    mestre.checked = false;
                    mestre.indeterminate = false;
                }
                this.selecionados = [];
                this.temComissao = false;
            },

            pagarLote() {
                if (!this.selecionados.length || !window.htmx) return;
                window.htmx.ajax('POST', '/despesas/lote/pagar', {
                    swap: 'none',
                    values: {
                        despesa_ids: this.selecionados,
                        pago_em: this.pagoEm,
                        conta_id: this.contaId,
                    },
                });
            },

            confirmarCancelarLote() {
                if (!this.selecionados.length || !window.LaVie) return;
                const qtd = this.selecionados.length;
                const ids = [...this.selecionados];
                window.LaVie.confirmar({
                    titulo: `Cancelar ${qtd} despesa(s)?`,
                    texto: this.temComissao
                        ? 'A seleção inclui despesa(s) de comissão. O sistema recusa cancelar comissões — desmarque-as ou reabra o fechamento de comissão.'
                        : `Os valores serão isentados das somas e os registros serão mantidos no histórico (despesas fixas não serão relançadas automaticamente).`,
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

            confirmarExcluirLote() {
                if (!this.selecionados.length || !window.LaVie) return;
                const qtd = this.selecionados.length;
                const ids = [...this.selecionados];
                window.LaVie.confirmar({
                    titulo: `Excluir ${qtd} despesa(s)?`,
                    texto: this.temComissao
                        ? 'A seleção inclui despesa(s) de comissão. O sistema recusa excluir comissões em lote — desmarque-as ou exclua individualmente.'
                        : `Esta ação exclui permanentemente ${qtd} despesa(s) e todas as suas parcelas.`,
                    textoBotao: 'Excluir selecionadas',
                    aoConfirmar: () => {
                        if (!window.htmx) return;
                        window.htmx.ajax('POST', '/despesas/lote/excluir', {
                            swap: 'none',
                            values: { despesa_ids: ids },
                        });
                    },
                });
            },
        }));

        Alpine.data('despesaForm', (cfg) => ({
            tipo: cfg.tipo || 'UNICA',
            forma: cfg.forma || 'PIX',
            ehEdicao: Boolean(cfg.ehEdicao),
            usarCustom: Boolean(cfg.usarCustom),

            init() {
                this._onVenc = () => {
                    if (this.tipo === 'PARCELADA') this.recalcularParcelas('gerar');
                };
                document.body.addEventListener('vencimentoSugerido', this._onVenc);
            },

            destroy() {
                if (this._onVenc) {
                    document.body.removeEventListener('vencimentoSugerido', this._onVenc);
                }
            },

            atualizarVencimentoCartao() {
                const form = this.$el.closest('form') || this.$el;
                const dataEl = form.querySelector('[name="data_compra"]');
                const cartaoEl = form.querySelector('[name="cartao_id"]');
                if (!dataEl || !cartaoEl || !window.htmx) return;
                if (this.forma !== 'CARTAO_CREDITO' && !cartaoEl.value) return;
                const params = new URLSearchParams({
                    data_compra: dataEl.value || '',
                    cartao_id: cartaoEl.value || '',
                });
                window.htmx.ajax('GET', '/despesas/sugerir-vencimento?' + params.toString(), {
                    target: '#bloco-primeiro-vencimento',
                    swap: 'innerHTML',
                });
            },

            recalcularParcelas(modo) {
                if (this.tipo !== 'PARCELADA' && !this.ehEdicao) return;
                const form = this.$el.closest('form') || this.$el;
                const alvo = form.querySelector('#editor-parcelas-despesa');
                if (!alvo || !window.htmx) return;
                this.usarCustom = true;
                const fd = new FormData(form);
                fd.set('modo_calculo', modo || 'gerar');
                window.htmx.ajax('POST', '/despesas/calcular-parcelas', {
                    target: '#editor-parcelas-despesa',
                    swap: 'innerHTML',
                    values: Object.fromEntries(
                        Array.from(new Set(fd.keys())).map((k) => {
                            const vals = fd.getAll(k);
                            return [k, vals.length > 1 ? vals : vals[0]];
                        })
                    ),
                });
            },
        }));
    });
})();
