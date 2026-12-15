const INVALID_PRODUCT_DESCRIPTIONS = new Set([
  'erro ao carregar produto',
  'carregando...',
  'produto não encontrado',
]);

/**
 * Extrai o identificador de produto de um item de pedido.
 */
export function getPedidoItemProductId(item) {
  if (!item || typeof item !== 'object') return null;
  const pid = item.id_produto ?? item.produto_id ?? null;
  return pid === '' ? null : pid;
}

/**
 * Retorna a descrição apenas quando for um texto válido (ignora placeholders de erro/carregamento).
 */
export function getValidItemDescription(rawDescription) {
  if (typeof rawDescription !== 'string') return '';
  const trimmed = rawDescription.trim();
  if (!trimmed) return '';
  if (INVALID_PRODUCT_DESCRIPTIONS.has(trimmed.toLowerCase())) return '';
  return trimmed;
}

/**
 * Extrai os IDs únicos e válidos de produto de uma lista de itens de pedido.
 */
export function extractUniqueProductIds(itens) {
  if (!Array.isArray(itens)) return [];
  const seen = new Set();
  const ids = [];
  for (const item of itens) {
    const pid = getPedidoItemProductId(item);
    if (pid !== null && pid !== undefined && !seen.has(String(pid))) {
      seen.add(String(pid));
      ids.push(pid);
    }
  }
  return ids;
}

/**
 * Resolve descrição e SKU de um item priorizando os dados carregados da API de produtos.
 */
export function resolvePedidoItemProductDisplay(item, index = 0, produtosMap = {}) {
  const pid = getPedidoItemProductId(item);
  const produtoInfo =
    pid !== null && pid !== undefined && produtosMap
      ? produtosMap[pid] ?? produtosMap[String(pid)] ?? null
      : null;

  const descricao =
    getValidItemDescription(produtoInfo?.descricao) ||
    getValidItemDescription(item?.descricao) ||
    getValidItemDescription(item?.nome) ||
    getValidItemDescription(item?.produto) ||
    (pid !== null && pid !== undefined ? `Produto #${pid}` : `Item ${index + 1}`);

  const sku = produtoInfo?.sku || item?.sku || '';

  return {
    productId: pid,
    descricao,
    sku,
    produtoInfo,
  };
}

/**
 * Remove campos transitórios de UI da programação antes de persistir pedido.itens no backend
 * e impede a gravação de placeholders corrompidos como "Erro ao carregar produto".
 */
export function sanitizeProgramacaoItensForSave(itensState) {
  if (!Array.isArray(itensState)) return [];
  return itensState.map((item) => {
    const {
      temEstoque: _temEstoque,
      estoqueOpcoes: _estoqueOpcoes,
      retiradasSelecionadas: _retiradasSelecionadas,
      ...persisted
    } = item || {};

    const pid = getPedidoItemProductId(persisted);
    const cleanDesc =
      getValidItemDescription(persisted.descricao) ||
      getValidItemDescription(persisted.nome) ||
      (pid !== null && pid !== undefined ? `Produto #${pid}` : '');

    if (cleanDesc) {
      persisted.descricao = cleanDesc;
    } else {
      delete persisted.descricao;
    }

    return persisted;
  });
}
