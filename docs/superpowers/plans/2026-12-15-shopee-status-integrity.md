# Integridade de Envios, Recebimentos e Reconciliação de Status Shopee — Plano de Implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (or superpowers:executing-plans only if no subagent tool exists) to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Corrigir falhas silenciosas de envio de status/despacho/rastreio na Shopee, alinhar `generic.py`/`schemas.py`/`intelipost.py`/`nfe_service.py`, blindar o webhook com validação HMAC-SHA256 condicional, restringir status read-only no envio, adicionar reconciliação ativa (scheduler + endpoint) e substituir os mocks de `test_generic_shopee_triggers.py` por testes reais.

**Architecture:** As regras de negócio e chamadas OpenAPI v2 ficam centralizadas em `ShopeeService` (`backend/app/core/service/shopee_service.py`), com contratos explícitos consumidos por `generic.py`, `shopee.py`, `intelipost.py` e `nfe_service.py`. O recebimento passivo (`/shopee/webhook`) verifica assinatura HMAC-SHA256 quando o header `Authorization` está presente e o recebimento ativo (`reconciliar_pedidos_shopee_em_aberto` + `shopee_sync_scheduler_loop`) consulta `get_order_detail` em lote para pedidos Shopee em aberto, espelhando o padrão existente de `intelipost.py`.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy, Pydantic, Requests, Pytest, React (Vite)

**Spec:** `docs/superpowers/specs/2026-12-15-shopee-status-integrity-design.md`

## Global Constraints

- **Não alterar `Pedido.situacao`** em webhook (`process_shopee_webhook`) nem em reconciliação ativa (`reconciliar_pedidos_shopee_em_aberto`).
- **Não implementar cancelamento ERP -> Shopee** (`/api/v2/order/cancel_order`); status `CANCELLED`, `IN_CANCEL`, `UNPAID`, `TO_RETURN` são somente leitura da Shopee.
- **Assinatura HMAC-SHA256 condicional no webhook:** validar `Authorization` quando o header vier preenchido (`HTTP 401` se inválido); se ausente, registrar `log_warning` e processar normalmente.
- **Falha de `upload_xml` na NF-e não bloqueia `all_ok` / `expedicao`** em `nfe_service.py`.
- **`EncryptedString` não pode ser filtrado via `!= ""` em SQL** (Fernet usa IV aleatório); sempre validar credenciais/tokens em Python após consulta.

## Review Focus

- `update_tracking_status` recebendo HTTP `200` com `{"error": "", "message": "", "response": {"update_result": "failed"}}` (padrão real observado nos logs de produção): deve retornar `success=False` sem mutar `shopee_order_status` nem datas (exercitado na Task 1).
- Alteração de `Pedido.situacao` para `Entregue` em pedido Shopee com logística integrada (`is_ssl_channel=True`, `status="info"`): rollback pós-`crud.update` em `generic.py` não pode apagar `data_entrega`/`data_finalizacao` definidas pela `situacao` (exercitado na Task 2).
- Webhook `POST /api/v1/shopee/webhook` atrás de proxy reverso (`X-Forwarded-Proto: https`) ou com `SHOPEE_WEBHOOK_URL` configurada, recebendo JSON com floats/espaços preservados: validação HMAC precisa usar `await request.body()` bruto sem re-serialização (exercitado na Task 4).
- Reenvio duplicado de webhook ou ocorrência Intelipost após falha temporária da API Shopee: `_LAST_SYNCED_STATE` não pode suprimir retry após falha, e `shopee_historico` não pode duplicar eventos idênticos (exercitado nas Tasks 3 e 4).
- Scheduler global `reconciliar_pedidos_shopee_em_aberto` rodando com empresas sem token/config completa e mais de 50 pedidos abertos: deve pular empresas não conectadas e agrupar `order_sn`s em lotes de até 50 sem estourar limites da API (exercitado na Task 5).

---

### Task 1: Integridade, Prioridade, Retry HTTP e Lock de Token em `ShopeeService`

**Files:**
- Modify: `backend/app/core/service/shopee_service.py:1-208,1378-1944`
- Test: `backend/tests/test_shopee_service_status.py`
- Test: `backend/tests/test_shopee_arrange_shipment.py`

**Interfaces:**
- Produces in `backend/app/core/service/shopee_service.py`:
  - `SHOPEE_SENDABLE_STATUSES: set[str]` (`{"READY_TO_SHIP", "PROCESSED", "SHIPPED", "TO_CONFIRM_RECEIVE", "COMPLETED"}`)
  - `SHOPEE_READONLY_STATUSES: set[str]` (`{"CANCELLED", "IN_CANCEL", "UNPAID", "TO_RETURN"}`)
  - `ShopeeService._request_with_retry(self, method: str, url: str, max_retries: int = 2, **kwargs) -> requests.Response`
  - `ShopeeService.force_refresh_token(self) -> str` (protegido por `threading.Lock` por `id_empresa`)
  - `ShopeeService.update_tracking_status(...) -> Dict[str, Any]`
  - `ShopeeService.arrange_shipment(self, order_sn: str, pedido: models.Pedido = None) -> Dict[str, Any]`
  - `ShopeeService.update_shopee_order_status(self, pedido: models.Pedido, target_status: str = None, is_manual: bool = False) -> Dict[str, Any]`

