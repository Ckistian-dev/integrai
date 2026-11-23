import os
import sys
import unittest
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
from app.core.service.magento_service import MagentoService


class TestMagentoShippingAndPayment(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = create_engine('sqlite:///:memory:')
        models.Base.metadata.create_all(bind=cls.engine)
        cls.Session = sessionmaker(bind=cls.engine)

    def setUp(self):
        self.db = self.Session()
        self.empresa = models.Empresa(
            id=3,
            razao="Talatto Teste LTDA",
            fantasia="Talatto",
            cnpj="11222333000144",
            cep="85900-000",
            estado="PR",
        )
        self.db.add(self.empresa)
        self.config = models.MagentoConfiguracao(
            id=1,
            id_sequencial=1,
            id_empresa=3,
            base_url="https://loja.exemplo.com.br",
            consumer_key="ck",
            consumer_secret="cs",
            access_token="at",
            token_secret="ts",
            store_view_code="default",
            situacao_pedido_inicial=PedidoSituacaoEnum.orcamento,
            caixa_padrao="Banco Itaú",
        )
        self.db.add(self.config)

        # Cliente existente para simplificar import_order
        self.cliente = models.Cadastro(
            id=1,
            id_sequencial=100,
            id_empresa=3,
            cpf_cnpj="00000000000",
            nome_razao="CLIENTE TESTE",
            tipo_cadastro=CadastroTipoCadastroEnum.cliente,
            cep="85900000",
            situacao=True,
        )
        self.db.add(self.cliente)

        # Produto existente
        self.produto = models.Produto(
            id=1,
            id_sequencial=200,
            id_empresa=3,
            sku="SKU-001",
            descricao="Produto Teste",
            preco=100.0,
            situacao=True,
        )
        self.db.add(self.produto)

        # Transportadoras cadastradas no ERP (cenários reais brasileiros)
        self.carrier_rodonaves = models.Cadastro(
            id=2,
            id_sequencial=10,
            id_empresa=3,
            cpf_cnpj="00000000000000",
            nome_razao="RODONAVES TRANSPORTES E ENCOMENDAS LTDA",
            fantasia="RTE",
            tipo_cadastro=CadastroTipoCadastroEnum.transportadora,
            cep="85900000",
            situacao=True,
        )
        self.carrier_jadlog = models.Cadastro(
            id=3,
            id_sequencial=11,
            id_empresa=3,
            cpf_cnpj="00000000000000",
            nome_razao="JADLOG LOGISTICA S.A.",
            fantasia=None,
            tipo_cadastro=CadastroTipoCadastroEnum.transportadora,
            cep="85900000",
            situacao=True,
        )
        self.carrier_correios = models.Cadastro(
            id=4,
            id_sequencial=12,
            id_empresa=3,
            cpf_cnpj="00000000000000",
            nome_razao="EMPRESA BRASILEIRA DE CORREIOS E TELEGRAFOS",
            fantasia="CORREIOS",
            tipo_cadastro=CadastroTipoCadastroEnum.transportadora,
            cep="85900000",
            situacao=True,
        )
        self.carrier_sao_miguel = models.Cadastro(
            id=5,
            id_sequencial=13,
            id_empresa=3,
            cpf_cnpj="00000000000000",
            nome_razao="EXPRESSO SÃO MIGUEL LTDA",
            fantasia="SAO MIGUEL TRANSPORTES",
            tipo_cadastro=CadastroTipoCadastroEnum.transportadora,
            cep="85900000",
            situacao=True,
        )
        self.carrier_inativa = models.Cadastro(
            id=6,
            id_sequencial=14,
            id_empresa=3,
            cpf_cnpj="00000000000000",
            nome_razao="BRASPRESS INATIVA LTDA",
            fantasia="BRASPRESS",
            tipo_cadastro=CadastroTipoCadastroEnum.transportadora,
            cep="85900000",
            situacao=False,
        )
        self.carrier_braspress_ativa = models.Cadastro(
            id=7,
            id_sequencial=15,
            id_empresa=3,
            cpf_cnpj="00000000000000",
            nome_razao="BRASPRESS TRANSPORTES URGENTES LTDA",
            fantasia="BRASPRESS TRANSPORTES",
            tipo_cadastro=CadastroTipoCadastroEnum.transportadora,
            cep="85900000",
            situacao=True,
        )
        self.db.add_all([
            self.carrier_rodonaves,
            self.carrier_jadlog,
            self.carrier_correios,
            self.carrier_sao_miguel,
            self.carrier_inativa,
            self.carrier_braspress_ativa,
        ])
        self.db.commit()
        self.service = MagentoService(self.db, id_empresa=3)

    def tearDown(self):
        self.db.close()
        models.Base.metadata.drop_all(bind=self.engine)
        models.Base.metadata.create_all(bind=self.engine)

    # --- 1. Testes de Transportadoras ---

    def test_find_carrier_checks_nome_razao_even_when_fantasia_is_set(self):
        # Fantasia é "RTE", mas o Magento envia "Rodonaves Standard 2"
        carrier = self.service._find_carrier("Opções de frete - Rodonaves Standard 2 - Em média 8 dias úteis")
        self.assertIsNotNone(carrier)
        self.assertEqual(carrier.id_sequencial, 10)

    def test_find_carrier_matches_with_service_suffix_when_fantasia_is_none(self):
        # Jadlog sem fantasia (apenas nome_razao "JADLOG LOGISTICA S.A.") vs "Jadlog .Package"
        carrier = self.service._find_carrier("Opções de frete - Jadlog .Package - Em média 4 dias")
        self.assertIsNotNone(carrier)
        self.assertEqual(carrier.id_sequencial, 11)

    def test_find_carrier_handles_alternate_prefix_and_ignores_inactive(self):
        # Prefixo "Frete - " em vez de "Opções de frete - ", e ignora a transportadora inativa
        carrier = self.service._find_carrier("Frete - Braspress Rodoviário - Em média 5 dias")
        self.assertIsNotNone(carrier)
        self.assertEqual(carrier.id_sequencial, 15)
        self.assertTrue(carrier.situacao)

    def test_find_carrier_normalizes_accents_and_correios_services(self):
        c1 = self.service._find_carrier("Opções de frete - Expresso São Miguel - 3 dias")
        self.assertIsNotNone(c1)
        self.assertEqual(c1.id_sequencial, 13)

        c2 = self.service._find_carrier("SEDEX - Em média 2 dias úteis")
        self.assertIsNotNone(c2)
        self.assertEqual(c2.id_sequencial, 12)

    def test_find_carrier_uses_shipping_method_fallback(self):
        # Quando shipping_description é genérica, usa shipping_method do Magento (ex: jadlog_package)
        carrier = self.service._find_carrier("Entrega Expressa - 3 dias", shipping_method="jadlog_package")
        self.assertIsNotNone(carrier)
        self.assertEqual(carrier.id_sequencial, 11)

    # --- 2. Testes de Meios de Pagamento ---

    def test_map_payment_method_handles_accents_and_standard_codes(self):
        self.assertEqual(self.service._map_payment_method("Cartão de Crédito")[0], FiscalPagamentoEnum.cartao_credito)
        self.assertEqual(self.service._map_payment_method("Cartão de Débito")[0], FiscalPagamentoEnum.cartao_debito)
        self.assertEqual(self.service._map_payment_method("banktransfer")[0], FiscalPagamentoEnum.deposito_bancario)
        self.assertEqual(self.service._map_payment_method("free")[0], FiscalPagamentoEnum.sem_pagamento)
        self.assertEqual(self.service._map_payment_method("cashondelivery")[0], FiscalPagamentoEnum.dinheiro)
        self.assertEqual(self.service._map_payment_method("storecredit")[0], FiscalPagamentoEnum.credito_loja)
        self.assertEqual(self.service._map_payment_method("checkmo")[0], FiscalPagamentoEnum.cheque)
        # Não deve dar falso positivo para "cc" dentro de palavras como "account_balance"
        self.assertEqual(self.service._map_payment_method("account_balance")[0], FiscalPagamentoEnum.outros)

    def test_map_payment_from_additional_information_and_extension_attributes(self):
        order_pix = {
            "payment": {
                "method": "mercadopago_custom",
                "additional_information": ["Pix - Pagamento instantâneo"],
            }
        }
        enum_pix, _ = self.service._extract_payment_method(order_pix)
        self.assertEqual(enum_pix, FiscalPagamentoEnum.pix)

        order_boleto = {
            "payment": {"method": "appmax_payment", "additional_information": []},
            "extension_attributes": {
                "payment_additional_info": [{"key": "method_title", "value": "Boleto Bancário"}]
            },
        }
        enum_bol, _ = self.service._extract_payment_method(order_boleto)
        self.assertEqual(enum_bol, FiscalPagamentoEnum.boleto_bancario)

        order_cc = {
            "payment": {"method": "pagarme_custom", "cc_type": "VI", "additional_information": []}
        }
        enum_cc, _ = self.service._extract_payment_method(order_cc)
        self.assertEqual(enum_cc, FiscalPagamentoEnum.cartao_credito)

    # --- 3. Teste end-to-end de import_order (pagamentos JSON + caixa + logs estruturados) ---

    @patch("app.core.service.magento_service.log_warning")
    @patch("app.core.service.magento_service.log_info")
    @patch("app.core.service.magento_service.requests.get")
    def test_import_order_saves_erp_pagamentos_schema_and_emits_server_logs(
        self, mock_get, mock_log_info, mock_log_warning
    ):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.text = "{}"
        mock_resp.json.return_value = {
            "entity_id": 9901,
            "increment_id": "000009901",
            "created_at": "2026-11-08 22:17:00",
            "customer_taxvat": "00000000000",
            "customer_email": "cliente@teste.com",
            "base_shipping_amount": 25.0,
            "shipping_description": "Opções de frete - Jadlog .Package - Em média 4 dias",
            "payment": {
                "method": "mercadopago_custom",
                "additional_information": ["Pix"],
            },
            "extension_attributes": {
                "shipping_assignments": [
                    {
                        "shipping": {
                            "method": "jadlog_package",
                            "address": {
                                "street": ["Rua A", "100", "Centro"],
                                "postcode": "85900000",
                                "city": "Toledo",
                                "region_code": "PR",
                            },
                        }
                    }
                ],
                "payment_additional_info": [
                    {"key": "method_title", "value": "Pix"}
                ],
            },
            "items": [
                {"sku": "SKU-001", "name": "Produto Teste", "qty_ordered": 1, "price": 100.0}
            ],
        }
        mock_get.return_value = mock_resp

        pedido, _ = self.service.import_order(9901)

        # Transportadora vinculada corretamente
        self.assertEqual(pedido.id_transportadora, 11)

        # Caixa padrão respeitado
        self.assertEqual(pedido.caixa_destino_origem, "Banco Itaú")

        # Pagamento no modelo e no JSON pagamentos compatível com PaymentMethodsInput / generic / NFe
        self.assertEqual(pedido.pagamento, FiscalPagamentoEnum.pix)
        self.assertIsInstance(pedido.pagamentos, list)
        self.assertEqual(len(pedido.pagamentos), 1)
        pag_item = pedido.pagamentos[0]
        self.assertEqual(pag_item.get("pagamento"), "17")
        self.assertEqual(pag_item.get("pagamento_descricao"), "PIX")
        self.assertEqual(pag_item.get("caixa_destino_origem"), "Banco Itaú")
        self.assertEqual(pag_item.get("ind_pag"), 0)
        self.assertEqual(pag_item.get("valor"), 125.0)

        # Logs estruturados em INFO devem conter payload de frete e pagamento para depuração no servidor
        logged_messages = " ".join(str(call.args) + str(call.kwargs) for call in mock_log_info.call_args_list)
        self.assertIn("Jadlog", logged_messages)
        self.assertIn("mercadopago_custom", logged_messages)
        self.assertIn("17", logged_messages)

    @patch("app.core.service.magento_service.log_warning")
    @patch("app.core.service.magento_service.log_info")
    @patch("app.core.service.magento_service.requests.get")
    def test_import_order_logs_warning_when_carrier_and_payment_unmatched(
        self, mock_get, mock_log_info, mock_log_warning
    ):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.text = "{}"
        mock_resp.json.return_value = {
            "entity_id": 9902,
            "increment_id": "000009902",
            "created_at": "2026-11-08 22:18:00",
            "customer_taxvat": "00000000000",
            "customer_email": "cliente@teste.com",
            "base_shipping_amount": 0.0,
            "shipping_description": "Frete Grátis - Entrega Padrão - 5 dias",
            "payment": {"method": "gateway_desconhecido", "additional_information": []},
            "extension_attributes": {
                "shipping_assignments": [
                    {
                        "shipping": {
                            "method": "freeshipping_freeshipping",
                            "address": {
                                "street": ["Rua A", "100", "Centro"],
                                "postcode": "85900000",
                                "city": "Toledo",
                                "region_code": "PR",
                            },
                        }
                    }
                ]
            },
            "items": [
                {"sku": "SKU-001", "name": "Produto Teste", "qty_ordered": 1, "price": 100.0}
            ],
        }
        mock_get.return_value = mock_resp

        pedido, _ = self.service.import_order(9902)

        self.assertIsNone(pedido.id_transportadora)
        self.assertEqual(pedido.pagamento, FiscalPagamentoEnum.outros)
        self.assertEqual(pedido.pagamentos[0]["pagamento"], "99")
        warn_messages = " ".join(str(call.args) + str(call.kwargs) for call in mock_log_warning.call_args_list)
        self.assertIn("Frete Grátis - Entrega Padrão - 5 dias", warn_messages)
        self.assertIn("gateway_desconhecido", warn_messages)
