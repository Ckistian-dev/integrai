import os
import sys
import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch
from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

load_dotenv('backend/.env')
if os.path.abspath('backend') not in sys.path:
    sys.path.insert(0, os.path.abspath('backend'))

from app.core.db import models
from app.core.db.models import (
    CadastroTipoCadastroEnum,
    FiscalPagamentoEnum,
    PedidoSituacaoEnum,
)
from app.core.service.shopee_service import ShopeeService


class TestShopeeOrderPaymentAndCaixa(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = create_engine('sqlite:///:memory:')
        models.Base.metadata.create_all(bind=cls.engine)
        cls.Session = sessionmaker(bind=cls.engine)

    def setUp(self):
        self.db = self.Session()
        self.empresa = models.Empresa(
            id=1,
            razao="Talatto Teste LTDA",
            fantasia="Talatto",
            cnpj="11222333000144",
            cep="85900-000",
            estado="PR",
        )
        self.db.add(self.empresa)

        self.config = models.ShopeeConfiguracao(
            id=1,
            id_sequencial=1,
            id_empresa=1,
            partner_id="12345",
            partner_key="secret_key",
            shop_id="99999",
            environment="production",
            access_token="valid_token",
            token_expires_at=datetime.now(timezone.utc).replace(year=2030),
            situacao_pedido_inicial=PedidoSituacaoEnum.orcamento,
            caixa_padrao="Banco Itaú",
        )
        self.db.add(self.config)

        self.produto = models.Produto(
            id=1,
            id_sequencial=200,
            id_empresa=1,
            sku="SKU-SHOPEE-01",
            descricao="Produto Teste Shopee",
            preco=150.0,
            situacao=True,
        )
        self.db.add(self.produto)

        self.carrier = models.Cadastro(
            id=2,
            id_sequencial=10,
            id_empresa=1,
            cpf_cnpj="00000000000000",
            nome_razao="CORREIOS",
            fantasia="CORREIOS",
            tipo_cadastro=CadastroTipoCadastroEnum.transportadora,
            cep="85900000",
            situacao=True,
        )
        self.db.add(self.carrier)
        self.db.commit()

    def tearDown(self):
        self.db.close()
        for tbl in reversed(models.Base.metadata.sorted_tables):
            with self.engine.begin() as conn:
                conn.execute(tbl.delete())

    def _mock_order_detail_response(self, order_sn: str, payment_method: str):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "error": "",
            "response": {
                "order_list": [
                    {
                        "order_sn": order_sn,
                        "order_status": "READY_TO_SHIP",
                        "buyer_username": "comprador_teste",
                        "total_amount": 165.0,
                        "shipping_fee": 15.0,
                        "shipping_carrier": "Correios",
                        "payment_method": payment_method,
                        "create_time": 1700000000,
                        "item_list": [
                            {
                                "item_id": 1,
                                "item_sku": "SKU-SHOPEE-01",
                                "item_name": "Produto Teste Shopee",
                                "model_quantity_purchased": 1,
                                "model_discounted_price": 150.0,
                            }
                        ],
                        "recipient_address": {
                            "name": "Cliente Shopee Teste",
                            "phone": "11999999999",
                            "zipcode": "01000-000",
                            "state": "SP",
                            "city": "São Paulo",
                            "full_address": "Rua Exemplo, 100",
                        },
                    }
                ]
            },
        }
        return mock_resp

    @patch.object(ShopeeService, "get_escrow_detail", return_value=None)
    @patch("requests.get")
    def test_import_order_pix_populates_caixa_and_pagamentos_schema(self, mock_get, _mock_escrow):
        order_sn = "241126PIX0001"
        mock_get.return_value = self._mock_order_detail_response(order_sn, "Pix")

        service = ShopeeService(self.db, id_empresa=1)
        pedido, _ = service.import_order(order_sn)

        self.assertEqual(pedido.caixa_destino_origem, "Banco Itaú")
        self.assertEqual(pedido.pagamento, FiscalPagamentoEnum.pix)
        self.assertEqual(pedido.pagamento_descricao, "PIX")

        self.assertIsInstance(pedido.pagamentos, list)
        self.assertEqual(len(pedido.pagamentos), 1)
        pag = pedido.pagamentos[0]
        self.assertEqual(pag.get("pagamento"), "17")
        self.assertEqual(pag.get("pagamento_descricao"), "PIX")
        self.assertEqual(pag.get("caixa_destino_origem"), "Banco Itaú")
        self.assertEqual(pag.get("ind_pag"), 0)
        self.assertAlmostEqual(pag.get("valor"), 165.0, places=2)

    @patch.object(ShopeeService, "get_escrow_detail", return_value=None)
    @patch("requests.get")
    def test_import_order_credit_card_sets_ind_pag_1_and_caixa(self, mock_get, _mock_escrow):
        order_sn = "241126CC0002"
        mock_get.return_value = self._mock_order_detail_response(order_sn, "Credit Card")

        service = ShopeeService(self.db, id_empresa=1)
        pedido, _ = service.import_order(order_sn)

        self.assertEqual(pedido.caixa_destino_origem, "Banco Itaú")
        self.assertEqual(pedido.pagamento, FiscalPagamentoEnum.cartao_credito)

        pag = pedido.pagamentos[0]
        self.assertEqual(pag.get("pagamento"), "03")
        self.assertEqual(pag.get("pagamento_descricao"), "CARTÃO DE CRÉDITO")
        self.assertEqual(pag.get("caixa_destino_origem"), "Banco Itaú")
        self.assertEqual(pag.get("ind_pag"), 1)


if __name__ == "__main__":
    unittest.main()

