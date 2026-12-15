// frontend/src/utils/cepLookup.js

/**
 * Valida se o CEP possui 8 dígitos numéricos e não é uma sequência repetida (ex: 00000000).
 * @param {string|null|undefined} cep
 * @returns {boolean}
 */
export const isValidCepFormat = (cep) => {
  const clean = String(cep || '').replace(/\D/g, '');
  if (clean.length !== 8) return false;
  if (/^(\d)\1+$/.test(clean)) return false;
  return true;
};

const normalizeText = (str) =>
  String(str || '')
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/-/g, ' ')
    .toUpperCase();

const CEP_PROVIDERS = [
  {
    url: (cep) => `https://brasilapi.com.br/api/cep/v2/${cep}`,
    parse: (data) => {
      if (!data || (!data.city && !data.state)) return null;
      return {
        logradouro: data.street || '',
        bairro: data.neighborhood || '',
        cidade: data.city || '',
        estado: data.state || '',
        cidade_ibge: data.ibge?.city ? String(data.ibge.city) : '',
      };
    },
  },
  {
    url: (cep) => `https://viacep.com.br/ws/${cep}/json/`,
    parse: (data) => {
      if (!data || data.erro || (!data.localidade && !data.uf)) return null;
      return {
        logradouro: data.logradouro || '',
        bairro: data.bairro || '',
        cidade: data.localidade || '',
        estado: data.uf || '',
        cidade_ibge: data.ibge ? String(data.ibge) : '',
      };
    },
  },
  {
    url: (cep) => `https://brasilapi.com.br/api/cep/v1/${cep}`,
    parse: (data) => {
      if (!data || (!data.city && !data.state)) return null;
      return {
        logradouro: data.street || '',
        bairro: data.neighborhood || '',
        cidade: data.city || '',
        estado: data.state || '',
        cidade_ibge: '',
      };
    },
  },
];

/**
 * Resolve o código IBGE do município quando o provedor de CEP não o retorna diretamente.
 */
const resolveIbgeCode = async (estado, cidade, fetchImpl) => {
  if (!estado || !cidade) return '';
  try {
    const res = await fetchImpl(`https://brasilapi.com.br/api/ibge/municipios/v1/${estado}`);
    if (!res.ok) return '';
    const cities = await res.json();
    const targetCity = normalizeText(cidade);
    const found = Array.isArray(cities)
      ? cities.find((c) => normalizeText(c.nome) === targetCity)
      : null;
    return found?.codigo_ibge ? String(found.codigo_ibge) : '';
  } catch {
    return '';
  }
};

/**
 * Consulta o endereço de um CEP usando BrasilAPI v2 com fallback para ViaCEP e BrasilAPI v1.
 * @param {string} cepValue
 * @param {typeof fetch} [fetchImpl]
 * @returns {Promise<{logradouro: string, bairro: string, cidade: string, estado: string, cidade_ibge: string}|null>}
 */
export const lookupCepAddress = async (cepValue, fetchImpl = fetch) => {
  const cep = String(cepValue || '').replace(/\D/g, '');
  if (!isValidCepFormat(cep)) return null;

  let resolved = null;
  for (const provider of CEP_PROVIDERS) {
    try {
      const res = await fetchImpl(provider.url(cep));
      if (!res.ok) continue;
      const data = await res.json();
      const parsed = provider.parse(data);
      if (parsed) {
        resolved = parsed;
        break;
      }
    } catch {
      // Tenta o próximo provedor silenciosamente
    }
  }

  if (!resolved) return null;

  if (!resolved.cidade_ibge) {
    resolved.cidade_ibge = await resolveIbgeCode(resolved.estado, resolved.cidade, fetchImpl);
  }

  return resolved;
};

const cleanCepDigits = (val) => {
  const digits = String(val || '').replace(/\D/g, '');
  return isValidCepFormat(digits) ? digits : null;
};

/**
 * Inicializa o rastreamento dos CEPs carregados (cadastro e entrega) para evitar consultas no mount.
 * @param {Record<string, any>|null|undefined} record
 * @returns {{cep: string|null, endereco_cep: string|null}}
 */
export const initQueriedCepsFromRecord = (record) => ({
  cep: cleanCepDigits(record?.cep),
  endereco_cep: cleanCepDigits(record?.endereco_cep),
});

/**
 * Verifica se a mudança de CEP deve disparar consulta externa (ignora emissões idênticas no mount).
 * @param {string} fieldName
 * @param {any} newValue
 * @param {Record<string, any>|null|undefined} prevFormData
 * @param {{cep?: string|null, endereco_cep?: string|null}|null|undefined} queriedCeps
 * @returns {boolean}
 */
export const shouldTriggerCepLookup = (fieldName, newValue, prevFormData, queriedCeps) => {
  if (fieldName !== 'cep' && fieldName !== 'endereco_cep') return false;
  const cleanCep = String(newValue || '').replace(/\D/g, '');
  if (!isValidCepFormat(cleanCep)) return false;
  if (cleanCep === (queriedCeps?.[fieldName] ?? null)) return false;
  const prevDigits = String(prevFormData?.[fieldName] || '').replace(/\D/g, '');
  if (cleanCep === prevDigits) return false;
  return true;
};

/**
 * Aplica o endereço retornado pela consulta de CEP ao estado do formulário.
 * Preserva logradouro e bairro existentes quando o CEP é único (retorno vazio) na mesma cidade/UF.
 * @param {Record<string, any>} prev
 * @param {{logradouro?: string, bairro?: string, cidade?: string, estado?: string, cidade_ibge?: string}} address
 * @param {boolean} [isDeliveryAddress=false]
 */
export const applyCepAddressToFormData = (prev, address, isDeliveryAddress = false) => {
  if (!address) return prev;
  const prefix = isDeliveryAddress ? 'endereco_' : '';
  const prevCidade = normalizeText(prev?.[`${prefix}cidade`]).trim();
  const prevEstado = normalizeText(prev?.[`${prefix}estado`]).trim();
  const nextCidade = normalizeText(address.cidade).trim();
  const nextEstado = normalizeText(address.estado).trim();
  const sameCityAndState =
    Boolean(prevCidade && prevEstado && nextCidade && nextEstado) &&
    prevCidade === nextCidade &&
    prevEstado === nextEstado;

  const nextLogradouro = address.logradouro
    ? address.logradouro
    : (sameCityAndState ? (prev?.[`${prefix}logradouro`] ?? '') : '');
  const nextBairro = address.bairro
    ? address.bairro
    : (sameCityAndState ? (prev?.[`${prefix}bairro`] ?? '') : '');

  return {
    ...prev,
    [`${prefix}logradouro`]: nextLogradouro,
    [`${prefix}bairro`]: nextBairro,
    [`${prefix}cidade`]: address.cidade ?? '',
    [`${prefix}estado`]: address.estado ?? '',
    ...(!isDeliveryAddress && address.cidade_ibge ? { cidade_ibge: address.cidade_ibge } : {}),
  };
};
