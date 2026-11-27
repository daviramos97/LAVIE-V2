# PROJETO.md — Constituição do ERP La Vie en Parfum (v2)

> **Documento-mestre.** Todo agente que trabalhar neste repositório DEVE ler este arquivo inteiro antes de escrever qualquer código.
> Em conflito entre este documento e qualquer outra fonte (código legado, hábito, "boas práticas" genéricas), **este documento vence**.
> Alterações aqui só com aprovação do usuário, registradas em `docs/PROGRESSO.md`.

---

## 1. Contexto

- **Empresa:** La Vie en Parfum — fábrica/perfumaria de perfumes sob encomenda (fragrâncias "inspiradas em"). Vende direto (vendedores comissionados), pela Shopee e por loja online.
- **Usuários:** 1 pessoa (o dono), às vezes alguém da família. Uso em **2 computadores Windows, nunca ao mesmo tempo**.
- **Execução:** 100% local (`127.0.0.1`), aberto como "aplicativo" (janela do Chrome/Edge em modo `--app`). Os **dados** viajam entre PCs pelo **Google Drive**; o **código** pelo **GitHub**.
- **Legado:** existe um sistema v1 funcional, porém "remendado", em `G:\Meu Drive\SISTEMA LAVIE`. Ele é **referência de funcionalidades e de visual — nunca de código**. O banco legado (`sistema.db`) será migrado para o schema novo (Parte 2).
- **Volume:** ~200 produtos, ~350 clientes, ~850 vendas, ~500 despesas, crescimento lento. **Desempenho nunca é desculpa para complexidade.**

---

## 2. Princípios (inegociáveis)

1. **Simples > esperto.** Menos arquivos, menos dependências, menos abstrações. Nada de padrões "enterprise" (repositórios genéricos, injeção de dependência elaborada, CQRS, event bus...).
2. **Uma fonte da verdade para cada dado.** Nada derivado é gravado em dois lugares:
   - status de pagamento de venda/despesa = **derivado das parcelas** (view SQL);
   - estoque = **soma dos movimentos** (`produtos.estoque` é um cache mantido **exclusivamente por trigger**);
   - textos como "Venda PED-0910 - Fulano (Parc. 2/3)" são **montados na exibição**, nunca gravados.
3. **O banco protege a integridade:** FKs, CHECKs, UNIQUEs e triggers. O código Python não é a única barreira.
4. **Toda regra de negócio mora em `app/services/`.** Rotas são finas (recebem → chamam service → renderizam). Templates só exibem. **JavaScript nunca calcula dinheiro.**
5. **Toda operação que altera mais de uma tabela roda em UMA transação** (tudo ou nada).
6. **Dinheiro = inteiro em centavos** (colunas `*_cent`). Nunca `float` para dinheiro. Conversão só nas bordas (formulário → `para_centavos()`, exibição → filtro `brl`).
7. **Datas = texto ISO**, horário de Brasília (`America/Sao_Paulo`), sem fuso gravado:
   `YYYY-MM-DD` (datas), `YYYY-MM-DD HH:MM:SS` (momentos), `YYYY-MM` (competência).
8. **Arquivos pequenos:** alvo < 300 linhas, teto 400. Templates divididos em parciais.
9. **Offline-first:** nenhum CDN em tempo de execução. Todas as bibliotecas de front em `app/static/vendor/`.
10. **Código em português**, `snake_case`, sem acentos em identificadores. Interface 100% PT-BR.
11. **Sem scripts soltos na raiz.** Utilitários vão em `scripts/` com docstring explicando propósito e uso. Experimentos descartáveis não são commitados.

---

## 3. Stack

| Camada | Escolha | Observação |
|---|---|---|
| Linguagem | Python 3.12+ | |
| Web | FastAPI + Uvicorn | |
| ORM | SQLAlchemy 2.0 (estilo tipado `Mapped[...]`) | sessão síncrona |
| Validação | Pydantic v2 | inclusive formulários (`Annotated[Modelo, Form()]`) |
| Templates | Jinja2 | |
| Interatividade | **HTMX 2** + **Alpine.js 3** | HTMX: servidor ↔ tela (HTML parcial). Alpine: estado local (carrinho, modais, máscaras) |
| CSS | Bootstrap 5.3 + `app/static/css/app.css` (tokens da marca) | sem build step |
| Ícones | Bootstrap Icons | local |
| Gráficos | Chart.js 4 | local |
| Banco | SQLite 3 (arquivo único) | migrações SQL numeradas + `PRAGMA user_version` |
| Testes | pytest + httpx (`TestClient`) | |
| Outros | python-dotenv, itsdangerous (sessão), tzdata (fuso no Windows) | só isso |

**Proibido sem aprovação explícita do usuário:** Node/npm, React/Vue/Svelte, Tailwind com build, Alembic, Celery, Redis, Docker, PostgreSQL, Electron, SweetAlert, html2pdf, jQuery.

---

## 4. Estrutura de pastas

```
V:\LAVIE V2\
├─ app\
│  ├─ main.py            # cria o FastAPI, lifespan (migrações + custos fixos), middlewares, routers
│  ├─ config.py          # Settings lidas do .env
│  ├─ db.py              # engine, pragmas, função SQL norm(), SessionLocal, get_db, transacao()
│  ├─ migrar.py          # runner de migrações (PRAGMA user_version)
│  ├─ models.py          # ORM — espelha EXATAMENTE o schema SQL
│  ├─ enums.py           # StrEnums + rótulos PT-BR
│  ├─ erros.py           # RegraNegocioError, NaoEncontradoError
│  ├─ web.py             # helpers: templates, render(), eh_htmx(), toast()
│  ├─ sync.py            # (Parte 10) sincronização com o Google Drive
│  ├─ util\              # dinheiro.py, datas.py, texto.py
│  ├─ services\          # TODA regra de negócio (1 arquivo por domínio)
│  ├─ routes\            # 1 router por módulo, finos
│  ├─ templates\
│  │  ├─ base.html, _macros.html
│  │  ├─ componentes\    # modal, confirmacao, toast, filtros, badge...
│  │  └─ <modulo>\       # pagina.html + _parciais.html
│  └─ static\
│     ├─ css\app.css
│     ├─ js\app.js       # pequeno: config HTMX, toasts, tema
│     ├─ js\componentes\ # componentes Alpine (campoDinheiro, pdv, parcelas...)
│     ├─ img\            # logo.png, icone.png, icone.ico
│     └─ vendor\         # bootstrap, bootstrap-icons, htmx, alpine, chart.js, fonte Inter
├─ migrations\           # 0001_schema_inicial.sql, 0002_..., (nunca editar uma já aplicada)
├─ scripts\              # migrar_legado.py, verificar_integridade.py, criar_atalho.py
├─ tests\
├─ docs\                 # PROJETO.md, PROGRESSO.md, VIRADA.md
├─ launcher.pyw          # (Parte 10) abre o sistema como app + sincroniza
├─ setup.bat, atualizar.bat
├─ requirements.txt, .env.example, .gitignore, README.md
```

