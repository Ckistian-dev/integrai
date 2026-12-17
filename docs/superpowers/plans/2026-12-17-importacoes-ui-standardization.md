# Padronização da Interface de Processos de Importação — Plano de Implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (or superpowers:executing-plans only if no subagent tool exists) to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Alinhar integralmente a interface do módulo de Processos de Importação ao padrão visual, funcional e textual do ERP Talatto (`GenericList`, `GenericForm`, `InputFields`, `Modal`, `Breadcrumb`), aplicando UI/UX Pro Max e Unslop.

**Architecture:** Extrair a lógica pura de filtragem/paginação, detecção de alterações (`isDirty`), conclusão real de etapas, validação de cancelamento, normalização de decimais pt-BR e sincronização de adições para `frontend/src/utils/importacaoUiHelpers.js` testado via `node --test`. Compartilhar `TableSkeleton` e evoluir `Modal` retrocompatível para reuso direto em `ImportacoesList` e `ImportacaoWizard`, mantendo os contratos atuais do backend intactos.

**Tech Stack:** React 18, React Router DOM 6, Tailwind CSS 3, `@headlessui/react`, `react-select`, `react-imask`, `lucide-react`, `react-toastify`, Node.js built-in test runner (`node --test`), Vite 5.

**Spec:** `docs/superpowers/specs/2026-12-17-importacoes-ui-standardization-design.md`

---

## Global Constraints

- Container de página: `bg-gray-100 min-h-screen p-8` com `container mx-auto` (listagem) ou `container mx-auto max-w-7xl` (assistente).
- Cabeçalho de página (`mb-6`): `<Breadcrumb />` + `<h1 className="text-2xl font-bold text-gray-800 tracking-tight">` direto sobre `bg-gray-100` (sem card envolvente, sem ícone decorativo no `h1`, sem subtítulo longo) e integração com `useOutletContext()?.setPageHeader`.
- Cards principais: `bg-white rounded-lg shadow-md`; inputs com altura `h-[38px]`, `rounded-md`, `focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500`; labels `text-sm font-medium text-gray-700 mb-1.5` com `htmlFor`/`id` e marcador `<span className="text-red-500">*</span>`.
- Seletores extensos com `react-select` / `react-select/async` usando `REACT_SELECT_CUSTOM_STYLES` de `InputFields.jsx`.
- Copy Unslop: cabeçalhos em sentence case, sem tags XML (`vProd`, `vNF`, etc.), sem backticks literais, sem `custo landed`, sem `Tax ID / Passport`, sem `chars`, sem `--` nos placeholders, sem abreviações `Est.`/`Fin.`/`p/`, sem emojis decorativos.
- Payloads enviados ao backend (`/api/v1/importacoes*` e `/api/v1/generic/cadastros`) e estado digitado após falhas de submissão devem permanecer íntegros.

## Review Focus

- `parseDecimalBrToApi` recebe `"1.250,50"`, `"5,1234"`, `"5.1234"` (já em formato API) ou `""` e deve converter para decimal com ponto sem truncar nem retornar `NaN`.
- `isProcessoDirty` comparando `processo` ao snapshot inicial de `createInitialProcesso()` deve retornar `false` quando o usuário apenas navega entre abas 1–3 sem editar campos.
- `syncAdicaoRemoval` ao excluir uma adição com itens vinculados deve limpar `n_adicao` desses itens (ou reatribuir se houver única adição restante, conforme opção escolhida — limpar para `''` e retornar contagem afetada) sem deixar referência órfã.
- `validateCancelJustificativa` para `status === 'nfe_emitida'` deve rejeitar 15 espaços ou texto curto com emojis via `validateSefazEventText`, enquanto aceita 5+ caracteres para rascunho.
- `filterAndPaginateImportacoes` quando um filtro reduz o total para menos páginas que a página atual deve ajustar `currentPage` para não exibir página vazia.

---

### Task 1: Helpers puros e testes unitários de Importações

**Files:**
- Create: `frontend/src/utils/importacaoUiHelpers.js`
- Test: `frontend/src/utils/importacaoUiHelpers.test.mjs`

