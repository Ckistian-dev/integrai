// frontend/src/utils/importacaoUiHelpers.js
import { SEFAZ_FIELD_LIMITS, validateSefazEventText } from './fiscalSanitizer.js';

const DEFAULT_REGRA_LABELS = Object.freeze({
  DI: 'Usar configuração padrão da DI',
  DUIMP: 'Usar configuração padrão da DUIMP',
  SIMPLIFICADA_COURIER: 'Usar configuração padrão da remessa expressa',
  CONTA_ORDEM_ENCOMENDA: 'Usar configuração padrão da conta e ordem',
});

let clientKeySeq = 0;

function hasNonEmptyText(value) {
  return value !== null && value !== undefined && String(value).trim() !== '';
}

function canonicalizeSnapshotValue(value) {
  if (Array.isArray(value)) {
    return value.map((item) => canonicalizeSnapshotValue(item));
  }
  if (value && typeof value === 'object') {
    const out = {};
    for (const key of Object.keys(value).sort()) {
      if (key === '_clientKey') continue;
      const v = value[key];
      if (v === undefined) continue;
      out[key] = canonicalizeSnapshotValue(v);
    }
    return out;
  }
  if (typeof value === 'number' && !Number.isFinite(value)) {
    return null;
  }
  return value;
}

function roundDecimalParts(intPart, fracPart, scale) {
  if (fracPart.length <= scale) {
    return {
      intPart,
      fracPart: scale > 0 ? fracPart.padEnd(scale, '0') : '',
    };
  }

  const keptFrac = scale > 0 ? fracPart.slice(0, scale) : '';
  const nextDigit = fracPart.charCodeAt(scale) - 48;
  if (nextDigit < 5) {
    return { intPart, fracPart: keptFrac };
  }

  const digits = `${intPart}${keptFrac}`.split('').map((ch) => Number(ch));
  let carry = 1;
  for (let i = digits.length - 1; i >= 0 && carry > 0; i -= 1) {
    const sum = digits[i] + carry;
    digits[i] = sum % 10;
    carry = Math.floor(sum / 10);
  }
  if (carry > 0) {
    digits.unshift(carry);
  }

  const joined = digits.join('');
  if (scale === 0) {
    return { intPart: joined, fracPart: '' };
  }
  return {
    intPart: joined.slice(0, joined.length - scale) || '0',
    fracPart: joined.slice(joined.length - scale),
  };
}

/**
 * Filtra processos de importação por busca textual, status e modalidade e aplica paginação segura.
 */
export function filterAndPaginateImportacoes(
  items,
  { search = '', status = '', modalidade = '', page = 1, pageSize = 20 } = {},
) {
  const list = Array.isArray(items) ? items : [];
  const q = String(search ?? '').trim().toLowerCase();
  const statusFilter = String(status ?? '').trim();
  const modalidadeFilter = String(modalidade ?? '').trim();

  const filtered = list.filter((item) => {
    if (!item || typeof item !== 'object') return false;
    if (statusFilter && item.status !== statusFilter) return false;
    if (modalidadeFilter && item.modalidade !== modalidadeFilter) return false;
    if (!q) return true;

    const candidates = [
      item.numero_processo,
      item.numero_di,
      item.fornecedor_nome,
      item.fornecedor?.nome_razao,
    ];
    return candidates.some((field) => String(field ?? '').toLowerCase().includes(q));
  });

  const parsedSize = Number(pageSize);
  const safePageSize = Number.isFinite(parsedSize) && parsedSize > 0 ? Math.floor(parsedSize) : 20;
  const totalItems = filtered.length;
  const totalPages = totalItems === 0 ? 1 : Math.ceil(totalItems / safePageSize);
  const parsedPage = Number(page);
  const requestedPage = Number.isFinite(parsedPage) ? Math.floor(parsedPage) : 1;
  const currentPage = totalItems === 0 ? 1 : Math.min(Math.max(1, requestedPage), totalPages);
  const offset = (currentPage - 1) * safePageSize;
  const paginated = filtered.slice(offset, offset + safePageSize);

  return {
    items: paginated,
    totalItems,
    totalPages,
    currentPage,
    startIndex: totalItems === 0 ? 0 : offset + 1,
    endIndex: totalItems === 0 ? 0 : offset + paginated.length,
  };
}

/**
 * Formata uma contagem com singular ou plural em português natural.
 */
export function formatCountLabel(count, singular, plural) {
  const numeric = Number(count);
  const safeCount = Number.isFinite(numeric) ? numeric : 0;
  return `${safeCount} ${safeCount === 1 ? singular : plural}`;
}

