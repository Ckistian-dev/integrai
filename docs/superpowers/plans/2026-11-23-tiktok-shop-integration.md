# TikTok Shop Integration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (or superpowers:executing-plans only if no subagent tool exists) to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Corrigir todas as divergências da integração TikTok Shop (Open API v202309+ Brasil, Sandbox e Produção), implementar assinatura HMAC-SHA256 real, OAuth + refresh token + `shop_cipher`, listagem/importação de pedidos reais, webhook validado, callback no Frontend, testes unitários e guia passo a passo do Partner Center.

**Architecture:** Camada de serviço `TiktokService` com assinatura HMAC-SHA256 determinística (`app_secret + path + sorted_params + raw_body + app_secret`), wrapper `_make_request` com refresh automático de token e header `x-tts-access-token`, persistência de `service_id`/`shop_cipher`/`ambiente`/expirações em `TiktokConfiguracao` e `tiktok_order_id`/`tiktok_order_status`/`tiktok_historico` em `Pedido`, endpoint público `POST /tiktok/webhook` validado por `HMAC-SHA256(app_secret, app_key + raw_body)` e `TiktokCallback.jsx` no Frontend.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy, Pydantic, `requests`, `pytest`, React, React Router.

**Spec:** `docs/superpowers/specs/2026-11-23-tiktok-shop-integration-design.md`

## Global Constraints
- API Base Produção: `https://open-api.tiktokglobalshop.com`
- API Base Sandbox: `https://open-api-sandbox.tiktokglobalshop.com`
- Auth Portal (ROW/BR): `https://services.tiktokshop.com/open/authorize?service_id={service_id}&state={state}`
- Token API: `GET https://auth.tiktok-shops.com/api/v2/token/get` e `GET https://auth.tiktok-shops.com/api/v2/token/refresh`
- Assinatura API v202309+: `HMAC-SHA256(app_secret, app_secret + path + sorted_query_params(k+v) + raw_body + app_secret)` em hex lowercase; excluir `sign` e `access_token` dos parâmetros assinados; enviar `access_token` apenas no header `x-tts-access-token`.
- Assinatura Webhook: `HMAC-SHA256(app_secret, app_key + raw_body)` comparado em tempo constante com o header `Authorization` (sem prefixo `Bearer`).
- Manter compatibilidade com `test_integrations_logging.py` (`log_info`, `log_error`, `TikTokErrorCode` importados e usados em `tiktok.py` e `tiktok_service.py`).
- Todos os textos de UI e mensagens de erro ao usuário em Português (PT-BR).

## Review Focus
- Serialização JSON em `POST /order/202309/orders/search`: o corpo assinado deve ser byte-a-byte idêntico ao corpo enviado via `data=body_str.encode('utf-8')`.
- Rotação de `refresh_token`: ao renovar token, persistir imediatamente o novo `access_token` e o novo `refresh_token` antes de qualquer outra chamada.
- Webhook com JSON válido mas `Authorization` ausente/inválido: deve retornar HTTP 401 sem processar o payload.
- Deduplicação de webhook (`tts_notification_id`) e deduplicação de importação (`tiktok_order_id` ou `ID Tiktok: {order_id}`).
- Pedidos sem `buyer_email` ou `recipient_address` mascarado pela API do TikTok: `_find_or_create_customer` não pode falhar com `NoneType` ou `IntegrityError`.

---

### Task 1: Modelos de Banco de Dados, Schemas e Metadata

**Files:**
- Modify: `backend/app/core/db/models.py` (em `Pedido` ~L1240 e `TiktokConfiguracao` L1541-1571)
- Modify: `backend/app/core/db/schemas.py` (L1125-1166)
- Modify: `backend/app/api/v1/endpoints/metadata.py` (L124-137)
- Test: `backend/tests/test_tiktok_service.py` (criar arquivo inicial de testes de schema/modelo)

**Interfaces:**
- Produces:
  - `TiktokConfiguracao` com colunas: `service_id: str | None`, `shop_cipher: str | None`, `ambiente: str` (default `'producao'`), `seller_name: str | None`, `access_token_expires_at: datetime | None`, `refresh_token_expires_at: datetime | None`.
  - `Pedido` com colunas: `tiktok_order_id: str | None` (index=True), `tiktok_order_status: str | None`, `tiktok_historico: list | None` (JSON).
  - `TiktokPedidoListItem` com `id`, `order_id`, `create_time`, `order_status`, `payment_method`, `payment_amount`, `total_amount`, `buyer_email`, `ja_importado`.

- [ ] **Step 1: Escrever teste inicial validando os novos campos em `TiktokConfiguracao`, `Pedido` e `TiktokPedidoListItem`**
- [ ] **Step 2: Executar o teste para confirmar falha (campos ausentes)**
- [ ] **Step 3: Atualizar `models.py`, `schemas.py` e `metadata.py` com os campos e tipos especificados**
- [ ] **Step 4: Executar `pytest` no teste criado e em `tests/test_integrations_logging.py`**
- [ ] **Step 5: Commit**

---

### Task 2: `TiktokService` — Assinatura HMAC-SHA256, OAuth v2, Refresh Token e `shop_cipher`

**Files:**
- Modify: `backend/app/core/service/tiktok_service.py` (L24-121)
- Test: `backend/tests/test_tiktok_service.py`

