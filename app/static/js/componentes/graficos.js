/**
 * ERP La Vie en Parfum v2 — Gráficos Chart.js do Dashboard Executivo (Parte 9)
 * Lê dados de <script id="dashboard-graficos-dados" type="application/json">,
 * inicializa/destrói instâncias no htmx:afterSwap e re-renderiza ao alternar o tema.
 */
(function () {
    'use strict';

    const instancias = new Map();
    let rafRenderId = null;
    const modoPrivado = () => document.documentElement.getAttribute('data-privacidade') === '1';
    const _fmtM = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' });
    const _fmtMC = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL', maximumFractionDigits: 0 });
    const fmtMoeda = { format: (v) => (modoPrivado() ? 'R$ ••••' : _fmtM.format(v)) };
    const fmtMoedaCurta = { format: (v) => (modoPrivado() ? 'R$ ••••' : _fmtMC.format(v)) };

    function lerCoresTema() {
        const dark = document.documentElement.getAttribute('data-theme') === 'dark';
        const css = getComputedStyle(document.documentElement);
        const vinho = (css.getPropertyValue('--lavie-vinho-titulo') || '').trim() || (dark ? '#f06570' : '#870812');
        const cinza = (css.getPropertyValue('--lavie-cinza') || '').trim() || '#647781';
        const texto = (css.getPropertyValue('--lavie-texto') || '').trim() || (dark ? '#f0f0f0' : '#000000');
        const textoSuave = (css.getPropertyValue('--lavie-texto-suave') || '').trim() || (dark ? '#aab4bc' : '#56636b');
        const grade = dark ? 'rgba(255, 255, 255, 0.10)' : 'rgba(0, 0, 0, 0.08)';
        const verde = dark ? '#3dd598' : '#198754';
        const azul = dark ? '#6ea8fe' : '#0d6efd';
        const amarelo = '#ffc107';
        const laranja = '#fd7e14';
        const ciano = '#0dcaf0';
        const neutro = dark ? '#495057' : '#212529';
        return { dark, vinho, cinza, texto, textoSuave, grade, verde, azul, amarelo, laranja, ciano, neutro };
    }

    function limparCanvas(canvas) {
        if (!canvas) return;
        const existente = window.Chart && window.Chart.getChart(canvas);
        if (existente) { try { existente.destroy(); } catch (_) {} }
        canvas.removeAttribute('style');
        canvas.removeAttribute('width');
        canvas.removeAttribute('height');
    }

    function destruirGraficos() {
        if (rafRenderId !== null) { cancelAnimationFrame(rafRenderId); rafRenderId = null; }
        instancias.forEach((chart) => { try { chart.destroy(); } catch (_) {} });
        instancias.clear();
        document.querySelectorAll('#dashboard-conteudo canvas').forEach(limparCanvas);
    }

    function registrarGrafico(canvasId, config) {
        const canvas = document.getElementById(canvasId);
        if (!canvas || typeof window.Chart === 'undefined') return;
        limparCanvas(canvas);
        instancias.set(canvasId, new window.Chart(canvas, config));
    }

    function opcoesEscalaYMoeda(c) {
        return {
            beginAtZero: true,
            grid: { color: c.grade },
            ticks: { color: c.textoSuave, callback: (v) => fmtMoedaCurta.format(v) },
        };
    }

    function opcoesEscalaX(c) {
        return { grid: { display: false }, ticks: { color: c.textoSuave, maxRotation: 45, autoSkip: true } };
    }

    function renderizarAbaVendas(dados, c) {
        registrarGrafico('grafico-vendas-evolucao', {
            type: 'line',
            data: {
                labels: dados.rotulos || [],
                datasets: [{
                    label: dados.regime === 'caixa' ? 'Entradas (R$)' : 'Faturamento (R$)',
                    data: dados.vendas || [],
                    borderColor: c.verde,
                    backgroundColor: c.dark ? 'rgba(61, 213, 152, 0.16)' : 'rgba(25, 135, 84, 0.14)',
                    borderWidth: 2.5,
                    pointRadius: (dados.rotulos || []).length > 35 ? 1.5 : 3,
                    pointHoverRadius: 5,
                    tension: 0.3,
                    fill: true,
                }],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: {
                    legend: { display: false },
                    tooltip: { callbacks: { label: (ctx) => fmtMoeda.format(ctx.parsed.y) } },
                },
                scales: { x: opcoesEscalaX(c), y: opcoesEscalaYMoeda(c) },
            },
        });

        const gen = dados.generos || {};
        if ((gen.rotulos || []).length > 0) {
            const mapaCores = {
                FEMININO: c.vinho,
                MASCULINO: c.neutro,
                UNISSEX: c.cinza,
                NAO_INFORMADO: c.laranja,
            };
            const cores = (gen.codigos || []).map((cod) => mapaCores[cod] || c.cinza);
            registrarGrafico('grafico-vendas-genero', {
                type: 'doughnut',
                data: {
                    labels: gen.rotulos,
                    datasets: [{ data: gen.quantidades, backgroundColor: cores, borderWidth: 1, borderColor: c.dark ? '#1e1e1e' : '#ffffff' }],
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    cutout: '62%',
                    plugins: {
                        legend: { position: 'bottom', labels: { color: c.texto, boxWidth: 12, padding: 12 } },
                        tooltip: { callbacks: { label: (ctx) => `${ctx.label}: ${ctx.parsed} un.` } },
                    },
                },
            });
        }

        const topP = dados.top_produtos_qtd || {};
        if ((topP.rotulos || []).length > 0) {
            registrarGrafico('grafico-vendas-top-produtos', {
                type: 'bar',
                data: {
                    labels: topP.rotulos,
                    datasets: [{
                        label: 'Unidades',
                        data: topP.quantidades,
                        backgroundColor: c.vinho,
                        borderRadius: 4,
                    }],
                },
                options: {
                    indexAxis: 'y',
                    responsive: true,
                    maintainAspectRatio: false,
                    plugins: { legend: { display: false } },
                    scales: {
                        x: { beginAtZero: true, grid: { color: c.grade }, ticks: { color: c.textoSuave, precision: 0 } },
                        y: { grid: { display: false }, ticks: { color: c.texto, font: { size: 11 } } },
                    },
                },
            });
        }
    }

    function renderizarAbaDespesas(dados, c) {
        registrarGrafico('grafico-despesas-evolucao', {
            type: 'line',
            data: {
                labels: dados.rotulos || [],
                datasets: [{
                    label: dados.regime === 'caixa' ? 'Saídas (R$)' : 'Despesas (R$)',
                    data: dados.despesas || [],
                    borderColor: c.vinho,
                    backgroundColor: c.dark ? 'rgba(240, 101, 112, 0.18)' : 'rgba(135, 8, 18, 0.13)',
                    borderWidth: 2.5,
                    pointRadius: (dados.rotulos || []).length > 35 ? 1.5 : 3,
                    pointHoverRadius: 5,
                    tension: 0.3,
                    fill: true,
                }],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: {
                    legend: { display: false },
                    tooltip: { callbacks: { label: (ctx) => fmtMoeda.format(ctx.parsed.y) } },
                },
                scales: { x: opcoesEscalaX(c), y: opcoesEscalaYMoeda(c) },
            },
        });

        const cats = dados.categorias || {};
        if ((cats.rotulos || []).length > 0) {
            const paleta = [c.vinho, c.cinza, c.laranja, c.azul, c.verde, c.amarelo, c.ciano];
            registrarGrafico('grafico-despesas-categorias', {
                type: 'doughnut',
                data: {
                    labels: cats.rotulos,
                    datasets: [{
                        data: cats.valores,
                        backgroundColor: cats.rotulos.map((_, i) => paleta[i % paleta.length]),
                        borderWidth: 1,
                        borderColor: c.dark ? '#1e1e1e' : '#ffffff',
                    }],
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    cutout: '60%',
                    plugins: {
                        legend: { position: 'bottom', labels: { color: c.texto, boxWidth: 12, padding: 10 } },
                        tooltip: { callbacks: { label: (ctx) => `${ctx.label}: ${fmtMoeda.format(ctx.parsed)}` } },
                    },
                },
            });
        }

        const forns = dados.fornecedores || {};
        if ((forns.rotulos || []).length > 0) {
            registrarGrafico('grafico-despesas-fornecedores', {
                type: 'bar',
                data: {
                    labels: forns.rotulos,
                    datasets: [{
                        label: 'Gasto (R$)',
                        data: forns.valores,
                        backgroundColor: c.cinza,
                        borderRadius: 4,
                    }],
                },
                options: {
                    indexAxis: 'y',
                    responsive: true,
                    maintainAspectRatio: false,
                    plugins: {
                        legend: { display: false },
                        tooltip: { callbacks: { label: (ctx) => fmtMoeda.format(ctx.parsed.x) } },
                    },
                    scales: {
                        x: { beginAtZero: true, grid: { color: c.grade }, ticks: { color: c.textoSuave, callback: (v) => fmtMoedaCurta.format(v) } },
                        y: { grid: { display: false }, ticks: { color: c.texto, font: { size: 11 } } },
                    },
                },
            });
        }
    }

    function renderizarAbaResultado(dados, c) {
        registrarGrafico('grafico-resultado-evolucao', {
            type: 'bar',
            data: {
                labels: dados.rotulos || [],
                datasets: [
                    {
                        label: dados.regime === 'caixa' ? 'Entradas' : 'Receitas',
                        data: dados.vendas || [],
                        backgroundColor: c.dark ? 'rgba(61, 213, 152, 0.72)' : 'rgba(25, 135, 84, 0.78)',
                        borderRadius: 3,
                        order: 2,
                    },
                    {
                        label: dados.regime === 'caixa' ? 'Saídas' : 'Despesas',
                        data: dados.despesas || [],
                        backgroundColor: c.dark ? 'rgba(240, 101, 112, 0.75)' : 'rgba(135, 8, 18, 0.78)',
                        borderRadius: 3,
                        order: 2,
                    },
                    {
                        type: 'line',
                        label: 'Resultado',
                        data: dados.lucro || [],
                        borderColor: c.azul,
                        backgroundColor: c.azul,
                        borderWidth: 2.5,
                        pointRadius: (dados.rotulos || []).length > 35 ? 1.5 : 3,
                        tension: 0.25,
                        fill: false,
                        order: 1,
                    },
                ],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: {
                    legend: { position: 'top', labels: { color: c.texto, boxWidth: 12 } },
                    tooltip: { callbacks: { label: (ctx) => `${ctx.dataset.label}: ${fmtMoeda.format(ctx.parsed.y)}` } },
                },
                scales: {
                    x: opcoesEscalaX(c),
                    y: {
                        grid: { color: c.grade },
                        ticks: { color: c.textoSuave, callback: (v) => fmtMoedaCurta.format(v) },
                    },
                },
            },
        });

        const par = dados.pareto || {};
        if ((par.rotulos || []).length > 0) {
            registrarGrafico('grafico-resultado-pareto', {
                type: 'bar',
                data: {
                    labels: par.rotulos,
                    datasets: [
                        {
                            type: 'line',
                            label: 'Acumulado %',
                            data: par.acumulado,
                            borderColor: c.vinho,
                            backgroundColor: c.vinho,
                            yAxisID: 'yPct',
                            tension: 0.25,
                            pointRadius: 3,
                            order: 1,
                        },
                        {
                            type: 'bar',
                            label: 'Receita (R$)',
                            data: par.valores,
                            backgroundColor: c.cinza,
                            borderRadius: 3,
                            yAxisID: 'yVal',
                            order: 2,
                        },
                    ],
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    plugins: {
                        legend: { position: 'top', labels: { color: c.texto, boxWidth: 12 } },
                        tooltip: {
                            callbacks: {
                                label: (ctx) => (
                                    ctx.dataset.yAxisID === 'yPct'
                                        ? `${ctx.dataset.label}: ${ctx.parsed.y.toFixed(1).replace('.', ',')}%`
                                        : `${ctx.dataset.label}: ${fmtMoeda.format(ctx.parsed.y)}`
                                ),
                            },
                        },
                    },
                    scales: {
                        x: { grid: { display: false }, ticks: { color: c.textoSuave, display: false } },
                        yVal: { position: 'left', beginAtZero: true, grid: { color: c.grade }, ticks: { color: c.textoSuave, callback: (v) => fmtMoedaCurta.format(v) } },
                        yPct: { position: 'right', min: 0, max: 100, grid: { drawOnChartArea: false }, ticks: { color: c.textoSuave, callback: (v) => `${v}%` } },
                    },
                },
            });
        }
    }

    function limparTooltips() {
        if (typeof window.bootstrap === 'undefined' || !window.bootstrap.Tooltip) return;
        document.querySelectorAll('#dashboard-conteudo [data-bs-toggle="tooltip"]').forEach((el) => {
            const inst = window.bootstrap.Tooltip.getInstance(el);
            if (inst) inst.dispose();
        });
    }

    function inicializarTooltips() {
        if (typeof window.bootstrap === 'undefined' || !window.bootstrap.Tooltip) return;
        document.querySelectorAll('#dashboard-conteudo [data-bs-toggle="tooltip"]').forEach((el) => {
            window.bootstrap.Tooltip.getOrCreateInstance(el);
        });
    }

    function inicializarGraficosDashboard() {
        destruirGraficos();
        inicializarTooltips();
        const tag = document.getElementById('dashboard-graficos-dados');
        if (!tag) return;
        let dados;
        try { dados = JSON.parse(tag.textContent || '{}'); }
        catch (err) { console.error('Erro ao ler dados dos gráficos do dashboard:', err); return; }
        const cores = lerCoresTema();
        if (dados.aba === 'despesas') renderizarAbaDespesas(dados, cores);
        else if (dados.aba === 'resultado') renderizarAbaResultado(dados, cores);
        else renderizarAbaVendas(dados, cores);
    }

    function agendarRenderizacao() {
        if (rafRenderId !== null) cancelAnimationFrame(rafRenderId);
        rafRenderId = requestAnimationFrame(() => {
            rafRenderId = null;
            inicializarGraficosDashboard();
        });
    }

    document.addEventListener('DOMContentLoaded', agendarRenderizacao);
    document.body.addEventListener('htmx:beforeHistorySave', () => { limparTooltips(); destruirGraficos(); });
    document.body.addEventListener('htmx:beforeSwap', (ev) => {
        const alvo = ev.detail && ev.detail.target;
        if (alvo && alvo.id === 'dashboard-conteudo') { limparTooltips(); destruirGraficos(); }
    });
    document.body.addEventListener('htmx:afterSettle', (ev) => {
        const alvo = ev.detail && ev.detail.target;
        if (alvo && (alvo.id === 'dashboard-conteudo' || alvo.querySelector('#dashboard-graficos-dados'))) {
            agendarRenderizacao();
        }
    });
    document.body.addEventListener('htmx:historyRestore', () => {
        if (document.getElementById('dashboard-graficos-dados')) agendarRenderizacao();
    });
    window.addEventListener('lavie:tema-alterado', agendarRenderizacao);
    window.addEventListener('lavie:privacidade-alterada', agendarRenderizacao);
})();
