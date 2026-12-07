# TikTok Shop Completion Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (or superpowers:executing-plans only if no subagent tool exists) to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Finalizar o fluxo de conexão/OAuth do TikTok Shop, transmitir o XML da NF-e automaticamente ao autorizar na SEFAZ (com reenvio manual e webhook de status) e corrigir os filtros/ordenação padrão "pedidos mais recentes" em `/tiktok_pedidos`.

**Architecture:** Extensão incremental da integração TikTok Shop Open API v202309+/v202502 existente (`tiktok_service.py`, `tiktok.py`, `nfe_service.py`, `TiktokCallback.jsx`, `GenericForm.jsx`, `GenericList.jsx`), preservando compatibilidade com os testes e callers existentes de `NFeService._executar_integracoes_faturamento` e seguindo o padrão multi-tenant de `ShopeeService`/`MeliService`.

**Tech Stack:** FastAPI, SQLAlchemy, Pydantic v2, Requests, Pytest (`python -m pytest`), React 18, Vite, Tailwind CSS, Node test runner (`node --test`).

**Spec:** `docs/superpowers/specs/2026-12-07-tiktok-shop-completion-design.md`

## Global Constraints

- Preservar assinatura de retorno 3-tupla `(meli_res, intelipost_res, email_res)` em `NFeService._executar_integracoes_faturamento` para compatibilidade com callers/testes existentes (expor `tiktok_res` via `self._last_tiktok_res`).
- Endpoint oficial de envio de NF-e TikTok Shop Brasil: `POST /fulfillment/202502/invoice/upload` com escopo `seller.fulfillment.basic`, body `{"invoices": [{"package_id": ..., "order_ids": [...], "file_type": "XML", "file": "<base64>"}]}`, validando `code == 0` e `data.errors` (tratando código `10007014` como sucesso idempotente).
- Falha no envio de XML para o TikTok não pode reverter nem bloquear a gravação da NF-e autorizada pela SEFAZ (`cStat == 100`).
- Em ambiente diferente de `"production"` (`settings.ENVIRONMENT != "production"`), o envio automático na emissão da NF-e simula sucesso (`tiktok_xml_enviado = True`), enquanto em `"production"` envia via `TiktokService.upload_xml`.
- Segredos (`app_secret`, `access_token`, `refresh_token`) em `schemas.TiktokConfiguracao` devem ser mascarados como `"********"` nas respostas da API.
- Tela `/tiktok_pedidos` deve abrir ordenada por `create_time` decrescente (`DESC`), nunca alterando a ordenação/persistência de `/pedidos`.

## Review Focus

- **Resposta `code == 0` com `data.errors` no `Upload Invoice`:** o endpoint `/fulfillment/202502/invoice/upload` pode retornar HTTP 200 e `code == 0` contendo erros por item em `data.errors`; erro `10007014` (já enviado) deve marcar sucesso idempotente, enquanto outros códigos em `data.errors` devem retornar falha sem derrubar a NF-e autorizada. (Coberto na Task 3)
- **Duplo disparo do OAuth callback em `React.StrictMode`:** `TiktokCallback.jsx` sem `useRef` envia o mesmo `code` duas vezes e falha a segunda troca de token. (Coberto na Task 5)
- **Pedido TikTok já importado anteriormente sem `tiktok_package_id`:** `upload_xml` deve consultar `GET /order/202309/orders?ids={order_id}` para descobrir `packages[].id` automaticamente e falhar de forma graciosa se `packages` vier vazio. (Coberto na Task 3)
- **Preferências antigas salvas em `usuario_preferencias` para `tiktok_pedidos`:** se houver `sort` antigo apontando para `id`/`id_sequencial`, a tela `/tiktok_pedidos` ainda abriria fora de ordem se o frontend não normalizar para `create_time desc`. (Coberto na Task 6)
- **Filtros de data (`gte`/`lte`) e busca (`search_term`) no proxy `/tiktok/pedidos`:** `GenericList.jsx` envia `search_term` separado de `filters` e datas como `"YYYY-MM-DD"` / `"YYYY-MM-DD 23:59:59"`, que precisam ser comparados corretamente contra `create_time` (ISO/datetime/epoch) e não ignorados. (Coberto na Task 2)

---

