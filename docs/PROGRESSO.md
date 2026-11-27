# PROGRESSO — ERP La Vie en Parfum v2

## Status das partes

| Parte | Título | Status | Data |
|---|---|---|---|
| 1 | Fundação técnica | ✅ concluída | 2026-11-26 |
| 2 | Migração dos dados legados | ✅ concluída | 2026-11-26 |
| 3 | Interface base + login | ⏳ | |
| 4 | Cadastros | ⏳ | |
| 5 | Vendas: núcleo + PDV | ⏳ | |
| 6 | Central de pedidos | ⏳ | |
| 7 | Despesas + custos fixos | ⏳ | |
| 8 | Financeiro + comissões | ⏳ | |
| 9 | Dashboard | ⏳ | |
| 10 | Launcher + sincronização Google Drive | ⏳ | |
| 11 | Configurações, integridade e virada | ⏳ | |

---

## Como rodar (dev)

**Jeito fácil (duplo clique, sem terminal):**
1. Dê duplo clique em `setup.bat` (só na primeira vez).
2. Dê duplo clique em `scripts\rodar_testes.bat` para validar que todos os testes passam.
3. Dê duplo clique em `scripts\abrir_dev.bat` para subir o sistema e abrir o navegador automaticamente.

**Via terminal:**
```bat
setup.bat
.venv\Scripts\python -m pytest
.venv\Scripts\python -m uvicorn app.main:app --port 8765 --reload
```

Depois, abrir `http://127.0.0.1:8765/saude`.

---

## Decisões tomadas (com data)

- **2026-11-26 (Parte 1):** Views SQL (`vw_situacao_venda` e `vw_situacao_despesa`) foram mapeadas em `app/models.py` como objetos `Table` somente leitura em um `MetaData` dedicado (`views_metadata`), permitindo consultas tipadas via `select(vw_situacao_venda)` sem misturar views às tabelas físicas de `Base.metadata`.
- **2026-11-26 (Parte 1):** Incluído `python-multipart==0.0.34` em `requirements.txt` por ser dependência obrigatória do FastAPI para `Form()` (previsto em `PROJETO.md §3`).
- **2026-11-26 (Parte 1):** Pasta `DOCS` normalizada para `docs` para manter consistência com `PROJETO.md §4` e GitHub/Linux.
- **2026-11-26 (Parte 1):** Criados `scripts/abrir_dev.bat` e `scripts/rodar_testes.bat` a pedido do usuário para permitir testar e abrir o sistema com duplo clique, sem usar terminal.
- **2026-11-26 (Parte 2):** Definido algoritmo de hash de senha em `app/services/auth.py` (`hashlib.scrypt` com salt aleatório de 16 bytes, formato `scrypt$N$r$p$salt$hash`) para reutilização na Parte 3.
- **2026-11-26 (Parte 2):** Em custos fixos legados com competência duplicada (`Recarga Vivo` Ref. `11/2026`, despesas `#583` e `#587`), o primeiro registro recebe `custo_fixo_id` e o duplicado mantém `tipo='FIXA'` e `competencia='2026-11'` com `custo_fixo_id=NULL` para respeitar `UNIQUE(custo_fixo_id, competencia)` sem perder a despesa.
- **2026-11-26 (Parte 2):** Aprovadas pelo usuário e salvas em `scripts/mapa_legado.json` as correções dos 5 fornecedores com encoding quebrado (`Cartão de visita`, `Decoração (evento)`, `Essência`, `Honorários Lari`, `Juros máquina`) e a unificação de `Adesivo (200uni)`/`Adesivo (23uni)`/`Adesivos p/ Hidratante` → `Adesivos` e `CH Woman` → `Essência CH Woman`.

---

## Pendências / ideias para depois

- Na execução do `pytest`, o Starlette 1.10 emite `StarletteDeprecationWarning` sugerindo `httpx2` em vez de `httpx`; mantido `httpx` conforme a Stack definida em `PROJETO.md §3` (avaliar apenas se o usuário aprovar troca futura).
- `secret_key` na tabela `config` será gerado automaticamente no primeiro start na Parte 3 (`senha_hash` já populada pela migração para `lavie123`).
- `cartoes_credito.dia_fechamento` e `dia_vencimento` foram migrados como `NULL` e deverão ser configurados pelo usuário após a Parte 4.

---

## Log por parte

### Parte 1 — Fundação técnica