---

## 5. Camadas e regras de dependência

```
routes  ──►  services  ──►  models / db
   │             │
   └──► web      └──► util  (util pode ser usado por todos)
```

- `services` **nunca** importam `routes` nem `web`. Não conhecem HTTP.
- Assinatura típica: `def criar_venda(db: Session, dados: VendaEntrada) -> Venda`. O service valida, grava e confirma com `with transacao(db): ...`. Violação de regra → `raise RegraNegocioError("mensagem amigável em PT-BR")`.
- Rotas:
  - `GET /vendas` devolve a página completa; com header `HX-Request` devolve só a parcial.
  - `POST` de formulário: sucesso → parcial + header `HX-Trigger` com toast; `RegraNegocioError` → status 422 com o formulário re-renderizado mostrando o erro.
  - JSON só onde o Alpine precisar de dados (ex.: lista de produtos do PDV).
- Templates recebem dados prontos. **Nenhuma consulta ao banco dentro de template.**
- URLs em português: `/` (dashboard), `/pdv`, `/pedidos`, `/produtos`, `/estoque`, `/clientes`, `/vendedores`, `/fornecedores`, `/despesas`, `/custos-fixos`, `/financeiro/...`, `/comissoes`, `/config`, `/sistema/...`.

---

## 6. Convenções

### 6.1 Dinheiro — `app/util/dinheiro.py`
- `para_centavos(valor) -> int`: aceita `"1.234,56"`, `"1234.56"`, `"R$ 10"`, `10`, `Decimal`. Arredonda `ROUND_HALF_UP`. Vazio → erro claro.
- `brl(cent) -> "R$ 1.234,56"` (também filtro Jinja `|brl`).
- `ratear(total_cent, n) -> list[int]`: parcelas iguais (divisão inteira); **a última recebe a diferença**.
- `aplicar_percentual(valor_cent, pct: float) -> int`: `ROUND_HALF_UP`.

### 6.2 Datas — `app/util/datas.py`
- `agora() -> str` (`YYYY-MM-DD HH:MM:SS` em Brasília), `hoje() -> date`.
- `add_meses(data, n)`: **preserva o dia original**; se não existir no mês, usa o último dia (31/01 +1 → 28/02; +2 → 31/03). Sempre calculado a partir da data-base, nunca encadeado.
- `competencia(data) -> "YYYY-MM"`, `ultimo_dia_do_mes(ano, mes)`.
- Filtros Jinja: `|data` (dd/mm/aaaa), `|data_hora` (dd/mm/aaaa HH:MM), `|pedido` (PED-0001).

### 6.3 Texto — `app/util/texto.py`
- `normalizar(s)`: remove acentos, minúsculas, `trim`, espaços múltiplos → um. Registrada no SQLite como função `norm()` → buscas `WHERE norm(nome) LIKE '%' || norm(:q) || '%'`.
- `so_digitos`, `formatar_telefone`, `formatar_cpf`, `cpf_valido`.

### 6.4 Enums — `app/enums.py` (valor gravado → rótulo)

| Enum | Valores gravados | Rótulos na tela |
|---|---|---|
| `Genero` | `FEMININO`, `MASCULINO`, `UNISSEX`, `NAO_INFORMADO` | Feminino, Masculino, Unissex, Não informado |
| `FormaPagamento` | `PIX`, `DINHEIRO`, `CARTAO_CREDITO`, `CARTAO_DEBITO`, `BOLETO`, `A_PRAZO`, `MARKETPLACE`, `OUTROS` | Pix, Dinheiro, Cartão de crédito, Cartão de débito, Boleto, A prazo / Fiado, Marketplace (Shopee etc.), Outros |
| `StatusVenda` | `ATIVA`, `CANCELADA` | Ativa, Cancelada |
| `StatusEntrega` | `A_ENTREGAR`, `ENTREGUE` | A entregar, Entregue |
| `StatusParcela` | `PENDENTE`, `PAGO`, `CANCELADO` | Pendente, Pago, Cancelado |
| `StatusPagamento` *(derivado)* | `PENDENTE`, `PARCIAL`, `PAGO`, `CANCELADO` (+ `ATRASADO` só na exibição) | Pendente, Parcial, Pago, Cancelado, Atrasado |
| `TipoDespesa` | `UNICA`, `PARCELADA`, `FIXA`, `COMISSAO` | Única, Parcelada, Fixa (mensal), Comissão |
| `MotivoEstoque` | `SALDO_INICIAL`, `ENTRADA`, `AJUSTE`, `VENDA`, `ESTORNO` | Saldo inicial, Entrada, Ajuste, Venda, Estorno |

### 6.5 Erros e feedback
- `RegraNegocioError` → 422 + mensagem no formulário/toast. `NaoEncontradoError` → 404 amigável.
- Exceção inesperada → log com traceback + toast "Erro inesperado. Detalhes no log." (nunca mostrar stack trace na tela).

### 6.6 Exibição
- Número do pedido é gravado como inteiro (`vendas.numero`) e exibido `PED-0001`.
- Telefone/CPF gravados só com dígitos, exibidos formatados.

