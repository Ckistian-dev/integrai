import asyncio
import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch
import httpx
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.db import models
from app.core.db.database import Base, get_db
from app.api.dependencies import get_current_active_user
from app.core.service.intelipost_service import IntelipostService


class TestIntelipostServicePolling(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.mock_db = MagicMock()
        config = MagicMock(spec=models.IntelipostConfiguracao)
        config.api_key = "test-api-key"
        config.origin_zip_code = "01001-000"
        config.origin_warehouse_code = "CD01"

        mock_query = MagicMock()
        mock_query.filter.return_value = mock_query
        mock_query.first.return_value = config
        self.mock_db.query.return_value = mock_query

    async def test_consultar_pedido_envio_success_returns_content(self):
        svc = IntelipostService(self.mock_db, 1)
        expected_content = {
            "id": 9991,
            "order_number": "VAR7899N",
            "shipment_order_volume_array": [
                {
                    "shipment_order_volume_state": "DELIVERED",
                    "shipment_order_volume_state_localized": "Entregue",
                }
            ],
        }
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"status": "OK", "content": expected_content}

        svc.client = AsyncMock()
        svc.client.get = AsyncMock(return_value=mock_response)

        result = await svc.consultar_pedido_envio("VAR7899N")
        self.assertEqual(result, expected_content)
        svc.client.get.assert_awaited_once_with("/shipment_order/VAR7899N")

        await svc.aclose()
        svc.client.aclose.assert_awaited_once()

    async def test_consultar_pedido_envio_empty_returns_none(self):
        svc = IntelipostService(self.mock_db, 1)
        svc.client = AsyncMock()
        result = await svc.consultar_pedido_envio("   ")
        self.assertIsNone(result)
        svc.client.get.assert_not_called()

    @patch("app.core.service.intelipost_service.log_warning")
    async def test_consultar_pedido_envio_404_and_network_error_return_none(self, mock_log_warning):
        svc = IntelipostService(self.mock_db, 1)
        svc.client = AsyncMock()

        resp_404 = MagicMock()
        resp_404.status_code = 404
        resp_404.text = "Not found"
        svc.client.get = AsyncMock(return_value=resp_404)

        res_404 = await svc.consultar_pedido_envio("VAR404N")
        self.assertIsNone(res_404)
        self.assertTrue(mock_log_warning.called)

        mock_log_warning.reset_mock()
        svc.client.get = AsyncMock(side_effect=httpx.ConnectError("Network down"))

        res_err = await svc.consultar_pedido_envio("VAR7899N")
        self.assertIsNone(res_err)
        self.assertTrue(mock_log_warning.called)