- [ ] **Step 1: Escrever testes que falham em `backend/tests/test_shopee_service_status.py` e `backend/tests/test_shopee_arrange_shipment.py`**

Adicionar em `backend/tests/test_shopee_service_status.py`:

```python
    @patch("app.core.service.shopee_service.requests.post")
    def test_update_tracking_status_response_update_result_failed(self, mock_post):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "error": "",
            "message": "",
            "response": {"update_result": "failed"},
        }
        mock_resp.text = '{"error":"","message":"","response":{"update_result":"failed"}}'
        mock_post.return_value = mock_resp

        pedido = MagicMock(spec=models.Pedido)
        pedido.id = 10
        pedido.shopee_order_sn = "261130MGE2BC9N"
        pedido.shopee_order_status = "SHIPPED"
        pedido.shopee_historico = []
        pedido.data_entrega = None
        pedido.data_finalizacao = None

        res = self.service.update_tracking_status(
            order_sn="261130MGE2BC9N",
            logistics_status="logistics_delivery_done",
            pedido=pedido,
            is_manual=False,
        )

        self.assertFalse(res["success"])
        self.assertEqual(res["status"], "warning")
        self.assertEqual(pedido.shopee_order_status, "SHIPPED")
        self.assertIsNone(pedido.data_entrega)
        self.assertIsNone(pedido.data_finalizacao)
        self.assertFalse(pedido.shopee_historico[-1]["sucesso"])

    def test_update_shopee_order_status_blocks_readonly_statuses(self):
        pedido = MagicMock(spec=models.Pedido)
        pedido.id = 11
        pedido.shopee_order_sn = "261130READONLY"
        pedido.shopee_order_status = "READY_TO_SHIP"
        pedido.shopee_historico = []
        pedido.situacao = models.PedidoSituacaoEnum.expedicao

        res = self.service.update_shopee_order_status(pedido, target_status="CANCELLED", is_manual=True)

        self.assertFalse(res["success"])
        self.assertEqual(res["status"], "error")
        self.assertEqual(pedido.shopee_order_status, "READY_TO_SHIP")
        self.assertTrue(len(pedido.shopee_historico) >= 1)
        self.assertFalse(pedido.shopee_historico[-1]["sucesso"])

    @patch.object(ShopeeService, "get_shopee_order_detail", return_value={"order_status": "SHIPPED"})
    @patch.object(ShopeeService, "update_tracking_status")
    @patch.object(ShopeeService, "arrange_shipment")
    def test_manual_target_status_not_overridden_by_default_status(self, mock_arrange, mock_track, _mock_detail):
        mock_arrange.return_value = {"status": "success", "message": "ok"}
        mock_track.return_value = {"success": True, "status": "success", "message": "ok"}

        pedido = MagicMock(spec=models.Pedido)
        pedido.id = 12
        pedido.shopee_order_sn = "261130MANUAL01"
        pedido.shopee_order_status = "READY_TO_SHIP"
        pedido.situacao = models.PedidoSituacaoEnum.entregue
        pedido.status_intelipost = "Entregue"
        pedido.data_despacho = None
        pedido.data_entrega = None
        pedido.data_finalizacao = None

        res = self.service.update_shopee_order_status(pedido, target_status="SHIPPED", is_manual=True)

        self.assertTrue(res["success"])
        self.assertEqual(res["target_status"], "SHIPPED")
        mock_arrange.assert_called_once()
        mock_track.assert_called_once_with(
            order_sn="261130MANUAL01",
            logistics_status="logistics_pickup_done",
            pedido=pedido,
            is_manual=True,
        )

    @patch("app.core.service.shopee_service.requests.post")
    def test_ssl_channel_does_not_mutate_delivery_dates(self, mock_post):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"error": "logistics.error", "message": "logistics channel not support this action"}
        mock_resp.text = "error"
        mock_post.return_value = mock_resp

        pedido = MagicMock(spec=models.Pedido)
        pedido.id = 13
        pedido.shopee_order_sn = "261130SSL001"
        pedido.shopee_historico = []
        pedido.data_entrega = None
        pedido.data_finalizacao = None

        res = self.service.update_tracking_status(
            order_sn="261130SSL001",
            logistics_status="logistics_delivery_done",
            pedido=pedido,
            is_manual=False,
        )

        self.assertFalse(res["success"])
        self.assertEqual(res["status"], "info")
        self.assertIsNone(pedido.data_entrega)
        self.assertIsNone(pedido.data_finalizacao)
```

Adicionar em `backend/tests/test_shopee_arrange_shipment.py`:

```python
    @patch.object(ShopeeService, "update_tracking_status")
    @patch.object(ShopeeService, "arrange_shipment")
    def test_shipped_aborts_pickup_when_arrange_shipment_warns_in_ready_to_ship(self, mock_arrange, mock_track):
        mock_arrange.return_value = {"status": "warning", "message": "Sem método disponível", "data": {}}
        pedido = MagicMock(spec=models.Pedido)
        pedido.id = 99
        pedido.shopee_order_sn = "261130ARRWARN"
        pedido.shopee_order_status = "READY_TO_SHIP"
        pedido.situacao = models.PedidoSituacaoEnum.despachado
        pedido.status_intelipost = None
        pedido.data_despacho = None

        res = self.service.update_shopee_order_status(pedido, target_status="SHIPPED", is_manual=False)

        self.assertFalse(res["success"])
        self.assertEqual(res["status"], "warning")
        mock_track.assert_not_called()
        self.assertIsNone(pedido.data_despacho)
```

