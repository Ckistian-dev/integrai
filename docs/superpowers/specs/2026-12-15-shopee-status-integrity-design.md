# Design: Integridade de Envios, Recebimentos e Reconciliação de Status Shopee

**Data:** 2026-12-15
**Escopo:** Correção ponta a ponta dos fluxos de envio (ERP -> Shopee), recebimento passivo (Webhook), reconciliação ativa (Scheduler/Polling), contratos de schema/API, frontend de regras e testes reais de integração.

---

## 1. Intenção e Motivação

Auditoria técnica e análise de logs de produção (`logs/integrai_logs_2026-12-12.txt`, `2026-12-14.txt`) identificaram falhas silenciosas críticas nos fluxos de status da Shopee:
1. A Shopee OpenAPI v2 frequentemente responde HTTP `200` com `error: ""` e `response.update_result: "failed"` em `update_tracking_status`; o ERP interpreta como sucesso, avança `shopee_order_status` para `COMPLETED`/`TO_CONFIRM_RECEIVE` e grava datas de entrega falsas.
2. `target_status` explícito/manual pode ser sobrescrito por `default_status` se `default_prio > target_prio`.
3. Alterações em `PUT /api/v1/generic/pedidos/{id}` e `batch-update` têm divergências de schema (`PedidoUpdate`), não sincronizam colunas modificadas de regras Shopee em lote, não retornam warnings e podem commitar datas em falhas de canal SSL.
4. O cache `_LAST_SYNCED_STATE` em `intelipost.py` marca falhas da Shopee como já sincronizadas, suprimindo retries futuros.
5. O webhook `POST /api/v1/shopee/webhook` não verifica assinatura HMAC-SHA256 quando o header `Authorization` é enviado, possui busca cross-tenant sem `id_empresa` e ignora atualização de código de rastreio se já houver valor antigo.
6. Os status `CANCELLED`, `IN_CANCEL`, `UNPAID` e `TO_RETURN` aparecem como selecionáveis para envio no ERP/regras, embora sejam geridos na Shopee e não possuam ação de saída no ERP.
7. Não existe reconciliação ativa (polling) na Shopee para recuperar notificações de webhook perdidas.

---

## 2. Objetivos, Não-Objetivos e Anti-Objetivos

### Objetivos
- Garantir que **nenhuma falha da Shopee** (`update_result == "failed"`, erro de `arrange_shipment`, erro HTTP/rede) seja gravada ou reportada como sucesso.
- Respeitar explicitamente o `target_status` manual (sem sobrescrita por `default_status` e sem bloqueio da trava automática quando `is_manual=True`).
- Alinhar `PedidoUpdate`, `generic.py` (`update_item` e `batch_update_items`), `shopee.py`, `nfe_service.py` e `intelipost.py` aos contratos reais do `ShopeeService`.
- Blindar o webhook `POST /api/v1/shopee/webhook` com validação HMAC-SHA256 condicional ao header `Authorization` (HTTP `401` se inválido; alerta em log se ausente), deduplicação de eventos e isolamento por empresa.
- Impedir envio manual/regra de status exclusivamente de leitura da Shopee (`CANCELLED`, `IN_CANCEL`, `UNPAID`, `TO_RETURN`), mantendo-os visíveis como leitura quando vindos da Shopee.
- Adicionar reconciliação ativa periódica (scheduler + endpoint sob demanda) consultando `get_order_detail` para pedidos Shopee em aberto no ERP.
- Substituir testes fictícios em `test_generic_shopee_triggers.py` e cobrir todos os fluxos novos/corrigidos com testes reais.

### Não-Objetivos
- **Não** alterar `Pedido.situacao` a partir do webhook ou do polling da Shopee. Webhook e polling continuam atualizando apenas `shopee_order_status`, `shopee_tracking_number`, `shopee_shipping_carrier`, `data_despacho`, `data_entrega`, `data_finalizacao` e `shopee_historico`.
- **Não** implementar endpoint `/api/v2/order/cancel_order` nem fluxo de cancelamento ERP -> Shopee.
- **Não** alterar a integração de importação financeira/fiscal (`import_order` pagamentos/IPI) além do escopo de status/falha de busca.

