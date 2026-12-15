import unittest
from unittest.mock import MagicMock, patch, AsyncMock
from datetime import datetime, timezone
import asyncio

from fastapi import BackgroundTasks
from fastapi.security import HTTPBasicCredentials
from app.core.db import models
from app.api.v1.endpoints.intelipost import (
    verify_intelipost_basic_auth,
    receber_webhook_intelipost,
    _auth_cache,
    _ACTIVE_SYNC_ORDERS,
    _RECENT_PAYLOAD_HASHES,
    _IN_FLIGHT_PAYLOADS,
    _LAST_SYNCED_STATE,
    _ORDER_SYNC_LOCKS,
    _sync_meli_order_background,
    _sync_shopee_order_background
)

class TestIntelipostWebhook(unittest.TestCase):
    def setUp(self):
        _auth_cache.clear()
        _ACTIVE_SYNC_ORDERS.clear()
        _RECENT_PAYLOAD_HASHES.clear()
        _IN_FLIGHT_PAYLOADS.clear()
        _LAST_SYNCED_STATE.clear()
        _ORDER_SYNC_LOCKS.clear()
        self.mock_db = MagicMock()
        self.patcher = patch("app.api.v1.endpoints.intelipost.flag_modified")
        self.mock_flag_modified = self.patcher.start()

    def tearDown(self):
        self.patcher.stop()

    def test_basic_auth_caching(self):
        """Testa se o cache do Basic Auth evita consultas repetidas ao banco de dados."""
        creds = HTTPBasicCredentials(username="fabio@var.com", password="secret_password")
        mock_user = MagicMock(spec=models.Usuario)
        mock_user.id = 3
        mock_user.id_empresa = 1

        with patch("app.crud.crud_user.authenticate_user", return_value=mock_user) as mock_auth:
            # 1ª chamada: Cache miss -> chama crud_user.authenticate_user
            user1 = verify_intelipost_basic_auth(creds, self.mock_db)
            self.assertIsNotNone(user1)
            self.assertEqual(user1.id, 3)
            self.assertEqual(user1.id_empresa, 1)
            self.assertEqual(mock_auth.call_count, 1)

            # 2ª chamada: Cache hit -> NÃO deve chamar crud_user.authenticate_user novamente
            user2 = verify_intelipost_basic_auth(creds, self.mock_db)
            self.assertIsNotNone(user2)
            self.assertEqual(user2.id, 3)
            self.assertEqual(user2.id_empresa, 1)
            self.assertEqual(mock_auth.call_count, 1, "Cache hit deveria evitar nova chamada ao DB")

    def test_receber_webhook_find_pedido_and_update(self):
        """Testa processamento do webhook com localização por id_pedido_intelipost e extração de dígitos."""
        mock_pedido = MagicMock(spec=models.Pedido)
        mock_pedido.id = 100
        mock_pedido.id_empresa = 1
        mock_pedido.id_sequencial = 3821
        mock_pedido.status_intelipost = "EM_TRANSITO"
        mock_pedido.intelipost_historico = []
        mock_pedido.intelipost_tracking_code = "TRK123"
        mock_pedido.intelipost_tracking_url = "https://tracking.com"
        mock_pedido.rastreio_enviado = True
        mock_pedido.meli_order_id = "2000018714798792"
        mock_pedido.shopee_order_sn = None
        mock_pedido.origem_venda = "Mercado Livre"
        mock_pedido.observacao = ""
        mock_pedido.chave_acesso = "12345678901234567890123456789012345678901234"
        mock_pedido.numero_nf = "1001"
        mock_pedido.data_entrega = None
        mock_pedido.data_finalizacao = None
        mock_pedido.data_despacho = None

        mock_query = MagicMock()
        mock_query.filter.return_value = mock_query
        mock_query.first.return_value = mock_pedido
        self.mock_db.query.return_value = mock_query

        bg_tasks = MagicMock(spec=BackgroundTasks)
        mock_user = MagicMock()
        mock_user.id = 3
        mock_user.id_empresa = 1

        payload = {
            "order_number": "VAR3821N",
            "shipment_order_id": "9999",
            "history": {
                "shipment_order_volume_state": "DELIVERED",
                "shipment_order_volume_state_localized": "Entregue",
                "event_date_iso": "2026-10-28T12:00:00Z"
            }
        }
        mock_request = MagicMock()
        mock_request.url = "http://testserver/api/v1/intelipost/webhook"
        mock_request.headers = {}

        result = receber_webhook_intelipost(
            request=mock_request,
            background_tasks=bg_tasks,
            payload=payload,
            db=self.mock_db,
            current_user=mock_user
        )

        self.assertEqual(result["status"], "success")
        self.assertEqual(mock_pedido.status_intelipost, "Entregue")
        self.mock_db.commit.assert_called_once()
        # Como o status mudou de 'EM_TRANSITO' para 'Entregue', deve ter disparado a sincronização em background
        bg_tasks.add_task.assert_called_once()

    def test_exact_duplicate_payload_excluded(self):
        """Testa se requisições com payloads exatamente idênticos são descartadas como duplicatas exatas."""
        mock_pedido = MagicMock(spec=models.Pedido)
        mock_pedido.id = 100
        mock_pedido.id_empresa = 1
        mock_pedido.status_intelipost = "EM_TRANSITO"
        mock_pedido.intelipost_historico = []
        mock_pedido.intelipost_tracking_code = "TRK123"
        mock_pedido.intelipost_tracking_url = "https://tracking.com"
        mock_pedido.rastreio_enviado = True
        mock_pedido.meli_order_id = "2000018714798792"
        mock_pedido.origem_venda = "Mercado Livre"

        mock_query = MagicMock()
        mock_query.filter.return_value = mock_query
        mock_query.first.return_value = mock_pedido
        self.mock_db.query.return_value = mock_query

        bg_tasks = MagicMock(spec=BackgroundTasks)
        mock_user = MagicMock()
        mock_user.id = 3
        mock_user.id_empresa = 1

        payload = {
            "order_number": "VAR3821N",
            "shipment_order_id": "9999",
            "history": {
                "shipment_order_volume_state": "DELIVERED",
                "shipment_order_volume_state_localized": "Entregue",
                "event_date_iso": "2026-10-28T12:00:00Z"
            }
        }
        mock_request = MagicMock()
        mock_request.url = "http://testserver/api/v1/intelipost/webhook"
        mock_request.headers = {}

        # 1ª chamada com o payload: processa normalmente
        res1 = receber_webhook_intelipost(
            request=mock_request,
            background_tasks=bg_tasks,
            payload=payload,
            db=self.mock_db,
            current_user=mock_user
        )
        self.assertEqual(res1["status"], "success")
        self.assertFalse(res1.get("duplicada_ignorada", False))
        self.assertEqual(self.mock_db.commit.call_count, 1)

        # 2ª chamada com o payload EXATAMENTE IDÊNTICO: deve ignorar como duplicata exata
        res2 = receber_webhook_intelipost(
            request=mock_request,
            background_tasks=bg_tasks,
            payload=payload,
            db=self.mock_db,
            current_user=mock_user
        )
        self.assertEqual(res2["status"], "success")
        self.assertTrue(res2.get("duplicada_ignorada"))
        # db.commit não deve ser chamado novamente!
        self.assertEqual(self.mock_db.commit.call_count, 1)

    def test_exact_duplicate_occurrence_in_history_excluded(self):
        """Testa se ocorrências exatamente idênticas já no histórico do pedido são descartadas sem duplicar."""
        mock_pedido = MagicMock(spec=models.Pedido)
        mock_pedido.id = 101
        mock_pedido.id_empresa = 1
        mock_pedido.status_intelipost = "Entregue"
        mock_pedido.intelipost_tracking_code = "TRK123"
        mock_pedido.intelipost_tracking_url = "https://tracking.com"
        mock_pedido.intelipost_mensagem = "Entregue ao cliente"
        # Já existe exatamente essa ocorrência registrada no histórico:
        mock_pedido.intelipost_historico = [{
            "status": "Entregue",
            "state": "DELIVERED",
            "micro_state": None,
            "provider_message": "Entregue ao cliente",
            "event_date": "2026-10-28T12:00:00Z",
            "tracking_code": "TRK123",
            "tracking_url": "https://tracking.com",
            "volume_number": None,
            "recebido_em": "2026-10-28T12:01:00"
        }]
        mock_pedido.rastreio_enviado = True
        mock_pedido.meli_order_id = "2000018714798792"
        mock_pedido.origem_venda = "Mercado Livre"

        mock_query = MagicMock()
        mock_query.filter.return_value = mock_query
        mock_query.first.return_value = mock_pedido
        self.mock_db.query.return_value = mock_query

        bg_tasks = MagicMock(spec=BackgroundTasks)
        mock_user = MagicMock()
        mock_user.id = 3
        mock_user.id_empresa = 1

        # Payload diferente no outer envelope, mas a ocorrência interna é 100% idêntica
        payload = {
            "order_number": "VAR3821N",
            "client_timestamp": 1234567,  # garante hash de payload diferente
            "history": {
                "shipment_order_volume_state": "DELIVERED",
                "shipment_order_volume_state_localized": "Entregue",
                "provider_message": "Entregue ao cliente",
                "event_date_iso": "2026-10-28T12:00:00Z",
                "tracking_code": "TRK123",
                "tracking_url": "https://tracking.com"
            }
        }
        mock_request = MagicMock()
        mock_request.url = "http://testserver/api/v1/intelipost/webhook"
        mock_request.headers = {}

        result = receber_webhook_intelipost(
            request=mock_request,
            background_tasks=bg_tasks,
            payload=payload,
            db=self.mock_db,
            current_user=mock_user
        )

        self.assertEqual(result["status"], "success")
        self.assertTrue(result.get("duplicada_ignorada"))
        # Histórico NÃO deve ser duplicado
        self.assertEqual(len(mock_pedido.intelipost_historico), 1)
        # Nenhuma transação no banco realizada
        self.mock_db.commit.assert_not_called()

    def test_non_identical_occurrence_processed_without_loss(self):
        """Testa se ocorrência com qualquer campo diferente (ex: nova mensagem ou data) é processada sem perda."""
        mock_pedido = MagicMock(spec=models.Pedido)
        mock_pedido.id = 102
        mock_pedido.id_empresa = 1
        mock_pedido.status_intelipost = "EM_TRANSITO"
        mock_pedido.intelipost_tracking_code = "TRK123"
        mock_pedido.intelipost_tracking_url = "https://tracking.com"
        mock_pedido.intelipost_mensagem = "Objeto postado"
        mock_pedido.intelipost_historico = [{
            "status": "EM_TRANSITO",
            "state": "SHIPPED",
            "micro_state": None,
            "provider_message": "Objeto postado",
            "event_date": "2026-10-28T10:00:00Z",
            "tracking_code": "TRK123",
            "tracking_url": "https://tracking.com",
            "volume_number": None,
            "recebido_em": "2026-10-28T10:05:00"
        }]
        mock_pedido.rastreio_enviado = True
        mock_pedido.meli_order_id = "2000018714798792"
        mock_pedido.origem_venda = "Mercado Livre"

        mock_query = MagicMock()
        mock_query.filter.return_value = mock_query
        mock_query.first.return_value = mock_pedido
        self.mock_db.query.return_value = mock_query

        bg_tasks = MagicMock(spec=BackgroundTasks)
        mock_user = MagicMock()
        mock_user.id = 3
        mock_user.id_empresa = 1

        # Mesma situação (EM_TRANSITO), mas NOVA data e NOVA mensagem (não é duplicata exata!)
        payload = {
            "order_number": "VAR3821N",
            "history": {
                "shipment_order_volume_state": "IN_TRANSIT",
                "shipment_order_volume_state_localized": "EM_TRANSITO",
                "provider_message": "Objeto saiu para rota de entrega",
                "event_date_iso": "2026-10-28T15:30:00Z",
                "tracking_code": "TRK123",
                "tracking_url": "https://tracking.com"
            }
        }
        mock_request = MagicMock()
        mock_request.url = "http://testserver/api/v1/intelipost/webhook"
        mock_request.headers = {}

        result = receber_webhook_intelipost(
            request=mock_request,
            background_tasks=bg_tasks,
            payload=payload,
            db=self.mock_db,
            current_user=mock_user
        )

        self.assertEqual(result["status"], "success")
        self.assertFalse(result.get("duplicada_ignorada", False))
        # Deve ter atualizado a mensagem no pedido
        self.assertEqual(mock_pedido.intelipost_mensagem, "Objeto saiu para rota de entrega")
        # Deve ter adicionado a nova ocorrência ao histórico (agora tem 2)
        self.assertEqual(len(mock_pedido.intelipost_historico), 2)
        # Deve ter commitado a alteração
        self.mock_db.commit.assert_called_once()

    def test_background_task_deduplication(self):
        """Testa se chamadas de sincronização com o mesmo estado são deduplicadas."""
        async def run_dedup_test():
            call_count = 0
            async def fake_update(*args, **kwargs):
                nonlocal call_count
                call_count += 1
                await asyncio.sleep(0.05)

            mock_session = MagicMock()
            mock_pedido = MagicMock()
            mock_pedido.status_intelipost = "DELIVERED"
            mock_pedido.intelipost_tracking_code = "TRK123"
            mock_pedido.intelipost_tracking_url = "https://tracking.com"
            mock_session.query.return_value.filter.return_value.first.return_value = mock_pedido

            with patch("app.core.db.database.SessionLocal", return_value=mock_session), \
                 patch("app.core.service.meli_service.MeliService.update_meli_order_status", side_effect=fake_update):
                # Executa 3 chamadas simultâneas para o mesmo pedido_id=999 com o mesmo estado
                await asyncio.gather(
                    _sync_meli_order_background(999, 1),
                    _sync_meli_order_background(999, 1),
                    _sync_meli_order_background(999, 1)
                )

            # Somente 1 deve ter executado, as outras 2 devem ter sido ignoradas por deduplicação de estado idêntico
            self.assertEqual(call_count, 1)

        asyncio.run(run_dedup_test())

    def test_background_task_processes_different_states_without_loss(self):
        """Testa se chamadas sequenciais com estados DIFERENTES são ambas executadas sem perda."""
        async def run_diff_state_test():
            call_count = 0
            synced_statuses = []
            async def fake_update(pedido, *args, **kwargs):
                nonlocal call_count
                call_count += 1
                synced_statuses.append(pedido.status_intelipost)
                await asyncio.sleep(0.01)

            mock_session = MagicMock()
            mock_pedido = MagicMock()
            mock_pedido.status_intelipost = "EM_TRANSITO"
            mock_pedido.intelipost_tracking_code = "TRK123"
            mock_pedido.intelipost_tracking_url = "https://tracking.com"
            mock_session.query.return_value.filter.return_value.first.return_value = mock_pedido

            with patch("app.core.db.database.SessionLocal", return_value=mock_session), \
                 patch("app.core.service.meli_service.MeliService.update_meli_order_status", side_effect=fake_update):
                
                # 1. Primeira sincronização: EM_TRANSITO
                await _sync_meli_order_background(888, 1)
                
                # 2. O pedido muda de status para ENTREGUE
                mock_pedido.status_intelipost = "ENTREGUE"
                
                # 3. Segunda sincronização: ENTREGUE (não idêntica!)
                await _sync_meli_order_background(888, 1)

            # Ambas as chamadas devem ter sido executadas! Nenhuma foi perdida!
            self.assertEqual(call_count, 2)
            self.assertEqual(synced_statuses, ["EM_TRANSITO", "ENTREGUE"])

        asyncio.run(run_diff_state_test())

    def test_structured_logging_used_and_no_secrets_logged(self):
        """Verifica uso de log_info/log_warning estruturados sem expor senha ou Authorization header."""
        creds_bad = HTTPBasicCredentials(username="fabio@var.com", password="wrong_secret_password")
        with patch("app.crud.crud_user.authenticate_user", return_value=None), \
             patch("app.api.v1.endpoints.intelipost.log_warning") as mock_warn, \
             patch("app.api.v1.endpoints.intelipost.log_info") as mock_info:
            res = verify_intelipost_basic_auth(creds_bad, self.mock_db)
            self.assertIsNone(res)
            mock_warn.assert_called_once()
            warn_args_str = str(mock_warn.call_args)
            self.assertIn("ERR_INTELIPOST_AUTH_FAILED", warn_args_str)
            self.assertNotIn("wrong_secret_password", warn_args_str)
            self.assertNotIn("wrong_secret_password", str(mock_info.call_args_list))

        from app.api.v1.endpoints.intelipost import _processar_webhook_intelipost
        mock_query = MagicMock()
        mock_query.filter.return_value = mock_query
        mock_query.first.return_value = None
        self.mock_db.query.return_value = mock_query

        mock_request = MagicMock()
        mock_request.url = "http://testserver/api/v1/intelipost/webhook"
        mock_request.headers = {"authorization": "Basic c2VjcmV0X3Bhc3N3b3Jk", "user-agent": "Intelipost"}

        with patch("app.api.v1.endpoints.intelipost.log_info") as mock_info, \
             patch("app.api.v1.endpoints.intelipost.log_warning") as mock_warn:
            res = _processar_webhook_intelipost(
                request=mock_request,
                background_tasks=MagicMock(spec=BackgroundTasks),
                payload={"order_number": "NOT_FOUND_999", "shipment_order_id": "8888", "history": {"shipment_order_volume_state": "SHIPPED"}},
                db=self.mock_db,
                current_user=None,
            )
            self.assertEqual(res["status"], "warning")
            self.assertTrue(mock_info.called)
            mock_warn.assert_called_once()
            self.assertIn("ERR_INTELIPOST_WEBHOOK_FAILED", str(mock_warn.call_args))
            all_logged = str(mock_info.call_args_list) + str(mock_warn.call_args_list)
            self.assertNotIn("c2VjcmV0X3Bhc3N3b3Jk", all_logged)

    def test_extract_history_as_list_and_volume_array_and_root_state(self):
        """Testa extração flexível de history como list, shipment_order_volume_array e shipment_order_volume_state na raiz."""
        from app.api.v1.endpoints.intelipost import _processar_webhook_intelipost

        def make_pedido():
            p = MagicMock(spec=models.Pedido)
            p.id = 200
            p.id_empresa = 1
            p.id_sequencial = 200
            p.status_intelipost = "Em trânsito"
            p.situacao = models.PedidoSituacaoEnum.despachado
            p.intelipost_historico = []
            p.intelipost_tracking_code = None
            p.intelipost_tracking_url = None
            p.rastreio_enviado = True
            p.meli_order_id = None
            p.meli_pack_id = None
            p.meli_shipment_id = None
            p.shopee_order_sn = None
            p.origem_venda = "Loja"
            p.observacao = ""
            p.chave_acesso = None
            p.numero_nf = None
            p.data_entrega = None
            p.data_finalizacao = None
            p.data_despacho = None
            return p

        mock_user = MagicMock()
        mock_user.id_empresa = 1

        # 1. history como lista (deve pegar o evento mais recente por event_date_iso)
        p1 = make_pedido()
        q1 = MagicMock()
        q1.filter.return_value = q1
        q1.first.return_value = p1
        self.mock_db.query.return_value = q1

        payload_list = {
            "order_number": "VAR200N",
            "history": [
                {
                    "shipment_order_volume_state": "IN_TRANSIT",
                    "shipment_order_volume_state_localized": "Em trânsito",
                    "event_date_iso": "2026-10-28T09:00:00Z",
                },
                {
                    "shipment_order_volume_state": "DELIVERED",
                    "shipment_order_volume_state_localized": "Entregue",
                    "event_date_iso": "2026-10-28T15:00:00Z",
                    "tracking_code": "TRK_LIST",
                },
            ],
        }
        res1 = _processar_webhook_intelipost(MagicMock(), MagicMock(spec=BackgroundTasks), payload_list, self.mock_db, mock_user)
        self.assertEqual(res1["status"], "success")
        self.assertEqual(p1.status_intelipost, "Entregue")
        self.assertEqual(p1.situacao, models.PedidoSituacaoEnum.entregue)
        self.assertEqual(p1.intelipost_tracking_code, "TRK_LIST")

        # 2. shipment_order_volume_array sem history na raiz
        p2 = make_pedido()
        q2 = MagicMock()
        q2.filter.return_value = q2
        q2.first.return_value = p2
        self.mock_db.query.return_value = q2

        payload_vol = {
            "order_number": "VAR200N",
            "shipment_order_volume_array": [
                {
                    "shipment_order_volume_state": "TO_BE_DELIVERED",
                    "shipment_order_volume_state_localized": "Saiu para entrega",
                    "tracking_code": "TRK_VOL",
                    "tracking_url": "https://track.test/vol",
                    "event_date_iso": "2026-10-28T11:00:00Z",
                }
            ],
        }
        res2 = _processar_webhook_intelipost(MagicMock(), MagicMock(spec=BackgroundTasks), payload_vol, self.mock_db, mock_user)
        self.assertEqual(res2["status"], "success")
        self.assertEqual(p2.status_intelipost, "Saiu para entrega")
        self.assertEqual(p2.situacao, models.PedidoSituacaoEnum.saiu_para_entrega)
        self.assertEqual(p2.intelipost_tracking_code, "TRK_VOL")

        # 3. shipment_order_volume_state na raiz sem history e sem localized
        p3 = make_pedido()
        q3 = MagicMock()
        q3.filter.return_value = q3
        q3.first.return_value = p3
        self.mock_db.query.return_value = q3

        payload_root = {
            "order_number": "VAR200N",
            "shipment_order_volume_state": "DELIVERED",
        }
        res3 = _processar_webhook_intelipost(MagicMock(), MagicMock(spec=BackgroundTasks), payload_root, self.mock_db, mock_user)
        self.assertEqual(res3["status"], "success")
        self.assertEqual(p3.status_intelipost, "DELIVERED")
        self.assertEqual(p3.situacao, models.PedidoSituacaoEnum.entregue)

    def test_find_pedido_prefers_id_sequencial_avoids_suffix_concat_and_int32_overflow(self):
        """Testa que find_pedido não concatena sufixos (VAR3821-2 -> 3821), consulta id_sequencial antes de id, e evita overflow int32."""
        from app.api.v1.endpoints.intelipost import _processar_webhook_intelipost

        recorded_filters = []

        def make_query_side_effect(found_on_col=None):
            def query_fn(model):
                q = MagicMock()
                cols = []

                def filter_fn(*criteria):
                    for c in criteria:
                        if hasattr(c, "left") and hasattr(c, "right"):
                            cols.append((getattr(c.left, "key", str(c.left)), getattr(c.right, "value", None)))
                        else:
                            cols.append(("COMPOUND", str(c)))
                    return q

                def first_fn():
                    recorded_filters.append(list(cols))
                    if found_on_col and any(col == found_on_col for col, _ in cols):
                        p = MagicMock(spec=models.Pedido)
                        p.id = 99
                        p.id_empresa = 1
                        p.status_intelipost = "Em trânsito"
                        p.situacao = models.PedidoSituacaoEnum.despachado
                        p.intelipost_historico = []
                        p.intelipost_tracking_code = None
                        p.intelipost_tracking_url = None
                        p.rastreio_enviado = True
                        p.meli_order_id = None
                        p.meli_pack_id = None
                        p.meli_shipment_id = None
                        p.shopee_order_sn = None
                        p.origem_venda = "Loja"
                        p.observacao = ""
                        p.chave_acesso = None
                        p.numero_nf = None
                        return p
                    return None

                q.filter.side_effect = filter_fn
                q.first.side_effect = first_fn
                return q
            return query_fn

        mock_user = MagicMock()
        mock_user.id_empresa = 1

        # 1. VAR3821-2: deve tentar id_pedido_intelipost='VAR3821-2' e depois id_sequencial=3821 (NUNCA 38212 nem COMPOUND or_)
        recorded_filters.clear()
        self.mock_db.query.side_effect = make_query_side_effect(found_on_col="id_sequencial")
        _processar_webhook_intelipost(
            MagicMock(),
            MagicMock(spec=BackgroundTasks),
            {"order_number": "VAR3821-2", "history": {"shipment_order_volume_state": "DELIVERED"}},
            self.mock_db,
            mock_user,
        )
        flat_cols = [c for call_cols in recorded_filters for c in call_cols]
        self.assertIn(("id_pedido_intelipost", "VAR3821-2"), flat_cols)
        self.assertIn(("id_sequencial", 3821), flat_cols)
        self.assertFalse(any(col == "COMPOUND" for col, _ in flat_cols), f"Não deveria usar or_(): {flat_cols}")
        self.assertFalse(any(col == "id" for col, _ in flat_cols), "Não deveria consultar id se id_sequencial já encontrou")
        self.assertFalse(any(val == 38212 for _, val in flat_cols), "Não deveria concatenar sufixo -2 em 38212")

        # 2. Número maior que int32 max (2147483647): deve pular id_sequencial e id completamente
        recorded_filters.clear()
        self.mock_db.query.side_effect = make_query_side_effect(found_on_col=None)
        _processar_webhook_intelipost(
            MagicMock(),
            MagicMock(spec=BackgroundTasks),
            {"order_number": "2000018714798792", "shipment_order_id": "555", "history": {"shipment_order_volume_state": "DELIVERED"}},
            self.mock_db,
            mock_user,
        )
        flat_cols_big = [c for call_cols in recorded_filters for c in call_cols]
        self.assertIn(("id_pedido_intelipost", "2000018714798792"), flat_cols_big)
        self.assertFalse(any(col in ("id_sequencial", "id") for col, _ in flat_cols_big), f"Overflow int32 não deveria consultar id_sequencial/id: {flat_cols_big}")
        self.assertIn(("intelipost_id", "555"), flat_cols_big)

    def test_should_sync_triggers_ml_when_delivered_and_meli_status_not_delivered_yet(self):
        """Se status_intelipost já era 'Entregue', mas meli_status_envio ainda é 'shipped (out_for_delivery)', deve disparar sync ML."""
        from app.api.v1.endpoints.intelipost import _processar_webhook_intelipost

        mock_pedido = MagicMock(spec=models.Pedido)
        mock_pedido.id = 301
        mock_pedido.id_empresa = 1
        mock_pedido.id_sequencial = 301
        mock_pedido.status_intelipost = "Entregue"
        mock_pedido.situacao = models.PedidoSituacaoEnum.entregue
        mock_pedido.intelipost_historico = []
        mock_pedido.intelipost_tracking_code = "TRK301"
        mock_pedido.intelipost_tracking_url = "https://track.test/301"
        mock_pedido.rastreio_enviado = True
        mock_pedido.meli_order_id = "2000019999999999"
        mock_pedido.meli_status_envio = "shipped (out_for_delivery)"
        mock_pedido.shopee_order_sn = None
        mock_pedido.origem_venda = "Mercado Livre"
        mock_pedido.observacao = ""
        mock_pedido.chave_acesso = "123"
        mock_pedido.numero_nf = "100"
        mock_pedido.data_entrega = datetime(2026, 10, 28).date()
        mock_pedido.data_finalizacao = datetime(2026, 10, 28).date()

        mock_query = MagicMock()
        mock_query.filter.return_value = mock_query
        mock_query.first.return_value = mock_pedido
        self.mock_db.query.return_value = mock_query

        bg_tasks = MagicMock(spec=BackgroundTasks)
        mock_user = MagicMock()
        mock_user.id_empresa = 1

        payload = {
            "order_number": "VAR301N",
            "history": {
                "shipment_order_volume_state": "DELIVERED",
                "shipment_order_volume_state_localized": "Entregue",
                "event_date_iso": "2026-10-28T16:00:00Z",
            },
        }
        res = _processar_webhook_intelipost(MagicMock(), bg_tasks, payload, self.mock_db, mock_user)
        self.assertEqual(res["status"], "success")
        bg_tasks.add_task.assert_called_once()
        self.assertEqual(bg_tasks.add_task.call_args.args[0], _sync_meli_order_background)

    def test_duplicate_history_occurrence_still_retries_ml_delivered_sync(self):
        """Mesmo quando a ocorrência DELIVERED já está no histórico, se meli_status_envio ainda não é delivered, deve retentar sync ML."""
        from app.api.v1.endpoints.intelipost import _processar_webhook_intelipost

        mock_pedido = MagicMock(spec=models.Pedido)
        mock_pedido.id = 302
        mock_pedido.id_empresa = 1
        mock_pedido.id_sequencial = 302
        mock_pedido.status_intelipost = "Entregue"
        mock_pedido.situacao = models.PedidoSituacaoEnum.entregue
        mock_pedido.intelipost_tracking_code = "TRK302"
        mock_pedido.intelipost_tracking_url = "https://track.test/302"
        mock_pedido.intelipost_mensagem = "Entregue ao cliente"
        mock_pedido.intelipost_historico = [{
            "status": "Entregue",
            "state": "DELIVERED",
            "micro_state": None,
            "provider_message": "Entregue ao cliente",
            "event_date": "2026-10-28T16:00:00Z",
            "tracking_code": "TRK302",
            "tracking_url": "https://track.test/302",
            "volume_number": None,
            "recebido_em": "2026-10-28T16:01:00",
        }]
        mock_pedido.rastreio_enviado = True
        mock_pedido.meli_order_id = "2000019999999302"
        mock_pedido.meli_status_envio = "shipped (out_for_delivery)"
        mock_pedido.shopee_order_sn = None
        mock_pedido.origem_venda = "Mercado Livre"
        mock_pedido.observacao = ""

        mock_query = MagicMock()
        mock_query.filter.return_value = mock_query
        mock_query.first.return_value = mock_pedido
        self.mock_db.query.return_value = mock_query

        bg_tasks = MagicMock(spec=BackgroundTasks)
        mock_user = MagicMock()
        mock_user.id_empresa = 1

        payload = {
            "order_number": "VAR302N",
            "history": {
                "shipment_order_volume_state": "DELIVERED",
                "shipment_order_volume_state_localized": "Entregue",
                "provider_message": "Entregue ao cliente",
                "event_date_iso": "2026-10-28T16:00:00Z",
                "tracking_code": "TRK302",
                "tracking_url": "https://track.test/302",
            },
        }
        res = _processar_webhook_intelipost(MagicMock(), bg_tasks, payload, self.mock_db, mock_user)
        self.assertEqual(res["status"], "success")
        self.assertTrue(res.get("duplicada_ignorada"))
        self.assertEqual(len(mock_pedido.intelipost_historico), 1)
        self.mock_db.commit.assert_not_called()
        bg_tasks.add_task.assert_called_once()
        self.assertEqual(bg_tasks.add_task.call_args.args[0], _sync_meli_order_background)

    def test_ml_delivered_pending_distinguishes_to_be_delivered_undelivered_and_delivered(self):
        """Verifica que to_be_delivered/undelivered/not_delivered acionam sync ML, mas delivered(...) não aciona redundante."""
        from app.api.v1.endpoints.intelipost import _processar_webhook_intelipost

        def run_case(meli_status):
            mock_pedido = MagicMock(spec=models.Pedido)
            mock_pedido.id = 303
            mock_pedido.id_empresa = 1
            mock_pedido.id_sequencial = 303
            mock_pedido.status_intelipost = "Entregue"
            mock_pedido.situacao = models.PedidoSituacaoEnum.entregue
            mock_pedido.intelipost_historico = []
            mock_pedido.intelipost_tracking_code = "TRK303"
            mock_pedido.intelipost_tracking_url = "https://track.test/303"
            mock_pedido.rastreio_enviado = True
            mock_pedido.meli_order_id = "2000019999999303"
            mock_pedido.meli_status_envio = meli_status
            mock_pedido.shopee_order_sn = None
            mock_pedido.origem_venda = "Mercado Livre"
            mock_pedido.observacao = ""
            mock_pedido.chave_acesso = "123"
            mock_pedido.numero_nf = "100"
            mock_pedido.data_entrega = datetime(2026, 10, 28).date()
            mock_pedido.data_finalizacao = datetime(2026, 10, 28).date()

            mock_query = MagicMock()
            mock_query.filter.return_value = mock_query
            mock_query.first.return_value = mock_pedido
            self.mock_db.query.return_value = mock_query

            bg_tasks = MagicMock(spec=BackgroundTasks)
            mock_user = MagicMock()
            mock_user.id_empresa = 1

            payload = {
                "order_number": "VAR303N",
                "history": {
                    "shipment_order_volume_state": "DELIVERED",
                    "shipment_order_volume_state_localized": "Entregue",
                    "event_date_iso": "2026-10-28T16:00:00Z",
                },
            }
            _processar_webhook_intelipost(MagicMock(), bg_tasks, payload, self.mock_db, mock_user)
            return bg_tasks.add_task.call_count

        self.assertEqual(run_case("to_be_delivered"), 1)
        self.assertEqual(run_case("undelivered"), 1)
        self.assertEqual(run_case("not_delivered"), 1)
        self.assertEqual(run_case("delivered"), 0)
        self.assertEqual(run_case("delivered (fulfilled_feedback)"), 0)

    def test_extract_shipment_order_volume_state_history_array_and_mixed_naive_aware_dates(self):
        """Testa shipment_order_volume_state_history_array e ordenação UTC consistente entre datas naive e aware."""
        from app.api.v1.endpoints.intelipost import _extract_intelipost_event_fields

        # 1. shipment_order_volume_state_history_array dentro do primeiro volume
        payload_vol_hist = {
            "order_number": "VAR400N",
            "shipment_order_volume_array": [
                {
                    "tracking_code": "TRK_VHA",
                    "shipment_order_volume_state_history_array": [
                        {
                            "shipment_order_volume_state": "SHIPPED",
                            "shipment_order_volume_state_localized": "Despachado",
                            "event_date_iso": "2026-10-28T10:00:00Z",
                        },
                        {
                            "shipment_order_volume_state": "DELIVERED",
                            "shipment_order_volume_state_localized": "Entregue",
                            "event_date_iso": "2026-10-28T14:00:00Z",
                        },
                    ],
                }
            ],
        }
        fields1 = _extract_intelipost_event_fields(payload_vol_hist)
        self.assertEqual(fields1["status_encontrado"], "Entregue")
        self.assertEqual(fields1["tracking_code"], "TRK_VHA")

        # 2. Mistura de data naive (assumida UTC: 16:00Z) e aware (-03:00 -> 18:00Z): 15:00-03:00 é mais recente em UTC!
        payload_mixed_tz = {
            "order_number": "VAR401N",
            "history": [
                {
                    "shipment_order_volume_state": "IN_TRANSIT",
                    "shipment_order_volume_state_localized": "Em trânsito",
                    "event_date_iso": "2026-10-28T16:00:00",
                },
                {
                    "shipment_order_volume_state": "DELIVERED",
                    "shipment_order_volume_state_localized": "Entregue",
                    "event_date_iso": "2026-10-28T15:00:00-03:00",
                },
            ],
        }
        fields2 = _extract_intelipost_event_fields(payload_mixed_tz)
        self.assertEqual(fields2["status_encontrado"], "Entregue")
        self.assertIsNotNone(fields2["event_date_dt"].tzinfo)

    def test_find_pedido_fallback_from_id_sequencial_to_id(self):
        """Testa fallback de find_pedido() para models.Pedido.id quando id_sequencial retorna None."""
        from app.api.v1.endpoints.intelipost import _processar_webhook_intelipost

        recorded_filters = []

        def query_fn(model):
            q = MagicMock()
            cols = []

            def filter_fn(*criteria):
                for c in criteria:
                    if hasattr(c, "left") and hasattr(c, "right"):
                        cols.append((getattr(c.left, "key", str(c.left)), getattr(c.right, "value", None)))
                return q

            def first_fn():
                recorded_filters.append(list(cols))
                if any(col == "id" and val == 3821 for col, val in cols):
                    p = MagicMock(spec=models.Pedido)
                    p.id = 3821
                    p.id_empresa = 1
                    p.status_intelipost = "Em trânsito"
                    p.situacao = models.PedidoSituacaoEnum.despachado
                    p.intelipost_historico = []
                    p.intelipost_tracking_code = None
                    p.intelipost_tracking_url = None
                    p.rastreio_enviado = True
                    p.meli_order_id = None
                    p.meli_pack_id = None
                    p.meli_shipment_id = None
                    p.shopee_order_sn = None
                    p.origem_venda = "Loja"
                    p.observacao = ""
                    p.chave_acesso = None
                    p.numero_nf = None
                    return p
                return None

            q.filter.side_effect = filter_fn
            q.first.side_effect = first_fn
            return q

        self.mock_db.query.side_effect = query_fn
        mock_user = MagicMock()
        mock_user.id_empresa = 1

        res = _processar_webhook_intelipost(
            MagicMock(),
            MagicMock(spec=BackgroundTasks),
            {"order_number": "VAR3821N", "history": {"shipment_order_volume_state": "DELIVERED"}},
            self.mock_db,
            mock_user,
        )
        self.assertEqual(res["status"], "success")
        self.assertEqual(res["pedido_id"], 3821)
        flat_cols = [c for call_cols in recorded_filters for c in call_cols]
        idx_seq = next(i for i, c in enumerate(flat_cols) if c == ("id_sequencial", 3821))
        idx_id = next(i for i, c in enumerate(flat_cols) if c == ("id", 3821))
        self.assertLess(idx_seq, idx_id)

    def test_background_sync_tracks_meli_status_envio_in_last_synced_state(self):
        """_LAST_SYNCED_STATE deve incluir meli_status_envio para não descartar retry quando ML ainda não está delivered."""
        async def run_test():
            call_count = 0

            async def fake_update(pedido, *args, **kwargs):
                nonlocal call_count
                call_count += 1

            mock_session = MagicMock()
            mock_pedido = MagicMock()
            mock_pedido.situacao = models.PedidoSituacaoEnum.entregue
            mock_pedido.status_intelipost = "Entregue"
            mock_pedido.intelipost_tracking_code = "TRK889"
            mock_pedido.intelipost_tracking_url = "https://track.test/889"
            mock_pedido.rastreio_enviado = True
            mock_pedido.meli_status_envio = "shipped"
            mock_session.query.return_value.filter.return_value.first.return_value = mock_pedido

            with patch("app.core.db.database.SessionLocal", return_value=mock_session), \
                 patch("app.core.service.meli_service.MeliService.update_meli_order_status", side_effect=fake_update):
                await _sync_meli_order_background(889, 1)
                mock_pedido.meli_status_envio = "not_delivered"
                await _sync_meli_order_background(889, 1)

            self.assertEqual(call_count, 2)

        asyncio.run(run_test())

if __name__ == "__main__":
    unittest.main()

