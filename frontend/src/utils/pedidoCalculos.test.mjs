import test from 'node:test';
import assert from 'node:assert/strict';
import {
  calcularValoresItem,
  calcularTotaisPedido,
  isPedidoImportado,
  recalcularItemPedido,
  recalcularItemPorTotal,
  recalcularItemPorValorIpi,
} from './pedidoCalculos.js';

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

test('isPedidoImportado identifica pedidos de marketplaces/importação e ignora pedidos manuais', () => {
  assert.equal(isPedidoImportado(null), false);
  assert.equal(isPedidoImportado(undefined), false);
  assert.equal(isPedidoImportado({}), false);
  assert.equal(isPedidoImportado({ origem_venda: 'Manual' }), false);
  assert.equal(isPedidoImportado({ origem_venda: 'Balcão', shopee_order_sn: '', meli_order_id: '   ' }), false);

  assert.equal(isPedidoImportado({ shopee_order_sn: '260101ABC' }), true);
  assert.equal(isPedidoImportado({ meli_order_id: '2000012345' }), true);
  assert.equal(isPedidoImportado({ meli_pack_id: '998877' }), true);
  assert.equal(isPedidoImportado({ meli_shipment_id: '88001' }), true);
  assert.equal(isPedidoImportado({ tiktok_order_id: '577123456' }), true);
  assert.equal(isPedidoImportado({ magento_order_id: '100001091' }), true);

  for (const origem of [
    'Shopee',
    'Mercado Livre',
    'mercadolivre',
    ' TikTok Shop ',
    'tiktok',
    'Magento',
    'Magento Ecommerce',
    'IMPORTADO',
  ]) {
    assert.equal(isPedidoImportado({ origem_venda: origem }), true, `Esperava true para origem "${origem}"`);
  }
});

test('calcularValoresItem com disableAutoIpi: true não usa fallback de IPI do produto nem calcula valor_ipi pela alíquota', () => {
  const produtoInfo = { preco: 100, ipi_aliquota: 12 };

  // Sem valor_ipi e sem ipi_aliquota no item -> não herda do produtoInfo
  const semIpi = calcularValoresItem(
    { id_produto: 1, quantidade: 2, valor_unitario: 100 },
    produtoInfo,
    { disableAutoIpi: true }
  );
  assert.equal(semIpi.subtotal, 200.00);
  assert.equal(semIpi.ipi_aliquota, 0);
  assert.equal(semIpi.valor_ipi, 0);
  assert.equal(semIpi.total_com_desconto, 200.00);

  // Com ipi_aliquota no item mas sem valor_ipi -> não calcula valor_ipi automaticamente
  const comAliquotaSemValor = calcularValoresItem(
    { id_produto: 1, quantidade: 2, valor_unitario: 100, ipi_aliquota: 10 },
    produtoInfo,
    { disableAutoIpi: true }
  );
  assert.equal(comAliquotaSemValor.subtotal, 200.00);
  assert.equal(comAliquotaSemValor.ipi_aliquota, 10);
  assert.equal(comAliquotaSemValor.valor_ipi, 0);
  assert.equal(comAliquotaSemValor.total_com_desconto, 200.00);

  // Com valor_ipi explícito no item -> preserva o valor_ipi informado
  const comValorExplicito = calcularValoresItem(
    { id_produto: 1, quantidade: 2, valor_unitario: 100, valor_ipi: 15.55 },
    produtoInfo,
    { disableAutoIpi: true }
  );
  assert.equal(comValorExplicito.subtotal, 200.00);
  assert.equal(comValorExplicito.valor_ipi, 15.55);
  assert.equal(comValorExplicito.total_com_desconto, 215.55);

  // Comportamento normal preservado quando disableAutoIpi é false ou omitido
  const padrao = calcularValoresItem(
    { id_produto: 1, quantidade: 2, valor_unitario: 100 },
    produtoInfo
  );
  assert.equal(padrao.ipi_aliquota, 12);
  assert.equal(padrao.valor_ipi, 24.00);
  assert.equal(padrao.total_com_desconto, 224.00);
});