### Task 1: Modelos, Schemas e Segurança (`models.py`, `schemas.py`, `import_order`)

**Files:**
- Modify: `backend/app/core/db/models.py:1270-1275`
- Modify: `backend/app/core/db/schemas.py` (`PedidoBase`, `PedidoUpdate`, `Pedido`, `TiktokConfiguracao`)
- Modify: `backend/app/core/service/tiktok_service.py:640-675`
- Test: `backend/tests/test_tiktok_service.py`

**Interfaces:**
- Produces:
  - `models.Pedido.tiktok_package_id: Optional[str]`
  - `models.Pedido.tiktok_xml_enviado: bool`
  - `schemas.TiktokConfiguracao.mask_tiktok_secrets(self, v: Optional[str], _info) -> Optional[str]`
  - `schemas.PedidoBase` / `PedidoUpdate` / `Pedido` com `tiktok_order_id`, `tiktok_package_id`, `tiktok_order_status`, `tiktok_xml_enviado`, `tiktok_historico`
  - `TiktokService.import_order` gravando `volumes_quantidade=1` e `tiktok_package_id`

- [ ] **Step 1: Write the failing tests in `backend/tests/test_tiktok_service.py`**

```python
def test_pedido_model_has_tiktok_invoice_columns():
    cols = models.Pedido.__table__.columns
    assert "tiktok_package_id" in cols
    assert "tiktok_xml_enviado" in cols
    assert cols["tiktok_xml_enviado"].default.arg is False

def test_tiktok_configuracao_schema_masks_secrets():
    cfg = schemas.TiktokConfiguracao(
        id=1, id_empresa=1, app_key="k", app_secret="sec",
        access_token="tok", refresh_token="ref",
        criado_em=datetime(2026, 12, 1, tzinfo=timezone.utc),
    )
    dumped = cfg.model_dump()
    assert dumped["app_secret"] == "********"
    assert dumped["access_token"] == "********"
    assert dumped["refresh_token"] == "********"

def test_pedido_schema_exposes_tiktok_fields():
    assert "tiktok_order_id" in schemas.PedidoBase.model_fields
    assert "tiktok_package_id" in schemas.PedidoBase.model_fields
    assert "tiktok_xml_enviado" in schemas.PedidoBase.model_fields
```
Além disso, estender `test_import_order_handles_missing_email_and_masked_address_and_populates_tiktok_fields` (ou criar `test_import_order_sets_volumes_and_package_id`) verificando `pedido.volumes_quantidade == 1` e `pedido.tiktok_package_id == "PKG_999"` quando `order_data["packages"] = [{"id": "PKG_999"}]`.

- [ ] **Step 2: Run tests to verify failure**

Run: `cd backend; python -m pytest tests/test_tiktok_service.py -k "tiktok_invoice_columns or masks_secrets or exposes_tiktok_fields or volumes_and_package_id" -v`
Expected: FAIL (`AssertionError` para colunas/campos ausentes e segredos não mascarados).

- [ ] **Step 3: Implement model columns, schema fields/serializer, and `import_order` defaults**

- Em `backend/app/core/db/models.py` (`Pedido`): adicionar `tiktok_package_id = Column(String, nullable=True, info={'tab': 'Integrações', 'sub_tab': 'Tiktok Shop', 'label': 'ID Pacote TikTok'})` e `tiktok_xml_enviado = Column(Boolean, default=False, info={'tab': 'Integrações', 'sub_tab': 'Tiktok Shop', 'label': 'XML enviado TikTok?'})`.
- Em `backend/app/core/db/schemas.py`:
  - Adicionar `tiktok_order_id: Optional[str] = None`, `tiktok_package_id: Optional[str] = None`, `tiktok_order_status: Optional[str] = None`, `tiktok_xml_enviado: Optional[bool] = False`, `tiktok_historico: Optional[Any] = []` em `PedidoBase` e opcionais equivalentes em `PedidoUpdate`.
  - Em `TiktokConfiguracao`, adicionar `@field_serializer('app_secret', 'access_token', 'refresh_token', check_fields=False)` retornando `"********" if v else None` (idêntico a `ShopeeConfiguracao`).
