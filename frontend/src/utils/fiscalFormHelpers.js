// frontend/src/utils/fiscalFormHelpers.js
import { SEFAZ_FIELD_LIMITS, sanitizeSefazText } from './fiscalSanitizer.js';

export const FISCAL_RAW_EXCLUDED_FIELDS = new Set([
  'senha',
  'password',
  'certificado_senha',
  'url_logo',
  'url_imagem',
  'xml_autorizado',
  'xml_retorno',
  'xml_completo',
  'pdf_danfe',
  'pdf_cce',
  'cor_sidebar',
  'intelipost_tracking_url',
  'api_key',
  'partner_key',
  'client_secret',
  'consumer_secret',
  'app_secret',
  'access_token',
  'refresh_token',
  'token_secret',
  'webhook_token',
  'payload_origem',
  'xml_origem',
]);

export const FISCAL_MULTILINE_SEMI_FIELDS = new Set(['observacoes_nf', 'correcao']);
export const FISCAL_PRESERVE_NEWLINE_FIELDS = new Set(['observacao', 'observacoes']);
export const FISCAL_MODELS = new Set([
  'cadastros',
  'empresas',
  'produtos',
  'pedidos',
  'nfe_inutilizacoes',
  'processos_importacao',
]);

const NON_SANITIZED_FIELD_TYPES = new Set([
  'password',
  'file',
  'image_upload_or_url',
  'color',
  'date',
  'datetime',
  'select',
  'multiselect',
  'boolean',
]);

/**
 * Sanitiza cada linha individualmente preservando quebras de linha internas (`\n`).
 * Espelha `FiscalBaseModel._FISCAL_PRESERVE_NEWLINE_FIELDS` do backend.
 *
 * @param {*} value
 * @returns {string}
 */
export function sanitizePreservingNewlines(value) {
  if (value === null || value === undefined) return '';
  return String(value)
    .split(/\r?\n/)
    .map((line) => sanitizeSefazText(line))
    .filter(Boolean)
    .join('\n')
    .trim();
}

function shouldSanitizeField(field, modelName) {
  if (!field || !field.name) return false;
  if (FISCAL_RAW_EXCLUDED_FIELDS.has(field.name)) return false;
  if (field.ui_type === 'password' || NON_SANITIZED_FIELD_TYPES.has(field.type)) {
    return false;
  }
  if (field.fiscal_sanitize === true) return true;
  if (FISCAL_MODELS.has(modelName) && (field.type === 'text' || field.type === 'textarea' || field.type === 'email')) {
    return true;
  }
  return false;
}

/**
 * Sanitiza campos de texto fiscais no payload do GenericForm antes de enviar ao backend,
 * respeitando `field.max_length` apenas quando explicitamente definido (sem truncar campos
 * ilimitados no banco de dados).
 *
 * @param {Object} formData
 * @param {Array<Object>} fields
 * @param {string} modelName
 * @returns {Object}
 */
export function sanitizeGenericFormPayload(formData, fields = [], modelName = '') {
  const payload = { ...(formData || {}) };
  const fieldMap = new Map();
  for (const field of fields || []) {
    if (field?.name) {
      fieldMap.set(field.name, field);
    }
  }

  for (const [key, val] of Object.entries(payload)) {
    if (typeof val !== 'string') continue;
    const field = fieldMap.get(key);
    if (!shouldSanitizeField(field, modelName)) continue;

    if (FISCAL_PRESERVE_NEWLINE_FIELDS.has(key)) {
      payload[key] = sanitizePreservingNewlines(val);
    } else if (FISCAL_MULTILINE_SEMI_FIELDS.has(key)) {
      payload[key] = sanitizeSefazText(val, {
        maxLength: typeof field.max_length === 'number' ? field.max_length : null,
        newlineSeparator: '; ',
      });
    } else {
      payload[key] = sanitizeSefazText(val, {
        maxLength: typeof field.max_length === 'number' ? field.max_length : null,
        newlineSeparator: ' ',
      });
    }
  }

  return payload;
}

