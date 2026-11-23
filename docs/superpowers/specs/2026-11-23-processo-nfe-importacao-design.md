# Processo de Importação e Emissão de NF-e de Entrada de Importação — Design Specification

**Data:** 2026-11-23  
**Projeto:** ERP Talatto  
**Escopo:** Módulo dedicado de Processos de Importação + Motor Tributário/Rateio Aduaneiro + Extensão da Engine NF-e (`tpNF = 0`, CFOP `3.xxx`, tags `<DI>`/`<adi>`, `<II>`) + Integração Automática de Estoque (*Landed Cost*) e Contas a Pagar.

---

## 1. Intenção e Motivação (*Intent & Why*)

O ERP Talatto já possui emissão de NF-e de saída/devolução (`backend/app/core/service/nfe_service.py` com `pynfe` + injeção `lxml`), tabela de regras tributárias (`Tributacao` em `backend/app/core/db/models.py`) e importação de XML de NF-e nacional recebida (`nfe_recebidas`). Contudo, **não existe suporte para operações de importação**:
- Não é possível cadastrar exportadores estrangeiros (`EX`, `idEstrangeiro`, `cPais`, `xPais`) porque `Cadastro` exige CPF/CNPJ e CEP de 8 dígitos.
- Não há estrutura para Declaração de Importação (**DI**), **DUIMP**, **Importação Simplificada/Courier** ou **Conta e Ordem / Encomenda (Trading)**.
- O motor fiscal não calcula tributos aduaneiros (II, IPI, PIS-Importação, COFINS-Importação, ICMS-Importação "por dentro", FCP/DIFAL/isenções) nem rateia despesas aduaneiras (AFRMM, Siscomex, Capatazia, Frete/Seguro Internacional, Despachante).
- A engine NF-e não emite `tpNF = 0` para importação, não gera `<prod><DI><adi>`, `<imposto><II>` nem `<ICMSTot><vII>`.
- Não há entrada automática no estoque com cálculo de *Landed Cost* nem geração automática de Contas a Pagar para fornecedor estrangeiro, impostos e despachante.

Este projeto cria um **fluxo completo, guiado por etapas (*Wizard/Stepper*) e auditável** em um módulo dedicado **"Processos de Importação"**, culminando na emissão da NF-e de Entrada de Importação, entrada no estoque com custo real e geração dos títulos financeiros.

---

## 2. Objetivos, Não-Objetivos e Anti-Objetivos

### Objetivos (*Goals*)
1. **Módulo dedicado de Processos de Importação** com ciclo de vida explícito: `Rascunho` → `Em Conferência / Desembaraço` → `Pronto para Emissão` → `NF-e Emitida (Concluído)` / `Cancelado`.
2. **Suporte às 4 modalidades:** DI Tradicional, DUIMP, Importação Simplificada / Courier / Remessa Expressa, e Importação por Conta e Ordem / Encomenda (Trading).
3. **Passo 1 com Importação Inteligente + Preenchimento Assistido:** parser de **XML da DI (Siscomex)** e **JSON/XML da DUIMP (Portal Único)**, além de fluxo manual assistido (especialmente para Courier/Simplificada).
4. **Câmbio e Moeda Estrangeira:** taxa de câmbio (PTAX / taxa da DI) na capa do processo com conversão automática dos valores unitários e totais de moeda estrangeira (USD, EUR, etc.) para BRL.
5. **Motor de Rateio e Tributação Aduaneira:**
   - Cálculo de **II**, **IPI**, **PIS-Importação**, **COFINS-Importação**, **ICMS-Importação ("por dentro")**, **FCP** e tratamento de **isenção/diferimento/DIFAL** conforme regra tributária.
   - Rateio configurável de despesas aduaneiras (**AFRMM**, **Siscomex**, **Capatazia**, **Frete Internacional**, **Seguro Internacional**, **Despachante** e outras) entre os itens por **Valor Aduaneiro**, **Peso Líquido** ou **Quantidade**.
