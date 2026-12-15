import asyncio
import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.dependencies import get_current_active_user
from app.core.db import models
from app.core.db.database import Base, get_db
from app.core.service.shopee_service import ShopeeService


class TestShopeeBatchAndReconciliation(unittest.IsolatedAsyncioTestCase):
    def _create_in_memory_db(self):
        engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(engine)
        SessionTesting = sessionmaker(bind=engine)
        return SessionTesting()

    def test_get_shopee_orders_details_batch_chunks_50_orders(self):
        mock_db = MagicMock()
        mock_config = MagicMock(spec=models.ShopeeConfiguracao)
        mock_config.id_empresa = 1
        mock_config.partner_id = "12345"
        mock_config.partner_key = "partner-secret"
        mock_config.shop_id = "99999"
        mock_config.access_token = "valid-access-token"
        mock_config.token_expires_at = datetime(2030, 1, 1, tzinfo=timezone.utc)
        mock_config.environment = "production"
        mock_db.query.return_value.filter.return_value.first.return_value = mock_config

        service = ShopeeService(mock_db, id_empresa=1)
        order_sns = [f"261215ORD{i:03d}" for i in range(60)]

        def fake_request(method, url, **kwargs):
            params = kwargs.get("params") or {}
            chunk_sns = [s for s in str(params.get("order_sn_list", "")).split(",") if s]
            resp = MagicMock()
            resp.status_code = 200
            resp.json.return_value = {
                "error": "",
                "response": {
                    "order_list": [
                        {
                            "order_sn": sn,
                            "order_status": "SHIPPED",
                            "tracking_number": f"BR{sn}",
                            "shipping_carrier": "Shopee Xpress",
                        }
                        for sn in chunk_sns
                    ]
                },
            }
            return resp

        with patch.object(service, "_request_with_retry", side_effect=fake_request) as mock_req:
            result = service.get_shopee_orders_details_batch(order_sns)

        self.assertEqual(mock_req.call_count, 2)
        first_call = mock_req.call_args_list[0]
        second_call = mock_req.call_args_list[1]
        self.assertEqual(first_call.args[0], "GET")
        self.assertTrue(first_call.args[1].endswith("/api/v2/order/get_order_detail"))
        first_chunk = first_call.kwargs["params"]["order_sn_list"].split(",")
        second_chunk = second_call.kwargs["params"]["order_sn_list"].split(",")
        self.assertEqual(len(first_chunk), 50)
        self.assertEqual(len(second_chunk), 10)
        self.assertEqual(len(result), 60)
        self.assertEqual(result["261215ORD000"]["order_status"], "SHIPPED")
        self.assertEqual(result["261215ORD059"]["tracking_number"], "BR261215ORD059")

    async def test_reconciliar_pedidos_shopee_em_aberto_updates_status_and_preserves_situacao(self):
        from app.api.v1.endpoints.shopee import (
            _SHOPEE_LAST_POLLED_AT,
            reconciliar_pedidos_shopee_em_aberto,
        )

        _SHOPEE_LAST_POLLED_AT.clear()
        db = self._create_in_memory_db()
        try:
            db.add(
                models.Empresa(
                    id=1,
                    razao="Empresa 1",
                    fantasia="Empresa 1",
                    cnpj="11111111000101",
                    cep="01001-000",
                    estado=models.EstadoEnum.SP,
                )
            )
            db.add(
                models.ShopeeConfiguracao(
                    id_empresa=1,
                    partner_id="12345",
                    partner_key="secret",
                    shop_id="99999",
                    access_token="token-valido",
                    token_expires_at=datetime(2030, 1, 1, tzinfo=timezone.utc),
                )
            )
            ped_ready = models.Pedido(
                id=1,
                id_sequencial=1,
                id_empresa=1,
                shopee_order_sn="ORD_READY",
                shopee_order_status="READY_TO_SHIP",
                situacao=models.PedidoSituacaoEnum.faturamento,
                shopee_historico=[],
            )
            ped_shipped = models.Pedido(
                id=2,
                id_sequencial=2,
                id_empresa=1,
                shopee_order_sn="ORD_SHIPPED",
                shopee_order_status="SHIPPED",
                situacao=models.PedidoSituacaoEnum.despachado,
                shopee_historico=[],
            )
            ped_completed = models.Pedido(
                id=3,
                id_sequencial=3,
                id_empresa=1,
                shopee_order_sn="ORD_COMPLETED",
                shopee_order_status="COMPLETED",
                situacao=models.PedidoSituacaoEnum.entregue,
                shopee_historico=[],
            )
            db.add_all([ped_ready, ped_shipped, ped_completed])
            db.commit()

            captured_order_sns = []

            def fake_batch(self_svc, order_sns):
                captured_order_sns.extend(order_sns)
                return {
                    "ORD_READY": {
                        "order_sn": "ORD_READY",
                        "order_status": "SHIPPED",
                        "tracking_number": "BR_TRACK_1",
                        "shipping_carrier": "Shopee Xpress",
                    },
                    "ORD_SHIPPED": {
                        "order_sn": "ORD_SHIPPED",
                        "order_status": "COMPLETED",
                        "tracking_number": "BR_TRACK_2",
                        "shipping_carrier": "Correios",
                    },
                }

            with patch.object(ShopeeService, "get_shopee_orders_details_batch", fake_batch):
                res = await reconciliar_pedidos_shopee_em_aberto(db, id_empresa=1, limit=50)

            self.assertEqual(set(captured_order_sns), {"ORD_READY", "ORD_SHIPPED"})
            self.assertNotIn("ORD_COMPLETED", captured_order_sns)
            self.assertEqual(res["consultados"], 2)
            self.assertEqual(res["atualizados"], 2)

            db.refresh(ped_ready)
            db.refresh(ped_shipped)
            db.refresh(ped_completed)

            self.assertEqual(ped_ready.shopee_order_status, "SHIPPED")
            self.assertEqual(ped_ready.shopee_tracking_number, "BR_TRACK_1")
            self.assertEqual(ped_ready.shopee_shipping_carrier, "Shopee Xpress")
            self.assertIsNotNone(ped_ready.data_despacho)
            self.assertEqual(ped_ready.situacao, models.PedidoSituacaoEnum.faturamento)
            self.assertEqual(ped_ready.shopee_historico[-1]["origem"], "polling_shopee")

            self.assertEqual(ped_shipped.shopee_order_status, "COMPLETED")
            self.assertEqual(ped_shipped.shopee_tracking_number, "BR_TRACK_2")
            self.assertEqual(ped_shipped.shopee_shipping_carrier, "Correios")
            self.assertIsNotNone(ped_shipped.data_despacho)
            self.assertIsNotNone(ped_shipped.data_entrega)
            self.assertIsNotNone(ped_shipped.data_finalizacao)
            self.assertEqual(ped_shipped.situacao, models.PedidoSituacaoEnum.despachado)
            self.assertEqual(ped_shipped.shopee_historico[-1]["origem"], "polling_shopee")

            self.assertEqual(ped_completed.situacao, models.PedidoSituacaoEnum.entregue)
        finally:
            db.close()

    async def test_reconciliar_skips_incomplete_configs_in_global_mode(self):
        from app.api.v1.endpoints.shopee import (
            _SHOPEE_LAST_POLLED_AT,
            reconciliar_pedidos_shopee_em_aberto,
        )

        _SHOPEE_LAST_POLLED_AT.clear()
        db = self._create_in_memory_db()
        try:
            db.add_all(
                [
                    models.Empresa(
                        id=1,
                        razao="Emp Completa",
                        fantasia="Emp Completa",
                        cnpj="11111111000101",
                        cep="01001-000",
                        estado=models.EstadoEnum.SP,
                    ),
                    models.Empresa(
                        id=2,
                        razao="Emp Sem Token",
                        fantasia="Emp Sem Token",
                        cnpj="22222222000102",
                        cep="01001-000",
                        estado=models.EstadoEnum.SP,
                    ),
                    models.Empresa(
                        id=3,
                        razao="Emp Sem Shop",
                        fantasia="Emp Sem Shop",
                        cnpj="33333333000103",
                        cep="01001-000",
                        estado=models.EstadoEnum.SP,
                    ),
                    models.Empresa(
                        id=4,
                        razao="Emp Token Vazio",
                        fantasia="Emp Token Vazio",
                        cnpj="44444444000104",
                        cep="01001-000",
                        estado=models.EstadoEnum.SP,
                    ),
                ]
            )
            db.add_all(
                [
                    models.ShopeeConfiguracao(
                        id_empresa=1,
                        partner_id="1001",
                        partner_key="key-1",
                        shop_id="shop-1",
                        access_token="valid-token-1",
                        token_expires_at=datetime(2030, 1, 1, tzinfo=timezone.utc),
                    ),
                    models.ShopeeConfiguracao(
                        id_empresa=2,
                        partner_id="1002",
                        partner_key="key-2",
                        shop_id="shop-2",
                        access_token=None,
                    ),
                    models.ShopeeConfiguracao(
                        id_empresa=3,
                        partner_id="1003",
                        partner_key="key-3",
                        shop_id=None,
                        access_token="valid-token-3",
                    ),
                    models.ShopeeConfiguracao(
                        id_empresa=4,
                        partner_id="1004",
                        partner_key="key-4",
                        shop_id="shop-4",
                        access_token="",
                    ),
                ]
            )
            db.add_all(
                [
                    models.Pedido(
                        id=10,
                        id_sequencial=1,
                        id_empresa=1,
                        shopee_order_sn="EMP1_ORD",
                        shopee_order_status="READY_TO_SHIP",
                        situacao=models.PedidoSituacaoEnum.faturamento,
                    ),
                    models.Pedido(
                        id=20,
                        id_sequencial=1,
                        id_empresa=2,
                        shopee_order_sn="EMP2_ORD",
                        shopee_order_status="READY_TO_SHIP",
                        situacao=models.PedidoSituacaoEnum.faturamento,
                    ),
                    models.Pedido(
                        id=30,
                        id_sequencial=1,
                        id_empresa=3,
                        shopee_order_sn="EMP3_ORD",
                        shopee_order_status="READY_TO_SHIP",
                        situacao=models.PedidoSituacaoEnum.faturamento,
                    ),
                    models.Pedido(
                        id=40,
                        id_sequencial=1,
                        id_empresa=4,
                        shopee_order_sn="EMP4_ORD",
                        shopee_order_status="READY_TO_SHIP",
                        situacao=models.PedidoSituacaoEnum.faturamento,
                    ),
                ]
            )
            db.commit()

            polled_companies = []
            polled_sns = []

            def fake_batch(self_svc, order_sns):
                polled_companies.append(self_svc.id_empresa)
                polled_sns.extend(order_sns)
                return {
                    "EMP1_ORD": {
                        "order_sn": "EMP1_ORD",
                        "order_status": "PROCESSED",
                    }
                }

            with patch.object(ShopeeService, "get_shopee_orders_details_batch", fake_batch):
                res = await reconciliar_pedidos_shopee_em_aberto(db, id_empresa=None, limit=50)

            self.assertEqual(polled_companies, [1])
            self.assertEqual(polled_sns, ["EMP1_ORD"])
            self.assertEqual(res["consultados"], 1)
            self.assertEqual(res["atualizados"], 1)
        finally:
            db.close()

    async def test_post_shopee_sync_and_reconciliar_ativos_endpoints(self):
        from app.main import app

        mock_db = MagicMock()
        mock_user = MagicMock(spec=models.Usuario)
        mock_user.id = 10
        mock_user.id_empresa = 7

        mock_service = MagicMock()
        mock_service._get_valid_access_token.return_value = "valid-token"

        app.dependency_overrides[get_db] = lambda: mock_db
        app.dependency_overrides[get_current_active_user] = lambda: mock_user

        try:
            with patch("app.api.v1.endpoints.shopee.ShopeeService", return_value=mock_service), \
                 patch(
                     "app.api.v1.endpoints.shopee.reconciliar_pedidos_shopee_em_aberto",
                     new_callable=AsyncMock,
                     return_value={
                         "status": "success",
                         "message": "Reconciliação concluída",
                         "consultados": 3,
                         "atualizados": 2,
                         "detalhes": [],
                     },
                 ) as mock_reconciliar:
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=app),
                    base_url="http://testserver",
                ) as client:
                    resp_sync = await client.post("/api/v1/shopee/sync")
                    resp_rec = await client.post("/api/v1/shopee/pedidos/reconciliar-ativos?limit=25")

            self.assertEqual(resp_sync.status_code, 200)
            sync_body = resp_sync.json()
            self.assertIn("message", sync_body)
            self.assertEqual(sync_body["consultados"], 3)
            self.assertEqual(sync_body["atualizados"], 2)

            self.assertEqual(resp_rec.status_code, 200)
            rec_body = resp_rec.json()
            self.assertIn("message", rec_body)
            self.assertEqual(rec_body["consultados"], 3)
            self.assertEqual(rec_body["atualizados"], 2)

            self.assertEqual(mock_reconciliar.await_count, 2)
            self.assertEqual(mock_reconciliar.await_args_list[0].kwargs["id_empresa"], 7)
            self.assertEqual(mock_reconciliar.await_args_list[1].kwargs["id_empresa"], 7)
            self.assertEqual(mock_reconciliar.await_args_list[1].kwargs["limit"], 25)
        finally:
            app.dependency_overrides.clear()

    def test_reconcile_order_from_detail_noop_when_unchanged(self):
        mock_db = MagicMock()
        mock_config = MagicMock(spec=models.ShopeeConfiguracao)
        mock_config.id_empresa = 1
        mock_config.environment = "production"
        mock_db.query.return_value.filter.return_value.first.return_value = mock_config

        service = ShopeeService(mock_db, id_empresa=1)
        pedido = models.Pedido(
            id=11,
            id_sequencial=11,
            id_empresa=1,
            shopee_order_sn="ORD_UNCHANGED",
            shopee_order_status="SHIPPED",
            shopee_tracking_number="BR123",
            shopee_shipping_carrier="Shopee Xpress",
            situacao=models.PedidoSituacaoEnum.faturamento,
            shopee_historico=[{"origem": "webhook_shopee", "status": "SHIPPED"}],
        )

        changed = service.reconcile_order_from_detail(
            pedido,
            {
                "order_sn": "ORD_UNCHANGED",
                "order_status": "SHIPPED",
                "tracking_number": "BR123",
                "shipping_carrier": "Shopee Xpress",
            },
        )
        self.assertFalse(changed)
        self.assertEqual(len(pedido.shopee_historico), 1)
        self.assertEqual(pedido.situacao, models.PedidoSituacaoEnum.faturamento)

    async def test_reconciliar_rotates_orders_without_starvation(self):
        from app.api.v1.endpoints.shopee import (
            _SHOPEE_LAST_POLLED_AT,
            reconciliar_pedidos_shopee_em_aberto,
        )

        _SHOPEE_LAST_POLLED_AT.clear()
        db = self._create_in_memory_db()
        try:
            db.add(
                models.Empresa(
                    id=1,
                    razao="Emp 1",
                    fantasia="Emp 1",
                    cnpj="11111111000101",
                    cep="01001-000",
                    estado=models.EstadoEnum.SP,
                )
            )
            db.add(
                models.ShopeeConfiguracao(
                    id_empresa=1,
                    partner_id="1001",
                    partner_key="key-1",
                    shop_id="shop-1",
                    access_token="valid-token-1",
                    token_expires_at=datetime(2030, 1, 1, tzinfo=timezone.utc),
                )
            )
            for pid in range(1, 6):
                db.add(
                    models.Pedido(
                        id=pid,
                        id_sequencial=pid,
                        id_empresa=1,
                        shopee_order_sn=f"SHP_{pid}",
                        shopee_order_status="READY_TO_SHIP",
                        situacao=models.PedidoSituacaoEnum.faturamento,
                    )
                )
            db.commit()

            polled_sns = []

            def fake_batch(self_svc, order_sns):
                polled_sns.extend(order_sns)
                return {}

            with patch.object(ShopeeService, "get_shopee_orders_details_batch", fake_batch):
                await reconciliar_pedidos_shopee_em_aberto(db, id_empresa=1, limit=2)
                await reconciliar_pedidos_shopee_em_aberto(db, id_empresa=1, limit=2)
                await reconciliar_pedidos_shopee_em_aberto(db, id_empresa=1, limit=2)

            self.assertEqual(polled_sns[:5], ["SHP_5", "SHP_4", "SHP_3", "SHP_2", "SHP_1"])
            self.assertEqual(polled_sns[5], "SHP_5")
        finally:
            db.close()

    async def test_scheduler_loop_handles_exception_and_cancellation(self):
        from app.api.v1.endpoints.shopee import shopee_sync_scheduler_loop

        mock_session = MagicMock()
        sleep_calls = []

        async def fake_sleep(seconds):
            sleep_calls.append(seconds)
            if len(sleep_calls) >= 1:
                raise asyncio.CancelledError()

        with patch.dict(
            "os.environ",
            {"SHOPEE_SYNC_INITIAL_DELAY_SECONDS": "0", "SHOPEE_SYNC_INTERVAL_SECONDS": "1800"},
        ), \
             patch("app.api.v1.endpoints.shopee.SessionLocal", return_value=mock_session), \
             patch(
                 "app.api.v1.endpoints.shopee.reconciliar_pedidos_shopee_em_aberto",
                 new_callable=AsyncMock,
                 side_effect=RuntimeError("db error"),
             ), \
             patch("app.api.v1.endpoints.shopee.asyncio.sleep", side_effect=fake_sleep), \
             patch("app.api.v1.endpoints.shopee.log_error") as mock_log_err:
            await shopee_sync_scheduler_loop()

        mock_log_err.assert_called_once()
        mock_session.close.assert_called()
        self.assertEqual(sleep_calls[0], 60)

    async def test_reconciliar_excludes_cancelado_orders_even_when_shopee_status_open(self):
        from app.api.v1.endpoints.shopee import (
            _SHOPEE_LAST_POLLED_AT,
            reconciliar_pedidos_shopee_em_aberto,
        )

        _SHOPEE_LAST_POLLED_AT.clear()
        db = self._create_in_memory_db()
        try:
            db.add(
                models.Empresa(
                    id=1,
                    razao="Emp 1",
                    fantasia="Emp 1",
                    cnpj="11111111000101",
                    cep="01001-000",
                    estado=models.EstadoEnum.SP,
                )
            )
            db.add(
                models.ShopeeConfiguracao(
                    id_empresa=1,
                    partner_id="1001",
                    partner_key="key-1",
                    shop_id="shop-1",
                    access_token="valid-token-1",
                    token_expires_at=datetime(2030, 1, 1, tzinfo=timezone.utc),
                )
            )
            ped_open = models.Pedido(
                id=101,
                id_sequencial=101,
                id_empresa=1,
                shopee_order_sn="SHP_OPEN",
                shopee_order_status="READY_TO_SHIP",
                situacao=models.PedidoSituacaoEnum.faturamento,
                shopee_historico=[],
            )
            ped_cancelled = models.Pedido(
                id=102,
                id_sequencial=102,
                id_empresa=1,
                shopee_order_sn="SHP_CANCELADO_ERP",
                shopee_order_status="READY_TO_SHIP",
                situacao=models.PedidoSituacaoEnum.cancelado,
                shopee_historico=[],
            )
            db.add_all([ped_open, ped_cancelled])
            db.commit()

            polled_sns = []

            def fake_batch(self_svc, order_sns):
                polled_sns.extend(order_sns)
                return {
                    "SHP_OPEN": {
                        "order_sn": "SHP_OPEN",
                        "order_status": "PROCESSED",
                    }
                }

            with patch.object(ShopeeService, "get_shopee_orders_details_batch", fake_batch):
                res = await reconciliar_pedidos_shopee_em_aberto(db, id_empresa=1, limit=50)

            self.assertEqual(polled_sns, ["SHP_OPEN"])
            self.assertNotIn("SHP_CANCELADO_ERP", polled_sns)
            self.assertEqual(res["consultados"], 1)
            self.assertEqual(res["atualizados"], 1)

            with patch.object(
                ShopeeService,
                "get_shopee_orders_details_batch",
                side_effect=RuntimeError("batch network error"),
            ):
                res_err = await reconciliar_pedidos_shopee_em_aberto(db, id_empresa=1, limit=50)

            self.assertEqual(res_err["consultados"], 0)
            self.assertEqual(res_err["atualizados"], 0)
        finally:
            db.close()


if __name__ == "__main__":
    unittest.main()