- Em `backend/app/core/service/tiktok_service.py` (`import_order`): extrair `packages = order_data.get("packages") or []`, `package_id = str(packages[0].get("id")) if packages and isinstance(packages[0], dict) and packages[0].get("id") else None`, e passar `volumes_quantidade=1` e `tiktok_package_id=package_id` na criação de `models.Pedido`.

- [ ] **Step 4: Run tests to verify pass**

Run: `cd backend; python -m pytest tests/test_tiktok_service.py -v`
Expected: ALL PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/core/db/models.py backend/app/core/db/schemas.py backend/app/core/service/tiktok_service.py backend/tests/test_tiktok_service.py
git commit -m "feat(tiktok): add invoice columns, schema masking and package/volumes on import"
```

---

### Task 2: Filtros, Busca, Paginação e Ordenação Padrão "Mais Recentes" no Backend (`tiktok_service.py`, `tiktok.py`, `metadata.py`)

**Files:**
- Modify: `backend/app/core/service/tiktok_service.py:379-559`
- Modify: `backend/app/api/v1/endpoints/tiktok.py:15-33`
- Modify: `backend/app/api/v1/endpoints/metadata.py:124-138`
- Test: `backend/tests/test_tiktok_service.py`

**Interfaces:**
- Consumes: `TiktokService._make_request`
- Produces:
  - `GET /tiktok/pedidos(skip: int = 0, limit: int = 10, filters: str = None, sort_by: str = "create_time", sort_order: str = "desc", search_term: str = None)`
  - `TiktokService.list_orders(self, limit: int = 10, offset: int = 0, filters=None, sort_by: str = "create_time", sort_order: str = "desc", search_term: str = None) -> dict`

- [ ] **Step 1: Write failing tests in `backend/tests/test_tiktok_service.py`**

Testar:
1. `test_list_orders_requests_desc_create_time_and_paginates_cursor`: verifica que `POST /order/202309/orders/search` recebe `params={"page_size": 100, "sort_field": "create_time", "sort_order": "DESC"}`, percorre `next_page_token` quando há segunda página e ordena os itens do mais recente para o mais antigo por `create_time`.
2. `test_list_orders_filters_date_range_search_term_and_boolean`: verifica filtro por `search_term`, intervalo `create_time` com operadores `gte`/`lte` (strings `"2026-12-01"` e `"2026-12-05 23:59:59"`), `order_status` (`equals`/`multiselect`) e `ja_importado` (`"true"`/`"false"`/`True`/`False`), além de ordenação asc/desc por `payment_amount` e `create_time`.
3. `test_endpoint_tiktok_pedidos_preserves_403_and_passes_sort_params`: verifica que quando `TiktokService` lança `HTTPException(status_code=403)`, `GET /tiktok/pedidos` retorna status `403` (e não `400`), e repassa `sort_by`, `sort_order` e `search_term`.

- [ ] **Step 2: Run tests to verify failure**

Run: `cd backend; python -m pytest tests/test_tiktok_service.py -k "desc_create_time or filters_date_range or preserves_403" -v`
Expected: FAIL (`TypeError` por parâmetros ausentes e `400 != 403`).

- [ ] **Step 3: Implement `list_orders`, endpoint `/tiktok/pedidos` and `metadata.py`**

- Em `backend/app/api/v1/endpoints/tiktok.py` (`list_tiktok_orders_proxy`):
  - Adicionar `sort_by: str = "create_time"`, `sort_order: str = "desc"`, `search_term: str = None`.
  - Repassar para `service.list_orders(limit=limit, offset=skip, filters=filters, sort_by=sort_by, sort_order=sort_order, search_term=search_term)`.
  - Adicionar `except HTTPException: raise` antes de `except Exception as e:`.
- Em `backend/app/core/service/tiktok_service.py`:
  - Criar helpers internos pequenos: `_parse_filter_datetime(val)` (suporta `YYYY-MM-DD`, `YYYY-MM-DD HH:MM:SS`, ISO 8601 e epoch int), `_matches_single_filter(order, filtro)`, `_sort_orders(orders, sort_by, sort_order)`.
  - Em `list_orders`:
    - Mapear `sort_field = "update_time" if sort_by == "update_time" else "create_time"` e `api_sort_order = "ASC" if str(sort_order).lower() == "asc" else "DESC"`.
    - Montar `search_body` opcional com `order_status` (se filtro único em `order_status`) e `create_time_ge` / `create_time_lt` (se filtros `gte`/`lte` em `create_time`).
    - Loop de paginação via `next_page_token` (com limite de segurança ex.: até 5 páginas / 500 pedidos quando houver filtros locais ou quando `offset + limit` exigir mais de uma página, e 1-N páginas mínimas quando sem filtros).
    - Normalizar `create_time` (manter timestamp/datetime consistente), `ja_importado`, `buyer_email`, `payment_amount`, `package_id = (packages[0].get("id") if packages else None)`.
    - Aplicar `search_term` (busca case-insensitive em `id`, `order_id`, `buyer_email`, `order_status`, `payment_method`, `recipient_address.name`), aplicar `active_filters` (suportando `gte`, `lte`, `gt`, `lt`, `contains`, `equals`, `starts_with`, `ends_with`, `neq` e boolean `ja_importado`), e aplicar `_sort_orders(orders, sort_by, sort_order)` garantindo `create_time DESC` quando `sort_by in (None, "", "id", "create_time")` por padrão inicial, ou ordenação pelo campo escolhido quando explicitamente outro campo (`payment_amount`, `order_status`, `ja_importado`).
- Em `backend/app/api/v1/endpoints/metadata.py` (`tiktok_pedidos`):
  - Definir `order_status` com `type="select"` e `options` dos status do TikTok (`UNPAID`, `ON_HOLD`, `AWAITING_SHIPMENT`, `PARTIALLY_SHIPPING`, `AWAITING_COLLECTION`, `IN_TRANSIT`, `DELIVERED`, `COMPLETED`, `CANCELLED`).
  - Definir `ja_importado` com `type="select"` e `options=[{"label": "Importado", "value": "true"}, {"label": "Não Importado", "value": "false"}]`.

- [ ] **Step 4: Run tests to verify pass**

Run: `cd backend; python -m pytest tests/test_tiktok_service.py -v`
Expected: ALL PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/core/service/tiktok_service.py backend/app/api/v1/endpoints/tiktok.py backend/app/api/v1/endpoints/metadata.py backend/tests/test_tiktok_service.py
git commit -m "feat(tiktok): sort orders newest-first by default, paginate and fix filters"
```