- [ ] **Step 2: Rodar testes para confirmar que falham**

Run: `python -m pytest -v tests/test_shopee_service_status.py tests/test_shopee_arrange_shipment.py` (em `backend/`)
Expected: FAIL nos 5 novos testes.

- [ ] **Step 3: Implementar correções em `backend/app/core/service/shopee_service.py`**

1. Definir `SHOPEE_SENDABLE_STATUSES` e `SHOPEE_READONLY_STATUSES`, cache de locks `_TOKEN_REFRESH_LOCKS: Dict[int, threading.Lock]` e `_TOKEN_REFRESH_LOCKS_GUARD = threading.Lock()`.
2. Implementar `_request_with_retry(self, method: str, url: str, max_retries: int = 2, **kwargs) -> requests.Response` tratando `requests.Timeout`, `requests.ConnectionError`, HTTP `429` e `5xx` com backoff (`0.5 * (attempt + 1)`), usando-o nas chamadas HTTP de `ShopeeService` (`get_shopee_order_detail`, `arrange_shipment`, `update_tracking_status`, `upload_xml`, `force_refresh_token`).
3. Envolver `force_refresh_token` com o lock de `self.id_empresa` e revalidar `self.db.refresh(self.config)` / `token_expires_at` antes de chamar `/api/v2/auth/access_token/get`.
4. Em `update_tracking_status` (`L1598-1648`): extrair `response.update_result`; considerar `update_result != "failed"` em `is_success`; se `update_result == "failed"`, retornar `status_res = "error" if is_manual else "warning"` sem mutar status/datas; remover preenchimento de `data_entrega`/`data_finalizacao` dentro do ramo `elif is_ssl_channel:`.
5. Em `arrange_shipment`: quando `resp_param`/`methods`/`resp_ship` retornar `warning` ou `error` e `pedido` estiver presente, registrar ocorrência em `shopee_historico` via `_add_shopee_history_entry` (`sucesso=False`, `status_retorno=status`).
6. Em `update_shopee_order_status`:
   - Guardar `manual_target_provided = bool(target_status)`.
   - Avaliar regras e `default_status` somente quando `not manual_target_provided` (e aplicar `default_status` quando nenhuma regra casou ou `default_prio > target_prio` apenas em modo automático).
   - Se `target_shopee_status` normalizado estiver em `SHOPEE_READONLY_STATUSES`, gravar histórico se `is_manual=True` e retornar `{"success": False, "status": "error" if is_manual else "skipped", "message": ...}`.
   - Se `not target_shopee_status`, retornar `{"success": True, "status": "skipped", "message": ...}` antes de consultar `get_order_detail`.
   - No bloco `PROCESSED`/`SHIPPED`: se `ship_result.get("status") in ("warning", "error")` e `str(getattr(pedido, "shopee_order_status", "") or "").upper() in ("", "UNPAID", "INVOICE_PENDING", "READY_TO_SHIP")`, abortar retornando `{"success": False, "status": ship_result["status"], "message": ship_result["message"], "target_status": target_shopee_status, "ship_result": ship_result}` sem chamar `update_tracking_status` nem preencher `data_despacho`. Caso `pickup_result` falhe (`not pickup_result.get("success")`), propagar falha se `is_manual` ou se `ship_result.get("status") != "success"`.
   - Substituir `except Exception: pass` em `L1727` e `L1917` por `self.db.rollback()` + `logger.warning(...)`.

- [ ] **Step 4: Rodar testes para verificar aprovação**

Run: `python -m pytest -v tests/test_shopee_service_status.py tests/test_shopee_arrange_shipment.py`
Expected: PASS (todos os testes verdes).

- [ ] **Step 5: Commit**

```bash
git add backend/app/core/service/shopee_service.py backend/tests/test_shopee_service_status.py backend/tests/test_shopee_arrange_shipment.py
git commit -m "fix(shopee): detect update_result failed, respect manual targets and harden retries"
```

---

### Task 2: Schemas (`PedidoUpdate`), `generic.py` (`PUT` + `batch-update`) e Testes Reais de Integração

**Files:**
- Modify: `backend/app/core/db/schemas.py:820-832`
- Modify: `backend/app/api/v1/endpoints/generic.py:3185-3328,3600-3634,3861-3943`
- Modify: `backend/tests/test_generic_shopee_triggers.py` (reescrever para testar endpoints reais)

**Interfaces:**
- Consumes from Task 1: `ShopeeService.update_shopee_order_status`, `ShopeeService.send_shopee_tracking_link`
- Produces in `backend/app/core/db/schemas.py`: `PedidoUpdate` contendo `shopee_order_sn`, `shopee_order_status`, `shopee_buyer_username`, `shopee_tracking_number`, `shopee_shipping_carrier` (`Optional[str] = None`).
- Produces in `backend/app/api/v1/endpoints/generic.py`:
  - `PUT /api/v1/generic/pedidos/{id}` com rollback/400 em falha manual (`"Erro ao alterar status na Shopee: ..."`), sincronização de `validated_data` em sucesso manual, snapshot de `old_dates` após `crud.update` e header `X-Shopee-Sync-Warning` em falha automática.
  - `PUT /api/v1/generic/pedidos/batch-update` avaliando `ShopeeConfiguracao.regras_atualizacao_status` e `campo_link_rastreio`, restaurando `shopee_order_status` em falha e retornando `shopee_sync_warnings`.

