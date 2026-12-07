# Design: Finalização da Integração TikTok Shop (Conexão, XML NF-e e Filtros/Ordenação)

**Data:** 2026-12-07  
**Base anterior:** `docs/superpowers/specs/2026-11-23-tiktok-shop-integration-design.md`

## 1. Contexto e Objetivos
Resolver os três problemas remanescentes para fechar o ciclo completo da integração TikTok Shop (Open API v202309+ / v202502 - Brasil) no ERP Talatto:
1. **Finalizar integração e conectar:** eliminar bloqueios no fluxo OAuth/UI, adicionar ações de teste/autorização/desconexão, corrigir tratamento de `403`, mascarar segredos na resposta da API e destravar faturamento de pedidos importados.
2. **Envio de XML ao criar/autorizar NF-e:** implementar transmissão automática do XML autorizado da NF-e para o TikTok Shop Brasil (`POST /fulfillment/202502/invoice/upload`), flag de controle no `Pedido`, endpoint e ação de reenvio manual e processamento do webhook `INVOICE_STATUS_CHANGE` (tópico `36`).
3. **Filtros e ordenação padrão ("pedidos mais recentes"):** garantir que `/tiktok_pedidos` abra ordenado por `create_time` decrescente (`DESC`) na API do TikTok e no frontend, suportar paginação por cursor e fazer os filtros rápidos e avançados (`order_status`, `ja_importado`, busca textual e datas `gte`/`lte`) funcionarem de ponta a ponta.

## 2. Não-Objetivos
- Não alterar a ordenação ou persistência da tela geral `/pedidos` (escopo confirmado para `/tiktok_pedidos`).
- Não implementar geração de etiqueta (`Get Package Shipping Document`) ou `Ship Package` nesta entrega além da captura de `tiktok_package_id` necessária para o `Upload Invoice`.

---

## 3. Arquitetura e Especificação por Frente

### Frente A: Finalizar Integração e Conectar
1. **OAuth Callback sem duplo disparo (`frontend/src/pages/TiktokCallback.jsx`)**
   - Adicionar guarda `useRef` (`hasRunRef`) idêntica a `MeliCallback.jsx` para evitar dupla chamada de `POST /tiktok/auth` no `React.StrictMode` (código OAuth é de uso único).
   - Validar/repassar `state` no backend (`POST /tiktok/auth`): quando `state` estiver presente e for numérico, validar correspondência com `current_user.id_empresa` (retornando HTTP 400 se divergir).
2. **Preservação de HTTP 403 e tratamento de erro no proxy (`backend/app/api/v1/endpoints/tiktok.py`, `frontend/src/pages/GenericList.jsx`)**
   - Em `GET /tiktok/pedidos`, capturar `HTTPException` antes de `Exception` e relançar (`except HTTPException: raise`), preservando `403` quando `access_token` estiver ausente ou expirado sem refresh.
   - Em `GenericList.jsx` (`handleTiktokSyncClick`), quando `POST /tiktok/sync` falhar por falta de configuração (400 `"Configuração Tiktok Shop não encontrada."`), informar claramente e redirecionar para `/tiktok_configuracoes/new`; no sucesso, garantir `setIsFetchingData(false)` em `finally`.
3. **Ações de conexão na tela de configuração (`frontend/src/pages/GenericForm.jsx`, `backend/app/api/v1/endpoints/tiktok.py`, `backend/app/core/service/tiktok_service.py`)**
   - Adicionar `TiktokService.disconnect()` e `DELETE /tiktok/connection` (limpa `access_token`, `refresh_token`, `shop_id`, `shop_cipher`, `seller_name`, `access_token_expires_at`, `refresh_token_expires_at` e commita, seguindo padrão `shopee.py`).
   - Em `GenericForm.jsx` quando `modelName === 'tiktok_configuracoes'`:
     - Exibir botões **Testar Conexão** (`POST /tiktok/teste-conexao`), **Autorizar / Conectar Loja** (chama `GET /tiktok/auth_url` e redireciona após salvar/se já existir config) e **Desconectar** (`DELETE /tiktok/connection` quando conectado).
