# Roteiro de Virada Definitiva — Sistema v1 → v2

> **Leia com calma antes de começar.** Este roteiro foi feito para a migração oficial do sistema antigo (v1) para o novo **ERP La Vie en Parfum v2** sem risco de perda de dados.
> O banco antigo (`sistema.db`) **nunca é alterado** pelo script de migração — ele é lido apenas em modo somente leitura.

---

## Checklist do dia da virada

### Passo 1 — Fechar o sistema v1 em TODOS os computadores
- [ ] Feche o sistema antigo (v1) no **1º PC** e no **2º PC**.
- [ ] Olhe o ícone do **Google Drive** perto do relógio do Windows em ambos os computadores e aguarde até aparecer **"Tudo atualizado"** (sem setinhas girando).
- [ ] A partir deste momento, **não lance mais nada no sistema v1**.

---

### Passo 2 — Fazer cópia de segurança manual do banco v1
- [ ] No Google Drive (ou em um pendrive/pasta fora do Drive, como `Documentos`), crie uma pasta chamada **`Backup_v1_Final`**.
- [ ] Copie o arquivo `G:\Meu Drive\SISTEMA LAVIE\sistema.db` para dentro de **`Backup_v1_Final\`**.
- [ ] Se quiser ainda mais tranquilidade, renomeie a cópia para `sistema_v1_final_AAAA-MM-DD.db`.

---

### Passo 3 — Criar a pasta limpa de dados do sistema v2 no Google Drive
- [ ] Abra o Google Drive (`G:\Meu Drive\`).
- [ ] Crie uma pasta nova e vazia chamada **`LaVie_Dados`**:
  ```text
  G:\Meu Drive\LaVie_Dados
  ```
- [ ] Confirme que a pasta antiga (`G:\Meu Drive\SISTEMA LAVIE`) continua separada e intacta.

---

### Passo 4 — Rodar a migração oficial dos dados (v1 → v2)
- [ ] Abra o Prompt de Comando (ou PowerShell) dentro da pasta do projeto **La Vie v2** (por exemplo, `V:\LAVIE V2` ou `C:\LaVie_ERP`).
- [ ] Execute o comando abaixo:

```bat
.venv\Scripts\python scripts\migrar_legado.py --origem "G:\Meu Drive\SISTEMA LAVIE\sistema.db" --destino "G:\Meu Drive\LaVie_Dados\lavie.db"
```

- [ ] Aguarde a mensagem **`=== Migracao Legado -> v2: SUCESSO ===`**.
- [ ] Se aparecer qualquer erro, **pare** e não avance para o próximo passo até analisar a mensagem.

---

### Passo 5 — Conferir o relatório da migração e a integridade do banco
- [ ] Abra o arquivo gerado em `G:\Meu Drive\LaVie_Dados\relatorio_migracao.md` e confira:
  - Contagens de produtos, clientes, vendedores, vendas e despesas (`legado = novo`).
  - Soma total de vendas por ano e geral com diferença `0,0000`.
  - Valores de contas a receber e a pagar pendentes batendo com o v1.
- [ ] Rode a verificação oficial de integridade no banco recém-criado:

```bat
.venv\Scripts\python scripts\verificar_integridade.py --banco "G:\Meu Drive\LaVie_Dados\lavie.db"
```

- [ ] Confirme no final: **`RESULTADO: TUDO OK (7/7 verificações verdes)`**.

---

### Passo 6 — Configurar o `.env` para modo Produção (`prod`)
- [ ] Abra o arquivo **`.env`** na pasta do projeto v2 (com o Bloco de Notas).
- [ ] Ajuste (ou confirme) as linhas abaixo:

```env
MODO=prod
DATA_DIR=G:\Meu Drive\LaVie_Dados
LEGADO_DB=G:\Meu Drive\SISTEMA LAVIE\sistema.db
PORTA=8765
JANELA=tela_cheia
GERAR_CUSTOS_FIXOS_INICIO=1
```

- [ ] Salve e feche o arquivo `.env`.

---

### Passo 7 — Criar o atalho, abrir o sistema e fazer os ajustes iniciais
- [ ] Crie o atalho na Área de Trabalho executando:

```bat
.venv\Scripts\python scripts\criar_atalho.py
```

- [ ] Dê duplo clique no atalho **"La Vie en Parfum"** na Área de Trabalho.
- [ ] Entre com a senha inicial **`lavie123`**.
- [ ] Faça uma conferência rápida das telas principais:
  - [ ] **Dashboard (`/`)**: confira faturamento, despesas e lucros (Competência e Caixa).
  - [ ] **Pedidos (`/pedidos`)**: confira os pedidos mais recentes e o próximo número de pedido.
  - [ ] **Despesas (`/despesas`)** e **Custos fixos (`/custos-fixos`)**: confira despesas pendentes e custos fixos ativos.
  - [ ] **Estoque (`/estoque`)**: confira produtos com alerta de estoque baixo/negativo.
- [ ] Faça os **3 ajustes recomendados pós-migração**:
  1. **Cartões de crédito (`/financeiro/cartoes`)**: preencha o **dia de fechamento**, **dia de vencimento** e **conta de pagamento** dos cartões (ex.: `ITAÚ - Larissa Ramos`), pois o sistema v1 não guardava essas datas.
  2. **Contas bancárias (`/financeiro/contas`)**: informe o **saldo inicial** e a **data de referência** de cada conta bancária para que o extrato reflita o saldo real atual.
  3. **Configurações (`/config`)**: troque a senha inicial `lavie123` por uma senha pessoal em **Segurança**, confira o nome da empresa e clique em **Fazer backup manual agora** para testar.
- [ ] Verifique no topo direito se a pílula mostra **🟢 Sincronizado** (ou clique nela → **Sincronizar agora**).
- [ ] Feche a janela do sistema e aguarde o ícone do Google Drive concluir o envio para a nuvem.

---

### Passo 8 — Configurar o 2º computador
> Faça este passo somente depois que o 1º PC tiver enviado o código atualizado para o GitHub, fechado o sistema e o Google Drive tiver sincronizado `LaVie_Dados\lavie.db`.

#### Jeito mais fácil (usando o Antigravity no 2º PC — sem digitar nenhum comando!)
1. Abra o **Antigravity** no 2º PC.
2. Copie e cole exatamente o texto abaixo no chat do Antigravity e aperte Enter:

```text
Configure o ERP La Vie en Parfum v2 neste computador automaticamente para mim:
1. Clone o repositório https://github.com/daviramos97/LAVIE-V2.git em C:\LaVie_ERP
2. Entre em C:\LaVie_ERP e rode setup.bat
3. Descubra em qual letra de unidade está a pasta "Meu Drive\LaVie_Dados" do Google Drive neste computador (normalmente G:\Meu Drive\LaVie_Dados)
4. Configure o arquivo C:\LaVie_ERP\.env com MODO=prod, DATA_DIR apontando para essa pasta LaVie_Dados, PORTA=8765, JANELA=tela_cheia e GERAR_CUSTOS_FIXOS_INICIO=1
5. Rode .venv\Scripts\python scripts\criar_atalho.py para criar o atalho "La Vie en Parfum" na minha Área de Trabalho
6. Me avise quando o atalho estiver pronto para eu clicar e abrir.
```

3. Assim que o Antigravity avisar que terminou, dê duplo clique no atalho **"La Vie en Parfum"** na Área de Trabalho do 2º PC e entre com a sua senha!

#### (Alternativa manual via terminal, caso prefira)
- [ ] Clone o projeto do GitHub no 2º PC:
  ```bat
  git clone https://github.com/daviramos97/LAVIE-V2.git "C:\LaVie_ERP"
  ```
- [ ] Entre na pasta `C:\LaVie_ERP` e dê duplo clique em **`setup.bat`**.
- [ ] Edite o arquivo **`.env`** no 2º PC apontando para a **mesma pasta do Google Drive**:
  ```env
  MODO=prod
  DATA_DIR=G:\Meu Drive\LaVie_Dados
  PORTA=8765
  JANELA=tela_cheia
  GERAR_CUSTOS_FIXOS_INICIO=1
  ```
  *(Troque `G:` pela letra do Google Drive neste computador, se for diferente.)*
- [ ] Crie o atalho na Área de Trabalho:
  ```bat
  .venv\Scripts\python scripts\criar_atalho.py
  ```
- [ ] Abra pelo atalho **"La Vie en Parfum"**, entre com a nova senha configurada no Passo 7 e confirme que os dados (cartões, contas e configurações) já vieram atualizados do 1º PC!

---

### Passo 9 — Rede de segurança de 15 dias
- [ ] **Não apague** a pasta antiga `G:\Meu Drive\SISTEMA LAVIE` nem a pasta `Backup_v1_Final\` imediatamente.
- [ ] Mantenha o sistema v1 guardado apenas para **consulta (somente leitura)** durante **15 dias** de uso normal no v2.
- [ ] Se durante os 15 dias tudo estiver funcionando perfeitamente e os números conferirem, arquive a pasta antiga (`SISTEMA LAVIE`) em um local de backup histórico (ou compacte em `.zip`).

---

## Em caso de dúvida ou imprevisto no dia a dia

- **Esqueceu aberto no outro PC?** O sistema avisa qual computador está com o banco aberto. Feche no outro PC primeiro; se o outro PC travou ou desligou sem fechar, após 5 minutos a trava expira automaticamente (ou o launcher permite assumir após confirmar que o outro PC está fechado).
- **Internet caiu?** Continue usando normalmente! A pílula fica vermelha (`Pendente`) e tudo fica salvo no computador local; assim que o Google Drive reconectar, clique em **Sincronizar agora** (ou feche o app normalmente).
- **Quer conferir a saúde do banco a qualquer momento?** Abra **Sistema → Integridade** no menu lateral e clique em **Executar verificação agora**.
