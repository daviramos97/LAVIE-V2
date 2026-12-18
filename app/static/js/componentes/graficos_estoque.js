/**
 * Gráficos Chart.js da aba Estoque (Valor em Estoque) do Dashboard.
 */
(function () {
    'use strict';

    const priv = () => document.documentElement.getAttribute('data-privacidade') === '1';
    const _m = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' });
    const _mc = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL', maximumFractionDigits: 0 });
    const fmt = (v) => (priv() ? 'R$ ••••' : _m.format(v || 0));
    const fmtC = (v) => (priv() ? 'R$ ••••' : _mc.format(v || 0));

    function renderizar() {
        const tag = document.getElementById('dashboard-graficos-dados');
        if (!tag || typeof window.Chart === 'undefined') return;
        let dados;
        try { dados = JSON.parse(tag.textContent || '{}'); } catch (_) { return; }
        if (dados.aba !== 'estoque' || !dados.estoque) return;

        const dark = document.documentElement.getAttribute('data-theme') === 'dark';
        const css = getComputedStyle(document.documentElement);
        const vinho = (css.getPropertyValue('--lavie-vinho-titulo') || '').trim() || (dark ? '#f06570' : '#870812');
        const texto = (css.getPropertyValue('--lavie-texto') || '').trim() || (dark ? '#f0f0f0' : '#000000');
        const suave = (css.getPropertyValue('--lavie-texto-suave') || '').trim() || (dark ? '#aab4bc' : '#56636b');
        const grade = dark ? 'rgba(255,255,255,0.10)' : 'rgba(0,0,0,0.08)';

        const comp = dados.estoque.composicao || {};
        const c1 = document.getElementById('grafico-estoque-composicao');
        if (c1 && (comp.rotulos || []).length) {
            const old = window.Chart.getChart(c1);
            if (old) old.destroy();
            new window.Chart(c1, {
                type: 'doughnut',
                data: {
                    labels: comp.rotulos,
                    datasets: [{ data: comp.valores, backgroundColor: comp.cores, borderWidth: 2, borderColor: dark ? '#1e1e1e' : '#ffffff' }],
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    cutout: '62%',
                    plugins: {
                        legend: { display: false },
                        tooltip: {
                            callbacks: {
                                label: (ctx) => `${ctx.label}: ${fmt(ctx.parsed)} (${((comp.pcts || [])[ctx.dataIndex] || 0).toFixed(1).replace('.', ',')}%)`,
                            },
                        },
                    },
                },
            });
        }

        const top = dados.estoque.top || {};
        const c2 = document.getElementById('grafico-estoque-top');
        if (c2 && (top.rotulos || []).length) {
            const old = window.Chart.getChart(c2);
            if (old) old.destroy();
            new window.Chart(c2, {
                type: 'bar',
                data: {
                    labels: top.rotulos,
                    datasets: [{ data: top.valores, backgroundColor: vinho, borderRadius: 4 }],
                },
                options: {
                    indexAxis: 'y',
                    responsive: true,
                    maintainAspectRatio: false,
                    plugins: {
                        legend: { display: false },
                        tooltip: {
                            callbacks: {
                                label: (ctx) => `${fmt(ctx.parsed.x)} · ${(top.grupos || [])[ctx.dataIndex] || ''}`,
                            },
                        },
                    },
                    scales: {
                        x: { beginAtZero: true, grid: { color: grade }, ticks: { color: suave, callback: (v) => fmtC(v) } },
                        y: { grid: { display: false }, ticks: { color: texto, font: { size: 11 } } },
                    },
                },
            });
        }
    }

    document.addEventListener('DOMContentLoaded', () => requestAnimationFrame(renderizar));
    document.body.addEventListener('htmx:afterSettle', (ev) => {
        const alvo = ev.detail && ev.detail.target;
        if (alvo && (alvo.id === 'dashboard-conteudo' || alvo.querySelector('#dashboard-graficos-dados'))) {
            requestAnimationFrame(renderizar);
        }
    });
    window.addEventListener('lavie:tema-alterado', () => requestAnimationFrame(renderizar));
    window.addEventListener('lavie:privacidade-alterada', () => requestAnimationFrame(renderizar));
})();