### 6.7 Logs
- Arquivo rotativo: `%LOCALAPPDATA%\LaVie\logs\lavie.log` (prod) ou `./logs/lavie.log` (dev).

---

## 7. Modelo de dados — schema canônico

> Este SQL é a **fonte da verdade** do banco. `migrations/0001_schema_inicial.sql` deve reproduzi-lo fielmente. `app/models.py` espelha estas tabelas (um teste automatizado garante que models e banco batem).

```sql
-- ============================================================
-- CONFIGURAÇÃO (chave/valor)
-- ============================================================
CREATE TABLE config (
    chave  TEXT PRIMARY KEY,
    valor  TEXT NOT NULL
);
-- chaves: empresa_nome, senha_hash, secret_key, proximo_numero_pedido,
--         comissao_padrao, estoque_minimo_padrao, sync_seq,
--         sync_ultima_maquina, sync_ultimo_envio

-- ============================================================
-- CADASTROS
-- ============================================================
CREATE TABLE categorias_despesa (
    id     INTEGER PRIMARY KEY,
    nome   TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    ativo  INTEGER NOT NULL DEFAULT 1 CHECK (ativo IN (0,1))
);

CREATE TABLE produtos (
    id              INTEGER PRIMARY KEY,
    codigo          TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    nome            TEXT    NOT NULL,
    genero          TEXT    NOT NULL DEFAULT 'NAO_INFORMADO'
                    CHECK (genero IN ('FEMININO','MASCULINO','UNISSEX','NAO_INFORMADO')),
    inspiracao      TEXT,
    custo_cent      INTEGER NOT NULL DEFAULT 0 CHECK (custo_cent >= 0),
    preco_cent      INTEGER NOT NULL DEFAULT 0 CHECK (preco_cent >= 0),
    estoque         INTEGER NOT NULL DEFAULT 0,   -- CACHE: mantido só por trigger
    estoque_minimo  INTEGER NOT NULL DEFAULT 5 CHECK (estoque_minimo >= 0),
    ativo           INTEGER NOT NULL DEFAULT 1 CHECK (ativo IN (0,1)),
    ncm TEXT, cest TEXT, origem TEXT, csosn TEXT, pis_cofins_cst TEXT,
    cfop_interno TEXT, cfop_externo TEXT,
    criado_em       TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
    atualizado_em   TEXT
);
CREATE INDEX ix_produtos_nome ON produtos(nome COLLATE NOCASE);

CREATE TABLE clientes (
    id               INTEGER PRIMARY KEY,
    nome             TEXT NOT NULL,
    telefone         TEXT,              -- só dígitos
    cpf              TEXT,              -- só dígitos
    data_nascimento  TEXT,              -- YYYY-MM-DD
    cep TEXT, endereco TEXT, bairro TEXT, cidade TEXT, estado TEXT,
    observacoes      TEXT,
    criado_em        TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX ix_clientes_nome ON clientes(nome COLLATE NOCASE);

CREATE TABLE vendedores (
    id                   INTEGER PRIMARY KEY,
    nome                 TEXT NOT NULL UNIQUE COLLATE NOCASE,
    percentual_comissao  REAL NOT NULL DEFAULT 31.25
                         CHECK (percentual_comissao BETWEEN 0 AND 100),
    telefone TEXT, cpf TEXT, data_nascimento TEXT,
    cep TEXT, endereco TEXT, bairro TEXT, cidade TEXT, estado TEXT,
    ativo                INTEGER NOT NULL DEFAULT 1 CHECK (ativo IN (0,1)),
    criado_em            TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE fornecedores (
    id            INTEGER PRIMARY KEY,
    nome          TEXT NOT NULL UNIQUE COLLATE NOCASE,
    telefone      TEXT,
    endereco      TEXT,
    tipo_contato  TEXT,
    observacoes   TEXT,
    ativo         INTEGER NOT NULL DEFAULT 1 CHECK (ativo IN (0,1)),
    criado_em     TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE contas_bancarias (
    id                  INTEGER PRIMARY KEY,
    nome                TEXT NOT NULL,          -- apelido: "Nubank PJ"
    banco               TEXT,
    titular             TEXT,
    chave_pix           TEXT,
    saldo_inicial_cent  INTEGER NOT NULL DEFAULT 0,
    saldo_inicial_em    TEXT,                   -- YYYY-MM-DD
    ativo               INTEGER NOT NULL DEFAULT 1 CHECK (ativo IN (0,1))
);

CREATE TABLE cartoes_credito (
    id                  INTEGER PRIMARY KEY,
    nome                TEXT NOT NULL,
    banco               TEXT,
    titular             TEXT,
    dia_fechamento      INTEGER CHECK (dia_fechamento BETWEEN 1 AND 31),
    dia_vencimento      INTEGER CHECK (dia_vencimento BETWEEN 1 AND 31),
    conta_pagamento_id  INTEGER REFERENCES contas_bancarias(id) ON DELETE SET NULL,
    ativo               INTEGER NOT NULL DEFAULT 1 CHECK (ativo IN (0,1))
);

-- ============================================================
-- ESTOQUE (movimentos imutáveis; trigger mantém produtos.estoque)
-- ============================================================
CREATE TABLE movimentos_estoque (
    id          INTEGER PRIMARY KEY,
    produto_id  INTEGER NOT NULL REFERENCES produtos(id) ON DELETE CASCADE,
    quantidade  INTEGER NOT NULL CHECK (quantidade <> 0),   -- + entra / - sai
    motivo      TEXT    NOT NULL
                CHECK (motivo IN ('SALDO_INICIAL','ENTRADA','AJUSTE','VENDA','ESTORNO')),
    venda_id    INTEGER REFERENCES vendas(id) ON DELETE SET NULL,
    observacao  TEXT,
    criado_em   TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX ix_mov_produto ON movimentos_estoque(produto_id, criado_em);
CREATE INDEX ix_mov_venda   ON movimentos_estoque(venda_id);

CREATE TRIGGER trg_mov_insert AFTER INSERT ON movimentos_estoque BEGIN
    UPDATE produtos SET estoque = estoque + NEW.quantidade WHERE id = NEW.produto_id;
END;
CREATE TRIGGER trg_mov_delete AFTER DELETE ON movimentos_estoque BEGIN
    UPDATE produtos SET estoque = estoque - OLD.quantidade WHERE id = OLD.produto_id;
END;
CREATE TRIGGER trg_mov_update BEFORE UPDATE ON movimentos_estoque BEGIN
    SELECT RAISE(ABORT, 'movimentos_estoque e imutavel: exclua e lance outro');
END;

-- ============================================================
-- CUSTOS FIXOS (modelo que gera uma despesa FIXA por competência)
-- ============================================================
CREATE TABLE custos_fixos (
    id               INTEGER PRIMARY KEY,
    fornecedor_id    INTEGER NOT NULL REFERENCES fornecedores(id) ON DELETE RESTRICT,
    categoria_id     INTEGER REFERENCES categorias_despesa(id) ON DELETE SET NULL,
    descricao        TEXT,
    valor_cent       INTEGER NOT NULL CHECK (valor_cent > 0),
    dia_vencimento   INTEGER NOT NULL CHECK (dia_vencimento BETWEEN 1 AND 31),
    forma_pagamento  TEXT    NOT NULL DEFAULT 'PIX'
                     CHECK (forma_pagamento IN ('PIX','DINHEIRO','CARTAO_CREDITO','CARTAO_DEBITO','BOLETO','A_PRAZO','MARKETPLACE','OUTROS')),
    conta_id         INTEGER REFERENCES contas_bancarias(id) ON DELETE SET NULL,
    cartao_id        INTEGER REFERENCES cartoes_credito(id) ON DELETE SET NULL,
    inicio           TEXT    NOT NULL,   -- YYYY-MM
    fim              TEXT,               -- YYYY-MM inclusive; NULL = sem fim
    ativo            INTEGER NOT NULL DEFAULT 1 CHECK (ativo IN (0,1))
);

-- ============================================================
-- DESPESAS
-- ============================================================
CREATE TABLE despesas (
    id               INTEGER PRIMARY KEY,
    tipo             TEXT    NOT NULL CHECK (tipo IN ('UNICA','PARCELADA','FIXA','COMISSAO')),
    data_compra      TEXT    NOT NULL,                 -- YYYY-MM-DD
    fornecedor_id    INTEGER REFERENCES fornecedores(id) ON DELETE RESTRICT,
    vendedor_id      INTEGER REFERENCES vendedores(id)   ON DELETE RESTRICT,  -- comissões
    categoria_id     INTEGER REFERENCES categorias_despesa(id) ON DELETE SET NULL,
    descricao        TEXT,
    valor_cent       INTEGER NOT NULL CHECK (valor_cent >= 0),
    forma_pagamento  TEXT    NOT NULL
                     CHECK (forma_pagamento IN ('PIX','DINHEIRO','CARTAO_CREDITO','CARTAO_DEBITO','BOLETO','A_PRAZO','MARKETPLACE','OUTROS')),
    conta_id         INTEGER REFERENCES contas_bancarias(id) ON DELETE SET NULL,
    cartao_id        INTEGER REFERENCES cartoes_credito(id)  ON DELETE SET NULL,
    custo_fixo_id    INTEGER REFERENCES custos_fixos(id)     ON DELETE SET NULL,
    competencia      TEXT,                              -- YYYY-MM (FIXA e COMISSAO)
    criado_em        TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    atualizado_em    TEXT,
    CHECK (fornecedor_id IS NOT NULL OR vendedor_id IS NOT NULL),
    CHECK (tipo <> 'COMISSAO' OR vendedor_id IS NOT NULL),
    UNIQUE (custo_fixo_id, competencia)
);
CREATE INDEX ix_despesas_data       ON despesas(data_compra);
CREATE INDEX ix_despesas_fornecedor ON despesas(fornecedor_id);

-- ============================================================
-- COMISSÕES
-- ============================================================
CREATE TABLE fechamentos_comissao (
    id           INTEGER PRIMARY KEY,
    vendedor_id  INTEGER NOT NULL REFERENCES vendedores(id) ON DELETE RESTRICT,
    competencia  TEXT    NOT NULL,                       -- YYYY-MM
    valor_cent   INTEGER NOT NULL CHECK (valor_cent >= 0),
    despesa_id   INTEGER UNIQUE REFERENCES despesas(id) ON DELETE SET NULL,
    observacao   TEXT,
    criado_em    TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

-- ============================================================
-- VENDAS
-- ============================================================
CREATE TABLE vendas (
    id                      INTEGER PRIMARY KEY,
    numero                  INTEGER NOT NULL UNIQUE,      -- exibido PED-0001
    data_venda              TEXT    NOT NULL,             -- YYYY-MM-DD HH:MM:SS
    cliente_id              INTEGER REFERENCES clientes(id)   ON DELETE RESTRICT,
    cliente_nome_avulso     TEXT,
    vendedor_id             INTEGER REFERENCES vendedores(id) ON DELETE RESTRICT,
    percentual_comissao     REAL    NOT NULL DEFAULT 0
                            CHECK (percentual_comissao BETWEEN 0 AND 100),
    subtotal_cent           INTEGER NOT NULL CHECK (subtotal_cent >= 0),  -- soma dos itens
    desconto_cent           INTEGER NOT NULL DEFAULT 0 CHECK (desconto_cent >= 0), -- desconto geral
    frete_cent              INTEGER NOT NULL DEFAULT 0 CHECK (frete_cent >= 0),
    total_cent              INTEGER NOT NULL CHECK (total_cent >= 0),
    forma_pagamento         TEXT    NOT NULL
                            CHECK (forma_pagamento IN ('PIX','DINHEIRO','CARTAO_CREDITO','CARTAO_DEBITO','BOLETO','A_PRAZO','MARKETPLACE','OUTROS')),
    status                  TEXT    NOT NULL DEFAULT 'ATIVA' CHECK (status IN ('ATIVA','CANCELADA')),
    cancelada_em            TEXT,
    status_entrega          TEXT    NOT NULL DEFAULT 'A_ENTREGAR'
                            CHECK (status_entrega IN ('A_ENTREGAR','ENTREGUE')),
    entregue_em             TEXT,
    observacoes             TEXT,
    fechamento_comissao_id  INTEGER REFERENCES fechamentos_comissao(id) ON DELETE SET NULL,
    criado_em               TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    atualizado_em           TEXT,
    CHECK (desconto_cent <= subtotal_cent),
    CHECK (total_cent = subtotal_cent - desconto_cent + frete_cent),
    CHECK ((status = 'CANCELADA') = (cancelada_em IS NOT NULL)),
    CHECK ((status_entrega = 'ENTREGUE') = (entregue_em IS NOT NULL))
);
CREATE INDEX ix_vendas_data     ON vendas(data_venda);
CREATE INDEX ix_vendas_cliente  ON vendas(cliente_id);
CREATE INDEX ix_vendas_vendedor ON vendas(vendedor_id, data_venda);

CREATE TABLE venda_itens (
    id               INTEGER PRIMARY KEY,
    venda_id         INTEGER NOT NULL REFERENCES vendas(id)   ON DELETE CASCADE,
    produto_id       INTEGER NOT NULL REFERENCES produtos(id) ON DELETE RESTRICT,
    produto_nome     TEXT    NOT NULL,                  -- snapshot
    quantidade       INTEGER NOT NULL CHECK (quantidade > 0),
    preco_unit_cent  INTEGER NOT NULL CHECK (preco_unit_cent >= 0),
    custo_unit_cent  INTEGER NOT NULL DEFAULT 0 CHECK (custo_unit_cent >= 0),  -- snapshot
    desconto_cent    INTEGER NOT NULL DEFAULT 0 CHECK (desconto_cent >= 0),
    subtotal_cent    INTEGER NOT NULL,
    CHECK (desconto_cent <= quantidade * preco_unit_cent),
    CHECK (subtotal_cent = quantidade * preco_unit_cent - desconto_cent)
);
CREATE INDEX ix_itens_venda   ON venda_itens(venda_id);
CREATE INDEX ix_itens_produto ON venda_itens(produto_id);

-- ============================================================
-- PARCELAS (contas a receber E a pagar) — a verdade financeira
-- ============================================================
CREATE TABLE parcelas (
    id               INTEGER PRIMARY KEY,
    venda_id         INTEGER REFERENCES vendas(id)   ON DELETE CASCADE,
    despesa_id       INTEGER REFERENCES despesas(id) ON DELETE CASCADE,
    numero           INTEGER NOT NULL CHECK (numero >= 1),
    total_parcelas   INTEGER NOT NULL CHECK (total_parcelas >= numero),
    valor_cent       INTEGER NOT NULL CHECK (valor_cent >= 0),
    vencimento       TEXT    NOT NULL,                  -- YYYY-MM-DD
    forma_pagamento  TEXT    NOT NULL
                     CHECK (forma_pagamento IN ('PIX','DINHEIRO','CARTAO_CREDITO','CARTAO_DEBITO','BOLETO','A_PRAZO','MARKETPLACE','OUTROS')),
    status           TEXT    NOT NULL DEFAULT 'PENDENTE'
                     CHECK (status IN ('PENDENTE','PAGO','CANCELADO')),
    pago_em          TEXT,                              -- YYYY-MM-DD
    conta_id         INTEGER REFERENCES contas_bancarias(id) ON DELETE SET NULL,
    CHECK ((venda_id IS NULL) <> (despesa_id IS NULL)),   -- exatamente um dono
    CHECK ((status = 'PAGO') = (pago_em IS NOT NULL)),
    UNIQUE (venda_id, numero),
    UNIQUE (despesa_id, numero)
);
CREATE INDEX ix_parcelas_status_venc ON parcelas(status, vencimento);
CREATE INDEX ix_parcelas_venda       ON parcelas(venda_id);
CREATE INDEX ix_parcelas_despesa     ON parcelas(despesa_id);
CREATE INDEX ix_parcelas_pago_em     ON parcelas(pago_em);

-- ============================================================
-- VIEWS: status de pagamento DERIVADO das parcelas
-- ============================================================
CREATE VIEW vw_situacao_venda AS
SELECT v.id AS venda_id,
       COUNT(p.id)                                                    AS qtd_parcelas,
       COALESCE(SUM(p.status = 'PAGO'), 0)                            AS qtd_pagas,
       COALESCE(SUM(CASE WHEN p.status = 'PAGO'     THEN p.valor_cent END), 0) AS pago_cent,
       COALESCE(SUM(CASE WHEN p.status = 'PENDENTE' THEN p.valor_cent END), 0) AS aberto_cent,
       MIN(CASE WHEN p.status = 'PENDENTE' THEN p.vencimento END)     AS proximo_vencimento,
       CASE
         WHEN v.status = 'CANCELADA' THEN 'CANCELADO'
         WHEN COUNT(p.id) > 0 AND SUM(p.status = 'PAGO') = COUNT(p.id) THEN 'PAGO'
         WHEN SUM(p.status = 'PAGO') > 0 THEN 'PARCIAL'
         ELSE 'PENDENTE'
       END AS status_pagamento
FROM vendas v
LEFT JOIN parcelas p ON p.venda_id = v.id
GROUP BY v.id;

CREATE VIEW vw_situacao_despesa AS
SELECT d.id AS despesa_id,
       COUNT(p.id)                                                    AS qtd_parcelas,
       COALESCE(SUM(p.status = 'PAGO'), 0)                            AS qtd_pagas,
       COALESCE(SUM(CASE WHEN p.status = 'PAGO'     THEN p.valor_cent END), 0) AS pago_cent,
       COALESCE(SUM(CASE WHEN p.status = 'PENDENTE' THEN p.valor_cent END), 0) AS aberto_cent,
       MIN(CASE WHEN p.status = 'PENDENTE' THEN p.vencimento END)     AS proximo_vencimento,
       CASE
         WHEN COUNT(p.id) > 0 AND SUM(p.status = 'PAGO') = COUNT(p.id) THEN 'PAGO'
         WHEN SUM(p.status = 'PAGO') > 0 THEN 'PARCIAL'
         ELSE 'PENDENTE'
       END AS status_pagamento
FROM despesas d
LEFT JOIN parcelas p ON p.despesa_id = d.id
GROUP BY d.id;
```

