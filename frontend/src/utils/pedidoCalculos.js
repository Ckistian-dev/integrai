// frontend/src/utils/pedidoCalculos.js

const roundCurrency = (value) => {
    const num = Number(value) || 0;
    const rounded = Math.round((Math.abs(num) + Number.EPSILON) * 100) / 100;
    if (rounded === 0) return 0;
    return num < 0 ? -rounded : rounded;
};

const MARKETPLACE_ORIGENS = new Set([
    'shopee',
    'mercado livre',
    'mercadolivre',
    'tiktok shop',
    'tiktok',
    'magento',
    'magento ecommerce',
    'importado',
]);

const MARKETPLACE_ID_FIELDS = [
    'shopee_order_sn',
    'meli_order_id',
    'meli_pack_id',
    'meli_shipment_id',
    'tiktok_order_id',
    'magento_order_id',
];

export const isPedidoImportado = (pedido) => {
    if (!pedido || typeof pedido !== 'object') return false;
    const hasMarketplaceId = MARKETPLACE_ID_FIELDS.some((field) => {
        const val = pedido[field];
        return val !== undefined && val !== null && String(val).trim() !== '';
    });
    if (hasMarketplaceId) return true;
    const origem = String(pedido.origem_venda || '').trim().toLowerCase();
    return MARKETPLACE_ORIGENS.has(origem);
};

export const calcularValoresItem = (item, produtoInfo, options = {}) => {
    const quantidade = Number(item.quantidade) || Number(item.quantidade_itens) || 1;
    const desconto = Number(item.desconto) || 0;

    // Valor Unitário: Prioridade para o valor salvo no pedido
    let precoUnitario = Number(item.valor_unitario) || Number(item.preco_unitario) || 0;

    // Se não tiver valor no pedido, usa o do banco de dados (produto atual)
    if (precoUnitario === 0 && produtoInfo && produtoInfo.preco) {
        precoUnitario = parseFloat(produtoInfo.preco);
    }

    // Subtotal bruto do item: pedido.desconto já consolida o desconto total do pedido
    const subtotal = roundCurrency(quantidade * precoUnitario);

    const disableAutoIpi = Boolean(options?.disableAutoIpi);

    // IPI: Em pedidos importados (disableAutoIpi), não aplica fallback do produto nem cálculo automático por alíquota
    const ipiAliquota = disableAutoIpi
        ? (Number(item.ipi_aliquota) || 0)
        : (Number(item.ipi_aliquota) || (produtoInfo ? Number(produtoInfo.ipi_aliquota) : 0) || 0);
    const valorIpi = disableAutoIpi
        ? roundCurrency(Number(item.valor_ipi) || 0)
        : roundCurrency(Number(item.valor_ipi) || (subtotal * (ipiAliquota / 100)) || 0);

    // Total do item com IPI
    const totalComIpi = roundCurrency(subtotal + valorIpi);

    return {
        ...item,
        preco_unitario: precoUnitario,
        desconto: desconto,
        subtotal: subtotal,
        valor_ipi: valorIpi,
        ipi_aliquota: ipiAliquota,
        total_com_desconto: totalComIpi
    };
};

export const calcularTotaisPedido = (pedido = {}, itensCalculados = []) => {
    const safePedido = pedido || {};
    const safeItens = Array.isArray(itensCalculados) ? itensCalculados : [];

    const totalItens = roundCurrency(safeItens.reduce((acc, item) => acc + (Number(item.subtotal) || 0), 0));
    const totalIpi = roundCurrency(safeItens.reduce((acc, item) => acc + (Number(item.valor_ipi) || 0), 0));

    const valorFrete = roundCurrency(safePedido.valor_frete);
    const ipiFrete = roundCurrency(safePedido.ipi_frete);
    const descontoGeral = roundCurrency(safePedido.desconto);
    const totalFinal = roundCurrency(totalItens + totalIpi + valorFrete + ipiFrete - descontoGeral);

    return {
        totalItens,
        totalIpi,
        valorFrete,
        ipiFrete,
        descontoGeral,
        totalFinal,
    };
};