4. **Segurança e consistência de modelos/schemas (`backend/app/core/db/schemas.py`, `backend/app/core/db/models.py`, `backend/app/core/service/tiktok_service.py`)**
   - Adicionar `@field_serializer('app_secret', 'access_token', 'refresh_token', check_fields=False)` em `schemas.TiktokConfiguracao` mascarando com `"********"` quando preenchido (compatível com a preservação de `"********"` em `generic.py`).
   - Declarar `tiktok_order_id`, `tiktok_package_id`, `tiktok_order_status`, `tiktok_xml_enviado`, `tiktok_historico` nos schemas de `Pedido` (`PedidoBase`/`PedidoUpdate`/`Pedido`) para que o `/generic/pedidos` exponha e atualize corretamente esses campos.
   - Em `TiktokService.import_order`:
     - Definir `volumes_quantidade=1` por padrão (se não houver campo explícito) para não bloquear emissão de NF-e no `NFeService.emitir_nfe`.
     - Salvar `tiktok_package_id` extraído de `order_data.get("packages", [{}])[0].get("id")` (quando presente).
   - Ajustes de navegação/UI: incluir `/tiktok_pedidos` em `isIntegraActive` (`MainLayout.jsx`), adicionar `tiktok_configuracoes` em `HUMAN_MODEL_NAMES` (`breadcrumbUtils.jsx`) e suportar `tiktok_historico` no formatador de histórico (`InputFields.jsx`).
5. **Documentação de Setup (`docs/tiktok-shop-setup.md`)**
   - Atualizar a lista de escopos obrigatórios no Partner Center incluindo **`Fulfillment Basic` (`seller.fulfillment.basic`)** para o `POST /fulfillment/202502/invoice/upload`, além de `seller.authorization.info` e `seller.order.info`, e documentar o webhook tópico `36` (`INVOICE_STATUS_CHANGE`).

---

### Frente B: Envio do XML ao Criar/Autorizar NF-e
1. **Contrato Oficial TikTok Shop Open API (Verificado na documentação Partner Center)**
   - Endpoint: `POST /fulfillment/202502/invoice/upload`
   - Escopo obrigatório: `seller.fulfillment.basic`
   - Headers: `content-type: application/json`, `x-tts-access-token: <access_token>`
   - Query params assinados (`_generate_signature`): `app_key`, `timestamp`, `shop_cipher`, `sign`
   - Body JSON:
     ```json
     {
       "invoices": [
         {
           "package_id": "<tiktok_package_id>",
           "order_ids": ["<tiktok_order_id>"],
           "file_type": "XML",
           "file": "<base64_utf8_xml>"
         }
       ]
     }
     ```
   - Resposta: verificar `code == 0` **e** lista `data.errors` (o endpoint pode retornar `code == 0` com erros por item em `data.errors`, incluindo `10007014` `"The invoice already exists in the upload"` que deve ser tratado como sucesso idempotente/aviso).
2. **Descoberta automática de `package_id` (`TiktokService.upload_xml`)**
   - Método `TiktokService.upload_xml(order_id: str, xml_content: str, chave_acesso: str = None, numero_nf: str = None, package_id: str = None) -> Dict[str, Any]`:
     - Normalizar XML (`<?xml ...`) e codificar em Base64 UTF-8 (validando limite <= 1 MB).
     - Resolver lista de `package_ids`: usar `package_id` informado ou `pedido.tiktok_package_id`; se ausente, consultar `GET /order/202309/orders?ids={order_id}` para extrair `packages[].id` (persistindo o primeiro em `pedido.tiktok_package_id` se encontrado). Se ainda não houver `package_id`, retornar `{"status": "error", "message": "..."}` com erro explícito sem derrubar a autorização da NF-e.
     - Enviar `POST /fulfillment/202502/invoice/upload` via `_make_request` (aproveitando refresh automático e assinatura HMAC).
     - Se sucesso (sem erros em `data.errors`, ou apenas erro `10007014` / mensagem de já enviado), marcar `pedido.tiktok_xml_enviado = True`, registrar entrada no `pedido.tiktok_historico` e retornar `{"status": "success", ...}`.