**Invariantes verificadas por service + testes + tela de integridade (Parte 11):**
- Σ `parcelas.valor_cent` de uma venda = `vendas.total_cent`; de uma despesa = `despesas.valor_cent`.
- `produtos.estoque` = Σ `movimentos_estoque.quantidade` do produto.
- Toda venda e toda despesa tem ≥ 1 parcela.
- Parcelas `CANCELADO` só existem em vendas `CANCELADA`.
- `PRAGMA foreign_key_check` vazio e `PRAGMA integrity_check` = ok.

---

## 8. Regras de negócio canônicas

### 8.1 Produtos e estoque
- `codigo` obrigatório e único (sem diferenciar maiúsculas). `nome` obrigatório.
- **Estoque só muda inserindo em `movimentos_estoque`.** Proibido `UPDATE produtos SET estoque` no código.
- Motivos: `SALDO_INICIAL` (cadastro/migração), `ENTRADA` (produção/compra), `AJUSTE` (± com observação obrigatória), `VENDA` (negativo, com `venda_id`), `ESTORNO` (positivo, devolução por cancelamento/edição/exclusão de venda, com `venda_id`).
- Excluir movimento: só `ENTRADA` e `AJUSTE` (o trigger desfaz o efeito). `VENDA`/`ESTORNO` só pelo fluxo da venda.
- Estoque negativo: **[DECISÃO 3]** permitido, com aviso visual no PDV.
- Produto com vendas não pode ser excluído → desativar (`ativo=0`, some do PDV, continua no histórico).
- Estoque baixo: `estoque <= estoque_minimo`.
- Reajuste de preço em massa: por filtro (gênero, tamanho/termo no nome) com % ou valor, com **prévia** antes de aplicar.

