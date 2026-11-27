-- Permite que a FK `movimentos_estoque.venda_id ON DELETE SET NULL` limpe
-- apenas `venda_id` ao excluir uma venda, mantendo imutáveis todos os demais
-- campos (quantidade, produto_id, motivo, observacao, criado_em).
DROP TRIGGER IF EXISTS trg_mov_update;

CREATE TRIGGER trg_mov_update BEFORE UPDATE ON movimentos_estoque
WHEN NOT (
    OLD.venda_id IS NOT NULL
    AND NEW.venda_id IS NULL
    AND NEW.produto_id = OLD.produto_id
    AND NEW.quantidade = OLD.quantidade
    AND NEW.motivo = OLD.motivo
    AND COALESCE(NEW.observacao, '') = COALESCE(OLD.observacao, '')
    AND NEW.criado_em = OLD.criado_em
)
BEGIN
    SELECT RAISE(ABORT, 'movimentos_estoque e imutavel: exclua e lance outro');
END;