6. **Emissão NF-e 4.00 na Engine Existente:** estender `NFeService.emitir_nfe` (`backend/app/core/service/nfe_service.py`) para gerar `Pedido` com `natureza_operacao = 0` (`tpNF = 0`), `tipo_operacao = importacao`, `CFOP 3.xxx`, destinatário/remetente `EX` (`idEstrangeiro`, `cPais`, `xPais`), tags `<DI>`/`<adi>`, `<II>`, `<ICMSTot><vII>` e observações legais no `infCpl` / DANFE.
7. **Integração Pós-Autorização (Estoque + Financeiro):**
   - **Estoque (`models.Estoque` + `Produto.custo`):** dar entrada dos itens com cálculo de **Landed Cost** respeitando o `Empresa.crt` (Lucro Real/Presumido desconta créditos recuperáveis de IPI/PIS/COFINS/ICMS do custo; Simples Nacional incorpora todos os tributos ao custo).
   - **Contas a Pagar (`models.Conta`):** gerar títulos `A Pagar` distintos para Fornecedor Estrangeiro (convertido em BRL), Impostos Aduaneiros/DARF/GNRE e Despachante Aduaneiro.
8. **UI/UX de Alto Padrão (sem *AI slop*):** construída sobre o design system do ERP Talatto (React 18, Tailwind CSS, Headless UI, Lucide React), com hierarquia visual clara, densidade informacional adequada para conferência fiscal, estados vazios/erro úteis e feedback transparente de cálculos.

### Não-Objetivos (*Non-Goals*)
- Integração direta via API/certificado com o Portal Único Siscomex para transmissão ou consulta automática da DI/DUIMP em tempo real (neste escopo, a entrada é via upload de XML/JSON oficial ou digitação assistida).
- Controle de variação cambial multi-evento entre fechamento de contrato de câmbio e desembaraço (usa-se a taxa única da capa do processo/DI).
- Alteração de fluxos já existentes de NF-e de venda nacional, devolução ou importação de XML nacional (`nfe_recebidas`).

### Anti-Objetivos (*Anti-Goals*)
- **Não** sobrecarregar a tabela `pedidos` com dezenas de colunas específicas de DI/DUIMP; o processo de importação tem entidades próprias e gera/vincula o `Pedido` fiscal no momento da emissão.
- **Não** quebrar a validação de CPF/CNPJ/CEP para cadastros nacionais ao permitir exportadores estrangeiros (`EX`).
- **Não** gerar interface genérica de dashboard com cartões decorativos desnecessários — o foco é clareza operacional e conferência fiscal linha a linha.

---

## 3. Restrições Técnicas e Arquiteturais (*Constraints*)

- **Backend:** Python / FastAPI / SQLAlchemy (`backend/app/core/db/models.py`, `schemas.py`), engine NF-e baseada em `pynfe` + injeção `lxml` pós-serialização em `backend/app/core/service/nfe_service.py`.
- **Banco de Dados:** Novas tabelas/colunas devem respeitar o padrão multi-tenant (`id_empresa`, `id_sequencial`) e migrações/compatibilidade do projeto.
- **XSD NF-e 4.00:** A ordem das tags no XML SEFAZ é estrita:
  - Dentro de `<prod>`: `<DI>` (com `<adi>` dentro) deve respeitar a posição exata do schema NF-e 4.00.
  - Dentro de `<imposto>`: `<II>` (`vBC`, `vDespAdu`, `vII`, `vIOF`) deve ficar entre `<IPI>` e `<PIS>`.
  - Dentro de `<ICMSTot>`: `<vII>` deve estar na posição correta do schema junto a `vBC`, `vICMS`, `vProd`, `vOutro`, `vNF`.
- **Frontend:** React 18, Tailwind CSS 3.4.3, Headless UI (`@headlessui/react`), Lucide React, seguindo rotas protegidas por `PermissionRoute.jsx` e navegação em `MainLayout.jsx`.

---

## 4. Arquitetura e Fluxo Decididos (*The How*)

### 4.1 Modelo de Dados (Backend)
1. **Extensão de `Cadastro` (`models.py` / `schemas.py`):**
   - Adicionar `id_estrangeiro` (`String`, opcional), `codigo_pais` (`String(4)`, ex.: `"2496"` EUA, `"1600"` China) e `nome_pais` (`String`, ex.: `"ESTADOS UNIDOS"`).
   - **Decisão Técnica (Arquiteto):** Tornar `cpf_cnpj` e `cep` `nullable=True` no banco de dados (mantendo validação estrita para cadastros nacionais e permitindo nulo/vazio exclusivamente quando `estado == EstadoEnum.EX`), exigindo `codigo_pais`/`nome_pais` válidos (diferentes de Brasil `1058`). Suportar os campos `EX` tanto no cadastro rápido do Wizard quanto na tela padrão de `Cadastros`.
