import test from 'node:test';
import assert from 'node:assert/strict';
import {
  extractUniqueProductIds,
  getPedidoItemProductId,
  getValidItemDescription,
  resolvePedidoItemProductDisplay,
  sanitizeProgramacaoItensForSave,
} from './pedidoItens.js';

test('getValidItemDescription rejeita placeholders corrompidos e aceita descrições reais', () => {
  assert.equal(getValidItemDescription('Erro ao carregar produto'), '');
  assert.equal(getValidItemDescription('  ERRO AO CARREGAR PRODUTO  '), '');
  assert.equal(getValidItemDescription('Carregando...'), '');
  assert.equal(getValidItemDescription('Produto não encontrado'), '');
  assert.equal(getValidItemDescription('   '), '');
  assert.equal(getValidItemDescription('Cabo HDMI 2m'), 'Cabo HDMI 2m');
});

test('extractUniqueProductIds suporta id_produto e produto_id sem duplicatas', () => {
  const ids = extractUniqueProductIds([
    { id_produto: 10, quantidade: 1 },
    { produto_id: 20, quantidade: 2 },
    { id_produto: '10', quantidade: 3 },
    { id_produto: null, quantidade: 1 },
  ]);
  assert.deepEqual(ids, [10, 20]);
});

test('resolvePedidoItemProductDisplay recupera descrição da API quando item.descricao foi corrompido', () => {
  const item = {
    id_produto: 8768,
    descricao: 'Erro ao carregar produto',
    quantidade: 1,
  };
  const produtosMap = {
    8768: { id_sequencial: 8768, descricao: 'Caixa Organizadora Grande', sku: 'CX-001' },
  };

  const resolved = resolvePedidoItemProductDisplay(item, 0, produtosMap);
  assert.equal(resolved.descricao, 'Caixa Organizadora Grande');
  assert.equal(resolved.sku, 'CX-001');
  assert.equal(getPedidoItemProductId(item), 8768);
});

test('resolvePedidoItemProductDisplay faz fallback limpo quando produto não é encontrado na API', () => {
  const item = {
    id_produto: 99,
    descricao: 'Erro ao carregar produto',
    quantidade: 2,
  };
  const resolved = resolvePedidoItemProductDisplay(item, 0, {});
  assert.equal(resolved.descricao, 'Produto #99');
});

test('sanitizeProgramacaoItensForSave remove estados transitórios de UI e limpa erro salvo', () => {
  const sanitized = sanitizeProgramacaoItensForSave([
    {
      id_produto: 42,
      descricao: 'Erro ao carregar produto',
      quantidade: 3,
      numero_a_retirar: 1,
      numero_a_produzir: 2,
      temEstoque: true,
      estoqueOpcoes: [{ id: 1, lote: 'L1' }],
      retiradasSelecionadas: { 1: 1 },
    },
  ]);

  assert.equal(sanitized.length, 1);
  assert.equal(sanitized[0].descricao, 'Produto #42');
  assert.equal('temEstoque' in sanitized[0], false);
  assert.equal('estoqueOpcoes' in sanitized[0], false);
  assert.equal('retiradasSelecionadas' in sanitized[0], false);
  assert.equal(sanitized[0].numero_a_retirar, 1);
  assert.equal(sanitized[0].numero_a_produzir, 2);
});