**O que foi feito:**
- Inicializado repositório Git, criado `.gitignore`, `.env.example`, `requirements.txt` (versões fixadas) e `setup.bat` funcional do zero.
- Montada a estrutura completa de diretórios conforme `PROJETO.md §4`.
- Implementados `app/config.py`, `app/db.py` (PRAGMAs + função SQL `norm()` + `transacao()`), `app/migrar.py` (transacional com backup `.antes-v{N}.bak`), `migrations/0001_schema_inicial.sql` (schema canônico + seed inicial), `app/models.py` (SQLAlchemy 2.0 tipado + views somente leitura), `app/enums.py`, `app/erros.py`, `app/util/` (`dinheiro.py`, `datas.py`, `texto.py`), `app/web.py` e `app/main.py` (lifespan, logging rotativo, `/static`, filtros Jinja, handlers de erro e `GET /saude`).
- Criada suíte de testes em `tests/` (76 testes passando): `test_dinheiro.py`, `test_datas.py`, `test_texto.py`, `test_schema.py`, `test_integridade_db.py`, `test_migrar.py` e `test_saude.py`.

**Como testar:**
```bat
setup.bat
.venv\Scripts\python -m pytest
.venv\Scripts\python -m uvicorn app.main:app --port 8765 --reload
# abrir http://127.0.0.1:8765/saude
```

### Parte 2 — Migração dos dados legados

**O que foi feito:**
- Criado `app/services/auth.py` (`gerar_hash_senha`, `verificar_senha` com `hashlib.scrypt` + salt aleatório e `SENHA_INICIAL = "lavie123"`).
- Implementado `scripts/migrar_legado.py` (modularizado em `_migrar_conversoes.py`, `_migrar_cadastros.py`, `_migrar_vendas.py`, `_migrar_despesas.py`, `_migrar_verificacao.py` e `_migrar_relatorio.py`, todos abaixo de 320 linhas): leitura estrita `mode=ro`, carga em arquivo temporário dentro de uma única transação, backup `.bak` com `--forcar`, verificações críticas/informativas e geração de `relatorio_migracao.md`.
- Criado `scripts/mapa_legado.json` com unificações aprovadas pelo usuário (para valer também na virada da Parte 11).
- Criada suíte `tests/test_migracao_legado.py` cobrindo todas as peculiaridades do legado, CLI (`--forcar`/`.bak`/idempotência), falha crítica e `auth.py` (80 testes passando no total).

**Resumo dos números da migração real (`G:\Meu Drive\SISTEMA LAVIE\sistema.db` → `dados_dev\lavie.db`):**
- `produtos`: 200 (10 códigos duplicados renomeados; estoque 100% reconciliado via triggers, incluindo 5 negativos)
- `clientes`: 345 · `vendedores`: 14 · `contas_bancarias`: 2 · `cartoes_credito`: 1 · `custos_fixos`: 4
- `fornecedores`: 26 → 49 (23 criados automaticamente após unificações) · `categorias_despesa`: 8 (`Insumoms` → `Insumos`)
- `vendas`: 844 (`venda_itens`: 902; 184 pedidos `HIST-*` renumerados como `PED-0911`..`PED-1094`; `proximo_numero_pedido = 1095`; 1 frete ajustado `+R$ 0,10` em `PED-0610`; 2 vendas com `nan` → `vendedor_id = NULL`)
- `despesas`: 489 (27 sem lançamento receberam 1 parcela; 1 custo fixo duplicado em `2026-11` tratado com `custo_fixo_id = NULL`; arredondamento `21.875` → `R$ 21,88`)
- `fechamentos_comissao`: 37 vinculados às despesas `COMISSAO` (valor histórico preservado) + 127 com comissão `R$ 0,00` (sem despesa vinculada)
- **Total de vendas (2018–2026):** `R$ 59.501,84` (diferença exata `0,0000` em todos os anos)
- **Pendentes:** A receber `R$ 2.067,00` (`+0,0000`) · A pagar `R$ 2.687,47` (`+0,0000`) · Divergências de status: `0`
- **Integridade:** `foreign_key_check` vazio, `integrity_check = ok`, re-execução `--forcar` idêntica, `sistema.db` intacto.

**Como testar:**
```bat
.venv\Scripts\python -m pytest
.venv\Scripts\python scripts\migrar_legado.py --origem "G:\Meu Drive\SISTEMA LAVIE\sistema.db" --destino dados_dev\lavie.db --forcar
```
