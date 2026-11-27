# PROGRESSO — ERP La Vie en Parfum v2

## Status das partes

| Parte | Título | Status | Data |
|---|---|---|---|
| 1 | Fundação técnica | ✅ concluída | 2026-11-26 |
| 2 | Migração dos dados legados | ✅ concluída | 2026-11-26 |
| 3 | Interface base + login | ✅ concluída | 2026-11-26 |
| 4 | Cadastros | ✅ concluída | 2026-11-26 |
| 5 | Vendas: núcleo + PDV | ✅ concluída | 2026-11-27 |
| 6 | Central de pedidos | ✅ concluída | 2026-11-27 |
| 7 | Despesas + custos fixos | ✅ concluída | 2026-11-27 |
| 8 | Financeiro + comissões | ✅ concluída | 2026-11-27 |
| 9 | Dashboard | ✅ concluída | 2026-11-27 |
| 10 | Launcher + sincronização Google Drive | ✅ concluída | 2026-11-27 |
| 11 | Configurações, integridade e virada | ✅ concluída | 2026-11-27 |

---

## Como rodar (dev)

**Jeito fácil (duplo clique, sem terminal):**
1. Dê duplo clique em `setup.bat` (só na primeira vez).
2. Dê duplo clique em `scripts\rodar_testes.bat` para validar que todos os testes passam.
3. Dê duplo clique em `scripts\abrir_dev.bat` para subir o sistema e abrir o navegador automaticamente.

**Via terminal:**
```bat
setup.bat
.venv\Scripts\python -m pytest
.venv\Scripts\python -m uvicorn app.main:app --port 8765 --reload
```

Depois, abrir `http://127.0.0.1:8765/saude`.

---

## Decisões tomadas (com data)

