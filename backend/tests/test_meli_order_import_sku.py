import asyncio
import unittest
from unittest.mock import AsyncMock, MagicMock

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.db import models
from app.core.service.meli_service import MeliService


def _make_sqlite_session():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    models.MeliConfiguracao.__table__.create(bind=engine)
    models.MeliCredentials.__table__.create(bind=engine)
    models.Produto.__table__.create(bind=engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    session.add(models.MeliConfiguracao(id_empresa=1))
    session.commit()
    return session


class TestMeliOrderImportSkuMatching(unittest.TestCase):
    def setUp(self):
        self.db = _make_sqlite_session()
        self.service = MeliService(self.db, id_empresa=1)

    def tearDown(self):
        self.db.close()

    def _add_produto(self, sku: str, variacoes=None, gtin=None, id_sequencial=10) -> models.Produto:
        prod = models.Produto(
            id_empresa=1,
            id_sequencial=id_sequencial,
            sku=sku,
            gtin=gtin,
            variacoes=variacoes or [],
            descricao="Produto Teste ERP",
            unidade=models.ProdutoUnidadeEnum.un,
            tipo_produto=models.ProdutoTipoEnum.mercadoria_revenda,
            preco=100.0,
            custo=50.0,
            situacao=True,
            origem=models.ProdutoOrigemEnum.nacional,
        )
        self.db.add(prod)
        self.db.commit()
        self.db.refresh(prod)
        return prod

    def test_finds_existing_product_with_case_and_whitespace_mismatch(self):
        existing = self._add_produto(sku="SKU-TEST-01")
        item = {"item": {"id": "MLB111", "title": "Item Teste", "seller_sku": "  sku-test-01  "}}

        sku = asyncio.run(self.service._extract_sku_from_ml_item(item))
        found = self.service._find_product_for_ml_item(sku, item)

        self.assertEqual(sku, "sku-test-01")
        self.assertIsNotNone(found)
        self.assertEqual(found.id, existing.id)

    def test_finds_existing_product_in_variacoes(self):
        existing = self._add_produto(sku="ERP-PRINCIPAL", variacoes=["EXT-SKU-99"])
        item = {"item": {"id": "MLB222", "title": "Item Variacao", "seller_sku": "ext-sku-99"}}

        sku = asyncio.run(self.service._extract_sku_from_ml_item(item))
        found = self.service._find_product_for_ml_item(sku, item)

        self.assertIsNotNone(found)
        self.assertEqual(found.id, existing.id)

    def test_finds_existing_product_by_gtin_when_sku_differs(self):
        existing = self._add_produto(sku="ERP-GTIN-01", gtin="7891234567890")
        item = {
            "item": {
                "id": "MLB223",
                "title": "Item GTIN",
                "seller_sku": "OUTRO-SKU",
                "variation_attributes": [{"id": "GTIN", "value_name": "7891234567890"}],
            }
        }

        sku = asyncio.run(self.service._extract_sku_from_ml_item(item))
        found = self.service._find_product_for_ml_item(sku, item)

        self.assertIsNotNone(found)
        self.assertEqual(found.id, existing.id)

    def test_extracts_sku_from_seller_custom_field_when_seller_sku_missing(self):
        existing = self._add_produto(sku="CUSTOM-123")
        item = {
            "item": {
                "id": "MLB333",
                "title": "Item Custom Field",
                "seller_sku": None,
                "seller_custom_field": "CUSTOM-123",
            }
        }

        sku = asyncio.run(self.service._extract_sku_from_ml_item(item))
        found = self.service._find_product_for_ml_item(sku, item)

        self.assertEqual(sku, "CUSTOM-123")
        self.assertIsNotNone(found)
        self.assertEqual(found.id, existing.id)

    def test_extracts_sku_from_variation_api_when_order_item_omits_sku(self):
        existing = self._add_produto(sku="VAR-SKU-77")
        item = {
            "item": {
                "id": "MLB999",
                "variation_id": 12345,
                "title": "Item Sem SKU no Pedido",
                "seller_sku": None,
            }
        }
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "id": 12345,
            "attributes": [{"id": "SELLER_SKU", "value_name": "VAR-SKU-77"}],
        }
        mock_client = AsyncMock()
        mock_client.get.return_value = mock_resp

        sku = asyncio.run(self.service._extract_sku_from_ml_item(item, client_http=mock_client))
        found = self.service._find_product_for_ml_item(sku, item)

        self.assertEqual(sku, "VAR-SKU-77")
        self.assertIsNotNone(found)
        self.assertEqual(found.id, existing.id)

    def test_fallback_to_ml_item_id_when_no_sku_anywhere(self):
        item = {"item": {"id": "MLB444", "title": "Item Sem SKU"}}
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"id": "MLB444", "attributes": []}
        mock_client = AsyncMock()
        mock_client.get.return_value = mock_resp

        sku = asyncio.run(self.service._extract_sku_from_ml_item(item, client_http=mock_client))
        found = self.service._find_product_for_ml_item(sku, item)

        self.assertEqual(sku, "ML-MLB444")
        self.assertIsNone(found)
