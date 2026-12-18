-- ============================================================
-- Migração 0010: Restaura Fórmulas, Lotes e Movimentos de Insumos
-- (mantendo Engenharia de Custos, Matriz, Histórico e Snapshots da v9)
-- ============================================================

-- 1. Status operacional de produção nos pedidos
ALTER TABLE vendas ADD COLUMN status_producao TEXT NOT NULL DEFAULT 'PRONTO'
    CHECK (status_producao IN ('PRONTO', 'A_PRODUZIR', 'EM_PRODUCAO'));

-- 2. Templates de Fórmula
CREATE TABLE templates_formula (
    id              INTEGER PRIMARY KEY,
    codigo          TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    nome            TEXT    NOT NULL,
    descricao       TEXT,
    colecoes_alvo   TEXT,
    genero_alvo     TEXT    NOT NULL DEFAULT 'TODOS'
                    CHECK (genero_alvo IN ('MASCULINO','FEMININO','TODOS')),
    volume_base_ml  REAL    NOT NULL DEFAULT 50.0 CHECK (volume_base_ml > 0),
    essencia_ml     REAL    NOT NULL DEFAULT 10.0 CHECK (essencia_ml >= 0),
    propileno_ml    REAL    NOT NULL DEFAULT 1.0  CHECK (propileno_ml >= 0),
    agua_ml         REAL    NOT NULL DEFAULT 1.0  CHECK (agua_ml >= 0),
    dias_maceracao  INTEGER NOT NULL DEFAULT 15   CHECK (dias_maceracao >= 0),
    ativo           INTEGER NOT NULL DEFAULT 1    CHECK (ativo IN (0,1))
);

CREATE TABLE templates_formula_itens (
    id                  INTEGER PRIMARY KEY,
    template_id         INTEGER NOT NULL REFERENCES templates_formula(id) ON DELETE CASCADE,
    insumo_id           INTEGER NOT NULL REFERENCES insumos(id) ON DELETE RESTRICT,
    unidade_entrada     TEXT    NOT NULL DEFAULT 'ML' CHECK (unidade_entrada IN ('ML','G','GOTAS')),
    quantidade_entrada  REAL    NOT NULL CHECK (quantidade_entrada > 0),
    ordem               INTEGER NOT NULL DEFAULT 10
);

-- 3. Fórmulas Versionadas por Fragrância (base em 1 unidade, padrão 50ml)
CREATE TABLE formulas (
    id                   INTEGER PRIMARY KEY,
    fragrancia_nome      TEXT    NOT NULL,
    colecao              TEXT,
    genero               TEXT,
    versao               INTEGER NOT NULL DEFAULT 1 CHECK (versao >= 1),
    ativa                INTEGER NOT NULL DEFAULT 1 CHECK (ativa IN (0,1)),
    volume_base_ml       REAL    NOT NULL DEFAULT 50.0 CHECK (volume_base_ml > 0),
    essencia_insumo_id   INTEGER REFERENCES insumos(id) ON DELETE SET NULL,
    essencia_ml          REAL    NOT NULL DEFAULT 10.0 CHECK (essencia_ml >= 0),
    solvente_insumo_id   INTEGER REFERENCES insumos(id) ON DELETE SET NULL,
    propileno_insumo_id  INTEGER REFERENCES insumos(id) ON DELETE SET NULL,
    propileno_ml         REAL    NOT NULL DEFAULT 1.0  CHECK (propileno_ml >= 0),
    agua_insumo_id       INTEGER REFERENCES insumos(id) ON DELETE SET NULL,
    agua_ml              REAL    NOT NULL DEFAULT 1.0  CHECK (agua_ml >= 0),
    dias_maceracao       INTEGER NOT NULL DEFAULT 15   CHECK (dias_maceracao >= 0),
    notas_perfumista     TEXT,
    avaliacao            INTEGER CHECK (avaliacao IS NULL OR avaliacao BETWEEN 1 AND 5),
    criado_em            TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE (fragrancia_nome, versao)
);
CREATE INDEX ix_formulas_fragrancia ON formulas(fragrancia_nome COLLATE NOCASE, ativa);

CREATE TABLE formula_itens (
    id                  INTEGER PRIMARY KEY,
    formula_id          INTEGER NOT NULL REFERENCES formulas(id) ON DELETE CASCADE,
    insumo_id           INTEGER NOT NULL REFERENCES insumos(id) ON DELETE RESTRICT,
    unidade_entrada     TEXT    NOT NULL DEFAULT 'ML' CHECK (unidade_entrada IN ('ML','G','GOTAS')),
    quantidade_entrada  REAL    NOT NULL CHECK (quantidade_entrada > 0),
    quantidade_ml       REAL    NOT NULL CHECK (quantidade_ml > 0),
    quantidade_g        REAL    NOT NULL CHECK (quantidade_g > 0),
    ordem               INTEGER NOT NULL DEFAULT 10
);
CREATE INDEX ix_formula_itens_formula ON formula_itens(formula_id);

