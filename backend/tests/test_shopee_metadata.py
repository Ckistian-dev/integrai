import unittest
from app.core.db import models
from app.core.service.shopee_service import (
    SHOPEE_READONLY_STATUSES,
    SHOPEE_SENDABLE_STATUSES,
)

class TestShopeeMetadata(unittest.TestCase):
    def test_shopee_order_status_metadata(self):
        col = models.Pedido.__table__.columns.get('shopee_order_status')
        self.assertIsNotNone(col, "Coluna shopee_order_status deve existir no modelo Pedido")
        info = col.info or {}
        self.assertEqual(info.get('component'), 'select', "component deve ser 'select'")
        options = info.get('options')
        self.assertIsInstance(options, list, "options deve ser uma lista")
        
        values = [opt['value'] for opt in options if isinstance(opt, dict)]
        expected_values = [
            'READY_TO_SHIP', 'PROCESSED', 'SHIPPED', 
            'TO_CONFIRM_RECEIVE', 'COMPLETED', 'CANCELLED', 
            'IN_CANCEL', 'UNPAID', 'TO_RETURN'
        ]
        for val in expected_values:
            self.assertIn(val, values, f"Valor {val} deve estar presente nas opções de status da Shopee")
        self.assertEqual(len(values), 9, "Pedido.shopee_order_status deve manter exatamente 9 opções de leitura")
        self.assertEqual(set(values), set(expected_values))

    def test_shopee_status_sets_partition_model_options(self):
        col = models.Pedido.__table__.columns.get('shopee_order_status')
        options = (col.info or {}).get('options', [])
        model_values = {opt['value'] for opt in options if isinstance(opt, dict)}

        self.assertEqual(len(SHOPEE_SENDABLE_STATUSES), 5)
        self.assertEqual(len(SHOPEE_READONLY_STATUSES), 4)
        self.assertTrue(
            SHOPEE_SENDABLE_STATUSES.isdisjoint(SHOPEE_READONLY_STATUSES),
            "SHOPEE_SENDABLE_STATUSES e SHOPEE_READONLY_STATUSES devem ser disjuntos",
        )
        self.assertEqual(
            SHOPEE_SENDABLE_STATUSES | SHOPEE_READONLY_STATUSES,
            model_values,
            "União de sendable (5) e readonly (4) deve cobrir exatamente os 9 status do modelo",
        )

if __name__ == '__main__':
    unittest.main()