/**
 * Retorna o texto da opção padrão de regra tributária conforme a modalidade de importação.
 */
export function getDefaultRegraLabel(modalidade) {
  return DEFAULT_REGRA_LABELS[modalidade] || 'Usar configuração padrão da importação';
}

/**
 * Avalia quais etapas (1 a 5) do assistente possuem preenchimento real concluído.
 */
export function getImportacaoStepCompletion(processo, step5Config = {}) {
  const p = processo && typeof processo === 'object' ? processo : {};
  const s5 = step5Config && typeof step5Config === 'object' ? step5Config : {};

  const step1 =
    Boolean(p.id_fornecedor) &&
    (hasNonEmptyText(p.numero_di) || hasNonEmptyText(p.numero_processo));

  const step2 = hasNonEmptyText(p.local_desembaraco) && hasNonEmptyText(p.uf_desembaraco);

  const step3 =
    Array.isArray(p.adicoes) &&
    p.adicoes.length > 0 &&
    Array.isArray(p.itens) &&
    p.itens.length > 0 &&
    p.itens.every((it) => Boolean(it?.id_produto));

  const step4 =
    Number(p.valor_total_nf_estimado || 0) > 0 ||
    Number(p.total_nf || 0) > 0 ||
    Number(p.total_valor_aduaneiro || 0) > 0;

  const step5 =
    p.status === 'nfe_emitida' ||
    Boolean(p.id_pedido_nfe) ||
    (Boolean(s5.id_regra_tributaria) && Boolean(s5.id_classificacao_contabil));

  return {
    1: step1,
    2: step2,
    3: step3,
    4: step4,
    5: step5,
  };
}

/**
 * Gera um snapshot determinístico do estado do assistente para detecção de alterações não salvas.
 */
export function createWizardSnapshot(processo, step5Config = {}) {
  return JSON.stringify({
    processo: canonicalizeSnapshotValue(processo && typeof processo === 'object' ? processo : {}),
    step5Config: canonicalizeSnapshotValue(step5Config && typeof step5Config === 'object' ? step5Config : {}),
  });
}

/**
 * Indica se houve alteração real no processo ou na configuração da etapa 5 em relação ao snapshot salvo.
 */
export function isProcessoDirty(processo, step5Config, savedSnapshot) {
  if (typeof savedSnapshot !== 'string' || !savedSnapshot) return false;
  return createWizardSnapshot(processo, step5Config) !== savedSnapshot;
}

/**
 * Valida a justificativa de cancelamento aplicando regra SEFAZ (>= 15 caracteres válidos) para NF-e emitida
 * e mínimo de 5 caracteres para rascunhos ou processos sem NF-e.
 */
export function validateCancelJustificativa(justificativa, status) {
  if (status === 'nfe_emitida') {
    const res = validateSefazEventText(justificativa, {
      minLength: 15,
      maxLength: SEFAZ_FIELD_LIMITS.xJust,
      label: 'Justificativa',
    });
    return {
      valid: res.valid,
      minLength: 15,
      length: res.length,
      message: res.error || '',
    };
  }

  const minLength = 5;
  const length = String(justificativa ?? '').trim().length;
  const valid = length >= minLength;
  return {
    valid,
    minLength,
    length,
    message: valid ? '' : `Informe pelo menos ${minLength} caracteres na justificativa (atual: ${length}).`,
  };
}

/**
 * Converte valores numéricos no formato brasileiro ("1.250,50") ou API ("5.1234") para string decimal com ponto.
 */
export function parseDecimalBrToApi(rawValue, scale = 2) {
  if (rawValue === null || rawValue === undefined) return '';

  const safeScale = Number.isInteger(scale) && scale >= 0 ? scale : 2;
  let cleaned = '';
  if (typeof rawValue === 'number') {
    if (!Number.isFinite(rawValue)) return '';
    const numStr = String(rawValue);
    cleaned = /[eE]/.test(numStr) ? rawValue.toFixed(Math.min(20, safeScale + 6)) : numStr;
  } else {
    cleaned = String(rawValue).trim().replace(/\s+/g, '').replace(/^R\$/i, '');
  }

  const signMatch = cleaned.match(/^([+-])?(.*)$/);
  const isNegative = signMatch?.[1] === '-';
  cleaned = signMatch?.[2] || '';

  if (!cleaned || /[^0-9.,]/.test(cleaned) || !/\d/.test(cleaned)) return '';

  const hasComma = cleaned.includes(',');
  const hasDot = cleaned.includes('.');

  if (hasComma && hasDot) {
    if (cleaned.lastIndexOf(',') > cleaned.lastIndexOf('.')) {
      cleaned = cleaned.replace(/\./g, '').replace(',', '.');
    } else {
      cleaned = cleaned.replace(/,/g, '');
    }
  } else if (hasComma) {
    cleaned = (cleaned.match(/,/g) || []).length > 1
      ? cleaned.replace(/,/g, '')
      : cleaned.replace(',', '.');
  } else if (hasDot && (cleaned.match(/\./g) || []).length > 1) {
    cleaned = cleaned.replace(/\./g, '');
  }

  const parts = cleaned.split('.');
  if (parts.length > 2) return '';

  const [rawInt = '0', rawFrac = ''] = parts;
  const safeInt = rawInt.replace(/^0+(?=\d)/, '') || '0';
  const { intPart, fracPart } = roundDecimalParts(safeInt, rawFrac, safeScale);
  const isZero = intPart === '0' && /^0*$/.test(fracPart);
  const sign = isNegative && !isZero ? '-' : '';

  return safeScale > 0 ? `${sign}${intPart}.${fracPart}` : `${sign}${intPart}`;
}