**Interfaces:**
- Consumes: `validateSefazEventText` de `frontend/src/utils/fiscalSanitizer.js`
- Produces:
  - `filterAndPaginateImportacoes(items, { search = '', status = '', modalidade = '', page = 1, pageSize = 20 }) -> { items, totalItems, totalPages, currentPage, startIndex, endIndex }`
  - `formatCountLabel(count, singular, plural) -> string`
  - `getDefaultRegraLabel(modalidade) -> string`
  - `getImportacaoStepCompletion(processo, step5Config = {}) -> { 1: boolean, 2: boolean, 3: boolean, 4: boolean, 5: boolean }`
  - `createWizardSnapshot(processo, step5Config = {}) -> string`
  - `isProcessoDirty(processo, step5Config, savedSnapshot) -> boolean`
  - `validateCancelJustificativa(justificativa, status) -> { valid: boolean, minLength: number, length: number, message: string }`
  - `parseDecimalBrToApi(rawValue, scale = 2) -> string`
  - `formatApiDecimalToBr(apiValue, scale = 2) -> string`
  - `normalizeNcmInput(rawValue) -> string`
  - `ensureClientKeys(list, prefix = 'row') -> Array`
  - `syncAdicaoRemoval(adicoes, itens, adicaoIndex) -> { adicoes: Array, itens: Array, affectedCount: number }`

- [ ] **Step 1: Write the failing tests in `frontend/src/utils/importacaoUiHelpers.test.mjs`**

