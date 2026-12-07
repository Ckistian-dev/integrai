import test from 'node:test';
import assert from 'node:assert/strict';
import {
  getDefaultSortForModel,
  normalizeLoadedSortForModel,
} from './tiktokListDefaults.js';

test('getDefaultSortForModel returns create_time desc for tiktok_pedidos', () => {
  assert.deepEqual(
    getDefaultSortForModel('tiktok_pedidos', false),
    [{ field: 'create_time', direction: 'desc' }],
  );
  assert.deepEqual(
    getDefaultSortForModel('tiktok_pedidos', true),
    [{ field: 'create_time', direction: 'desc' }],
  );
});

test('getDefaultSortForModel preserves id_sequencial/id desc for pedidos and other models', () => {
  assert.deepEqual(
    getDefaultSortForModel('pedidos', true),
    [{ field: 'id_sequencial', direction: 'desc' }],
  );
  assert.deepEqual(
    getDefaultSortForModel('pedidos', false),
    [{ field: 'id', direction: 'desc' }],
  );
  assert.deepEqual(
    getDefaultSortForModel('clientes', false),
    [{ field: 'id', direction: 'desc' }],
  );
});

test('normalizeLoadedSortForModel falls back to create_time desc when tiktok_pedidos saved sort uses id, id_sequencial, or is empty', () => {
  assert.deepEqual(
    normalizeLoadedSortForModel('tiktok_pedidos', [{ field: 'id', direction: 'desc' }], false),
    [{ field: 'create_time', direction: 'desc' }],
  );
  assert.deepEqual(
    normalizeLoadedSortForModel('tiktok_pedidos', [{ field: 'id_sequencial', direction: 'desc' }], false),
    [{ field: 'create_time', direction: 'desc' }],
  );
  assert.deepEqual(
    normalizeLoadedSortForModel('tiktok_pedidos', [], false),
    [{ field: 'create_time', direction: 'desc' }],
  );
  assert.deepEqual(
    normalizeLoadedSortForModel('tiktok_pedidos', null, false),
    [{ field: 'create_time', direction: 'desc' }],
  );
});

test('normalizeLoadedSortForModel preserves explicit non-default sort for tiktok_pedidos', () => {
  assert.deepEqual(
    normalizeLoadedSortForModel('tiktok_pedidos', [{ field: 'payment_amount', direction: 'asc' }], false),
    [{ field: 'payment_amount', direction: 'asc' }],
  );
});

test('normalizeLoadedSortForModel preserves pedidos behavior when hasIdSeq is true', () => {
  assert.deepEqual(
    normalizeLoadedSortForModel('pedidos', [{ field: 'id', direction: 'desc' }], true),
    [{ field: 'id_sequencial', direction: 'desc' }],
  );
});