### Anti-Objetivos
- Nunca aceitar `update_result == "failed"` como sucesso.
- Nunca gravar `_LAST_SYNCED_STATE` no `intelipost.py` quando a sincronização Shopee falhar.
- Nunca permitir que `batch_update_items` ou `nfe_service` silenciem falhas de envio Shopee sem log/aviso.
- Nunca derrubar webhooks legítimos que eventualmente cheguem sem header `Authorization` em ambientes sem configuração completa, mas **sempre** rejeitar com HTTP `401` qualquer assinatura presente e inválida.

---

## 3. Arquitetura e Decisões de Design

### 3.1. Envio de Status e Rastreio (`ShopeeService`)

1. **Detecção real de falha em `update_tracking_status` (`shopee_service.py`):**
   - Extrair `update_result = str((data.get("response") or {}).get("update_result") or "").strip().lower()` quando `isinstance(data.get("response"), dict)`.
   - `is_success = (resp.status_code == 200) and (not err_code) and (update_result != "failed")`.
   - Se `update_result == "failed"` sem `err_code`/`err_msg`, classificar como falha:
     - `is_success = False`
     - `status_res = "error" if is_manual else "warning"`
     - `message = "A Shopee recusou a atualização logística (update_result=failed). Verifique se o pedido utiliza Logística Integrada ou já foi finalizado."`
     - **Não** alterar `pedido.shopee_order_status`, `rastreio_enviado`, `data_entrega` ou `data_finalizacao`.
   - **Canal SSL (`is_ssl_channel`)**: quando `is_ssl_channel=True` e a API recusar `logistics_delivery_done`, **não** gravar `data_entrega` nem `data_finalizacao` dentro de `update_tracking_status` (evitando commit parcial em falha automática).

2. **Restrição de status alvo de envio (Read-Only vs. Enviáveis):**
   - Constante `SHOPEE_SENDABLE_STATUSES = {"READY_TO_SHIP", "PROCESSED", "SHIPPED", "TO_CONFIRM_RECEIVE", "COMPLETED"}` e `SHOPEE_READONLY_STATUSES = {"CANCELLED", "IN_CANCEL", "UNPAID", "TO_RETURN"}`.
   - Em `update_shopee_order_status`:
     - Se um `target_status` explícito (manual) ou uma regra casada resultar em um status de `SHOPEE_READONLY_STATUSES`, abortar sem chamar API Shopee retornando `{"success": False, "status": "error" if is_manual else "skipped", "message": "O status '<STATUS>' é gerenciado exclusivamente pela Shopee e não pode ser enviado pelo ERP."}` (e gravar tentativa em `shopee_historico` quando `is_manual=True`).
   - No frontend:
     - `ShopeeStatusRulesInput.jsx`: filtrar `STATUS_SHOPEE_OPTIONS` (ou usar lista `STATUS_SHOPEE_SENDABLE_OPTIONS`) exibindo apenas os 5 status enviáveis (`READY_TO_SHIP`, `PROCESSED`, `SHIPPED`, `TO_CONFIRM_RECEIVE`, `COMPLETED`) nas regras de envio.
     - Em `Pedido.shopee_order_status` (`models.py`): manter os 9 valores em `options` para leitura/exibição quando recebidos da Shopee, mas `generic.py` rejeitará com HTTP `400` se o usuário tentar alterar manualmente para um status de `SHOPEE_READONLY_STATUSES`. (No `GenericForm.jsx` / `InputFields.jsx`, manter o campo como `select` padrão; se o valor atual for read-only, continua visível, mas tentar submeter alteração manual para status read-only falha com toast claro vindo do backend).