- [ ] **Step 1: Reescrever `backend/tests/test_generic_shopee_triggers.py` usando `TestClient` real e SQLite in-memory**

Escrever testes que exercitam de verdade `PUT /api/v1/generic/pedidos/{id}` e `PUT /api/v1/generic/pedidos/batch-update` (override de `get_db` e `get_current_active_user`, patch apenas em `ShopeeService.update_shopee_order_status` / `send_shopee_tracking_link`):
1. `test_manual_shopee_status_failure_returns_400_and_keeps_old_status`: `PUT /api/v1/generic/pedidos/1` com `{"shopee_order_status": "SHIPPED"}` quando `ShopeeService.update_shopee_order_status` retorna `{"success": False, "status": "error", "message": "Erro na API"}` -> retorna `400`, `detail` inicia com `"Erro ao alterar status na Shopee: "`, e no banco `shopee_order_status` permanece `"READY_TO_SHIP"`.
2. `test_manual_shopee_status_success_syncs_validated_data_and_persists`: `PUT /api/v1/generic/pedidos/1` com `{"shopee_order_status": "SHIPPED"}` quando mock muta `pedido.shopee_order_status = "PROCESSED"` e `pedido.shopee_tracking_number = "BR123"` -> retorna `200` e no banco fica `"PROCESSED"` (não sobrescrito por `"SHIPPED"`) e `"BR123"`.
3. `test_auto_trigger_ssl_info_does_not_wipe_erp_entregue_dates`: `PUT /api/v1/generic/pedidos/1` com `{"situacao": "Entregue"}` quando `ShopeeService.update_shopee_order_status` retorna `{"success": False, "status": "info", "message": "Logística integrada"}` -> retorna `200`, `data_entrega` e `data_finalizacao` preenchidas pela `situacao` permanecem no banco e `X-Shopee-Sync-Warning` não é emitido para `"info"`.
4. `test_auto_trigger_warning_restores_status_and_sets_warning_header`: `PUT /api/v1/generic/pedidos/1` alterando coluna customizada de `regras_atualizacao_status` (ex.: `status_intelipost: "Despachado"`) com retorno `{"success": False, "status": "warning", "message": "Falha despacho"}` -> restaura `shopee_order_status` anterior e expõe header `X-Shopee-Sync-Warning`.
5. `test_batch_update_shopee_rule_column_and_warning_propagation`: `PUT /api/v1/generic/pedidos/batch-update` alterando `status_intelipost` (e outro cenário alterando `campo_link_rastreio`) -> dispara `ShopeeService` para pedidos Shopee, restaura `shopee_order_status` em falha `"warning"` e retorna `shopee_sync_warnings` no JSON.

- [ ] **Step 2: Rodar `test_generic_shopee_triggers.py` para confirmar que falha antes da implementação**

Run: `python -m pytest -v tests/test_generic_shopee_triggers.py`
Expected: FAIL (por falta dos campos em `PedidoUpdate`, ausência de `X-Shopee-Sync-Warning`, falta de checagem de retorno em `batch-update`, e texto de `detail`).

- [ ] **Step 3: Atualizar `schemas.py` e `generic.py`**

1. Em `backend/app/core/db/schemas.py:821-832`: adicionar em `PedidoUpdate`:
   - `shopee_order_sn: Optional[str] = None`
   - `shopee_order_status: Optional[str] = None`
   - `shopee_buyer_username: Optional[str] = None`
   - `shopee_tracking_number: Optional[str] = None`
   - `shopee_shipping_carrier: Optional[str] = None`
2. Em `backend/app/api/v1/endpoints/generic.py`:
   - No `PUT /pedidos/{id}` manual (`L3613-3633`): em falha, fazer `db.rollback()` e levantar `HTTPException(400, detail=f"Erro ao alterar status na Shopee: {msg_err}")`; em sucesso, sincronizar `validated_data.shopee_order_status`, `shopee_tracking_number`, `shopee_shipping_carrier`, `data_despacho`, `data_entrega`, `data_finalizacao` a partir de `db_obj`.
   - No `PUT /pedidos/{id}` automático (`L3874-3895`): capturar `old_shopee_dates = {f: getattr(item, f, None) for f in ("data_despacho", "data_entrega", "data_finalizacao")}` **após `crud.update`** (logo antes de `shopee_svc.update_shopee_order_status`); se `not res_auto.get("success")` e `res_auto.get("status") not in ("skipped", "info")`, restaurar `old_shopee_order_status` e `old_shopee_dates`, commitar, registrar `log_error` e definir `response.headers["X-Shopee-Sync-Warning"]` + `Access-Control-Expose-Headers` (combinando com `X-Meli-Sync-Warning` se presente).
   - No `PUT /pedidos/{id}` rastreio (`L3928-3942`): capturar `track_res = shopee_svc.send_shopee_tracking_link(...)`; se `not track_res.get("success")` e `track_res.get("status") not in ("skipped", "info")`, chamar `log_error(..., ShopeeErrorCode.TRACKING_FAILED, ...)`.
   - No `PUT /pedidos/batch-update` (`L3185-3328`): carregar `shopee_cfg` (`ShopeeConfiguracao`), extrair `shopee_rule_cols` e `shopee_campo_rastreio`, capturar `old_shopee_status_by_id` e `old_shopee_tracking_by_id` antes do update, incluir `should_sync_shopee_status` e `should_sync_shopee_tracking` no gate da `L3249`, checar retorno de `shopee_svc.update_shopee_order_status(item, is_manual=False)` restaurando `shopee_order_status` + preenchendo `shopee_sync_warnings` em erro/warning, disparar `send_shopee_tracking_link` quando `shopee_campo_rastreio` mudar e `not item.rastreio_enviado`, e incluir `resp_payload["shopee_sync_warnings"]` quando não vazio.

