# PROGRESSO — ERP La Vie en Parfum v2

## Status das partes

| Parte | Título | Status | Data |
|---|---|---|---|
| 1 | Fundação técnica | ✅ concluída | 2026-11-26 |
| 2 | Migração dos dados legados | ⏳ | |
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

---

## Pendências / ideias para depois

- Na execução do `pytest`, o Starlette 1.10 emite `StarletteDeprecationWarning` sugerindo `httpx2` em vez de `httpx`; mantido `httpx` conforme a Stack definida em `PROJETO.md §3` (avaliar apenas se o usuário aprovar troca futura).
- `senha_hash` e `secret_key` na tabela `config` serão gerados automaticamente no primeiro start na Parte 3.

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
