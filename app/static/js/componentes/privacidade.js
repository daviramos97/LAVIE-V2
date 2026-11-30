/**
 * ERP La Vie en Parfum v2 — Modo Privacidade (Ocultar/Exibir valores financeiros)
 * Persiste no localStorage ('lavie_privacidade'), mascara valores R$ em todo o sistema
 * sem mutar estrutura DOM e notifica os gráficos via evento 'lavie:privacidade-alterada'.
 */
(function () {
    'use strict';

    const CHAVE_PRIV = 'lavie_privacidade';
    const MASCARA = 'R$ ••••';
    const RE_BRL = /(?:[+\-−]\s*)?R\$\s*[\d.,]+/g;
    const TAGS_IGNORADAS = new Set(['SCRIPT', 'STYLE', 'TEXTAREA', 'INPUT', 'OPTION', 'NOSCRIPT', 'CODE', 'PRE']);
    const ALVOS_IDS = ['conteudo-principal', 'modal-conteudo', 'offcanvas-conteudo'];

    const originais = new WeakMap();
    const nosMascarados = new Set();
    let observador = null;
    let aplicandoInternamente = false;

    function estaAtivo() {
        return document.documentElement.getAttribute('data-privacidade') === '1';
    }

    function atualizarBotao(ativo) {
        const btn = document.getElementById('btn-alternar-privacidade');
        if (!btn) return;
        const icone = btn.querySelector('i');
        const rotulo = btn.querySelector('[data-privacidade-rotulo]');
        btn.setAttribute('aria-pressed', String(ativo));
        btn.classList.toggle('btn-outline-secondary', !ativo);
        btn.classList.toggle('btn-warning', ativo);
        btn.classList.toggle('text-dark', ativo);
        if (ativo) {
            if (icone) icone.className = 'bi bi-eye-slash-fill';
            if (rotulo) rotulo.textContent = 'Oculto';
            btn.title = 'Mostrar valores financeiros';
            btn.setAttribute('aria-label', 'Mostrar valores financeiros');
        } else {
            if (icone) icone.className = 'bi bi-eye';
            if (rotulo) rotulo.textContent = 'Valores';
            btn.title = 'Ocultar valores financeiros (Modo Privacidade)';
            btn.setAttribute('aria-label', 'Ocultar valores financeiros');
        }
    }

    function mascararRaiz(raiz) {
        if (!raiz) return;
        aplicandoInternamente = true;
        try {
            const walker = document.createTreeWalker(raiz, NodeFilter.SHOW_TEXT);
            let no;
            while ((no = walker.nextNode())) {
                const pai = no.parentElement;
                if (!pai || TAGS_IGNORADAS.has(pai.tagName) || pai.closest('[data-privacidade-ignorar]')) {
                    continue;
                }
                const texto = no.nodeValue;
                if (!texto || !texto.includes('R$')) continue;
                RE_BRL.lastIndex = 0;
                if (!RE_BRL.test(texto)) continue;
                RE_BRL.lastIndex = 0;
                const mascarado = texto.replace(RE_BRL, MASCARA);
                if (mascarado !== texto) {
                    originais.set(no, texto);
                    nosMascarados.add(no);
                    no.nodeValue = mascarado;
                }
            }
        } finally {
            aplicandoInternamente = false;
        }
    }

    function restaurarTodos() {
        aplicandoInternamente = true;
        try {
            nosMascarados.forEach((no) => {
                if (no.isConnected && originais.has(no)) {
                    no.nodeValue = originais.get(no);
                }
                originais.delete(no);
            });
            nosMascarados.clear();
        } finally {
            aplicandoInternamente = false;
        }
    }

    function aplicarNosAlvos() {
        if (!estaAtivo()) return;
        ALVOS_IDS.forEach((id) => mascararRaiz(document.getElementById(id)));
    }

    function iniciarObservador() {
        if (observador) observador.disconnect();
        if (!estaAtivo() || typeof MutationObserver === 'undefined') return;
        observador = new MutationObserver((mutacoes) => {
            if (aplicandoInternamente || !estaAtivo()) return;
            for (const m of mutacoes) {
                if (m.type === 'characterData' && m.target && m.target.parentElement) {
                    mascararRaiz(m.target.parentElement);
                } else if (m.type === 'childList') {
                    m.addedNodes.forEach((n) => {
                        if (n.nodeType === Node.ELEMENT_NODE) mascararRaiz(n);
                        else if (n.nodeType === Node.TEXT_NODE && n.parentElement) mascararRaiz(n.parentElement);
                    });
                }
            }
        });
        ALVOS_IDS.forEach((id) => {
            const el = document.getElementById(id);
            if (el) observador.observe(el, { childList: true, subtree: true, characterData: true });
        });
    }

    function definirPrivacidade(ativo, persistir) {
        const valor = ativo ? '1' : '0';
        document.documentElement.setAttribute('data-privacidade', valor);
        if (persistir) {
            try { localStorage.setItem(CHAVE_PRIV, valor); } catch (_) {}
        }
        atualizarBotao(ativo);
        if (ativo) {
            aplicarNosAlvos();
            iniciarObservador();
        } else {
            if (observador) observador.disconnect();
            restaurarTodos();
        }
        document.documentElement.setAttribute('data-privacidade-pronto', '1');
        if (persistir) {
            window.dispatchEvent(new CustomEvent('lavie:privacidade-alterada', { detail: { ativo } }));
        }
    }

    function alternarPrivacidade() {
        definirPrivacidade(!estaAtivo(), true);
    }

    document.addEventListener('DOMContentLoaded', () => {
        const btn = document.getElementById('btn-alternar-privacidade');
        if (btn) btn.addEventListener('click', alternarPrivacidade);
        definirPrivacidade(estaAtivo(), false);
    });

    document.body.addEventListener('htmx:afterSwap', (ev) => {
        if (!estaAtivo()) return;
        const alvo = ev.detail && ev.detail.target;
        if (alvo) mascararRaiz(alvo);
    });
    document.body.addEventListener('htmx:afterSettle', (ev) => {
        if (!estaAtivo()) return;
        const alvo = ev.detail && ev.detail.target;
        if (alvo) mascararRaiz(alvo);
    });

    window.LaViePrivacidade = { estaAtivo, definirPrivacidade, alternarPrivacidade };
})();