### 8.2 Clientes
- `nome` obrigatório. Telefone/CPF só dígitos; CPF validado se preenchido; aviso (não bloqueio) se já existir cliente com mesmo CPF/telefone.
- Busca ignora acentos e maiúsculas (`norm()`), por nome, telefone ou CPF.
- Cliente com vendas não pode ser excluído (FK `RESTRICT`) → mensagem amigável.
- Venda sem cliente = "Balcão / Avulso". **[DECISÃO 7]** Se o usuário digitar um nome sem escolher da lista, o sistema procura nome igual (normalizado) e reaproveita; se não achar, cria o cliente automaticamente (comportamento atual).

### 8.3 Vendas
- **Número:** vem de `config.proximo_numero_pedido`, incrementado na mesma transação. **Nunca é reaproveitado**, mesmo após exclusão.
- **Data:** o usuário escolhe a data; a hora é a hora atual do momento do registro.
- **Vendedor:** opcional. Ao escolher, `percentual_comissao` = percentual do vendedor (editável na venda) — é um **snapshot**.
- **Itens:** só produtos ativos; quantidade ≥ 1; `preco_unit` padrão = preço do produto (editável); desconto do item em R$ (a tela aceita % e converte); snapshot de `produto_nome` e `custo_unit_cent`.
- **Totais:** `subtotal = Σ itens`; desconto geral (R$ ou % → centavos, ≤ subtotal); frete ≥ 0; `total = subtotal − desconto + frete`.
  **`services/vendas.calcular_totais()` é o ÚNICO lugar dessa conta** — usado na prévia do PDV e na gravação.