---

### Task 3: Desconexão, Validação de `state`, `upload_xml`, Endpoint `/enviar-xml` e Webhook `INVOICE_STATUS_CHANGE`

**Files:**
- Modify: `backend/app/core/service/tiktok_service.py`
- Modify: `backend/app/api/v1/endpoints/tiktok.py`
- Test: `backend/tests/test_tiktok_service.py`

**Interfaces:**
- Consumes: `TiktokService._make_request`, `models.Pedido.tiktok_package_id`, `models.Pedido.tiktok_xml_enviado`
- Produces:
  - `TiktokService.disconnect(self) -> bool`
  - `DELETE /tiktok/connection`
  - `POST /tiktok/auth` validando `state` numérico contra `current_user.id_empresa`
  - `TiktokService.upload_xml(self, order_id: str, xml_content: str, chave_acesso: str = None, numero_nf: str = None, package_id: str = None) -> dict`
  - `POST /tiktok/pedidos/{pedido_id}/enviar-xml`
  - `TiktokService.process_webhook` tratando tópico `36` (`INVOICE_STATUS_CHANGE`)

- [ ] **Step 1: Write failing tests in `backend/tests/test_tiktok_service.py`**

Testar:
1. `test_disconnect_clears_tokens_and_shop_fields` + `test_endpoint_tiktok_disconnect`: verifica limpeza dos tokens/campos da loja e retorno `200`.
2. `test_endpoint_tiktok_auth_rejects_mismatched_state`: quando `state` numérico difere de `current_user.id_empresa`, retorna `400`.
3. `test_upload_xml_posts_base64_to_fulfillment_202502_and_resolves_package_id`:
   - Cenário 1: `package_id` ausente no pedido -> consulta `GET /order/202309/orders?ids=...`, extrai `packages[0].id`, envia `POST /fulfillment/202502/invoice/upload` com `invoices: [{"package_id": ..., "order_ids": [...], "file_type": "XML", "file": base64_xml}]`, marca `pedido.tiktok_xml_enviado = True` e retorna `{"status": "success", ...}`.
   - Cenário 2: `data.errors` contém código `10007014` -> trata como sucesso idempotente (`tiktok_xml_enviado = True`).
   - Cenário 3: `data.errors` contém outro erro -> retorna `{"status": "error", ...}` sem marcar `tiktok_xml_enviado = True`.
   - Cenário 4: pedido sem `packages` -> retorna `{"status": "error", ...}` descritivo.
