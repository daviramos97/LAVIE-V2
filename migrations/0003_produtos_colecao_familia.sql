-- ============================================================
-- Migração 0003: Campos colecao e familia_olfativa em produtos
-- ============================================================

ALTER TABLE produtos ADD COLUMN colecao TEXT;
ALTER TABLE produtos ADD COLUMN familia_olfativa TEXT;