```javascript
import test from 'node:test';
import assert from 'node:assert/strict';
import {
  filterAndPaginateImportacoes,
  formatCountLabel,
  getDefaultRegraLabel,
  getImportacaoStepCompletion,
  createWizardSnapshot,
  isProcessoDirty,
  validateCancelJustificativa,
  parseDecimalBrToApi,
  formatApiDecimalToBr,
  normalizeNcmInput,
  ensureClientKeys,
  syncAdicaoRemoval,
} from './importacaoUiHelpers.js';

test('filterAndPaginateImportacoes filtra por texto, status e modalidade e ajusta pagina fora do limite', () => {
  const rows = Array.from({ length: 25 }, (_, i) => ({
    id_sequencial: i + 1,
    numero_processo: `IMP-2026-${String(i + 1).padStart(4, '0')}`,
    numero_di: `26000${i + 1}`,
    fornecedor_nome: i % 2 === 0 ? 'Shenzhen Optics' : 'Hamburg Parts',
    status: i < 5 ? 'nfe_emitida' : 'rascunho',
    modalidade: i % 3 === 0 ? 'DUIMP' : 'DI',
  }));

  const page3 = filterAndPaginateImportacoes(rows, { page: 3, pageSize: 10 });
  assert.equal(page3.totalItems, 25);
  assert.equal(page3.totalPages, 3);
  assert.equal(page3.items.length, 5);
  assert.equal(page3.startIndex, 21);
  assert.equal(page3.endIndex, 25);

  const clamped = filterAndPaginateImportacoes(rows, {
    search: 'Shenzhen',
    status: 'nfe_emitida',
    page: 3,
    pageSize: 10,
  });
  assert.equal(clamped.currentPage, 1);
  assert.equal(clamped.totalItems, 3);
  assert.equal(clamped.items.length, 3);
});

test('formatCountLabel e getDefaultRegraLabel geram textos naturais sem jargao', () => {
  assert.equal(formatCountLabel(1, 'adição', 'adições'), '1 adição');
  assert.equal(formatCountLabel(2, 'adição', 'adições'), '2 adições');
  assert.equal(formatCountLabel(0, 'item', 'itens'), '0 itens');
  assert.equal(getDefaultRegraLabel('DI'), 'Usar configuração padrão da DI');
  assert.equal(getDefaultRegraLabel('DUIMP'), 'Usar configuração padrão da DUIMP');
  assert.equal(getDefaultRegraLabel('SIMPLIFICADA_COURIER'), 'Usar configuração padrão da remessa expressa');
});

test('createWizardSnapshot e isProcessoDirty ignoram navegacao sem edicao e detectam mudancas reais', () => {
  const base = { numero_processo: 'IMP-2026-1234', modalidade: 'DI', taxa_cambio: '5.0000', adicoes: [], itens: [] };
  const step5 = { id_regra_tributaria: '', data_vencimento: '' };
  const snap = createWizardSnapshot(base, step5);

  assert.equal(isProcessoDirty({ ...base }, { ...step5 }, snap), false);
  assert.equal(isProcessoDirty({ ...base, taxa_cambio: '5.2500' }, step5, snap), true);
  assert.equal(isProcessoDirty(base, { ...step5, id_regra_tributaria: 7 }, snap), true);
});

test('getImportacaoStepCompletion avalia preenchimento real das etapas', () => {
  const empty = { adicoes: [], itens: [] };
  assert.deepEqual(getImportacaoStepCompletion(empty), {
    1: false,
    2: false,
    3: false,
    4: false,
    5: false,
  });

  const filled = {
    id_fornecedor: 10,
    numero_di: '26/1234567-8',
    local_desembaraco: 'Santos',
    uf_desembaraco: 'SP',
    adicoes: [{ n_adicao: 1 }],
    itens: [{ id_produto: 55 }],
    valor_total_nf_estimado: 1500.5,
    status: 'nfe_emitida',
  };
  assert.deepEqual(getImportacaoStepCompletion(filled), {
    1: true,
    2: true,
    3: true,
    4: true,
    5: true,
  });
});

test('validateCancelJustificativa aplica minimo 15 SEFAZ apenas para nfe_emitida e 5 para rascunhos', () => {
  assert.equal(validateCancelJustificativa('               🚀', 'nfe_emitida').valid, false);
  assert.equal(validateCancelJustificativa('Motivo curto', 'nfe_emitida').valid, false);
  assert.equal(validateCancelJustificativa('Cancelamento por erro de cadastro', 'nfe_emitida').valid, true);
  assert.equal(validateCancelJustificativa('1234', 'rascunho').valid, false);
  assert.equal(validateCancelJustificativa('12345', 'rascunho').valid, true);
});

test('parseDecimalBrToApi, formatApiDecimalToBr e normalizeNcmInput convertem formatos pt-BR e API com seguranca', () => {
  assert.equal(parseDecimalBrToApi('1.250,50', 2), '1250.50');
  assert.equal(parseDecimalBrToApi('5,1234', 4), '5.1234');
  assert.equal(parseDecimalBrToApi('5.1234', 4), '5.1234');
  assert.equal(parseDecimalBrToApi('', 2), '');
  assert.equal(formatApiDecimalToBr('5.1234', 4), '5,1234');
  assert.equal(formatApiDecimalToBr(1250.5, 2), '1.250,50');
  assert.equal(normalizeNcmInput('8471.30.12'), '84713012');
});

test('ensureClientKeys e syncAdicaoRemoval preservam chaves e desvinculam itens da adicao removida', () => {
  const keyed = ensureClientKeys([{ n_adicao: 1 }, { id_sequencial: 9, n_adicao: 2 }], 'adic');
  assert.equal(Boolean(keyed[0]._clientKey), true);
  assert.equal(keyed[1]._clientKey, 'adic-seq-9');

  const res = syncAdicaoRemoval(
    [{ n_adicao: 1 }, { n_adicao: 2 }],
    [{ n_adicao: 1, xProd: 'A' }, { n_adicao: 2, xProd: 'B' }],
    0,
  );
  assert.equal(res.adicoes.length, 1);
  assert.equal(res.affectedCount, 1);
  assert.equal(res.itens[0].n_adicao, '');
  assert.equal(res.itens[1].n_adicao, 2);
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `node --test frontend/src/utils/importacaoUiHelpers.test.mjs`
Expected: FAIL with module not found (`importacaoUiHelpers.js`).

- [ ] **Step 3: Implement `frontend/src/utils/importacaoUiHelpers.js`**

Implementar todas as funções exportadas na interface acima, reutilizando `validateSefazEventText` de `./fiscalSanitizer.js` para `validateCancelJustificativa` quando `status === 'nfe_emitida'`, tratando parsing pt-BR vs ponto decimal sem perder precisão e gerando `_clientKey` estável sem mutar objetos originais.

- [ ] **Step 4: Run test to verify it passes**

Run: `node --test frontend/src/utils/importacaoUiHelpers.test.mjs`
Expected: PASS (7/7 tests passing).

- [ ] **Step 5: Commit**

```bash
git add frontend/src/utils/importacaoUiHelpers.js frontend/src/utils/importacaoUiHelpers.test.mjs
git commit -m "feat(frontend): add pure UI helpers and unit tests for importacoes"
```

---

### Task 2: Primitivos compartilhados (`TableSkeleton.jsx` e `Modal.jsx`)

**Files:**
- Create: `frontend/src/components/ui/TableSkeleton.jsx`
- Modify: `frontend/src/pages/GenericList.jsx:129-147` (importar `TableSkeleton`)
- Modify: `frontend/src/components/ui/Modal.jsx:1-109`

**Interfaces:**
- Produces:
  - `TableSkeleton({ columns, rows = 5 })` (aceita `columns` como `number` ou `Array`)
  - `Modal({ isOpen, onClose, onConfirm, title, children, confirmText = 'Confirmar', cancelText = 'Cancelar', variant = 'danger', isLoading = false, confirmDisabled = false, maxWidth = 'sm:max-w-lg' })`

- [ ] **Step 1: Create `frontend/src/components/ui/TableSkeleton.jsx`**

Mover o componente `TableSkeleton` de `GenericList.jsx:129-147`, aceitando `typeof columns === 'number' ? Array.from({ length: columns }, (_, i) => i) : columns`.

- [ ] **Step 2: Replace inline `TableSkeleton` in `frontend/src/pages/GenericList.jsx` with import from `../components/ui/TableSkeleton`**

Manter comportamento idêntico em `GenericList.jsx`.

- [ ] **Step 3: Enhance `frontend/src/components/ui/Modal.jsx` preserving backward compatibility**

Adicionar `isLoading = false`, `confirmDisabled = false`, `maxWidth = 'sm:max-w-lg'`, `<Loader2 className="w-4 h-4 animate-spin mr-2" />` quando `isLoading`, bloqueio de `onClose` quando `isLoading`, `aria-label="Fechar modal"`, e wrapper `<div className="mt-2 text-sm text-gray-500">{children}</div>` em `w-full` no painel.

- [ ] **Step 4: Verify build and ESLint on modified files**

Run: `cd frontend; npm run build; npx eslint src/components/ui/TableSkeleton.jsx src/components/ui/Modal.jsx`
Expected: Vite build succeeds (`dist/` generated) and ESLint reports 0 errors on the touched component files.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/components/ui/TableSkeleton.jsx frontend/src/components/ui/Modal.jsx frontend/src/pages/GenericList.jsx
git commit -m "refactor(frontend): extract TableSkeleton and add loading/disabled props to Modal"
```