- **2026-11-26 (Parte 1):** Views SQL (`vw_situacao_venda` e `vw_situacao_despesa`) foram mapeadas em `app/models.py` como objetos `Table` somente leitura em um `MetaData` dedicado (`views_metadata`), permitindo consultas tipadas via `select(vw_situacao_venda)` sem misturar views às tabelas físicas de `Base.metadata`.
- **2026-11-26 (Parte 1):** Incluído `python-multipart==0.0.34` em `requirements.txt` por ser dependência obrigatória do FastAPI para `Form()` (previsto em `PROJETO.md §3`).
- **2026-11-26 (Parte 1):** Pasta `DOCS` normalizada para `docs` para manter consistência com `PROJETO.md §4` e GitHub/Linux.
- **2026-11-26 (Parte 1):** Criados `scripts/abrir_dev.bat` e `scripts/rodar_testes.bat` a pedido do usuário para permitir testar e abrir o sistema com duplo clique, sem usar terminal.
- **2026-11-26 (Parte 2):** Definido algoritmo de hash de senha em `app/services/auth.py` (`hashlib.scrypt` com salt aleatório de 16 bytes, formato `scrypt$N$r$p$salt$hash`) para reutilização na Parte 3.
- **2026-11-26 (Parte 2):** Em custos fixos legados com competência duplicada (`Recarga Vivo` Ref. `11/2026`, despesas `#583` e `#587`), o primeiro registro recebe `custo_fixo_id` e o duplicado mantém `tipo='FIXA'` e `competencia='2026-11'` com `custo_fixo_id=NULL` para respeitar `UNIQUE(custo_fixo_id, competencia)` sem perder a despesa.
- **2026-11-26 (Parte 2):** Aprovadas pelo usuário e salvas em `scripts/mapa_legado.json` as correções dos 5 fornecedores com encoding quebrado (`Cartão de visita`, `Decoração (evento)`, `Essência`, `Honorários Lari`, `Juros máquina`) e a unificação de `Adesivo (200uni)`/`Adesivo (23uni)`/`Adesivos p/ Hidratante` → `Adesivos` e `CH Woman` → `Essência CH Woman`.
- **2026-11-26 (Parte 3):** Bibliotecas front-end fixadas em `app/static/vendor/` (zero CDN): Bootstrap `5.3.3`, Bootstrap Icons `1.11.3`, HTMX `2.0.4`, Alpine.js `3.14.9`, Chart.js `4.4.8` e fonte Inter (`@fontsource-variable/inter` `5.2.5`, `latin` + `latin-ext` `.woff2`).
- **2026-11-26 (Parte 3):** Serialização de `HX-Trigger` em `app/web.py` usa `json.dumps(..., ensure_ascii=True)` para manter headers HTTP 100% ASCII-safe com mensagens acentuadas em PT-BR (decodificadas automaticamente pelo `JSON.parse()` do HTMX).
- **2026-11-26 (Parte 3):** `SessionMiddleware` (`itsdangerous`) é envolvido por `_SessaoBancoMiddleware` em `app/main.py` para usar a `secret_key` carregada/criada no banco ativo durante o `lifespan` (cookie de sessão `lavie_sessao`, `max_age=None`, `same_site="strict"`).
- **2026-11-26 (Parte 4):** Contas bancárias (`/financeiro/contas`), Cartões de crédito (`/financeiro/cartoes`) e Categorias de despesa (`/financeiro/categorias`) foram implementadas em routers próprios com navegação por abas compartilhadas (`componentes/abas_financeiros.html`) e atalho `/cadastros/financeiros` → `/financeiro/contas`.
- **2026-11-26 (Parte 4):** Verificações de unicidade (código de produto e nome de vendedor/fornecedor/categoria) usam `func.norm()` para comparação insensível a acentos e maiúsculas Unicode (suprindo a limitação ASCII-only do `lower()` do SQLite).
- **2026-11-26 (Parte 4):** Após commits de movimentos de estoque (que atualizam `produtos.estoque` via trigger), o service chama `db.expire_all()` para manter o identity map SQLAlchemy sincronizado com `expire_on_commit=False`.
- **2026-11-27 (Parte 5):** Criada migração `migrations/0002_trigger_mov_update_fk_set_null.sql` refinando `trg_mov_update` para permitir exclusivamente o `ON DELETE SET NULL` de `movimentos_estoque.venda_id` ao excluir uma venda (mantendo todos os demais campos imutáveis e preservando o histórico completo do estoque com o `ESTORNO`).
- **2026-11-27 (Parte 5):** Todo o ciclo de vida de vendas (`calcular_totais`, `criar_venda`, `obter_venda_detalhada`, `editar_venda`, `alternar_entrega`, `cancelar_venda`, `reverter_cancelamento`, `excluir_venda`) foi consolidado em `app/services/vendas.py` (< 350 linhas), com modelos Pydantic em `_vendas_modelos.py` e helpers internos em `_vendas_aux.py`, pronto para a Central de Pedidos (Parte 6).
- **2026-11-27 (Parte 5):** No PDV, o JavaScript não faz nenhum cálculo monetário final: subtotais por item, desconto geral (R$ ou %), frete, total, rateio de parcelas sugeridas e diferença em tempo real de parcelas customizadas são todos calculados no servidor via `POST /pdv/calcular`.
- **2026-11-27 (Parte 6):** A rota `POST /pdv/calcular` passou a aceitar opcionalmente `valor_ja_pago_cent`, permitindo que o modal de edição de pedidos reutilize integralmente a mesma fonte da verdade de cálculo do PDV (validando parcelas pendentes contra o saldo restante e alertando imediatamente se o novo total ficar abaixo do valor já pago).
- **2026-11-27 (Parte 6):** O modal global de confirmação forte (`app.js` / `confirmacaoModal`) agora envia automaticamente `confirmacao_numero` no `htmx.ajax`, integrando-se diretamente à validação server-side de `excluir_venda(db, venda_id, confirmacao_numero)`.
- **2026-11-27 (Parte 6):** Na listagem filtrada de pedidos (`listar_vendas`), as somas financeiras (valor total, comissões sobre `subtotal_cent - desconto_cent` excluindo frete `[DECISÃO 1]`, recebido e em aberto) desconsideram vendas canceladas por padrão e as contabilizam explicitamente quando o usuário filtra `status_pagamento = CANCELADO`, sempre com indicação clara nos cartões de totais.
- **2026-11-27 (Parte 7):** `primeiro_vencimento_cartao` considera que, quando `dia_fechamento` e `dia_vencimento` caem no mesmo dia após o ajuste de fim de mês (ex.: fecha 28 / vence 31 em fevereiro), o vencimento vai para o mês seguinte, pois deve ser **estritamente posterior** ao fechamento (PROJETO §8.7).
- **2026-11-27 (Parte 7):** Geração de custos fixos no `lifespan` controlada por `GERAR_CUSTOS_FIXOS_INICIO` no `.env` (padrão `1`); desligada automaticamente durante o `pytest` (`PYTEST_CURRENT_TEST`) e sobrescrevível por `app.state.gerar_custos_fixos_no_startup` (usado nos testes do próprio lifespan).
- **2026-11-27 (Parte 7):** Despesas `FIXA` geradas usam `data_compra = vencimento da competência` (dia ajustado ao último dia do mês) e descrição `"<descrição do custo> (Ref. MM/AAAA)"` (ou `"[Custo Fixo] Ref. MM/AAAA"` sem descrição), mantendo o padrão do legado. Excluir um custo fixo preserva as despesas já geradas (`ON DELETE SET NULL`).
- **2026-11-27 (Parte 7):** Ao editar uma despesa `UNICA`/`PARCELADA`, o tipo é reajustado automaticamente conforme o nº final de parcelas (1 → `UNICA`, >1 → `PARCELADA`). Despesas `FIXA` e `COMISSAO` mantêm o tipo.
- **2026-11-27 (Parte 7):** Fornecedor criado na hora (`fornecedores.resolver_fornecedor`) reaproveita nome igual por `norm()` (sem acento/caixa), mesma lógica da [DECISÃO 7] para clientes.
- **2026-11-27 (Parte 7):** Ícone de "Custos fixos" na sidebar trocado para `bi-arrow-repeat` (o `bi-calendar-repeat` não existe no Bootstrap Icons 1.11.3), resolvendo a pendência registrada na Parte 5.
- **2026-11-27 (Parte 8):** Adicionado item `Previsão mensal` (`/financeiro/previsao`, ícone `bi-calendar-check`) ao grupo *Financeiro* da sidebar (`app/web.py`) para acesso direto à previsão mensal.
- **2026-11-27 (Parte 8):** Os serviços financeiros foram organizados em submódulos coesos (`_financeiro_modelos.py`, `_financeiro_parcelas.py`, `_financeiro_fluxo.py`, `_financeiro_previsao.py`, `_financeiro_contas.py` + fachada `financeiro.py`) e os de comissões em `comissoes.py` + `_comissoes_consulta.py`, mantendo todos os arquivos abaixo de 380 linhas.
- **2026-11-27 (Parte 8):** Na reabertura de fechamento de comissão cuja despesa já foi paga, o modal global de confirmação forte (`confirmacaoModal`) exige digitar `REABRIR`, enviado ao servidor e validado junto a `confirmar_se_paga`.
- **2026-11-27 (Parte 8):** Para compatibilidade com `modal-dialog-scrollable` e `d-flex` (`!important` do Bootstrap 5.3), modais dinâmicos colocam `data-modal-tamanho` diretamente em `.modal-header`, a barra flutuante de lote usa um wrapper externo com `x-show` sem `d-flex`, e `#offcanvas-conteudo` restringe overflow horizontal (`w-100 overflow-hidden`).
- **2026-11-27 (Parte 9):** O serviço do Dashboard foi organizado em submódulos pequenos e testáveis (`app/services/dashboard.py` + `_dashboard_periodo.py`, `_dashboard_vendas.py`, `_dashboard_despesas.py`, `_dashboard_resultado.py`, todas as funções abaixo de 70 linhas e todos os arquivos abaixo de 400 linhas). Os dados dos gráficos são pré-convertidos de centavos para reais no servidor e embutidos em `<script id="dashboard-graficos-dados" type="application/json">` dentro da parcial HTMX (zero cálculo monetário em JS e zero requisições AJAX extras).
- **2026-11-27 (Parte 9):** No DRE Simplificado em Competência, o CMV e o Lucro Bruto (`(subtotal − desconto) − CMV`) são exibidos como bloco gerencial/estimado sobre o custo unitário cadastrado, enquanto o Resultado Líquido segue exatamente `Receita Líquida − Despesas Operacionais` (PROJETO §8.10) para evitar dupla contagem de insumos/embalagens já lançados em Despesas. O gráfico da Curva Pareto exibe os 12 maiores produtos por receita para preservar a escala visual, enquanto a lista/tabela Pareto retorna todos os produtos fechando em `100,0%` no último item.
- **2026-11-27 (Parte 10):** O motor de sincronização foi dividido em submódulos coesos (`app/_sync_core.py`, `app/_sync_trava.py`, `app/_sync_manager.py` + fachada `app/sync.py`) e os diálogos `tkinter` do launcher em `app/_launcher_dialogos.py`, mantendo todos os arquivos do repositório abaixo de 400 linhas. O Uvicorn é iniciado pelo launcher via `app.main.executar_servidor()` com `log_config=None` e `CREATE_NO_WINDOW` (evitando erro `isatty` sob `pythonw.exe` e garantindo saída limpa via `server.should_exit = True` no `POST /sistema/encerrar` autenticado por `X-Launcher-Token`).
- **2026-11-27 (Parte 10):** As rotas de vitrine de componentes dev (`/sistema/componentes*`) foram extraídas para `app/routes/_sistema_demo.py` (incluídas em `app/routes/sistema.py`) para manter o módulo Sistema enxuto e pronto para a tela de Integridade da Parte 11.
- **2026-11-27 (Parte 10):** Ao substituir o banco local com um snapshot baixado do Drive, o motor remove arquivos auxiliares `-wal`/`-shm` antigos antes/após o `os.replace()` e gera previamente um backup local via `sqlite3.Connection.backup()`, eliminando qualquer risco de divergência WAL/DB.
- **2026-11-27 (Parte 11):** Substituído o router-esqueleto `app/routes/configuracoes.py` por `app/routes/config.py` + `app/services/config_service.py` + `app/templates/config/` (`index.html`, `_geral.html`, `_seguranca.html`, `_backups.html`), conectando também `estoque_minimo_padrao` ao formulário de novo produto (`GET /produtos/novo`).
- **2026-11-27 (Parte 11):** Corrigido fechamento explícito de conexão em `app/migrar.py` (`_fazer_backup` usava `with sqlite3.connect(...)` sem `.close()`, o que mantinha o handle aberto no Windows até o GC). `dados_dev/lavie.db` foi remigrado de forma limpa do banco legado para o schema v2 e validado 7/7 verde em `scripts/verificar_integridade.py`.