/**
 * Converte respostas de erro do FastAPI (string 400 ou lista de validação 422)
 * em mapa de erros por campo e resumo legível para toast.
 *
 * @param {*} detail
 * @param {Array<Object>} [fields=[]]
 * @returns {{ fieldErrors: Object<string, string>, messages: string[], summary: string|null }}
 */
export function parseFastApiErrors(detail, fields = []) {
  const fieldErrors = {};
  const messages = [];

  if (!detail) {
    return { fieldErrors, messages, summary: null };
  }

  if (typeof detail === 'string') {
    const trimmed = detail.trim();
    return {
      fieldErrors,
      messages: trimmed ? [trimmed] : [],
      summary: trimmed || null,
    };
  }

  const labelMap = new Map();
  for (const f of fields || []) {
    if (f?.name) {
      labelMap.set(f.name, f.label || f.name);
    }
  }

  if (Array.isArray(detail)) {
    for (const item of detail) {
      if (!item) continue;
      if (typeof item === 'string') {
        const trimmed = item.trim();
        if (trimmed && !messages.includes(trimmed)) messages.push(trimmed);
        continue;
      }
      const rawMsg = typeof item.msg === 'string' ? item.msg : JSON.stringify(item);
      const cleanMsg = rawMsg.replace(/^Value error,\s*/i, '').trim();
      const locParts = Array.isArray(item.loc)
        ? item.loc.filter((part) => part !== 'body' && part !== 'query' && part !== 'path')
        : [];
      const fieldKey = locParts.find((part) => typeof part === 'string') || null;

      if (fieldKey && !fieldErrors[fieldKey]) {
        fieldErrors[fieldKey] = cleanMsg;
      }

      const fieldLabel = fieldKey ? labelMap.get(fieldKey) || fieldKey : null;
      const formatted = fieldLabel ? `${fieldLabel}: ${cleanMsg}` : cleanMsg;
      if (formatted && !messages.includes(formatted)) {
        messages.push(formatted);
      }
    }
    return {
      fieldErrors,
      messages,
      summary: messages.length > 0 ? messages.join('; ') : null,
    };
  }

  if (typeof detail === 'object') {
    const text = detail.message || detail.detail || JSON.stringify(detail);
    return {
      fieldErrors,
      messages: text ? [String(text)] : [],
      summary: text ? String(text) : null,
    };
  }

  const fallback = String(detail);
  return { fieldErrors, messages: [fallback], summary: fallback };
}

function cleanOptionalFiscalStr(value, options = {}) {
  if (value === null || value === undefined) return null;
  const cleaned = sanitizeSefazText(value, options);
  return cleaned === '' ? null : cleaned;
}

function cleanOptionalMultiline(value) {
  if (value === null || value === undefined) return null;
  const cleaned = sanitizePreservingNewlines(value);
  return cleaned === '' ? null : cleaned;
}

/**
 * Sanitiza payload completo do Wizard de Importação (capa, adições e itens)
 * antes do envio para `/importacoes`.
 *
 * @param {Object} proc
 * @returns {Object}
 */