---

### Task 3: `ImportacoesList.jsx`, rotas em `App.jsx` e menu em `MainLayout.jsx`

**Files:**
- Modify: `frontend/src/pages/importacoes/ImportacoesList.jsx`
- Modify: `frontend/src/App.jsx:89-98`
- Modify: `frontend/src/components/layout/MainLayout.jsx:306-316`

**Interfaces:**
- Consumes: `Breadcrumb` (`breadcrumbUtils.jsx`), `TableSkeleton` (`TableSkeleton.jsx`), `Modal` (`Modal.jsx`), `SelectInput` / `REACT_SELECT_CUSTOM_STYLES` (`InputFields.jsx`), `filterAndPaginateImportacoes` e `validateCancelJustificativa` (`importacaoUiHelpers.js`).

- [ ] **Step 1: Update `frontend/src/App.jsx` and `frontend/src/components/layout/MainLayout.jsx`**

Em `App.jsx`, registrar `/importacoes/new` e `/importacoes/edit/:id` apontando para `<PermissionRoute module="notas_fiscais"><ImportacaoWizard /></PermissionRoute>` antes das rotas genéricas `/:model/*`. Em `MainLayout.jsx`, atualizar `isNotasFiscaisListActive` para retornar `true` também quando `decodedPathname.startsWith('/importacoes/')`.

- [ ] **Step 2: Align `ImportacoesList.jsx` layout, header, toolbar, table, skeleton and pagination**

Aplicar container `bg-gray-100 min-h-screen p-8` + `container mx-auto`, `<Breadcrumb />`, `setPageHeader`, `<h1 className="text-2xl font-bold text-gray-800 tracking-tight">Processos de Importação</h1>` sem card/subtítulo, barra de filtros e ações no padrão `GenericList` (`Novo processo de importação` em `bg-green-600`, busca + filtros `h-[38px] rounded-md`, `Atualizar`), tabela `bg-white rounded-lg shadow-md overflow-hidden` com cabeçalho `px-6 py-4 text-sm`, linhas `h-[53px]`, `<TableSkeleton columns={8} rows={10} />`, e rodapé de paginação client-side (`10`/`20`/`50`, padrão `20`, `"Mostrando X a Y de Z registros"`).

