import test from 'node:test';
import assert from 'node:assert/strict';
import {
  SEFAZ_FIELD_LIMITS,
  sanitizeSefazText,
  validateSefazEventText,
} from './fiscalSanitizer.js';

test('SEFAZ_FIELD_LIMITS expõe limites oficiais do leiaute SEFAZ', () => {
  assert.equal(SEFAZ_FIELD_LIMITS.xNome, 60);
  assert.equal(SEFAZ_FIELD_LIMITS.xFant, 60);
  assert.equal(SEFAZ_FIELD_LIMITS.xLgr, 60);
  assert.equal(SEFAZ_FIELD_LIMITS.xProd, 120);
  assert.equal(SEFAZ_FIELD_LIMITS.uCom, 6);
  assert.equal(SEFAZ_FIELD_LIMITS.uTrib, 6);
  assert.equal(SEFAZ_FIELD_LIMITS.infAdProd, 500);
  assert.equal(SEFAZ_FIELD_LIMITS.infAdFisco, 2000);
  assert.equal(SEFAZ_FIELD_LIMITS.infCpl, 5000);
  assert.equal(SEFAZ_FIELD_LIMITS.xCorrecao, 1000);
  assert.equal(SEFAZ_FIELD_LIMITS.xJust, 255);
  assert.equal(SEFAZ_FIELD_LIMITS.xJustContingencia, 256);
  assert.equal(SEFAZ_FIELD_LIMITS.nDI, 15);
  assert.equal(SEFAZ_FIELD_LIMITS.xLocDesemb, 60);
  assert.equal(SEFAZ_FIELD_LIMITS.cExportador, 60);
  assert.equal(SEFAZ_FIELD_LIMITS.cFabricante, 60);
  assert.equal(SEFAZ_FIELD_LIMITS.RNTC, 20);
  assert.equal(SEFAZ_FIELD_LIMITS.email, 60);
  assert.equal(SEFAZ_FIELD_LIMITS.idEstrangeiro, 20);
  assert.equal(Object.isFrozen(SEFAZ_FIELD_LIMITS), true);
});

test('sanitizeSefazText trata nulos, espaços nas pontas, colapso de espaços e quebras de linha Word/PDF', () => {
  assert.equal(sanitizeSefazText(null), '');
  assert.equal(sanitizeSefazText(undefined), '');
  assert.equal(sanitizeSefazText(12345), '12345');
  assert.equal(
    sanitizeSefazText('  Avenida Luz\r\nSala 2\tCentro   '),
    'Avenida Luz Sala 2 Centro',
  );
  assert.equal(
    sanitizeSefazText('Linha 1\vLinha 2\fLinha 3'),
    'Linha 1 Linha 2 Linha 3',
  );
  assert.equal(
    sanitizeSefazText('A    B     C'),
    'A B C',
  );
});

test('sanitizeSefazText aplica NFC, mapeia pontuação tipográfica, NBSP e remove emojis e controles C0/C1/soft-hyphen', () => {
  assert.equal(sanitizeSefazText('Jose\u0301\u00a0Silva\u00ad'), 'José Silva');
  assert.equal(sanitizeSefazText('Aten\u00e7a\u0303o nº 10ª'), 'Atenção nº 10ª');
  assert.equal(
    sanitizeSefazText('“Teste” – Ok 🚀\x00\x1f\x7f\x80\x9f'),
    '"Teste" - Ok',
  );
  assert.equal(
    sanitizeSefazText('• Item — sub\u2212total ‘A’…'),
    '- Item - sub-total \'A\'...',
  );
  assert.equal(sanitizeSefazText('Abc\uD800Def'), 'AbcDef');
});

test('sanitizeSefazText suporta newlineSeparator "; " e trunca sem deixar espaço ou ponto-e-vírgula sobrando', () => {
  assert.equal(
    sanitizeSefazText('Linha 1\n\nLinha 2\r\nLinha 3', { newlineSeparator: '; ' }),
    'Linha 1; Linha 2; Linha 3',
  );
  assert.equal(
    sanitizeSefazText('  ; Linha 1 ; ; Linha 2 ; ', { newlineSeparator: '; ' }),
    'Linha 1; Linha 2',
  );

  const truncatedSpace = sanitizeSefazText(`${'A'.repeat(58)} BCDEF`, { maxLength: 60 });
  assert.equal(truncatedSpace.length, 60);
  assert.equal(truncatedSpace.endsWith(' '), false);

  const truncatedSpaceBoundary = sanitizeSefazText(`${'A'.repeat(59)} BCDEF`, { maxLength: 60 });
  assert.equal(truncatedSpaceBoundary, 'A'.repeat(59));

  const truncatedSemi = sanitizeSefazText('Item A\nItem B', {
    maxLength: 8,
    newlineSeparator: '; ',
  });
  assert.equal(truncatedSemi, 'Item A');

  assert.equal(sanitizeSefazText('Qualquer texto', { maxLength: 0 }), '');
});

