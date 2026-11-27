# PROGRESSO — ERP La Vie en Parfum v2

## Status das partes

| Parte | Título | Status | Data |
|---|---|---|---|
| 1 | Fundação técnica | ✅ concluída | 2026-11-26 |
| 2 | Migração dos dados legados | ✅ concluída | 2026-11-26 |
| 3 | Interface base + login | ✅ concluída | 2026-11-26 |
| 4 | Cadastros | ✅ concluída | 2026-11-26 |
| 5 | Vendas: núcleo + PDV | ⏳ | |
| 6 | Central de pedidos | ⏳ | |
| 7 | Despesas + custos fixos | ⏳ | |
| 8 | Financeiro + comissões | ⏳ | |
| 9 | Dashboard | ⏳ | |
| 10 | Launcher + sincronização Google Drive | ⏳ | |
| 11 | Configurações, integridade e virada | ⏳ | |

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

---

## Pendências / ideias para depois

- Na execução do `pytest`, o Starlette 1.10 emite `StarletteDeprecationWarning` sugerindo `httpx2` em vez de `httpx`; mantido `httpx` conforme a Stack definida em `PROJETO.md §3` (avaliar apenas se o usuário aprovar troca futura).
- `cartoes_credito.dia_fechamento` e `dia_vencimento` foram migrados como `NULL` e deverão ser configurados pelo usuário após a Parte 4.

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
