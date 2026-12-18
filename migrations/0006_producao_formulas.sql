-- ============================================================
-- Migração 0005: Módulo de Produção, Fórmulas, Custos, Insumos,
-- Embalagens e status_producao em vendas
-- ============================================================

-- 1. Status operacional de produção nos pedidos (100% retrocompatível)
ALTER TABLE vendas ADD COLUMN status_producao TEXT NOT NULL DEFAULT 'PRONTO'
    CHECK (status_producao IN ('PRONTO', 'A_PRODUZIR', 'EM_PRODUCAO'));

-- 2. Catálogo de Insumos & Embalagens da bancada
CREATE TABLE insumos (
    id                 INTEGER PRIMARY KEY,
    codigo             TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    nome               TEXT    NOT NULL,
    tipo               TEXT    NOT NULL
                       CHECK (tipo IN ('SOLVENTE','ADITIVO_BASE','QUIMICO_AROMATICO','OLEO_ESSENCIAL','ESSENCIA','EMBALAGEM')),
    subgrupo           TEXT    NOT NULL DEFAULT 'LIQUIDO'
                       CHECK (subgrupo IN ('LIQUIDO','FRASCO','EMBALAGEM')),
    unidade_estoque    TEXT    NOT NULL DEFAULT 'ML'
                       CHECK (unidade_estoque IN ('ML','G','UN')),
    densidade_g_ml     REAL    NOT NULL DEFAULT 1.0 CHECK (densidade_g_ml > 0),
    diluicao_pct       REAL    NOT NULL DEFAULT 100.0 CHECK (diluicao_pct > 0 AND diluicao_pct <= 100),
    gotas_por_ml       REAL    NOT NULL DEFAULT 25.0 CHECK (gotas_por_ml > 0),
    limite_seguro_pct  REAL    CHECK (limite_seguro_pct IS NULL OR limite_seguro_pct > 0),
    custo_por_mil_cent INTEGER NOT NULL DEFAULT 0 CHECK (custo_por_mil_cent >= 0),
    estoque_atual      REAL    NOT NULL DEFAULT 0.0,
    estoque_minimo     REAL    NOT NULL DEFAULT 0.0 CHECK (estoque_minimo >= 0),
    fornecedor_id      INTEGER REFERENCES fornecedores(id) ON DELETE SET NULL,
    disponivel         INTEGER NOT NULL DEFAULT 1 CHECK (disponivel IN (0,1)),
    observacoes        TEXT,
    ativo              INTEGER NOT NULL DEFAULT 1 CHECK (ativo IN (0,1)),
    criado_em          TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
    atualizado_em      TEXT
);
CREATE INDEX ix_insumos_tipo ON insumos(tipo, ativo);
CREATE INDEX ix_insumos_nome ON insumos(nome COLLATE NOCASE);

-- 3. Kits de Embalagem Padrão por Volume e Gênero (15ml / 25ml / 50ml)
CREATE TABLE kits_embalagem (
    id                   INTEGER PRIMARY KEY,
    codigo               TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    nome                 TEXT    NOT NULL,
    volume_ml            REAL    NOT NULL CHECK (volume_ml > 0),
    genero               TEXT    NOT NULL DEFAULT 'TODOS'
                         CHECK (genero IN ('MASCULINO','FEMININO','TODOS')),
    preco_venda_ref_cent INTEGER NOT NULL DEFAULT 0 CHECK (preco_venda_ref_cent >= 0),
    ativo                INTEGER NOT NULL DEFAULT 1 CHECK (ativo IN (0,1))
);

CREATE TABLE kit_embalagem_itens (
    id          INTEGER PRIMARY KEY,
    kit_id      INTEGER NOT NULL REFERENCES kits_embalagem(id) ON DELETE CASCADE,
    insumo_id   INTEGER NOT NULL REFERENCES insumos(id) ON DELETE RESTRICT,
    quantidade  REAL    NOT NULL CHECK (quantidade > 0),
    ordem       INTEGER NOT NULL DEFAULT 10,
    UNIQUE (kit_id, insumo_id)
);

-- 4. Templates Pré-Estabelecidos de Fórmula (Bancada Atual / Grojsman DNA)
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

-- 5. Fórmulas Versionadas por Fragrância (base sempre em 1 unidade, padrão 50ml)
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

-- 6. Lotes de Produção Multi-Fragrância + Snapshot Imutável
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

-- 7. Razão Imutável de Estoque de Insumos & Embalagens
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

-- 8. Sequência de lotes em config
INSERT OR IGNORE INTO config (chave, valor) VALUES ('proximo_numero_lote', '1');

