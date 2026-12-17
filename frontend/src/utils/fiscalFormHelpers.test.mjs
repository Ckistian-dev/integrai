import test from 'node:test';
import assert from 'node:assert/strict';
import {
  sanitizePreservingNewlines,
  sanitizeGenericFormPayload,
  parseFastApiErrors,
  sanitizeImportacaoPayload,
  formatCnpjForDisplay,
} from './fiscalFormHelpers.js';

test('sanitizePreservingNewlines limpa cada linha preservando quebras de linha internas', () => {
  assert.equal(sanitizePreservingNewlines(null), '');
  assert.equal(
    sanitizePreservingNewlines('  Linha 1\u00a0🚀\n\n  Linha\t2 – ok  \r\n  '),
    'Linha 1\nLinha 2 - ok',
  );
});

test('sanitizeGenericFormPayload sanitiza campos fiscais sem truncar campos ilimitados no BD', () => {
  const longName = `  ${'A'.repeat(95)}  `;
  const longDesc = `Produto\u00a0“Especial”\nLinha 2 🚀 ${'B'.repeat(140)}`;
  const fields = [
    { name: 'nome_razao', type: 'text', xml_max_length: 60, fiscal_sanitize: true },
    { name: 'descricao', type: 'text', xml_max_length: 120, fiscal_sanitize: true },
    { name: 'observacoes_nf', type: 'textarea', xml_max_length: 5000, fiscal_sanitize: true },
    { name: 'observacao', type: 'textarea', fiscal_sanitize: true },
    { name: 'observacoes', type: 'textarea', fiscal_sanitize: true },
    { name: 'email', type: 'email', max_length: 60, fiscal_sanitize: true },
    { name: 'cep', type: 'text', max_length: 9, fiscal_sanitize: true },
    { name: 'senha', type: 'text', ui_type: 'password' },
    { name: 'url_logo', type: 'text' },
  ];

  const payload = sanitizeGenericFormPayload(
    {
      nome_razao: longName,
      descricao: longDesc,
      observacoes_nf: 'Obs 1\nObs 2\tOk',
      observacao: 'Nota interna 1\nNota interna 2 🚀',
      observacoes: 'Obs plural 1\nObs plural 2 🚀',
      email: `  ${'x'.repeat(55)}@test.com  `,
      cep: ' 80010-000 ',
      senha: '  Keep\tRaw! 🚀 ',
      url_logo: 'https://example.com/logo?a=1&b=2',
      campo_extra_nao_listado: '  keep  ',
      vazio_nulo: null,
    },
    fields,
    'pedidos',
  );

  assert.equal(payload.nome_razao, 'A'.repeat(95));
  assert.equal(payload.descricao.length > 120, true);
  assert.equal(payload.descricao.startsWith('Produto "Especial" Linha 2 '), true);
  assert.equal(payload.observacoes_nf, 'Obs 1; Obs 2; Ok');
  assert.equal(payload.observacao, 'Nota interna 1\nNota interna 2');
  assert.equal(payload.observacoes, 'Obs plural 1\nObs plural 2');
  assert.equal(payload.email.length, 60);
  assert.equal(payload.cep, '80010-000');
  assert.equal(payload.senha, '  Keep\tRaw! 🚀 ');
  assert.equal(payload.url_logo, 'https://example.com/logo?a=1&b=2');
  assert.equal(payload.campo_extra_nao_listado, '  keep  ');
  assert.equal(payload.vazio_nulo, null);
});

test('sanitizeGenericFormPayload deixa strings intactas em modelos não-fiscais sem fiscal_sanitize', () => {
  const fields = [
    { name: 'nome', type: 'text' },
    { name: 'bio', type: 'textarea' },
  ];
  const payload = sanitizeGenericFormPayload(
    { nome: '  João 🚀  ', bio: 'Linha 1\nLinha 2 — ok' },
    fields,
    'usuarios',
  );
  assert.equal(payload.nome, '  João 🚀  ');
  assert.equal(payload.bio, 'Linha 1\nLinha 2 — ok');
});

