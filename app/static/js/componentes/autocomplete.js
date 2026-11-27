/**
 * Componente Alpine: autocompleteCampo
 * Lista de sugestões carregada via HTMX e navegável por teclado (Setas, Enter, Esc).
 */
document.addEventListener('alpine:init', () => {
    Alpine.data('autocompleteCampo', (config = {}) => ({
        valorId: String(config.valorId ?? ''),
        valorTexto: String(config.valorTexto ?? ''),
        permitirCriar: Boolean(config.permitirCriar),
        aberto: false,
        indiceAtivo: -1,

        init() {
            this.$el.addEventListener('autocomplete-limpar', () => {
                this.valorId = '';
                this.valorTexto = '';
                this.fechar();
            });
            this.$nextTick(() => {
                if (this.$refs.lista) {
                    this.$refs.lista.addEventListener('htmx:afterSwap', () => this.aoAtualizarLista());
                }
            });
        },

        obterItens() {
            const lista = this.$refs.lista;
            if (!lista) return [];
            return Array.from(lista.querySelectorAll('[data-autocomplete-opcao]'));
        },

        aoAtualizarLista() {
            const itens = this.obterItens();
            this.aberto = itens.length > 0;
            this.indiceAtivo = itens.length > 0 ? 0 : -1;
            this.destacarAtivo();
        },

        destacarAtivo() {
            const itens = this.obterItens();
            itens.forEach((btn, idx) => {
                const ativo = idx === this.indiceAtivo;
                btn.classList.toggle('ativo', ativo);
                btn.setAttribute('aria-selected', String(ativo));
                if (ativo) btn.scrollIntoView({ block: 'nearest' });
            });
        },

        mover(delta) {
            const itens = this.obterItens();
            if (!this.aberto || itens.length === 0) return;
            this.indiceAtivo = (this.indiceAtivo + delta + itens.length) % itens.length;
            this.destacarAtivo();
        },

        confirmarAtivo() {
            const itens = this.obterItens();
            if (!this.aberto || itens.length === 0) return;
            const alvo = itens[this.indiceAtivo >= 0 ? this.indiceAtivo : 0];
            if (alvo) {
                this.selecionar(
                    alvo.dataset.id || '',
                    alvo.dataset.nome || '',
                    alvo.dataset.criar === '1',
                );
            }
        },

        aoDigitar() {
            this.valorId = '';
        },

        selecionar(id, texto, criarNovo = false) {
            this.valorId = criarNovo ? '' : String(id ?? '');
            this.valorTexto = String(texto ?? '');
            this.fechar();
            this.$dispatch('autocomplete-selecionado', {
                id: this.valorId,
                texto: this.valorTexto,
                criarNovo: Boolean(criarNovo),
            });
        },

        fechar() {
            this.aberto = false;
            this.indiceAtivo = -1;
        },
    }));
});