-- 9. SEED REAL DA BANCADA LA VIE EN PARFUM (valores de CUSTO 29/11/26)
-- custo_por_mil_cent = centavos por 1.000 unidades/ml (ex.: R$ 7,10/un = 710000; R$ 0,08/ml = 8000)
INSERT INTO insumos (codigo, nome, tipo, subgrupo, unidade_estoque, densidade_g_ml, diluicao_pct, gotas_por_ml, limite_seguro_pct, custo_por_mil_cent, estoque_minimo, disponivel, observacoes) VALUES
    ('ALC96',    'Álcool de Cereais 96° GL',         'SOLVENTE',          'LIQUIDO',   'ML', 0.808, 100.0, 28.0, NULL,  1757,   1000.0, 1, 'Solvente base 96° GL puro (~4% água natural)'),
    ('PROP',     'Propilenoglicol',                   'ADITIVO_BASE',      'LIQUIDO',   'ML', 1.036, 100.0, 22.0, 5.0,   8000,   100.0,  1, 'Umectante e co-solvente (padrão 2% = 1ml/50ml)'),
    ('AGUA',     'Água Deionizada',                   'ADITIVO_BASE',      'LIQUIDO',   'ML', 1.000, 100.0, 20.0, 5.0,   5000,   100.0,  1, 'Suaviza saída alcoólica (padrão 2% = 1ml/50ml; reduzir se cítrico turvar)'),
    ('ESSPAD',   'Essência Pronta (Padrão)',          'ESSENCIA',          'LIQUIDO',   'ML', 0.940, 100.0, 25.0, NULL,  280000, 100.0,  1, 'Composto aromático base (R$ 2,80/ml = R$ 28,00 em 10ml)'),
    ('ISOE',     'Iso E Super',                       'QUIMICO_AROMATICO', 'LIQUIDO',   'ML', 0.960, 100.0, 25.0, 8.0,   40000,  50.0,   1, 'Amadeirado aveludado, aura e corpo (Grojsman Accord)'),
    ('AMBR10',   'Ambroxan (diluído 10%)',            'QUIMICO_AROMATICO', 'LIQUIDO',   'ML', 0.825, 10.0,  28.0, 0.8,   40000,  50.0,   1, 'Fixador âmbar cinza moderno, pré-diluído a 10% em álcool 96°'),
    ('GALAX50',  'Galaxolide 50%',                    'QUIMICO_AROMATICO', 'LIQUIDO',   'ML', 0.960, 50.0,  22.0, 4.0,   40000,  50.0,   1, 'Musk limpo e envolvente (Grojsman Accord)'),
    ('HEDIONE',  'Hedione',                           'QUIMICO_AROMATICO', 'LIQUIDO',   'ML', 1.003, 100.0, 25.0, 6.0,   40000,  30.0,   0, 'Em breve — difusor luminoso floral-cítrico transparente (Grojsman Accord)'),
    ('AII',      'Alpha-Isomethyl Ionone',            'QUIMICO_AROMATICO', 'LIQUIDO',   'ML', 0.930, 100.0, 25.0, 2.0,   40000,  30.0,   0, 'Em breve — íris/violeta aveludada (Grojsman Accord; usar leve em masculinos)'),
    ('CEDROCH',  'Óleo Essencial Cedro da China',     'OLEO_ESSENCIAL',    'LIQUIDO',   'ML', 0.945, 100.0, 26.0, 2.0,   200000, 20.0,   1, 'Madeira seca natural, excelente para ancorar amadeirados/STRONG'),
    ('ALDC18',   'Aldeído C-18 (Gamma-Nonalactona)',  'QUIMICO_AROMATICO', 'LIQUIDO',   'ML', 0.967, 100.0, 25.0, 0.1,   40000,  0.0,    1, 'Registrado na bancada — uso restrito / não preferencial (nota coco cremoso)'),
    ('VID50',    'Vidro 50ml',                        'EMBALAGEM',         'FRASCO',    'UN', 1.000, 100.0, 25.0, NULL,  710000, 20.0,   1, 'Frasco de vidro 50ml'),
    ('VID25',    'Vidro 25ml',                        'EMBALAGEM',         'FRASCO',    'UN', 1.000, 100.0, 25.0, NULL,  382000, 10.0,   1, 'Frasco de vidro 25ml'),
    ('VID15',    'Vidro 15ml',                        'EMBALAGEM',         'FRASCO',    'UN', 1.000, 100.0, 25.0, NULL,  180000, 20.0,   1, 'Frasco de vidro 15ml'),
    ('TAMP_PR',  'Sobre-tampa Preta (Masc)',          'EMBALAGEM',         'FRASCO',    'UN', 1.000, 100.0, 25.0, NULL,  360000, 20.0,   1, 'Tampa preta padrão linha Masculina (25ml e 50ml)'),
    ('TAMP_DO',  'Sobre-tampa Dourada (Fem)',         'EMBALAGEM',         'FRASCO',    'UN', 1.000, 100.0, 25.0, NULL,  360000, 20.0,   1, 'Tampa dourada padrão linha Feminina (25ml e 50ml)'),
    ('VALV',     'Válvula Spray',                     'EMBALAGEM',         'FRASCO',    'UN', 1.000, 100.0, 25.0, NULL,  240000, 30.0,   1, 'Válvula spray padrão'),
    ('FOSQ50',   'Fosqueante (50ml)',                 'EMBALAGEM',         'FRASCO',    'UN', 1.000, 100.0, 25.0, NULL,  266000, 0.0,    1, 'Acabamento fosqueante por frasco 50ml'),
    ('FOSQ25',   'Fosqueante (25ml)',                 'EMBALAGEM',         'FRASCO',    'UN', 1.000, 100.0, 25.0, NULL,  133000, 0.0,    1, 'Acabamento fosqueante por frasco 25ml'),
    ('FOSQ15',   'Fosqueante (15ml)',                 'EMBALAGEM',         'FRASCO',    'UN', 1.000, 100.0, 25.0, NULL,  89000,  0.0,    1, 'Acabamento fosqueante por frasco 15ml'),
    ('CAIXA',    'Caixa para perfume',                'EMBALAGEM',         'EMBALAGEM', 'UN', 1.000, 100.0, 25.0, NULL,  150000, 20.0,   1, 'Cartucho / caixa padrão'),
    ('BOLSA',    'Bolsa papelão 10x15x05',            'EMBALAGEM',         'EMBALAGEM', 'UN', 1.000, 100.0, 25.0, NULL,  80000,  20.0,   1, 'Sacola papelão de entrega'),
    ('ADES4X6',  'Adesivo Logotipo (4x6cm)',          'EMBALAGEM',         'EMBALAGEM', 'UN', 1.000, 100.0, 25.0, NULL,  232000, 30.0,   1, 'Rótulo oficial 4x6cm'),
    ('ADESLAT',  'Adesivo Lateral',                   'EMBALAGEM',         'EMBALAGEM', 'UN', 1.000, 100.0, 25.0, NULL,  0,      0.0,    1, 'Opcional / desativado na nova identidade'),
    ('PAPENC',   'Papel encolhível',                  'EMBALAGEM',         'EMBALAGEM', 'UN', 1.000, 100.0, 25.0, NULL,  14000,  30.0,   1, 'Lacre/filme termoencolhível');