test('recalcularItemPorTotal com isImportedOrder: true ignora ipi_aliquota legado e não calcula IPI automático', () => {
  // Pedido importado legado com ipi_aliquota: 10, sem valor_ipi
  const semValorIpi = recalcularItemPorTotal(
    { id_produto: 1, quantidade: 2, ipi_aliquota: 10, valor_ipi: null, total_com_ipi: 200.00 },
    { isImportedOrder: true, isComplemento: false }
  );
  assert.equal(semValorIpi.ipi_aliquota, 0);
  assert.equal(semValorIpi.valor_unitario, 100.00);
  assert.equal(semValorIpi.valor_ipi, null);
  assert.equal(semValorIpi.total_com_ipi, 200.00);

  // Pedido importado com valor_ipi explícito > 0 e ipi_aliquota legado -> preserva valor_ipi explícito e zera ipi_aliquota
  const comValorIpiExplicito = recalcularItemPorTotal(
    { id_produto: 1, quantidade: 2, ipi_aliquota: 10, valor_ipi: 20.00, total_com_ipi: 220.00 },
    { isImportedOrder: true, isComplemento: false }
  );
  assert.equal(comValorIpiExplicito.ipi_aliquota, 0);
  assert.equal(comValorIpiExplicito.valor_unitario, 100.00);
  assert.equal(comValorIpiExplicito.valor_ipi, 20.00);
  assert.equal(comValorIpiExplicito.total_com_ipi, 220.00);
});

test('recalcularItemPorTotal com isImportedOrder: false calcula valor unitário reverso e IPI pela alíquota', () => {
  const manual = recalcularItemPorTotal(
    { id_produto: 1, quantidade: 2, ipi_aliquota: 10, total_com_ipi: 220.00 },
    { isImportedOrder: false, isComplemento: false }
  );
  assert.equal(manual.valor_unitario, 100.00);
  assert.equal(manual.valor_ipi, 20.00);
  assert.equal(manual.total_com_ipi, 220.00);

  // Arredondamento reverso consistente com recálculo para frente
  const arredondado = recalcularItemPorTotal(
    { id_produto: 1, quantidade: 3, ipi_aliquota: 10, total_com_ipi: 100.00 },
    { isImportedOrder: false, isComplemento: false }
  );
  assert.equal(arredondado.valor_unitario, 30.30);
  assert.equal(arredondado.valor_ipi, 9.09);
  assert.equal(arredondado.total_com_ipi, 99.99);
});

test('recalcularItemPorValorIpi com isImportedOrder: true mantém ipi_aliquota: 0 e com false deriva alíquota', () => {
  const importado = recalcularItemPorValorIpi(
    { id_produto: 1, quantidade: 2, valor_unitario: 100.00, valor_ipi: 15.00, ipi_aliquota: 10 },
    { isImportedOrder: true, isComplemento: false }
  );
  assert.equal(importado.ipi_aliquota, 0);
  assert.equal(importado.valor_ipi, 15.00);
  assert.equal(importado.total_com_ipi, 215.00);

  const manual = recalcularItemPorValorIpi(
    { id_produto: 1, quantidade: 2, valor_unitario: 100.00, valor_ipi: 24.00, ipi_aliquota: 0 },
    { isImportedOrder: false, isComplemento: false }
  );
  assert.equal(manual.ipi_aliquota, 12);
  assert.equal(manual.valor_ipi, 24.00);
  assert.equal(manual.total_com_ipi, 224.00);
});

test('recalcularItemPedido com isImportedOrder: true zera ipi_aliquota legado e não calcula IPI automático', () => {
  const importado = recalcularItemPedido(
    { id_produto: 1, quantidade: 2, valor_unitario: 100.00, ipi_aliquota: 10, valor_ipi: null },
    { isImportedOrder: true, isComplemento: false }
  );
  assert.equal(importado.ipi_aliquota, 0);
  assert.equal(importado.valor_ipi, null);
  assert.equal(importado.total_com_ipi, 200.00);

  const importadoSemPreco = recalcularItemPedido(
    { id_produto: 1, quantidade: 2, valor_unitario: '', ipi_aliquota: 10, valor_ipi: 15 },
    { isImportedOrder: true, isComplemento: false }
  );
  assert.equal(importadoSemPreco.ipi_aliquota, 0);
  assert.equal(importadoSemPreco.valor_ipi, null);
  assert.equal(importadoSemPreco.total_com_ipi, null);

  const manual = recalcularItemPedido(
    { id_produto: 1, quantidade: 2, valor_unitario: 100.00, ipi_aliquota: 10 },
    { isImportedOrder: false, isComplemento: false }
  );
  assert.equal(manual.valor_ipi, 20.00);
  assert.equal(manual.total_com_ipi, 220.00);
});

test('recalculos de item preservam objeto original quando isComplemento: true', () => {
  const item = { id_produto: 1, quantidade: 2, valor_unitario: 50, ipi_aliquota: 10, valor_ipi: 5, total_com_ipi: 105 };
  assert.equal(recalcularItemPedido(item, { isImportedOrder: true, isComplemento: true }), item);
  assert.equal(recalcularItemPorTotal(item, { isImportedOrder: true, isComplemento: true }), item);
  assert.equal(recalcularItemPorValorIpi(item, { isImportedOrder: true, isComplemento: true }), item);
});