3. **Banco de Dados (`backend/app/core/db/models.py` + `sync.py`)**
   - Adicionar em `Pedido` (`aba Integrações -> sub_tab Tiktok Shop`):
     - `tiktok_package_id = Column(String, nullable=True, ...)`
     - `tiktok_xml_enviado = Column(Boolean, default=False, ...)`
   - (`sync_missing_columns_and_enums` criará automaticamente as colunas faltantes no startup.)
4. **Integração no Faturamento (`backend/app/core/service/nfe_service.py` e `frontend/src/pages/GenericList.jsx`)**
   - Em `NFeService._executar_integracoes_faturamento` (executado após `cStat == 100` e também na reexecução quando já autorizada):
     - Detectar pedido TikTok por `pedido.origem_venda == "Tiktok Shop"` ou `bool(pedido.tiktok_order_id)` (fallback regex `ID Tiktok:\s*([A-Za-z0-9]+)` na `observacao`).
     - Se `settings.ENVIRONMENT != "production"` e a configuração TikTok não estiver conectada/em sandbox explícito? Seguir comportamento confirmado: fora de `"production"` simular envio (`{"success": True, "message": "Simulado: XML enviado para o TikTok Shop (Ambiente de Testes)"}` e `pedido.tiktok_xml_enviado = True`); em `"production"`, chamar `TiktokService.upload_xml(...)` e retornar `tiktok_res = {"success": True/False, "message": ...}` sem impedir que o resultado da SEFAZ seja salvo.
     - Incluir `"tiktok": tiktok_res` no retorno de `emitir_nfe` e tratar falha de `tiktok_res` em `all_ok` apenas se desejado como bloqueio de mudança automática para Expedição (consistente com `meli_res`: se `tiktok_res` existir e `success == False`, mantém situação para alertar o usuário, exibindo toast warning no `GenericList.jsx`).
     - No `GenericList.jsx` (`handleSaveFaturamento`), exibir toast de sucesso/aviso para `data.tiktok`.
5. **Reenvio Manual + Webhook `INVOICE_STATUS_CHANGE`**
   - Novo endpoint `POST /tiktok/pedidos/{pedido_id}/enviar-xml` em `backend/app/api/v1/endpoints/tiktok.py` (busca `Pedido` por `id_sequencial` ou `id` + `id_empresa`, valida `tiktok_order_id` e `xml_autorizado`, chama `TiktokService.upload_xml` e retorna `{"success": bool, "message": str, "details": res}`).
   - Na UI (`GenericList.jsx` na lista `/pedidos` ou `/notas_fiscais`), adicionar ação/botão contextual **"Enviar XML TikTok"** quando o pedido selecionado for TikTok Shop e possuir `xml_autorizado` (exibindo feedback via toast e atualizando a linha).
   - Em `TiktokService.process_webhook`:
     - Tratar payload de tópico `36` (`event_type == 36` ou `data.get("invoice_status")` presente) onde `data` contém `order_ids: [...]`, `package_id`, `invoice_status` (`SUCCESS`, `PROCESSING`, `FAILED`, `INVALID`) e `invalid_reason`.
     - Localizar os pedidos correspondentes em `order_ids` (ou `order_id`), deduplicar por `tts_notification_id`, atualizar `tiktok_xml_enviado = True` quando `invoice_status == "SUCCESS"` (ou `False` se `FAILED`/`INVALID`), gravar `tiktok_package_id` se ausente e registrar no `tiktok_historico` o evento com `invoice_status` e `invalid_reason`.