-- 4. Lotes de Produção Multi-Fragrância + Snapshot Imutável
CREATE TABLE lotes_producao (
    id                 INTEGER PRIMARY KEY,
    codigo             TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    data_producao      TEXT    NOT NULL,
    data_fim_maceracao TEXT,
    status             TEXT    NOT NULL DEFAULT 'RASCUNHO'
                       CHECK (status IN ('RASCUNHO','EM_MACERACAO','CONCLUIDO','CANCELADO')),
    margem_perda_pct   REAL    NOT NULL DEFAULT 0.0 CHECK (margem_perda_pct >= 0 AND margem_perda_pct <= 25),
    baixou_insumos     INTEGER NOT NULL DEFAULT 0 CHECK (baixou_insumos IN (0,1)),
    creditou_produtos  INTEGER NOT NULL DEFAULT 0 CHECK (creditou_produtos IN (0,1)),
    custo_total_cent   INTEGER NOT NULL DEFAULT 0 CHECK (custo_total_cent >= 0),
    observacoes        TEXT,
    criado_em          TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
    concluido_em       TEXT
);
CREATE INDEX ix_lotes_status ON lotes_producao(status, data_producao);

CREATE TABLE lote_itens (
    id                       INTEGER PRIMARY KEY,
    lote_id                  INTEGER NOT NULL REFERENCES lotes_producao(id) ON DELETE CASCADE,
    produto_id               INTEGER REFERENCES produtos(id) ON DELETE SET NULL,
    fragrancia_nome          TEXT    NOT NULL,
    produto_codigo           TEXT,
    colecao                  TEXT,
    inspiracao               TEXT,
    genero                   TEXT,
    formula_id               INTEGER REFERENCES formulas(id) ON DELETE SET NULL,
    formula_versao           INTEGER NOT NULL DEFAULT 1,
    kit_embalagem_id         INTEGER REFERENCES kits_embalagem(id) ON DELETE SET NULL,
    volume_unidade_ml        REAL    NOT NULL CHECK (volume_unidade_ml > 0),
    quantidade_unidades      INTEGER NOT NULL CHECK (quantidade_unidades > 0),
    volume_total_ml          REAL    NOT NULL CHECK (volume_total_ml > 0),
    custo_unit_estimado_cent INTEGER NOT NULL DEFAULT 0 CHECK (custo_unit_estimado_cent >= 0)
);
CREATE INDEX ix_lote_itens_lote ON lote_itens(lote_id);