-- 10. SEED KITS DE EMBALAGEM (15ml, 25ml, 50ml Masc/Fem)
INSERT INTO kits_embalagem (codigo, nome, volume_ml, genero, preco_venda_ref_cent) VALUES
    ('KIT_50_M', 'Kit 50ml Masculino (Tampa Preta)',   50.0, 'MASCULINO', 9990),
    ('KIT_50_F', 'Kit 50ml Feminino (Tampa Dourada)',  50.0, 'FEMININO',  9990),
    ('KIT_25_M', 'Kit 25ml Masculino (Tampa Preta)',   25.0, 'MASCULINO', 5000),
    ('KIT_25_F', 'Kit 25ml Feminino (Tampa Dourada)',  25.0, 'FEMININO',  5000),
    ('KIT_15_M', 'Kit 15ml Masculino',                 15.0, 'MASCULINO', 3990),
    ('KIT_15_F', 'Kit 15ml Feminino',                  15.0, 'FEMININO',  3990);

-- Itens dos Kits 50ml
INSERT INTO kit_embalagem_itens (kit_id, insumo_id, quantidade, ordem)
SELECT k.id, i.id, 1.0, ord FROM kits_embalagem k
JOIN (
    SELECT 'VID50' AS cod, 10 AS ord UNION ALL SELECT 'TAMP_PR', 20 UNION ALL SELECT 'VALV', 30
    UNION ALL SELECT 'FOSQ50', 40 UNION ALL SELECT 'CAIXA', 50 UNION ALL SELECT 'BOLSA', 60
    UNION ALL SELECT 'ADES4X6', 70 UNION ALL SELECT 'PAPENC', 80
) m ON k.codigo = 'KIT_50_M'
JOIN insumos i ON i.codigo = m.cod;