3. **Prioridade e Não-Sobrescrita de `target_status` Manual:**
   - Em `update_shopee_order_status`: rastrear `manual_target_provided = bool(target_status)`.
   - Avaliar regras customizadas apenas quando `not manual_target_provided`.
   - Avaliar `default_status` (`situacao` / `status_intelipost`) apenas quando `not manual_target_provided` (ou quando nenhuma regra casou e `not manual_target_provided`), evitando que `situacao` (ex.: `Entregue` nível 40) sobrescreva um `target_status` manual (ex.: `SHIPPED` nível 30).
   - Se `target_shopee_status` continuar `None` após regras e mapeamento padrão, retornar `{"success": True, "status": "skipped", "message": "Nenhum status Shopee alvo aplicável ao estado atual do pedido."}` sem consultar `get_order_detail` nem commitar desnecessariamente.

4. **Encadeamento `arrange_shipment` -> `update_tracking_status` para `SHIPPED`/`PROCESSED`:**
   - Quando `target_shopee_status` exigir despacho (`PROCESSED`/`SHIPPED`):
     - Executar `ship_result = self.arrange_shipment(order_sn=order_sn, pedido=pedido)`.
     - Se `ship_result.get("status") in ("warning", "error")`:
       - Gravar ocorrência em `shopee_historico` (dentro de `arrange_shipment` ou imediatamente no orquestrador) com `sucesso=False`, `status_retorno=ship_result["status"]` e `response=ship_result.get("data")`.
       - **Não** chamar `update_tracking_status("logistics_pickup_done")` caso `pedido.shopee_order_status` ainda esteja em pré-despacho (`""`, `None`, `UNPAID`, `INVOICE_PENDING`, `READY_TO_SHIP`) e `ship_result` falhou (exceção: se `ship_result` retornou `status="success"` ou se o `order_detail`/status atual já for `PROCESSED`/`SHIPPED`). Se abortar, retornar `{"success": False, "status": ship_result["status"], "message": ship_result["message"], "ship_result": ship_result}` sem preencher `data_despacho`.
     - Quando `arrange_shipment` suceder (ou pedido já estiver `PROCESSED`/`SHIPPED`), chamar `pickup_result = self.update_tracking_status(..., logistics_status="logistics_pickup_done", is_manual=is_manual)`.
     - Se `not pickup_result.get("success")`, se `is_manual=True` retornar erro (`success=False`); se `is_manual=False` e `ship_result.get("status") != "success"`, propagar `success=False`.
   - No passo final (`L1909-1911`), só ajustar `pedido.shopee_order_status = "TO_CONFIRM_RECEIVE"` se `delivery_result and delivery_result.get("success")` (já garantido quando `update_result == "failed"` retornar `success=False`).

5. **Resiliência HTTP e Concorrência de Token:**
   - Adicionar helper `_request_with_retry(method, url, ...)` em `ShopeeService` com:
     - Até 2 retries para timeout / `ConnectionError` / HTTP `429` / `5xx` (backoff curto: `0.5s`, `1.0s`).
     - Lock por `id_empresa` (`threading.Lock` em cache de módulo `_TOKEN_REFRESH_LOCKS[id_empresa]`) em `force_refresh_token` com dupla checagem de `token_expires_at` após `self.db.refresh(self.config)` para evitar race condition entre threads paralelas (ex.: `_SHOPEE_SYNC_SEMAPHORE = 2`).

---

### 3.2. Integração `schemas.py`, `generic.py`, `shopee.py`, `intelipost.py` e `nfe_service.py`

1. **`PedidoUpdate` (`backend/app/core/db/schemas.py`):**
   - Adicionar campos opcionais:
     - `shopee_order_sn: Optional[str] = None`
     - `shopee_order_status: Optional[str] = None`
     - `shopee_buyer_username: Optional[str] = None`
     - `shopee_tracking_number: Optional[str] = None`
     - `shopee_shipping_carrier: Optional[str] = None`