---

## Pendências / ideias para depois

- Na execução do `pytest`, o Starlette 1.10 emite `StarletteDeprecationWarning` sugerindo `httpx2` em vez de `httpx`; mantido `httpx` conforme a Stack definida em `PROJETO.md §3` (avaliar apenas se o usuário aprovar troca futura).
- `cartoes_credito.dia_fechamento` e `dia_vencimento` foram migrados como `NULL` e deverão ser configurados pelo usuário após a Parte 4.
- Ajustes visuais menores fora do escopo da Parte 5 observados na validação no navegador: melhorar contraste do texto do logo na tela `/login` em modo escuro. (O ícone de "Custos fixos" foi corrigido na Parte 7.)
- **Parte 7:** a validação visual no navegador de `/despesas` e `/custos-fixos` não foi concluída (o agente de navegador atingiu o limite de cota). As telas foram verificadas via `TestClient` contra uma cópia do banco migrado (todas as rotas 200, KPIs e conteúdo conferidos). Recomenda-se uma passada visual manual: barra flutuante de lote, editor de parcelas, recálculo do 1º vencimento ao escolher cartão e modo escuro.
- O cartão `ITAÚ - Larissa Ramos` ainda está sem dias de fechamento/vencimento; configure em `/financeiro/cartoes` para o 1º vencimento automático funcionar.
- Ajustes visuais menores fora do escopo da Parte 8 observados na validação visual: em `/despesas` (Parte 7), verificar se a barra flutuante de lote precisa do mesmo wrapper externo sem `d-flex` aplicado em `/financeiro/pagar` e `/financeiro/receber`; nos `<select>` em alguns viewports do webview, aparece seta nativa sobreposta ao chevron do Bootstrap (`appearance: none` já padrão do Bootstrap).

---

## Log por parte

### Parte 1 — Fundação técnica

**O que foi feito:**
- Inicializado repositório Git, criado `.gitignore`, `.env.example`, `requirements.txt` (versões fixadas) e `setup.bat` funcional do zero.
- Montada a estrutura completa de diretórios conforme `PROJETO.md §4`.
- Implementados `app/config.py`, `app/db.py` (PRAGMAs + função SQL `norm()` + `transacao()`), `app/migrar.py` (transacional com backup `.antes-v{N}.bak`), `migrations/0001_schema_inicial.sql` (schema canônico + seed inicial), `app/models.py` (SQLAlchemy 2.0 tipado + views somente leitura), `app/enums.py`, `app/erros.py`, `app/util/` (`dinheiro.py`, `datas.py`, `texto.py`), `app/web.py` e `app/main.py` (lifespan, logging rotativo, `/static`, filtros Jinja, handlers de erro e `GET /saude`).
- Criada suíte de testes em `tests/` (76 testes passando): `test_dinheiro.py`, `test_datas.py`, `test_texto.py`, `test_schema.py`, `test_integridade_db.py`, `test_migrar.py` e `test_saude.py`.

**Como testar:**
```bat
setup.bat
.venv\Scripts\python -m pytest
.venv\Scripts\python -m uvicorn app.main:app --port 8765 --reload
# abrir http://127.0.0.1:8765/saude
```

### Parte 2 — Migração dos dados legados

**O que foi feito:**
- Criado `app/services/auth.py` (`gerar_hash_senha`, `verificar_senha` com `hashlib.scrypt` + salt aleatório e `SENHA_INICIAL = "lavie123"`).
- Implementado `scripts/migrar_legado.py` (modularizado em `_migrar_conversoes.py`, `_migrar_cadastros.py`, `_migrar_vendas.py`, `_migrar_despesas.py`, `_migrar_verificacao.py` e `_migrar_relatorio.py`, todos abaixo de 320 linhas): leitura estrita `mode=ro`, carga em arquivo temporário dentro de uma única transação, backup `.bak` com `--forcar`, verificações críticas/informativas e geração de `relatorio_migracao.md`.
- Criado `scripts/mapa_legado.json` com unificações aprovadas pelo usuário (para valer também na virada da Parte 11).
- Criada suíte `tests/test_migracao_legado.py` cobrindo todas as peculiaridades do legado, CLI (`--forcar`/`.bak`/idempotência), falha crítica e `auth.py` (80 testes passando no total).

**Resumo dos números da migração real (`G:\Meu Drive\SISTEMA LAVIE\sistema.db` → `dados_dev\lavie.db`):**
- `produtos`: 200 (10 códigos duplicados renomeados; estoque 100% reconciliado via triggers, incluindo 5 negativos)
- `clientes`: 345 · `vendedores`: 14 · `contas_bancarias`: 2 · `cartoes_credito`: 1 · `custos_fixos`: 4
- `fornecedores`: 26 → 49 (23 criados automaticamente após unificações) · `categorias_despesa`: 8 (`Insumoms` → `Insumos`)
- `vendas`: 844 (`venda_itens`: 902; 184 pedidos `HIST-*` renumerados como `PED-0911`..`PED-1094`; `proximo_numero_pedido = 1095`; 1 frete ajustado `+R$ 0,10` em `PED-0610`; 2 vendas com `nan` → `vendedor_id = NULL`)
- `despesas`: 489 (27 sem lançamento receberam 1 parcela; 1 custo fixo duplicado em `2026-11` tratado com `custo_fixo_id = NULL`; arredondamento `21.875` → `R$ 21,88`)
- `fechamentos_comissao`: 37 vinculados às despesas `COMISSAO` (valor histórico preservado) + 127 com comissão `R$ 0,00` (sem despesa vinculada)
- **Total de vendas (2018–2026):** `R$ 59.501,84` (diferença exata `0,0000` em todos os anos)
- **Pendentes:** A receber `R$ 2.067,00` (`+0,0000`) · A pagar `R$ 2.687,47` (`+0,0000`) · Divergências de status: `0`
- **Integridade:** `foreign_key_check` vazio, `integrity_check = ok`, re-execução `--forcar` idêntica, `sistema.db` intacto.

**Como testar:**
```bat
.venv\Scripts\python -m pytest
.venv\Scripts\python scripts\migrar_legado.py --origem "G:\Meu Drive\SISTEMA LAVIE\sistema.db" --destino dados_dev\lavie.db --forcar
```

### Parte 3 — Interface base, design system e login

