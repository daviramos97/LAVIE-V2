-- ============================================================
-- Migração 0005: Cancelamento de despesas (status + cancelada_em)
-- ============================================================

ALTER TABLE despesas ADD COLUMN status TEXT NOT NULL DEFAULT 'ATIVA'
    CHECK (status IN ('ATIVA', 'CANCELADA'));
ALTER TABLE despesas ADD COLUMN cancelada_em TEXT;

CREATE INDEX ix_despesas_status ON despesas(status);

DROP VIEW IF EXISTS vw_situacao_despesa;
CREATE VIEW vw_situacao_despesa AS
SELECT d.id AS despesa_id,
       COUNT(p.id)                                                    AS qtd_parcelas,
       COALESCE(SUM(p.status = 'PAGO'), 0)                            AS qtd_pagas,
       COALESCE(SUM(CASE WHEN p.status = 'PAGO'     THEN p.valor_cent END), 0) AS pago_cent,
       COALESCE(SUM(CASE WHEN p.status = 'PENDENTE' THEN p.valor_cent END), 0) AS aberto_cent,
       MIN(CASE WHEN p.status = 'PENDENTE' THEN p.vencimento END)     AS proximo_vencimento,
       CASE
         WHEN d.status = 'CANCELADA' THEN 'CANCELADO'
         WHEN COUNT(p.id) > 0 AND SUM(p.status = 'PAGO') = COUNT(p.id) THEN 'PAGO'
         WHEN SUM(p.status = 'PAGO') > 0 THEN 'PARCIAL'
         ELSE 'PENDENTE'
       END AS status_pagamento
FROM despesas d
LEFT JOIN parcelas p ON p.despesa_id = d.id
GROUP BY d.id;