4. `test_endpoint_tiktok_enviar_xml`: retorna `404` se pedido não existir, `400` se faltar `tiktok_order_id` ou `xml_autorizado`, e `{success: True}` ao chamar `upload_xml`.
5. `test_process_webhook_invoice_status_change_topic_36`:
   - `invoice_status == "SUCCESS"` atualiza `tiktok_xml_enviado = True`, `tiktok_package_id` e `tiktok_historico`.
   - `invoice_status == "INVALID"` com `invalid_reason == "CNPJ_NOT_MATCH"` marca `tiktok_xml_enviado = False` e registra motivo no `tiktok_historico`.

- [ ] **Step 2: Run tests to verify failure**

Run: `cd backend; python -m pytest tests/test_tiktok_service.py -k "disconnect or mismatched_state or upload_xml or enviar_xml or topic_36" -v`
Expected: FAIL.

- [ ] **Step 3: Implement `disconnect`, `state` validation, `upload_xml`, `/enviar-xml` and webhook topic `36`**

- Em `tiktok_service.py`:
  - `disconnect(self) -> bool`: limpa `access_token`, `refresh_token`, `shop_id`, `shop_cipher`, `seller_name`, `access_token_expires_at`, `refresh_token_expires_at` e commita.
  - `_resolve_package_ids(self, order_id: str, pedido=None, package_id: str = None) -> List[str]`: usa `package_id` ou `pedido.tiktok_package_id` se houver; senão consulta `GET /order/202309/orders` (`params={"ids": str(order_id)}`), extrai `[str(p["id"]) for p in order.get("packages", []) if isinstance(p, dict) and p.get("id")]` e persiste o primeiro em `pedido.tiktok_package_id` se existir.
  - `upload_xml(...)`: normaliza `xml_content` (bytes/str com header `<?xml`), valida tamanho <= 1 MB após UTF-8, codifica em `base64.b64encode(...).decode("ascii")`, resolve `package_ids`, monta `body={"invoices": [{"package_id": pid, "order_ids": [str(order_id)], "file_type": "XML", "file": b64_xml} for pid in package_ids]}`, chama `self._make_request("POST", "/fulfillment/202502/invoice/upload", body=body)`. Verifica `data.get("errors", [])` — se vazio ou todos `code == 10007014`, marca `pedido.tiktok_xml_enviado = True`, appenda evento no `pedido.tiktok_historico`, commita e retorna `{"status": "success", ...}`; caso contrário loga e retorna `{"status": "error", "message": ..., "details": ...}`.
  - `process_webhook(...)`: além de `data.get("order_id")`, suportar `data.get("order_ids")` (lista) e evento `type == 36` ou presença de `invoice_status` em `data`; deduplicar por `tts_notification_id`, atualizar `tiktok_xml_enviado`, `tiktok_package_id` e registrar `{tts_notification_id, type, invoice_status, invalid_reason, package_id, timestamp}` no `tiktok_historico`.
- Em `tiktok.py`:
  - Validar `state` em `POST /tiktok/auth`: se `state` vier preenchido e `str(state).strip().isdigit()` e `int(str(state).strip()) != current_user.id_empresa`, lançar `HTTPException(status_code=400, detail="State inválido para a empresa autenticada.")`.
  - Adicionar `@router.delete("/tiktok/connection")`.
  - Adicionar `@router.post("/tiktok/pedidos/{pedido_id}/enviar-xml")` (busca por `id_sequencial == pedido_id` ou `id == pedido_id` dentro de `id_empresa`).

- [ ] **Step 4: Run tests to verify pass**