**O que foi feito:**
- Copiadas imagens da marca do legado para `app/static/img/` (`logo.png`, `icone.png`, `icone.ico`) e baixadas todas as dependências locais em `app/static/vendor/` (Bootstrap `5.3.3`, Bootstrap Icons `1.11.3`, HTMX `2.0.4`, Alpine.js `3.14.9`, Chart.js `4.4.8`, Inter Variable `5.2.5`).
- Criado o design system em `app/static/css/app.css` e `app/static/css/login.css` com tokens da marca (`#F4EDE5`, `#870812`, `#647781`) em `:root` e `[data-theme="dark"]`, badges de status com cores fixas, sidebar recolhível, foco visível e `@media print`.
- Criados `app/templates/base.html`, `app/templates/_macros.html` e parciais em `app/templates/componentes/` (`toast.html`, `modal.html`, `offcanvas.html`, `confirmacao.html`, `autocomplete_lista.html`, `em_construcao.html`), cobrindo campos (`campo_texto`, `campo_dinheiro`, `campo_data`, `campo_select`, `campo_textarea`, `campo_check`), `badge_status`, `cartao_kpi`, `barra_filtros`, `linha_rolagem_infinita`, `estado_vazio`, `modal`, `confirmacao` (simples e forte) e `autocomplete`.
- Criados `app/static/js/app.js` (configuração HTMX para 422/500, toasts, modal/offcanvas, confirmação, tema persistente e sidebar recolhível), `app/static/js/componentes/campo_dinheiro.js`, `app/static/js/componentes/autocomplete.js` e `app/static/js/login.js` (rastro de pincel do mouse).
- Completado `app/web.py` (`render` com suporte a parcial HTMX, `toast`, `fechar_modal`, `fechar_offcanvas`, `resposta_erro_formulario`, `opcoes_select` e estrutura do menu).
- Implementados autenticação e sessão: `app/services/auth.py` (`gerar_hash`/`gerar_hash_senha`, `verificar_senha`, `garantir_config_auth`, bloqueio de 30s após 5 erros seguidos), `SessionMiddleware` (`itsdangerous`, cookie de sessão `same_site="strict"`), middleware de proteção de rotas (com `HX-Redirect: /login` para HTMX) e rotas `GET/POST /login`, `GET /sair` (`app/routes/auth.py`).
- Criados routers-esqueleto ("Em construção") em `app/routes/` para todos os itens do menu e vitrine interativa `GET /sistema/componentes` (disponível apenas em `MODO=dev`).
- Criadas suítes `tests/test_auth.py` e `tests/test_interface.py` (94 testes passando; todos os arquivos abaixo de 400 linhas; validado visualmente no navegador com `dados_dev/lavie.db`, 0 erros de console e 0 requisições externas).

**Como testar:**
```bat
.venv\Scripts\python -m pytest
.venv\Scripts\python -m uvicorn app.main:app --port 8765 --reload
# abrir http://127.0.0.1:8765/ (senha padrão: lavie123) e navegar até /sistema/componentes
```

### Parte 4 — Cadastros

**O que foi feito:**
- Estabelecido padrão repetível (`app/services/<dominio>.py` com modelos Pydantic `*Entrada` + `app/services/_validacao.py`, `app/routes/<dominio>.py` finos com HTMX/422/toasts/eventos `atualizarLista`, e `app/templates/<dominio>/` com `lista.html`, `_tabela.html`, `_linhas.html`, `_form.html`, `_detalhe.html`).
- **Produtos (`/produtos`):** busca por código/nome/inspiração via `norm()`, filtros gênero/situação/estoque baixo, destaque visual de estoque baixo e negativo, margem %, formulário com bloco recolhível de dados fiscais e saldo inicial via movimento `SALDO_INICIAL`, ações editar/duplicar/ativar-desativar/excluir (bloqueado com vendas), detalhe em offcanvas e **Reajuste em massa** (% ou R$, preço/custo/ambos, prévia sem gravação + aplicação em transação com `ROUND_HALF_UP`).
- **Estoque (`/estoque`):** KPIs no topo (total de itens, produtos com estoque baixo/negativos, valor a custo), entrada em lote multi-linha com autocomplete de produto em uma transação, ajuste manual (± com observação obrigatória), histórico com filtros (produto/motivo/período) e exclusão restrita a `ENTRADA`/`AJUSTE` via trigger (zero `UPDATE` direto em `produtos.estoque`).
- **Clientes (`/clientes`):** rolagem infinita com agregados SQL (nº pedidos, total gasto, última compra), busca por nome (sem acentos)/telefone/CPF, máscaras declarativas (`app/static/js/componentes/mascaras.js`), validação de CPF, aviso de possível duplicado (sem bloqueio), detalhe offcanvas com histórico de compras, status derivado, ticket médio e frequência; exclusão bloqueada por FK com mensagem amigável.
- **Vendedores (`/vendedores`):** vendas e total vendido no mês atual, comissão padrão (`%`), ativar/desativar, bloqueio de exclusão com vendas/comissões, aba/link reservado para Comissões (Parte 8).
- **Fornecedores (`/fornecedores`):** nº despesas e total comprado via SQL, ativar/desativar, bloqueio de exclusão com despesas ou custos fixos, detalhe offcanvas com despesas do fornecedor em rolagem infinita (somente leitura).
- **Cadastros financeiros:** Contas bancárias (`/financeiro/contas` — saldo inicial positivo/negativo e data), Cartões de crédito (`/financeiro/cartoes` — fechamento, vencimento e conta de pagamento) e Categorias de despesa (`/financeiro/categorias`), interligados por abas + atalho `/cadastros/financeiros`.
- **Autocomplete compartilhado (`app/routes/busca.py`):** `GET /busca/produtos`, `/busca/clientes`, `/busca/fornecedores`, `/busca/vendedores` (máx. 10 itens via `norm()`, suporte a `permitir_criar=1`).
- **Qualidade e testes:** criadas suítes `tests/test_produtos_estoque.py`, `tests/test_cadastros_pessoas_fin.py` e `tests/test_rotas_cadastros.py` (107 testes passando; grep confirmando zero alteração direta em `produtos.estoque`; todos os arquivos abaixo de 400 linhas; validado visualmente no navegador com `dados_dev/lavie.db` em modo escuro e claro com 0 erros de console).

**Como testar:**
```bat
.venv\Scripts\python -m pytest
.venv\Scripts\python -m uvicorn app.main:app --port 8765 --reload
# abrir http://127.0.0.1:8765/produtos, /estoque, /clientes, /vendedores, /fornecedores, /financeiro/contas, /financeiro/cartoes e /financeiro/categorias
```

### Parte 5 — Vendas: núcleo de negócio + PDV ágil

**O que foi feito:**
- **Serviço de parcelas (`app/services/parcelas.py`):** `gerar_parcelas` (com `ratear()` e `add_meses()`, mínimo 1 parcela mesmo para total zero), `validar_parcelas` (exige soma exata informando diferença em `brl()`), `marcar_paga`, `estornar_pagamento` (bloqueia `CANCELADO`), `pagar_em_lote` atômico, `montar_descricao_parcela` (`"PED-0910 · Fulano · 2/3"` / `"NY Perfumes · Insumos · 2/6"`) e `status_pagamento_exibicao`.
- **Serviço de vendas (`app/services/vendas.py`, `_vendas_modelos.py`, `_vendas_aux.py`):** `calcular_totais` como fonte única da verdade (desconto por item R$/%, desconto geral R$/%, frete), `criar_venda` transacional (resolução de cliente `[DECISÃO 7]`, numeração sequencial monotônica via `config.proximo_numero_pedido`, hora de Brasília, snapshots de `produto_nome`/`custo_unit_cent`, herança de comissão do vendedor, pagamento flexível e regra `"Recebido agora"`, baixas via `movimentos_estoque`), `obter_venda_detalhada` (com `vw_situacao_venda`) e ciclo de vida completo (`editar_venda`, `alternar_entrega`, `cancelar_venda`, `reverter_cancelamento`, `excluir_venda`).
- **Migração `migrations/0002_trigger_mov_update_fk_set_null.sql`:** ajusta `trg_mov_update` para permitir exclusivamente o `ON DELETE SET NULL` de `movimentos_estoque.venda_id` durante `excluir_venda`.
- **Rotas do PDV e Recibo (`app/routes/pdv.py`, `_pdv_parse.py`, `app/routes/pedidos.py`):** `GET /pdv`, `GET /pdv/produtos.json`, `POST /pdv/calcular` (parcial HTML com resumo + parcelas + validação em tempo real), `POST /pdv/finalizar` (modal pós-venda em 200 ou erro inline 422 mantendo o carrinho) e `GET /pedidos/{id}/recibo`.
- **Interface do PDV e Recibo (`app/templates/pdv/`, `app/templates/pedidos/recibo.html`, `app/static/js/componentes/pdv.js`, `app/static/css/pdv.css`, `app/static/css/recibo.css`):** layout em 2 colunas com busca instantânea sem acentos (`F4`, setas + `Enter`, `Esc`), carrinho com aviso de estoque ≤ 0, autocomplete de cliente com criação automática, sidebar fixa de pagamento com `"Recebido agora"` padrão `[DECISÃO 4]`, editor flexível de parcelas com validação em tempo real, atalho `F2` para finalizar, modal pós-venda e recibo imprimível limpo em folha única A4 ou cupom 80mm.
- **Testes e validação:** criadas suítes `tests/test_parcelas.py` e `tests/test_vendas_pdv.py` (123 testes passando; todos os arquivos abaixo de 400 linhas e `services/vendas.py` com 326 linhas; validado visualmente e por teclado no navegador em modo claro/escuro e recibo A4/80mm com 0 erros de console).