- [ ] **Step 3: Apply `unslop` copy, accessibility labels and `Modal` cancellation validation in `ImportacoesList.jsx`**

Substituir `"Pronto p/ Emissão"` -> `"Pronto para emissão"`, `"Est."` -> `"Estoque"`, `"Fin."` -> `"Financeiro"`, tooltip de cancelado -> `"Visualizar processo"`, adicionar `aria-label` em inputs/botões de ação por linha, e migrar o diálogo de cancelamento para `<Modal variant="danger" isLoading={cancelling} confirmDisabled={!cancelValidation.valid} ...>` com `<label htmlFor="motivo-cancelamento">` e contador em tempo real (15 chars para `nfe_emitida`, 5 para rascunhos).

- [ ] **Step 4: Verify build and ESLint on touched files**

Run: `cd frontend; npm run build; npx eslint src/pages/importacoes/ImportacoesList.jsx src/App.jsx src/components/layout/MainLayout.jsx`
Expected: PASS with 0 errors.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/pages/importacoes/ImportacoesList.jsx frontend/src/App.jsx frontend/src/components/layout/MainLayout.jsx
git commit -m "feat(importacoes): align ImportacoesList, routes, and sidebar active state to ERP standard"
```

---

### Task 4: `ImportacaoWizard.jsx` — shell ERP, navegação em abas, guarda de saída e estado da Etapa 5

**Files:**
- Modify: `frontend/src/pages/importacoes/ImportacaoWizard.jsx`

**Interfaces:**
- Consumes: `Breadcrumb` (`breadcrumbUtils.jsx`), `LoadingSpinner` (`LoadingSpinner.jsx`), `Modal` (`Modal.jsx`), `createWizardSnapshot`, `isProcessoDirty`, `getImportacaoStepCompletion`, `ensureClientKeys` (`importacaoUiHelpers.js`).
- Produces props contract para `Step1..Step5`:
  - `processo`, `setProcesso`, `isReadOnly`, `fornecedores`, `planosContas`, `regrasTributarias`, `step5Config`, `setStep5Config`, `onFornecedorCreated`, `onImported`, `onEmitirSuccess`, `onGoToStep` (para atalho de retorno à Etapa 1 quando Etapas 4/5 estiverem sem rascunho salvo), sem botões de rodapé internos nos steps.

- [ ] **Step 1: Refactor page shell, Breadcrumb, LoadingSpinner and header in `ImportacaoWizard.jsx`**

Envolver em `bg-gray-100 min-h-screen p-8` + `container mx-auto max-w-7xl`, usar `<LoadingSpinner />` no carregamento inicial, renderizar `<Breadcrumb />`, `setPageHeader`, `<h1 className="text-2xl font-bold text-gray-800 tracking-tight">` com badge de status/somente leitura e resumo de `Valor aduaneiro` e `Total NF-e estimado` em `tabular-nums`.

- [ ] **Step 2: Replace card stepper with `GenericForm`-style tabs and implement non-premature save + recalc state machine**

Renderizar as 5 abas em sentence case (`1. Origem e capa`, `2. Aduana e despesas`, `3. Adições e itens`, `4. Simulação e custos`, `5. Integração e emissão`) usando `bg-teal-600 text-white rounded-t-lg` na aba ativa com `aria-current="step"` e `Check` nas etapas concluídas via `getImportacaoStepCompletion`. Implementar snapshot inicial (`savedSnapshot`), `isDirty`, navegação em memória nas etapas 1–3 para rascunhos não salvos (`!id_sequencial`), `POST /importacoes` apenas ao salvar/importar/avançar com `isDirty` ou ir para 4/5 com `isDirty`, e `recalc: true` garantido ao entrar na etapa 4 ou 5 com processo válido.

- [ ] **Step 3: Elevate `step5Config`, add unified bottom action bar and dirty-exit `Modal` guard**

Manter `step5Config` em estado de `ImportacaoWizard.jsx`, adicionar barra inferior padrão (`Voltar para lista`, `Etapa anterior`, `Salvar rascunho`, `Avançar`, ou botão de emissão da Etapa 5 acionado via callback/modal), e confirmar saída em `Voltar para lista` via `Modal.jsx` quando `isDirty && !isReadOnly`.

- [ ] **Step 4: Verify build and ESLint**

Run: `cd frontend; npm run build; npx eslint src/pages/importacoes/ImportacaoWizard.jsx`
Expected: PASS (with temporary awareness until Steps 1–5 props are updated in Tasks 5–6; confirm build succeeds).

- [ ] **Step 5: Commit**

```bash
git add frontend/src/pages/importacoes/ImportacaoWizard.jsx
git commit -m "feat(importacoes): align ImportacaoWizard layout, ERP tabs, dirty guard, and Step 5 state"
```

---

### Task 5: Etapas 1 e 2 (`Step1OrigemCapa.jsx` e `Step2AduanaDespesas.jsx`)

**Files:**
- Modify: `frontend/src/pages/importacoes/steps/Step1OrigemCapa.jsx`
- Modify: `frontend/src/pages/importacoes/steps/Step2AduanaDespesas.jsx`

**Interfaces:**
- Consumes: `REACT_SELECT_CUSTOM_STYLES`, `MASKS` (`InputFields.jsx`), `IMaskInput` (`react-imask`), `Select` (`react-select`), `formatCountLabel`, `parseDecimalBrToApi`, `formatApiDecimalToBr` (`importacaoUiHelpers.js`).

- [ ] **Step 1: Update `Step1OrigemCapa.jsx` inputs, searchable fornecedor select, `IMaskInput` câmbio and `unslop` copy**

Substituir `<select>` nativo de `id_fornecedor` por `react-select` pesquisável (ordenando `EX` primeiro e combinando novos fornecedores EX criados), aplicar `IMaskInput` decimal 4 casas em `taxa_cambio` sem `0` travado, associar todos os `htmlFor`/`id`, padronizar `h-[38px]` + `focus:ring-2 focus:ring-blue-500`, usar `formatCountLabel` no toast de importação, e remover rodapé interno duplicado.

- [ ] **Step 2: Standardize Fornecedor EX modal in `Step1OrigemCapa.jsx` and add missing `E-mail` field**

Aplicar `bg-gray-900 bg-opacity-70 backdrop-blur-sm`, bloqueio de fechamento durante `savingFornecedor`, `aria-label="Fechar modal"` no `X`, título `"Cadastro rápido de fornecedor estrangeiro"`, rótulo `"Identificação fiscal no exterior"`, e campo `<input id="ex-email" type="email" maxLength={60} ...>` ligado a `novoFornecedor.email`.

- [ ] **Step 3: Update `Step2AduanaDespesas.jsx` labels, national despachante select, masks and dates**

Remover backticks literais (`Forma de intermediação`, `UF do terceiro`), trocar `id_despachante` por `react-select` pesquisável filtrando `estado !== 'EX'`, aplicar `IMaskInput` com `MASKS.cnpj` em `cnpj_terceiro` durante a digitação e `IMaskInput` decimal 2 casas em `valor_afrmm` e nas 6 despesas aduaneiras, padronizar `data_registro` e `data_desembaraco` com `h-[38px]` e `htmlFor`/`id`, e remover rodapé interno duplicado.

- [ ] **Step 4: Verify build and ESLint on Steps 1 and 2**

Run: `cd frontend; npm run build; npx eslint src/pages/importacoes/steps/Step1OrigemCapa.jsx src/pages/importacoes/steps/Step2AduanaDespesas.jsx`
Expected: PASS with 0 errors.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/pages/importacoes/steps/Step1OrigemCapa.jsx frontend/src/pages/importacoes/steps/Step2AduanaDespesas.jsx
git commit -m "feat(importacoes): standardize Step 1 & Step 2 inputs, masks, EX modal, and copy"
```