- **Pagamento:** forma principal + parcelas (ver 8.4). Opção **"Recebido agora"** — **[DECISÃO 4]** ligada por padrão para PIX, DINHEIRO e CARTAO_DEBITO — marca como `PAGO` (com `pago_em` = data da venda) as parcelas com vencimento ≤ data da venda.
- **Ao criar:** um movimento `VENDA` por item.
- **Entrega:** `A_ENTREGAR` ⇄ `ENTREGUE` (`entregue_em = agora()` / `NULL`).
- **Editar** (itens, cliente, vendedor, %, data, desconto, frete, observações, parcelas):
  - estoque por **diferença** por produto: aumentou → `VENDA` (−Δ); diminuiu → `ESTORNO` (+Δ);
  - parcelas **PAGAS são preservadas**; PENDENTES são apagadas e regeneradas para cobrir `total_novo − Σ pagas`; se Σ pagas > total novo → erro "Estorne um pagamento antes de reduzir o valor". Renumerar todas por vencimento;
  - venda `CANCELADA` não pode ser editada (reverter antes);
  - venda já incluída em fechamento de comissão: **bloqueia** mudança de itens, valores, vendedor e % ("Reabra o fechamento de comissão antes").
- **Cancelar:** `status=CANCELADA`, `cancelada_em`; `ESTORNO` de todos os itens; todas as parcelas → `CANCELADO` (`pago_em=NULL`). A tela avisa quanto já tinha sido recebido ("será considerado devolvido"). Bloqueado se a venda estiver em fechamento de comissão.
- **Reverter cancelamento:** `status=ATIVA`, `cancelada_em=NULL`; `VENDA` de novo para os itens; parcelas → `PENDENTE`.
- **Excluir:** só com confirmação forte (digitar o número do pedido). Se `ATIVA`, lança `ESTORNO` antes; itens e parcelas saem por cascata. Bloqueado se em fechamento de comissão.
- **Status de pagamento:** sempre de `vw_situacao_venda`. `ATRASADO` = `PENDENTE`/`PARCIAL` com `proximo_vencimento < hoje`.