**Como testar:**
```bat
.venv\Scripts\python -m pytest
.venv\Scripts\python -m uvicorn app.main:app --port 8765 --reload
# abrir http://127.0.0.1:8765/pdv, usar F4 para buscar produto, testar pagamento flexível, finalizar com F2 e imprimir o recibo
```

### Parte 6 — Central de pedidos

**O que foi feito:**
- **Serviço de vendas (`app/services/vendas.py`, `_vendas_consulta.py`, `_vendas_aux.py`, `_vendas_modelos.py`):** implementados `listar_vendas` (filtros combinados sem acentos via `norm()` por nº `PED-xxxx`/dígitos, cliente cadastrado/avulso, vendedor, nome/código de produto, período, `status_pagamento` incluindo `ATRASADO`, `status_entrega` e vendedor; sem N+1 usando carga em lote dos itens da página; resumo consolidado com comissões excluindo frete `[DECISÃO 1]` e tratamento transparente de canceladas), `obter_linha_venda`, `atualizar_venda` (`VendaEdicaoEntrada`, com bloqueio claro em fechamento de comissão permitindo apenas observações e entrega, ajuste de estoque por diferença e preservação de parcelas pagas), `cancelar_venda` (estorna estoque, volta entrega para `A_ENTREGAR` e cancela parcelas), `reverter_cancelamento`, `excluir_venda(db, venda_id, confirmacao_numero)` (confirmação obrigatória do número e estorno apenas se ativa) e `pagar_parcela_venda` / `estornar_parcela_venda` / `pagar_todas_parcelas_venda`.
- **Rotas da Central de Pedidos (`app/routes/pedidos.py`, `_pedidos_aux.py`, `_pdv_parse.py`, `app/routes/pdv.py`):** `GET /pedidos`, `GET /pedidos/linhas` (rolagem infinita), `GET /pedidos/{id}` (offcanvas), `POST /pedidos/{id}/entrega`, `POST /pedidos/{id}/parcelas/{parcela_id}/pagar` e `.../estornar` (atualizando offcanvas + linha na tabela via HTMX OOB sem recarregar a página), `POST /pedidos/{id}/pagar-tudo`, `GET/POST /pedidos/{id}/editar`, `POST /pedidos/{id}/cancelar`, `POST /pedidos/{id}/reverter` e `POST /pedidos/{id}/excluir`.
- **Templates parciais (< 230 linhas cada) e JS (`app/templates/pedidos/`, `app/static/js/componentes/pedido_editar.js`, `app/static/js/app.js`, `app/static/css/app.css`):** `lista.html`, `_tabela.html` (cartões de totais filtrados + tabela compacta), `_linhas.html`, `_linha.html`, `_detalhe.html`, `_detalhe_parcelas.html`, `_editar_modal.html` e `_editar_pagamento.html` (reutilizando `POST /pdv/calcular`, com parcelas pagas travadas em modo leitura e edição de pendentes).
- **Testes e validação:** criada suíte `tests/test_pedidos.py` cobrindo filtros combinados, totais sem frete e canceladas, edição (diferença de estoque, parcelas pagas/pendentes, bloqueio de comissão), cancelamento/reversão, exclusão com confirmação, fluxo derivado de status e todas as rotas HTTP/HTMX (128 testes passando; todos os arquivos do projeto abaixo de 400 linhas; validado visualmente e interativamente no navegador com os 844 pedidos migrados em modo claro/escuro, rolagem infinita, filtros, offcanvas, parcelas, edição, cancelamento/reversão e confirmação de exclusão, com 0 erros de console e 0 requisições externas).

**Como testar:**
```bat
.venv\Scripts\python -m pytest
.venv\Scripts\python -m uvicorn app.main:app --port 8765 --reload
# abrir http://127.0.0.1:8765/pedidos, testar busca/filtros, rolagem infinita, entrega, offcanvas, parcelas, edição, cancelamento/reversão e exclusão
```

### Parte 7 — Despesas e custos fixos

**O que foi feito:**
- **Cartões (`app/services/cartoes.py`):** `primeiro_vencimento_cartao(data_compra, dia_fechamento, dia_vencimento)` (função pura, PROJETO §8.7: antes do fechamento → fatura do mês; no dia ou depois → mês seguinte; vencimento estritamente posterior ao fechamento; dias 29/30/31 ajustados) e `sugerir_primeiro_vencimento(db, data_compra, cartao_id)` para o formulário.
- **Fornecedores:** `resolver_fornecedor(db, id, nome)` cria o fornecedor na hora, reaproveitando nome igual por `norm()`.
- **Custos fixos (`app/services/custos_fixos.py` + `_custos_fixos_modelos.py`):** CRUD (`listar` com total mensal ativo e última competência gerada, `criar`, `atualizar`, `alternar_ativo`, `excluir`), `gerar_custos_fixos(db, ate_competencia)` idempotente (cria todas as competências faltantes respeitando `inicio`, `fim` e `ativo`, 1 parcela `PENDENTE` com dia ajustado ao fim do mês) e `projetar_custos_fixos(db, competencia)` (ocorrências virtuais para a Previsão da Parte 8). Conectado ao `lifespan` de `app/main.py` após as migrações (flag `GERAR_CUSTOS_FIXOS_INICIO`, desligado no pytest).
- **Despesas (`app/services/despesas.py`, `_despesas_aux.py`, `_despesas_consulta.py`, `_despesas_modelos.py`):** `listar_despesas` (filtros busca/período/status incluindo `ATRASADO`/categoria/tipo/fornecedor/cartão + resumo total/pago/aberto/atrasado a partir de `vw_situacao_despesa`), `criar_despesa` (Única, Parcelada com rateio ou parcelas customizadas validadas, Fixa = custo fixo + competência atual sem duplicar, 1º vencimento automático pelo cartão, "Já paga"), `atualizar_despesa` (preserva PAGAS, regenera PENDENTES para o saldo, bloqueia redução abaixo do pago, bloqueia valor/vendedor em `COMISSAO`), `excluir_despesa` (em `COMISSAO` exclui o fechamento e solta as vendas), pagamento/estorno por parcela, `pagar_todas_parcelas_despesa`, `pagar_despesas_em_lote` e `excluir_despesas_em_lote` (recusa `COMISSAO`), cada um em uma transação.
- **Rotas e telas:** `/despesas` (`app/routes/despesas.py`, `_despesas_aux.py`, `_despesas_form.py`; templates `lista.html`, `_tabela.html`, `_linhas.html`, `_linha.html`, `_form.html`, `_detalhe.html`, `_parcelas_editor.html`, `_vencimento_campo.html`; JS `componentes/despesas.js`) com filtros, cartões de resumo, rolagem infinita, seleção múltipla com barra flutuante (pagar com data/conta e excluir), modal com toggle Única/Parcelada/Fixa, autocomplete de fornecedor com "+ Criar", recálculo HTMX do 1º vencimento ao escolher cartão (`GET /despesas/sugerir-vencimento`), editor de parcelas calculado no servidor (`POST /despesas/calcular-parcelas`) e painel lateral com Pagar/Estornar por parcela. `/custos-fixos` (`app/routes/custos_fixos.py`; templates `lista.html`, `_tabela.html`, `_form.html`) com total mensal ativo, ativo/inativo, CRUD e botão "Gerar pendências do mês".
- **Testes:** `tests/test_cartoes.py`, `tests/test_custos_fixos.py` e `tests/test_despesas.py` (146 testes passando no total; nenhum arquivo acima de 400 linhas).

