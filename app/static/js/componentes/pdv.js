/**
 * Componente Alpine: pdvTela
 * Busca instantânea sem acentos, carrinho, pagamento flexível e atalhos (F2, F4, Esc, ↑↓ + Enter).
 * Regra (PROJETO §2.4): JS nunca calcula dinheiro final — tudo vem de POST /pdv/calcular.
 */
document.addEventListener('alpine:init', () => {
    const norm = (t) => String(t ?? '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().trim();
    const centInput = (c) => {
        const v = Math.max(0, parseInt(c, 10) || 0);
        return `${String(Math.floor(v / 100)).replace(/\B(?=(\d{3})+(?!\d))/g, '.')},${String(v % 100).padStart(2, '0')}`;
    };
    const centBRL = (c) => 'R$ ' + centInput(c);

    function lerTriggers(resp) {
        const raw = resp.headers.get('HX-Trigger');
        if (!raw) return {};
        try {
            const d = JSON.parse(raw);
            if (d.mostrarToast && window.LaVie) window.LaVie.mostrarToast(d.mostrarToast.mensagem, d.mostrarToast.tipo);
            return d;
        } catch (_) {
            return {};
        }
    }

    Alpine.data('pdvTela', (cfg = {}) => ({
        produtos: [], termoBusca: '', buscaAberta: false, indiceBusca: 0,
        itens: [], proximoChaveItem: 1,
        dataVenda: cfg.dataHoje || '', _ultimaDataVenda: cfg.dataHoje || '',
        proximoCodigo: cfg.proximoCodigo || 'PED-0001',
        clienteId: '', clienteNome: '', vendedorId: '', percentualComissao: '', observacoes: '',
        canal: 'PRESENCIAL', pedidoExterno: '', taxaPlataforma: '',
        descontoGeralTipo: 'VALOR', descontoGeralValor: '', frete: '',
        formaPagamento: 'PIX',
        formasRecebidoPadrao: cfg.formasRecebidoPadrao || ['PIX', 'DINHEIRO', 'CARTAO_DEBITO'],
        formasOpcoes: cfg.formasOpcoes || [],
        recebidoAgora: true, contaId: '', qtdParcelas: 1, primeiroVencimento: cfg.dataHoje || '',
        usarParcelasCustom: false, parcelasEditadasManualmente: false, parcelasCustom: [], ultimasSugeridas: [],
        calculando: false, finalizando: false, _timerCalculo: null, _reqCalculoId: 0, _abortCtrl: null,

        formatarCentavosBRL: centBRL,

        async init() {
            this.recebidoAgora = this.formasRecebidoPadrao.includes(this.formaPagamento);
            await this.carregarProdutos();
            this.$nextTick(() => this.$refs.buscaProduto?.focus());
            window.addEventListener('beforeunload', (ev) => {
                if (this.itens.length > 0) { ev.preventDefault(); ev.returnValue = ''; }
            });
        },

        async carregarProdutos() {
            try {
                const resp = await fetch('/pdv/produtos.json', { credentials: 'same-origin' });
                if (!resp.ok) return;
                const lista = await resp.json();
                this.produtos = lista.map((p) => ({ ...p, _busca: norm(`${p.codigo} ${p.nome} ${p.inspiracao || ''}`) }));
            } catch (_) {
                window.LaVie?.mostrarToast('Não foi possível carregar os produtos.', 'erro');
            }
        },

        get produtosFiltrados() {
            const termo = norm(this.termoBusca);
            if (!termo) return this.produtos.slice(0, 15);
            const partes = termo.split(/\s+/).filter(Boolean);
            return this.produtos.filter((p) => partes.every((pt) => p._busca.includes(pt))).slice(0, 15);
        },

        aoDigitarBusca() {
            this.buscaAberta = norm(this.termoBusca).length > 0;
            this.indiceBusca = 0;
        },
        aoFocarBusca() {
            if (norm(this.termoBusca).length > 0) {
                this.buscaAberta = true;
                this.indiceBusca = 0;
            }
        },
        abrirBuscaSeHouver() { if (this.produtos.length > 0) { this.buscaAberta = true; this.indiceBusca = 0; } },
        fecharBusca() { this.buscaAberta = false; },
        limparBusca() { this.termoBusca = ''; this.buscaAberta = false; this.indiceBusca = 0; },

        moverBusca(delta) {
            const lista = this.produtosFiltrados;
            if (!this.buscaAberta) { this.buscaAberta = true; this.indiceBusca = 0; return; }
            if (lista.length === 0) return;
            this.indiceBusca = (this.indiceBusca + delta + lista.length) % lista.length;
            this.$nextTick(() => this.$refs.listaBusca?.querySelectorAll('.pdv-busca-item')[this.indiceBusca]?.scrollIntoView({ block: 'nearest' }));
        },

        confirmarBusca() {
            if (!this.buscaAberta && !norm(this.termoBusca)) return;
            const lista = this.produtosFiltrados;
            if (lista.length === 0) return;
            const prod = lista[this.indiceBusca >= 0 && this.indiceBusca < lista.length ? this.indiceBusca : 0];
            if (prod) this.adicionarProduto(prod);
        },

        adicionarProduto(prod) {
            const existente = this.itens.find((i) => i.produto_id === prod.id);
            if (existente) {
                existente.quantidade = (parseInt(existente.quantidade, 10) || 0) + 1;
            } else {
                this.itens.push({
                    chave: this.proximoChaveItem++, produto_id: prod.id,
                    codigo: prod.codigo, nome: prod.nome,
                    estoque_atual: prod.estoque, estoque_minimo: prod.estoque_minimo,
                    fragrancia_base: prod.fragrancia_base || '', volume_ml: prod.volume_ml || 0,
                    saldo_ml: prod.saldo_ml ?? 0, minimo_ml: prod.minimo_ml ?? 0,
                    quantidade: 1, preco_unit: centInput(prod.preco_cent),
                    desconto_tipo: 'VALOR', desconto_valor: '', subtotal_fmt: '',
                });
            }
            this.limparErroFinalizar();
            this.limparBusca();
            this.$nextTick(() => {
                this.$refs.buscaProduto?.focus();
                this.agendarCalculo(0);
            });
        },

        estoqueAposVenda(item) {
            if (item.volume_ml > 0 && item.fragrancia_base) {
                const somaMl = this.itens
                    .filter((i) => i.fragrancia_base === item.fragrancia_base)
                    .reduce((acc, i) => acc + (parseInt(i.quantidade, 10) || 0) * (i.volume_ml || 0), 0);
                return Math.round((item.saldo_ml - somaMl) * 10) / 10;
            }
            const somaQtd = this.itens
                .filter((i) => i.produto_id === item.produto_id)
                .reduce((acc, i) => acc + (parseInt(i.quantidade, 10) || 0), 0);
            return item.estoque_atual - somaQtd;
        },

        _indicePorChave(chave) { return this.itens.findIndex((i) => i.chave === chave); },

        alterarQuantidade(chave, delta) {
            const idx = this._indicePorChave(chave);
            const item = idx >= 0 ? this.itens[idx] : null;
            if (!item) return;
            const nova = (parseInt(item.quantidade, 10) || 1) + delta;
            if (nova >= 1) { item.quantidade = nova; this.limparErroFinalizar(); this.agendarCalculo(0); }
        },

        alternarTipoDescontoItem(chave) {
            const idx = this._indicePorChave(chave);
            const item = idx >= 0 ? this.itens[idx] : null;
            if (!item) return;
            item.desconto_tipo = item.desconto_tipo === 'PERCENTUAL' ? 'VALOR' : 'PERCENTUAL';
            item.desconto_valor = '';
            this.limparErroFinalizar();
            this.agendarCalculo(0);
        },

        removerItem(chave) {
            const idx = this._indicePorChave(chave);
            if (idx < 0) return;
            this.itens.splice(idx, 1);
            if (this.itens.length === 0 && !this.parcelasEditadasManualmente) this.parcelasCustom = [];
            this.limparErroFinalizar();
            this.$nextTick(() => this.agendarCalculo(0));
        },
        limparCarrinho() {
            this.itens = []; this.parcelasCustom = [];
            this.usarParcelasCustom = false; this.parcelasEditadasManualmente = false;
            this.limparErroFinalizar(); this.agendarCalculo(0);
        },
        aoAlterarItem() { this.limparErroFinalizar(); this.agendarCalculo(160); },
        alternarTipoDescontoGeral() {
            this.descontoGeralTipo = this.descontoGeralTipo === 'PERCENTUAL' ? 'VALOR' : 'PERCENTUAL';
            this.descontoGeralValor = '';
            this.agendarCalculo(0);
        },

        aoAlterarDataVenda() {
            if (!this.primeiroVencimento || this.primeiroVencimento === this._ultimaDataVenda) {
                this.primeiroVencimento = this.dataVenda;
            }
            this._ultimaDataVenda = this.dataVenda;
            this.agendarCalculo(0);
        },

        aoSelecionarVendedor(ev) {
            const opt = ev.target.options[ev.target.selectedIndex];
            this.percentualComissao = (opt && opt.value) ? (opt.dataset.comissao || '0').replace('.', ',') : '';
        },
        aoSelecionarCliente(detalhe) { this.clienteId = detalhe.id || ''; this.clienteNome = detalhe.texto || ''; },
        aoDigitarCliente(ev) {
            if (ev.target?.id === 'pdv-cliente') { this.clienteId = ''; this.clienteNome = ev.target.value || ''; }
        },

        aoAlterarFormaPagamento() {
            this.recebidoAgora = this.formasRecebidoPadrao.includes(this.formaPagamento);
            if (!this.usarParcelasCustom) this.agendarCalculo(0);
        },

        aoAlterarQtdParcelas() {
            this.qtdParcelas = Math.max(1, Math.min(60, parseInt(this.qtdParcelas, 10) || 1));
            if (this.qtdParcelas > 1 || this.usarParcelasCustom) {
                this.recalcularParcelasIguais();
            } else {
                this.agendarCalculo(120);
            }
        },

        aoAlterarPrimeiroVencimento() {
            if (this.usarParcelasCustom) this.recalcularParcelasIguais();
            else this.agendarCalculo(0);
        },

        async alternarModoCustomizado() {
            this.usarParcelasCustom = !this.usarParcelasCustom;
            if (this.usarParcelasCustom) await this.recalcularParcelasIguais();
            else { this.parcelasCustom = []; this.parcelasEditadasManualmente = false; this.agendarCalculo(0); }
        },

        async recalcularParcelasIguais() {
            this.limparErroFinalizar();
            this.parcelasEditadasManualmente = false;
            this.usarParcelasCustom = false;
            await this.calcularNoServidor();
            this.usarParcelasCustom = true;
            this.parcelasCustom = this.ultimasSugeridas.map((p) => ({
                valor: p.valor_input, vencimento: p.vencimento, forma_pagamento: p.forma_pagamento || this.formaPagamento,
            }));
            if (this.parcelasCustom.length === 0) {
                this.parcelasCustom = [{ valor: '0,00', vencimento: this.primeiroVencimento || this.dataVenda, forma_pagamento: this.formaPagamento }];
            }
            await this.calcularNoServidor();
        },

        aoEditarParcelaCustom() { this.limparErroFinalizar(); this.parcelasEditadasManualmente = true; this.agendarCalculo(180); },

        adicionarParcelaCustom() {
            this.limparErroFinalizar();
            this.parcelasEditadasManualmente = true;
            const ultima = this.parcelasCustom[this.parcelasCustom.length - 1];
            this.parcelasCustom.push({
                valor: '0,00', vencimento: ultima ? ultima.vencimento : (this.primeiroVencimento || this.dataVenda),
                forma_pagamento: this.formaPagamento,
            });
            this.qtdParcelas = this.parcelasCustom.length;
            this.agendarCalculo(0);
        },

        removerParcelaCustom(idx) {
            if (this.parcelasCustom.length <= 1) return;
            this.limparErroFinalizar();
            this.parcelasEditadasManualmente = true;
            this.parcelasCustom.splice(idx, 1);
            this.qtdParcelas = this.parcelasCustom.length;
            this.agendarCalculo(0);
        },

        montarPayload() {
            return {
                data_venda: this.dataVenda, cliente_id: this.clienteId || null, cliente_nome: this.clienteNome,
                vendedor_id: this.vendedorId || null,
                percentual_comissao: this.percentualComissao !== '' ? this.percentualComissao : null,
                observacoes: this.observacoes,
                itens: this.itens.map((i) => ({
                    produto_id: i.produto_id, quantidade: parseInt(i.quantidade, 10) || 1,
                    preco_unit: i.preco_unit, desconto_tipo: i.desconto_tipo, desconto_valor: i.desconto_valor,
                })),
                desconto_geral_tipo: this.descontoGeralTipo, desconto_geral_valor: this.descontoGeralValor,
                frete: this.frete, forma_pagamento: this.formaPagamento,
                qtd_parcelas: this.usarParcelasCustom ? this.parcelasCustom.length : this.qtdParcelas,
                primeiro_vencimento: this.primeiroVencimento || this.dataVenda,
                recebido_agora: this.recebidoAgora,
                conta_id: this.recebidoAgora && this.contaId ? this.contaId : null,
                canal: this.canal || 'PRESENCIAL',
                pedido_externo: this.canal !== 'PRESENCIAL' ? this.pedidoExterno : '',
                taxa_plataforma: (this.canal === 'SITE' || this.canal === 'MARKETPLACE') ? this.taxaPlataforma : '',
                mostrar_status_parcelas: this.usarParcelasCustom,
                parcelas_customizadas: (this.usarParcelasCustom && this.parcelasEditadasManualmente) ? this.parcelasCustom : null,
            };
        },

        agendarCalculo(atraso = 180) {
            clearTimeout(this._timerCalculo);
            if (atraso <= 0) this.calcularNoServidor();
            else this._timerCalculo = setTimeout(() => this.calcularNoServidor(), atraso);
        },

        async calcularNoServidor() {
            if (this._abortCtrl) this._abortCtrl.abort();
            const ctrl = new AbortController();
            this._abortCtrl = ctrl;
            const reqId = ++this._reqCalculoId;
            this.calculando = true;
            try {
                const resp = await fetch('/pdv/calcular', {
                    method: 'POST', credentials: 'same-origin',
                    signal: ctrl.signal,
                    headers: { 'Content-Type': 'application/json', 'HX-Request': 'true' },
                    body: JSON.stringify(this.montarPayload()),
                });
                if (reqId !== this._reqCalculoId) return;
                const html = await resp.text();
                if (reqId !== this._reqCalculoId || !this.$refs.resumoTotais) return;
                this.$refs.resumoTotais.innerHTML = html;
                const nodo = this.$refs.resumoTotais.querySelector('[data-pdv-calculo]');
                if (!nodo) return;
                const dados = JSON.parse(nodo.getAttribute('data-pdv-calculo') || '{}');
                if (Array.isArray(dados.itens_subtotais)) {
                    this.itens.forEach((it, idx) => { it.subtotal_fmt = dados.itens_subtotais[idx] || '—'; });
                }
                if (Array.isArray(dados.parcelas_sugeridas)) {
                    this.ultimasSugeridas = dados.parcelas_sugeridas;
                    if (this.usarParcelasCustom && !this.parcelasEditadasManualmente) {
                        this.parcelasCustom = dados.parcelas_sugeridas.map((p) => ({
                            valor: p.valor_input, vencimento: p.vencimento,
                            forma_pagamento: p.forma_pagamento || this.formaPagamento,
                        }));
                    }
                }
            } catch (err) {
                if (err && err.name === 'AbortError') return;
                window.LaVie?.mostrarToast('Erro ao calcular totais no servidor.', 'erro');
            } finally {
                if (reqId === this._reqCalculoId) this.calculando = false;
            }
        },

        limparErroFinalizar() { if (this.$refs.erroFinalizar) this.$refs.erroFinalizar.innerHTML = ''; },

        async finalizarVenda() {
            if (this.finalizando) return;
            if (this.itens.length === 0) {
                window.LaVie?.mostrarToast('Adicione pelo menos um produto à venda.', 'aviso');
                this.$refs.buscaProduto?.focus();
                return;
            }
            this.finalizando = true;
            this.limparErroFinalizar();
            try {
                const resp = await fetch('/pdv/finalizar', {
                    method: 'POST', credentials: 'same-origin',
                    headers: { 'Content-Type': 'application/json', 'HX-Request': 'true' },
                    body: JSON.stringify(this.montarPayload()),
                });
                const html = await resp.text();
                const triggers = lerTriggers(resp);
                if (resp.status === 422) {
                    if (this.$refs.erroFinalizar) this.$refs.erroFinalizar.innerHTML = html;
                    return;
                }
                if (!resp.ok) {
                    window.LaVie?.mostrarToast('Não foi possível registrar a venda.', 'erro');
                    return;
                }
                if (triggers.vendaFinalizada?.proximo_codigo) this.proximoCodigo = triggers.vendaFinalizada.proximo_codigo;
                this.resetarEstadoSemFocar();
                await this.carregarProdutos();
                const alvo = document.getElementById('modal-conteudo');
                if (alvo) alvo.innerHTML = html;
                window.LaVie?.abrirModal();
            } catch (_) {
                window.LaVie?.mostrarToast('Erro de comunicação ao registrar venda.', 'erro');
            } finally {
                this.finalizando = false;
            }
        },

        resetarEstadoSemFocar() {
            this.itens = []; this.clienteId = ''; this.clienteNome = '';
            this.$refs.clienteBox?.querySelector('.lavie-autocomplete')?.dispatchEvent(new CustomEvent('autocomplete-limpar'));
            this.vendedorId = ''; this.percentualComissao = ''; this.observacoes = '';
            this.canal = 'PRESENCIAL'; this.pedidoExterno = ''; this.taxaPlataforma = '';
            this.descontoGeralTipo = 'VALOR'; this.descontoGeralValor = ''; this.frete = '';
            this.formaPagamento = 'PIX'; this.recebidoAgora = this.formasRecebidoPadrao.includes('PIX');
            this.contaId = ''; this.qtdParcelas = 1; this.primeiroVencimento = this.dataVenda;
            this.usarParcelasCustom = false; this.parcelasEditadasManualmente = false;
            this.parcelasCustom = []; this.ultimasSugeridas = [];
            this.limparErroFinalizar();
            this.agendarCalculo(0);
        },

        resetarParaNovaVenda() {
            this.resetarEstadoSemFocar();
            this.$nextTick(() => this.$refs.buscaProduto?.focus());
        },

        tratarAtalhoGlobal(ev) {
            if (ev.key === 'F4') {
                ev.preventDefault();
                this.$refs.buscaProduto?.focus();
                this.$refs.buscaProduto?.select();
            } else if (ev.key === 'F2') {
                ev.preventDefault();
                if (!document.getElementById('modal-principal')?.classList.contains('show')) this.finalizarVenda();
            } else if (ev.key === 'Escape' && (this.buscaAberta || this.termoBusca)) {
                this.limparBusca();
            }
        },
    }));
});