test('parseFastApiErrors converte lista 422 do FastAPI em fieldErrors e resumo legível', () => {
  const fields = [
    { name: 'cnpj', label: 'CNPJ' },
    { name: 'cep', label: 'CEP' },
  ];
  const detail = [
    { loc: ['body', 'cnpj'], msg: 'Value error, CNPJ informado é inválido.' },
    { loc: ['body', 'cep'], msg: 'String should have at most 9 characters' },
  ];

  const parsed = parseFastApiErrors(detail, fields);
  assert.deepEqual(parsed.fieldErrors, {
    cnpj: 'CNPJ informado é inválido.',
    cep: 'String should have at most 9 characters',
  });
  assert.equal(
    parsed.summary,
    'CNPJ: CNPJ informado é inválido.; CEP: String should have at most 9 characters',
  );

  const nestedAndRootParsed = parseFastApiErrors(
    [
      { loc: ['body', 'itens', 0, 'descricao'], msg: 'String should have at least 1 character' },
      { loc: ['body'], msg: 'Value error, Total dos itens diverge do valor da nota.' },
    ],
    [{ name: 'itens', label: 'Itens' }],
  );
  assert.deepEqual(nestedAndRootParsed.fieldErrors, {
    itens: 'String should have at least 1 character',
  });
  assert.equal(
    nestedAndRootParsed.summary,
    'Itens: String should have at least 1 character; Total dos itens diverge do valor da nota.',
  );

  const strParsed = parseFastApiErrors('Erro de negócio SEFAZ');
  assert.deepEqual(strParsed.fieldErrors, {});
  assert.equal(strParsed.summary, 'Erro de negócio SEFAZ');
});

test('sanitizeImportacaoPayload sanitiza e aplica limites aduaneiros sem truncar descrição de item', () => {
  const longDesc = `Item importado\u00a0“Top” 🚀 ${'Z'.repeat(150)}`;
  const sanitized = sanitizeImportacaoPayload({
    numero_processo: '  IMP-2026-0001  ',
    modalidade: 'DI',
    moeda: 'usd',
    taxa_cambio: '5.1234',
    numero_di: '  24/1234567-899999  ',
    local_desembaraco: `  PORTO\tDE SANTOS ${'X'.repeat(60)}`,
    codigo_exportador: `  EXP-${'Y'.repeat(70)}`,
    cnpj_terceiro: ' 12.345.678/0001-95 ',
    observacoes: 'Linha 1\nLinha 2 🚀',
    adicoes: [{ n_adicao: 1, ncm: ' 8471.30.12 ', beneficio_fiscal: '  ' }],
    itens: [
      {
        n_adicao: 1,
        n_seq_adic: 1,
        codigo_fabricante: `  FAB-${'F'.repeat(70)}`,
        descricao: longDesc,
        ncm: ' 8471.30.12 ',
        unidade: ' un ',
      },
    ],
  });

  assert.equal(sanitized.numero_processo, 'IMP-2026-0001');
  assert.equal(sanitized.moeda, 'USD');
  assert.equal(sanitized.numero_di.length, 15);
  assert.equal(sanitized.local_desembaraco.length, 60);
  assert.equal(sanitized.codigo_exportador.length, 60);
  assert.equal(sanitized.cnpj_terceiro, '12.345.678/0001-95');
  assert.equal(sanitized.observacoes, 'Linha 1\nLinha 2');
  assert.equal(sanitized.adicoes[0].ncm, '8471.30.12');
  assert.equal(sanitized.adicoes[0].beneficio_fiscal, null);
  assert.equal(sanitized.itens[0].codigo_fabricante.length, 60);
  assert.equal(sanitized.itens[0].descricao.length > 120, true);
  assert.equal(sanitized.itens[0].descricao.startsWith('Item importado "Top" '), true);
  assert.equal(sanitized.itens[0].ncm, '8471.30.12');
  assert.equal(sanitized.itens[0].unidade, 'un');
});

test('formatCnpjForDisplay formata CNPJ numérico e alfanumérico de 14 caracteres', () => {
  assert.equal(formatCnpjForDisplay('12345678000195'), '12.345.678/0001-95');
  assert.equal(formatCnpjForDisplay('12abc34501de95'), '12.ABC.345/01DE-95');
  assert.equal(formatCnpjForDisplay('1234'), '1234');
  assert.equal(formatCnpjForDisplay(''), '');
});