- [ ] **Step 4: Rodar testes para verificar aprovação**

Run: `python -m pytest -v tests/test_generic_shopee_triggers.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/core/db/schemas.py backend/app/api/v1/endpoints/generic.py backend/tests/test_generic_shopee_triggers.py
git commit -m "fix(shopee): align PedidoUpdate, generic PUT/batch-update sync and add real endpoint tests"
```

---

### Task 3: Endpoints Dedicados (`shopee.py`), Cache Intelipost (`intelipost.py`) e NF-e (`nfe_service.py`)

**Files:**
- Modify: `backend/app/api/v1/endpoints/shopee.py:253-347`
- Modify: `backend/app/api/v1/endpoints/intelipost.py:328-388,1465-1467`
- Modify: `backend/app/core/service/nfe_service.py:2218-2245,4169-4198,5179-5200`
- Create: `backend/tests/test_shopee_integrations_sync.py`

**Interfaces:**
- Consumes from Task 1: `ShopeeService.update_shopee_order_status`, `ShopeeService.send_shopee_tracking_link`, `ShopeeService.upload_xml`
- Produces in `backend/app/api/v1/endpoints/intelipost.py`:
  - `_run_shopee_sync_sync(pedido_id: int, id_empresa: int, tracking_url: Optional[str] = None) -> bool`
  - `_sync_shopee_order_background(pedido_id: int, id_empresa: int, tracking_url: Optional[str] = None) -> bool`
- Produces in `backend/app/core/service/nfe_service.py`:
  - `self._last_shopee_res: Optional[Dict[str, Any]]` com `"success": bool` em `_executar_integracoes_faturamento` e chave `"shopee": shopee_res` no retorno de `emitir_nfe`.

- [ ] **Step 1: Criar `backend/tests/test_shopee_integrations_sync.py` com testes falhando**

Cobrir:
1. `POST /api/v1/shopee/pedidos/{id}/atualizar-status` e `/confirmar-entrega`: verificam que `update_shopee_order_status` é chamado com `is_manual=True` e que `/confirmar-entrega` retorna `"success": False` quando o serviço retorna `{"success": False, "status": "info"}`.
2. `_run_shopee_sync_sync` em `intelipost.py`: quando `update_shopee_order_status` retorna `{"success": False, "status": "warning"}`, `_run_shopee_sync_sync` retorna `False` e **não** grava `_LAST_SYNCED_STATE[("shopee", pedido_id)]`; quando retorna `{"success": True}`, grava `current_state` incluindo `shopee_order_status` e `rastreio_enviado`.
3. `NFeService._executar_integracoes_faturamento` + `emitir_nfe`: captura erro de `upload_xml` (`{"status": "error"}`) em `self._last_shopee_res`, registra `NfeErrorCode.TRANSMISSAO_SHOPEE_FAILED`, **não** bloqueia transição para `PedidoSituacaoEnum.expedicao`, e dispara `ShopeeService.update_shopee_order_status(pedido, is_manual=False)` após avançar para `expedicao`.

- [ ] **Step 2: Rodar teste para confirmar falha**

Run: `python -m pytest -v tests/test_shopee_integrations_sync.py`
Expected: FAIL.

- [ ] **Step 3: Implementar ajustes em `shopee.py`, `intelipost.py` e `nfe_service.py`**

1. `backend/app/api/v1/endpoints/shopee.py:272,274,341,343`: passar `is_manual=True` em ambas chamadas e usar `bool(res.get("success"))`.
2. `backend/app/api/v1/endpoints/intelipost.py:328-388,1465-1467`:
   - Incluir `str(getattr(pedido, "shopee_order_status", "") or "").strip()` e `bool(getattr(pedido, "rastreio_enviado", False))` em `current_state`.
   - Checar `status_res = shopee_svc.update_shopee_order_status(pedido, is_manual=False)` e `track_res` (quando aplicável); definir `status_ok = bool(status_res.get("success")) or status_res.get("status") in ("info", "skipped")` e `track_ok = True` (ou se chamado: `bool(track_res.get("success")) or track_res.get("status") in ("info", "skipped")`). Só gravar `_LAST_SYNCED_STATE` e retornar `True` quando `status_ok and track_ok`; caso contrário retornar `False`.
   - Retornar o `bool` de `_run_shopee_sync_sync` em `_sync_shopee_order_background` e atualizar `shopee_synced = (await _sync_shopee_order_background(...)) is True` na `L1466-1467`.
