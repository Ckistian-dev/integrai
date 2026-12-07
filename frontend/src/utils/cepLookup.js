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

/**
 * Aplica o endereço retornado pela consulta de CEP ao estado do formulário.
 * Sobrescreve os campos de endereço com os novos valores do CEP consultado.
 * @param {Record<string, any>} prev
 * @param {{logradouro?: string, bairro?: string, cidade?: string, estado?: string, cidade_ibge?: string}} address
 * @param {boolean} [isDeliveryAddress=false]
 */
export const applyCepAddressToFormData = (prev, address, isDeliveryAddress = false) => {
  if (!address) return prev;
  const prefix = isDeliveryAddress ? 'endereco_' : '';
  return {
    ...prev,
    [`${prefix}logradouro`]: address.logradouro ?? '',
    [`${prefix}bairro`]: address.bairro ?? '',
    [`${prefix}cidade`]: address.cidade ?? '',
    [`${prefix}estado`]: address.estado ?? '',
    ...(address.cidade_ibge ? { [`${prefix}cidade_ibge`]: address.cidade_ibge } : {}),
  };
};