Run: `cd backend; python -m pytest tests/test_tiktok_service.py -v`
Expected: ALL PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/core/service/tiktok_service.py backend/app/api/v1/endpoints/tiktok.py backend/tests/test_tiktok_service.py
git commit -m "feat(tiktok): add disconnect, state check, XML upload and invoice webhook"
```

---

### Task 4: Integração Automática do XML TikTok na Emissão da NF-e (`nfe_service.py`)

**Files:**
- Modify: `backend/app/core/service/nfe_service.py:2185-2210, 4111-4142, 5064-5155`
- Create: `backend/tests/test_tiktok_nfe_xml.py`

**Interfaces:**
- Consumes: `TiktokService.upload_xml`
- Produces:
  - Bloco TikTok em `NFeService._executar_integracoes_faturamento(pedido, xml_str, pdf_b64)` mantendo assinatura 3-tupla `(meli_res, intelipost_res, email_res)` e armazenando `self._last_tiktok_res`
  - Campo `"tiktok": tiktok_res` no retorno de `NFeService.emitir_nfe`

- [ ] **Step 1: Write failing tests in `backend/tests/test_tiktok_nfe_xml.py`**

Testar:
1. `test_executar_integracoes_simulates_tiktok_xml_outside_production`: quando `settings.ENVIRONMENT != "production"` e `pedido.origem_venda == "Tiktok Shop"` com `tiktok_order_id="TT_1"`, `self._last_tiktok_res == {"success": True, ...}` e `pedido.tiktok_xml_enviado is True`.
2. `test_executar_integracoes_calls_tiktok_upload_xml_in_production`: quando `settings.ENVIRONMENT == "production"`, chama `TiktokService.upload_xml(order_id="TT_1", xml_content=xml_str, chave_acesso=..., numero_nf=..., package_id=...)` e preenche `self._last_tiktok_res`.
3. `test_executar_integracoes_extracts_tiktok_id_from_observacao_and_handles_exception`: se `TiktokService.upload_xml` lançar exceção, não propaga exceção e define `self._last_tiktok_res = {"success": False, ...}` (preservando retorno 3-tupla).
4. Executar também `backend/tests/test_nfe_importacao_xml.py` para garantir zero regressão!

- [ ] **Step 2: Run tests to verify failure**

Run: `cd backend; python -m pytest tests/test_tiktok_nfe_xml.py -v`
Expected: FAIL (`_last_tiktok_res` ausente / `TiktokService` não chamado).

- [ ] **Step 3: Implement TikTok XML transmission in `NFeService`**

- Em `NFeService._executar_integracoes_faturamento`:
  - Inicializar `self._last_tiktok_res = None`.
  - Detectar pedido TikTok: `tiktok_oid = getattr(pedido, "tiktok_order_id", None)` (fallback regex `r"ID Tiktok:\s*([A-Za-z0-9_-]+)"` em `pedido.observacao`), `is_tiktok_nfe = (pedido.origem_venda == "Tiktok Shop") or bool(tiktok_oid)`.
  - Se `is_tiktok_nfe`:
    - Fora de `"production"`: `tiktok_res = {"success": True, "message": "Simulado: XML enviado para o TikTok Shop (Ambiente de Testes)"}` e `pedido.tiktok_xml_enviado = True`.
    - Em `"production"`: se `tiktok_oid` existir, instanciar `TiktokService(self.db, self.id_empresa)` e chamar `upload_xml(...)`, convertendo `"status" == "success"` em `{"success": True, "message": ...}` e erro/exceção em `{"success": False, "message": ...}`.
    - Salvar `self._last_tiktok_res = tiktok_res`.
- Nos dois pontos de chamada de `self._executar_integracoes_faturamento` em `emitir_nfe` (`L2186` e `L4116`):
  - Inicializar `self._last_tiktok_res = None` antes da chamada, ler `tiktok_res = getattr(self, "_last_tiktok_res", None)` após a chamada, incluir `tiktok_ok = (tiktok_res is None or tiktok_res.get("success"))` no `all_ok` para transição para `expedicao`, e retornar `"tiktok": tiktok_res` no payload JSON de `emitir_nfe` (e `None` no ramo `tipo_op_enum == RegraTipoOperacaoEnum.importacao`).

- [ ] **Step 4: Run tests to verify pass**

Run: `cd backend; python -m pytest tests/test_tiktok_nfe_xml.py tests/test_nfe_importacao_xml.py tests/test_tiktok_service.py -v`
Expected: ALL PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/core/service/nfe_service.py backend/tests/test_tiktok_nfe_xml.py
git commit -m "feat(nfe): send authorized NF-e XML automatically to TikTok Shop"
```