2. **`PUT /api/v1/generic/pedidos/{id}` (`generic.py`):**
   - No bloco manual (`L3600-3633`):
     - Se `update_shopee_order_status(..., is_manual=True)` retornar `not res_manual.get("success")`, levantar `HTTPException(400, detail=f"Erro ao alterar status na Shopee: {msg_err}")` e fazer rollback da sessão antes de retornar.
     - Se suceder, sincronizar `validated_data` (`shopee_order_status`, `shopee_tracking_number`, `shopee_shipping_carrier`, `data_despacho`, `data_entrega`, `data_finalizacao`) com os valores atualizados em `db_obj`, espelhando o padrão de `_handle_manual_meli_status_update` (`L3649-3668`), para que `crud.update` não sobrescreva com o payload antigo.
   - No disparo automático pós-commit (`L3874-3885`):
     - Capturar snapshot de `old_dates = {data_despacho, data_entrega, data_finalizacao}` **imediatamente após `crud.update`** (e antes de chamar `shopee_svc.update_shopee_order_status`), preservando datas já preenchidas pela mudança de `situacao` em `L3569-3575`. Em caso de `not res_auto.get("success")` e `res_auto.get("status") not in ("skipped", "info")`, restaurar `shopee_order_status` e `old_dates`.
     - Se `response is not None` e `not res_auto.get("success")` e `res_auto.get("status") not in ("skipped", "info")`, expor header `X-Shopee-Sync-Warning` (e incluir em `Access-Control-Expose-Headers`), espelhando `X-Meli-Sync-Warning`.
   - No envio automático de rastreio (`L3920-3942`):
     - Verificar `track_res = shopee_svc.send_shopee_tracking_link(...)`; se `not track_res.get("success")` e `track_res.get("status") not in ("skipped", "info")`, registrar `log_error(..., ShopeeErrorCode.TRACKING_FAILED, ...)`.

3. **`PUT /api/v1/generic/pedidos/batch-update` (`generic.py`):**
   - Carregar `ShopeeConfiguracao` da empresa (colunas de `regras_atualizacao_status` e `campo_link_rastreio`), espelhando o bloco do Mercado Livre.
   - Salvar `old_shopee_status_by_id` e `old_shopee_tracking_by_id` antes do update em lote.
   - Acionar sincronização Shopee se houver mudança em `situacao`, `status_intelipost`, colunas de `regras_atualizacao_status` ou `campo_link_rastreio`.
   - Verificar `res_shopee = shopee_svc.update_shopee_order_status(item, is_manual=False)`: se `not res_shopee.get("success")` e `res_shopee.get("status") not in ("skipped", "info")`, restaurar `item.shopee_order_status` (se mudou), registrar `log_error` e adicionar em `shopee_sync_warnings`, retornando `resp_payload["shopee_sync_warnings"]` quando houver avisos.
   - Se `shopee_campo_rastreio` mudou e não está vazio e `not item.rastreio_enviado`, chamar `shopee_svc.send_shopee_tracking_link(...)`.

4. **Endpoints Dedicados (`shopee.py`):**
   - `POST /shopee/pedidos/{pedido_id}/atualizar-status`: passar `is_manual=True` para `update_shopee_order_status`; considerar `is_success = bool(res.get("success"))`.
   - `POST /shopee/pedidos/{pedido_id}/confirmar-entrega`: passar `is_manual=True` para `update_shopee_order_status(pedido=pedido, target_status="COMPLETED", is_manual=True)`; retornar `"success": bool(res.get("success"))` (sem mascarar `"info"` como `True`).

5. **Intelipost Background Sync (`intelipost.py`):**
   - `_run_shopee_sync_sync` deve retornar `bool`:
     - Verificar `status_res = shopee_svc.update_shopee_order_status(pedido, is_manual=False)`.
     - Se `tracking_url` presente e `not pedido.rastreio_enviado`, verificar `track_res = shopee_svc.send_shopee_tracking_link(pedido, tracking_url)`.
     - Só atualizar `_LAST_SYNCED_STATE[state_key] = current_state` se `status_res.get("success")` (ou `status == "info"`/`"skipped"`) **e** o envio de rastreio (quando disparado) não tiver falhado com `"error"`/`"warning"`.
     - Incluir `getattr(pedido, "shopee_order_status", "")` e `getattr(pedido, "rastreio_enviado", False)` na tupla `current_state`.
   - `_sync_shopee_order_background` deve retornar o `bool` retornado por `_run_shopee_sync_sync` (e `reconciliar_pedidos_intelipost_em_aberto` usar `shopee_synced = (await _sync_shopee_order_background(...)) is True`).