3. `backend/app/core/service/nfe_service.py`:
   - Em `_executar_integracoes_faturamento` (`L5179-5199`): capturar `res_xml = shopee_service.upload_xml(...)`, setar `self._last_shopee_res = {"success": res_xml.get("status") == "success", **res_xml}` (ou `{"success": False, "status": "error", "message": str(e)}` no `except`), e chamar `log_error(..., NfeErrorCode.TRANSMISSAO_SHOPEE_FAILED, ...)` em caso de falha.
   - Em `emitir_nfe` (`L2218-2245` e `L4169-4198`): inicializar `self._last_shopee_res = None`, retornar `"shopee": shopee_res` no dict final (sem adicionar `shopee_ok` em `all_ok`) e, quando `pedido.situacao == PedidoSituacaoEnum.expedicao` em pedido Shopee, disparar `ShopeeService(self.db, self.id_empresa).update_shopee_order_status(pedido, is_manual=False)` dentro de `try/except` com `log_error`.

- [ ] **Step 4: Rodar testes para verificar aprovação**

Run: `python -m pytest -v tests/test_shopee_integrations_sync.py tests/test_intelipost_reconciliation.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/api/v1/endpoints/shopee.py backend/app/api/v1/endpoints/intelipost.py backend/app/core/service/nfe_service.py backend/tests/test_shopee_integrations_sync.py
git commit -m "fix(shopee): fix manual endpoints, intelipost sync cache and NFe integration"
```

---

### Task 4: Blindagem HMAC-SHA256 Condicional, Tenant Isolation e Deduplicação no Webhook

**Files:**
- Modify: `backend/app/api/v1/endpoints/shopee.py:349-398`
- Modify: `backend/app/core/service/shopee_service.py:2119-2305`
- Modify: `backend/tests/test_shopee_webhook.py`

**Interfaces:**
- Produces in `backend/app/core/service/shopee_service.py`:
  - `ShopeeService.verify_webhook_signature(partner_key: str, callback_url: str, raw_body: bytes, signature: str) -> bool` (`@staticmethod`)
  - `ShopeeService.process_shopee_webhook(self, payload: dict) -> Dict[str, Any]` (isolado por `id_empresa`, sem mutar `Pedido.situacao`, atualizando rastreio novo e deduplicando `shopee_historico`)
- Produces in `backend/app/api/v1/endpoints/shopee.py`:
  - `POST /api/v1/shopee/webhook` lendo `raw_body = await request.body()`, validando `Authorization` quando presente (HTTP `401` em falha) e logando warning quando ausente.

- [ ] **Step 1: Adicionar novos cenários de teste em `backend/tests/test_shopee_webhook.py`**

Adicionar testes para:
1. `test_webhook_http_valid_hmac_signature_returns_200`: calcula `HMAC-SHA256(partner_key, f"{url}|{raw_body}")` e envia em `Authorization` -> retorna `200` e processa evento.
2. `test_webhook_http_invalid_hmac_signature_returns_401`: envia `Authorization: bad_sig` -> retorna `401` e **não** chama `process_shopee_webhook`.
3. `test_webhook_http_missing_signature_logs_warning_and_processes_200`: envia sem `Authorization` -> chama `log_warning`, retorna `200` e processa.
4. `test_webhook_code_3_cancelled_preserves_pedido_situacao`: recebe `CANCELLED` em `code == 3` para pedido com `situacao=PedidoSituacaoEnum.faturamento` -> `shopee_order_status` vira `"CANCELLED"`, mas `pedido.situacao` permanece `faturamento`.
5. `test_webhook_code_4_overwrites_old_tracking_and_deduplicates_history`: recebe `code == 4` com novo `tracking_no="NEW999"` quando já havia `"OLD111"` -> atualiza para `"NEW999"`; chamar novamente com o mesmo payload/timestamp não adiciona segunda entrada duplicada em `shopee_historico`.
6. `test_webhook_does_not_match_by_id_sequencial_or_other_empresa`: `order_sn="42"` não encontra pedido apenas por `id_sequencial == 42` nem sem filtro de `id_empresa`.

- [ ] **Step 2: Rodar `test_shopee_webhook.py` para confirmar falha nos novos testes**

Run: `python -m pytest -v tests/test_shopee_webhook.py`
Expected: FAIL nos 6 novos testes.

- [ ] **Step 3: Implementar validações no endpoint e em `process_shopee_webhook`**

1. Em `ShopeeService.verify_webhook_signature(partner_key, callback_url, raw_body, signature) -> bool`:
   - Comparar via `hmac.compare_digest` o hex digest de `hmac.new(partner_key.encode("utf-8"), callback_url.encode("utf-8") + b"|" + raw_body, hashlib.sha256).hexdigest()` com `signature.strip().lower()`.
2. Em `backend/app/api/v1/endpoints/shopee.py:receber_webhook_shopee`:
   - Mudar assinatura para `async def receber_webhook_shopee(request: Request, db: Session = Depends(get_db))` (mantendo leitura bruta `raw_body = await request.body()` e `json.loads(raw_body.decode("utf-8"))`).
   - Remover bloco `if not id_empresa:` duplicado (`L386-388`).
   - Se `auth_header = request.headers.get("Authorization")` estiver presente:
     - Validar contra `cfg.partner_key` usando `SHOPEE_WEBHOOK_URL` (se definida em `os.getenv`), `str(request.url)` e variante com `X-Forwarded-Proto` (se diferir do esquema da request). Se `not id_empresa`, sem `partner_key`, ou nenhuma URL bater na assinatura: registrar `log_warning(..., ShopeeErrorCode.WEBHOOK_SIGNATURE_INVALID, ...)` e levantar `HTTPException(status_code=401, detail="Assinatura webhook Shopee inválida.")`.
   - Se `auth_header` estiver ausente: chamar `log_warning("SHOPEE", "webhook", "receber_webhook_shopee", LogStatus.INFO, ...)` indicando ausência de assinatura e continuar.