test('sanitizeSefazText suporta uppercase mantendo apenas caracteres válidos SEFAZ', () => {
  assert.equal(
    sanitizeSefazText('rua são josé — nº 10', { uppercase: true }),
    'RUA SÃO JOSÉ - Nº 10',
  );
  // 'ÿ' (0xFF) ao virar 'Ÿ' (0x0178) sai da faixa Latin-1 da SEFAZ e deve ser removido
  assert.equal(sanitizeSefazText('abcÿdef', { uppercase: true }), 'ABCDEF');
});

test('validateSefazEventText rejeita 15 espaços e texto curto após sanitização', () => {
  const onlySpaces = validateSefazEventText(' '.repeat(15), {
    maxLength: SEFAZ_FIELD_LIMITS.xJust,
    label: 'Justificativa',
  });
  assert.equal(onlySpaces.valid, false);
  assert.equal(onlySpaces.sanitized, '');
  assert.equal(onlySpaces.length, 0);
  assert.match(onlySpaces.error, /Justificativa.*15/);

  const emojiAndControls = validateSefazEventText('Ok 🚀\x7f\x9f\n\t   ', {
    maxLength: SEFAZ_FIELD_LIMITS.xCorrecao,
    label: 'Texto da Carta de Correção',
    newlineSeparator: '; ',
  });
  assert.equal(emojiAndControls.valid, false);
  assert.equal(emojiAndControls.sanitized, 'Ok');
  assert.equal(emojiAndControls.length, 2);
});

test('validateSefazEventText valida limites de CC-e (15..1000) sem truncar silenciosamente acima do máximo', () => {
  const validCce = validateSefazEventText('Corrige\npeso bruto para 12kg', {
    minLength: 15,
    maxLength: SEFAZ_FIELD_LIMITS.xCorrecao,
    label: 'Texto da Carta de Correção',
    newlineSeparator: '; ',
  });
  assert.equal(validCce.valid, true);
  assert.equal(validCce.sanitized, 'Corrige; peso bruto para 12kg');
  assert.equal(validCce.length, 29);
  assert.equal(validCce.error, null);

  const exactMax = validateSefazEventText('A'.repeat(1000), {
    maxLength: SEFAZ_FIELD_LIMITS.xCorrecao,
    label: 'Texto da Carta de Correção',
    newlineSeparator: '; ',
  });
  assert.equal(exactMax.valid, true);
  assert.equal(exactMax.length, 1000);

  const overMax = validateSefazEventText('A'.repeat(1001), {
    maxLength: SEFAZ_FIELD_LIMITS.xCorrecao,
    label: 'Texto da Carta de Correção',
    newlineSeparator: '; ',
  });
  assert.equal(overMax.valid, false);
  assert.equal(overMax.length, 1001);
  assert.match(overMax.error, /1000/);
});

test('validateSefazEventText valida limites de Cancelamento e Inutilização (15..255)', () => {
  const tooShort = validateSefazEventText('curta', {
    maxLength: SEFAZ_FIELD_LIMITS.xJust,
    label: 'Justificativa',
  });
  assert.equal(tooShort.valid, false);
  assert.match(tooShort.error, /15/);

  const exactMin = validateSefazEventText('Erro de emissão', {
    maxLength: SEFAZ_FIELD_LIMITS.xJust,
    label: 'Justificativa',
  });
  assert.equal(exactMin.valid, true);
  assert.equal(exactMin.length, 15);
  assert.equal(exactMin.error, null);

  const exactMax = validateSefazEventText('B'.repeat(255), {
    maxLength: SEFAZ_FIELD_LIMITS.xJust,
    label: 'Justificativa',
  });
  assert.equal(exactMax.valid, true);
  assert.equal(exactMax.length, 255);

  const overMax = validateSefazEventText('B'.repeat(256), {
    maxLength: SEFAZ_FIELD_LIMITS.xJust,
    label: 'Justificativa',
  });
  assert.equal(overMax.valid, false);
  assert.equal(overMax.length, 256);
  assert.match(overMax.error, /255/);
});