6. **NF-e Faturamento (`nfe_service.py`):**
   - Em `_executar_integracoes_faturamento` (`L5179-5199`): capturar `res_xml = shopee_service.upload_xml(...)`, normalizar `shopee_res = {"success": res_xml.get("status") == "success", **res_xml}` em `self._last_shopee_res` e retornar `"shopee": shopee_res` nas respostas de `emitir_nfe` (`L2236-2245` e `L4189-4198`). Se `not shopee_res["success"]`, registrar `log_error("NFE", "faturamento", "_executar_integracoes_faturamento", NfeErrorCode.TRANSMISSAO_SHOPEE_FAILED, ...)`.
   - **Decisão explícita de não-bloqueio:** diferentemente de `meli_res`/`intelipost_res`/`tiktok_res`, falha de `upload_xml` **não** bloqueia `all_ok` nem impede a transição para `PedidoSituacaoEnum.expedicao` (`L2232` e `L4177-4185`), evitando travar expedição de pedidos Shopee caso o XML já tenha sido enviado pelo Seller Center ou haja recusa pontual da API de NF-e da Shopee.
   - Em `emitir_nfe` (`L2233` e `L4184`), quando `pedido.situacao` avançar para `PedidoSituacaoEnum.expedicao` em pedido Shopee, disparar `ShopeeService.update_shopee_order_status(pedido, is_manual=False)` dentro de `try/except` com `log_error` em falha (sem derrubar a emissão da NF-e).

---

### 3.3. Recebimento Passivo (Webhook `POST /api/v1/shopee/webhook`)

1. **Validação HMAC-SHA256 Condicional e Leitura de Raw Body (`shopee.py`):**
   - Ler `raw_body = await request.body()` antes de `json.loads(raw_body)` para preservar exatamente os bytes enviados pela Shopee.
   - Remover o bloco `if not id_empresa:` duplicado (`L386-388`).
   - Se o header `Authorization` estiver presente na requisição:
     - Exigir que `id_empresa` e `ShopeeConfiguracao.partner_key` existam; caso contrário, registrar `log_warning` com `ShopeeErrorCode.WEBHOOK_SIGNATURE_INVALID` e retornar `HTTPException(status_code=401, detail="Assinatura webhook Shopee inválida.")`.
     - Validar assinatura oficial Shopee OpenAPI v2: `HMAC-SHA256(partner_key, f"{callback_url}|{raw_body_str}").hexdigest()` comparado com `hmac.compare_digest` (aceitando a URL configurada em env `SHOPEE_WEBHOOK_URL` se definida, ou `str(request.url)` — também tolerando equivalência `http`/`https` por proxy reverso quando atrás de `X-Forwarded-Proto`).
     - Se a assinatura não bater: registrar `log_warning(..., ShopeeErrorCode.WEBHOOK_SIGNATURE_INVALID, ...)` e retornar **HTTP 401**.
   - Se o header `Authorization` estiver ausente:
     - Registrar `log_warning` informando webhook recebido sem header `Authorization` (`shop_id`, `order_sn`, `code`) e prosseguir com o processamento normal (decisão do usuário para compatibilidade com webhooks sem header).