/**
 * Formata um valor decimal da API para exibição brasileira com separador de milhar e vírgula decimal.
 */
export function formatApiDecimalToBr(apiValue, scale = 2) {
  const safeScale = Number.isInteger(scale) && scale >= 0 ? scale : 2;
  const normalized = parseDecimalBrToApi(apiValue, safeScale);
  if (!normalized) return '';

  const isNegative = normalized.startsWith('-');
  const unsigned = isNegative ? normalized.slice(1) : normalized;
  const [intPart, fracPart = ''] = unsigned.split('.');
  const formattedInt = intPart.replace(/\B(?=(\d{3})+(?!\d))/g, '.');
  const sign = isNegative ? '-' : '';

  return safeScale > 0 ? `${sign}${formattedInt},${fracPart}` : `${sign}${formattedInt}`;
}

/**
 * Remove pontuação de NCM e limita aos 8 dígitos oficiais da tabela NCM/SEFAZ.
 */
export function normalizeNcmInput(rawValue) {
  if (rawValue === null || rawValue === undefined) return '';
  return String(rawValue).replace(/\D/g, '').slice(0, SEFAZ_FIELD_LIMITS.NCM);
}

/**
 * Garante uma chave `_clientKey` estável em cada item da lista sem mutar os objetos originais.
 */
export function ensureClientKeys(list, prefix = 'row') {
  if (!Array.isArray(list)) return [];
  return list.map((item) => {
    if (!item || typeof item !== 'object') return item;
    if (typeof item._clientKey === 'string' && item._clientKey) {
      return { ...item };
    }
    const hasSeq =
      item.id_sequencial !== undefined &&
      item.id_sequencial !== null &&
      String(item.id_sequencial).trim() !== '';
    const clientKey = hasSeq
      ? `${prefix}-seq-${item.id_sequencial}`
      : `${prefix}-tmp-${++clientKeySeq}`;
    return { ...item, _clientKey: clientKey };
  });
}

/**
 * Remove a adição no índice informado e limpa `n_adicao` nos itens vinculados a ela.
 */
export function syncAdicaoRemoval(adicoes, itens, adicaoIndex) {
  const safeAdicoes = Array.isArray(adicoes) ? adicoes : [];
  const safeItens = Array.isArray(itens) ? itens : [];

  if (!Number.isInteger(adicaoIndex) || adicaoIndex < 0 || adicaoIndex >= safeAdicoes.length) {
    return {
      adicoes: [...safeAdicoes],
      itens: safeItens.map((item) => (item && typeof item === 'object' ? { ...item } : item)),
      affectedCount: 0,
    };
  }

  const removed = safeAdicoes[adicaoIndex];
  const nextAdicoes = safeAdicoes.filter((_, idx) => idx !== adicaoIndex);
  const removedNum = removed?.n_adicao;
  const hasRemovedNum = hasNonEmptyText(removedNum);
  const stillExists =
    hasRemovedNum && nextAdicoes.some((a) => hasNonEmptyText(a?.n_adicao) && String(a.n_adicao) === String(removedNum));

  let affectedCount = 0;
  const nextItens = safeItens.map((item) => {
    if (!item || typeof item !== 'object') return item;
    if (
      hasRemovedNum &&
      !stillExists &&
      hasNonEmptyText(item.n_adicao) &&
      String(item.n_adicao) === String(removedNum)
    ) {
      affectedCount += 1;
      return { ...item, n_adicao: '' };
    }
    return { ...item };
  });

  return {
    adicoes: nextAdicoes,
    itens: nextItens,
    affectedCount,
  };
}