3. Em `ShopeeService.process_shopee_webhook`:
   - Remover queries sem `id_empresa` (`L2151-2154`, `L2162-2165`) e remover `id_sequencial == int(order_sn)` (`L2167-2171`).
   - Em `code == 4` (`L2255`): atualizar `pedido.shopee_tracking_number = str(tracking_no).strip()` sempre que `tracking_no` não vazio diferir do atual.
   - Antes de `_add_shopee_history_entry`, verificar se já existe entrada recente em `pedido.shopee_historico` com mesma combinação `(origem="webhook_shopee", code=code, data_evento=data_evento, status_shopee=..., logistics_status=logistics_status, tracking_number=...)`; se existir, pular duplicata e retornar sucesso com `"deduplicated": True`.
   - No `try/except` final (`L2292-2297`): em exceção, executar `self.db.rollback()` e `log_error`.

- [ ] **Step 4: Rodar `test_shopee_webhook.py` para verificar aprovação**

Run: `python -m pytest -v tests/test_shopee_webhook.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/api/v1/endpoints/shopee.py backend/app/core/service/shopee_service.py backend/tests/test_shopee_webhook.py
git commit -m "feat(shopee): add conditional HMAC webhook validation, tenant isolation and deduplication"
```

---

### Task 5: Reconciliação Ativa Shopee (Batch `get_order_detail`, Scheduler e `/shopee/sync`)

**Files:**
- Modify: `backend/app/core/service/shopee_service.py:1376+`
- Modify: `backend/app/api/v1/endpoints/shopee.py:171-190,397+`
- Modify: `backend/app/main.py:80-88`
- Create: `backend/tests/test_shopee_reconciliation.py`

**Interfaces:**
- Produces in `backend/app/core/service/shopee_service.py`:
  - `ShopeeService.get_shopee_orders_details_batch(self, order_sns: List[str]) -> Dict[str, Dict[str, Any]]` (chunking de até 50 `order_sn`s por request)
  - `ShopeeService.reconcile_order_from_detail(self, pedido: models.Pedido, detail: Dict[str, Any]) -> bool` (atualiza `shopee_order_status`, `shopee_tracking_number`, `shopee_shipping_carrier`, datas e `shopee_historico` com `origem="polling_shopee"`, **sem alterar `Pedido.situacao`**)
- Produces in `backend/app/api/v1/endpoints/shopee.py`:
  - `reconciliar_pedidos_shopee_em_aberto(db: Session, id_empresa: Optional[int] = None, limit: int = 50) -> Dict[str, Any]` (`async`)
  - `POST /api/v1/shopee/pedidos/reconciliar-ativos`
  - `POST /api/v1/shopee/sync` executando validação de token + reconciliação dos pedidos abertos da empresa
  - `shopee_sync_scheduler_loop()` e `start_shopee_sync_scheduler()` (env `SHOPEE_SYNC_INITIAL_DELAY_SECONDS=90`, `SHOPEE_SYNC_INTERVAL_SECONDS=1800`)
- Consumes in `backend/app/main.py`: `start_shopee_sync_scheduler()` em `on_startup()`.

- [ ] **Step 1: Criar `backend/tests/test_shopee_reconciliation.py` com testes falhando**

Cobrir:
1. `test_get_shopee_orders_details_batch_chunks_50_orders`: passando 60 `order_sn`s, faz 2 chamadas `GET /api/v2/order/get_order_detail` (50 + 10) e retorna mapa `{order_sn: order_dict}`.
2. `test_reconciliar_pedidos_shopee_em_aberto_updates_status_and_preserves_situacao`: SQLite in-memory com 2 pedidos abertos (`READY_TO_SHIP`, `SHIPPED`) e 1 `COMPLETED`; `get_shopee_orders_details_batch` retorna `SHIPPED` e `COMPLETED` com `tracking_number`; confirma que apenas os 2 abertos foram consultados, `shopee_order_status`/datas/histórico (`origem="polling_shopee"`) foram atualizados e `Pedido.situacao` permaneceu inalterada.
3. `test_reconciliar_skips_incomplete_configs_in_global_mode`: empresa com `access_token=None` ou `shop_id=None` é ignorada no filtro Python de `EncryptedString` sem quebrar o ciclo.
4. `test_post_shopee_sync_and_reconciliar_ativos_endpoints`: verifica retorno estruturado `{message, consultados, atualizados}` em `POST /api/v1/shopee/sync` e `POST /api/v1/shopee/pedidos/reconciliar-ativos`.

- [ ] **Step 2: Rodar `test_shopee_reconciliation.py` para confirmar falha**

Run: `python -m pytest -v tests/test_shopee_reconciliation.py`
Expected: FAIL.

- [ ] **Step 3: Implementar batch, reconciliação e scheduler**

