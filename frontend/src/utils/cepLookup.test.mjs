import test from 'node:test';
import assert from 'node:assert/strict';
import {
  isValidCepFormat,
  lookupCepAddress,
  applyCepAddressToFormData,
} from './cepLookup.js';

test('isValidCepFormat validates 8-digit CEPs and rejects invalid or repeated digits', () => {
  assert.equal(isValidCepFormat('01001-000'), true);
  assert.equal(isValidCepFormat('01001000'), true);
  assert.equal(isValidCepFormat('00000000'), false);
  assert.equal(isValidCepFormat('11111111'), false);
  assert.equal(isValidCepFormat('1234567'), false);
  assert.equal(isValidCepFormat(''), false);
  assert.equal(isValidCepFormat(null), false);
});

test('lookupCepAddress returns normalized address from BrasilAPI v2 including IBGE', async () => {
  const calls = [];
  const mockFetch = async (url) => {
    calls.push(url);
    return {
      ok: true,
      json: async () => ({
        cep: '01001000',
        state: 'SP',
        city: 'São Paulo',
        neighborhood: 'Sé',
        street: 'Praça da Sé',
        ibge: { city: '3550308', state: '35' },
      }),
    };
  };

  const result = await lookupCepAddress('01001-000', mockFetch);
  assert.deepEqual(result, {
    logradouro: 'Praça da Sé',
    bairro: 'Sé',
    cidade: 'São Paulo',
    estado: 'SP',
    cidade_ibge: '3550308',
  });
  assert.equal(calls.length, 1);
  assert.match(calls[0], /brasilapi\.com\.br\/api\/cep\/v2\/01001000/);
});

test('lookupCepAddress falls back to ViaCEP when BrasilAPI v2 fails', async () => {
  const calls = [];
  const mockFetch = async (url) => {
    calls.push(url);
    if (url.includes('brasilapi.com.br/api/cep/v2')) {
      return { ok: false, status: 404 };
    }
    if (url.includes('viacep.com.br')) {
      return {
        ok: true,
        json: async () => ({
          cep: '85900-010',
          logradouro: 'Rua Barão do Rio Branco',
          bairro: 'Centro',
          localidade: 'Toledo',
          uf: 'PR',
          ibge: '4127700',
        }),
      };
    }
    throw new Error(`Unexpected URL: ${url}`);
  };

  const result = await lookupCepAddress('85900010', mockFetch);
  assert.deepEqual(result, {
    logradouro: 'Rua Barão do Rio Branco',
    bairro: 'Centro',
    cidade: 'Toledo',
    estado: 'PR',
    cidade_ibge: '4127700',
  });
  assert.equal(calls.length, 2);
});

test('lookupCepAddress falls back to BrasilAPI v1 when BrasilAPI v2 throws and ViaCEP returns erro:true', async () => {
  const mockFetch = async (url) => {
    if (url.includes('brasilapi.com.br/api/cep/v2')) {
      throw new Error('Network error');
    }
    if (url.includes('viacep.com.br')) {
      return {
        ok: true,
        json: async () => ({ erro: true }),
      };
    }
    if (url.includes('brasilapi.com.br/api/cep/v1')) {
      return {
        ok: true,
        json: async () => ({
          cep: '80010000',
          state: 'PR',
          city: 'Curitiba',
          neighborhood: 'Centro',
          street: 'Praça Tiradentes',
        }),
      };
    }
    if (url.includes('brasilapi.com.br/api/ibge/municipios/v1/PR')) {
      return {
        ok: true,
        json: async () => [{ nome: 'Curitiba', codigo_ibge: '4106902' }],
      };
    }
    throw new Error(`Unexpected URL: ${url}`);
  };

  const result = await lookupCepAddress('80010000', mockFetch);
  assert.deepEqual(result, {
    logradouro: 'Praça Tiradentes',
    bairro: 'Centro',
    cidade: 'Curitiba',
    estado: 'PR',
    cidade_ibge: '4106902',
  });
});

test('lookupCepAddress returns null when all providers fail', async () => {
  const mockFetch = async () => ({ ok: false, status: 500 });
  const result = await lookupCepAddress('01001000', mockFetch);
  assert.equal(result, null);
});

test('applyCepAddressToFormData overwrites existing address fields when CEP changes', () => {
  const prev = {
    cep: '01001000',
    logradouro: 'Rua Antiga',
    bairro: 'Bairro Antigo',
    cidade: 'Cidade Antiga',
    estado: 'RJ',
    cidade_ibge: '3304557',
    numero: '123',
  };
  const address = {
    logradouro: 'Praça da Sé',
    bairro: 'Sé',
    cidade: 'São Paulo',
    estado: 'SP',
    cidade_ibge: '3550308',
  };

  const next = applyCepAddressToFormData(prev, address, false);
  assert.equal(next.logradouro, 'Praça da Sé');
  assert.equal(next.bairro, 'Sé');
  assert.equal(next.cidade, 'São Paulo');
  assert.equal(next.estado, 'SP');
  assert.equal(next.cidade_ibge, '3550308');
  assert.equal(next.numero, '123');
});

test('applyCepAddressToFormData supports delivery address fields (endereco_*)', () => {
  const prev = {
    endereco_cep: '01001000',
    endereco_logradouro: 'Antiga',
  };
  const address = {
    logradouro: 'Praça da Sé',
    bairro: 'Sé',
    cidade: 'São Paulo',
    estado: 'SP',
    cidade_ibge: '3550308',
  };

  const next = applyCepAddressToFormData(prev, address, true);
  assert.equal(next.endereco_logradouro, 'Praça da Sé');
  assert.equal(next.endereco_bairro, 'Sé');
  assert.equal(next.endereco_cidade, 'São Paulo');
  assert.equal(next.endereco_estado, 'SP');
  assert.equal(next.endereco_cidade_ibge, '3550308');
});