**Interfaces:**
- Consumes: `TiktokConfiguracao` (Task 1)
- Produces:
  - `TiktokService._get_api_base() -> str` (Sandbox vs Produção)
  - `TiktokService._generate_signature(path: str, params: dict, body_str: str = "") -> str`
  - `TiktokService._make_request(method: str, path: str, params: dict | None = None, body: dict | None = None, include_shop_cipher: bool = True, _retried: bool = False) -> dict`
  - `TiktokService.get_auth_url() -> dict`
  - `TiktokService.authenticate(code: str) -> dict`
  - `TiktokService.refresh_access_token() -> dict`
  - `TiktokService.get_authorized_shops() -> list[dict]`

- [ ] **Step 1: Escrever testes unitários para `_generate_signature` (GET e POST com body), `get_auth_url` (`services.tiktokshop.com/open/authorize`), `authenticate` (salvando tokens + expiração + `shop_cipher`), `refresh_access_token` (rotação) e `_make_request` (retry automático em token expirado)**
- [ ] **Step 2: Executar testes para confirmar falha**
- [ ] **Step 3: Implementar os métodos em `tiktok_service.py` com logging estruturado (`log_info`, `log_error`, `TikTokErrorCode`)**
- [ ] **Step 4: Executar testes para confirmar aprovação**
- [ ] **Step 5: Commit**

---

### Task 3: `TiktokService` — Listagem Real de Pedidos, Importação Real e Processamento de Webhook

**Files:**
- Modify: `backend/app/core/service/tiktok_service.py` (L122-421)
- Test: `backend/tests/test_tiktok_service.py`

**Interfaces:**
- Consumes: `TiktokService._make_request` (Task 2), `Pedido` (`tiktok_order_id`, `tiktok_order_status`, `tiktok_historico`) (Task 1)
- Produces:
  - `TiktokService.list_orders(limit: int = 10, offset: int = 0, filters: Any = None) -> dict` (chama `POST /order/202309/orders/search`, mapeia `id`/`order_id` e `payment_amount`/`total_amount`, verifica duplicidade por `tiktok_order_id` e `observacao`)
  - `TiktokService.import_order(order_id: str) -> tuple[models.Pedido, list[str]]` (chama `GET /order/202309/orders`, trata endereço/email ausentes, preenche `tiktok_order_id`, `tiktok_order_status`, `tiktok_historico`)
  - `TiktokService.verify_webhook_signature(app_key: str, app_secret: str, raw_body: bytes, auth_header: str) -> bool` (static/classmethod)
  - `TiktokService.process_webhook(db: Session, raw_body: bytes, auth_header: str) -> dict`

- [ ] **Step 1: Escrever testes unitários para `list_orders`, `import_order` (incluindo pedido sem email/endereço mascarado), `verify_webhook_signature` (válida/inválida/ausente) e `process_webhook` (deduplicação por `tts_notification_id` e atualização de status)**
- [ ] **Step 2: Executar testes para confirmar falha**
- [ ] **Step 3: Implementar `list_orders`, `import_order`, `_find_or_create_customer`, `verify_webhook_signature` e `process_webhook` em `tiktok_service.py`**
- [ ] **Step 4: Executar testes para confirmar aprovação**
- [ ] **Step 5: Commit**

---

### Task 4: Endpoints FastAPI (`tiktok.py`) — Teste Real de Conexão, Sync Real e Webhook

**Files:**
- Modify: `backend/app/api/v1/endpoints/tiktok.py` (L1-142+)
- Test: `backend/tests/test_tiktok_service.py`

**Interfaces:**
- Consumes: `TiktokService` (Tasks 2 e 3)
- Produces:
  - `POST /tiktok/teste-conexao` (valida credenciais reais / chama `get_authorized_shops` se houver `access_token`)
  - `POST /tiktok/sync` (chama `get_authorized_shops()` para validar conexão ativa e atualizar `shop_id`/`shop_cipher`)
  - `POST /tiktok/webhook` (lê `await request.body()`, valida header `Authorization`, retorna 401 se inválido ou 200 OK após processar)

- [ ] **Step 1: Escrever testes de endpoint (TestClient) para `/tiktok/webhook` (401 assinatura inválida, 200 válida), `/tiktok/sync` e `/tiktok/teste-conexao`**
- [ ] **Step 2: Executar testes para confirmar falha**
- [ ] **Step 3: Atualizar `backend/app/api/v1/endpoints/tiktok.py`**
- [ ] **Step 4: Executar todos os testes de `test_tiktok_service.py` e `test_integrations_logging.py`**
- [ ] **Step 5: Commit**

---

### Task 5: Frontend Callback (`TiktokCallback.jsx` + `App.jsx`) e Guia Passo a Passo (`docs/tiktok-shop-setup.md`)

**Files:**
- Create: `frontend/src/pages/TiktokCallback.jsx`
- Modify: `frontend/src/App.jsx` (import + `<Route path="/tiktok/callback" element={<TiktokCallback />} />`)
- Create: `docs/tiktok-shop-setup.md`

**Interfaces:**
- Consumes: `POST /tiktok/auth` (aceita `{ code, shop_id, state }`)
- Produces: Rota `/tiktok/callback` no React Router e guia completo de configuração no TikTok Shop Partner Center (Brasil, Sandbox & Produção).

- [ ] **Step 1: Criar `frontend/src/pages/TiktokCallback.jsx` seguindo exatamente o padrão de `ShopeeCallback.jsx`**
- [ ] **Step 2: Registrar `TiktokCallback` e a rota `/tiktok/callback` em `frontend/src/App.jsx`**
- [ ] **Step 3: Criar `docs/tiktok-shop-setup.md` com o passo a passo completo para finalizar no TikTok Shop Partner Center**
- [ ] **Step 4: Verificar build/sintaxe do frontend (`npm run build` ou `npx vite build` se disponível) e rodar suíte de testes do backend**
- [ ] **Step 5: Commit**

