# Guia de Configuração — Integração TikTok Shop (ERP Talatto)

Este guia descreve o passo a passo completo para configurar um aplicativo no **TikTok Shop Partner Center (Brasil — Sandbox e Produção)** e conectá-lo ao **ERP Talatto**.

---

## Passo 1: Criar conta e App no TikTok Shop Partner Center

1. Acesse o portal oficial: [https://partner.tiktokshop.com](https://partner.tiktokshop.com).
2. Faça login ou crie uma conta de parceiro/desenvolvedor selecionando a região **Brasil** (ou **Global / Brazil** conforme disponibilidade do seu CNPJ/cadastro).
3. No painel principal, acesse **App & Service** -> **Create App** (ou **Develop** -> **Apps**).
4. Escolha o tipo de aplicativo adequado ao seu modelo de operação:
   - **Custom / In-house App** (recomendado quando o app é exclusivo para a(s) própria(s) loja(s) da empresa no ERP Talatto), ou
   - **Public App** (caso atenda múltiplas lojas de terceiros).
5. Preencha o nome do aplicativo (ex.: `ERP Talatto Integração`), categoria (**Order Management / ERP**) e salve o rascunho do App.

---

## Passo 2: Obter as Credenciais do App

Após criar o App no Partner Center, abra a página de gerenciamento do aplicativo (**App Overview / Basic Information**) e anote:

- **`App Key`**: identificador público da aplicação.
- **`App Secret`**: chave secreta usada para assinar todas as requisições HMAC-SHA256 e validar webhooks. Nunca compartilhe este valor.
- **`Service ID`**: identificador numérico do serviço gerado para o fluxo OAuth (`services.tiktokshop.com/open/authorize?service_id=...`).

> **Dica:** O Partner Center exibe credenciais separadas ou ambientes distintos para **Sandbox** e **Produção**. Certifique-se de copiar o conjunto correspondente ao ambiente que irá testar.

---

## Passo 3: Configurar URLs de Callback e Webhook

Na aba de configurações do App (**App Settings** / **Development** / **Webhook**), configure as seguintes URLs:

### 1. Redirect URL (OAuth Callback)
Informe a URL do frontend do ERP Talatto que receberá o retorno da autorização OAuth:

- **Produção:**
  ```text
  https://<SEU_DOMINIO_FRONTEND>/tiktok/callback
  ```
- **Desenvolvimento local:**
  ```text
  http://localhost:5173/tiktok/callback
  ```

### 2. Webhook URL
Informe a URL pública do backend do ERP Talatto para recebimento de notificações em tempo real:

```text
https://<SEU_DOMINIO_BACKEND>/api/v1/tiktok/webhook
```

**Requisitos do Webhook:**
- Deve estar acessível publicamente via **HTTPS** válido.
- O endpoint responde com status HTTP **`200 OK`** para confirmação de entrega e valida a assinatura enviada pelo TikTok Shop utilizando o `App Secret`.

### 3. Eventos de Webhook recomendados
Ative a inscrição nos seguintes tópicos/eventos para manter os pedidos sincronizados automaticamente:

- **Order Status Change** (tipo **`1`**) — atualização de status de pedidos (pago, aguardando envio, enviado, entregue, etc.).
- **Reverse Order / Cancellation** (tipos **`11`** e **`12`**) — solicitações de cancelamento, devolução ou reembolso.
- **Package Update** — atualizações de pacote, despacho e rastreamento.
- **Invoice Status Change** (tipo **`36`** — `INVOICE_STATUS_CHANGE`) — notificações de alteração de status da NF-e / fatura enviada para o TikTok Shop.

---

## Passo 4: Solicitar Permissões (API Scopes)

Na seção **API Permissions / Scopes** do Partner Center, solicite e aprove as permissões necessárias para o ERP Talatto operar:

1. **`Shop Authorized Information`** (`seller.authorization.info`)
   - Necessário para consultar `GET /authorization/202309/shops` e obter automaticamente o `shop_id` e o `shop_cipher` da loja autorizada.
2. **`Order Information`** (`seller.order.info`) ou **`FS Order & Fulfillment Management`**
   - Necessário para listar pedidos e buscar detalhes completos dos pedidos via API v202309 (`/order/202309/orders/search` e `/order/202309/orders`).
3. **`Fulfillment Basic`** (`seller.fulfillment.basic`)
   - Obrigatório para envio do XML da NF-e para o TikTok Shop via `POST /fulfillment/202502/invoice/upload`.

> **Importante:** Em Produção, os escopos precisam ser aprovados pela revisão do TikTok Shop antes que os vendedores consigam autorizar o app com essas permissões. Em Sandbox, você pode habilitá-los imediatamente para testes.

---

## Passo 5: Configurar no ERP Talatto

1. Acesse o ERP Talatto e navegue até:
   **`Integrações` -> `Tiktok Shop` -> `Configurações`**
2. Preencha os campos com os dados obtidos no Passo 2:
   - **`App Key`**
   - **`App Secret`**
   - **`Service ID`**
   - **`Ambiente`**: selecione **`Sandbox (Testes)`** para homologação ou **`Produção`** para operação real.
3. Clique em **Salvar**.
4. Na tela de pedidos/integração do TikTok Shop, clique em **Sincronizar** -> **Fazer Login**.
5. Você será redirecionado para a página oficial de autorização (`services.tiktokshop.com/open/authorize`).
6. Faça login com a conta da loja (ou loja de teste do Sandbox), revise as permissões e confirme.
7. O TikTok Shop redirecionará automaticamente para `/tiktok/callback` no ERP Talatto, concluindo a troca do `code` pelo `access_token` e obtendo o `shop_cipher` da loja.

---

## Passo 6: Testar em Sandbox e Publicar para Produção

### Testes em Sandbox
1. No **TikTok Shop Partner Center**, acesse **Sandbox** e crie/vincule uma **Test Shop** (loja de testes Brasil).
2. Realize o fluxo OAuth do Passo 5 usando as credenciais da **Test Shop** e com o ERP configurado em **`Sandbox (Testes)`**.
3. Valide a conexão utilizando a ação de **Testar Conexão** (`/tiktok/teste-conexao`) nas configurações do ERP.
4. Crie pedidos de teste no painel Sandbox do Partner Center e execute a importação/listagem de pedidos no ERP Talatto (`Tiktok Shop -> Pedidos`) para confirmar que os dados, itens e status são importados corretamente.
5. Dispare ou simule eventos de alteração de pedido no Sandbox e verifique nos logs do backend se o webhook `/api/v1/tiktok/webhook` recebeu o payload com assinatura válida e retornou `200 OK`.

### Checklist para Publicação em Produção
Antes de alterar o ambiente no ERP Talatto para **`Produção`**, verifique todos os itens abaixo:

- [ ] App preenchido com descrição, ícone, política de privacidade e suporte exigidos pelo Partner Center.
- [ ] Escopos `seller.authorization.info`, `seller.order.info` (ou `FS Order & Fulfillment Management`) e `seller.fulfillment.basic` (`Fulfillment Basic`) **aprovados** para Produção.
- [ ] Redirect URL de Produção (`https://<SEU_DOMINIO_FRONTEND>/tiktok/callback`) cadastrada e idêntica à configurada no frontend.
- [ ] Webhook URL de Produção (`https://<SEU_DOMINIO_BACKEND>/api/v1/tiktok/webhook`) publicada com HTTPS válido e respondendo `200 OK`.
- [ ] Submissão do App aprovada no TikTok Shop Partner Center (status **Live / Online**).
- [ ] Credenciais de Produção (`App Key`, `App Secret`, `Service ID`) e **`Ambiente = Produção`** salvos no ERP Talatto, seguidos de nova autorização OAuth da loja real.
