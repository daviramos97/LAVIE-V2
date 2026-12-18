-- Migração 0009: Escopo de gênero nos itens (elimina edição duplicada Masc/Fem),
-- histórico automático de preços e fotos (snapshots) comparáveis de custo.

-- 1. Escopo de gênero em insumos (TODOS = aplica em Masc e Fem juntos)
ALTER TABLE insumos ADD COLUMN escopo_genero TEXT NOT NULL DEFAULT 'TODOS'
    CHECK (escopo_genero IN ('TODOS', 'MASCULINO', 'FEMININO'));

UPDATE insumos SET escopo_genero = 'MASCULINO' WHERE codigo = 'TAMP_PR';
UPDATE insumos SET escopo_genero = 'FEMININO'  WHERE codigo = 'TAMP_DO';

-- 2. Histórico automático de alterações de preço (insumos e essências por fragrância)
CREATE TABLE historico_precos_custo (
    id                      INTEGER PRIMARY KEY,
    entidade_tipo           TEXT    NOT NULL CHECK (entidade_tipo IN ('INSUMO', 'ESSENCIA')),
    insumo_id               INTEGER REFERENCES insumos(id) ON DELETE SET NULL,
    referencia_nome         TEXT    NOT NULL,
    unidade                 TEXT    NOT NULL DEFAULT 'UN',
    custo_anterior_mil_cent INTEGER NOT NULL DEFAULT 0,
    custo_novo_mil_cent     INTEGER NOT NULL DEFAULT 0,
    variacao_pct            REAL,
    motivo                  TEXT,
    criado_em               TEXT    NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE INDEX ix_hist_precos_data   ON historico_precos_custo(criado_em DESC);
CREATE INDEX ix_hist_precos_insumo ON historico_precos_custo(insumo_id, criado_em DESC);

-- 3. Fotos (snapshots) imutáveis de custos para comparação temporal
CREATE TABLE snapshots_custo (
    id           INTEGER PRIMARY KEY,
    titulo       TEXT    NOT NULL,
    observacao   TEXT,
    payload_json TEXT    NOT NULL,
    criado_em    TEXT    NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE INDEX ix_snapshots_custo_data ON snapshots_custo(criado_em DESC);