**Verificação no banco migrado (cópia de `dados_dev/lavie.db`):** 489 despesas (428 únicas, 8 parceladas, 16 fixas, 37 comissões), A pagar `R$ 2.687,47` (igual ao relatório da migração); 4 custos fixos ativos (MEI, CAPCUT, Recarga Vivo, NuvemShop) somando `R$ 242,90`/mês; `gerar_custos_fixos()` executado duas vezes gerou 0 (nada duplicado); todas as rotas da parte responderam 200.

**Como testar:**
```bat
.venv\Scripts\python -m pytest
.venv\Scripts\python -m uvicorn app.main:app --port 8765 --reload
# abrir http://127.0.0.1:8765/despesas e /custos-fixos
```

### Parte 8 — Financeiro e comissões

**O que foi feito:**
- **Serviço Financeiro (`app/services/financeiro.py`, `_financeiro_modelos.py`, `_financeiro_parcelas.py`, `_financeiro_fluxo.py`, `_financeiro_previsao.py`, `_financeiro_contas.py`):** todas as visões construídas diretamente sobre `parcelas` (sem duplicação):
  - `contas_a_receber` e `contas_a_pagar`: filtros (`ABERTAS`, `ATRASADAS`, `PAGAS`, `TODAS`, período por vencimento, busca via `norm()`, conta, cartão), sempre excluindo `CANCELADO`, com 4 cartões de resumo (total vencido, próximos 7 dias, em aberto no período, pago/recebido no período).
  - `fluxo_de_caixa`: visão Realizado (parcelas `PAGO` por `pago_em` com saldo anterior, entradas, saídas, saldo do período e saldo acumulado linha a linha e dia a dia) e visão Previsto (`PENDENTE` por `vencimento`).
  - `previsao_mensal`: bloco destacado *Vencidas*, resumo dos próximos 7 dias, agrupamento mensal `YYYY-MM` combinando parcelas pendentes reais + projeções virtuais via `custos_fixos.projetar_custos_fixos()` (badge `"Previsto · Custo fixo"`, sem duplicar competências já geradas) e comparação direta `Entradas previstas × Saídas previstas = Saldo projetado`.
  - `resumo_contas_bancarias` e `extrato_conta`: saldo atual conforme PROJETO §8.9 (`saldo_inicial + entradas pagas − saídas pagas`, respeitando `saldo_inicial_em`) e extrato cronológico com saldo acumulado.
  - `faturas_cartao` e `pagar_fatura`: agrupamento por data de vencimento e quitação atômica das parcelas pendentes da fatura usando `conta_id` ou `cartao.conta_pagamento_id`.
- **Serviço de Comissões (`app/services/comissoes.py`, `_comissoes_consulta.py`):**
  - Base `subtotal_cent - desconto_cent` (excluindo frete, `[DECISÃO 1]`) e elegibilidade somente após quitação completa (`vw_situacao_venda.status_pagamento = 'PAGO'` e `MAX(parcelas.pago_em) <= último dia da competência`, `[DECISÃO 2]`).
  - `resumo_vendedores_competencia`, `previa_comissao` (vendas elegíveis + bloco informativo separado de vendas do mês aguardando pagamento), `fechar_comissao` transacional (cria `FechamentoComissao` + `Despesa(tipo='COMISSAO', categoria='Comissões')` + 1 `Parcela` PENDENTE e vincula `vendas.fechamento_comissao_id`; bloqueia fechamento zerado ou sem novas vendas), `reabrir_comissao` (exige confirmação forte se a despesa já foi paga; remove despesa/parcela e libera vendas) e `listar_fechamentos`.
- **Rotas, JS e templates:**
  - `/financeiro/pagar`, `/financeiro/receber` (pagamento individual em modal, pagamento em lote com barra flutuante via `financeiro_parcelas.js`, estorno e rolagem infinita), `/financeiro/fluxo`, `/financeiro/previsao` (adicionada à sidebar), `/financeiro/contas` (saldo atual na listagem + extrato cronológico no offcanvas e página dedicada `/financeiro/contas/{id}/extrato`), `/financeiro/cartoes` (total em aberto + faturas em `/financeiro/cartoes/{id}/faturas` e modal *Pagar fatura*).
  - `/comissoes` (seletor mês/ano, tabela por vendedor, modal *Ver prévia / Fechar*, aba *Histórico de fechamentos* com *Reabrir* simples/forte) e links conectados na tela de Vendedores (`/vendedores`).
- **Testes e validação:** criadas suítes `tests/test_financeiro.py` e `tests/test_comissoes.py` (**156 testes passando**, todos os arquivos abaixo de 400 linhas). Validado visualmente no navegador em modo claro e escuro contra `dados_dev/lavie.db` (0 erros de console, 0 requisições externas) e ponta a ponta contra cópia do banco migrado:
  - A pagar em aberto: 40 parcelas = `R$ 2.687,47` (vencido `R$ 1.399,98`, próx. 7 dias `R$ 80,47`) · A receber em aberto: 14 parcelas = `R$ 2.067,00`.
  - Previsão mensal: 21 vencidas + `R$ 1.457,40` em custos fixos virtuais projetados (6 × `R$ 242,90`).
  - Cartão `ITAÚ - Larissa Ramos`: 29 faturas, `R$ 1.884,57` em aberto.
  - Comissões `2026-11`: fechamento (`Raphael Barbeiro`, 2 vendas, `R$ 50,94`) e reabertura executados ponta a ponta restaurando o estado exato.

**Como testar:**
```bat
.venv\Scripts\python -m pytest
.venv\Scripts\python -m uvicorn app.main:app --port 8765 --reload
# abrir /financeiro/pagar, /financeiro/receber, /financeiro/fluxo, /financeiro/previsao, /financeiro/contas, /financeiro/cartoes e /comissoes
```

