/**
 * Default sort helpers for GenericList models.
 * Keeps TikTok Shop orders sorted by most recent (`create_time` DESC)
 * without altering `/pedidos` or other model defaults.
 */

const normalizeSortEntries = (sort) => {
  if (!sort) return [];
  const list = Array.isArray(sort) ? [...sort] : (sort && sort.field ? [sort] : []);
  return list.filter((entry) => entry && entry.field);
};

export function getDefaultSortForModel(modelName, hasIdSeq = false) {
  if (modelName === 'tiktok_pedidos') {
    return [{ field: 'create_time', direction: 'desc' }];
  }
  return [{ field: hasIdSeq ? 'id_sequencial' : 'id', direction: 'desc' }];
}

export function normalizeLoadedSortForModel(modelName, sort, hasIdSeq = false) {
  if (modelName === 'tiktok_pedidos') {
    return getDefaultSortForModel('tiktok_pedidos', hasIdSeq);
  }

  const entries = normalizeSortEntries(sort);

  if (entries.length === 0) {
    return getDefaultSortForModel(modelName, hasIdSeq);
  }

  if (hasIdSeq) {
    return entries.map((entry) =>
      entry.field === 'id' ? { ...entry, field: 'id_sequencial' } : entry,
    );
  }

  return entries;
}
