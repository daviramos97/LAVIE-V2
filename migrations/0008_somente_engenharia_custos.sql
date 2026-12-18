-- Migração 0008: Remove tabelas de Fórmulas, Lotes e Movimentos de Insumos
-- não utilizadas, mantendo exclusivamente as 6 tabelas da Engenharia de Custos.
-- (Código completo preservado na branch Git 'arquivo/producao-completa-v2'.)

DROP TRIGGER IF EXISTS trg_mov_insumo_insert;
DROP TRIGGER IF EXISTS trg_mov_insumo_delete;
DROP TRIGGER IF EXISTS trg_mov_insumo_update;

DROP TABLE IF EXISTS lote_item_insumos_snapshot;
DROP TABLE IF EXISTS lote_itens;
DROP TABLE IF EXISTS lotes_producao;
DROP TABLE IF EXISTS movimentos_insumos;
DROP TABLE IF EXISTS formula_itens;
DROP TABLE IF EXISTS formulas;
DROP TABLE IF EXISTS templates_formula_itens;
DROP TABLE IF EXISTS templates_formula;

DELETE FROM config WHERE chave = 'proximo_numero_lote';
DELETE FROM insumos WHERE codigo IN ('FOSQ15', 'FOSQ25', 'FOSQ50') AND ativo = 0;

ALTER TABLE vendas DROP COLUMN status_producao;
