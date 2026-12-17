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

  const byModalidade = filterAndPaginateImportacoes(rows, { modalidade: 'DUIMP', pageSize: 10 });
  assert.equal(byModalidade.totalItems, 9);
  assert.equal(byModalidade.currentPage, 1);

  const emptyResult = filterAndPaginateImportacoes(rows, { search: 'inexistente', page: 2, pageSize: 10 });
  assert.equal(emptyResult.totalItems, 0);
  assert.equal(emptyResult.totalPages, 1);
  assert.equal(emptyResult.currentPage, 1);
  assert.equal(emptyResult.startIndex, 0);
  assert.equal(emptyResult.endIndex, 0);
});

test('formatCountLabel e getDefaultRegraLabel geram textos naturais sem jargao', () => {
  assert.equal(formatCountLabel(1, 'adição', 'adições'), '1 adição');
  assert.equal(formatCountLabel(2, 'adição', 'adições'), '2 adições');
  assert.equal(formatCountLabel(0, 'item', 'itens'), '0 itens');
  assert.equal(getDefaultRegraLabel('DI'), 'Usar configuração padrão da DI');
  assert.equal(getDefaultRegraLabel('DUIMP'), 'Usar configuração padrão da DUIMP');
  assert.equal(getDefaultRegraLabel('SIMPLIFICADA_COURIER'), 'Usar configuração padrão da remessa expressa');
  assert.equal(getDefaultRegraLabel('CONTA_ORDEM_ENCOMENDA'), 'Usar configuração padrão da conta e ordem');
  assert.equal(getDefaultRegraLabel('OUTRA'), 'Usar configuração padrão da importação');
});

test('createWizardSnapshot e isProcessoDirty ignoram navegacao sem edicao e detectam mudancas reais', () => {
  const base = { numero_processo: 'IMP-2026-1234', modalidade: 'DI', taxa_cambio: '5.0000', adicoes: [], itens: [] };
  const step5 = { id_regra_tributaria: '', data_vencimento: '' };
  const snap = createWizardSnapshot(base, step5);

  assert.equal(isProcessoDirty({ ...base }, { ...step5 }, snap), false);
  assert.equal(isProcessoDirty({ ...base, taxa_cambio: '5.2500' }, step5, snap), true);
  assert.equal(isProcessoDirty(base, { ...step5, id_regra_tributaria: 7 }, snap), true);
  assert.equal(
    isProcessoDirty(
      { ...base, adicoes: [{ _clientKey: 'adic-1', n_adicao: 1 }] },
      step5,
      createWizardSnapshot({ ...base, adicoes: [{ n_adicao: 1 }] }, step5),
    ),
    false,
  );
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

  const initialDefaults = {
    numero_processo: 'IMP-2026-1000',
    modalidade: 'DI',
    id_fornecedor: null,
    numero_di: '',
    local_desembaraco: '',
    uf_desembaraco: 'SP',
    adicoes: [],
    itens: [],
  };
  assert.deepEqual(getImportacaoStepCompletion(initialDefaults), {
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

  const missingProductItem = {
    ...filled,
    itens: [{ id_produto: 55 }, { id_produto: null }],
  };
  assert.equal(getImportacaoStepCompletion(missingProductItem)[3], false);

  const allLinkedItems = {
    ...filled,
    itens: [{ id_produto: 55 }, { id_produto: 78 }],
  };
  assert.equal(getImportacaoStepCompletion(allLinkedItems)[3], true);
});

test('validateCancelJustificativa aplica minimo 15 SEFAZ apenas para nfe_emitida e 5 para rascunhos', () => {
  assert.equal(validateCancelJustificativa('               🚀', 'nfe_emitida').valid, false);
  assert.equal(validateCancelJustificativa('Motivo curto', 'nfe_emitida').valid, false);
  assert.equal(validateCancelJustificativa('Cancelamento por erro de cadastro', 'nfe_emitida').valid, true);
  assert.equal(validateCancelJustificativa('1234', 'rascunho').valid, false);
  assert.equal(validateCancelJustificativa('12345', 'rascunho').valid, true);
  assert.equal(validateCancelJustificativa('a'.repeat(256), 'nfe_emitida').valid, false);
});

test('parseDecimalBrToApi, formatApiDecimalToBr e normalizeNcmInput convertem formatos pt-BR e API com seguranca', () => {
  assert.equal(parseDecimalBrToApi('1.250,50', 2), '1250.50');
  assert.equal(parseDecimalBrToApi('5,1234', 4), '5.1234');
  assert.equal(parseDecimalBrToApi('5.1234', 4), '5.1234');
  assert.equal(parseDecimalBrToApi('', 2), '');
  assert.equal(parseDecimalBrToApi('abc', 2), '');
  assert.equal(formatApiDecimalToBr('5.1234', 4), '5,1234');
  assert.equal(formatApiDecimalToBr(1250.5, 2), '1.250,50');
  assert.equal(formatApiDecimalToBr('', 2), '');
  assert.equal(normalizeNcmInput('8471.30.12'), '84713012');
  assert.equal(normalizeNcmInput('8471.30.12-99'), '84713012');
});

test('ensureClientKeys e syncAdicaoRemoval preservam chaves e desvinculam itens da adicao removida', () => {
  const original = [{ n_adicao: 1 }, { id_sequencial: 9, n_adicao: 2 }];
  const keyed = ensureClientKeys(original, 'adic');
  assert.equal(Boolean(keyed[0]._clientKey), true);
  assert.equal(keyed[1]._clientKey, 'adic-seq-9');
  assert.equal(original[0]._clientKey, undefined);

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