### Parte 9 — Dashboard executivo

**O que foi feito:**
- **Serviço do Dashboard (`app/services/dashboard.py`, `_dashboard_periodo.py`, `_dashboard_vendas.py`, `_dashboard_despesas.py`, `_dashboard_resultado.py`):**
  - `resolver_periodo(preset, inicio=None, fim=None)` com os 7 presets (`mes_atual`, `mes_anterior`, `ultimos_30d`, `trimestre`, `ano_atual`, `tudo`, `personalizado`) e cálculo automático do período anterior equivalente de mesma duração; `granularidade_eixo(d_ini, d_fim)` (≤ 45d diário `dd/mm`, 46–180d semanal `Sem NN`, > 180d mensal `mm/aaaa`).
  - `kpis_gerais`: receitas/entradas, despesas/saídas, lucro líquido, margem %, CMV e lucro bruto (em competência), variações vs período anterior (tratando divisão por zero como `None`), pendências globais (a receber/a pagar com vencidos) e estoque (`resumo_estoque`).
  - `serie_temporal`: buckets ordenados com séries de vendas, despesas, lucro e margem % nos dois regimes (Competência e Caixa).
  - `aba_vendas`: ticket médio (+ var), total de pedidos (+ var), distribuição por gênero (`Feminino`, `Masculino`, `Unissex`, `Não informado`), top 10 produtos por quantidade e por receita, top 5 vendedores, top 5 clientes e taxa de recompra (clientes únicos do período com ≥ 2 compras ativas no histórico total).
  - `aba_despesas`: total, pagas e pendentes (+ var), top 5 fornecedores, gastos por categoria, top 5 comissões, últimas 8 despesas lançadas e próximos 8 vencimentos pendentes (destacando atrasados e dias de atraso).
  - `aba_resultado`: resumo DRE simplificado, ponto de equilíbrio (`max(0, despesas − faturamento)`), lucro médio por pedido, fluxo diário médio e análise Pareto (80/20) com `% individual`, `% acumulado` (fechando em `100,0%` no último item) e classe ABC.
- **Rotas (`app/routes/dashboard.py`):** `GET /` (página completa aceitando `preset`, `inicio`, `fim`, `regime`, `aba`) e `GET /dashboard/conteudo` (parcial HTMX com header `HX-Push-Url` mantendo a URL de `/` sincronizada).
- **Frontend (`app/templates/dashboard/`, `app/static/css/dashboard.css`, `app/static/js/componentes/graficos.js`):**
  - Barra de topo com botões rápidos de período, seletor personalizado (`inicio`/`fim`) e alternador `Competência | Caixa` com tooltip explicativo.
  - 4 cartões KPI principais (Vendas/Entradas, Despesas/Saídas, Resultado Líquido & Margem — clicáveis para alternar a aba — e Pendências & Estoque com atalhos diretos para Contas a Receber, Contas a Pagar e Estoque).
  - 3 abas (`Vendas`, `Despesas`, `Resultado`) com gráficos Chart.js locais (`app/static/vendor/chartjs/chart.umd.min.js`), dados embutidos em `<script id="dashboard-graficos-dados" type="application/json">`, ciclo de vida seguro em `htmx:beforeSwap`/`htmx:afterSwap` e re-renderização automática no evento `lavie:tema-alterado`.
- **Testes, desempenho e validação:**
  - Criada suíte `tests/test_dashboard.py` cobrindo presets/granularidades, competência vs caixa, exclusão de vendas canceladas em todas as métricas/rankings/CMV/Pareto, divisão por zero na comparação anterior, taxa de recompra, ponto de equilíbrio, Pareto fechando em 100%, conciliação 100% com Pedidos/Despesas/Financeiro/Estoque e todas as rotas/presets/regimes/abas (**162 testes passando**, todos os arquivos ≤ 400 linhas).
  - Benchmark contra o banco migrado real (`dados_dev/lavie.db`, 2018–2026): **6 ms a 25 ms** (muito abaixo do limite de 300 ms), com conciliação exata ao centavo em `mes_atual`, `ano_atual` e `tudo` (Competência: `R$ 59.321,84` − `R$ 45.841,01` = `R$ 13.480,83`; Caixa: `R$ 57.254,84` − `R$ 43.153,54` = `R$ 14.101,30`).
  - Validado visual e interativamente no navegador em 1366×800 nos modos claro e escuro (períodos, regimes, todas as 3 abas e todos os gráficos Chart.js): **0 erros de console** e **0 requisições externas**.

**Como testar:**
```bat
.venv\Scripts\python -m pytest
.venv\Scripts\python -m uvicorn app.main:app --port 8765 --reload
# abrir http://127.0.0.1:8765/ e testar presets de período, Competência/Caixa, as 3 abas e modo escuro
```

### Parte 10 — Launcher desktop e sincronização segura via Google Drive

**O que foi feito:**
- **Motor de sincronização (`app/sync.py`, `_sync_core.py`, `_sync_trava.py`, `_sync_manager.py`):**
  - `ler_sync_seq` e `ler_metadados_sync` em modo somente leitura (`?mode=ro`).
  - `gerar_snapshot_consistente` usando exclusivamente `sqlite3.Connection.backup()`, aplicando `PRAGMA journal_mode=DELETE` (arquivo único, sem `-wal`/`-shm`) e validando `PRAGMA quick_check`.
  - `baixar_do_drive` comparando `sync_seq` do Drive vs local (`BAIXADO` com backup local prévio, `ATUALIZADO`, ou `CONFLITO_LOCAL_MAIS_NOVO` com metadados completos de ambas versões sem sobrescrever) + `resolver_conflito` salvando sempre a versão descartada em `backups/conflito_*.db`.
  - `enviar_para_drive`: incrementa `config.sync_seq`, grava `sync_ultima_maquina` e `sync_ultimo_envio`, faz troca atômica `lavie.db.tmp` → `lavie.db`, cria backup diário `backups/lavie_AAAA-MM-DD.db` com rotação mantendo os últimos 30 arquivos (preservando `conflito_*.db`), atualiza heartbeat de `lavie.lock` e degrada com segurança para `PENDENTE_ENVIO` se a pasta do Drive estiver indisponível.
  - Trava `lavie.lock` (`verificar_trava`, `adquirir_trava`, `atualizar_heartbeat`, `liberar_trava`): ativa se outra máquina enviou heartbeat há menos de 5 min ou se a mesma máquina tiver PID vivo (via Win32 `OpenProcess`/`GetExitCodeProcess`); só é removida pela própria máquina.
  - `SyncManager` em segundo plano (`MODO=prod`): ligado ao evento `after_commit` do SQLAlchemy em `app/db.py`, com debounce de 15s, heartbeat de 60s, `sincronizar_agora()` protegido por `threading.Lock` e `encerrar()` no shutdown do FastAPI (envio final se sujo + remoção da trava).