### 8.4 Parcelas (receber e pagar)
- Geração padrão: `gerar_parcelas(total_cent, n, primeiro_vencimento, forma)` → valores com `ratear()` (última recebe a diferença) e vencimentos com `add_meses(primeiro, i)`.
- **Pagamento flexível:** antes de salvar, o usuário pode editar valor, data e forma de cada parcela (ex.: entrada no Pix + 2× no cartão). Validação: n ≥ 1, cada valor ≥ 0, **Σ = total exato** (senão erro mostrando a diferença).
- Mínimo 1 parcela, mesmo se o total for zero.
- **Pagar:** `status=PAGO`, `pago_em` (padrão hoje, editável), `conta_id` opcional. **Estornar pagamento:** volta a `PENDENTE`, `pago_em=NULL`.
- Pagamento em lote (várias parcelas, mesma data e conta).
- Descrição exibida é montada na hora: "PED-0910 · Fulano · 2/3" ou "NY Perfumes · Insumos · 2/6".

### 8.5 Despesas
- Tipos: `UNICA` (1 parcela), `PARCELADA` (N parcelas, total rateado), `FIXA` (gerada de custo fixo para uma competência), `COMISSAO` (gerada por fechamento).
- Obrigatórios: data da compra, fornecedor (ou vendedor, se comissão), valor > 0, forma. Categoria recomendada.
- O formulário permite criar fornecedor na hora (autocomplete com "+ Criar 'Nome'").
- Primeiro vencimento: padrão = data da compra; se for cartão de crédito com dias configurados → regra 8.7.
- "Já paga" → parcelas com vencimento ≤ hoje ficam `PAGO`.
- Editar: mesma regra das vendas (pagas preservadas, pendentes regeneradas).
- Excluir: cascata nas parcelas, com confirmação mostrando quanto já foi pago. Se for `COMISSAO` → exclui também o fechamento (as vendas voltam a ficar abertas para comissão), explicando isso na confirmação.
- Status sempre de `vw_situacao_despesa`.

### 8.6 Custos fixos
- Modelo: fornecedor, categoria, descrição, valor, dia de vencimento, forma, conta/cartão, início (`YYYY-MM`), fim opcional, ativo.
- `gerar_custos_fixos(db, ate_competencia)` — **idempotente** (garantido pelo `UNIQUE(custo_fixo_id, competencia)`): para cada custo ativo, cria as despesas `FIXA` que faltam desde `inicio` (ou desde a última gerada) até a competência atual, cada uma com 1 parcela `PENDENTE` vencendo em `min(dia_vencimento, último dia do mês)`.
- Roda ao iniciar o app e ao abrir telas financeiras.
- Alterar o valor de um custo fixo afeta só competências ainda não geradas.
- Previsão de meses futuros usa ocorrências **virtuais** (calculadas na hora, não gravadas).
- Escolher "Fixa (mensal)" no formulário de despesa = criar um custo fixo + gerar a competência atual.

### 8.7 Cartões de crédito
- `dia_fechamento` e `dia_vencimento` opcionais. Se ambos existirem, `primeiro_vencimento_cartao(data_compra, fechamento, vencimento)`:
  - compra **antes** do dia de fechamento → entra na fatura que fecha neste mês; compra **no dia do fechamento ou depois** → fatura do mês seguinte;
  - o vencimento é a primeira data com `dia_vencimento` **posterior** à data de fechamento daquela fatura (cobre "fecha dia 28, vence dia 5").
  - Ajustar dias inexistentes para o último dia do mês. Testes obrigatórios para esses casos.
- **Fatura** = parcelas de despesas com aquele `cartao_id`, agrupadas pelo vencimento. Tela de fatura com total e botão "Pagar fatura" (marca todas `PAGO`, conta = `conta_pagamento_id`).

### 8.8 Comissões
- Comissão de uma venda = `aplicar_percentual(subtotal_cent - desconto_cent, percentual_comissao)` — **[DECISÃO 1]** base = total **excluindo frete** (`total_cent - frete_cent`).
- Elegíveis para fechamento na competência `YYYY-MM`: vendas `ATIVA` do vendedor, com `fechamento_comissao_id IS NULL`, **totalmente pagas** (`vw_situacao_venda.status_pagamento = 'PAGO'`), cuja data de quitação (`MAX(parcelas.pago_em)`) seja até o último dia da competência — **[DECISÃO 2]** só entra depois de paga (se uma venda feita em janeiro for quitada em fevereiro, entra automaticamente no fechamento de fevereiro, e nenhuma venda paga de meses anteriores fica esquecida).
- **Prévia:** lista das vendas elegíveis (mostrando data da venda, data de quitação, base sem frete, `%` e comissão) + total. Mostra também um resumo informativo separado das vendas do mês que ainda aguardam pagamento.
- **Fechar** (uma transação): cria `fechamentos_comissao`; cria despesa `COMISSAO` (vendedor, categoria "Comissões", data = hoje, competência, 1 parcela `PENDENTE` com vencimento escolhido — padrão hoje); liga a despesa ao fechamento; marca as vendas com `fechamento_comissao_id`.
- **Reabrir:** exclui a despesa (se paga, exige confirmação forte) e o fechamento; as vendas voltam a `NULL`.
- Total zero (ex.: vendedor com 0%) não gera fechamento.

### 8.9 Contas bancárias e caixa
- Saldo da conta = `saldo_inicial` + Σ parcelas de venda PAGAS com `conta_id` − Σ parcelas de despesa PAGAS com `conta_id` (com `pago_em >= saldo_inicial_em`).
- Parcela paga sem conta aparece no fluxo geral como "Sem conta".
- Extrato da conta: lista cronológica com saldo acumulado.

### 8.10 Métricas (definições oficiais do dashboard)
- **Regime de competência (padrão):** faturamento = Σ `total_cent` das vendas `ATIVA` por `data_venda`; despesas = Σ `valor_cent` por `data_compra`.
- **Regime de caixa:** entradas = parcelas de venda `PAGO` por `pago_em`; saídas = parcelas de despesa `PAGO` por `pago_em`.
- Lucro = receitas − despesas; margem = lucro ÷ receitas.
- CMV = Σ `quantidade × custo_unit_cent` das vendas ativas; lucro bruto = (subtotal − desconto) − CMV.
- Ticket médio = faturamento ÷ nº de vendas ativas.
- A receber / a pagar = Σ parcelas `PENDENTE` (separando vencidas).
- Taxa de recompra = dos clientes que compraram no período, % com ≥ 2 compras no histórico total.
- Ponto de equilíbrio = max(0, despesas − faturamento) no período ("quanto falta vender").
- Pareto = produtos por receita, % acumulado.
- Comparação = período anterior de mesma duração, imediatamente antes.

