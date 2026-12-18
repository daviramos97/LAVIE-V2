-- Migração 0007: Arquitetura escalável da Produção (formatos dinâmicos,
-- canais de venda cadastráveis, custo de essência por fragrância e fosqueante em pasta).

-- 1. Formatos / Tamanhos de Frasco dinâmicos (substitui 15/25/50ml fixos)
CREATE TABLE formatos_frasco (
    id               INTEGER PRIMARY KEY,
    codigo           TEXT    NOT NULL UNIQUE,
    nome             TEXT    NOT NULL,
    volume_ml        REAL    NOT NULL CHECK (volume_ml > 0),
    essencia_ml      REAL    NOT NULL DEFAULT 10.0 CHECK (essencia_ml >= 0),
    propileno_ml     REAL    NOT NULL DEFAULT 1.0  CHECK (propileno_ml >= 0),
    agua_ml          REAL    NOT NULL DEFAULT 1.0  CHECK (agua_ml >= 0),
    enhancers_ml     REAL    NOT NULL DEFAULT 1.0  CHECK (enhancers_ml >= 0),
    preco_venda_cent INTEGER NOT NULL DEFAULT 0    CHECK (preco_venda_cent >= 0),
    kit_masculino_id INTEGER REFERENCES kits_embalagem(id) ON DELETE SET NULL,
    kit_feminino_id  INTEGER REFERENCES kits_embalagem(id) ON DELETE SET NULL,
    ordem            INTEGER NOT NULL DEFAULT 10,
    ativo            INTEGER NOT NULL DEFAULT 1 CHECK (ativo IN (0, 1)),
    criado_em        TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX ix_formatos_frasco_ativo ON formatos_frasco(ativo, ordem, volume_ml);

-- 2. Canais de Venda cadastráveis para Engenharia de Custos & Margens
CREATE TABLE canais_venda_custo (
    id             INTEGER PRIMARY KEY,
    codigo         TEXT    NOT NULL UNIQUE,
    nome           TEXT    NOT NULL,
    taxa_pct       REAL    NOT NULL DEFAULT 0.0 CHECK (taxa_pct >= 0 AND taxa_pct < 100),
    comissao_pct   REAL    NOT NULL DEFAULT 0.0 CHECK (comissao_pct >= 0 AND comissao_pct < 100),
    taxa_fixa_cent INTEGER NOT NULL DEFAULT 0   CHECK (taxa_fixa_cent >= 0),
    cor            TEXT    NOT NULL DEFAULT '#647781',
    ordem          INTEGER NOT NULL DEFAULT 10,
    ativo          INTEGER NOT NULL DEFAULT 1 CHECK (ativo IN (0, 1)),
    criado_em      TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX ix_canais_custo_ativo ON canais_venda_custo(ativo, ordem);

-- 3. Custo variável de Essência direto por fragrância
-- custo_por_mil_cent = centavos por 1.000 ml (ex.: R$ 2,60/ml = 260000; R$ 1,40/ml = 140000)
CREATE TABLE fragrancias_custo_essencia (
    id                 INTEGER PRIMARY KEY,
    fragrancia_nome    TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    custo_por_mil_cent INTEGER NOT NULL DEFAULT 0 CHECK (custo_por_mil_cent >= 0),
    modo_entrada       TEXT    NOT NULL DEFAULT '10ML'
                       CHECK (modo_entrada IN ('ML','10ML','100ML','FRASCO')),
    valor_ref_cent     INTEGER NOT NULL DEFAULT 0 CHECK (valor_ref_cent >= 0),
    volume_ref_ml      REAL    NOT NULL DEFAULT 10.0 CHECK (volume_ref_ml > 0),
    observacao         TEXT,
    atualizado_em      TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX ix_frag_custo_ess_nome ON fragrancias_custo_essencia(fragrancia_nome COLLATE NOCASE);

-- 4. Unifica Fosqueante como pasta medida em gramas (G)
-- Referência inicial: R$ 26,60 por 100g (R$ 0,266/g = 26600 cent/1000g)
-- 50ml = 10g (R$ 2,66) | 25ml = 5g (R$ 1,33) | 15ml = 3,35g (R$ 0,89)
INSERT OR IGNORE INTO insumos (
    codigo, nome, tipo, subgrupo, unidade_estoque,
    densidade_g_ml, diluicao_pct, gotas_por_ml, limite_seguro_pct,
    custo_por_mil_cent, estoque_minimo, disponivel, observacoes
) VALUES (
    'FOSQ', 'Fosqueante (Pasta)', 'EMBALAGEM', 'FRASCO', 'G',
    1.200, 100.0, 25.0, NULL,
    26600, 100.0, 1, 'Pasta fosqueante controlada em gramas (ajuste o preço/g e a dose de cada tamanho).'
);

UPDATE kit_embalagem_itens
   SET insumo_id = (SELECT id FROM insumos WHERE codigo = 'FOSQ'),
       quantidade = 10.0
 WHERE insumo_id = (SELECT id FROM insumos WHERE codigo = 'FOSQ50')
   AND EXISTS (SELECT 1 FROM insumos WHERE codigo = 'FOSQ');

UPDATE kit_embalagem_itens
   SET insumo_id = (SELECT id FROM insumos WHERE codigo = 'FOSQ'),
       quantidade = 5.0
 WHERE insumo_id = (SELECT id FROM insumos WHERE codigo = 'FOSQ25')
   AND EXISTS (SELECT 1 FROM insumos WHERE codigo = 'FOSQ');

UPDATE kit_embalagem_itens
   SET insumo_id = (SELECT id FROM insumos WHERE codigo = 'FOSQ'),
       quantidade = 3.35
 WHERE insumo_id = (SELECT id FROM insumos WHERE codigo = 'FOSQ15')
   AND EXISTS (SELECT 1 FROM insumos WHERE codigo = 'FOSQ');

-- Inativa os 3 registros antigos por unidade (preserva histórico de lotes anteriores)
UPDATE insumos
   SET ativo = 0,
       observacoes = COALESCE(observacoes, '') || ' [Substituído por FOSQ em gramas]'
 WHERE codigo IN ('FOSQ50', 'FOSQ25', 'FOSQ15');

-- Remove referência específica de texto em kits/insumos para manter o catálogo genérico
UPDATE insumos
   SET nome = 'Adesivo Logotipo'
 WHERE codigo = 'ADES4X6';

-- 5. Seed inicial de Formatos (100% editáveis / removíveis pelo usuário)
INSERT OR IGNORE INTO formatos_frasco (
    codigo, nome, volume_ml, essencia_ml, propileno_ml, agua_ml, enhancers_ml,
    preco_venda_cent, kit_masculino_id, kit_feminino_id, ordem
) VALUES
(
    '15ML', '15 ml', 15.0, 3.0, 0.3, 0.3, 0.3,
    3990,
    (SELECT id FROM kits_embalagem WHERE codigo = 'KIT_15_M' LIMIT 1),
    (SELECT id FROM kits_embalagem WHERE codigo = 'KIT_15_F' LIMIT 1),
    10
),
(
    '25ML', '25 ml', 25.0, 5.0, 0.5, 0.5, 0.5,
    5000,
    (SELECT id FROM kits_embalagem WHERE codigo = 'KIT_25_M' LIMIT 1),
    (SELECT id FROM kits_embalagem WHERE codigo = 'KIT_25_F' LIMIT 1),
    20
),
(
    '50ML', '50 ml', 50.0, 10.0, 1.0, 1.0, 1.0,
    9990,
    (SELECT id FROM kits_embalagem WHERE codigo = 'KIT_50_M' LIMIT 1),
    (SELECT id FROM kits_embalagem WHERE codigo = 'KIT_50_F' LIMIT 1),
    30
);

-- 6. Seed inicial de Canais de Venda (100% editáveis / cadastráveis pelo usuário)
INSERT OR IGNORE INTO canais_venda_custo (codigo, nome, taxa_pct, comissao_pct, taxa_fixa_cent, cor, ordem) VALUES
    ('DIRETA',      'Venda Direta (Pix / Dinheiro)', 0.0, 0.0, 0, '#198754', 10),
    ('SITE_CARTAO', 'Site / Cartão',                 5.0, 0.0, 0, '#0d6efd', 20),
    ('REVENDEDOR',  'Revendedor / Vendedor',         0.0,
     COALESCE((SELECT CAST(valor AS REAL) FROM config WHERE chave = 'comissao_padrao'), 31.25),
     0, '#870812', 30);
