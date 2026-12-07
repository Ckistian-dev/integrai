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

test('normalizeLoadedSortForModel ALWAYS resets tiktok_pedidos initial loaded sort to create_time desc', () => {
  assert.deepEqual(
    normalizeLoadedSortForModel('tiktok_pedidos', [{ field: 'id', direction: 'desc' }], false),
    [{ field: 'create_time', direction: 'desc' }],
  );
  assert.deepEqual(
    normalizeLoadedSortForModel('tiktok_pedidos', [{ field: 'id_sequencial', direction: 'desc' }], true),
    [{ field: 'create_time', direction: 'desc' }],
  );
  assert.deepEqual(
    normalizeLoadedSortForModel('tiktok_pedidos', [{ field: 'payment_amount', direction: 'asc' }], false),
    [{ field: 'create_time', direction: 'desc' }],
  );
  assert.deepEqual(
    normalizeLoadedSortForModel('tiktok_pedidos', [{ field: 'order_status', direction: 'desc' }], false),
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

test('normalizeLoadedSortForModel preserves pedidos behavior when hasIdSeq is true', () => {
  assert.deepEqual(
    normalizeLoadedSortForModel('pedidos', [{ field: 'id', direction: 'desc' }], true),
    [{ field: 'id_sequencial', direction: 'desc' }],
  );
});
