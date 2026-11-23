# Design: Integração TikTok Shop (Open API v202309+ - Brasil / Sandbox & Produção)

## 1. Contexto e Objetivo
Corrigir todas as divergências da integração existente com o TikTok Shop no **ERP Talatto** em relação à documentação oficial **TikTok Shop Open API v202309+** (mercado Brasil / Global ROW, suportando Sandbox e Produção), substituindo os stubs/mocks atuais por integração real e adicionando suporte a Webhooks e Callback OAuth no Frontend.

## 2. Divergências Encontradas no Código Atual
1. **URL de Autorização OAuth incorreta**: `tiktok_service.py` usa `https://auth.tiktok-shops.com/oauth/v2/authorize?app_key=...` em vez de `https://services.tiktokshop.com/open/authorize?service_id=...&state=...` (ou URL de sandbox).
2. **Assinatura HMAC-SHA256 incompleta e não utilizada**: `_generate_signature` omite `app_secret` no início e no fim da string assinada, omite o body JSON bruto em requisições POST/PUT e nunca é chamada.
3. **Endpoints v1 comentados/mockados**: `list_orders` retorna `orders = []`, `import_order` usa dados fake, `/tiktok/teste-conexao` retorna sucesso simulado e `/tiktok/sync` não faz chamada real nem refresh de token.
4. **Ausência de `shop_cipher`, `service_id`, `ambiente` e expiração de tokens**: `TiktokConfiguracao` não armazena `service_id`, `shop_cipher`, `ambiente` (`producao`/`sandbox`), `access_token_expires_at` nem `refresh_token_expires_at`, e não há fluxo de `token/refresh` nem chamada a `GET /authorization/202309/shops`.
5. **Callback OAuth incompleto no Frontend**: `GET /tiktok/callback` apenas retorna JSON; `frontend/src/App.jsx` não possui rota `/tiktok/callback` nem componente `TiktokCallback.jsx`.
6. **Divergência de nomes de campos**: `metadata.py` e `GenericList.jsx` esperam `id` e `payment_amount`, enquanto `tiktok_service.py` e `schemas.py` usam `order_id` e `total_amount`. `Pedido` não possui `tiktok_order_id`, `tiktok_order_status` nem `tiktok_historico`.
7. **Webhooks ausentes**: Não há endpoint `POST /tiktok/webhook` com validação de assinatura no header `Authorization` (`HMAC-SHA256(app_secret, app_key + raw_body)`).

## 3. Arquitetura da Solução
- **Ambiente & URLs**:
  - Produção API: `https://open-api.tiktokglobalshop.com`
  - Sandbox API: `https://open-api-sandbox.tiktokglobalshop.com`
  - Auth Portal (ROW/BR): `https://services.tiktokshop.com/open/authorize`
  - Token API: `https://auth.tiktok-shops.com/api/v2/token/get` e `https://auth.tiktok-shops.com/api/v2/token/refresh`
- **Camada de Banco (`models.py` & `schemas.py`)**:
  - `TiktokConfiguracao`: adicionar `service_id`, `shop_cipher`, `ambiente` (`producao` default / `sandbox`), `seller_name`, `access_token_expires_at`, `refresh_token_expires_at`.
  - `Pedido`: adicionar `tiktok_order_id` (indexado), `tiktok_order_status`, `tiktok_historico` (JSON).
- **Serviço (`tiktok_service.py`)**:
  - `_generate_signature(path, params, body_str="")` seguindo exatamente `app_secret + path + sorted(params) + body_str + app_secret`.
  - `_make_request(method, path, params=None, body=None, include_shop_cipher=True)` com refresh automático de token, serialização determinística de JSON e header `x-tts-access-token`.
  - `authenticate(code)` + `refresh_access_token()` + `get_authorized_shops()` (`/authorization/202309/shops`).
  - `list_orders()` usando `POST /order/202309/orders/search` e normalizando campos (`id`, `order_id`, `payment_amount`, `total_amount`, `create_time`, `order_status`, `buyer_email`, `ja_importado`).
  - `import_order(order_id)` usando `GET /order/202309/orders?ids=...`, criando/buscando cliente, produtos e gravando `Pedido` com `tiktok_order_id`.
  - `process_webhook(raw_body, auth_header)` validando HMAC-SHA256 (`app_key + raw_body`), deduplicando por `tts_notification_id` e atualizando status/histórico do pedido.
- **Endpoints (`tiktok.py`)**:
  - Atualizar `/tiktok/pedidos`, `/tiktok/pedidos/{order_id}/importar`, `/tiktok/teste-conexao`, `/tiktok/auth_url`, `/tiktok/auth`, `/tiktok/sync`.
  - Adicionar `POST /tiktok/webhook` (público, validado por assinatura HMAC).
- **Frontend**:
  - Criar `frontend/src/pages/TiktokCallback.jsx` e registrar `/tiktok/callback` em `frontend/src/App.jsx`.
- **Documentação & Testes**:
  - `backend/tests/test_tiktok_service.py` com testes unitários abrangentes (assinatura, webhook, OAuth/refresh, listagem, importação).
  - `docs/tiktok-shop-setup.md` com passo a passo completo para finalizar no TikTok Shop Partner Center.

