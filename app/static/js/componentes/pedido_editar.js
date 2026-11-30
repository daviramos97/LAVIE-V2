/**
 * Componente Alpine: pedidoEditarModal
 * Edição completa de pedido reutilizando POST /pdv/calcular (zero cálculo financeiro em JS).
 * Também mantém o offcanvas de detalhe sincronizado via evento 'pedidoAtualizado'.
 */
(function () {
    'use strict';

    const norm = (t) => String(t ?? '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().trim();
    const centInput = (c) => {
        const v = Math.max(0, parseInt(c, 10) || 0);
        return `${String(Math.floor(v / 100)).replace(/\B(?=(\d{3})+(?!\d))/g, '.')},${String(v % 100).padStart(2, '0')}`;
    };

    function dispararTriggersResposta(resp) {
        const raw = resp.headers.get('HX-Trigger');
        if (!raw) return {};
        try {
            const dados = JSON.parse(raw);
            Object.entries(dados).forEach(([nome, detalhe]) => {
                document.body.dispatchEvent(new CustomEvent(nome, { detail: detalhe, bubbles: true }));
            });
            return dados;
        } catch (_) {
            return {};
        }
    }

    // Recarrega o offcanvas automaticamente se o pedido aberto foi atualizado em outro lugar
    document.body.addEventListener('pedidoAtualizado', (ev) => {
        const vendaId = ev.detail && ev.detail.venda_id;
        if (!vendaId || !window.htmx) return;
        const painel = document.querySelector('#offcanvas-conteudo [data-pedido-detalhe-id]');
        if (painel && String(painel.getAttribute('data-pedido-detalhe-id')) === String(vendaId)) {
            window.htmx.ajax('GET', `/pedidos/${vendaId}`, { target: '#offcanvas-conteudo', swap: 'innerHTML' });
        }
    });

    document.addEventListener('alpine:init', () => {
        Alpine.data('pedidoEditarModal', (cfg = {}) => ({
            vendaId: cfg.vendaId,
            bloqueadoComissao: Boolean(cfg.bloqueadoComissao),
            produtos: [],
            termoBusca: '',
            buscaAberta: false,
            itens: (cfg.itens || []).map((i) => ({ ...i })),
            proximoChave: (cfg.itens || []).length + 1,

            dataVenda: cfg.dataVenda || '',
            clienteId: cfg.clienteId || '',
            clienteNome: cfg.clienteNome || '',
            vendedorId: cfg.vendedorId || '',
            percentualComissao: cfg.percentualComissao || '',
            statusEntrega: cfg.statusEntrega || 'A_ENTREGAR',
            observacoes: cfg.observacoes || '',

            descontoGeralTipo: 'VALOR',
            descontoGeralValor: cfg.descontoGeralValor || '',
            frete: cfg.frete || '',
            formaPagamento: cfg.formaPagamento || 'PIX',
            valorJaPagoCent: parseInt(cfg.valorJaPagoCent, 10) || 0,
            restanteCent: 0,
            qtdNovasParcelas: Math.max(1, (cfg.parcelasPendentes || []).length || 1),
            primeiroVencimento: cfg.primeiroVencimento || cfg.dataVenda || '',
            parcelasPendentes: (cfg.parcelasPendentes || []).map((p) => ({ ...p })),
            parcelasEditadasManualmente: (cfg.parcelasPendentes || []).length > 1,
            ultimasSugeridas: [],
            formasOpcoes: cfg.formasOpcoes || [],

            calculando: false,
            salvando: false,
            _timer: null,
            _reqId: 0,
            _abortCtrl: null,

            async init() {
                await this.carregarProdutos(cfg.produtosExtras || []);
                await this.calcularNoServidor();
            },

            async carregarProdutos(extras) {
                try {
                    const resp = await fetch('/pdv/produtos.json', { credentials: 'same-origin' });
                    const lista = resp.ok ? await resp.json() : [];
                    const mapa = new Map();
                    lista.forEach((p) => mapa.set(p.id, p));
                    (extras || []).forEach((p) => { if (!mapa.has(p.id)) mapa.set(p.id, p); });
                    this.produtos = Array.from(mapa.values()).map((p) => ({
                        ...p,
                        _busca: norm(`${p.codigo} ${p.nome} ${p.inspiracao || ''}`),
                    }));
                } catch (_) {
                    this.produtos = [];
                }
            },

            get produtosFiltrados() {
                const t = norm(this.termoBusca);
                if (!t) return this.produtos.slice(0, 10);
                const partes = t.split(/\s+/).filter(Boolean);
                return this.produtos.filter((p) => partes.every((pt) => p._busca.includes(pt))).slice(0, 10);
            },

            adicionarProduto(prod) {
                if (this.bloqueadoComissao) return;
                const existente = this.itens.find((i) => i.produto_id === prod.id);
                if (existente) {
                    existente.quantidade = (parseInt(existente.quantidade, 10) || 0) + 1;
                } else {
                    this.itens.push({
                        chave: this.proximoChave++,
                        produto_id: prod.id,
                        codigo: prod.codigo,
                        nome: prod.nome,
                        estoque_atual: prod.estoque,
                        estoque_minimo: prod.estoque_minimo,
                        qtd_original: 0,
                        quantidade: 1,
                        preco_unit: centInput(prod.preco_cent),
                        desconto_tipo: 'VALOR',
                        desconto_valor: '',
                        subtotal_fmt: '',
                    });
                }
                this.termoBusca = '';
                this.buscaAberta = false;
                this.$nextTick(() => this.agendarCalculo(0));
            },

            _indicePorChave(chave) {
                return this.itens.findIndex((i) => i.chave === chave);
            },

            alterarQuantidade(chave, delta) {
                if (this.bloqueadoComissao) return;
                const idx = this._indicePorChave(chave);
                const it = idx >= 0 ? this.itens[idx] : null;
                if (!it) return;
                const nova = (parseInt(it.quantidade, 10) || 1) + delta;
                if (nova >= 1) {
                    it.quantidade = nova;
                    this.agendarCalculo(0);
                }
            },

            removerItem(chave) {
                if (this.bloqueadoComissao) return;
                const idx = this._indicePorChave(chave);
                if (idx < 0) return;
                this.itens.splice(idx, 1);
                this.$nextTick(() => this.agendarCalculo(0));
            },

            alternarTipoDescontoItem(chave) {
                if (this.bloqueadoComissao) return;
                const idx = this._indicePorChave(chave);
                const it = idx >= 0 ? this.itens[idx] : null;
                if (!it) return;
                it.desconto_tipo = it.desconto_tipo === 'PERCENTUAL' ? 'VALOR' : 'PERCENTUAL';
                it.desconto_valor = '';
                this.agendarCalculo(0);
            },

            alternarTipoDescontoGeral() {
                if (this.bloqueadoComissao) return;
                this.descontoGeralTipo = this.descontoGeralTipo === 'PERCENTUAL' ? 'VALOR' : 'PERCENTUAL';
                this.descontoGeralValor = '';
                this.agendarCalculo(0);
            },

            aoSelecionarVendedor(ev) {
                const opt = ev.target.options[ev.target.selectedIndex];
                this.percentualComissao = (opt && opt.value) ? (opt.dataset.comissao || '0').replace('.', ',') : '';
            },

            aoSelecionarCliente(detalhe) {
                this.clienteId = detalhe.id || '';
                this.clienteNome = detalhe.texto || '';
            },

            aoDigitarCliente(ev) {
                if (ev.target && ev.target.id === 'editar-pedido-cliente') {
                    this.clienteId = '';
                    this.clienteNome = ev.target.value || '';
                }
            },

            aoEditarParcela() {
                this.parcelasEditadasManualmente = true;
                this.agendarCalculo(180);
            },

            adicionarParcelaPendente() {
                this.parcelasEditadasManualmente = true;
                const ultima = this.parcelasPendentes[this.parcelasPendentes.length - 1];
                this.parcelasPendentes.push({
                    valor: '0,00',
                    vencimento: ultima ? ultima.vencimento : (this.primeiroVencimento || this.dataVenda),
                    forma_pagamento: this.formaPagamento,
                });
                this.qtdNovasParcelas = this.parcelasPendentes.length;
                this.agendarCalculo(0);
            },

            removerParcelaPendente(idx) {
                if (this.parcelasPendentes.length <= 1) return;
                this.parcelasEditadasManualmente = true;
                this.parcelasPendentes.splice(idx, 1);
                this.qtdNovasParcelas = this.parcelasPendentes.length;
                this.agendarCalculo(0);
            },

            async redistribuirParcelasPendentes() {
                this.parcelasEditadasManualmente = false;
                this.qtdNovasParcelas = Math.max(1, Math.min(60, parseInt(this.qtdNovasParcelas, 10) || 1));
                await this.calcularNoServidor(true);
            },

            montarPayload(paraRedistribuir = false, incluirParcelasManuais = false) {
                if (this.bloqueadoComissao) {
                    return {
                        observacoes: this.observacoes,
                        status_entrega: this.statusEntrega,
                    };
                }
                const precisaPendentes = this.restanteCent > 0 || this.valorJaPagoCent === 0;
                const enviarCustom = (
                    !paraRedistribuir
                    && precisaPendentes
                    && this.parcelasPendentes.length > 0
                    && (incluirParcelasManuais || this.parcelasEditadasManualmente)
                );
                return {
                    data_venda: this.dataVenda,
                    cliente_id: this.clienteId || null,
                    cliente_nome: this.clienteNome,
                    vendedor_id: this.vendedorId || null,
                    percentual_comissao: this.percentualComissao !== '' ? this.percentualComissao : null,
                    status_entrega: this.statusEntrega,
                    observacoes: this.observacoes,
                    itens: this.itens.map((i) => ({
                        produto_id: i.produto_id,
                        quantidade: parseInt(i.quantidade, 10) || 1,
                        preco_unit: i.preco_unit,
                        desconto_tipo: i.desconto_tipo,
                        desconto_valor: i.desconto_valor,
                    })),
                    desconto_geral_tipo: this.descontoGeralTipo,
                    desconto_geral_valor: this.descontoGeralValor,
                    frete: this.frete,
                    forma_pagamento: this.formaPagamento,
                    qtd_parcelas: this.qtdNovasParcelas,
                    primeiro_vencimento: this.primeiroVencimento || this.dataVenda,
                    valor_ja_pago_cent: this.valorJaPagoCent,
                    mostrar_status_parcelas: true,
                    parcelas_customizadas: enviarCustom ? this.parcelasPendentes : null,
                };
            },

            agendarCalculo(atraso = 180) {
                clearTimeout(this._timer);
                if (atraso <= 0) this.calcularNoServidor(false);
                else this._timer = setTimeout(() => this.calcularNoServidor(false), atraso);
            },

            async calcularNoServidor(aplicarSugeridas = false) {
                if (this.bloqueadoComissao) return;
                if (this._abortCtrl) this._abortCtrl.abort();
                const ctrl = new AbortController();
                this._abortCtrl = ctrl;
                const reqId = ++this._reqId;
                this.calculando = true;
                try {
                    const resp = await fetch('/pdv/calcular', {
                        method: 'POST',
                        credentials: 'same-origin',
                        signal: ctrl.signal,
                        headers: { 'Content-Type': 'application/json', 'HX-Request': 'true' },
                        body: JSON.stringify(this.montarPayload(aplicarSugeridas, false)),
                    });
                    if (reqId !== this._reqId) return;
                    const html = await resp.text();
                    if (reqId !== this._reqId || !this.$refs.resumoCalculo) return;
                    this.$refs.resumoCalculo.innerHTML = html;
                    const nodo = this.$refs.resumoCalculo.querySelector('[data-pdv-calculo]');
                    if (!nodo) return;
                    const dados = JSON.parse(nodo.getAttribute('data-pdv-calculo') || '{}');
                    if (Array.isArray(dados.itens_subtotais)) {
                        this.itens.forEach((it, idx) => { it.subtotal_fmt = dados.itens_subtotais[idx] || '—'; });
                    }
                    if (typeof dados.restante_cent === 'number') this.restanteCent = dados.restante_cent;
                    if (this.itens.length === 0) {
                        this.restanteCent = 0;
                        this.parcelasPendentes = [];
                        return;
                    }
                    if (Array.isArray(dados.parcelas_sugeridas)) {
                        this.ultimasSugeridas = dados.parcelas_sugeridas;
                        if (this.valorJaPagoCent > 0 && this.restanteCent === 0) {
                            const tinhaPendentes = this.parcelasPendentes.length > 0;
                            this.parcelasPendentes = [];
                            if (tinhaPendentes && this.parcelasEditadasManualmente) {
                                this.parcelasEditadasManualmente = false;
                                await this.calcularNoServidor(false);
                            }
                        } else if (
                            aplicarSugeridas
                            || !this.parcelasEditadasManualmente
                            || (this.parcelasPendentes.length === 0 && dados.parcelas_sugeridas.length > 0)
                        ) {
                            this.parcelasPendentes = dados.parcelas_sugeridas.map((p) => ({
                                valor: p.valor_input,
                                vencimento: p.vencimento,
                                forma_pagamento: p.forma_pagamento || this.formaPagamento,
                            }));
                        }
                    }
                } catch (err) {
                    if (err && err.name === 'AbortError') return;
                    window.LaVie?.mostrarToast('Erro ao recalcular pedido.', 'erro');
                } finally {
                    if (reqId === this._reqId) this.calculando = false;
                }
            },

            async salvar() {
                if (this.salvando) return;
                this.salvando = true;
                if (this.$refs.erroEdicao) this.$refs.erroEdicao.innerHTML = '';
                try {
                    const resp = await fetch(`/pedidos/${this.vendaId}/editar`, {
                        method: 'POST',
                        credentials: 'same-origin',
                        headers: { 'Content-Type': 'application/json', 'HX-Request': 'true' },
                        body: JSON.stringify(this.montarPayload(false, true)),
                    });
                    const html = await resp.text();
                    dispararTriggersResposta(resp);
                    if (resp.status === 422) {
                        if (this.$refs.erroEdicao) this.$refs.erroEdicao.innerHTML = html;
                        return;
                    }
                    if (!resp.ok) {
                        window.LaVie?.mostrarToast('Não foi possível salvar as alterações.', 'erro');
                    }
                } catch (_) {
                    window.LaVie?.mostrarToast('Erro de comunicação ao salvar pedido.', 'erro');
                } finally {
                    this.salvando = false;
                }
            },
        }));
    });
})();
