/**
 * Máscaras declarativas (telefone, CPF, CEP) via atributo data-mascara.
 * Funciona automaticamente em formulários carregados via HTMX.
 */
(function () {
    'use strict';

    function mascaraTelefone(digitos) {
        const d = digitos.slice(0, 11);
        if (d.length > 10) return `(${d.slice(0, 2)}) ${d.slice(2, 7)}-${d.slice(7)}`;
        if (d.length > 6) return `(${d.slice(0, 2)}) ${d.slice(2, 6)}-${d.slice(6)}`;
        if (d.length > 2) return `(${d.slice(0, 2)}) ${d.slice(2)}`;
        return d;
    }

    function mascaraCpf(digitos) {
        const d = digitos.slice(0, 11);
        if (d.length > 9) return `${d.slice(0, 3)}.${d.slice(3, 6)}.${d.slice(6, 9)}-${d.slice(9)}`;
        if (d.length > 6) return `${d.slice(0, 3)}.${d.slice(3, 6)}.${d.slice(6)}`;
        if (d.length > 3) return `${d.slice(0, 3)}.${d.slice(3)}`;
        return d;
    }

    function mascaraCep(digitos) {
        const d = digitos.slice(0, 8);
        if (d.length > 5) return `${d.slice(0, 5)}-${d.slice(5)}`;
        return d;
    }

    const MASCARAS = {
        telefone: mascaraTelefone,
        cpf: mascaraCpf,
        cep: mascaraCep,
    };

    document.addEventListener('input', (ev) => {
        const el = ev.target;
        if (!(el instanceof HTMLInputElement)) return;
        const tipo = el.getAttribute('data-mascara');
        if (!tipo || !MASCARAS[tipo]) return;
        const digitos = el.value.replace(/\D/g, '');
        el.value = MASCARAS[tipo](digitos);
    });
})();