---

### Task 5: Frontend — OAuth Callback, Ações de Conexão, Toasts de XML e Reenvio Manual

**Files:**
- Modify: `frontend/src/pages/TiktokCallback.jsx`
- Modify: `frontend/src/pages/GenericForm.jsx`
- Modify: `frontend/src/pages/GenericList.jsx`
- Modify: `frontend/src/components/layout/MainLayout.jsx:235`
- Modify: `frontend/src/components/layout/breadcrumbUtils.jsx:43-62`
- Modify: `frontend/src/components/ui/InputFields.jsx:1351-1385`

**Interfaces:**
- Consumes: `POST /tiktok/auth`, `POST /tiktok/teste-conexao`, `GET /tiktok/auth_url`, `DELETE /tiktok/connection`, `POST /tiktok/pedidos/{pedido_id}/enviar-xml`, resposta `data.tiktok` de `POST /nfe/emitir/{id}`

- [ ] **Step 1: Protect `TiktokCallback.jsx` against StrictMode double-submit**

- Adicionar `const hasRunRef = useRef(false);` e checar `if (hasRunRef.current) return; hasRunRef.current = true;` antes de `processAuth()`, seguindo exatamente `MeliCallback.jsx`.

- [ ] **Step 2: Add TikTok connection actions in `GenericForm.jsx`**

- Quando `modelName === 'tiktok_configuracoes'`:
  - Botão **Testar Conexão** (`POST /tiktok/teste-conexao` com `{ app_key, app_secret }`, exibindo `toast.success` ou `toast.warning/error` conforme resposta).
  - Botão **Autorizar / Conectar Loja** (chama `GET /tiktok/auth_url` e redireciona `window.location.href = res.data.url`; se ainda não houver config salva no backend, orienta a salvar primeiro).
  - Botão **Desconectar** (exibido quando `formData?.shop_id` ou `formData?.seller_name` ou `formData?.access_token` existir; chama `DELETE /tiktok/connection` e atualiza estado/recarrega).

- [ ] **Step 3: Update `GenericList.jsx` sync error handling, NFe toast, manual XML button & layout metadata**

- Em `handleTiktokSyncClick`: adicionar `try { ... } ... finally { setIsFetchingData(false); }` e tratar `400` quando não houver configuração (`detail` contendo `"não encontrada"`), orientando com toast e navegando para `/tiktok_configuracoes/new`.
- Em `handleSaveFaturamento`: exibir toast para `data.tiktok` (`toast.success` / `toast.warning`) igual a `data.meli`.
- Na barra de ações da lista de pedidos (`modelName === 'pedidos'` / `isNotasFiscaisView`), quando houver exatamente 1 pedido selecionado cujo `origem_venda === 'Tiktok Shop'` ou `tiktok_order_id` preenchido e `xml_autorizado` (ou `chave_acesso`) existir, exibir botão **"Enviar XML TikTok"** chamando `POST /tiktok/pedidos/${targetId}/enviar-xml` com feedback via toast e refresh da lista.
- Atualizar `MainLayout.jsx` (`isIntegraActive` incluindo `/tiktok_pedidos`), `breadcrumbUtils.jsx` (`tiktok_configuracoes: 'Configuração TikTok Shop'`) e `InputFields.jsx` (`tiktok_historico` no formatador TXT).

- [ ] **Step 4: Run frontend build/lint to verify no syntax or import errors**