INSERT INTO kit_embalagem_itens (kit_id, insumo_id, quantidade, ordem)
SELECT k.id, i.id, 1.0, ord FROM kits_embalagem k
JOIN (
    SELECT 'VID50' AS cod, 10 AS ord UNION ALL SELECT 'TAMP_DO', 20 UNION ALL SELECT 'VALV', 30
    UNION ALL SELECT 'FOSQ50', 40 UNION ALL SELECT 'CAIXA', 50 UNION ALL SELECT 'BOLSA', 60
    UNION ALL SELECT 'ADES4X6', 70 UNION ALL SELECT 'PAPENC', 80
) m ON k.codigo = 'KIT_50_F'
JOIN insumos i ON i.codigo = m.cod;

-- Itens dos Kits 25ml
INSERT INTO kit_embalagem_itens (kit_id, insumo_id, quantidade, ordem)
SELECT k.id, i.id, 1.0, ord FROM kits_embalagem k
JOIN (
    SELECT 'VID25' AS cod, 10 AS ord UNION ALL SELECT 'TAMP_PR', 20 UNION ALL SELECT 'VALV', 30
    UNION ALL SELECT 'FOSQ25', 40 UNION ALL SELECT 'CAIXA', 50 UNION ALL SELECT 'BOLSA', 60
    UNION ALL SELECT 'ADES4X6', 70 UNION ALL SELECT 'PAPENC', 80
) m ON k.codigo = 'KIT_25_M'
JOIN insumos i ON i.codigo = m.cod;

INSERT INTO kit_embalagem_itens (kit_id, insumo_id, quantidade, ordem)
SELECT k.id, i.id, 1.0, ord FROM kits_embalagem k
JOIN (
    SELECT 'VID25' AS cod, 10 AS ord UNION ALL SELECT 'TAMP_DO', 20 UNION ALL SELECT 'VALV', 30
    UNION ALL SELECT 'FOSQ25', 40 UNION ALL SELECT 'CAIXA', 50 UNION ALL SELECT 'BOLSA', 60
    UNION ALL SELECT 'ADES4X6', 70 UNION ALL SELECT 'PAPENC', 80
) m ON k.codigo = 'KIT_25_F'
JOIN insumos i ON i.codigo = m.cod;

-- Itens dos Kits 15ml (sem sobre-tampa, exatamente como na planilha CUSTO 29/11/26)
INSERT INTO kit_embalagem_itens (kit_id, insumo_id, quantidade, ordem)
SELECT k.id, i.id, 1.0, ord FROM kits_embalagem k
JOIN (
    SELECT 'VID15' AS cod, 10 AS ord UNION ALL SELECT 'VALV', 20 UNION ALL SELECT 'FOSQ15', 30
    UNION ALL SELECT 'CAIXA', 40 UNION ALL SELECT 'BOLSA', 50 UNION ALL SELECT 'ADES4X6', 60
    UNION ALL SELECT 'PAPENC', 70
) m ON k.codigo IN ('KIT_15_M', 'KIT_15_F')
JOIN insumos i ON i.codigo = m.cod;

-- 11. SEED TEMPLATES DE FÓRMULA (Bancada Atual + Grojsman DNA La Vie)
INSERT INTO templates_formula (codigo, nome, descricao, colecoes_alvo, genero_alvo, volume_base_ml, essencia_ml, propileno_ml, agua_ml, dias_maceracao) VALUES
    ('DNA_ATUAL_M',    'DNA La Vie — Bancada Atual (Masculino)',    'Usa os 3 químicos já disponíveis (Iso E Super + Ambroxan 10% + Galaxolide = 1,0 ml)',     'SIGNATURE,STRONG,SOFT,JOY', 'MASCULINO', 50.0, 10.0, 1.0, 1.0, 15),
    ('DNA_ATUAL_F',    'DNA La Vie — Bancada Atual (Feminino)',     'Usa os 3 químicos já disponíveis (Galaxolide + Iso E Super + Ambroxan 10% = 1,0 ml)',     'CRUSH,DREAM,SOFT,JOY',      'FEMININO',  50.0, 10.0, 1.0, 1.0, 15),
    ('GROJSMAN_M',     'Grojsman DNA La Vie (Masculino / Fresco)',  'Iso E Super + Hedione + Ambroxan 10% + Galaxolide leve (sem excesso atalcado = 1,0 ml)',  'SIGNATURE,STRONG,SOFT,JOY', 'MASCULINO', 50.0, 10.0, 1.0, 1.0, 15),
    ('GROJSMAN_F',     'Grojsman DNA La Vie (Feminino Clássico)',   'Acorde Grojsman clássico (Iso E Super + Hedione + Galaxolide + Alpha-Isomethyl = 1,0 ml)','CRUSH,DREAM,SOFT,JOY',      'FEMININO',  50.0, 10.0, 1.0, 1.0, 15);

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
