/**
 * Efeito de rastro de pincel do mouse na tela de login.
 * Reimplementação própria inspirada no visual da v1 (PROJETO §9).
 */
(function () {
    'use strict';

    const canvas = document.getElementById('rastro-canvas');
    if (!canvas) return;
    if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
        return;
    }

    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const VIDA_MAXIMA = 120;
    let pontos = [];
    let animando = false;

    function redimensionar() {
        const escala = Math.min(window.devicePixelRatio || 1, 2);
        canvas.width = Math.floor(window.innerWidth * escala);
        canvas.height = Math.floor(window.innerHeight * escala);
        ctx.setTransform(escala, 0, 0, escala, 0, 0);
    }

    function corBase() {
        const escuro = document.documentElement.getAttribute('data-theme') === 'dark';
        return escuro ? '226, 76, 88' : '135, 8, 18';
    }

    function desenhar() {
        ctx.clearRect(0, 0, window.innerWidth, window.innerHeight);

        for (let i = 0; i < pontos.length; i += 1) {
            pontos[i].idade += 1;
        }
        pontos = pontos.filter((p) => p.idade < VIDA_MAXIMA);

        if (pontos.length > 1) {
            const rgb = corBase();
            ctx.lineCap = 'round';
            ctx.lineJoin = 'round';

            for (let i = 1; i < pontos.length; i += 1) {
                const anterior = pontos[i - 1];
                const atual = pontos[i];
                const fator = 1 - atual.idade / VIDA_MAXIMA;
                if (fator <= 0) continue;

                const meioX = (anterior.x + atual.x) / 2;
                const meioY = (anterior.y + atual.y) / 2;

                ctx.beginPath();
                ctx.moveTo(anterior.x, anterior.y);
                ctx.quadraticCurveTo(anterior.x, anterior.y, meioX, meioY);
                ctx.lineTo(atual.x, atual.y);

                ctx.lineWidth = Math.max(1.5, 6.5 * fator);
                ctx.strokeStyle = `rgba(${rgb}, ${(0.58 * fator).toFixed(3)})`;
                ctx.shadowBlur = 10 * fator;
                ctx.shadowColor = `rgba(${rgb}, ${(0.45 * fator).toFixed(3)})`;
                ctx.stroke();
            }
        }

        if (pontos.length > 0) {
            requestAnimationFrame(desenhar);
        } else {
            animando = false;
        }
    }

    function registrarPonto(x, y) {
        const ultimo = pontos[pontos.length - 1];
        if (ultimo) {
            const dx = x - ultimo.x;
            const dy = y - ultimo.y;
            if (dx * dx + dy * dy < 9) return;
        }
        pontos.push({ x, y, idade: 0 });
        if (!animando) {
            animando = true;
            requestAnimationFrame(desenhar);
        }
    }

    window.addEventListener('resize', redimensionar);
    document.addEventListener('mousemove', (ev) => registrarPonto(ev.clientX, ev.clientY), { passive: true });
    redimensionar();
})();
