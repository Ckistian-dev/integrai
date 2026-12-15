import asyncio
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.db import models
from app.core.service.meli_service import MeliService


def _make_sqlite_session():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    models.MeliConfiguracao.__table__.create(bind=engine)
    models.MeliCredentials.__table__.create(bind=engine)
    models.Cadastro.__table__.create(bind=engine)
    models.Produto.__table__.create(bind=engine)
    models.Pedido.__table__.create(bind=engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    session.add(models.MeliConfiguracao(id_empresa=1))
    session.commit()
    return session


class TestMeliDeliveryAddress(unittest.TestCase):
    def setUp(self):
        self.db = _make_sqlite_session()
        self.service = MeliService(self.db, id_empresa=1)

    def tearDown(self):
        self.db.close()

    def test_masked_receiver_address_does_not_save_xxxxxxx(self):
        """Campos mascarados como XXXXXXX pelo ML não devem ser salvos literalmente."""
        shipment_details = {
            "id": 48619952583,
            "status": "pending",
            "receiver_address": {
                "street_name": "XXXXXXX",
                "street_number": "XXXXXXX",
                "comment": "XXXXXXX",
                "zip_code": None,
                "city": {"name": "Lauro de Freitas"},
                "state": {"id": "BR-BA"},
                "country": {"id": "BR"},
                "neighborhood": {"name": "Portão"},
            },
        }
        ml_order = {
            "id": 2000016238689539,
            "buyer": {"id": 999, "nickname": "RAPHAELMFFP", "first_name": "Raphael", "last_name": "Fracassi"},
        }
        billing_info = {"doc_type": "CPF", "doc_number": "82969060582"}

        cliente = self.service._find_or_create_customer(ml_order, shipment_details, billing_info)
        addr = self.service._extract_delivery_address(shipment_details, billing_info)

        self.assertEqual(cliente.logradouro, "")
        self.assertEqual(cliente.numero, "")
        self.assertEqual(cliente.complemento, "")
        self.assertEqual(cliente.cep, "")
        self.assertEqual(cliente.cidade, "Lauro de Freitas")
        self.assertEqual(cliente.estado, models.EstadoEnum.BA)
        self.assertEqual(cliente.bairro, "Portão")

        self.assertEqual(addr["logradouro"], "")
        self.assertEqual(addr["numero"], "")
        self.assertEqual(addr["complemento"], "")
        self.assertEqual(addr["cep"], "")
        self.assertEqual(addr["cidade"], "Lauro de Freitas")
        self.assertEqual(addr["estado"], models.EstadoEnum.BA)
        self.assertEqual(addr["bairro"], "Portão")

    def test_masked_receiver_address_falls_back_to_billing_info(self):
        """Quando receiver_address vem mascarado, deve usar endereço do billing_info como fallback."""
        shipment_details = {
            "id": 48619952583,
            "status": "pending",
            "receiver_address": {
                "street_name": "XXXXXXX",
                "street_number": "XXXXXXX",
                "comment": "XXXXXXX",
                "zip_code": None,
                "city": {"name": "Lauro de Freitas"},
                "state": {"id": "BR-BA"},
                "country": {"id": "BR"},
                "neighborhood": {"name": "Portão"},
            },
        }
        billing_info = {
            "doc_type": "CPF",
            "doc_number": "82969060582",
            "additional_info": [
                {"type": "FIRST_NAME", "value": "Raphael"},
                {"type": "LAST_NAME", "value": "Fracassi"},
                {"type": "STREET_NAME", "value": "Avenida Santos Dumont"},
                {"type": "STREET_NUMBER", "value": "6277"},
                {"type": "COMMENT", "value": "Quadra c lote 9"},
                {"type": "ZIP_CODE", "value": "42712-901"},
                {"type": "NEIGHBORHOOD", "value": "Portão"},
                {"type": "CITY_NAME", "value": "Lauro de Freitas"},
                {"type": "STATE_NAME", "value": "BA"},
            ],
        }

        addr = self.service._extract_delivery_address(shipment_details, billing_info)

        self.assertEqual(addr["logradouro"], "Avenida Santos Dumont")
        self.assertEqual(addr["numero"], "6277")
        self.assertEqual(addr["complemento"], "Quadra c lote 9")
        self.assertEqual(addr["cep"], "42712901")
        self.assertEqual(addr["cidade"], "Lauro de Freitas")
        self.assertEqual(addr["estado"], models.EstadoEnum.BA)
        self.assertEqual(addr["bairro"], "Portão")

    def test_none_subdicts_do_not_raise_attribute_error(self):
        """Sub-objetos explícitos como None no JSON do ML não devem lançar AttributeError."""
        shipment_details = {
            "receiver_address": {
                "street_name": "Rua Teste",
                "street_number": "10",
                "zip_code": "01001000",
                "city": None,
                "neighborhood": None,
                "state": None,
                "country": None,
            }
        }
        addr = self.service._extract_delivery_address(shipment_details)
        self.assertEqual(addr["logradouro"], "Rua Teste")
        self.assertEqual(addr["numero"], "10")
        self.assertEqual(addr["cep"], "01001000")
        self.assertEqual(addr["cidade"], "")
        self.assertEqual(addr["bairro"], "")
        self.assertIsNone(addr["estado"])

    def test_webhook_shipments_updates_masked_or_empty_pedido_address(self):
        """Webhook de shipments deve preencher endereço do pedido quando ele estava vazio ou XXXXXXX."""
        cliente = models.Cadastro(
            id_empresa=1,
            id_sequencial=1,
            cpf_cnpj="82969060582",
            nome_razao="RAPHAEL FRACASSI",
            tipo_pessoa=models.CadastroTipoPessoaEnum.fisica,
            tipo_cadastro=models.CadastroTipoCadastroEnum.cliente,
            cep="",
            logradouro="XXXXXXX",
            numero="XXXXXXX",
            complemento="XXXXXXX",
            cidade="Lauro de Freitas",
            estado=models.EstadoEnum.BA,
            bairro="Portão",
            situacao=True,
        )
        self.db.add(cliente)
        self.db.flush()

        pedido = models.Pedido(
            id_empresa=1,
            id_sequencial=10,
            id_cliente=cliente.id_sequencial,
            meli_order_id="2000016238689539",
            meli_shipment_id="48619952583",
            endereco_cep="",
            endereco_logradouro="XXXXXXX",
            endereco_numero="XXXXXXX",
            endereco_complemento="XXXXXXX",
            endereco_cidade="Lauro de Freitas",
            endereco_estado=models.EstadoEnum.BA,
            endereco_bairro="Portão",
            meli_historico=[],
        )
        self.db.add(pedido)
        self.db.commit()

        mock_client = AsyncMock()
        mock_ship_resp = MagicMock()
        mock_ship_resp.status_code = 200
        mock_ship_resp.json.return_value = {
            "id": 48619952583,
            "order_id": 2000016238689539,
            "status": "ready_to_ship",
            "substatus": "ready_to_print",
            "logistic_type": "xd_drop_off",
            "receiver_address": {
                "street_name": "Avenida Santos Dumont",
                "street_number": "6277",
                "comment": "Quadra c lote 9 Referencia: lote C-09",
                "zip_code": "42712901",
                "city": {"name": "Lauro de Freitas"},
                "state": {"id": "BR-BA"},
                "country": {"id": "BR"},
                "neighborhood": {"name": "Portão"},
            },
        }
        mock_client.get.return_value = mock_ship_resp
        mock_client.aclose = AsyncMock()

        with patch.object(self.service, "get_client", new_callable=AsyncMock, return_value=mock_client):
            res = asyncio.run(
                self.service.process_meli_webhook(
                    topic="shipments",
                    resource="/shipments/48619952583",
                    user_id_ml=1017205802,
                )
            )

        self.assertEqual(res["status"], "success")
        self.db.refresh(pedido)
        self.db.refresh(cliente)

        self.assertEqual(pedido.endereco_cep, "42712901")
        self.assertEqual(pedido.endereco_logradouro, "Avenida Santos Dumont")
        self.assertEqual(pedido.endereco_numero, "6277")
        self.assertEqual(pedido.endereco_complemento, "Quadra c lote 9 Referencia: lote C-09")
        self.assertEqual(pedido.endereco_cidade, "Lauro de Freitas")
        self.assertEqual(pedido.endereco_estado, models.EstadoEnum.BA)
        self.assertEqual(pedido.endereco_bairro, "Portão")

        self.assertEqual(cliente.cep, "42712901")
        self.assertEqual(cliente.logradouro, "Avenida Santos Dumont")
        self.assertEqual(cliente.numero, "6277")
        self.assertEqual(cliente.complemento, "Quadra c lote 9 Referencia: lote C-09")

    def test_extract_delivery_address_supports_full_state_name_string_city_and_empty_receiver_address(self):
        """Empty receiver_address dict must fall back to destination.shipping_address, string city/neighborhood, and full state names in billing_info."""
        shipment_details = {
            "receiver_address": {},
            "destination": {
                "shipping_address": {
                    "street_name": "Rua das Samambaias",
                    "street_number": "1 Q7",
                    "comment": "Casa de esquina",
                    "zip_code": "64900-000",
                    "city": "Bom Jesus",
                    "neighborhood": "Cidade Jardim",
                    "state": None,
                    "country": {"id": "BR"},
                }
            },
        }
        billing_info = {
            "additional_info": [
                {"type": "STATE_NAME", "value": "Piauí"},
            ]
        }

        addr = self.service._extract_delivery_address(shipment_details, billing_info)

        self.assertEqual(addr["cep"], "64900000")
        self.assertEqual(addr["logradouro"], "Rua das Samambaias")
        self.assertEqual(addr["numero"], "1 Q7")
        self.assertEqual(addr["complemento"], "Casa de esquina")
        self.assertEqual(addr["cidade"], "Bom Jesus")
        self.assertEqual(addr["bairro"], "Cidade Jardim")
        self.assertEqual(addr["estado"], models.EstadoEnum.PI)

    def test_extract_delivery_address_falls_back_to_address_line_and_viacep(self):
        """When street_name is masked/empty, extract from address_line or ViaCEP for valid 8-digit CEP."""
        shipment_with_line = {
            "receiver_address": {
                "street_name": "XXXXXXX",
                "street_number": "",
                "address_line": "Rua das Flores, 45",
                "zip_code": "01001000",
                "city": {"name": "São Paulo"},
                "state": {"id": "BR-SP"},
                "country": {"id": "BR"},
                "neighborhood": {"name": "Sé"},
            }
        }
        with patch("app.core.service.meli_service.requests.get") as mock_get:
            addr_line = self.service._extract_delivery_address(shipment_with_line)
        mock_get.assert_not_called()
        self.assertEqual(addr_line["logradouro"], "Rua das Flores")
        self.assertEqual(addr_line["numero"], "45")

        shipment_viacep = {
            "receiver_address": {
                "street_name": "XXXXXXX",
                "street_number": "100",
                "zip_code": "01001-000",
                "city": None,
                "neighborhood": None,
                "state": None,
            }
        }
        viacep_resp = MagicMock(status_code=200)
        viacep_resp.json.return_value = {
            "cep": "01001-000",
            "logradouro": "Praça da Sé",
            "bairro": "Sé",
            "localidade": "São Paulo",
            "uf": "SP",
        }
        with patch("app.core.service.meli_service.requests.get", return_value=viacep_resp):
            addr_vc = self.service._extract_delivery_address(shipment_viacep)
        self.assertEqual(addr_vc["logradouro"], "Praça da Sé")
        self.assertEqual(addr_vc["bairro"], "Sé")
        self.assertEqual(addr_vc["cidade"], "São Paulo")
        self.assertEqual(addr_vc["estado"], models.EstadoEnum.SP)

    def test_import_order_pack_unification_and_missing_doc_and_customer_fallback(self):
        """import_order must: (1) not crash when buyer has no doc_number, (2) sync missing address on pack unification, (3) fall back to buyer.billing_info and existing customer address."""
        prod = models.Produto(
            id_empresa=1,
            id_sequencial=10,
            sku="SKU-ML-ADDR",
            descricao="Produto ML",
            unidade=models.ProdutoUnidadeEnum.un,
            tipo_produto=models.ProdutoTipoEnum.mercadoria_revenda,
            preco=100.0,
            custo=50.0,
            situacao=True,
            origem=models.ProdutoOrigemEnum.nacional,
        )
        self.db.add(prod)
        self.db.commit()

        def _make_resp(payload, status=200):
            resp = MagicMock()
            resp.status_code = status
            resp.json.return_value = payload
            resp.raise_for_status = MagicMock()
            return resp

        # Order 1 in pack: no doc_number, masked receiver_address, no /billing_info, only buyer.billing_info partial
        ml_order_1 = {
            "id": 910001,
            "pack_id": 777001,
            "date_created": "2026-12-08T10:00:00Z",
            "buyer": {
                "id": 555001,
                "nickname": "COMPRADOR_ML",
                "first_name": "João",
                "last_name": "Silva",
            },
            "shipping": {"id": 881001, "cost": 15.0},
            "payments": [{"payment_type_id": "credit_card", "payment_method_id": "visa"}],
            "order_items": [{"item": {"id": "MLB1", "title": "Produto ML", "seller_sku": "SKU-ML-ADDR"}, "quantity": 1, "unit_price": 100.0}],
        }
        ship_1 = {
            "id": 881001,
            "status": "pending",
            "receiver_address": {
                "street_name": "XXXXXXX",
                "street_number": "XXXXXXX",
                "zip_code": None,
                "city": {"name": "Bom Jesus"},
                "state": {"id": "BR-PI"},
                "country": {"id": "BR"},
                "neighborhood": None,
            },
        }
        # Order 2 in same pack: brings full unmasked address
        ml_order_2 = {
            "id": 910002,
            "pack_id": 777001,
            "date_created": "2026-12-08T10:01:00Z",
            "buyer": {
                "id": 555001,
                "nickname": "COMPRADOR_ML",
                "first_name": "João",
                "last_name": "Silva",
            },
            "shipping": {"id": 881002, "cost": 0.0},
            "payments": [{"payment_type_id": "credit_card", "payment_method_id": "visa"}],
            "order_items": [{"item": {"id": "MLB1", "title": "Produto ML", "seller_sku": "SKU-ML-ADDR"}, "quantity": 1, "unit_price": 100.0}],
        }
        ship_2 = {
            "id": 881002,
            "status": "ready_to_ship",
            "receiver_address": {
                "street_name": "Rua das Samambaias",
                "street_number": "1 Q7",
                "comment": "Casa de esquina",
                "zip_code": "64900-000",
                "city": {"name": "Bom Jesus"},
                "state": {"id": "BR-PI"},
                "country": {"id": "BR"},
                "neighborhood": {"name": "Cidade Jardim"},
            },
        }

        async def _fake_get(url, *args, **kwargs):
            if url.endswith("/orders/910001"):
                return _make_resp(ml_order_1)
            if url.endswith("/orders/910002"):
                return _make_resp(ml_order_2)
            if url.endswith("/shipments/881001"):
                return _make_resp(ship_1)
            if url.endswith("/shipments/881002"):
                return _make_resp(ship_2)
            if "/billing_info" in url:
                return _make_resp({}, status=404)
            return _make_resp({}, status=404)

        mock_client = AsyncMock()
        mock_client.get.side_effect = _fake_get
        mock_client.aclose = AsyncMock()

        with patch.object(self.service, "get_client", new=AsyncMock(return_value=mock_client)):
            pedido_1 = asyncio.run(self.service.import_order("910001"))
            self.assertEqual(pedido_1.endereco_cidade, "Bom Jesus")

            merged = asyncio.run(self.service.import_order("910002"))
            self.assertEqual(merged.id, pedido_1.id)
            self.assertEqual(merged.endereco_cep, "64900000")
            self.assertEqual(merged.endereco_logradouro, "Rua das Samambaias")
            self.assertEqual(merged.endereco_numero, "1 Q7")
            self.assertEqual(merged.endereco_bairro, "Cidade Jardim")
            self.assertEqual(merged.endereco_complemento, "Casa de esquina")
            self.assertEqual(merged.endereco_estado, models.EstadoEnum.PI)

        # Order 3 for the same customer (now with complete address in DB), masked shipment with matching CEP
        ml_order_3 = {
            "id": 910003,
            "date_created": "2026-12-08T11:00:00Z",
            "buyer": {
                "id": 555001,
                "nickname": "COMPRADOR_ML",
                "first_name": "João",
                "last_name": "Silva",
            },
            "shipping": {"id": 881003, "cost": 10.0},
            "payments": [{"payment_type_id": "pix", "payment_method_id": "pix"}],
            "order_items": [{"item": {"id": "MLB1", "title": "Produto ML", "seller_sku": "SKU-ML-ADDR"}, "quantity": 1, "unit_price": 100.0}],
        }
        ship_3 = {
            "id": 881003,
            "status": "pending",
            "receiver_address": {
                "street_name": "XXXXXXX",
                "street_number": "1 Q7",
                "comment": "Casa de esquina",
                "zip_code": "64900-000",
                "city": {"name": "Bom Jesus"},
                "state": {"id": "BR-PI"},
                "country": {"id": "BR"},
                "neighborhood": None,
            },
        }
        async def _fake_get_3(url, *args, **kwargs):
            if url.endswith("/orders/910003"):
                return _make_resp(ml_order_3)
            if url.endswith("/shipments/881003"):
                return _make_resp(ship_3)
            return _make_resp({}, status=404)

        mock_client_3 = AsyncMock()
        mock_client_3.get.side_effect = _fake_get_3
        mock_client_3.aclose = AsyncMock()

        viacep_unico = MagicMock(status_code=200)
        viacep_unico.json.return_value = {"cep": "64900-000", "logradouro": "", "bairro": "", "localidade": "Bom Jesus", "uf": "PI"}

        with patch.object(self.service, "get_client", new=AsyncMock(return_value=mock_client_3)), \
             patch("app.core.service.meli_service.requests.get", return_value=viacep_unico):
            pedido_3 = asyncio.run(self.service.import_order("910003"))

        self.assertEqual(pedido_3.endereco_cep, "64900000")
        self.assertEqual(pedido_3.endereco_logradouro, "Rua das Samambaias")
        self.assertEqual(pedido_3.endereco_bairro, "Cidade Jardim")


if __name__ == "__main__":
    unittest.main()