2. **Extensão de Enums e Estoque:**
   - `RegraTipoOperacaoEnum`: adicionar `importacao = "Importação"`.
   - **`Estoque.quantidade` (`models.py`):** Migrar `quantidade` de `Integer` para `Numeric(15, 4)` (Decimal) para suportar frações comuns em importação (`kg`, `m`, `m²`, `m³`), mantendo compatibilidade com quantidades inteiras existentes.
3. **Novas Entidades de Importação:**
   - `ProcessoImportacao` (`processos_importacao`): capa do processo (`id_empresa`, `id_sequencial`, `numero_processo`, `modalidade` [`DI`, `DUIMP`, `SIMPLIFICADA_COURIER`, `CONTA_ORDEM_ENCOMENDA`], `status` [`rascunho`, `conferencia`, `pronto_emissao`, `nfe_emitida`, `cancelado`], `id_fornecedor` [FK `cadastros`], `id_despachante` [FK `cadastros`, opcional], `id_adquirente_encomendante` [FK `cadastros`, opcional para Trading — onde o ERP atua como Importadora/Trading emitindo a NF-e de Entrada com `tpIntermedio=2/3`, `CNPJ` e `UFTerceiro`, encerrando o processo na entrada], `moeda` [`USD`, `EUR`, etc.], `taxa_cambio`, `criterio_rateio` [`valor`, `peso`, `quantidade`], dados da DI/DUIMP [`numero_di`, `data_registro`, `local_desembaraco`, `uf_desembaraco`, `data_desembaraco`, `via_transporte`, `valor_afrmm`, `tipo_intermedio`, `cnpj_terceiro`, `uf_terceiro`, `codigo_exportador`], despesas aduaneiras detalhadas [`valor_frete_intl`, `valor_seguro_intl`, `valor_siscomex`, `valor_capatazia`, `valor_despachante`, `outras_despesas_aduaneiras`], totais calculados, `id_pedido_nfe` [FK `pedidos`, preenchido ao gerar/emitir NF-e], `xml_origem` / `payload_origem`, flags de idempotência para estoque/financeiro).
   - `ProcessoImportacaoAdicao` (`processos_importacao_adicoes`): `nAdicao`, `ncm`, `aliquota_ii`, `aliquota_ipi`, `aliquota_pis`, `aliquota_cofins`, `aliquota_icms`, `aliquota_fcp`, `reducao_bc_icms`, `beneficio_fiscal` / `diferimento`.
   - `ProcessoImportacaoItem` (`processos_importacao_itens`): vínculo com `id_produto` (FK `produtos`), `id_adicao`, `nSeqAdic`, `codigo_fabricante`, `quantidade` (`Numeric(15, 4)`), `peso_liquido`, `valor_unitario_moeda`, `valor_aduaneiro_brl`, `rateio_frete`, `rateio_seguro`, `rateio_afrmm`, `rateio_siscomex`, `rateio_despesas_aduaneiras`, bases e valores de `II`, `IOF`, `IPI`, `PIS`, `COFINS`, `ICMS` ("por dentro"), `FCP`, `custo_unitario_landed`, `cfop`, `cst_icms`/`csosn`, `cst_ipi`, `cst_pis_cofins`, `numero_drawback`.