CREATE TABLE lote_item_insumos_snapshot (
    id               INTEGER PRIMARY KEY,
    lote_item_id     INTEGER NOT NULL REFERENCES lote_itens(id) ON DELETE CASCADE,
    insumo_id        INTEGER REFERENCES insumos(id) ON DELETE SET NULL,
    insumo_nome      TEXT    NOT NULL,
    tipo             TEXT    NOT NULL,
    unidade_estoque  TEXT    NOT NULL,
    diluicao_pct     REAL    NOT NULL DEFAULT 100.0,
    ordem_mistura    INTEGER NOT NULL DEFAULT 10,
    quantidade_ml    REAL    NOT NULL DEFAULT 0.0,
    quantidade_g     REAL    NOT NULL DEFAULT 0.0,
    quantidade_gotas REAL    NOT NULL DEFAULT 0.0,
    quantidade_un    REAL    NOT NULL DEFAULT 0.0,
    custo_cent       INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX ix_lote_snap_item ON lote_item_insumos_snapshot(lote_item_id, ordem_mistura);

-- 5. Razão Imutável de Estoque de Insumos & Embalagens
CREATE TABLE movimentos_insumos (
    id               INTEGER PRIMARY KEY,
    insumo_id        INTEGER NOT NULL REFERENCES insumos(id) ON DELETE CASCADE,
    quantidade       REAL    NOT NULL CHECK (quantidade <> 0),
    motivo           TEXT    NOT NULL
                     CHECK (motivo IN ('SALDO_INICIAL','COMPRA','ENTRADA','CONSUMO_LOTE','DILUICAO','AJUSTE','ESTORNO_LOTE')),
    custo_total_cent INTEGER NOT NULL DEFAULT 0 CHECK (custo_total_cent >= 0),
    despesa_id       INTEGER REFERENCES despesas(id) ON DELETE SET NULL,
    lote_id          INTEGER REFERENCES lotes_producao(id) ON DELETE SET NULL,
    observacao       TEXT,
    criado_em        TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX ix_mov_insumos_insumo ON movimentos_insumos(insumo_id, criado_em);
CREATE INDEX ix_mov_insumos_lote   ON movimentos_insumos(lote_id);
CREATE INDEX ix_mov_insumos_desp   ON movimentos_insumos(despesa_id);

-- Reconcilia eventuais saldos já existentes em insumos ANTES de ativar o trigger de soma
INSERT INTO movimentos_insumos (insumo_id, quantidade, motivo, observacao)
SELECT id, estoque_atual, 'SALDO_INICIAL', 'Saldo preservado na restauração do módulo de produção'
FROM insumos
WHERE ABS(estoque_atual) > 0.001;

CREATE TRIGGER trg_mov_insumo_insert AFTER INSERT ON movimentos_insumos BEGIN
    UPDATE insumos SET estoque_atual = ROUND(estoque_atual + NEW.quantidade, 4) WHERE id = NEW.insumo_id;
END;
CREATE TRIGGER trg_mov_insumo_delete AFTER DELETE ON movimentos_insumos BEGIN
    UPDATE insumos SET estoque_atual = ROUND(estoque_atual - OLD.quantidade, 4) WHERE id = OLD.insumo_id;
END;
CREATE TRIGGER trg_mov_insumo_update BEFORE UPDATE ON movimentos_insumos
WHEN NOT (
    NEW.insumo_id = OLD.insumo_id
    AND NEW.quantidade = OLD.quantidade
    AND NEW.motivo = OLD.motivo
    AND NEW.custo_total_cent = OLD.custo_total_cent
    AND COALESCE(NEW.observacao, '') = COALESCE(OLD.observacao, '')
    AND NEW.criado_em = OLD.criado_em
    AND (
        (OLD.despesa_id IS NOT NULL AND NEW.despesa_id IS NULL)
        OR (OLD.lote_id IS NOT NULL AND NEW.lote_id IS NULL)
    )
)
BEGIN
    SELECT RAISE(ABORT, 'movimentos_insumos e imutavel: exclua e lance outro');
END;

-- 6. Sequência de lotes
INSERT OR IGNORE INTO config (chave, valor) VALUES ('proximo_numero_lote', '1');

-- 7. Templates padrão (usa apenas insumos que ainda existam na tabela)
INSERT INTO templates_formula (codigo, nome, descricao, colecoes_alvo, genero_alvo, volume_base_ml, essencia_ml, propileno_ml, agua_ml, dias_maceracao) VALUES
    ('DNA_ATUAL_M', 'Bancada Atual (Masculino)',    'Iso E Super + Ambroxan 10% + Galaxolide (1,0 ml)',           'SIGNATURE,STRONG,SOFT,JOY', 'MASCULINO', 50.0, 10.0, 1.0, 1.0, 15),
    ('DNA_ATUAL_F', 'Bancada Atual (Feminino)',     'Galaxolide + Iso E Super + Ambroxan 10% (1,0 ml)',           'CRUSH,DREAM,SOFT,JOY',      'FEMININO',  50.0, 10.0, 1.0, 1.0, 15),
    ('GROJSMAN_M',  'Grojsman (Masculino / Fresco)','Iso E Super + Hedione + Ambroxan 10% + Galaxolide (1,0 ml)', 'SIGNATURE,STRONG,SOFT,JOY', 'MASCULINO', 50.0, 10.0, 1.0, 1.0, 15),
    ('GROJSMAN_F',  'Grojsman (Feminino Clássico)', 'Iso E Super + Hedione + Galaxolide + Alpha-Isomethyl (1,0 ml)', 'CRUSH,DREAM,SOFT,JOY',   'FEMININO',  50.0, 10.0, 1.0, 1.0, 15);

INSERT INTO templates_formula_itens (template_id, insumo_id, unidade_entrada, quantidade_entrada, ordem)
SELECT t.id, i.id, 'ML', m.qtd, m.ord FROM templates_formula t
JOIN (
    SELECT 'DNA_ATUAL_M' AS tpl, 'ISOE'    AS cod, 0.50 AS qtd, 10 AS ord UNION ALL
    SELECT 'DNA_ATUAL_M',        'AMBR10',         0.35,        20        UNION ALL
    SELECT 'DNA_ATUAL_M',        'GALAX50',        0.15,        30        UNION ALL
    SELECT 'DNA_ATUAL_F',        'GALAX50',        0.45,        10        UNION ALL
    SELECT 'DNA_ATUAL_F',        'ISOE',           0.35,        20        UNION ALL
    SELECT 'DNA_ATUAL_F',        'AMBR10',         0.20,        30        UNION ALL
    SELECT 'GROJSMAN_M',         'ISOE',           0.40,        10        UNION ALL
    SELECT 'GROJSMAN_M',         'HEDIONE',        0.30,        20        UNION ALL
    SELECT 'GROJSMAN_M',         'AMBR10',         0.20,        30        UNION ALL
    SELECT 'GROJSMAN_M',         'GALAX50',        0.10,        40        UNION ALL
    SELECT 'GROJSMAN_F',         'ISOE',           0.30,        10        UNION ALL
    SELECT 'GROJSMAN_F',         'HEDIONE',        0.25,        20        UNION ALL
    SELECT 'GROJSMAN_F',         'GALAX50',        0.25,        30        UNION ALL
    SELECT 'GROJSMAN_F',         'AII',            0.20,        40
) m ON t.codigo = m.tpl
JOIN insumos i ON i.codigo = m.cod;
