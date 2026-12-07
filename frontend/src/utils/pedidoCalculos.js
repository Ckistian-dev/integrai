// frontend/src/utils/pedidoCalculos.js

const roundCurrency = (value) => {
    const num = Number(value) || 0;
    const rounded = Math.round((Math.abs(num) + Number.EPSILON) * 100) / 100;
    if (rounded === 0) return 0;
    return num < 0 ? -rounded : rounded;
};

export const calcularValoresItem = (item, produtoInfo) => {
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

    // IPI: Prioridade para o valor salvo no item, senão calcula pela alíquota do produto
    const ipiAliquota = Number(item.ipi_aliquota) || (produtoInfo ? Number(produtoInfo.ipi_aliquota) : 0) || 0;
    const valorIpi = roundCurrency(Number(item.valor_ipi) || (subtotal * (ipiAliquota / 100)) || 0);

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
