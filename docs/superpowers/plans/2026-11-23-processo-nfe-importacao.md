# Processo de Importação e Emissão de NF-e de Entrada de Importação Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (or superpowers:executing-plans only if no subagent tool exists) to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implementar o módulo completo de Processos de Importação (DI, DUIMP, Simplificada/Courier, Conta e Ordem/Encomenda), cálculo tributário aduaneiro e *Landed Cost*, extensão da engine NF-e 4.00 (`tpNF=0`, `CFOP 3.xxx`, `<DI>`/`<adi>`, `<II>`), integração automática de Estoque (Custo Médio Ponderado) e Contas a Pagar, e Wizard/Stepper em 5 etapas no frontend React/Tailwind.

**Architecture:** Separação clara em camadas: entidades dedicadas (`ProcessoImportacao`, `ProcessoImportacaoAdicao`, `ProcessoImportacaoItem`) evitam poluir `pedidos`; serviços puros (`importacao_parser.py`, `importacao_calc.py`) isolam parsing XML/JSON e matemática fiscal/aduaneira testável sem SEFAZ; `importacao_service.py` e `nfe_service.py` orquestram emissão `lxml` XSD 4.00, entrada de estoque com custo médio, geração de 4 grupos de títulos em `contas` e estorno idempotente no cancelamento. No frontend, um Wizard em 5 etapas (`ImportacaoWizard.jsx`) opera sobre o design system Tailwind + Headless UI + Lucide do ERP Talatto.

**Tech Stack:** Python 3, FastAPI, SQLAlchemy, Alembic, `pynfe`, `lxml`, `pytest` | React 18, Tailwind CSS 3.4.3, Headless UI, Lucide React.

