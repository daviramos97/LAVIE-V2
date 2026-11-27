/**
 * Componente Alpine: campoDinheiro
 * Máscara visual em formato brasileiro (1.234,56).
 * Envia o texto formatado; o servidor faz toda conversão para centavos (PROJETO §2.6).
 */
document.addEventListener('alpine:init', () => {
    function formatarDigitosBR(texto) {
        const limpo = String(texto ?? '').trim();
        if (!limpo) return '';

        const digitos = limpo.replace(/\D/g, '');
        if (!digitos) return '';

        const semZeros = digitos.replace(/^0+/, '') || '0';
        const preenchido = semZeros.padStart(3, '0');
        const inteiro = preenchido.slice(0, -2).replace(/\B(?=(\d{3})+(?!\d))/g, '.');
        const centavos = preenchido.slice(-2);
        return `${inteiro},${centavos}`;
    }

    function normalizarInicial(valor) {
        const texto = String(valor ?? '').trim();
        if (!texto) return '';

        // Aceita texto já em formato BR ("1.234,56" ou "10,5") ou decimal ("1234.56")
        const semSimbolo = texto.replace(/R\$/gi, '').replace(/\s+/g, '');
        if (/^\d+(\.\d{1,2})?$/.test(semSimbolo)) {
            const [parteInt, parteDec = ''] = semSimbolo.split('.');
            const dec = (parteDec + '00').slice(0, 2);
            return formatarDigitosBR(parteInt + dec);
        }
        if (/^[\d.]+,\d{1,2}$/.test(semSimbolo)) {
            const [parteInt, parteDec] = semSimbolo.split(',');
            const dec = (parteDec + '00').slice(0, 2);
            return formatarDigitosBR(parteInt.replace(/\./g, '') + dec);
        }
        return formatarDigitosBR(semSimbolo);
    }

    Alpine.data('campoDinheiro', (valorInicial = '') => ({
        valor: normalizarInicial(valorInicial),

        aoDigitar(evento) {
            const entrada = evento.target;
            this.valor = formatarDigitosBR(entrada.value);
            entrada.value = this.valor;
        },

        aoColar(evento) {
            evento.preventDefault();
            const colado = (evento.clipboardData || window.clipboardData).getData('text');
            this.valor = normalizarInicial(colado);
            evento.target.value = this.valor;
        },
    }));
});
