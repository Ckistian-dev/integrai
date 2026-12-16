import asyncio
import os
import sys
import unittest
from datetime import date, datetime, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

from dotenv import load_dotenv
from lxml import etree
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

load_dotenv("backend/.env")
if os.path.abspath("backend") not in sys.path:
    sys.path.insert(0, os.path.abspath("backend"))

from app.core.db import models
from app.core.db.models import (
    CadastroIndicadorIEEnum,
    CadastroTipoCadastroEnum,
    CadastroTipoPessoaEnum,
    EmpresaCRTEnum,
    FiscalPagamentoEnum,
    PedidoSituacaoEnum,
    RegraTipoOperacaoEnum,
)
from app.core.service.magento_service import MagentoService
from app.core.service.meli_service import MeliService
from app.core.service.nfe_service import NFeService
from app.core.service.shopee_service import ShopeeService


class TestImportacaoNoAutoIpi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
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

        self.cliente = models.Cadastro(
            id=1,
            id_sequencial=100,
            id_empresa=1,
            cpf_cnpj="00000000000",
            nome_razao="CLIENTE TESTE",
            tipo_cadastro=CadastroTipoCadastroEnum.cliente,
            cep="85900000",
            situacao=True,
        )
        self.db.add(self.cliente)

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

        self.produto = models.Produto(
            id=1,
            id_sequencial=200,
            id_empresa=1,
            sku="SKU-IPI-10",
            descricao="Produto Com IPI Cadastrado",
            preco=100.0,
            ipi_aliquota=10.0,
            situacao=True,
        )
        self.db.add(self.produto)

        self.produto_meli = models.Produto(
            id=2,
            id_sequencial=201,
            id_empresa=1,
            sku="SKU-IPI-15",
            descricao="Produto ML Com IPI Cadastrado",
            preco=100.0,
            ipi_aliquota=15.0,
            situacao=True,
        )
        self.db.add(self.produto_meli)

        self.shopee_config = models.ShopeeConfiguracao(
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
        self.db.add(self.shopee_config)

        self.meli_config = models.MeliConfiguracao(
            id=1,
            id_empresa=1,
            situacao_pedido_inicial=PedidoSituacaoEnum.orcamento,
            caixa_padrao="Banco Itaú",
        )
        self.db.add(self.meli_config)

        self.magento_config = models.MagentoConfiguracao(
            id=1,
            id_sequencial=1,
            id_empresa=1,
            base_url="https://loja.exemplo.com.br",
            consumer_key="ck",
            consumer_secret="cs",
            access_token="at",
            token_secret="ts",
            store_view_code="default",
            situacao_pedido_inicial=PedidoSituacaoEnum.orcamento,
            caixa_padrao="Banco Itaú",
        )
        self.db.add(self.magento_config)
        self.db.commit()

    def tearDown(self):
        self.db.close()
        for tbl in reversed(models.Base.metadata.sorted_tables):
            with self.engine.begin() as conn:
                conn.execute(tbl.delete())

    @patch.object(ShopeeService, "get_escrow_detail", return_value=None)
    @patch("requests.get")
    def test_shopee_import_order_does_not_calculate_auto_ipi(self, mock_get, _mock_escrow):
        order_sn = "261208NOIPI01"
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "error": "",
            "response": {
                "order_list": [
                    {
                        "order_sn": order_sn,
                        "order_status": "READY_TO_SHIP",
                        "buyer_username": "comprador_shopee",
                        "total_amount": 225.0,
                        "shipping_fee": 25.0,
                        "shipping_carrier": "Correios",
                        "payment_method": "Pix",
                        "create_time": 1700000000,
                        "item_list": [
                            {
                                "item_id": 1,
                                "item_sku": "SKU-IPI-10",
                                "item_name": "Produto Com IPI Cadastrado",
                                "model_quantity_purchased": 2,
                                "model_discounted_price": 100.0,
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
        mock_get.return_value = mock_resp

        service = ShopeeService(self.db, id_empresa=1)
        pedido, _ = service.import_order(order_sn)

        self.assertEqual(len(pedido.itens), 1)
        item = pedido.itens[0]
        self.assertEqual(item["subtotal"], 200.0)
        self.assertEqual(item["ipi_aliquota"], 0.0)
        self.assertEqual(item["valor_ipi"], 0.0)
        self.assertEqual(item["total_com_ipi"], item["subtotal"])
        self.assertEqual(float(pedido.ipi_frete or 0), 0.0)
        self.assertAlmostEqual(float(pedido.total_frete), 25.0, places=2)
        self.assertAlmostEqual(float(pedido.total), 225.0, places=2)

    @patch.object(ShopeeService, "get_escrow_detail", return_value=None)
    @patch("requests.get")
    def test_shopee_import_order_with_discount_keeps_total_consistent_without_ipi(self, mock_get, _mock_escrow):
        order_sn = "261208NOIPI02"
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "error": "",
            "response": {
                "order_list": [
                    {
                        "order_sn": order_sn,
                        "order_status": "READY_TO_SHIP",
                        "buyer_username": "comprador_shopee",
                        "total_amount": 215.0,
                        "shipping_fee": 25.0,
                        "voucher_from_seller": 10.0,
                        "shipping_carrier": "Correios",
                        "payment_method": "Pix",
                        "create_time": 1700000000,
                        "item_list": [
                            {
                                "item_id": 1,
                                "item_sku": "SKU-IPI-10",
                                "item_name": "Produto Com IPI Cadastrado",
                                "model_quantity_purchased": 2,
                                "model_discounted_price": 100.0,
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
        mock_get.return_value = mock_resp

        service = ShopeeService(self.db, id_empresa=1)
        pedido, _ = service.import_order(order_sn)

        self.assertAlmostEqual(float(pedido.ipi_frete or 0), 0.0, places=2)
        self.assertAlmostEqual(float(pedido.total_frete), 25.0, places=2)
        self.assertAlmostEqual(float(pedido.total), 225.0, places=2)
        self.assertAlmostEqual(float(pedido.desconto), 10.0, places=2)
        self.assertAlmostEqual(float(pedido.total_desconto), 215.0, places=2)

    def test_meli_import_order_and_pack_merge_do_not_calculate_auto_ipi(self):
        service = MeliService(self.db, id_empresa=1)

        def _make_resp(payload, status=200):
            resp = MagicMock()
            resp.status_code = status
            resp.json.return_value = payload
            resp.raise_for_status = MagicMock()
            return resp

        ml_order_1 = {
            "id": 900001,
            "pack_id": 777001,
            "date_created": "2026-12-08T10:00:00.000-03:00",
            "buyer": {"id": 500, "nickname": "COMPRADOR_ML", "first_name": "João", "last_name": "Silva"},
            "shipping": {"id": 88001, "cost": 25.0},
            "payments": [{"status": "approved", "payment_type_id": "bank_transfer", "payment_method_id": "pix", "transaction_amount": 200.0}],
            "order_items": [
                {
                    "item": {"id": "MLB1", "title": "Produto ML Com IPI Cadastrado", "seller_sku": "SKU-IPI-15"},
                    "quantity": 2,
                    "unit_price": 100.0,
                }
            ],
        }
        ml_order_2 = {
            "id": 900002,
            "pack_id": 777001,
            "date_created": "2026-12-08T10:01:00.000-03:00",
            "buyer": {"id": 500, "nickname": "COMPRADOR_ML", "first_name": "João", "last_name": "Silva"},
            "shipping": {"id": 88001, "cost": 0.0},
            "payments": [{"status": "approved", "payment_type_id": "bank_transfer", "payment_method_id": "pix", "transaction_amount": 100.0}],
            "order_items": [
                {
                    "item": {"id": "MLB1", "title": "Produto ML Com IPI Cadastrado", "seller_sku": "SKU-IPI-15"},
                    "quantity": 1,
                    "unit_price": 100.0,
                }
            ],
        }
        shipment_details = {
            "id": 88001,
            "status": "ready_to_ship",
            "tracking_number": "BR123456",
            "logistic_type": "cross_docking",
            "carrier_info": "Correios",
            "shipping_option": {"cost": 25.0, "name": "Normal"},
            "receiver_address": {
                "street_name": "Rua A",
                "street_number": "10",
                "zip_code": "85900000",
                "city": {"name": "Toledo"},
                "state": {"id": "BR-PR"},
                "neighborhood": {"name": "Centro"},
            },
        }
        billing_info = {"doc_type": "CPF", "doc_number": "00000000000"}

        async def _fake_get(url, *args, **kwargs):
            if url.endswith("/orders/900001"):
                return _make_resp(ml_order_1)
            if url.endswith("/orders/900002"):
                return _make_resp(ml_order_2)
            if "/shipments/" in url:
                return _make_resp(shipment_details)
            if "/billing_info" in url:
                return _make_resp({"billing_info": billing_info})
            return _make_resp({}, status=404)

        mock_client = AsyncMock()
        mock_client.get.side_effect = _fake_get

        with patch.object(service, "get_client", new=AsyncMock(return_value=mock_client)):
            pedido = asyncio.run(service.import_order("900001"))

            self.assertEqual(len(pedido.itens), 1)
            item = pedido.itens[0]
            self.assertEqual(item["subtotal"], 200.0)
            self.assertEqual(item["ipi_aliquota"], 0.0)
            self.assertEqual(item["valor_ipi"], 0.0)
            self.assertEqual(item["total_com_ipi"], item["subtotal"])
            self.assertEqual(float(pedido.ipi_frete or 0), 0.0)
            self.assertIsNotNone(pedido.ipi_frete)
            self.assertIsNotNone(pedido.total_frete)
            self.assertAlmostEqual(float(pedido.total_frete), 25.0, places=2)
            self.assertAlmostEqual(float(pedido.total), 200.0, places=2)

            # Merge de segundo pedido do mesmo pacote (pack_id)
            merged_pedido = asyncio.run(service.import_order("900002"))
            self.assertEqual(merged_pedido.id, pedido.id)
            self.assertEqual(len(merged_pedido.itens), 1)
            merged_item = merged_pedido.itens[0]
            self.assertEqual(merged_item["quantidade"], 3)
            self.assertEqual(merged_item["subtotal"], 300.0)
            self.assertEqual(merged_item["ipi_aliquota"], 0.0)
            self.assertEqual(merged_item["valor_ipi"], 0.0)
            self.assertEqual(merged_item["total_com_ipi"], merged_item["subtotal"])
            self.assertAlmostEqual(float(merged_pedido.total), 300.0, places=2)

    @patch("app.core.service.magento_service.requests.get")
    def test_magento_import_order_does_not_calculate_auto_ipi(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.text = "{}"
        mock_resp.json.return_value = {
            "entity_id": 9950,
            "increment_id": "000009950",
            "created_at": "2026-12-08 10:00:00",
            "customer_taxvat": "00000000000",
            "customer_email": "cliente@teste.com",
            "base_shipping_amount": 25.0,
            "shipping_description": "Correios - PAC",
            "payment": {"method": "mercadopago_custom", "additional_information": ["Pix"]},
            "extension_attributes": {
                "shipping_assignments": [
                    {
                        "shipping": {
                            "method": "correios_pac",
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
                {"sku": "SKU-IPI-10", "name": "Produto Com IPI Cadastrado", "qty_ordered": 2, "price": 100.0}
            ],
        }
        mock_get.return_value = mock_resp

        service = MagentoService(self.db, id_empresa=1)
        pedido, _ = service.import_order(9950)

        self.assertEqual(len(pedido.itens), 1)
        item = pedido.itens[0]
        self.assertEqual(item["subtotal"], 200.0)
        self.assertEqual(item["ipi_aliquota"], 0.0)
        self.assertEqual(item["valor_ipi"], 0.0)
        self.assertEqual(item["total_com_ipi"], item["subtotal"])
        self.assertEqual(float(pedido.ipi_frete or 0), 0.0)
        self.assertIsNotNone(pedido.ipi_frete)
        self.assertIsNotNone(pedido.total_frete)
        self.assertAlmostEqual(float(pedido.total_frete), 25.0, places=2)
        self.assertAlmostEqual(float(pedido.total), 225.0, places=2)

    def test_shopee_normalizes_existing_customer_and_carrier_names_to_uppercase(self):
        existing_cust = models.Cadastro(
            id_sequencial=101,
            id_empresa=1,
            cpf_cnpj="00000000000",
            nome_razao="joao souza",
            fantasia="joao_sp",
            tipo_cadastro=CadastroTipoCadastroEnum.cliente,
            tipo_pessoa=CadastroTipoPessoaEnum.fisica,
            cep="01000000",
            situacao=True,
        )
        existing_cpf_cust = models.Cadastro(
            id_sequencial=102,
            id_empresa=1,
            cpf_cnpj="52998224725",
            nome_razao="antônio lima",
            fantasia=None,
            tipo_cadastro=CadastroTipoCadastroEnum.cliente,
            tipo_pessoa=CadastroTipoPessoaEnum.fisica,
            cep="01000000",
            situacao=True,
        )
        existing_carrier = models.Cadastro(
            id_sequencial=103,
            id_empresa=1,
            cpf_cnpj="00000000000000",
            nome_razao="correios sp",
            fantasia="correios sp",
            tipo_cadastro=CadastroTipoCadastroEnum.transportadora,
            tipo_pessoa=CadastroTipoPessoaEnum.juridica,
            cep="01000000",
            situacao=True,
        )
        self.db.add_all([existing_cust, existing_cpf_cust, existing_carrier])
        self.db.commit()

        service = ShopeeService(self.db, id_empresa=1)

        # Match por nome com func.upper mesmo com cadastro existente em minúsculas
        res_cust = service._find_or_create_customer({
            "buyer_username": "  joao_novo  ",
            "recipient_address": {
                "name": "Joao Souza",
                "phone": "11999999999",
                "zipcode": "01000-000",
                "state": "SP",
                "city": "São Paulo",
                "full_address": "Rua A, 10",
            },
        })
        self.assertEqual(res_cust.id, existing_cust.id)
        self.assertEqual(res_cust.nome_razao, "JOAO SOUZA")
        self.assertEqual(res_cust.fantasia, "JOAO_SP")

        # Match por CPF nunca sobrescreve nome_razao existente por outro nome, apenas normaliza para caixa alta;
        # buyer_username só com espaços resulta em fantasia None
        res_cpf = service._find_or_create_customer({
            "buyer_username": "   ",
            "buyer_cpf_id": "52998224725",
            "recipient_address": {
                "name": "Outro Nome",
                "phone": "11999999999",
                "zipcode": "01000-000",
                "state": "SP",
                "city": "São Paulo",
                "full_address": "Rua B, 20",
            },
        })
        self.assertEqual(res_cpf.id, existing_cpf_cust.id)
        self.assertEqual(res_cpf.nome_razao, "ANTÔNIO LIMA")
        self.assertIsNone(res_cpf.fantasia)

        # Transportadora existente encontrada com nome/fantasia minúsculos deve ser normalizada para caixa alta
        res_carrier = service._find_or_create_carrier("Correios SP")
        self.assertEqual(res_carrier.id, existing_carrier.id)
        self.assertEqual(res_carrier.nome_razao, "CORREIOS SP")
        self.assertEqual(res_carrier.fantasia, "CORREIOS SP")

    def test_meli_customer_and_carrier_uppercase_and_none_nome_guard(self):
        existing_cust = models.Cadastro(
            id_sequencial=111,
            id_empresa=1,
            cpf_cnpj="11338469711",
            nome_razao="ana paula",
            fantasia="cliente mercado livre",
            tipo_cadastro=CadastroTipoCadastroEnum.cliente,
            tipo_pessoa=CadastroTipoPessoaEnum.fisica,
            cep="85900000",
            situacao=True,
        )
        existing_carrier = models.Cadastro(
            id_sequencial=112,
            id_empresa=1,
            cpf_cnpj="00000000000000",
            nome_razao="Jadlog Express",
            fantasia="jadlog",
            tipo_cadastro=CadastroTipoCadastroEnum.transportadora,
            tipo_pessoa=CadastroTipoPessoaEnum.juridica,
            cep="85900000",
            situacao=True,
        )
        self.db.add_all([existing_cust, existing_carrier])
        self.db.commit()

        service = MeliService(self.db, id_empresa=1)

        # 1) Novo cliente sem nome (nome_completo=None) não quebra e usa CLIENTE MERCADO LIVRE
        novo = service._find_or_create_customer(
            {"id": 9001, "buyer": {"id": 9001}},
            {"receiver_address": {"zip_code": "85900000", "city": {"name": "Toledo"}, "state": {"id": "BR-PR"}}},
            billing_info={"doc_type": "CPF", "doc_number": "82969060582"},
        )
        self.assertEqual(novo.nome_razao, "CLIENTE MERCADO LIVRE")
        self.assertEqual(novo.fantasia, "CLIENTE MERCADO LIVRE")

        # 2) Cliente existente com nome/fantasia minúsculos -> normalizados para caixa alta
        updated_cust = service._find_or_create_customer(
            {"id": 9002, "buyer": {"id": 9002, "first_name": "Ana", "last_name": "Paula"}},
            {"receiver_address": {"zip_code": "85900000", "city": {"name": "Toledo"}, "state": {"id": "BR-PR"}}},
            billing_info={"doc_type": "CPF", "doc_number": "11338469711"},
        )
        self.assertEqual(updated_cust.id, existing_cust.id)
        self.assertEqual(updated_cust.nome_razao, "ANA PAULA")
        self.assertEqual(updated_cust.fantasia, "CLIENTE MERCADO LIVRE")

        # 3) Transportadora existente com nome/fantasia mistos -> normalizados para caixa alta
        updated_carrier = service._find_or_create_carrier({
            "mode": "me1",
            "carrier_info": "Jadlog Express",
        })
        self.assertEqual(updated_carrier.id, existing_carrier.id)
        self.assertEqual(updated_carrier.nome_razao, "JADLOG EXPRESS")
        self.assertEqual(updated_carrier.fantasia, "JADLOG")

    def test_nfe_is_pedido_importado_marketplace_helper(self):
        svc = NFeService.__new__(NFeService)

        for field in ("tiktok_order_id", "shopee_order_sn", "meli_order_id", "meli_pack_id", "meli_shipment_id"):
            p = MagicMock(spec=models.Pedido)
            for f in ("tiktok_order_id", "shopee_order_sn", "meli_order_id", "meli_pack_id", "meli_shipment_id"):
                setattr(p, f, None)
            p.origem_venda = None
            setattr(p, field, "ID123")
            self.assertTrue(svc._is_pedido_importado_marketplace(p), f"Expected True for {field}")

        for origem in ("Tiktok Shop", "tiktok", "Shopee", "Mercado Livre", "mercadolivre", "Magento", "Magento Ecommerce", "Importado"):
            p = MagicMock(spec=models.Pedido)
            for f in ("tiktok_order_id", "shopee_order_sn", "meli_order_id", "meli_pack_id", "meli_shipment_id"):
                setattr(p, f, None)
            p.origem_venda = origem
            self.assertTrue(svc._is_pedido_importado_marketplace(p), f"Expected True for origem={origem}")

        for origem in ("Importação", "Balcão", "Venda Direta", "", None):
            p = MagicMock(spec=models.Pedido)
            for f in ("tiktok_order_id", "shopee_order_sn", "meli_order_id", "meli_pack_id", "meli_shipment_id"):
                setattr(p, f, None)
            p.origem_venda = origem
            self.assertFalse(svc._is_pedido_importado_marketplace(p), f"Expected False for origem={origem}")

        # MagicMock sem atributos definidos não deve gerar falso positivo
        self.assertFalse(svc._is_pedido_importado_marketplace(MagicMock(spec=models.Pedido)))

    def _build_nfe_test_service_and_fixtures(self, *, origem_venda, shopee_order_sn=None, regra=None, itens=None, tipo_operacao=RegraTipoOperacaoEnum.revenda):
        db = MagicMock()
        svc = NFeService.__new__(NFeService)
        svc.db = db
        svc.id_empresa = 1

        emp = MagicMock(spec=models.Empresa)
        emp.id = 1
        emp.razao = "TALATTO IMPORTADORA LTDA"
        emp.fantasia = "TALATTO"
        emp.cnpj = "47515765000128"
        emp.inscricao_estadual = "9098765432"
        emp.inscricao_municipal = ""
        emp.cnae = "4751201"
        emp.crt = EmpresaCRTEnum.lucro_real
        emp.logradouro = "RUA XV DE NOVEMBRO"
        emp.numero = "100"
        emp.bairro = "CENTRO"
        emp.cidade = "CURITIBA"
        emp.cidade_ibge = "4106902"
        emp.estado = "PR"
        emp.cep = "80020310"
        emp.telefone = "4133334444"
        emp.nfe_serie = 1
        emp.nfe_numero_sequencial = 100
        emp.ambiente_sefaz = MagicMock(value=2)
        emp.certificado_senha = "secret"
        svc.empresa = emp
        svc._get_certificado_path = MagicMock(return_value="fake_cert.pfx")
        svc._gerar_danfe = MagicMock(return_value="FAKE_PDF_B64")
        svc._encontrar_regra_tributaria = MagicMock(return_value=regra)
        svc._executar_integracoes_faturamento = MagicMock(
            return_value=({"success": True}, {"success": True}, {"success": True})
        )

        cli = MagicMock(spec=models.Cadastro)
        cli.id = 10
        cli.id_sequencial = 10
        cli.nome_razao = "CLIENTE TESTE"
        cli.cpf_cnpj = "52998224725"
        cli.id_estrangeiro = None
        cli.inscricao_estadual = None
        cli.indicador_ie = CadastroIndicadorIEEnum.nao_contribuinte
        cli.logradouro = "RUA TESTE"
        cli.numero = "10"
        cli.complemento = ""
        cli.bairro = "CENTRO"
        cli.cidade = "CURITIBA"
        cli.estado = "PR"
        cli.cep = "80020310"
        cli.codigo_pais = "1058"
        cli.pais = "BRASIL"
        cli.telefone = ""
        cli.celular = ""
        cli.email = "cliente@teste.com"

        prod = MagicMock(spec=models.Produto)
        prod.id = 55
        prod.id_sequencial = 55
        prod.sku = "SKU-IPI-10"
        prod.descricao = "PRODUTO TESTE"
        prod.ncm = "90318099"
        prod.gtin = None
        prod.unidade = MagicMock(value="UN")
        prod.origem = MagicMock(value="nacional")
        prod.ipi_aliquota = Decimal("10.00")

        pedido = MagicMock(spec=models.Pedido)
        pedido.id = 501
        pedido.id_sequencial = 501
        pedido.id_empresa = 1
        pedido.cliente = cli
        pedido.transportadora = None
        pedido.origem_venda = origem_venda
        pedido.tiktok_order_id = None
        pedido.shopee_order_sn = shopee_order_sn
        pedido.meli_order_id = None
        pedido.meli_pack_id = None
        pedido.meli_shipment_id = None
        pedido.tipo_operacao = tipo_operacao
        pedido.natureza_operacao = 0
        pedido.situacao = PedidoSituacaoEnum.faturamento
        pedido.status_sefaz = None
        pedido.xml_autorizado = None
        pedido.pdf_danfe = None
        pedido.chave_nfe_referencia = None
        pedido.observacoes_nf = ""
        pedido.modalidade_frete = MagicMock(value="0")
        pedido.indicador_presenca = MagicMock(value=2)
        pedido.pagamento = FiscalPagamentoEnum.pix
        pedido.pagamentos = None
        pedido.pagamento_descricao = "PIX"
        pedido.valor_frete = Decimal("25.00")
        pedido.desconto = Decimal("0.00")
        pedido.total = Decimal("225.00")
        pedido.total_desconto = Decimal("0.00")
        pedido.volumes_quantidade = 1
        pedido.volumes_especie = "CAIXA"
        pedido.volumes_marca = "TALATTO"
        pedido.volumes_numeracao = "1"
        pedido.volumes_peso_liquido = Decimal("1.000")
        pedido.volumes_peso_bruto = Decimal("1.000")
        pedido.endereco_logradouro = None
        pedido.endereco_numero = None
        pedido.endereco_complemento = None
        pedido.endereco_bairro = None
        pedido.endereco_cidade = None
        pedido.endereco_estado = None
        pedido.endereco_cep = None
        pedido.veiculo_placa = None
        pedido.veiculo_uf = None
        pedido.veiculo_antt = None
        pedido.processo_importacao = None
        pedido.itens = itens or []

        def query_side_effect(model_cls):
            q = MagicMock()
            if model_cls is models.Pedido:
                q.filter.return_value.first.return_value = pedido
            elif model_cls is models.Produto:
                q.filter.return_value.first.return_value = prod
            else:
                q.filter.return_value.first.return_value = None
            return q

        db.query.side_effect = query_side_effect
        return svc, pedido, prod

    def _run_emitir_nfe_mock_sefaz(self, svc, pedido_id):
        nfe_ns = "http://www.portalfiscal.inf.br/nfe"
        sefaz_resp_xml = etree.fromstring(
            f"""
            <retEnviNFe xmlns="{nfe_ns}">
                <cStat>100</cStat>
                <xMotivo>Autorizado o uso da NF-e</xMotivo>
                <protNFe versao="4.00">
                    <infProt>
                        <chNFe>41261147515765000128550010000001001123456789</chNFe>
                        <nProt>141260000000001</nProt>
                        <dhRecbto>2026-11-23T12:00:00-03:00</dhRecbto>
                        <cStat>100</cStat>
                        <xMotivo>Autorizado o uso da NF-e</xMotivo>
                    </infProt>
                </protNFe>
            </retEnviNFe>
            """.encode("utf-8")
        )
        def _fake_assinar(root):
            ds_ns = "http://www.w3.org/2000/09/xmldsig#"
            ref_id = ""
            for child in root:
                if isinstance(child.tag, str) and child.get("Id"):
                    ref_id = f"#{child.get('Id')}"
                    break
            sig = etree.SubElement(root, f"{{{ds_ns}}}Signature", nsmap={"ds": ds_ns})
            si = etree.SubElement(sig, f"{{{ds_ns}}}SignedInfo")
            etree.SubElement(si, f"{{{ds_ns}}}CanonicalizationMethod", Algorithm="http://www.w3.org/TR/2001/REC-xml-c14n-20010315")
            etree.SubElement(si, f"{{{ds_ns}}}SignatureMethod", Algorithm="http://www.w3.org/2000/09/xmldsig#rsa-sha1")
            ref = etree.SubElement(si, f"{{{ds_ns}}}Reference", URI=ref_id or "#NFe0")
            trs = etree.SubElement(ref, f"{{{ds_ns}}}Transforms")
            etree.SubElement(trs, f"{{{ds_ns}}}Transform", Algorithm="http://www.w3.org/2000/09/xmldsig#enveloped-signature")
            etree.SubElement(trs, f"{{{ds_ns}}}Transform", Algorithm="http://www.w3.org/TR/2001/REC-xml-c14n-20010315")
            etree.SubElement(ref, f"{{{ds_ns}}}DigestMethod", Algorithm="http://www.w3.org/2000/09/xmldsig#sha1")
            etree.SubElement(ref, f"{{{ds_ns}}}DigestValue").text = "2jmj7l5rSw0yVb/vlWAYkK/YBwk="
            etree.SubElement(sig, f"{{{ds_ns}}}SignatureValue").text = "SGVsbG8gd29ybGQ="
            ki = etree.SubElement(sig, f"{{{ds_ns}}}KeyInfo")
            x509 = etree.SubElement(ki, f"{{{ds_ns}}}X509Data")
            etree.SubElement(x509, f"{{{ds_ns}}}X509Certificate").text = "MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEA"
            return root

        with patch("app.core.service.nfe_service.AssinaturaA1") as mock_assina_cls, \
             patch("app.core.service.nfe_service.ComunicacaoSefaz") as mock_sefaz_cls:
            mock_assina_cls.return_value.assinar.side_effect = _fake_assinar
            mock_sefaz_cls.return_value.autorizacao.return_value = (0, sefaz_resp_xml)
            return svc.emitir_nfe(pedido_id)

    def _make_regra_com_ipi(self):
        regra = MagicMock(spec=models.Tributacao)
        regra.descricao = "VENDA MERCADORIA"
        regra.origem_produto = None
        regra.regras_uf = {"PR": {"aliq_intra": "18"}}
        regra.icms_cst = MagicMock(value="00")
        regra.pis_cst = MagicMock(value="01")
        regra.cofins_cst = MagicMock(value="01")
        regra.ipi_cst = MagicMock(value="50")
        regra.ipi_codigo_enquadramento = "999"
        regra.cfop = "5102"
        regra.cbenef = None
        regra.incluir_ipi_base_icms = True
        regra.icms_reducao_bc_perc = Decimal("0.00")
        regra.icms_p_dif = Decimal("0.00")
        regra.fcp_aliquota = Decimal("0.00")
        regra.pis_aliquota = Decimal("1.65")
        regra.cofins_aliquota = Decimal("7.60")
        regra.ibs_aliquota = Decimal("0.00")
        regra.cbs_aliquota = Decimal("0.00")
        return regra

    def test_nfe_emitir_nfe_marketplace_with_regra_ipi_cst_does_not_auto_calc_ipi(self):
        nfe_ns = "http://www.portalfiscal.inf.br/nfe"
        ns = {"ns": nfe_ns}
        regra = self._make_regra_com_ipi()

        # 1) Marketplace sem ipi_aliquota no item -> não faz fallback em produto_db.ipi_aliquota (10%)
        svc1, _, _ = self._build_nfe_test_service_and_fixtures(
            origem_venda="Shopee",
            shopee_order_sn="SP12345",
            regra=regra,
            itens=[{"id_produto": 55, "sku": "SKU-IPI-10", "quantidade": 2, "valor_unitario": 100.0}],
        )
        res1 = self._run_emitir_nfe_mock_sefaz(svc1, 501)
        root1 = etree.fromstring(res1["xml"].encode("utf-8"))
        self.assertEqual(Decimal(root1.xpath("//ns:total/ns:ICMSTot/ns:vIPI/text()", namespaces=ns)[0]), Decimal("0.00"))
        self.assertEqual(root1.xpath("//ns:det/ns:imposto/ns:IPI/ns:IPITrib", namespaces=ns), [])

        # 2) Marketplace com ipi_aliquota=10.0 antigo no item mas valor_ipi=0.0 -> força 0.00
        svc2, _, _ = self._build_nfe_test_service_and_fixtures(
            origem_venda="Shopee",
            shopee_order_sn="SP12346",
            regra=regra,
            itens=[{"id_produto": 55, "sku": "SKU-IPI-10", "quantidade": 2, "valor_unitario": 100.0, "ipi_aliquota": 10.0, "valor_ipi": 0.0}],
        )
        res2 = self._run_emitir_nfe_mock_sefaz(svc2, 501)
        root2 = etree.fromstring(res2["xml"].encode("utf-8"))
        self.assertEqual(Decimal(root2.xpath("//ns:total/ns:ICMSTot/ns:vIPI/text()", namespaces=ns)[0]), Decimal("0.00"))
        self.assertEqual(root2.xpath("//ns:det/ns:imposto/ns:IPI/ns:IPITrib", namespaces=ns), [])

        # 3) Marketplace com ipi_aliquota=10.0 E valor_ipi=20.0 explícitos -> respeita cálculo
        svc3, _, _ = self._build_nfe_test_service_and_fixtures(
            origem_venda="Shopee",
            shopee_order_sn="SP12347",
            regra=regra,
            itens=[{"id_produto": 55, "sku": "SKU-IPI-10", "quantidade": 2, "valor_unitario": 100.0, "ipi_aliquota": 10.0, "valor_ipi": 20.0}],
        )
        res3 = self._run_emitir_nfe_mock_sefaz(svc3, 501)
        root3 = etree.fromstring(res3["xml"].encode("utf-8"))
        self.assertEqual(Decimal(root3.xpath("//ns:total/ns:ICMSTot/ns:vIPI/text()", namespaces=ns)[0]), Decimal("22.50"))

        # 4) Pedido não-marketplace (Balcão) preserva comportamento anterior (fallback produto_db.ipi_aliquota=10%)
        svc4, _, _ = self._build_nfe_test_service_and_fixtures(
            origem_venda="Balcão",
            shopee_order_sn=None,
            regra=regra,
            itens=[{"id_produto": 55, "sku": "SKU-IPI-10", "quantidade": 2, "valor_unitario": 100.0}],
        )
        res4 = self._run_emitir_nfe_mock_sefaz(svc4, 501)
        root4 = etree.fromstring(res4["xml"].encode("utf-8"))
        self.assertEqual(Decimal(root4.xpath("//ns:total/ns:ICMSTot/ns:vIPI/text()", namespaces=ns)[0]), Decimal("22.50"))

    def test_nfe_emitir_nfe_importacao_di_respects_zero_ipi_aliquota(self):
        nfe_ns = "http://www.portalfiscal.inf.br/nfe"
        ns = {"ns": nfe_ns}

        proc = MagicMock(spec=models.ProcessoImportacao)
        proc.numero_di = "2601234567"
        proc.data_registro = date(2026, 11, 10)
        proc.local_desembaraco = "PORTO DE PARANAGUA"
        proc.uf_desembaraco = "PR"
        proc.data_desembaraco = date(2026, 11, 15)
        proc.via_transporte = "1"
        proc.valor_afrmm = Decimal("0.00")
        proc.tipo_intermedio = "1"
        proc.cnpj_terceiro = None
        proc.uf_terceiro = None
        proc.codigo_exportador = "EXP01"

        proc_item = MagicMock(spec=models.ProcessoImportacaoItem)
        proc_item.id_produto = 55
        proc_item.n_adicao = 1
        proc_item.n_seq_adic = 1
        proc_item.codigo_fabricante = "FAB01"
        proc_item.cfop = "3102"
        proc_item.bc_ii = Decimal("1000.00")
        proc_item.valor_ii = Decimal("100.00")
        proc_item.valor_iof = Decimal("0.00")
        proc_item.rateio_despesas_aduaneiras = Decimal("0.00")
        proc_item.bc_ipi = Decimal("1100.00")
        proc_item.valor_ipi = Decimal("110.00")
        proc_item.numero_drawback = None
        proc.itens = [proc_item]

        svc, pedido, _ = self._build_nfe_test_service_and_fixtures(
            origem_venda="Importação",
            regra=None,
            tipo_operacao=RegraTipoOperacaoEnum.importacao,
            itens=[{"id_produto": 55, "sku": "SKU-IPI-10", "quantidade": 1, "valor_unitario": 1000.0, "cfop": "3102", "ipi_aliquota": 0}],
        )
        pedido.cliente.estado = "EX"
        pedido.cliente.cpf_cnpj = None
        pedido.cliente.id_estrangeiro = "CN123"
        pedido.cliente.cep = None
        pedido.cliente.codigo_pais = "1600"
        pedido.cliente.pais = "CHINA"
        pedido.valor_frete = Decimal("0.00")
        pedido.total = Decimal("1000.00")
        pedido.processo_importacao = proc

        res = self._run_emitir_nfe_mock_sefaz(svc, 501)
        root = etree.fromstring(res["xml"].encode("utf-8"))
        pipi_nodes = root.xpath("//ns:det/ns:imposto/ns:IPI/ns:IPITrib/ns:pIPI/text()", namespaces=ns)
        self.assertEqual(pipi_nodes, [])

        # Quando ipi_aliquota=None no item de importação DI, deve fazer fallback para produto_db.ipi_aliquota (10.00)
        svc_fb, pedido_fb, _ = self._build_nfe_test_service_and_fixtures(
            origem_venda="Importação",
            regra=None,
            tipo_operacao=RegraTipoOperacaoEnum.importacao,
            itens=[{"id_produto": 55, "sku": "SKU-IPI-10", "quantidade": 1, "valor_unitario": 1000.0, "cfop": "3102", "ipi_aliquota": None}],
        )
        pedido_fb.cliente.estado = "EX"
        pedido_fb.cliente.cpf_cnpj = None
        pedido_fb.cliente.id_estrangeiro = "CN123"
        pedido_fb.cliente.cep = None
        pedido_fb.cliente.codigo_pais = "1600"
        pedido_fb.cliente.pais = "CHINA"
        pedido_fb.valor_frete = Decimal("0.00")
        pedido_fb.total = Decimal("1000.00")
        pedido_fb.processo_importacao = proc

        res_fb = self._run_emitir_nfe_mock_sefaz(svc_fb, 501)
        root_fb = etree.fromstring(res_fb["xml"].encode("utf-8"))
        pipi_fb = root_fb.xpath("//ns:det/ns:imposto/ns:IPI/ns:IPITrib/ns:pIPI/text()", namespaces=ns)
        self.assertEqual(pipi_fb, ["10.00"])

    def test_meli_customer_matches_formatted_cpf_and_excludes_dummy_zeros(self):
        formatted_cust = models.Cadastro(
            id_sequencial=111,
            id_empresa=1,
            cpf_cnpj="113.384.697-11",
            nome_razao="maria formatada",
            fantasia=None,
            tipo_cadastro=CadastroTipoCadastroEnum.cliente,
            tipo_pessoa=CadastroTipoPessoaEnum.fisica,
            cep="85900000",
            situacao=True,
        )
        carrier_no_seq = models.Cadastro(
            id_sequencial=112,
            id_empresa=1,
            cpf_cnpj="00000000000000",
            nome_razao="jadlog express",
            fantasia="jadlog",
            tipo_cadastro=CadastroTipoCadastroEnum.transportadora,
            tipo_pessoa=CadastroTipoPessoaEnum.juridica,
            cep="85900000",
            situacao=True,
        )
        self.db.add_all([formatted_cust, carrier_no_seq])
        self.db.commit()
        # Simula registro legado com id_sequencial=None no banco
        formatted_cust.id_sequencial = None
        carrier_no_seq.id_sequencial = None
        self.db.commit()

        service = MeliService(self.db, id_empresa=1)

        matched = service._find_or_create_customer(
            {"id": 9101, "buyer": {"id": 9101, "first_name": "Maria", "last_name": "Formatada"}},
            {"receiver_address": {"zip_code": "85900000", "city": {"name": "Toledo"}, "state": {"id": "BR-PR"}}},
            billing_info={"doc_type": "CPF", "doc_number": "11338469711"},
        )
        self.assertEqual(matched.id, formatted_cust.id)
        self.assertEqual(matched.nome_razao, "MARIA FORMATADA")
        self.assertIsNotNone(matched.id_sequencial)

        dummy_cpf_cust = service._find_or_create_customer(
            {"id": 9102, "buyer": {"id": 9102, "first_name": "Novo", "last_name": "Comprador"}},
            {"receiver_address": {"zip_code": "85900000", "city": {"name": "Toledo"}, "state": {"id": "BR-PR"}}},
            billing_info={"doc_type": "CPF", "doc_number": "00000000000"},
        )
        self.assertNotEqual(dummy_cpf_cust.id, self.cliente.id)
        self.assertNotEqual(dummy_cpf_cust.id, self.carrier.id)
        self.assertEqual(dummy_cpf_cust.nome_razao, "NOVO COMPRADOR")

        dummy_cnpj_cust = service._find_or_create_customer(
            {"id": 9103, "buyer": {"id": 9103, "first_name": "Empresa", "last_name": "Dummy"}},
            {"receiver_address": {"zip_code": "85900000", "city": {"name": "Toledo"}, "state": {"id": "BR-PR"}}},
            billing_info={"doc_type": "CNPJ", "doc_number": "00000000000000"},
        )
        self.assertNotEqual(dummy_cnpj_cust.id, self.carrier.id)
        self.assertEqual(dummy_cnpj_cust.nome_razao, "EMPRESA DUMMY")

        matched_carrier = service._find_or_create_carrier({"mode": "me1", "carrier_info": "Jadlog Express"})
        self.assertEqual(matched_carrier.id, carrier_no_seq.id)
        self.assertIsNotNone(matched_carrier.id_sequencial)
        self.assertEqual(matched_carrier.nome_razao, "JADLOG EXPRESS")

    def test_meli_pack_merge_updates_total_frete(self):
        service = MeliService(self.db, id_empresa=1)

        def _make_resp(payload, status=200):
            resp = MagicMock()
            resp.status_code = status
            resp.json.return_value = payload
            resp.raise_for_status = MagicMock()
            return resp

        ml_order_1 = {
            "id": 920001,
            "pack_id": 777099,
            "date_created": "2026-12-08T10:00:00.000-03:00",
            "buyer": {"id": 505, "nickname": "PACK_BUYER", "first_name": "Lucas", "last_name": "Lima"},
            "shipping": {"id": 88099, "cost": 25.0},
            "payments": [{"status": "approved", "payment_type_id": "bank_transfer", "payment_method_id": "pix", "transaction_amount": 125.0}],
            "order_items": [{"item": {"id": "MLB1", "title": "Prod", "seller_sku": "SKU-IPI-15"}, "quantity": 1, "unit_price": 100.0}],
        }
        ml_order_2 = {
            "id": 920002,
            "pack_id": 777099,
            "date_created": "2026-12-08T10:01:00.000-03:00",
            "buyer": {"id": 505, "nickname": "PACK_BUYER", "first_name": "Lucas", "last_name": "Lima"},
            "shipping": {"id": 88100, "cost": 15.0},
            "payments": [{"status": "approved", "payment_type_id": "bank_transfer", "payment_method_id": "pix", "transaction_amount": 115.0}],
            "order_items": [{"item": {"id": "MLB1", "title": "Prod", "seller_sku": "SKU-IPI-15"}, "quantity": 1, "unit_price": 100.0}],
        }
        shipment_details_1 = {
            "id": 88099,
            "status": "ready_to_ship",
            "tracking_number": "BR999999",
            "logistic_type": "cross_docking",
            "carrier_info": "Correios",
            "shipping_option": {"cost": 25.0, "name": "Normal"},
            "receiver_address": {
                "street_name": "Rua A",
                "street_number": "10",
                "zip_code": "85900000",
                "city": {"name": "Toledo"},
                "state": {"id": "BR-PR"},
                "neighborhood": {"name": "Centro"},
            },
        }
        shipment_details_2 = {
            **shipment_details_1,
            "id": 88100,
            "shipping_option": {"cost": 15.0, "name": "Normal"},
        }
        billing_info = {"doc_type": "CPF", "doc_number": "11338469711"}

        async def _fake_get(url, *args, **kwargs):
            if url.endswith("/orders/920001"):
                return _make_resp(ml_order_1)
            if url.endswith("/orders/920002"):
                return _make_resp(ml_order_2)
            if "/shipments/88100" in url:
                return _make_resp(shipment_details_2)
            if "/shipments/" in url:
                return _make_resp(shipment_details_1)
            if "/billing_info" in url:
                return _make_resp({"billing_info": billing_info})
            return _make_resp({}, status=404)

        mock_client = AsyncMock()
        mock_client.get.side_effect = _fake_get

        with patch.object(service, "get_client", new=AsyncMock(return_value=mock_client)):
            pedido1 = asyncio.run(service.import_order("920001"))
            self.assertAlmostEqual(float(pedido1.valor_frete), 25.0, places=2)
            self.assertAlmostEqual(float(pedido1.total_frete), 25.0, places=2)

            merged = asyncio.run(service.import_order("920002"))
            self.assertEqual(merged.id, pedido1.id)
            self.assertAlmostEqual(float(merged.valor_frete), 40.0, places=2)
            self.assertAlmostEqual(float(merged.total_frete), 40.0, places=2)

    def test_shopee_customer_matches_formatted_cpf(self):
        formatted_cust = models.Cadastro(
            id_sequencial=None,
            id_empresa=1,
            cpf_cnpj="113.384.697-11",
            nome_razao="joao formatado",
            fantasia=None,
            tipo_cadastro=CadastroTipoCadastroEnum.cliente,
            tipo_pessoa=CadastroTipoPessoaEnum.fisica,
            cep="01000000",
            situacao=True,
        )
        self.db.add(formatted_cust)
        self.db.commit()
        formatted_cust.id_sequencial = None
        self.db.commit()

        service = ShopeeService(self.db, id_empresa=1)
        res = service._find_or_create_customer({
            "buyer_username": "joao_fmt",
            "buyer_cpf_id": "11338469711",
            "recipient_address": {
                "name": "Outro Nome Qualquer",
                "phone": "11999999999",
                "zipcode": "01000-000",
                "state": "SP",
                "city": "São Paulo",
                "full_address": "Rua C, 30",
            },
        })
        self.assertEqual(res.id, formatted_cust.id)
        self.assertEqual(res.nome_razao, "JOAO FORMATADO")
        self.assertEqual(res.fantasia, "JOAO_FMT")
        self.assertIsNotNone(res.id_sequencial)