**Spec:** [2026-11-23-processo-nfe-importacao-design.md](file:///c:/Users/Administrator/Desktop/Trabalho/ERP%20Talatto/docs/superpowers/specs/2026-11-23-processo-nfe-importacao-design.md)

## Global Constraints

- Multi-tenant obrigatório (`id_empresa`, `id_sequencial`) em todas as novas tabelas e consultas.
- `Cadastro` nacional mantém validação estrita de CPF/CNPJ e CEP de 8 dígitos; `cpf_cnpj` e `cep` só são nulos/isentos quando `estado == EstadoEnum.EX`.
- `Estoque.quantidade` deve suportar frações (`Numeric(15, 4)`).
- XML NF-e 4.00 deve respeitar estritamente a ordem XSD: `<DI><adi>` dentro de `<prod>`, `<II>` entre `<IPI>` e `<PIS>` em `<imposto>`, `<vII>` em `<ICMSTot>`, e `vNF = vProd - vDesc - vICMSDeson + vST + vFCPST + vFrete + vSeg + vOutro + vII + vIPI + vServ` (evitando Rejeição 610).
- `Pedido` de importação (`tipo_operacao == importacao`) nunca dispara `_executar_integracoes_faturamento` (Mercado Livre, Intelipost, e-mail de venda) nem entra em fila de expedição.
- Pós-autorização (Estoque + Contas a Pagar) e Cancelamento (Estorno) devem ser transacionais e idempotentes.
- UI/UX seguindo Tailwind + Headless UI + Lucide React do ERP Talatto, sem elementos decorativos genéricos (*AI slop*).

## Review Focus

- **Arredondamento de rateio em centavos:** Soma dos rateios de frete/seguro/AFRMM/Siscomex entre N itens deve fechar exatamente com o total da capa (diferença de arredondamento ajustada no último item). *(Testado na Task 3)*
- **XML da DI com múltiplas adições e múltiplos itens por adição:** Parser deve associar corretamente cada `<mercadoria>` à sua `<adicao>` (`nAdicao`, `nSeqAdic`, NCM, alíquotas) sem perder precisão decimal. *(Testado na Task 2)*
- **Ordem XSD do XML NF-e 4.00 e Rejeição 610:** `<DI>` dentro de `<prod>`, `<II>` entre `<IPI>` e `<PIS>`, `<vII>` em `<ICMSTot>` e fechamento exato de `<vNF>`. *(Testado na Task 4)*
- **Idempotência de Estoque/Financeiro e Bloqueio de Cancelamento com Título Pago:** Reprocessar autorização não duplica `Estoque` nem `Conta`; cancelar com `Conta.situacao == pago` bloqueia o estorno com erro claro. *(Testado na Task 5)*
- **Saldo de estoque zero/negativo no Custo Médio Ponderado:** Quando o saldo atual do produto for `<= 0`, `Produto.custo` deve assumir diretamente `custo_unitario_landed` sem divisão por zero ou distorção. *(Testado na Task 5)*

---

### Task 1: Modelos de Dados, Enums, Schemas e Migração Alembic

**Files:**
- Modify: `backend/app/core/db/models.py`
- Modify: `backend/app/core/db/schemas.py`
- Create: `backend/alembic/versions/<rev>_add_processo_importacao_and_ex_fields.py`
- Test: `backend/tests/test_importacao_models.py`

**Interfaces:**
- Produces:
  - `RegraTipoOperacaoEnum.importacao`
  - `ModalidadeImportacaoEnum` (`DI`, `DUIMP`, `SIMPLIFICADA_COURIER`, `CONTA_ORDEM_ENCOMENDA`)
  - `StatusProcessoImportacaoEnum` (`rascunho`, `conferencia`, `pronto_emissao`, `nfe_emitida`, `cancelado`)
  - `CriterioRateioImportacaoEnum` (`valor`, `peso`, `quantidade`)
  - `Cadastro`: colunas `id_estrangeiro`, `codigo_pais`, `nome_pais`, e `cpf_cnpj`/`cep` `nullable=True` (validação condicional em `schemas.py` para `estado == EX`)
  - `Estoque.quantidade`: `Numeric(15, 4)`
  - Models `ProcessoImportacao`, `ProcessoImportacaoAdicao`, `ProcessoImportacaoItem` + snapshot de custo anterior (`custo_anterior_snapshot` em item ou JSON) e flags `estoque_movimentado`, `financeiro_gerado`

- [ ] **Step 1: Write the failing test**
  Criar `backend/tests/test_importacao_models.py` testando: (a) criação de `CadastroCreate` com `estado="EX"`, `cpf_cnpj=None`, `cep=None`, `codigo_pais="2496"`, `nome_pais="ESTADOS UNIDOS"` passando na validação, enquanto `estado="SP"` com `cpf_cnpj=None` falha; (b) `RegraTipoOperacaoEnum.importacao` disponível; (c) instanciação de `ProcessoImportacao`, `ProcessoImportacaoAdicao`, `ProcessoImportacaoItem` e `Estoque` com `quantidade=Decimal("12.5000")`.

- [ ] **Step 2: Run test to verify it fails**
  Run: `cd backend && pytest tests/test_importacao_models.py -v`
  Expected: FAIL (atributos/enums/modelos inexistentes).

- [ ] **Step 3: Atualizar `models.py`, `schemas.py` e gerar migração Alembic**
  - Adicionar `RegraTipoOperacaoEnum.importacao = "Importação"`, novos enums e tabelas `ProcessoImportacao`, `ProcessoImportacaoAdicao`, `ProcessoImportacaoItem` em `backend/app/core/db/models.py`.
  - Atualizar `Cadastro` (`id_estrangeiro`, `codigo_pais`, `nome_pais`, `cpf_cnpj` e `cep` `nullable=True`) e `Estoque.quantidade` (`Numeric(15, 4)`).
  - Atualizar validadores em `backend/app/core/db/schemas.py` para liberar `cpf_cnpj`/`cep` apenas quando `estado == EstadoEnum.EX` e exigir `codigo_pais != "1058"`.
  - Criar schemas Pydantic para `ProcessoImportacao*` (`Create`, `Update`, `Read`).
  - Gerar/escrever migração Alembic em `backend/alembic/versions/`.

- [ ] **Step 4: Run test to verify it passes**
  Run: `cd backend && pytest tests/test_importacao_models.py -v`
  Expected: PASS.

- [ ] **Step 5: Commit**
  ```bash
  git add backend/app/core/db/models.py backend/app/core/db/schemas.py backend/alembic/versions/ backend/tests/test_importacao_models.py
  git commit -m "feat(importacao): add data models, EX cadastro support, decimal stock and alembic migration"
  ```

---

### Task 2: Parser de XML da DI (Siscomex) e JSON/XML da DUIMP

**Files:**
- Create: `backend/app/core/service/importacao_parser.py`
- Test: `backend/tests/test_importacao_parser.py`

**Interfaces:**
- Produces:
  - `ParsedImportacaoDTO` (dataclass/Pydantic com capa da DI/DUIMP, lista de adições e lista de itens com `nAdicao`, `nSeqAdic`, `ncm`, `descricao`, `quantidade`, `peso_liquido`, `valor_unitario_moeda`, alíquotas `ii`, `ipi`, `pis`, `cofins`, `icms`, `codigo_exportador`, `codigo_fabricante`)
  - `parse_di_xml(xml_bytes: bytes) -> ParsedImportacaoDTO`
  - `parse_duimp_payload(raw_bytes: bytes, content_type: str | None = None) -> ParsedImportacaoDTO`

- [ ] **Step 1: Write the failing test**
  Criar `backend/tests/test_importacao_parser.py` com fixtures realistas em memória: (a) XML de DI Siscomex contendo capa (`numeroDI`, `dataRegistro`, `localDesembaraco`, `ufDesembaraco`, `viaTransporte`, `valorAFRMM`, `frete`, `seguro`), **2 adições** (NCMs e alíquotas distintas) e **3 mercadorias**; (b) payload JSON da DUIMP com identificação, itens e tributos; (c) XML inválido/corrompido lançando `ValueError` descritivo.

- [ ] **Step 2: Run test to verify it fails**
  Run: `cd backend && pytest tests/test_importacao_parser.py -v`
  Expected: FAIL with `ModuleNotFoundError: No module named 'app.core.service.importacao_parser'`.

- [ ] **Step 3: Implementar `importacao_parser.py`**
  Usar `lxml.etree` (com `resolve_entities=False` para segurança XXE) para `parse_di_xml` e `json`/`lxml.etree` para `parse_duimp_payload`, normalizando valores monetários (que no XML da DI vêm em centavos inteiros multiplicados por 100 ou decimais conforme tag) para `Decimal` com precisão.

- [ ] **Step 4: Run test to verify it passes**
  Run: `cd backend && pytest tests/test_importacao_parser.py -v`
  Expected: PASS.

- [ ] **Step 5: Commit**
  ```bash
  git add backend/app/core/service/importacao_parser.py backend/tests/test_importacao_parser.py
  git commit -m "feat(importacao): add DI XML and DUIMP JSON/XML parser"
  ```

---

### Task 3: Motor de Rateio Aduaneiro, Tributação em Cascata e Landed Cost

**Files:**
- Create: `backend/app/core/service/importacao_calc.py`
- Test: `backend/tests/test_importacao_calc.py`

**Interfaces:**
- Consumes: `EmpresaCRTEnum`, `CriterioRateioImportacaoEnum`
- Produces:
  - `calcular_processo_importacao(capa: dict, itens: list[dict], crt: EmpresaCRTEnum) -> CalculoImportacaoResult`

- [ ] **Step 1: Write the failing test**
  Criar `backend/tests/test_importacao_calc.py` cobrindo:
  1. Conversão de moeda estrangeira pela `taxa_cambio` e composição do Valor Aduaneiro (CIF = FOB + Frete Intl + Seguro Intl).
  2. Rateio de despesas (`AFRMM`, `Siscomex`, `Capatazia`, `Despachante`, `Outras`) pelos 3 critérios (`valor`, `peso`, `quantidade`) com soma exata dos centavos ajustada no último item.
  3. Tributação em cascata: `II`, `IPI = (VA + II) * aliq_IPI`, `PIS`, `COFINS`, e `ICMS "por dentro"` com e sem `reducao_bc_icms` (alíquota efetiva no denominador) + `FCP`.
  4. `Landed Cost` unitário: Lucro Real/Presumido (`CRT 3/4`) descontando créditos recuperáveis (IPI, PIS, COFINS, ICMS quando marcados como recuperáveis) vs. Simples Nacional (`CRT 1/2`) incorporando todos os tributos no custo.
  5. Fechamento de totais NF-e (`vProd`, `vII`, `vIPI`, `vOutro`, `vNF`).

- [ ] **Step 2: Run test to verify it fails**
  Run: `cd backend && pytest tests/test_importacao_calc.py -v`
  Expected: FAIL with `ModuleNotFoundError`.

- [ ] **Step 3: Implementar `importacao_calc.py`**
  Implementar toda a matemática usando `decimal.Decimal` (`ROUND_HALF_UP` para 2 casas monetárias e 4 casas para custos unitários), garantindo fechamento de centavos no rateio e transparência de cada componente no retorno.

- [ ] **Step 4: Run test to verify it passes**
  Run: `cd backend && pytest tests/test_importacao_calc.py -v`
  Expected: PASS.

- [ ] **Step 5: Commit**
  ```bash
  git add backend/app/core/service/importacao_calc.py backend/tests/test_importacao_calc.py
  git commit -m "feat(importacao): add customs expense apportionment, tax cascade and landed cost engine"
  ```

---

### Task 4: Extensão da Engine NF-e 4.00 (`NFeService`) para Entrada de Importação

**Files:**
- Modify: `backend/app/core/service/nfe_service.py`
- Test: `backend/tests/test_nfe_importacao_xml.py`

**Interfaces:**
- Consumes: `RegraTipoOperacaoEnum.importacao`, `ProcessoImportacao` / `ProcessoImportacaoItem`
- Produces:
  - Suporte em `NFeService.emitir_nfe` para `tp_nf = 0` quando `tipo_operacao == importacao` ou `natureza_operacao == 0`
  - Suporte a destinatário `EX` (`idEstrangeiro`, `cPais`, `xPais`, sem CPF/CNPJ/CEP)
  - Helpers de injeção `lxml`: `_inject_di_tags`, `_inject_ii_tags`, `_reconcile_icmstot_importacao`
  - Bypass de `_executar_integracoes_faturamento` e fila de expedição quando `tipo_operacao == importacao`

- [ ] **Step 1: Write the failing test**
  Criar `backend/tests/test_nfe_importacao_xml.py` (mockando apenas transmissão SEFAZ/certificado) verificando no XML gerado após serialização + injeção `lxml`:
  1. `<ide><tpNF>0</tpNF>` e `<ide><idDest>3</idDest>`.
  2. `<dest>` com `<idEstrangeiro>`, `<enderDest><UF>EX</UF>`, `<cPais>` e `<xPais>` (sem `<CPF>`/`<CNPJ>`/`<CEP>`).
  3. `<prod><CFOP>3102</CFOP>` e `<prod><DI>` com `<nDI>`, `<dDI>`, `<xLocDesemb>`, `<UFDesemb>`, `<dDesemb>`, `<tpViaTransp>`, `<vAFRMM>`, `<tpIntermedio>`, `<cExportador>`, `<adi>` na posição XSD correta.
  4. `<imposto><II>` (`<vBC>`, `<vDespAdu>`, `<vII>`, `<vIOF>`) posicionado entre `<IPI>` e `<PIS>`.
  5. `<ICMSTot><vII>` presente e `<vNF>` fechando exatamente a equação SEFAZ (sem Rejeição 610).
  6. `_executar_integracoes_faturamento` NÃO é chamado para `tipo_operacao == importacao`.

- [ ] **Step 2: Run test to verify it fails**
  Run: `cd backend && pytest tests/test_nfe_importacao_xml.py -v`
  Expected: FAIL.

- [ ] **Step 3: Atualizar `backend/app/core/service/nfe_service.py`**
  Implementar suporte a `tp_nf = 0` para importação, bypass de validações brasileiras quando `uf_cliente == 'EX'`, injeção `lxml` na ordem estrita XSD 4.00 de `<DI><adi>`, `<II>`, `<ICMSTot><vII>`, ajuste de `vProd`/`vOutro`/`vNF`, `infCpl` com resumo aduaneiro, e isolamento de `_executar_integracoes_faturamento` / `situacao`.

- [ ] **Step 4: Run test to verify it passes**
  Run: `cd backend && pytest tests/test_nfe_importacao_xml.py backend/tests/test_natureza_operacao.py -v`
  Expected: PASS (incluindo regressão de `test_natureza_operacao.py`).

- [ ] **Step 5: Commit**
  ```bash
  git add backend/app/core/service/nfe_service.py backend/tests/test_nfe_importacao_xml.py
  git commit -m "feat(nfe): support import entry NF-e (tpNF=0, EX dest, DI/adi/II XML injection)"
  ```

---

### Task 5: Orquestração do Processo, Pós-Autorização (Estoque + Custo Médio + Contas) e Estorno

**Files:**
- Create: `backend/app/core/service/importacao_service.py`
- Create: `backend/app/api/v1/endpoints/importacoes.py`
- Modify: `backend/app/api/v1/api.py`
- Test: `backend/tests/test_importacao_service.py`

**Interfaces:**
- Consumes: `importacao_parser.py`, `importacao_calc.py`, `NFeService`
- Produces:
  - `ImportacaoService`: CRUD, `importar_arquivo`, `recalcular`, `emitir_nfe_importacao`, `cancelar_processo_importacao`
  - Router `/api/v1/importacoes`

- [ ] **Step 1: Write the failing test**
  Criar `backend/tests/test_importacao_service.py` testando:
  1. Pós-autorização: cria `Estoque` (`Entrada`, `Numeric(15,4)`), atualiza `Produto.custo` via **Custo Médio Ponderado** (e testa o caso de borda com saldo atual `<= 0` assumindo `custo_unitario_landed`).
  2. Pós-autorização: cria até **4 títulos separados** em `models.Conta` (`Fornecedor EX`, `DARF Federal`, `GNRE/ICMS`, `Despachante`), auto-sugerindo/criando cadastros padrão de `Receita Federal` e `SEFAZ` quando omitidos.
  3. Idempotência: chamar a efetivação pós-autorização duas vezes não duplica `Estoque` nem `Conta`.
  4. Cancelamento: quando todos os títulos estão `Em Aberto`, estorna estoque, restaura `Produto.custo` via snapshot e cancela os `Conta`; quando há título `Pago`, bloqueia o cancelamento com `HTTPException` 400/409.

- [ ] **Step 2: Run test to verify it fails**
  Run: `cd backend && pytest tests/test_importacao_service.py -v`
  Expected: FAIL.

- [ ] **Step 3: Implementar `importacao_service.py`, `endpoints/importacoes.py` e registrar em `api.py`**
  Implementar serviço transacional, endpoints REST (listar, obter, criar/atualizar, upload XML/JSON DI/DUIMP, simular/recalcular, emitir NF-e, cancelar/estornar, listar planos de contas/fornecedores auxiliares) e registrar router em `backend/app/api/v1/api.py`.

- [ ] **Step 4: Run test to verify it passes**
  Run: `cd backend && pytest tests/test_importacao_service.py -v`
  Expected: PASS.

- [ ] **Step 5: Commit**
  ```bash
  git add backend/app/core/service/importacao_service.py backend/app/api/v1/endpoints/importacoes.py backend/app/api/v1/api.py backend/tests/test_importacao_service.py
  git commit -m "feat(importacao): add import process service, stock/finance integration, reversal and API endpoints"
  ```

---

### Task 6: Frontend — Rotas, `FaturamentoModal` (`EX`), Listagem e Wizard em 5 Etapas

**Files:**
- Modify: `frontend/src/App.jsx`
- Modify: `frontend/src/components/layout/MainLayout.jsx`
- Modify: `frontend/src/components/layout/breadcrumbUtils.jsx`
- Modify: `frontend/src/components/modals/FaturamentoModal.jsx`
- Create: `frontend/src/pages/importacoes/ImportacoesList.jsx`
- Create: `frontend/src/pages/importacoes/ImportacaoWizard.jsx`
- Create: `frontend/src/pages/importacoes/steps/Step1OrigemCapa.jsx`
- Create: `frontend/src/pages/importacoes/steps/Step2AduanaDespesas.jsx`
- Create: `frontend/src/pages/importacoes/steps/Step3AdicoesItens.jsx`
- Create: `frontend/src/pages/importacoes/steps/Step4SimulacaoCustos.jsx`
- Create: `frontend/src/pages/importacoes/steps/Step5IntegracaoEmissao.jsx`

**Interfaces:**
- Consumes: `/api/v1/importacoes/*` endpoints da Task 5
- Produces: Módulo completo "Processos de Importação" no menu Notas Fiscais / rotas `/importacoes` e `/importacoes/:id`

- [ ] **Step 1: Atualizar roteamento, menu e `FaturamentoModal.jsx`**
  - Em `FaturamentoModal.jsx`, mapear `ufDestino === 'EX'` para `localizacaoDestino = 'Exterior'`.
  - Registrar `/importacoes` e `/importacoes/:id` em `App.jsx` (com `PermissionRoute`), `MainLayout.jsx` (subitem em Notas Fiscais) e `breadcrumbUtils.jsx`.

- [ ] **Step 2: Criar `ImportacoesList.jsx`**
  Tela de listagem operacional com filtros (status, modalidade, número DI/DUIMP, fornecedor), badges de status claros, botão "Novo Processo de Importação" e ações rápidas (continuar rascunho, baixar XML/DANFE).

- [ ] **Step 3: Criar `ImportacaoWizard.jsx` e os 5 Steps modulares**
  - Stepper visual limpo no topo (sem poluição visual), salvamento de rascunho entre etapas:
    1. `Step1OrigemCapa`: Drag-and-drop de XML DI / JSON-XML DUIMP com resumo imediato do que foi extraído + opção manual; seleção de modalidade, fornecedor `EX` (com modal de cadastro rápido `EX`), moeda e PTAX.
    2. `Step2AduanaDespesas`: Dados de desembaraço, via transporte, AFRMM, Trading (`tpIntermedio`, `CNPJ`/`UFTerceiro`), despesas aduaneiras e critério de rateio.
    3. `Step3AdicoesItens`: Vínculo de cada item ao `Produto` do ERP, edição de CFOP `3.xxx`, NCM e alíquotas por adição.
    4. `Step4SimulacaoCustos`: Tabela densa e legível com breakdown por item (VA, Rateios, II, IPI, PIS, COFINS, ICMS "por dentro", Custo Unitário Final vs. Custo Atual do Produto) + resumo total SEFAZ (`vProd`, `vII`, `vIPI`, `vOutro`, `vNF`).
    5. `Step5IntegracaoEmissao`: Configuração dos até 4 títulos de Contas a Pagar (`id_classificacao_contabil`, `id_fornecedor`, vencimento), flags de Estoque/Financeiro, emissão da NF-e e download imediato de XML + DANFE.

- [ ] **Step 4: Verificar build do frontend**
  Run: `cd frontend && npm run build`
  Expected: Build concluído com exit code 0, sem erros de importação ou sintaxe JSX.

- [ ] **Step 5: Commit**
  ```bash
  git add frontend/src/
  git commit -m "feat(frontend): add Import Process list, 5-step wizard and EX support in FaturamentoModal"
  ```

---

## Self-Review Summary
- **Spec coverage:** Todas as seções da spec (4 modalidades, parser DI/DUIMP, câmbio, rateio 3 critérios, tributos em cascata + ICMS "por dentro", `Landed Cost` por CRT, XML 4.00 `<DI><adi>`/`<II>`/`<vII>`, isolamento de vendas, Custo Médio Ponderado + `Estoque.quantidade` decimal, 4 títulos em `Conta`, estorno no cancelamento, Wizard 5 etapas) estão cobertas nas Tasks 1 a 6.
- **Type & signature consistency:** Nomes de enums, serviços e endpoints consistentes entre Tasks 1–6.
- **Review Focus:** Todos os 5 casos críticos (centavos de rateio, multi-adição DI, XSD 4.00/Rejeição 610, idempotência/bloqueio por título pago, saldo zero/negativo no custo médio) têm testes explícitos nas Tasks 2–5.