---

### Task 6: Etapas 3, 4 e 5 + verificação final completa

**Files:**
- Modify: `frontend/src/pages/importacoes/steps/Step3AdicoesItens.jsx`
- Modify: `frontend/src/pages/importacoes/steps/Step4SimulacaoCustos.jsx`
- Modify: `frontend/src/pages/importacoes/steps/Step5IntegracaoEmissao.jsx`
- Modify (if needed for emission action ref/trigger): `frontend/src/pages/importacoes/ImportacaoWizard.jsx`

**Interfaces:**
- Consumes: `AsyncSelect` (`react-select/async`), `Select` (`react-select`), `REACT_SELECT_CUSTOM_STYLES` (`InputFields.jsx`), `Modal` (`Modal.jsx`), `getDefaultRegraLabel`, `ensureClientKeys`, `syncAdicaoRemoval`, `normalizeNcmInput`, `parseDecimalBrToApi`, `formatApiDecimalToBr` (`importacaoUiHelpers.js`).

- [ ] **Step 1: Upgrade `Step3AdicoesItens.jsx` with `AsyncSelect` products, `n_adicao` selector, NCM mask, `_clientKey` and `unslop`**

Usar `_clientKey` estável em adições/itens, substituir `<select>` de até 500 produtos por `AsyncSelect` consultando `/generic/produtos` (`search_term`, `limit: 50`, `situacao: 'true'`) com resolução do rótulo inicial e cache compartilhado em memória por `id_produto`, trocar `n_adicao` do item por `<select>` das adições existentes usando `syncAdicaoRemoval` ao excluir adição, padronizar NCM 8 dígitos, inputs numéricos de tabela com `focus:ring-2 focus:ring-blue-500` e `aria-label` sem `0` travado, textos `"Selecione um produto"` e `"X / 120 caracteres (limite do XML)"`, e remover rodapé interno duplicado.