### 4.2 Motor de Cálculo Aduaneiro e *Landed Cost*
- **Conversão:** `Valor FOB Item (BRL) = Valor Unitário Moeda * Quantidade * Taxa Câmbio`. `Valor Aduaneiro (CIF)` = `Valor FOB (BRL) + rateio_frete_intl + rateio_seguro_intl`, que compõe `vBC` do II e `<vProd>` na NF-e.
- **Rateio de Despesas:** proporcional a `valor_aduaneiro_brl`, `peso_liquido` ou `quantidade` (conforme escolha do usuário na capa, com ajuste de arredondamento de centavos no último item para fechamento exato).
- **Tributos em Cascata:**
  1. `II = Valor Aduaneiro * aliq_II`
  2. `IPI = (Valor Aduaneiro + II) * aliq_IPI`
  3. `PIS-Imp = Valor Aduaneiro * aliq_PIS` e `COFINS-Imp = Valor Aduaneiro * aliq_COFINS` (seguindo base vigente na legislação brasileira de importação).
  4. **ICMS-Importação ("por dentro"):**
     $$\text{BC}_{\text{ICMS}} = \frac{\text{Valor Aduaneiro} + \text{II} + \text{IPI} + \text{PIS} + \text{COFINS} + \text{AFRMM} + \text{Siscomex} + \text{Outras Desp. Aduaneiras SEFAZ}}{1 - (\text{aliq\_ICMS}_{\text{efetiva}} + \text{aliq\_FCP})}$$
     - **Decisão Técnica (Arquiteto):** Quando houver `reducao_bc_icms`, aplica-se a alíquota efetiva no denominador ($\text{aliq\_ICMS}_{\text{efetiva}} = \text{aliq\_ICMS} \times (1 - \text{reducao})$), permitindo ajuste manual na tabela de conferência do Passo 4 quando exigido por regra estadual específica.
- **Landed Cost (Custo Real Unitário para Estoque):**
  - **Regime Simples Nacional (`CRT 1 ou 2`):** todos os tributos e despesas integram o custo.
  - **Regime Lucro Presumido / Real (`CRT 3 ou 4`):** deduz do custo os tributos recuperáveis (conforme flags de crédito por imposto/regime: IPI, PIS, COFINS, ICMS) e soma Valor Aduaneiro + II + despesas aduaneiras + tributos não recuperáveis.

### 4.3 Engine NF-e (`NFeService`), Composição `<ICMSTot>` e Integrações Pós-Autorização
- **Geração do Pedido Fiscal (Isolado de Vendas):** Ao avançar para emissão, cria/atualiza `models.Pedido` com `natureza_operacao = 0`, `tipo_operacao = RegraTipoOperacaoEnum.importacao`, itens mapeados com `CFOP 3.xxx` (ex.: `3101`, `3102`, `3949`).
  - **Decisão Técnica (Arquiteto):** `NFeService.emitir_nfe` deve ignorar `_executar_integracoes_faturamento` (Mercado Livre, Intelipost, e-mail de venda) e não enviar o pedido para fila de expedição/vendas quando `tipo_operacao == importacao`.
- **Composição `<ICMSTot>` e Extensão de `emitir_nfe`:**
  - `<vProd>` representa o **Valor Aduaneiro (CIF = FOB + Frete Intl + Seguro Intl)**.
  - `<vII>` e `<vIPI>` são somados ao `<vNF>`.
  - PIS-Importação, COFINS-Importação, AFRMM, Siscomex e outras despesas acessórias são componíveis em `<vOutro>` (com controle transparente na conferência) para fechamento exato da equação SEFAZ (`vNF = vProd - vDesc - vICMSDeson + vST + vFCPST + vFrete + vSeg + vOutro + vII + vIPI + vServ`), evitando Rejeição 610.
  - Suportar `tp_nf = 0` quando `pedido.natureza_operacao == 0` ou `tipo_operacao == importacao`.
  - Tratar destinatário `EX` (`idEstrangeiro`, `cPais`, `xPais`, sem exigência de CPF/CNPJ/CEP brasileiro).
  - Injetar via `lxml` no XML 4.00: `<DI>` + `<adi>` em `<prod>`, `<II>` em `<imposto>`, `<vII>` em `<ICMSTot>`, além de `infCpl` padronizado com número da DI/DUIMP, local de desembaraço e discriminação de tributos/despesas.
  - Atualizar `FaturamentoModal.jsx` para mapear `ufDestino === 'EX'` → `'Exterior'`.
