-- ============================================================
-- Migração 0001: Schema inicial canônico (PROJETO.md §7) + seed
-- ============================================================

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

-- ============================================================
-- DADOS INICIAIS (SEED)
-- ============================================================
INSERT INTO config (chave, valor) VALUES
    ('empresa_nome', 'La Vie en Parfum'),
    ('proximo_numero_pedido', '1'),
    ('comissao_padrao', '31.25'),
    ('estoque_minimo_padrao', '5'),
    ('sync_seq', '0');

INSERT INTO categorias_despesa (nome) VALUES
    ('Insumos'),
    ('Embalagem'),
    ('Marketing'),
    ('Equipamento'),
    ('Comissões'),
    ('Fixa'),
    ('Estudo'),
    ('Outros');
