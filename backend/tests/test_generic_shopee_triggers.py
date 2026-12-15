import asyncio
import os
import sys
import unittest
from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool


def _make_test_client(app: FastAPI):
    try:
        return TestClient(app)
    except TypeError:
        class _CompatClient:
            def put(self, url, **kwargs):
                async def _call():
                    async with AsyncClient(
                        transport=ASGITransport(app=app), base_url="http://testserver"
                    ) as ac:
                        return await ac.put(url, **kwargs)

                return asyncio.run(_call())

        return _CompatClient()

if os.path.abspath("backend") not in sys.path:
    sys.path.insert(0, os.path.abspath("backend"))

from app.api.dependencies import get_current_active_user
from app.api.v1.endpoints import generic as generic_ep
from app.core.db import models
from app.core.db.database import get_db
from app.core.db.models import PedidoSituacaoEnum


class TestGenericShopeeTriggers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        models.Base.metadata.create_all(bind=cls.engine)
        cls.SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=cls.engine)

        cls.app = FastAPI()
        cls.app.include_router(generic_ep.router, prefix="/api/v1")

    def setUp(self):
        # Limpa tabelas relevantes entre testes
        with self.engine.begin() as conn:
            for table in reversed(models.Base.metadata.sorted_tables):
                conn.execute(table.delete())

        self.db = self.SessionLocal()

        self.empresa = models.Empresa(
            id=1,
            razao="Talatto Teste LTDA",
            fantasia="Talatto",
            cnpj="11222333000144",
            cep="85900-000",
            estado="PR",
        )
        self.db.add(self.empresa)

        self.vendedor = models.Cadastro(
            id=1,
            id_sequencial=1,
            id_empresa=1,
            nome_razao="Vendedor Teste",
            tipo_cadastro=models.CadastroTipoCadastroEnum.vendedor,
        )
        self.db.add(self.vendedor)

        self.shopee_cfg = models.ShopeeConfiguracao(
            id=1,
            id_sequencial=1,
            id_empresa=1,
            partner_id="12345",
            partner_key="secret_key",
            shop_id="99999",
            environment="production",
            access_token="valid_token",
            situacao_pedido_inicial=PedidoSituacaoEnum.orcamento,
            campo_link_rastreio="intelipost_tracking_url",
            regras_atualizacao_status=[
                {
                    "coluna_pedido": "status_intelipost",
                    "valor_coluna": "Despachado",
                    "status_shopee": "SHIPPED",
                }
            ],
        )
        self.db.add(self.shopee_cfg)

        self.pedido = models.Pedido(
            id=1,
            id_sequencial=1,
            id_empresa=1,
            id_vendedor=1,
            origem_venda="Shopee",
            situacao=PedidoSituacaoEnum.faturamento,
            status_intelipost="Pronto",
            shopee_order_sn="241012DCXHJUIKJ",
            shopee_order_status="READY_TO_SHIP",
            rastreio_enviado=False,
        )
        self.db.add(self.pedido)
        self.db.commit()

        self.app.dependency_overrides[get_db] = self._override_get_db
        self.app.dependency_overrides[get_current_active_user] = lambda: SimpleNamespace(
            id=1,
            id_empresa=1,
            perfil="admin",
            permissoes={},
        )
        self.client = _make_test_client(self.app)

    def tearDown(self):
        self.app.dependency_overrides.clear()
        self.db.close()

    def _override_get_db(self):
        db = self.SessionLocal()
        try:
            yield db
        finally:
            db.close()

    def _fetch_pedido(self, id_seq=1):
        with self.SessionLocal() as verify_db:
            return (
                verify_db.query(models.Pedido)
                .filter(
                    models.Pedido.id_empresa == 1,
                    models.Pedido.id_sequencial == id_seq,
                )
                .first()
            )

    def test_manual_shopee_status_failure_returns_400_and_keeps_old_status(self):
        with patch(
            "app.core.service.shopee_service.ShopeeService.update_shopee_order_status",
            return_value={"success": False, "status": "error", "message": "Erro na API"},
        ) as mock_upd:
            resp = self.client.put(
                "/api/v1/generic/pedidos/1",
                json={"shopee_order_status": "SHIPPED"},
            )

        self.assertEqual(resp.status_code, 400, resp.text)
        detail = resp.json().get("detail", "")
        self.assertTrue(detail.startswith("Erro ao alterar status na Shopee: "), detail)
        self.assertIn("Erro na API", detail)
        mock_upd.assert_called_once()
        self.assertEqual(mock_upd.call_args.kwargs.get("target_status"), "SHIPPED")
        self.assertTrue(mock_upd.call_args.kwargs.get("is_manual"))

        persisted = self._fetch_pedido(1)
        self.assertEqual(persisted.shopee_order_status, "READY_TO_SHIP")

    def test_manual_shopee_status_success_syncs_validated_data_and_persists(self):
        def _mutate_order(self_svc, pedido, target_status=None, is_manual=False):
            pedido.shopee_order_status = "PROCESSED"
            pedido.shopee_tracking_number = "BR123"
            pedido.shopee_shipping_carrier = "Shopee Xpress"
            pedido.data_despacho = date(2026, 12, 15)
            return {
                "success": True,
                "status": "success",
                "message": "OK",
                "shopee_order_status": "PROCESSED",
            }

        with patch(
            "app.core.service.shopee_service.ShopeeService.update_shopee_order_status",
            autospec=True,
            side_effect=_mutate_order,
        ):
            resp = self.client.put(
                "/api/v1/generic/pedidos/1",
                json={
                    "shopee_order_status": "SHIPPED",
                    "shopee_tracking_number": None,
                    "data_despacho": None,
                },
            )

        self.assertEqual(resp.status_code, 200, resp.text)
        persisted = self._fetch_pedido(1)
        self.assertEqual(persisted.shopee_order_status, "PROCESSED")
        self.assertEqual(persisted.shopee_tracking_number, "BR123")
        self.assertEqual(persisted.shopee_shipping_carrier, "Shopee Xpress")
        self.assertEqual(persisted.data_despacho, date(2026, 12, 15))

    def test_auto_trigger_ssl_info_does_not_wipe_erp_entregue_dates(self):
        with patch(
            "app.core.service.shopee_service.ShopeeService.update_shopee_order_status",
            return_value={"success": False, "status": "info", "message": "Logística integrada"},
        ) as mock_upd:
            resp = self.client.put(
                "/api/v1/generic/pedidos/1",
                json={"situacao": "Entregue"},
            )

        self.assertEqual(resp.status_code, 200, resp.text)
        mock_upd.assert_called_once()
        self.assertFalse(mock_upd.call_args.kwargs.get("is_manual", True))
        self.assertNotIn("X-Shopee-Sync-Warning", resp.headers)

        persisted = self._fetch_pedido(1)
        self.assertEqual(persisted.situacao, PedidoSituacaoEnum.entregue)
        self.assertIsNotNone(persisted.data_entrega)
        self.assertIsNotNone(persisted.data_finalizacao)

    def test_auto_trigger_warning_restores_status_and_sets_warning_header(self):
        def _fail_with_mutation(self_svc, pedido, target_status=None, is_manual=False):
            pedido.shopee_order_status = "SHIPPED"
            return {"success": False, "status": "warning", "message": "Falha despacho"}

        with patch(
            "app.core.service.shopee_service.ShopeeService.update_shopee_order_status",
            autospec=True,
            side_effect=_fail_with_mutation,
        ) as mock_upd:
            resp = self.client.put(
                "/api/v1/generic/pedidos/1",
                json={"status_intelipost": "Despachado"},
            )

        self.assertEqual(resp.status_code, 200, resp.text)
        mock_upd.assert_called_once()
        self.assertIn("Falha despacho", resp.headers.get("X-Shopee-Sync-Warning", ""))
        self.assertIn("X-Shopee-Sync-Warning", resp.headers.get("Access-Control-Expose-Headers", ""))

        persisted = self._fetch_pedido(1)
        self.assertEqual(persisted.shopee_order_status, "READY_TO_SHIP")
        self.assertEqual(persisted.status_intelipost, "Despachado")

    def test_batch_update_shopee_rule_column_and_warning_propagation(self):
        pedido_local = models.Pedido(
            id=2,
            id_sequencial=2,
            id_empresa=1,
            id_vendedor=1,
            origem_venda="Balcão",
            situacao=PedidoSituacaoEnum.faturamento,
            status_intelipost="Pronto",
            shopee_order_sn=None,
            shopee_order_status=None,
            rastreio_enviado=False,
        )
        self.db.add(pedido_local)
        self.db.commit()

        # Cenário 1: alteração de coluna customizada de regra (status_intelipost) com falha warning
        def _batch_fail(self_svc, pedido, target_status=None, is_manual=False):
            pedido.shopee_order_status = "SHIPPED"
            return {"success": False, "status": "warning", "message": "Falha em lote"}

        with patch(
            "app.core.service.shopee_service.ShopeeService.update_shopee_order_status",
            autospec=True,
            side_effect=_batch_fail,
        ) as mock_upd:
            resp = self.client.put(
                "/api/v1/generic/pedidos/batch-update",
                json={"ids": [1, 2], "item_data": {"status_intelipost": "Despachado"}},
            )

        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertEqual(mock_upd.call_count, 1)
        self.assertIn("shopee_sync_warnings", body)
        self.assertTrue(any("Falha em lote" in w for w in body["shopee_sync_warnings"]))

        persisted_1 = self._fetch_pedido(1)
        self.assertEqual(persisted_1.shopee_order_status, "READY_TO_SHIP")
        self.assertEqual(persisted_1.status_intelipost, "Despachado")

        # Cenário 2: alteração de campo_link_rastreio dispara send_shopee_tracking_link apenas para pedido Shopee com rastreio_enviado=False
        with patch(
            "app.core.service.shopee_service.ShopeeService.send_shopee_tracking_link",
            autospec=True,
            return_value={"success": True, "status": "success", "message": "Rastreio enviado"},
        ) as mock_track:
            resp_track = self.client.put(
                "/api/v1/generic/pedidos/batch-update",
                json={
                    "ids": [1, 2],
                    "item_data": {"intelipost_tracking_url": "https://rastreio.test/BR999"},
                },
            )

        self.assertEqual(resp_track.status_code, 200, resp_track.text)
        self.assertEqual(mock_track.call_count, 1)
        self.assertEqual(
            mock_track.call_args.kwargs.get("tracking_url"),
            "https://rastreio.test/BR999",
        )
        self.assertNotIn("shopee_sync_warnings", resp_track.json())

    def test_manual_shopee_status_success_preserves_old_status_when_service_keeps_it(self):
        with patch(
            "app.core.service.shopee_service.ShopeeService.update_shopee_order_status",
            return_value={"success": True, "status": "skipped", "message": "Mantido"},
        ) as mock_upd:
            resp = self.client.put(
                "/api/v1/generic/pedidos/1",
                json={"shopee_order_status": "SHIPPED"},
            )

        self.assertEqual(resp.status_code, 200, resp.text)
        mock_upd.assert_called_once()
        persisted = self._fetch_pedido(1)
        self.assertEqual(persisted.shopee_order_status, "READY_TO_SHIP")

    def test_batch_update_shopee_exception_restores_snapshot_and_warns(self):
        def _mutate_commit_and_raise(self_svc, pedido, target_status=None, is_manual=False):
            pedido.shopee_order_status = "SHIPPED"
            pedido.data_despacho = date(2026, 12, 15)
            self_svc.db.commit()
            raise RuntimeError("Shopee crash")

        with patch(
            "app.core.service.shopee_service.ShopeeService.update_shopee_order_status",
            autospec=True,
            side_effect=_mutate_commit_and_raise,
        ):
            resp = self.client.put(
                "/api/v1/generic/pedidos/batch-update",
                json={"ids": [1], "item_data": {"status_intelipost": "Despachado"}},
            )

        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertIn("shopee_sync_warnings", body)
        self.assertTrue(any("Shopee crash" in w for w in body["shopee_sync_warnings"]))

        persisted = self._fetch_pedido(1)
        self.assertEqual(persisted.shopee_order_status, "READY_TO_SHIP")
        self.assertIsNone(persisted.data_despacho)


if __name__ == "__main__":
    unittest.main()