2. **Processamento e Isolamento (`ShopeeService.process_shopee_webhook`):**
   - **Busca com isolamento de empresa:** remover os fallbacks globais sem `id_empresa` (`L2151-2154` e `L2162-2165`) e remover o fallback perigoso `id_sequencial == int(order_sn)` (`L2167-2171`), pois `shopee.py` já identifica `id_empresa` por `shop_id` ou por `Pedido.shopee_order_sn == order_sn`. Manter busca em `id_empresa` por `shopee_order_sn == order_sn` e fallback em `id_empresa` por `observacao ilike f"%{order_sn}%"`.
   - **Não alterar `Pedido.situacao`:** manter intacto `pedido.situacao`. Atualizar apenas `shopee_order_status`, `shopee_tracking_number`, datas (`data_despacho`, `data_entrega`, `data_finalizacao`) e `shopee_historico`.
   - **Atualização de rastreio (`code == 4`):** se `tracking_no` vier preenchido e não vazio, atualizar `pedido.shopee_tracking_number = str(tracking_no).strip()` mesmo que já existisse um código anterior (registrando no comentário quando houver alteração).
   - **Deduplicação simples de histórico:** antes de inserir em `shopee_historico`, verificar os últimos registros para evitar duplicar entrada idêntica (`origem == "webhook_shopee"`, mesmo `code`, mesmo `data_evento` e mesmo `status_shopee`/`logistics_status`/`tracking_number`).
   - Remover `except Exception: pass` no commit final (`L2296-2297`); usar `self.db.rollback()` e `log_error` se o commit falhar.

---

### 3.4. Reconciliação Ativa (Polling Scheduler + Endpoint `/shopee/sync` e `/shopee/pedidos/reconciliar-ativos`)

