-- ============================================================
-- Migração 0011: Estoque compartilhado em ml no âmbar por fragrância
-- (15 ml / 50 ml / etc. consomem do mesmo pool de líquido em ml)
-- ============================================================

CREATE TABLE estoques_ambar (
    id              INTEGER PRIMARY KEY,
    fragrancia_nome TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    saldo_ml        REAL    NOT NULL DEFAULT 0.0,
    minimo_ml       REAL    NOT NULL DEFAULT 50.0 CHECK (minimo_ml >= 0),
    atualizado_em   TEXT
);
CREATE INDEX ix_ambar_nome ON estoques_ambar(fragrancia_nome COLLATE NOCASE);

CREATE TABLE movimentos_ambar (
    id            INTEGER PRIMARY KEY,
    ambar_id      INTEGER NOT NULL REFERENCES estoques_ambar(id) ON DELETE CASCADE,
    quantidade_ml REAL    NOT NULL CHECK (quantidade_ml <> 0),
    motivo        TEXT    NOT NULL
                  CHECK (motivo IN ('SALDO_INICIAL','ENTRADA','VENDA','ESTORNO','PRODUCAO','AJUSTE')),
    venda_id      INTEGER REFERENCES vendas(id) ON DELETE SET NULL,
    lote_id       INTEGER REFERENCES lotes_producao(id) ON DELETE SET NULL,
    observacao    TEXT,
    criado_em     TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX ix_mov_ambar_ambar ON movimentos_ambar(ambar_id, criado_em);
CREATE INDEX ix_mov_ambar_venda ON movimentos_ambar(venda_id);
CREATE INDEX ix_mov_ambar_lote  ON movimentos_ambar(lote_id);

CREATE TRIGGER trg_mov_ambar_insert AFTER INSERT ON movimentos_ambar BEGIN
    UPDATE estoques_ambar SET saldo_ml = ROUND(saldo_ml + NEW.quantidade_ml, 2) WHERE id = NEW.ambar_id;
END;
CREATE TRIGGER trg_mov_ambar_delete AFTER DELETE ON movimentos_ambar BEGIN
    UPDATE estoques_ambar SET saldo_ml = ROUND(saldo_ml - OLD.quantidade_ml, 2) WHERE id = OLD.ambar_id;
END;
CREATE TRIGGER trg_mov_ambar_update BEFORE UPDATE ON movimentos_ambar
WHEN NOT (
    NEW.ambar_id = OLD.ambar_id
    AND NEW.quantidade_ml = OLD.quantidade_ml
    AND NEW.motivo = OLD.motivo
    AND COALESCE(NEW.observacao, '') = COALESCE(OLD.observacao, '')
    AND NEW.criado_em = OLD.criado_em
    AND (
        (OLD.venda_id IS NOT NULL AND NEW.venda_id IS NULL)
        OR (OLD.lote_id IS NOT NULL AND NEW.lote_id IS NULL)
    )
)
BEGIN
    SELECT RAISE(ABORT, 'movimentos_ambar e imutavel: exclua e lance outro');
END;
