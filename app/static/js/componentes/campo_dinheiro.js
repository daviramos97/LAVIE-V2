/**
 * Componente Alpine: campoDinheiro
 * Máscara visual em formato brasileiro (1.234,56).
 * Envia o texto formatado; o servidor faz toda conversão para centavos (PROJETO §2.6).
 */
document.addEventListener('alpine:init', () => {
    function formatarDigitosBR(texto, permitirNegativo = false) {
        const limpo = String(texto ?? '').trim();
        if (!limpo) return '';

        const negativo = permitirNegativo && limpo.startsWith('-');
        const digitos = limpo.replace(/\D/g, '');
        if (!digitos) return negativo ? '-' : '';

        const semZeros = digitos.replace(/^0+/, '') || '0';
        const preenchido = semZeros.padStart(3, '0');
        const inteiro = preenchido.slice(0, -2).replace(/\B(?=(\d{3})+(?!\d))/g, '.');
        const centavos = preenchido.slice(-2);
        return `${negativo ? '-' : ''}${inteiro},${centavos}`;
    }

    function normalizarInicial(valor, permitirNegativo = false) {
        const texto = String(valor ?? '').trim();
        if (!texto) return '';

        const semSimbolo = texto.replace(/R\$/gi, '').replace(/\s+/g, '');
        const sinal = permitirNegativo && semSimbolo.startsWith('-') ? '-' : '';
        const corpo = semSimbolo.replace(/^[+-]/, '');
        if (/^\d+(\.\d{1,2})?$/.test(corpo)) {
            const [parteInt, parteDec = ''] = corpo.split('.');
            const dec = (parteDec + '00').slice(0, 2);
            return formatarDigitosBR(sinal + parteInt + dec, permitirNegativo);
        }
        if (/^[\d.]+,\d{1,2}$/.test(corpo)) {
            const [parteInt, parteDec] = corpo.split(',');
            const dec = (parteDec + '00').slice(0, 2);
            return formatarDigitosBR(sinal + parteInt.replace(/\./g, '') + dec, permitirNegativo);
        }
        return formatarDigitosBR(sinal + corpo, permitirNegativo);
    }

    Alpine.data('campoDinheiro', (valorInicial = '', permitirNegativo = false) => ({
        valor: normalizarInicial(valorInicial, permitirNegativo),

        aoDigitar(evento) {
            const entrada = evento.target;
            this.valor = formatarDigitosBR(entrada.value, permitirNegativo);
            entrada.value = this.valor;
        },

        aoColar(evento) {
            evento.preventDefault();
            const colado = (evento.clipboardData || window.clipboardData).getData('text');
            this.valor = normalizarInicial(colado, permitirNegativo);
            evento.target.value = this.valor;
        },
    }));
});
