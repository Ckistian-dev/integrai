import test from 'node:test';
import assert from 'node:assert/strict';
import { calcularValoresItem, calcularTotaisPedido } from './pedidoCalculos.js';

test('Pedido #1091 (Magento): não aplica desconto do item em duplicidade quando pedido.desconto já contém o desconto total', () => {
  const item = {
    id_produto: 1091,
    descricao: 'Produto Magento #1091',
    quantidade: 15,
    valor_unitario: 72.90,
    desconto: 25.00,
  };
  const pedido = {
    id_sequencial: 1091,
    valor_frete: 154.45,
    ipi_frete: 0,
    desconto: 25.00,
  };

  const itemCalculado = calcularValoresItem(item);
  const totais = calcularTotaisPedido(pedido, [itemCalculado]);

  assert.equal(itemCalculado.subtotal, 1093.50);
  assert.equal(itemCalculado.total_com_desconto, 1093.50);
  assert.equal(totais.totalItens, 1093.50);
  assert.equal(totais.descontoGeral, 25.00);
  assert.equal(totais.totalFinal, 1222.95);
});

test('Pedido estilo Shopee com item.desconto > 0, pedido.desconto = item.desconto + voucher e ipi_aliquota: 10 sem valor_ipi pré-calculado', () => {
  const item = {
    id_produto: 2001,
    descricao: 'Produto Shopee',
    quantidade: 2,
    valor_unitario: 100.00,
    desconto: 15.00,
    ipi_aliquota: 10,
  };
  const pedido = {
    valor_frete: 20.00,
    ipi_frete: 0,
    desconto: 25.00, // item.desconto (15.00) + voucher (10.00)
  };

  const itemCalculado = calcularValoresItem(item);
  const totais = calcularTotaisPedido(pedido, [itemCalculado]);

  assert.equal(itemCalculado.subtotal, 200.00);
  assert.equal(itemCalculado.valor_ipi, 20.00);
  assert.equal(itemCalculado.total_com_desconto, 220.00);
  assert.equal(totais.totalItens, 200.00);
  assert.equal(totais.totalIpi, 20.00);
  assert.equal(totais.descontoGeral, 25.00);
  assert.equal(totais.totalFinal, 215.00);
});

test('Pedido manual sem item.desconto e com pedido.desconto > 0', () => {
  const item = {
    id_produto: 3001,
    descricao: 'Produto Manual',
    quantidade: 3,
    valor_unitario: 50.00,
  };
  const pedido = {
    valor_frete: 30.00,
    ipi_frete: 5.00,
    desconto: 10.00,
  };

  const itemCalculado = calcularValoresItem(item);
  const totais = calcularTotaisPedido(pedido, [itemCalculado]);

  assert.equal(itemCalculado.subtotal, 150.00);
  assert.equal(itemCalculado.total_com_desconto, 150.00);
  assert.equal(totais.totalItens, 150.00);
  assert.equal(totais.totalIpi, 0);
  assert.equal(totais.valorFrete, 30.00);
  assert.equal(totais.ipiFrete, 5.00);
  assert.equal(totais.descontoGeral, 10.00);
  assert.equal(totais.totalFinal, 175.00);
});

test('Pedido onde item.desconto > 0 existe nos metadados do item, mas usuário zerou pedido.desconto para 0', () => {
  const item = {
    id_produto: 4001,
    descricao: 'Produto com metadado legado',
    quantidade: 4,
    valor_unitario: 80.00,
    desconto: 20.00,
  };
  const pedido = {
    valor_frete: 40.00,
    ipi_frete: 0,
    desconto: 0,
  };

  const itemCalculado = calcularValoresItem(item);
  const totais = calcularTotaisPedido(pedido, [itemCalculado]);

  assert.equal(itemCalculado.subtotal, 320.00);
  assert.equal(itemCalculado.total_com_desconto, 320.00);
  assert.equal(totais.totalItens, 320.00);
  assert.equal(totais.descontoGeral, 0);
  assert.equal(totais.totalFinal, 360.00);
});

test('Precisão de ponto flutuante: arredondamento exato para 2 casas decimais', () => {
  const item1091 = calcularValoresItem({
    quantidade: 15,
    valor_unitario: 72.90,
    desconto: 25.00,
  });
  const totais1091 = calcularTotaisPedido(
    { valor_frete: 154.45, ipi_frete: 0, desconto: 25.00 },
    [item1091]
  );
  assert.equal(totais1091.totalFinal, 1222.95);

  const itemFloat = calcularValoresItem({
    quantidade: 3,
    valor_unitario: 0.1,
    desconto: 0,
  });
  const totaisFloat = calcularTotaisPedido(
    { valor_frete: 0.2, ipi_frete: 0, desconto: 0.1 },
    [itemFloat]
  );
  assert.equal(itemFloat.subtotal, 0.3);
  assert.equal(totaisFloat.totalItens, 0.3);
  assert.equal(totaisFloat.totalFinal, 0.4);
});