Seguindo exatamente o padrão arquitetural de [intelipost.py](file:///C:/Users/Administrator/Desktop/Trabalho/ERP%20Talatto/backend/app/api/v1/endpoints/intelipost.py#L1305-L1598) e [main.py](file:///C:/Users/Administrator/Desktop/Trabalho/ERP%20Talatto/backend/app/main.py#L84-L86):

1. **Critério de seleção de pedidos em aberto:**
   - Pedidos com `shopee_order_sn` preenchido (`isnot(None)` e `!= ""`) e `shopee_order_status` ainda não terminal (`is_(None)` ou `not_in(['COMPLETED', 'CANCELLED'])`) e `situacao != PedidoSituacaoEnum.cancelado`.
   - Quando `id_empresa is None` (execução global do scheduler), filtrar empresas com `ShopeeConfiguracao` que possuam `shop_id`, `partner_id`, `partner_key` e `access_token` não vazios (checando `access_token` em Python por usar `EncryptedString`).
   - Ordenar candidatos via cache em memória `_SHOPEE_LAST_POLLED_AT` (menos recentemente consultados primeiro) e limitar a `limit` por ciclo (default `50`), agrupando por `id_empresa` para reutilizar `ShopeeService(db, emp_id)` e usar chamadas em lote de até `50` `order_sn`s por requisição em `/api/v2/order/get_order_detail` (`get_shopee_orders_details_batch(order_sns: List[str]) -> Dict[str, dict]`).

2. **Reconciliação de cada pedido retornado:**
   - Atualizar `shopee_order_status`, `shopee_tracking_number` (se vier novo), `shopee_shipping_carrier` e datas (`data_despacho`, `data_entrega`, `data_finalizacao`) usando a mesma regra do webhook (**sem alterar `Pedido.situacao`**).
   - Se `shopee_order_status`, `shopee_tracking_number` ou `shopee_shipping_carrier` mudaram em relação ao banco, gravar entrada em `shopee_historico` com `"origem": "polling_shopee"` e commitar.

3. **Scheduler & Endpoints:**
   - Função `reconciliar_pedidos_shopee_em_aberto(db: Session, id_empresa: Optional[int] = None, limit: int = 50) -> Dict[str, Any]` em `shopee.py` (ou serviço dedicado chamado por `shopee.py`).
   - `shopee_sync_scheduler_loop()` + `start_shopee_sync_scheduler()` configurável por env vars `SHOPEE_SYNC_INITIAL_DELAY_SECONDS` (default `90`) e `SHOPEE_SYNC_INTERVAL_SECONDS` (default `1800`, mínimo `60`), registrado em `main.py:on_startup()`.
   - `POST /api/v1/shopee/pedidos/reconciliar-ativos` (autenticado, escopado para `current_user.id_empresa`) para disparo sob demanda.
   - `POST /api/v1/shopee/sync`: além de validar/renovar o `access_token`, executar reconciliação dos pedidos em aberto da empresa (com `limit=50`) retornando o resumo (`consultados`, `atualizados`, `erros`) junto com a mensagem de sucesso.

---

### 3.5. Escopo de Testes

- **`backend/tests/test_shopee_service_status.py`:**
  - `update_tracking_status` com `response.update_result == "failed"` (HTTP 200, `error: ""`) retorna `success=False`, não altera `shopee_order_status`/`data_entrega` e grava `sucesso=False` no histórico.
  - `update_shopee_order_status` com `target_status="SHIPPED"` manual em pedido com `situacao=entregue` não sobrescreve para `COMPLETED`.
  - `update_shopee_order_status` bloqueia envio de `CANCELLED`/`IN_CANCEL`/`UNPAID`/`TO_RETURN`.
  - `update_shopee_order_status("SHIPPED")` quando `arrange_shipment` retorna `warning` não chama `update_tracking_status` (se pedido em `READY_TO_SHIP`) e grava histórico da falha.
  - Lock de `force_refresh_token` evita duplo refresh concorrente quando token já foi renovado por outra thread.
- **`backend/tests/test_generic_shopee_triggers.py`:**
  - Reescrever usando `TestClient` / chamadas reais ao endpoint `PUT /api/v1/generic/pedidos/{id}` e `PUT /api/v1/generic/pedidos/batch-update` (com `ShopeeService` mockado na fronteira HTTP/serviço e SQLite in-memory, espelhando o padrão real do repo):
    - Alteração manual de `shopee_order_status` com falha retorna HTTP `400`, faz rollback e mantém valor anterior.
    - Alteração manual bem-sucedida de `shopee_order_status` persiste o status retornado por `ShopeeService` (inclusive `PedidoUpdate` aceitando campos Shopee).
    - Alteração de coluna de regra customizada Shopee em `PUT /pedidos/{id}` e `batch-update` dispara sincronização Shopee e retorna `shopee_sync_warnings` / restaura status em falha.
    - Tentativa manual de enviar status read-only (`CANCELLED`) retorna HTTP `400`.
- **`backend/tests/test_shopee_webhook.py`:**
  - Assinatura HMAC-SHA256 válida no header `Authorization` -> `200` e processa evento.
  - Assinatura HMAC-SHA256 inválida no header `Authorization` -> `401` e registra `WEBHOOK_SIGNATURE_INVALID`.
  - Webhook sem header `Authorization` -> `200` com alerta de log e processamento normal.
  - Webhook `code == 3` (`CANCELLED`, `SHIPPED`, `COMPLETED`) mantém `Pedido.situacao` intacto e atualiza `shopee_order_status` + datas.
  - Webhook `code == 4` atualiza `shopee_tracking_number` mesmo quando já havia rastreio anterior, e deduplica reenvio idêntico no `shopee_historico`.
- **`backend/tests/test_shopee_reconciliation.py`:**
  - `get_shopee_orders_details_batch` consultando até 50 pedidos por chamada.
  - `reconciliar_pedidos_shopee_em_aberto` atualizando status/rastreio/datas sem alterar `Pedido.situacao`, ignorando pedidos `COMPLETED`/`CANCELLED`, e atualizando `shopee_historico` com `origem="polling_shopee"`.
  - `POST /api/v1/shopee/sync` e `POST /api/v1/shopee/pedidos/reconciliar-ativos`.
- **`backend/tests/test_intelipost_reconciliation.py` (ou novo teste dedicado):**
  - `_run_shopee_sync_sync` não grava `_LAST_SYNCED_STATE` quando `update_shopee_order_status` retorna `success=False`, permitindo nova tentativa no próximo ciclo.
- **`backend/tests/test_shopee_metadata.py` e Frontend:**
  - Atualizar `test_shopee_metadata.py` se necessário (mantendo os 9 valores em `Pedido.shopee_order_status` para leitura) e validar build/sintaxe de `ShopeeStatusRulesInput.jsx` com apenas os 5 status enviáveis.