- **Indicador na interface e encerramento limpo (`app/routes/sistema.py`, `_sistema_demo.py`, `app/templates/sistema/_sync_status.html`, `app/templates/base.html`, `app/main.py`):**
  - Barra superior carrega `#indicador-sync` via HTMX (`hx-get="/sistema/sync/status" hx-trigger="load, every 30s" hx-disinherit="hx-indicator"`): badge cinza `Modo Dev (local)` em dev; pílula clicável (🟢 `Sincronizado HH:MM`, 🟡 `Salvando no Drive...`, 🔴 `Pendente (Drive indisponível)`) com detalhes da última sincronização e botão `Sincronizar agora` (`POST /sistema/sync/agora`) em prod.
  - Endpoint interno `POST /sistema/encerrar` protegido por header `X-Launcher-Token` (`hmac.compare_digest`), que dispara `sync_manager.encerrar()` e encerra o Uvicorn de forma limpa via `server.should_exit = True`.
- **Launcher e scripts de conveniência (`launcher.pyw`, `app/_launcher_dialogos.py`, `atualizar.bat`, `scripts/criar_atalho.py`):**
  - `launcher.pyw` sem janela preta (`CREATE_NO_WINDOW`), lê `.env`, executa verificações do Drive/trava/conflito com diálogos `tkinter` claros, sobe Uvicorn com `LAVIE_DB_PATH` local (`%LOCALAPPDATA%\LaVie\trabalho\lavie.db`) e `LAUNCHER_TOKEN`, aguarda `/saude` (15s), abre Chrome (fallback Edge) em `--app` com perfil 100% local (`%LOCALAPPDATA%\LaVie\navegador`) e ao fechar chama `/sistema/encerrar` aguardando até 10s antes de recorrer a `terminate()`.
  - `atualizar.bat`: executa `git pull --ff-only`, detecta mudança em `requirements.txt` para rodar `pip install -r requirements.txt`, mostra resumo e pausa.
  - `scripts/criar_atalho.py`: cria o atalho `"La Vie en Parfum"` na Área de Trabalho apontando para `.venv\Scripts\pythonw.exe launcher.pyw` com ícone `app\static\img\icone.ico` via PowerShell `WScript.Shell`.
- **Testes e validação:**
  - Criadas suítes `tests/test_sync.py` e `tests/test_launcher_sync.py` cobrindo snapshot WAL→DELETE, fluxo completo entre dois PCs simulados (venda + despesa), conflito sem sobrescrita + backup descartado, rotação de 30 backups diários, trava ativa/expirada/PID/dono, Drive offline, `SyncManager` (`after_commit`, debounce, encerramento), rotas HTTP + token, criação real do `.lnk` e ciclo E2E de subprocesso Uvicorn em `MODO=prod` com escrita HTTP real + encerramento limpo com código 0 e zero lixo no Drive (**170 testes passando**, nenhum arquivo > 400 linhas).
  - Validado visualmente no navegador (`MODO=prod`, modo claro e escuro): pílula `Sincronizado`, mini menu com detalhes, botão `Sincronizar agora` com toast e atualização para `v1`/`HH:MM`, **0 erros de console** e **0 requisições externas**.

**Como testar:**
```bat
.venv\Scripts\python -m pytest
.venv\Scripts\python scripts\criar_atalho.py
# Em seguida, dar duplo clique no atalho "La Vie en Parfum" na Área de Trabalho
```

### Parte 11 — Configurações, integridade, revisão final e guia de virada

**O que foi feito:**
- **Configurações (`/config` — `app/services/config_service.py`, `app/routes/config.py`, `app/templates/config/`):**
  - **Geral:** edição de nome da empresa, comissão padrão (`%`) e estoque mínimo padrão (conectado também ao formulário de novo produto `/produtos/novo`), além da exibição somente leitura do próximo número de pedido (`PED-XXXX`).
  - **Segurança:** alteração de senha exigindo senha atual + nova senha + confirmação, com geração de novo hash `scrypt` e opção de encerrar a sessão imediatamente (`HX-Redirect: /login`).
  - **Dados & Backups:** exibição do caminho e tamanho do banco atual, pasta do Drive (em produção) e pasta `backups/`, listagem dos últimos backups com data e tamanho, botão **Fazer backup manual agora** (usando `gerar_snapshot_consistente` + troca atômica) e botão **Baixar cópia do banco (.db)** (snapshot consistente temporário limpo automaticamente após o download via `BackgroundTask`).
- **Verificação de integridade (`app/services/integridade.py`, `scripts/verificar_integridade.py`, `GET /sistema/integridade`, `app/templates/sistema/integridade.html` + `_integridade_conteudo.html`):**
  - Execução estritamente somente leitura (`?mode=ro`) das 7 invariantes de `PROJETO §7`: `PRAGMA integrity_check == "ok"`, `PRAGMA foreign_key_check` vazio, reconciliação de estoque (`produtos.estoque == Σ movimentos`), totais de vendas vs parcelas (`≥ 1` e soma exata), totais de despesas vs parcelas (`≥ 1` e soma exata), consistência de parcelas canceladas vs vendas ativas/canceladas e `config.proximo_numero_pedido > MAX(vendas.numero)`, além de contagens gerais, tamanho do arquivo, versão do schema/Python/SQLite e últimas 50 linhas de `lavie.log`.
  - Tela `/sistema/integridade` com semáforo verde/vermelho por verificação e botão **Executar verificação agora** via HTMX; CLI `scripts/verificar_integridade.py` retornando exit code `0` (tudo ok) ou `1` (alguma falha).
- **Auditoria de conformidade contra `PROJETO.md`:**
  - Zero arquivos `.py`, `.pyw`, `.html`, `.js` ou `.css` (fora `vendor/`) acima de 400 linhas (verificado também por teste automatizado cobrindo `app/`, `scripts/`, `tests/` e `launcher.pyw`).
  - Zero uso de `float` para dinheiro (apenas percentuais, taxas/gráficos e tempos).
  - Zero `UPDATE produtos SET estoque` fora dos triggers SQL.
  - Zero URLs externas (`http://`/`https://`) nos templates (100% offline-first).
  - Zero itens do menu apontando para "Em construção" (garantido em `tests/test_interface.py`).
  - Correção em `app/migrar.py` (`_fazer_backup` agora fecha explicitamente `backup_conn`) e validação 7/7 verde de `scripts/verificar_integridade.py` no banco real migrado `dados_dev/lavie.db`.
- **Testes e validação:**
  - Criadas suítes `tests/test_config.py`, `tests/test_integridade_servico.py` e `tests/test_fluxo_completo.py` (dia real ponta a ponta: produto → estoque → venda PDV parcelada com desconto e frete → 1ª parcela sem liberar comissão → última parcela → entrega → fechamento de comissão sem frete → despesa no cartão → pagamento da fatura → dashboard Competência/Caixa → `verificar_integridade()` 100% verde).
  - Toda a suíte `pytest` verde (**178 testes passando**) e telas `/config` e `/sistema/integridade` validadas visualmente no navegador (1366×800, modos claro e escuro, 0 erros de console e 0 requisições externas).
- **Documentação final:**
  - Criado `README.md` na raiz do projeto (visão geral, requisitos, instalação em 3 passos, uso diário e atualização via GitHub).
  - Criado `docs/VIRADA.md` com o checklist passo a passo em português simples para a virada definitiva v1 → v2.

**Como testar:**
```bat
.venv\Scripts\python -m pytest
.venv\Scripts\python scripts\verificar_integridade.py --banco dados_dev\lavie.db
.venv\Scripts\python -m uvicorn app.main:app --port 8765 --reload
# abrir http://127.0.0.1:8765/config e http://127.0.0.1:8765/sistema/integridade
```