Run: `cd frontend; npm run build`
Expected: Build succeeds with exit code 0.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/pages/TiktokCallback.jsx frontend/src/pages/GenericForm.jsx frontend/src/pages/GenericList.jsx frontend/src/components/layout/MainLayout.jsx frontend/src/components/layout/breadcrumbUtils.jsx frontend/src/components/ui/InputFields.jsx
git commit -m "feat(frontend): finalize TikTok OAuth guard, connection actions and XML UI"
```

---

### Task 6: Frontend — Ordenação Padrão "Pedidos Mais Recentes" e Filtros em `/tiktok_pedidos` + Documentação

**Files:**
- Create: `frontend/src/utils/tiktokListDefaults.js`
- Create: `frontend/src/utils/tiktokListDefaults.test.mjs`
- Modify: `frontend/src/pages/GenericList.jsx`
- Modify: `docs/tiktok-shop-setup.md`

**Interfaces:**
- Produces:
  - `getDefaultSortForModel(modelName, hasIdSeq)` -> `[{ field: 'create_time', direction: 'desc' }]` para `tiktok_pedidos`
  - `normalizeLoadedSortForModel(modelName, sort, hasIdSeq)` -> garante padrão `create_time desc` quando preferência salva de `tiktok_pedidos` ainda usa `'id'`/`'id_sequencial'` ou está vazia

- [ ] **Step 1: Write failing Node unit tests in `frontend/src/utils/tiktokListDefaults.test.mjs`**

```javascript
import test from 'node:test';
import assert from 'node:assert/strict';
import { getDefaultSortForModel, normalizeLoadedSortForModel } from './tiktokListDefaults.js';

test('getDefaultSortForModel defaults tiktok_pedidos to create_time desc', () => {
  assert.deepEqual(getDefaultSortForModel('tiktok_pedidos', false), [{ field: 'create_time', direction: 'desc' }]);
});

test('normalizeLoadedSortForModel overrides legacy id sort on tiktok_pedidos to create_time desc', () => {
  assert.deepEqual(
    normalizeLoadedSortForModel('tiktok_pedidos', [{ field: 'id', direction: 'desc' }], false),
    [{ field: 'create_time', direction: 'desc' }]
  );
  assert.deepEqual(
    normalizeLoadedSortForModel('tiktok_pedidos', [{ field: 'payment_amount', direction: 'asc' }], false),
    [{ field: 'payment_amount', direction: 'asc' }]
  );
});
```

- [ ] **Step 2: Run Node test to verify failure**

Run: `node --test frontend/src/utils/tiktokListDefaults.test.mjs`
Expected: FAIL (módulo inexistente).

- [ ] **Step 3: Implement helper, wire `GenericList.jsx` for `/tiktok_pedidos` sort & filters, and update `docs/tiktok-shop-setup.md`**

- Criar `frontend/src/utils/tiktokListDefaults.js` com `getDefaultSortForModel` e `normalizeLoadedSortForModel` (preservando comportamento existente para `pedidos` e demais modelos).
- Em `GenericList.jsx`:
  - Usar `getDefaultSortForModel(meta?.model_name || modelName, hasIdSeq)` em `getDefaultPreferences` e no fallback de `fetchData`.
  - Ao carregar `prefRes?.data?.config` em `loadMetaAndPrefs`, aplicar `normalizeLoadedSortForModel(modelName, config.sort, hasIdSeq)` para `tiktok_pedidos` e garantir que `__dropdown__` e `__date__` rápidos funcionem em `tiktok_pedidos`.
  - Permitir ordenação ao clicar no cabeçalho da coluna em `isTiktokView` (ou botão rápido "Mais recentes" ao lado dos controles quando `isTiktokView` estiver com ordenação diferente de `create_time desc`), persistindo/aplicando imediatamente na busca.
- Em `docs/tiktok-shop-setup.md`:
  - Adicionar o escopo obrigatório `Fulfillment Basic` (`seller.fulfillment.basic`) no Passo 4 e checklist.
  - Documentar o tópico de webhook **`36` (`INVOICE_STATUS_CHANGE`)** no Passo 3.

- [ ] **Step 4: Run all tests & build verification**

Run:
- `node --test frontend/src/utils/tiktokListDefaults.test.mjs`
- `cd frontend; npm run build`
- `cd backend; python -m pytest tests/test_tiktok_service.py tests/test_tiktok_nfe_xml.py tests/test_nfe_importacao_xml.py -v`
Expected: ALL PASS, `npm run build` exits 0.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/utils/tiktokListDefaults.js frontend/src/utils/tiktokListDefaults.test.mjs frontend/src/pages/GenericList.jsx docs/tiktok-shop-setup.md
git commit -m "feat(tiktok): default newest-first sort, fix list filters and update setup docs"
```