- [ ] **Step 2: Align `Step4SimulacaoCustos.jsx` KPIs, table, unsaved prompt and `unslop` copy**

Remover tags XML `(vProd)`..`(vNF)` e frase `"motor fiscal do ERP"`, atualizar título para `"Conferência tributária e custo nacionalizado por item"` e coluna para `"Custo unitário final"`, alinhar tabela ao padrão `GenericList` (`bg-white rounded-lg shadow-md`, `tabular-nums`), exibir aviso objetivo com atalho para Etapa 1 quando `!processo.id_sequencial && !isDirty`, e remover rodapé interno duplicado.

- [ ] **Step 3: Align `Step5IntegracaoEmissao.jsx` with elevated `step5Config`, searchable selects, `Modal` emission confirmation and `unslop`**

Conectar aos props `step5Config`/`setStep5Config` de `ImportacaoWizard.jsx`, substituir os 5 `<select>` nativos por `Select` pesquisável (`react-select`), usar `getDefaultRegraLabel(processo.modalidade)`, padronizar `data_vencimento`, remover `"(Pós-Autorização)"` e unificar para `"Contas a pagar"`, exibir aviso objetivo se o processo ainda não foi salvo, e integrar botão `Emitir NF-e de importação` (no rodapé unificado / seção de emissão) com `<Modal variant="info" ...>` resumindo número do processo, total da NF-e, quantidade de itens e títulos antes de chamar `POST /importacoes/{id}/emitir-nfe`.

- [ ] **Step 4: Run full frontend tests, ESLint and production build**

Run:
`node --test frontend/src/utils/*.test.mjs`
`cd frontend; npm run build; npx eslint src/pages/importacoes/ImportacoesList.jsx src/pages/importacoes/ImportacaoWizard.jsx src/pages/importacoes/steps/Step1OrigemCapa.jsx src/pages/importacoes/steps/Step2AduanaDespesas.jsx src/pages/importacoes/steps/Step3AdicoesItens.jsx src/pages/importacoes/steps/Step4SimulacaoCustos.jsx src/pages/importacoes/steps/Step5IntegracaoEmissao.jsx src/components/ui/TableSkeleton.jsx src/components/ui/Modal.jsx src/App.jsx src/components/layout/MainLayout.jsx src/utils/importacaoUiHelpers.js`

Expected: All unit tests pass (0 failures), ESLint exits 0 on all modified/created files, and `vite build` succeeds cleanly.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/pages/importacoes/steps/Step3AdicoesItens.jsx frontend/src/pages/importacoes/steps/Step4SimulacaoCustos.jsx frontend/src/pages/importacoes/steps/Step5IntegracaoEmissao.jsx frontend/src/pages/importacoes/ImportacaoWizard.jsx
git commit -m "feat(importacoes): standardize Steps 3-5, AsyncSelect products, and emission confirmation"
```