1. Em `ShopeeService`:
   - `get_shopee_orders_details_batch(order_sns)`: normalizar lista única não vazia, quebrar em chunks de 50, chamar `_request_with_retry("GET", ...)` em `/api/v2/order/get_order_detail` com `order_sn_list=",".join(chunk)` e `response_optional_fields="order_status,tracking_number,shipping_carrier,package_list,recipient_address"`.
   - `reconcile_order_from_detail(pedido, detail)`: comparar status, rastreio e transportadora atuais; se houver mudança, atualizar campos + datas (`data_despacho` em `SHIPPED`/`TO_CONFIRM_RECEIVE`/`COMPLETED`, `data_entrega`/`data_finalizacao` em `COMPLETED`/`TO_CONFIRM_RECEIVE`), registrar entrada em `shopee_historico` com `"origem": "polling_shopee"` e retornar `True` (ou `False` se nada mudou). Nunca alterar `pedido.situacao`.
2. Em `backend/app/api/v1/endpoints/shopee.py`:
   - Implementar `_SHOPEE_LAST_POLLED_AT: Dict[int, float]`, `reconciliar_pedidos_shopee_em_aberto(db, id_empresa=None, limit=50)` (carregando empresas conectadas em Python por causa de `EncryptedString`, ordenando por `_SHOPEE_LAST_POLLED_AT`, consultando em lote por empresa e gravando commit por pedido alterado).
   - Adicionar `POST /shopee/pedidos/reconciliar-ativos` (`async def`) e converter `POST /shopee/sync` (`sync_shopee`) para `async def sync_shopee(...)` validando o token + chamando `await reconciliar_pedidos_shopee_em_aberto(db, id_empresa=current_user.id_empresa, limit=50)`.
   - Implementar `shopee_sync_scheduler_loop()` e `start_shopee_sync_scheduler()` seguindo exatamente o padrão de `intelipost_sync_scheduler_loop`.
3. Em `backend/app/main.py:on_startup`: importar e chamar `start_shopee_sync_scheduler()` (e atualizar `test_main_startup_and_middleware.py` se houver mock estrito de startup — verificar rodando o teste).

- [ ] **Step 4: Rodar testes**

Run: `python -m pytest -v tests/test_shopee_reconciliation.py tests/test_main_startup_and_middleware.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/core/service/shopee_service.py backend/app/api/v1/endpoints/shopee.py backend/app/main.py backend/tests/test_shopee_reconciliation.py
git commit -m "feat(shopee): add active order status reconciliation, /sync polling and scheduler"
```

---

### Task 6: Frontend (`ShopeeStatusRulesInput.jsx`) e Verificação Ponta a Ponta

**Files:**
- Modify: `frontend/src/components/ui/ShopeeStatusRulesInput.jsx:7-18,163`
- Modify: `backend/tests/test_shopee_metadata.py` (confirmar que metadado `Pedido.shopee_order_status` mantém 9 opções de leitura e validar regra)

**Interfaces:**
- Produces in `frontend/src/components/ui/ShopeeStatusRulesInput.jsx`: `STATUS_SHOPEE_OPTIONS` contendo exclusivamente os 5 status enviáveis (`READY_TO_SHIP`, `PROCESSED`, `SHIPPED`, `TO_CONFIRM_RECEIVE`, `COMPLETED`).

- [ ] **Step 1: Atualizar `frontend/src/components/ui/ShopeeStatusRulesInput.jsx` e `backend/tests/test_shopee_metadata.py`**

1. Restringir `STATUS_SHOPEE_OPTIONS` (`L7-17`) para apenas os 5 status enviáveis: `READY_TO_SHIP`, `PROCESSED`, `SHIPPED`, `TO_CONFIRM_RECEIVE`, `COMPLETED`.
2. Em `L163`, trocar `item.status_shopee || item.status_meli || 'SHIPPED'` por `item.status_shopee || 'SHIPPED'` (e normalizar eventuais regras legadas com `status_meli` no `useEffect` de leitura `L38-46` antes de popular `rules`).
3. Em `backend/tests/test_shopee_metadata.py`, manter a verificação das 9 opções de leitura em `Pedido.shopee_order_status` e adicionar asserção garantindo que `SHOPEE_SENDABLE_STATUSES` (5) e `SHOPEE_READONLY_STATUSES` (4) são disjuntos e cobrem exatamente os 9 status do modelo.

- [ ] **Step 2: Validar lint/build do frontend (sem sujar `frontend/dist/`) e toda a suíte pytest Shopee + relacionados**

Run (em `frontend/`): `npx eslint src/components/ui/ShopeeStatusRulesInput.jsx && npx vite build --outDir .tmp_dist_check` (remover `.tmp_dist_check` após validar).
Expected: Exit code `0` sem erros ou warnings de ESLint/Vite.

Run (em `backend/`):
`python -m pytest -v tests/test_generic_shopee_triggers.py tests/test_shopee_arrange_shipment.py tests/test_shopee_metadata.py tests/test_shopee_order_payment.py tests/test_shopee_service_status.py tests/test_shopee_webhook.py tests/test_shopee_integrations_sync.py tests/test_shopee_reconciliation.py tests/test_intelipost_reconciliation.py tests/test_main_startup_and_middleware.py`
Expected: 100% PASS, 0 falhas.

- [ ] **Step 3: Commit final**

```bash
git add frontend/src/components/ui/ShopeeStatusRulesInput.jsx backend/tests/test_shopee_metadata.py
git commit -m "fix(frontend): restrict Shopee status rule options to sendable statuses"
```
