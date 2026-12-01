-- ============================================================
-- Migração 0004: Canal de venda, pedido externo e taxa vinculada
-- ============================================================

ALTER TABLE vendas ADD COLUMN canal TEXT NOT NULL DEFAULT 'PRESENCIAL'
    CHECK (canal IN ('PRESENCIAL', 'WHATSAPP', 'SITE', 'MARKETPLACE'));
ALTER TABLE vendas ADD COLUMN pedido_externo TEXT;
ALTER TABLE vendas ADD COLUMN taxa_despesa_id INTEGER REFERENCES despesas(id) ON DELETE SET NULL;

CREATE INDEX ix_vendas_canal ON vendas(canal);