export const recalcularItemPedido = (item, { isImportedOrder = false, isComplemento = false } = {}) => {
    if (isComplemento) {
        return item;
    }

    const unitPrice = Number(item.valor_unitario || 0);
    if (!unitPrice) {
        return {
            ...item,
            ...(isImportedOrder ? { ipi_aliquota: 0 } : {}),
            valor_ipi: null,
            total_com_ipi: null,
        };
    }

    const qtd = Number(item.quantidade || 0);
    const subtotal = roundCurrency(qtd * unitPrice);

    if (isImportedOrder) {
        const existingIpi = Number(item.valor_ipi) || 0;
        const valorIpi = existingIpi > 0 ? roundCurrency(existingIpi) : null;
        return {
            ...item,
            ipi_aliquota: 0,
            valor_ipi: valorIpi,
            total_com_ipi: subtotal > 0 ? roundCurrency(subtotal + (valorIpi || 0)) : null,
        };
    }

    const ipiRate = Number(item.ipi_aliquota || 0);
    const ipiValue = roundCurrency(subtotal * (ipiRate / 100));

    return {
        ...item,
        valor_ipi: ipiValue > 0 ? ipiValue : null,
        total_com_ipi: subtotal > 0 ? roundCurrency(subtotal + ipiValue) : null,
    };
};

export const recalcularItemPorTotal = (item, { isImportedOrder = false, isComplemento = false } = {}) => {
    if (isComplemento) {
        return item;
    }

    const totalWithIpi = Number(item.total_com_ipi || 0);
    const qtd = Number(item.quantidade || 0);

    if (qtd <= 0) {
        return item;
    }

    if (isImportedOrder) {
        const existingIpi = Number(item.valor_ipi) > 0 ? roundCurrency(item.valor_ipi) : null;
        const unitPrice = roundCurrency(Math.max(0, (totalWithIpi - (existingIpi || 0)) / qtd));
        const subtotal = roundCurrency(qtd * unitPrice);
        const newTotal = roundCurrency(subtotal + (existingIpi || 0));

        return {
            ...item,
            ipi_aliquota: 0,
            valor_unitario: unitPrice,
            valor_ipi: existingIpi,
            total_com_ipi: newTotal,
        };
    }

    const ipiRate = Number(item.ipi_aliquota || 0);
    const factor = 1 + (ipiRate / 100);
    const unitPrice = roundCurrency(totalWithIpi / (qtd * factor));
    const subtotal = roundCurrency(qtd * unitPrice);
    const ipiValue = roundCurrency(subtotal * (ipiRate / 100));
    const newTotal = roundCurrency(subtotal + ipiValue);

    return {
        ...item,
        valor_unitario: unitPrice,
        valor_ipi: ipiValue,
        total_com_ipi: newTotal,
    };
};

export const recalcularItemPorValorIpi = (item, { isImportedOrder = false, isComplemento = false } = {}) => {
    if (isComplemento) {
        return item;
    }

    const qtd = Number(item.quantidade || 0);
    const unitPrice = Number(item.valor_unitario || 0);
    const valorIpi = roundCurrency(Number(item.valor_ipi || 0));
    const subtotal = roundCurrency(qtd * unitPrice);
    const newTotal = roundCurrency(subtotal + valorIpi);

    if (isImportedOrder) {
        return {
            ...item,
            ipi_aliquota: 0,
            valor_ipi: valorIpi,
            total_com_ipi: newTotal,
        };
    }

    const newIpiRate = subtotal > 0 ? (valorIpi / subtotal) * 100 : Number(item.ipi_aliquota || 0);

    return {
        ...item,
        ipi_aliquota: parseFloat(newIpiRate.toFixed(4)),
        valor_ipi: valorIpi,
        total_com_ipi: newTotal,
    };
};