- **Pós-Autorização SEFAZ (Transacional e Idempotente):**
  - **Estoque (`models.Estoque` + Custo Médio Ponderado):** inserir registros em `models.Estoque` (`situacao = Entrada`, `quantidade = Numeric(15,4)`, `lote = f"IMP_{numero_di}_{processo.id_sequencial}"`) e atualizar `Produto.custo` utilizando **Custo Médio Ponderado**:
    $$\text{Novo Custo} = \frac{(\text{Saldo Atual} \times \text{Custo Atual}) + (\text{Qtd Importada} \times \text{Landed Cost Unitário})}{\text{Saldo Atual} + \text{Qtd Importada}}$$
    (com salvaguarda para saldo atual $\le 0$, adotando diretamente o `custo_unitario_landed`).
  - **Contas a Pagar (`models.Conta`):** gerar até **4 títulos separados** `A Pagar` (`Em Aberto`), com seleção de `id_classificacao_contabil` (Plano de Contas) e `id_fornecedor` no Passo 5 (sugerindo/criando automaticamente cadastros padrão para **Receita Federal** e **SEFAZ** quando não existirem):
    1. Fornecedor Estrangeiro (valor mercadoria em BRL);
    2. DARF Federal (II + IPI + PIS-Imp + COFINS-Imp + Taxa Siscomex);
    3. GNRE / ICMS Estadual (ICMS-Imp + FCP);
    4. Despachante / Outras despesas aduaneiras (se informado).
  - **Cancelamento / Estorno:** Se a NF-e de Importação autorizada for cancelada na SEFAZ, o processo estorna automaticamente o lançamento de `Estoque` (lançando saída de estorno ou removendo o lote conforme padrão do módulo, recalculando/restaurando o custo anterior armazenado no snapshot do processo) e cancela os títulos em `models.Conta` que ainda estejam `Em Aberto`. Caso exista algum título já `Pago`, o cancelamento automático é bloqueado com mensagem clara para regularização financeira prévia.

### 4.4 Experiência do Usuário (*Wizard/Stepper* — Frontend)
- Nova rota `/importacoes` (e `/importacoes/:id`) no `MainLayout.jsx` e `App.jsx` com `PermissionRoute`.
- **Tela de Listagem:** filtros por status, modalidade (`DI`, `DUIMP`, `Courier`, `Trading`), número DI/DUIMP, fornecedor e período; ações rápidas (continuar rascunho, visualizar NF-e/DANFE).
- **Wizard em 5 Etapas Claras:**
  1. **Origem & Capa:** Upload de XML da DI / JSON-XML DUIMP (com preview automático do que foi extraído) ou início manual; seleção da modalidade, fornecedor estrangeiro (`EX`), moeda e taxa de câmbio.
  2. **Dados Aduaneiros & Despesas:** Dados de desembaraço (local, UF, data, via de transporte, AFRMM, intermedio/Trading) + bloco de despesas aduaneiras + seleção do critério de rateio (`Valor`, `Peso`, `Quantidade`).
  3. **Adições & Itens (Vínculo ERP + Conferência):** Mapeamento de cada item da DI/DUIMP para um `Produto` do ERP (com criação/vínculo rápido), edição de NCM, CFOP `3.xxx` e alíquotas por adição.
  4. **Simulação Tributária & Landed Cost:** Tabela detalhada com breakdown por item (Valor Aduaneiro, Rateios, II, IPI, PIS, COFINS, ICMS "por dentro", Custo Unitário Final vs. Custo Atual do Produto) + resumo total da NF-e.
  5. **Integração & Emissão SEFAZ:** Configuração de vencimentos para Contas a Pagar, opção de movimentar Estoque/Financeiro, botão de pré-visualização/emissão da NF-e e download imediato de XML + DANFE.

---

## 5. O Que Fica a Cargo do Construtor (*Left to the Builder*)

- Detalhes de migração de banco de dados (Alembic / scripts de schema utilizados pelo repositório).
- Mapeamento exato dos campos específicos de cada versão de layout XML da DI (Siscomex) e JSON/XML da DUIMP (Portal Único), incluindo testes unitários com fixtures reais/sanitizadas de XML/JSON.
- Composição visual detalhada dos componentes React seguindo os tokens de cor, tipografia, espaçamento e padrões de tabela/formulário já existentes em `frontend/src/`.
- Cobertura de testes automatizados (backend `pytest`: parser DI/DUIMP, motor tributário e rateio, geração e validação XSD de XML 4.00 com `<DI>`/`<II>`, idempotência de estoque/contas; frontend: testes/build).