export function sanitizeImportacaoPayload(proc) {
  const cleanDate = (v) => (v ? v : null);

  const adicoes = Array.isArray(proc.adicoes)
    ? proc.adicoes.map((ad) => ({
        ...ad,
        ncm: cleanOptionalFiscalStr(ad.ncm, { maxLength: 10 }) ?? '',
        beneficio_fiscal: cleanOptionalFiscalStr(ad.beneficio_fiscal),
      }))
    : [];

  const itens = Array.isArray(proc.itens)
    ? proc.itens.map((it) => ({
        ...it,
        codigo_fabricante: cleanOptionalFiscalStr(it.codigo_fabricante, {
          maxLength: SEFAZ_FIELD_LIMITS.cFabricante,
        }),
        descricao: cleanOptionalFiscalStr(it.descricao),
        ncm: cleanOptionalFiscalStr(it.ncm, { maxLength: 10 }),
        unidade: cleanOptionalFiscalStr(it.unidade, { maxLength: SEFAZ_FIELD_LIMITS.uCom }),
        cfop: cleanOptionalFiscalStr(it.cfop, { maxLength: SEFAZ_FIELD_LIMITS.CFOP }),
        numero_drawback: cleanOptionalFiscalStr(it.numero_drawback, {
          maxLength: SEFAZ_FIELD_LIMITS.nDraw,
        }),
      }))
    : [];

  return {
    numero_processo:
      cleanOptionalFiscalStr(proc.numero_processo, { maxLength: 50 }) || `IMP-${Date.now()}`,
    modalidade: proc.modalidade || 'DI',
    status: proc.status || 'rascunho',
    id_fornecedor: proc.id_fornecedor ? Number(proc.id_fornecedor) : null,
    id_despachante: proc.id_despachante ? Number(proc.id_despachante) : null,
    id_adquirente_encomendante: proc.id_adquirente_encomendante
      ? Number(proc.id_adquirente_encomendante)
      : null,
    moeda: sanitizeSefazText(proc.moeda || 'USD', { maxLength: 3, uppercase: true }) || 'USD',
    taxa_cambio: Number(proc.taxa_cambio || 1),
    criterio_rateio: proc.criterio_rateio || 'valor',
    numero_di: cleanOptionalFiscalStr(proc.numero_di, { maxLength: SEFAZ_FIELD_LIMITS.nDI }),
    data_registro: cleanDate(proc.data_registro),
    local_desembaraco: cleanOptionalFiscalStr(proc.local_desembaraco, {
      maxLength: SEFAZ_FIELD_LIMITS.xLocDesemb,
    }),
    uf_desembaraco: cleanOptionalFiscalStr(proc.uf_desembaraco, { maxLength: 2, uppercase: true }),
    data_desembaraco: cleanDate(proc.data_desembaraco),
    via_transporte: cleanOptionalFiscalStr(proc.via_transporte, { maxLength: 4 }),
    valor_afrmm: Number(proc.valor_afrmm || 0),
    tipo_intermedio: cleanOptionalFiscalStr(proc.tipo_intermedio, { maxLength: 2 }),
    cnpj_terceiro: cleanOptionalFiscalStr(proc.cnpj_terceiro, { maxLength: 18, uppercase: true }),
    uf_terceiro: cleanOptionalFiscalStr(proc.uf_terceiro, { maxLength: 2, uppercase: true }),
    codigo_exportador: cleanOptionalFiscalStr(proc.codigo_exportador, {
      maxLength: SEFAZ_FIELD_LIMITS.cExportador,
    }),
    valor_frete_intl: Number(proc.valor_frete_intl || 0),
    valor_seguro_intl: Number(proc.valor_seguro_intl || 0),
    valor_siscomex: Number(proc.valor_siscomex || 0),
    valor_capatazia: Number(proc.valor_capatazia || 0),
    valor_despachante: Number(proc.valor_despachante || 0),
    outras_despesas_aduaneiras: Number(proc.outras_despesas_aduaneiras || 0),
    observacoes: cleanOptionalMultiline(proc.observacoes),
    adicoes,
    itens,
  };
}

/**
 * Formata CNPJ numérico ou alfanumérico de 14 caracteres como `XX.XXX.XXX/XXXX-XX`.
 *
 * @param {*} value
 * @returns {string}
 */
export function formatCnpjForDisplay(value) {
  if (!value) return '';
  const clean = String(value).replace(/[^a-zA-Z0-9]/g, '').toUpperCase();
  if (clean.length === 14) {
    return `${clean.slice(0, 2)}.${clean.slice(2, 5)}.${clean.slice(5, 8)}/${clean.slice(8, 12)}-${clean.slice(12, 14)}`;
  }
  return String(value).trim();
}
