// frontend/src/utils/fiscalSanitizer.js

/**
 * Limites oficiais de tamanho (em caracteres) das tags TString/TJust do leiaute SEFAZ PL_010i.
 * Espelha `SEFAZ_FIELD_SPECS` de `backend/app/fiscal/sanitizer.py`.
 */
export const SEFAZ_FIELD_LIMITS = Object.freeze({
  xNome: 60,
  xFant: 60,
  xLgr: 60,
  nro: 60,
  xCpl: 60,
  xBairro: 60,
  xMun: 60,
  xPais: 60,
  natOp: 60,
  xContato: 60,
  cProd: 60,
  xProd: 120,
  uCom: 6,
  uTrib: 6,
  infAdProd: 500,
  infAdFisco: 2000,
  infCpl: 5000,
  xCorrecao: 1000,
  xJust: 255,
  xJustContingencia: 256,
  esp: 60,
  marca: 60,
  nVol: 60,
  nLacre: 60,
  nFat: 60,
  nDup: 60,
  RNTC: 20,
  nDI: 15,
  xLocDesemb: 60,
  cExportador: 60,
  cFabricante: 60,
  nDraw: 20,
  verProc: 20,
  IM: 15,
  email: 60,
  emailRespTec: 60,
  idEstrangeiro: 20,
  fone: 14,
  placa: 7,
  CEP: 8,
  NCM: 8,
  CEST: 7,
  cMun: 7,
  CFOP: 4,
});

const TYPOGRAPHIC_MAP = {
  '\u00a0': ' ',
  '\u2013': '-',
  '\u2014': '-',
  '\u2212': '-',
  '\u201c': '"',
  '\u201d': '"',
  '\u2018': "'",
  '\u2019': "'",
  '\u2022': '-',
  '\u2026': '...',
};

const TYPOGRAPHIC_RE = /[\u00a0\u2013\u2014\u2212\u201c\u201d\u2018\u2019\u2022\u2026]/g;
const NEWLINE_TAB_RE = /[\r\n\t\v\f]+/g;
const MULTI_SPACE_RE = / +/g;
const MULTI_SEMI_RE = /(?:\s*;\s*)+/g;

function isSefazCodePoint(code) {
  if (code >= 0x20 && code <= 0x7e) return true;
  return code >= 0xa1 && code <= 0xff && code !== 0xad;
}

function filterSefazChars(text) {
  let out = '';
  for (const ch of text) {
    if (isSefazCodePoint(ch.codePointAt(0))) {
      out += ch;
    }
  }
  return out;
}

/**
 * Sanitiza texto livre para conformidade com o tipo `TString` da SEFAZ.
 *
 * Aplica normalização NFC, substituição tipográfica, conversão de quebras de linha/tabs,
 * conversão opcional para maiúsculas antes da filtragem, remoção de controles C0/C1,
 * soft-hyphen (0xAD) e caracteres fora de [0x20-0x7E, 0xA1-0xFF], colapso de espaços
 * e truncamento seguro sem deixar espaços ou `;` soltos nas pontas.
 *
 * @param {*} value
 * @param {Object} [options]
 * @param {number|null} [options.maxLength=null]
 * @param {string} [options.newlineSeparator=' ']
 * @param {boolean} [options.uppercase=false]
 * @returns {string}
 */
export function sanitizeSefazText(
  value,
  { maxLength = null, newlineSeparator = ' ', uppercase = false } = {},
) {
  if (value === null || value === undefined) return '';

  const sep = typeof newlineSeparator === 'string' ? newlineSeparator : ' ';
  let text = String(value).normalize('NFC');
  text = text.replace(TYPOGRAPHIC_RE, (ch) => TYPOGRAPHIC_MAP[ch]);
  text = text.replace(NEWLINE_TAB_RE, sep);

  if (uppercase) {
    text = text.toUpperCase();
  }

  text = filterSefazChars(text);
  text = text.replace(MULTI_SPACE_RE, ' ');

  if (sep.includes(';')) {
    text = text.replace(MULTI_SEMI_RE, '; ').replace(/^[ ;]+|[ ;]+$/g, '');
  } else {
    text = text.trim();
  }

  if (typeof maxLength === 'number' && Number.isFinite(maxLength) && maxLength >= 0 && text.length > maxLength) {
    text = text.slice(0, maxLength);
    text = sep.includes(';') ? text.replace(/[ ;]+$/g, '') : text.replace(/ +$/g, '');
  }

  return text;
}

/**
 * Sanitiza e valida textos de eventos fiscais SEFAZ (CC-e, Cancelamento, Inutilização).
 * Não trunca acima de `maxLength`, rejeitando valores fora dos limites após sanitização.
 *
 * @param {*} value
 * @param {Object} [options]
 * @param {number} [options.minLength=15]
 * @param {number|null} [options.maxLength=null]
 * @param {string} [options.label='Texto']
 * @param {string} [options.newlineSeparator=' ']
 * @returns {{ valid: boolean, sanitized: string, length: number, error: string|null }}
 */
export function validateSefazEventText(
  value,
  { minLength = 15, maxLength = null, label = 'Texto', newlineSeparator = ' ' } = {},
) {
  const fieldLabel = label || 'Texto';
  const sanitized = sanitizeSefazText(value, { newlineSeparator });
  const length = sanitized.length;

  if (typeof minLength === 'number' && Number.isFinite(minLength) && length < minLength) {
    return {
      valid: false,
      sanitized,
      length,
      error: `${fieldLabel} deve ter no mínimo ${minLength} caracteres válidos (atual: ${length}).`,
    };
  }

  if (typeof maxLength === 'number' && Number.isFinite(maxLength) && length > maxLength) {
    return {
      valid: false,
      sanitized,
      length,
      error: `${fieldLabel} deve ter no máximo ${maxLength} caracteres (atual: ${length}).`,
    };
  }

  return {
    valid: true,
    sanitized,
    length,
    error: null,
  };
}
