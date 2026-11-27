# ERP La Vie en Parfum (v2)

Sistema de gestão local, simples e confiável feito sob medida para a perfumaria **La Vie en Parfum** — cobrindo PDV ágil, central de pedidos, estoque por movimentos, cadastros, despesas, custos fixos, contas bancárias, faturas de cartão, comissões, dashboard executivo e sincronização segura entre computadores via Google Drive.

## Principais módulos

- **Dashboard (`/`)**: KPIs, gráficos em regime de Competência e Caixa, abas Vendas, Despesas e Resultado (DRE simplificado e Pareto 80/20).
- **Vendas (`/pdv`, `/pedidos`)**: PDV com atalhos de teclado (`F2`, `F4`, `Esc`), pagamento flexível com edição de parcelas, controle de entrega e recibo imprimível (A4 / 80mm).
- **Cadastros (`/produtos`, `/estoque`, `/clientes`, `/vendedores`, `/fornecedores`)**: busca sem acentos, reajuste de preços em massa com prévia e estoque controlado exclusivamente por movimentos imutáveis.
- **Financeiro (`/despesas`, `/financeiro/*`, `/custos-fixos`, `/comissoes`)**: contas a pagar/receber, fluxo de caixa, previsão mensal com custos fixos projetados, extrato de contas, faturas de cartão e fechamento de comissões (base sem frete, apenas após quitação).
- **Sistema (`/config`, `/sistema/integridade`)**: configurações gerais, troca de senha com hash `scrypt`, backup manual, download de cópia consistente do banco, verificação de invariantes e logs recentes.

## Arquitetura resumida

- **Execução 100% local e offline-first** (`127.0.0.1`, zero CDN externo), aberto em janela própria do Chrome/Edge (`launcher.pyw`).
- **Banco SQLite único** (`lavie.db`), com dinheiro sempre em **centavos inteiros**, datas em horário de Brasília e integridade protegida por chaves estrangeiras, `CHECK`s e triggers.
- **Dados via Google Drive** (o launcher copia o banco do Drive para `%LOCALAPPDATA%\LaVie\trabalho\lavie.db`, trabalha localmente e devolve snapshots consistentes ao Drive, com trava entre PCs e 30 backups diários).
- **Código via GitHub** (atualização com um duplo clique em `atualizar.bat`).

---

## Requisitos

- **Windows 10 ou 11**
- **Python 3.12+** (marcar *"Add Python to PATH"* na instalação)
- **Git** para Windows
- **Google Chrome** ou **Microsoft Edge**
- **Google Drive para desktop** (para uso em produção entre os 2 computadores)

---

## Instalação em um PC novo (3 passos)

### 1. Clonar o repositório
Abra o Prompt de Comando (ou PowerShell) na pasta onde deseja deixar o sistema e rode:

```bat
git clone https://github.com/daviramos97/LAVIE-V2.git "C:\LaVie_ERP"
cd "C:\LaVie_ERP"
```

### 2. Preparar o ambiente (`setup.bat`)
Dê duplo clique em **`setup.bat`** (ou rode `setup.bat` no terminal). Ele cria o ambiente virtual `.venv`, instala as dependências fixadas em `requirements.txt` e gera o arquivo `.env` a partir do `.env.example`.

### 3. Configurar o `.env` e criar o atalho
Edite o arquivo **`.env`** na raiz do projeto para produção:

```env
MODO=prod
DATA_DIR=G:\Meu Drive\LaVie_Dados
PORTA=8765
JANELA=tela_cheia
GERAR_CUSTOS_FIXOS_INICIO=1
```

Em seguida, crie o atalho na Área de Trabalho:

```bat
.venv\Scripts\python scripts\criar_atalho.py
```

Pronto! O atalho **"La Vie en Parfum"** aparecerá na Área de Trabalho.

---

## Uso diário

1. **Abrir o sistema:** dê duplo clique no atalho **"La Vie en Parfum"** na Área de Trabalho.
   - O sistema verifica a pasta do Google Drive, baixa a versão mais recente do banco para a máquina local e abre em tela cheia.
   - Senha inicial padrão: `lavie123` (altere em **Sistema → Configurações → Segurança**).
2. **Acompanhar a sincronização:** a pílula no canto superior direito mostra o estado atual:
   - 🟢 **Sincronizado HH:MM** — tudo salvo no Google Drive.
   - 🟡 **Salvando no Drive...** — alterações recentes serão enviadas automaticamente em até 15s (ou clique na pílula → **Sincronizar agora**).
   - 🔴 **Pendente (Drive indisponível)** — o sistema continua funcionando localmente e reenvia assim que o Drive voltar.
3. **Fechar corretamente:** basta fechar a janela do sistema. O launcher aguarda o envio final ao Google Drive e libera a trava de uso automaticamente.
4. **Regra de ouro entre os 2 PCs:** **não use o sistema nos dois computadores ao mesmo tempo.** Feche no 1º PC e espere o ícone do Google Drive concluir o envio antes de abrir no 2º PC.

---

## Atualização via GitHub

Sempre que houver uma nova versão publicada no GitHub:

1. Feche o sistema se estiver aberto.
2. Dê duplo clique em **`atualizar.bat`** na pasta do projeto.
   - Ele executa `git pull --ff-only` e, se `requirements.txt` tiver mudado, atualiza automaticamente o `.venv`.
3. Abra o sistema normalmente pelo atalho.

---

## Modo desenvolvimento e utilitários

Para rodar localmente com banco de testes em `./dados_dev/lavie.db` (`MODO=dev` no `.env`):

```bat
:: Rodar toda a suíte de testes automatizados
.venv\Scripts\python -m pytest

:: Subir o servidor em modo desenvolvimento (ou duplo clique em scripts\abrir_dev.bat)
.venv\Scripts\python -m uvicorn app.main:app --port 8765 --reload

:: Verificar integridade de qualquer banco .db (modo somente leitura)
.venv\Scripts\python scripts\verificar_integridade.py --banco dados_dev\lavie.db

:: Migrar dados do sistema legado v1 (somente leitura na origem)
.venv\Scripts\python scripts\migrar_legado.py --origem "G:\Meu Drive\SISTEMA LAVIE\sistema.db" --destino dados_dev\lavie.db --forcar
```

---

## Documentação interna

- [`docs/PROJETO.md`](docs/PROJETO.md) — Constituição técnica, schema canônico e regras de negócio.
- [`docs/PROGRESSO.md`](docs/PROGRESSO.md) — Histórico de entregas e decisões de todas as 11 partes.
- [`docs/VIRADA.md`](docs/VIRADA.md) — Checklist passo a passo para o dia da virada definitiva v1 → v2.