class TestIntelipostReconciliation(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.mock_db = MagicMock()
        self.flag_patcher = patch("app.api.v1.endpoints.intelipost.flag_modified")
        self.mock_flag_modified = self.flag_patcher.start()

    def tearDown(self):
        self.flag_patcher.stop()

    def _make_open_pedido(self, pedido_id=7899, id_empresa=1, order_number="VAR7899N", is_ml=True):
        pedido = MagicMock(spec=models.Pedido)
        pedido.id = pedido_id
        pedido.id_empresa = id_empresa
        pedido.id_sequencial = pedido_id
        pedido.id_pedido_intelipost = order_number
        pedido.intelipost_id = None
        pedido.situacao = models.PedidoSituacaoEnum.saiu_para_entrega
        pedido.status_intelipost = "Saiu para entrega"
        pedido.intelipost_historico = []
        pedido.intelipost_tracking_code = None
        pedido.intelipost_tracking_url = None
        pedido.intelipost_mensagem = None
        pedido.intelipost_data_ocorrencia = None
        pedido.intelipost_data_entrega_estimada = None
        pedido.rastreio_enviado = False
        pedido.meli_order_id = "2000019999999999" if is_ml else None
        pedido.meli_pack_id = None
        pedido.meli_shipment_id = None
        pedido.meli_status_envio = None
        pedido.shopee_order_sn = None
        pedido.origem_venda = "Mercado Livre" if is_ml else "Direto"
        pedido.observacao = ""
        pedido.chave_acesso = None
        pedido.numero_nf = None
        pedido.data_entrega = None
        pedido.data_finalizacao = None
        pedido.data_despacho = None
        return pedido

    async def test_reconciliar_pedidos_atualiza_entregue_e_dispara_meli_sync(self):
        from app.api.v1.endpoints.intelipost import reconciliar_pedidos_intelipost_em_aberto, _LAST_POLLED_AT
        _LAST_POLLED_AT.clear()

        pedido = self._make_open_pedido(pedido_id=7899, id_empresa=1, order_number="VAR7899N", is_ml=True)

        mock_query = MagicMock()
        mock_query.filter.return_value = mock_query
        mock_query.order_by.return_value = mock_query
        mock_query.limit.return_value = mock_query
        mock_query.all.return_value = [pedido]

        # MeliConfiguracao query returns tracking field
        mock_meli_cfg_query = MagicMock()
        mock_meli_cfg_query.filter.return_value = mock_meli_cfg_query
        mock_meli_cfg_query.first.return_value = ("intelipost_tracking_url",)

        def query_side_effect(model_or_col):
            if model_or_col is models.Pedido:
                return mock_query
            return mock_meli_cfg_query

        self.mock_db.query.side_effect = query_side_effect

        content_payload = {
            "id": 55501,
            "order_number": "VAR7899N",
            "shipment_order_volume_array": [
                {
                    "shipment_order_volume_state": "DELIVERED",
                    "shipment_order_volume_state_localized": "Entregue",
                    "rastreamento": "BR7899TRACK",
                    "tracking_url": "https://status.ondeestameupedido.com/tracking/7899",
                    "shipment_order_volume_state_history_array": [
                        {
                            "shipment_order_volume_state": "DELIVERED",
                            "shipment_order_volume_state_localized": "Entregue",
                            "provider_message": "Entrega realizada",
                            "event_date_iso": "2026-12-09T11:30:00Z",
                        },
                        {
                            "shipment_order_volume_state": "IN_TRANSIT",
                            "shipment_order_volume_state_localized": "Em trânsito",
                            "provider_message": "Em transferência",
                            "event_date_iso": "2026-12-07T09:00:00Z",
                        },
                    ],
                }
            ],
        }

        mock_svc = MagicMock()
        mock_svc.consultar_pedido_envio = AsyncMock(return_value=content_payload)
        mock_svc.aclose = AsyncMock()

        with patch("app.api.v1.endpoints.intelipost.IntelipostService", return_value=mock_svc) as mock_svc_cls, \
             patch("app.api.v1.endpoints.intelipost._sync_meli_order_background", new_callable=AsyncMock, return_value=True) as mock_meli_sync:
            res = await reconciliar_pedidos_intelipost_em_aberto(self.mock_db, id_empresa=1, limit=50)

        mock_svc_cls.assert_called_once_with(self.mock_db, 1)
        mock_svc.consultar_pedido_envio.assert_awaited_once_with("VAR7899N")
        mock_svc.aclose.assert_awaited_once()

        self.assertEqual(res["status"], "success")
        self.assertEqual(res["total_consultados"], 1)
        self.assertEqual(res["total_atualizados"], 1)
        self.assertEqual(res["total_sincronizados_ml"], 1)
        self.assertEqual(pedido.status_intelipost, "Entregue")
        self.assertEqual(pedido.situacao, models.PedidoSituacaoEnum.entregue)
        self.assertEqual(pedido.intelipost_tracking_code, "BR7899TRACK")
        self.assertEqual(len(pedido.intelipost_historico), 2)
        self.assertEqual(pedido.intelipost_historico[0]["state"], "IN_TRANSIT")
        self.assertEqual(pedido.intelipost_historico[1]["state"], "DELIVERED")
        self.mock_db.commit.assert_called_once()
        mock_meli_sync.assert_awaited_once_with(
            7899, 1, "https://status.ondeestameupedido.com/tracking/7899"
        )

    async def test_reconciliar_skips_company_without_config_and_closes_clients(self):
        from app.api.v1.endpoints.intelipost import reconciliar_pedidos_intelipost_em_aberto

        ped_emp1 = self._make_open_pedido(pedido_id=101, id_empresa=1, order_number="VAR101N", is_ml=False)
        ped_emp2 = self._make_open_pedido(pedido_id=202, id_empresa=2, order_number="VAR202N", is_ml=False)

        mock_query = MagicMock()
        mock_query.filter.return_value = mock_query
        mock_query.order_by.return_value = mock_query
        mock_query.limit.return_value = mock_query
        mock_query.first.return_value = None
        mock_query.all.return_value = [ped_emp1, ped_emp2]

        mock_intelipost_cfg_query = MagicMock()
        mock_intelipost_cfg_query.filter.return_value = mock_intelipost_cfg_query
        mock_intelipost_cfg_query.all.return_value = [(1, "key-1"), (2, "key-2")]

        mock_other_cfg_query = MagicMock()
        mock_other_cfg_query.filter.return_value = mock_other_cfg_query
        mock_other_cfg_query.first.return_value = None

        def query_side_effect(*entities):
            if entities and entities[0] is models.Pedido:
                return mock_query
            if entities and entities[0] is models.IntelipostConfiguracao.id_empresa:
                return mock_intelipost_cfg_query
            return mock_other_cfg_query

        self.mock_db.query.side_effect = query_side_effect

        mock_svc_emp2 = MagicMock()
        mock_svc_emp2.consultar_pedido_envio = AsyncMock(
            return_value={
                "id": 222,
                "order_number": "VAR202N",
                "shipment_order_volume_array": [
                    {
                        "shipment_order_volume_state": "DELIVERED",
                        "shipment_order_volume_state_localized": "Entregue",
                        "event_date_iso": "2026-12-09T12:00:00Z",
                    }
                ],
            }
        )
        mock_svc_emp2.aclose = AsyncMock()

        def svc_factory(db, emp_id):
            if emp_id == 1:
                raise HTTPException(status_code=400, detail="Integração Intelipost não configurada para esta empresa.")
            return mock_svc_emp2

        with patch("app.api.v1.endpoints.intelipost.IntelipostService", side_effect=svc_factory):
            res = await reconciliar_pedidos_intelipost_em_aberto(self.mock_db, id_empresa=None, limit=50)

        self.assertEqual(res["status"], "success")
        self.assertEqual(res["total_consultados"], 1)
        self.assertEqual(res["total_atualizados"], 1)
        self.assertEqual(ped_emp2.situacao, models.PedidoSituacaoEnum.entregue)
        mock_svc_emp2.aclose.assert_awaited_once()

    async def test_endpoint_reconciliar_ativos_scopes_to_current_user_empresa(self):
        from app.main import app

        mock_user = MagicMock(spec=models.Usuario)
        mock_user.id = 10
        mock_user.id_empresa = 7

        app.dependency_overrides[get_db] = lambda: self.mock_db
        app.dependency_overrides[get_current_active_user] = lambda: mock_user

        try:
            with patch(
                "app.api.v1.endpoints.intelipost.reconciliar_pedidos_intelipost_em_aberto",
                new_callable=AsyncMock,
                return_value={
                    "status": "success",
                    "total_consultados": 2,
                    "total_atualizados": 1,
                    "total_sincronizados_ml": 1,
                    "detalhes": [],
                },
            ) as mock_reconciliar:
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=app),
                    base_url="http://testserver",
                ) as client:
                    resp = await client.post("/api/v1/intelipost/pedidos/reconciliar-ativos?limit=25")

            self.assertEqual(resp.status_code, 200)
            mock_reconciliar.assert_awaited_once_with(self.mock_db, id_empresa=7, limit=25)
            self.assertEqual(resp.json()["total_atualizados"], 1)
        finally:
            app.dependency_overrides.clear()

    async def test_reconciliar_filters_unconfigured_companies_and_rotates_without_starvation(self):
        from app.api.v1.endpoints.intelipost import reconciliar_pedidos_intelipost_em_aberto, _LAST_POLLED_AT
        _LAST_POLLED_AT.clear()

        engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(engine)
        SessionTesting = sessionmaker(bind=engine)
        db = SessionTesting()

        try:
            db.add_all([
                models.Empresa(id=1, razao="Emp 1", fantasia="Emp 1", cnpj="11111111000101", cep="01001-000", estado=models.EstadoEnum.SP),
                models.Empresa(id=2, razao="Emp 2", fantasia="Emp 2", cnpj="22222222000102", cep="01001-000", estado=models.EstadoEnum.SP),
                models.Empresa(id=3, razao="Emp 3", fantasia="Emp 3", cnpj="33333333000103", cep="01001-000", estado=models.EstadoEnum.SP),
                models.IntelipostConfiguracao(id_empresa=1, api_key="key-emp-1", origin_zip_code="01001-000"),
                models.IntelipostConfiguracao(id_empresa=3, api_key="", origin_zip_code="01001-000"),
            ])
            # 5 open orders for configured company 1, 1 each for unconfigured companies 2 and 3
            for pid in range(1, 6):
                db.add(models.Pedido(
                    id=pid,
                    id_sequencial=pid,
                    id_empresa=1,
                    id_pedido_intelipost=f"VAR{pid}N",
                    situacao=models.PedidoSituacaoEnum.despachado,
                ))
            db.add(models.Pedido(
                id=6,
                id_sequencial=1,
                id_empresa=2,
                id_pedido_intelipost="EMP2_ORD",
                situacao=models.PedidoSituacaoEnum.despachado,
            ))
            db.add(models.Pedido(
                id=7,
                id_sequencial=1,
                id_empresa=3,
                id_pedido_intelipost="EMP3_ORD",
                situacao=models.PedidoSituacaoEnum.despachado,
            ))
            db.commit()

            polled_orders = []
            mock_svc = MagicMock()
            async def fake_consultar(order_ref):
                polled_orders.append(order_ref)
                return None
            mock_svc.consultar_pedido_envio = AsyncMock(side_effect=fake_consultar)
            mock_svc.aclose = AsyncMock()

            with patch("app.api.v1.endpoints.intelipost.IntelipostService", return_value=mock_svc) as mock_svc_cls:
                await reconciliar_pedidos_intelipost_em_aberto(db, id_empresa=None, limit=2)
                await reconciliar_pedidos_intelipost_em_aberto(db, id_empresa=None, limit=2)
                await reconciliar_pedidos_intelipost_em_aberto(db, id_empresa=None, limit=2)

            # Never queried company 2 or 3
            for call_args in mock_svc_cls.call_args_list:
                self.assertEqual(call_args[0][1], 1)
            self.assertNotIn("EMP2_ORD", polled_orders)
            self.assertNotIn("EMP3_ORD", polled_orders)

            # Rotated newest-first across all 5 orders without starvation: [5, 4], [3, 2], [1, 5]
            self.assertEqual(polled_orders[:5], ["VAR5N", "VAR4N", "VAR3N", "VAR2N", "VAR1N"])
            self.assertEqual(polled_orders[5], "VAR5N")
        finally:
            db.close()

    def test_older_event_replay_appends_history_without_regressing_status_or_sync(self):
        from app.api.v1.endpoints.intelipost import (
            _extract_intelipost_event_fields,
            _apply_intelipost_occurrence_to_pedido,
        )

        pedido = self._make_open_pedido(pedido_id=8801, id_empresa=1, order_number="VAR8801N", is_ml=True)
        newer_dt = datetime(2026, 12, 9, 10, 0, 0, tzinfo=timezone.utc)
        pedido.status_intelipost = "Saiu para entrega"
        pedido.situacao = models.PedidoSituacaoEnum.saiu_para_entrega
        pedido.intelipost_mensagem = "Em rota de entrega"
        pedido.intelipost_data_ocorrencia = newer_dt
        pedido.rastreio_enviado = True

        older_payload = {
            "order_number": "VAR8801N",
            "history": {
                "shipment_order_volume_state": "IN_TRANSIT",
                "shipment_order_volume_state_localized": "Em trânsito",
                "provider_message": "Chegou na unidade local",
                "event_date_iso": "2026-12-08T09:00:00Z",
            },
        }
        event_fields = _extract_intelipost_event_fields(older_payload)
        res = _apply_intelipost_occurrence_to_pedido(
            db=self.mock_db,
            pedido=pedido,
            event_fields=event_fields,
            id_empresa=1,
            meli_campo_rastreio="intelipost_tracking_url",
            shopee_campo_rastreio=None,
        )

        self.assertFalse(res["duplicada_ignorada"])
        self.assertEqual(len(pedido.intelipost_historico), 1)
        self.assertEqual(pedido.intelipost_historico[0]["state"], "IN_TRANSIT")
        self.assertEqual(pedido.status_intelipost, "Saiu para entrega")
        self.assertEqual(pedido.situacao, models.PedidoSituacaoEnum.saiu_para_entrega)
        self.assertEqual(pedido.intelipost_mensagem, "Em rota de entrega")
        self.assertEqual(pedido.intelipost_data_ocorrencia, newer_dt)
        self.assertFalse(res["should_sync"])

    def test_extract_chronological_events_undated_reverse_order_and_mixed_timestamps(self):
        from app.api.v1.endpoints.intelipost import (
            _extract_intelipost_chronological_events,
            _extract_intelipost_event_fields,
        )

        # Undated history items come newest-first from Intelipost; must sort oldest -> newest
        undated_payload = {
            "order_number": "VAR9001N",
            "shipment_order_volume_array": [
                {
                    "shipment_order_volume_state_history_array": [
                        {"shipment_order_volume_state": "DELIVERED", "shipment_order_volume_state_localized": "Entregue"},
                        {"shipment_order_volume_state": "IN_TRANSIT", "shipment_order_volume_state_localized": "Em trânsito"},
                    ]
                }
            ],
        }
        events = _extract_intelipost_chronological_events(undated_payload)
        self.assertEqual(len(events), 2)
        self.assertEqual(events[0]["volume_state"], "IN_TRANSIT")
        self.assertEqual(events[1]["volume_state"], "DELIVERED")

        # History item has epoch_ms event_date only (2023-11-14T22:13:20Z); volume has newer ISO (2026-12-09)
        mixed_payload = {
            "order_number": "VAR9002N",
            "shipment_order_volume_array": [
                {
                    "event_date_iso": "2026-12-09T12:00:00Z",
                    "shipment_order_volume_state": "DELIVERED",
                }
            ],
            "history": {
                "shipment_order_volume_state": "IN_TRANSIT",
                "shipment_order_volume_state_localized": "Em trânsito",
                "event_date": 1700000000000,
            },
        }
        extracted = _extract_intelipost_event_fields(mixed_payload)
        self.assertEqual(extracted["event_date_dt"].year, 2023)

    async def test_reconciliar_isolates_consultar_exception_and_counts_ml_sync_accurately(self):
        from app.api.v1.endpoints.intelipost import reconciliar_pedidos_intelipost_em_aberto, _LAST_POLLED_AT
        _LAST_POLLED_AT.clear()

        ped1 = self._make_open_pedido(pedido_id=301, id_empresa=1, order_number="VAR301N", is_ml=True)
        ped2 = self._make_open_pedido(pedido_id=302, id_empresa=1, order_number="VAR302N", is_ml=True)
        ped3 = self._make_open_pedido(pedido_id=303, id_empresa=1, order_number="VAR303N", is_ml=True)

        mock_query = MagicMock()
        mock_query.filter.return_value = mock_query
        mock_query.order_by.return_value = mock_query
        mock_query.limit.return_value = mock_query
        mock_query.all.return_value = [ped1, ped2, ped3]

        mock_cfg_query = MagicMock()
        mock_cfg_query.filter.return_value = mock_cfg_query
        mock_cfg_query.first.return_value = ("intelipost_tracking_url",)

        cfg_query_calls = {"meli": 0, "shopee": 0}

        def query_side_effect(model_or_col):
            if model_or_col is models.Pedido:
                return mock_query
            if model_or_col is models.MeliConfiguracao.campo_link_rastreio:
                cfg_query_calls["meli"] += 1
            elif model_or_col is models.ShopeeConfiguracao.campo_link_rastreio:
                cfg_query_calls["shopee"] += 1
            return mock_cfg_query

        self.mock_db.query.side_effect = query_side_effect

        async def consultar_side_effect(order_ref):
            if order_ref == "VAR301N":
                raise RuntimeError("transient client error")
            return {
                "id": 900,
                "order_number": order_ref,
                "shipment_order_volume_array": [
                    {
                        "shipment_order_volume_state": "DELIVERED",
                        "shipment_order_volume_state_localized": "Entregue",
                        "tracking_url": f"https://track.test/{order_ref}",
                        "event_date_iso": "2026-12-09T12:00:00Z",
                    }
                ],
            }

        mock_svc = MagicMock()
        mock_svc.consultar_pedido_envio = AsyncMock(side_effect=consultar_side_effect)
        mock_svc.aclose = AsyncMock()

        with patch("app.api.v1.endpoints.intelipost.IntelipostService", return_value=mock_svc), \
             patch("app.api.v1.endpoints.intelipost._sync_meli_order_background", new_callable=AsyncMock, side_effect=[False, True]), \
             patch("app.api.v1.endpoints.intelipost.log_error") as mock_log_err:
            res = await reconciliar_pedidos_intelipost_em_aberto(self.mock_db, id_empresa=1, limit=50)

        self.assertEqual(res["total_atualizados"], 2)
        self.assertEqual(res["total_sincronizados_ml"], 1)
        self.assertEqual(ped2.situacao, models.PedidoSituacaoEnum.entregue)
        self.assertEqual(ped3.situacao, models.PedidoSituacaoEnum.entregue)
        mock_log_err.assert_called()
        self.assertEqual(cfg_query_calls["meli"], 1)
        self.assertEqual(cfg_query_calls["shopee"], 1)

    async def test_scheduler_loop_handles_exception_and_cancellation(self):
        from app.api.v1.endpoints.intelipost import intelipost_sync_scheduler_loop

        mock_session = MagicMock()
        sleep_calls = []

        async def fake_sleep(seconds):
            sleep_calls.append(seconds)
            if len(sleep_calls) >= 1:
                raise asyncio.CancelledError()

        with patch.dict("os.environ", {"INTELIPOST_SYNC_INITIAL_DELAY_SECONDS": "0", "INTELIPOST_SYNC_INTERVAL_SECONDS": "1800"}), \
             patch("app.api.v1.endpoints.intelipost.SessionLocal", return_value=mock_session), \
             patch("app.api.v1.endpoints.intelipost.reconciliar_pedidos_intelipost_em_aberto", new_callable=AsyncMock, side_effect=RuntimeError("db error")), \
             patch("app.api.v1.endpoints.intelipost.asyncio.sleep", side_effect=fake_sleep), \
             patch("app.api.v1.endpoints.intelipost.log_error") as mock_log_err:
            await intelipost_sync_scheduler_loop()

        mock_log_err.assert_called_once()
        mock_session.close.assert_called()
        self.assertEqual(sleep_calls[0], 60)

    def test_last_polled_at_cache_is_bounded(self):
        from app.api.v1.endpoints.intelipost import (
            _LAST_POLLED_AT,
            _MAX_LAST_POLLED_AT_ENTRIES,
            _record_last_polled,
        )

        _LAST_POLLED_AT.clear()
        try:
            for pid in range(1, _MAX_LAST_POLLED_AT_ENTRIES + 50):
                _record_last_polled(pid)
            self.assertEqual(len(_LAST_POLLED_AT), _MAX_LAST_POLLED_AT_ENTRIES)
            self.assertNotIn(1, _LAST_POLLED_AT)
            self.assertIn(_MAX_LAST_POLLED_AT_ENTRIES + 49, _LAST_POLLED_AT)
        finally:
            _LAST_POLLED_AT.clear()


if __name__ == "__main__":
    unittest.main()