---

### Frente C: Filtros e Ordenação Padrão "Pedidos Mais Recentes" em `/tiktok_pedidos`
1. **Backend (`backend/app/api/v1/endpoints/tiktok.py`, `backend/app/core/service/tiktok_service.py`)**
   - `GET /tiktok/pedidos` passa a aceitar `sort_by: str = "create_time"`, `sort_order: str = "desc"`, `search_term: str = None` (além de `skip`, `limit`, `filters`).
   - `TiktokService.list_orders(limit, offset, filters=None, sort_by="create_time", sort_order="desc", search_term=None)`:
     - Enviar na query da Open API `/order/202309/orders/search`: `page_size=100`, `sort_field` (`"create_time"` ou `"update_time"`, default `"create_time"`), `sort_order` (`"DESC"` ou `"ASC"`, default `"DESC"`).
     - Quando houver filtros mapeáveis diretamente para a API do TikTok (`order_status` com valor único, intervalo de data em `create_time` -> `create_time_ge` / `create_time_lt`), enviá-los no `body` da busca; paginar via `next_page_token` (limite seguro de páginas para compor `offset + limit` ou filtro local quando necessário) para não ficar preso nos primeiros 50 registros.
     - Suportar integralmente no filtro local os formatos enviados pelo `GenericList.jsx`:
       - `search_term` (busca livre em `id`, `order_id`, `buyer_email`, `order_status`, `payment_method`, nome do comprador).
       - Operadores de filtro: `contains`, `equals`, `starts_with`, `ends_with`, `neq`, e **comparações de data/número `gte`, `lte`, `gt`, `lt`** (normalizando `create_time` para timestamp/datetime comparável com `"YYYY-MM-DD"` e `"YYYY-MM-DD HH:MM:SS"`).
       - Normalização booleana de `ja_importado` (`true`/`false`/`sim`/`não`/`1`/`0`).
     - Aplicar ordenação explícita em Python conforme `sort_by` (default `"create_time"`) e `sort_order` (default `"desc"`), garantindo que quando `sort_by` for `"id"` ou vazio em `tiktok_pedidos` ainda respeite `create_time` desc se não for campo válido diferente, ou ordene corretamente pelo campo solicitado (`create_time`, `payment_amount`, `order_status`, `ja_importado`, `id`).
2. **Metadata e Frontend (`backend/app/api/v1/endpoints/metadata.py`, `frontend/src/pages/GenericList.jsx`)**
   - Em `metadata.py` (`tiktok_pedidos`): configurar `order_status` com `type="select"` e `options` dos status do TikTok Shop e `ja_importado` com `type="select"` (`Sim`/`Não`) ou `boolean`, para que os filtros rápidos dropdown funcionem nativamente na barra de pesquisa do `GenericList.jsx`.
   - Em `GenericList.jsx`:
     - Em `getDefaultPreferences` e no fallback de `fetchData`, quando `isTiktokView` (`modelName === 'tiktok_pedidos'`), definir `defaultSortField = 'create_time'` (em vez de `'id'`) e `direction = 'desc'`.
     - Ao carregar preferências salvas de `tiktok_pedidos`, se `config.sort` estiver ausente ou apontando para `'id'`/`'id_sequencial'` sem escolha explícita de `create_time`/`payment_amount`, normalizar o padrão inicial para `[{ field: 'create_time', direction: 'desc' }]`, e permitir ordenação rápida pelos cabeçalhos/botão padrão "Mais recentes" mesmo fora do modo de edição (`isEditMode`) ou garantindo envio correto de `sort_by=create_time&sort_order=desc`.
     - Garantir também que os filtros rápidos em `tiktok_pedidos` (`__search__`, `__dropdown__`, `__date__`) disparem corretamente a busca e possam ser limpos facilmente.