---

## 9. Interface (UI/UX)

- **Identidade (da v1):** fundo off-white `#F4EDE5`, vinho `#870812` (hover `#6a060e`), cinza `#647781`, texto `#000`. Fonte **Inter** (local). **Modo escuro** (base `#121212`) com toggle salvo em `localStorage`. Tokens em `:root` e `[data-theme="dark"]` no `app.css`.
- **Layout:** sidebar fixa à esquerda (logo + menu agrupado, recolhível) e barra superior (título da página, indicador de sincronização, tema, sair).
  Menu: **Início** (Dashboard) · **Vendas** (PDV, Pedidos) · **Cadastros** (Produtos, Estoque, Clientes, Vendedores, Fornecedores) · **Financeiro** (Despesas, Contas a pagar, Contas a receber, Fluxo de caixa, Contas bancárias, Cartões, Custos fixos, Comissões) · **Sistema** (Configurações, Integridade).
- **Padrão de lista:** barra de filtros (busca com `hx-trigger="input changed delay:300ms"`) + cartões de totais + tabela com **rolagem infinita** (`hx-trigger="revealed"`, 50 por página) + ações por linha.
- **Formulários** em modal carregado via HTMX. **Detalhes** em painel lateral (offcanvas). **Confirmação** com um único componente de modal próprio. **Toasts** no canto (sucesso/erro/aviso).
- **Badges de status (cores fixas):** PAGO verde · PENDENTE amarelo · PARCIAL azul · ATRASADO vermelho · CANCELADO cinza · ENTREGUE verde · A ENTREGAR laranja.
- **Dinheiro:** campo texto com máscara BR (componente Alpine `campoDinheiro`); o servidor converte. **Datas:** `input type="date"`.
- **PDV:** atalhos F2 (finalizar), F4 (buscar produto), Esc (limpar busca), setas + Enter na lista de produtos.
- Estados vazios amigáveis, indicadores de carregamento (`hx-indicator`), foco visível, labels em todos os campos.
- Alvo: notebook 1366×768 em diante. Não precisa versão celular.
- **Login:** preservar o efeito de rastro de pincel do mouse da v1 (`templates/login.html` do legado).
- **Recibo:** página HTML otimizada para impressão (`@media print`); o usuário usa "Imprimir → Salvar como PDF".

---

## 10. Dados, ambientes e sincronização

- **`MODO=dev`:** banco em `./dados_dev/lavie.db` (gerado pela migração do legado), `uvicorn --reload`, sem sincronização.
- **`MODO=prod`:** o `launcher.pyw` copia `DATA_DIR\lavie.db` (Google Drive) para `%LOCALAPPDATA%\LaVie\trabalho\lavie.db`; o app usa essa cópia local (via variável `LAVIE_DB_PATH`) e envia snapshots consistentes de volta ao Drive. Trava de uso entre PCs. Detalhes na Parte 10.
- **Nunca:** abrir o SQLite direto no Drive; guardar venv, perfil do navegador ou logs no Drive; commitar `*.db` ou `.env`.
- **PRAGMAs por conexão:** `foreign_keys=ON`, `journal_mode=WAL`, `synchronous=NORMAL`, `busy_timeout=5000`; função SQL `norm()` registrada.

---

## 11. Protocolo de trabalho do agente

1. Leia `docs/PROJETO.md` e `docs/PROGRESSO.md`. Confirme que a parte anterior está marcada como concluída; se não estiver, **pare e avise**.
2. Faça **só o escopo da parte atual**. Algo fora do escopo → anote em "Pendências" no `PROGRESSO.md`.
3. **Legado** (`G:\Meu Drive\SISTEMA LAVIE`): pode LER código e templates para entender comportamento e visual. **Nunca altere nada lá.** Banco legado só em modo leitura (`file:...?mode=ro`).
4. Ambiguidade de regra: **PROJETO.md → perguntar ao usuário → comportamento do legado**, nessa ordem.
5. **Testes:** todo service novo tem testes pytest (banco temporário criado pelas migrações). `pytest` 100% verde antes de concluir.
6. Valide visualmente as telas da parte no navegador (se tiver ferramenta de navegador disponível).
7. Ao concluir: atualize `docs/PROGRESSO.md` (feito, decisões, pendências, como testar), faça commit `parte-NN: resumo` e **PARE**. Não comece a próxima parte.
8. Não adicione dependências fora da Stack sem pedir.
9. Se uma decisão do usuário mudar uma regra deste documento, atualize a seção correspondente e registre no `PROGRESSO.md`.

---

## 12. Decisões do usuário [DECISÃO]

> Decisões revisadas e confirmadas pelo usuário.

| # | Decisão | Definido |
|---|---|---|
| 1 | Base da comissão | Total da venda **excluindo frete** (`subtotal_cent - desconto_cent`) |
| 2 | Comissão de venda ainda não paga | **Só entra depois de paga** (`status_pagamento = 'PAGO'`, pela data de quitação) |
| 3 | Estoque negativo | **Permitido** com aviso visual (produção sob encomenda) |
| 4 | "Recebido agora" no PDV | Ligado por padrão para Pix, Dinheiro e Débito |
| 5 | Login | Mantido (senha única, troca em Configurações). Senha inicial: `lavie123` |
| 6 | Vendedor "Shopee" | Mantido como vendedor (o % funciona como taxa da plataforma) |
| 7 | Nome digitado no PDV sem selecionar cliente | Cria cliente automaticamente (reaproveita se já existir igual) |
| 8 | Janela do app | **Tela cheia** (como na v1) |
