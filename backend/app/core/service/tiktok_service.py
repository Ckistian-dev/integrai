import requests
import logging
import json
from datetime import datetime, timedelta, timezone
from sqlalchemy.orm import Session
from sqlalchemy import or_
from fastapi import HTTPException
from app.core.db import models
from app.core.db.models import (
    CadastroTipoPessoaEnum, CadastroTipoCadastroEnum,
    PedidoModalidadeFreteEnum
)

import hmac
import hashlib
import time
from urllib.parse import urlencode

from app.core.logger import log_info, log_error, log_warning
from app.core.error_codes import TikTokErrorCode, LogStatus

logger = logging.getLogger(__name__)

class TiktokService:
    def __init__(self, db: Session, id_empresa: int):
        self.db = db
        self.id_empresa = id_empresa

        # Carrega configurações
        self.config = self.db.query(models.TiktokConfiguracao).filter(
            models.TiktokConfiguracao.id_empresa == self.id_empresa
        ).first()

        if not self.config:
            raise HTTPException(status_code=400, detail="Configuração Tiktok Shop não encontrada.")

        # URL base oficial da API do Tiktok Shop (V2 - Global/Rest of World)
        self.api_base = self._get_api_base()
        self.auth_url_base = "https://services.tiktokshop.com/open/authorize"

    def _get_api_base(self) -> str:
        """Retorna a URL base da API conforme o ambiente configurado (sandbox ou producao)."""
        if getattr(self.config, "ambiente", "producao") == "sandbox":
            return "https://open-api-sandbox.tiktokglobalshop.com"
        return "https://open-api.tiktokglobalshop.com"

    def _generate_signature(self, path: str, params: dict, body_str: str = "") -> str:
        """Gera a assinatura HMAC-SHA256 exigida pelo Tiktok Shop Open API v202309+."""
        filtered = {
            k: v
            for k, v in (params or {}).items()
            if k not in ("sign", "access_token")
        }
        query_string = "".join(f"{k}{filtered[k]}" for k in sorted(filtered.keys()))
        base_payload = f"{path}{query_string}{body_str}"
        sign_payload = f"{self.config.app_secret}{base_payload}{self.config.app_secret}"

        return hmac.new(
            self.config.app_secret.encode("utf-8"),
            sign_payload.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

    def get_auth_url(self) -> dict:
        """Gera a URL para redirecionar o usuário e obter o 'code'."""
        service_id = self.config.service_id or self.config.app_key
        if not service_id:
            raise HTTPException(
                status_code=400,
                detail="Service ID ou App Key do TikTok Shop não configurado.",
            )

        params = {
            "service_id": service_id,
            "state": str(self.id_empresa),
        }
        url = f"{self.auth_url_base}?{urlencode(params)}"
        return {"url": url}

    @staticmethod
    def _parse_expire_timestamp(value) -> datetime | None:
        if value is None:
            return None
        try:
            return datetime.fromtimestamp(int(value), tz=timezone.utc)
        except (TypeError, ValueError, OSError):
            return None

    def _save_token_data(self, auth_data: dict) -> None:
        """Persiste tokens e datas de expiração no banco de dados."""
        self.config.access_token = auth_data.get("access_token")
        if auth_data.get("refresh_token"):
            self.config.refresh_token = auth_data.get("refresh_token")
        if auth_data.get("seller_name"):
            self.config.seller_name = auth_data.get("seller_name")

        access_exp = self._parse_expire_timestamp(auth_data.get("access_token_expire_in"))
        if access_exp is not None:
            self.config.access_token_expires_at = access_exp

        refresh_exp = self._parse_expire_timestamp(auth_data.get("refresh_token_expire_in"))
        if refresh_exp is not None:
            self.config.refresh_token_expires_at = refresh_exp

        self.db.commit()

    def authenticate(self, code: str) -> dict:
        """Troca o 'code' pelo 'access_token' e busca as lojas autorizadas."""
        url = "https://auth.tiktok-shops.com/api/v2/token/get"
        params = {
            "app_key": self.config.app_key,
            "app_secret": self.config.app_secret,
            "auth_code": code,
            "grant_type": "authorized_code",
        }

        try:
            resp = requests.get(url, params=params, timeout=30)
            data = resp.json()

            if data.get("code") == 0:
                auth_data = data.get("data", {})
                self._save_token_data(auth_data)
                log_info(
                    "Integracoes",
                    "Tiktok",
                    "authenticate",
                    LogStatus.SUCCESS,
                    "Autenticação TikTok Shop realizada com sucesso",
                    context={"id_empresa": self.id_empresa},
                )

                try:
                    self.get_authorized_shops()
                except Exception as shop_err:
                    log_warning(
                        "Integracoes",
                        "Tiktok",
                        "authenticate",
                        TikTokErrorCode.API_ERROR,
                        f"Tokens salvos, mas falhou ao buscar lojas autorizadas: {shop_err}",
                        context={"id_empresa": self.id_empresa},
                    )

                return {"message": "Autenticado com sucesso!", "data": auth_data}

            err_msg = data.get("message", "Erro desconhecido na autenticação")
            log_error(
                "Integracoes",
                "Tiktok",
                "authenticate",
                TikTokErrorCode.AUTH_FAILED,
                f"Falha na autenticação TikTok Shop: {err_msg}",
                context={"id_empresa": self.id_empresa, "tiktok_code": data.get("code")},
            )
            raise HTTPException(status_code=400, detail=err_msg)

        except HTTPException:
            raise
        except Exception as e:
            log_error(
                "Integracoes",
                "Tiktok",
                "authenticate",
                TikTokErrorCode.AUTH_FAILED,
                "Erro ao autenticar no TikTok Shop",
                exc=e,
                context={"id_empresa": self.id_empresa},
            )
            raise HTTPException(status_code=500, detail=f"Erro ao autenticar no TikTok Shop: {str(e)}")

    def refresh_access_token(self) -> dict:
        """Renova o access_token usando o refresh_token e persiste a rotação imediatamente."""
        if not self.config.refresh_token:
            log_error(
                "Integracoes",
                "Tiktok",
                "refresh_access_token",
                TikTokErrorCode.AUTH_FAILED,
                "Refresh token do TikTok Shop ausente",
                context={"id_empresa": self.id_empresa},
            )
            raise HTTPException(
                status_code=401,
                detail="Refresh token do TikTok Shop não configurado. Reautorize a integração.",
            )

        url = "https://auth.tiktok-shops.com/api/v2/token/refresh"
        params = {
            "app_key": self.config.app_key,
            "app_secret": self.config.app_secret,
            "grant_type": "refresh_token",
            "refresh_token": self.config.refresh_token,
        }

        try:
            resp = requests.get(url, params=params, timeout=30)
            data = resp.json()
            if data.get("code") == 0:
                auth_data = data.get("data", {})
                self._save_token_data(auth_data)
                log_info(
                    "Integracoes",
                    "Tiktok",
                    "refresh_access_token",
                    LogStatus.SUCCESS,
                    "Token TikTok Shop renovado com sucesso",
                    context={"id_empresa": self.id_empresa},
                )
                return auth_data

            err_msg = data.get("message", "Erro ao renovar token do TikTok Shop")
            log_error(
                "Integracoes",
                "Tiktok",
                "refresh_access_token",
                TikTokErrorCode.AUTH_FAILED,
                f"Falha ao renovar token TikTok Shop: {err_msg}",
                context={"id_empresa": self.id_empresa, "tiktok_code": data.get("code")},
            )
            raise HTTPException(status_code=401, detail=err_msg)

        except HTTPException:
            raise
        except Exception as e:
            log_error(
                "Integracoes",
                "Tiktok",
                "refresh_access_token",
                TikTokErrorCode.AUTH_FAILED,
                "Erro ao renovar token do TikTok Shop",
                exc=e,
                context={"id_empresa": self.id_empresa},
            )
            raise HTTPException(status_code=401, detail=f"Erro ao renovar token do TikTok Shop: {str(e)}")

    def _get_headers(self) -> dict:
        """Retorna os headers de autenticação para a API do Tiktok Shop."""
        if not self.config.access_token:
            raise HTTPException(status_code=403, detail="Tiktok não autorizado")

        return {
            "Content-Type": "application/json",
            "x-tts-access-token": self.config.access_token,
        }

    def _make_request(
        self,
        method: str,
        path: str,
        params: dict | None = None,
        body: dict | None = None,
        include_shop_cipher: bool = True,
        _retried: bool = False,
    ) -> dict:
        """Executa requisição assinada para a API v202309+ com refresh automático de token."""
        if not self.config.access_token:
            raise HTTPException(status_code=403, detail="Tiktok não autorizado")

        exp = getattr(self.config, "access_token_expires_at", None)
        if exp is not None and not _retried and self.config.refresh_token:
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            if exp <= datetime.now(timezone.utc) + timedelta(minutes=5):
                self.refresh_access_token()

        query_params = dict(params or {})
        query_params["app_key"] = self.config.app_key
        query_params["timestamp"] = str(int(time.time()))
        if include_shop_cipher and self.config.shop_cipher:
            query_params["shop_cipher"] = self.config.shop_cipher

        body_str = json.dumps(body, separators=(",", ":"), ensure_ascii=False) if body is not None else ""
        query_params["sign"] = self._generate_signature(path, query_params, body_str)

        url = f"{self.api_base}{path}"
        resp = requests.request(
            method=method.upper(),
            url=url,
            params=query_params,
            headers=self._get_headers(),
            data=body_str.encode("utf-8") if body_str else None,
            timeout=30,
        )

        try:
            data = resp.json()
        except ValueError:
            log_error(
                "Integracoes",
                "Tiktok",
                "_make_request",
                TikTokErrorCode.API_ERROR,
                f"Resposta inválida (não-JSON) da API TikTok Shop (HTTP {resp.status_code})",
                context={"id_empresa": self.id_empresa, "path": path},
            )
            raise HTTPException(status_code=400, detail="Resposta inválida da API do TikTok Shop")

        if (resp.status_code == 401 or data.get("code") in (105002, 105004)) and not _retried and self.config.refresh_token:
            self.refresh_access_token()
            return self._make_request(
                method=method,
                path=path,
                params=params,
                body=body,
                include_shop_cipher=include_shop_cipher,
                _retried=True,
            )

        if data.get("code") != 0:
            err_msg = data.get("message", "Erro na API do TikTok Shop")
            log_error(
                "Integracoes",
                "Tiktok",
                "_make_request",
                TikTokErrorCode.API_ERROR,
                f"Erro na API TikTok Shop: {err_msg}",
                context={"id_empresa": self.id_empresa, "path": path, "tiktok_code": data.get("code")},
            )
            raise HTTPException(status_code=400, detail=err_msg)

        return data.get("data", {})

    def get_authorized_shops(self) -> list[dict]:
        """Consulta as lojas autorizadas e atualiza shop_id/shop_cipher quando aplicável."""
        data = self._make_request("GET", "/authorization/202309/shops", include_shop_cipher=False)
        shops = data.get("shops", [])

        if shops:
            selected = None
            if self.config.shop_id:
                for shop in shops:
                    if str(shop.get("id")) == str(self.config.shop_id):
                        selected = shop
                        break
            if selected is None and not self.config.shop_cipher:
                selected = shops[0]

            if selected is not None and (
                not self.config.shop_cipher or str(selected.get("id")) == str(self.config.shop_id)
            ):
                if selected.get("id"):
                    self.config.shop_id = str(selected.get("id"))
                if selected.get("cipher"):
                    self.config.shop_cipher = selected.get("cipher")
                seller_name = selected.get("name") or selected.get("seller_name")
                if seller_name:
                    self.config.seller_name = seller_name
                self.db.commit()

        return shops

    @staticmethod
    def _normalize_create_time(raw_ct):
        if isinstance(raw_ct, (int, float)) and not isinstance(raw_ct, bool):
            return datetime.fromtimestamp(raw_ct, tz=timezone.utc).isoformat()
        return raw_ct

    @staticmethod
    def _extract_region_field(address: dict, field_name: str) -> str | None:
        if not isinstance(address, dict):
            return None
        direct = address.get(field_name)
        if direct:
            return direct
        region_info = address.get("region_info")
        if isinstance(region_info, dict):
            return region_info.get(field_name)
        if isinstance(region_info, list):
            target_levels = {"city": ("CITY", "L2"), "state": ("STATE", "PROVINCE", "L1")}.get(field_name, ())
            for entry in region_info:
                if not isinstance(entry, dict):
                    continue
                level = str(entry.get("address_level_name") or entry.get("level") or "").upper()
                if level in target_levels and entry.get("address_name"):
                    return entry.get("address_name")
        return None

    def list_orders(self, limit: int = 10, offset: int = 0, filters=None) -> dict:
        """
        Lista pedidos do Tiktok Shop via Open API v202309+.
        """
        logger.info(f"Listando pedidos Tiktok Shop para empresa {self.id_empresa} (limit={limit}, offset={offset})")

        data = self._make_request(
            "POST",
            "/order/202309/orders/search",
            params={"page_size": 50},
            body={},
        )

        raw_orders = data.get("orders", []) if isinstance(data, dict) else []
        orders = []
        for raw_order in raw_orders:
            order_id = str(raw_order.get("id") or raw_order.get("order_id") or "")
            order_status = raw_order.get("status") or raw_order.get("order_status") or ""
            payment = raw_order.get("payment") or raw_order.get("payment_info") or {}
            total_amount = float(payment.get("total_amount") or 0)
            create_time = self._normalize_create_time(raw_order.get("create_time"))

            normalized = dict(raw_order)
            normalized.update({
                "id": order_id,
                "order_id": order_id,
                "order_status": order_status,
                "create_time": create_time,
                "payment_amount": total_amount,
                "total_amount": total_amount,
                "buyer_email": raw_order.get("buyer_email"),
                "payment_method": raw_order.get("payment_method_name") or raw_order.get("payment_method"),
            })
            orders.append(normalized)

        # --- PRE-PROCESSAMENTO: Verificar status de importação em LOTE (Batch Query) ---
        tiktok_ids = [o["order_id"] for o in orders if o.get("order_id")]
        imported_set = set()
        if tiktok_ids:
            obs_conditions = [models.Pedido.observacao.contains(f"ID Tiktok: {tid}") for tid in tiktok_ids]
            existing_pedidos = self.db.query(
                models.Pedido.tiktok_order_id,
                models.Pedido.observacao,
            ).filter(
                models.Pedido.id_empresa == self.id_empresa,
                models.Pedido.situacao != 'cancelado',
                or_(
                    models.Pedido.tiktok_order_id.in_(tiktok_ids),
                    *obs_conditions,
                ),
            ).all()
            for p in existing_pedidos:
                p_tiktok_id = getattr(p, "tiktok_order_id", None)
                if p_tiktok_id:
                    imported_set.add(str(p_tiktok_id))
                p_obs = getattr(p, "observacao", None)
                if p_obs:
                    for tid in tiktok_ids:
                        if f"ID Tiktok: {tid}" in p_obs:
                            imported_set.add(tid)

        for order in orders:
            tid = str(order.get("order_id") or "")
            order["ja_importado"] = tid in imported_set

        # --- FILTRAGEM LOCAL (Semelhante ao Magento) ---
        active_filters = []
        if filters is not None:
            if isinstance(filters, str):
                try:
                    active_filters = json.loads(filters)
                except:
                    active_filters = []
            else:
                active_filters = filters
        elif self.config.filtros_padrao:
            active_filters = self.config.filtros_padrao

        if active_filters:
            filtered_orders = []
            for order in orders:
                # 1. Se active_filters for lista de strings (CreatableSelect Multi: ["AppMax", "MercadoPago"]):
                if isinstance(active_filters, list) and all(isinstance(item, str) for item in active_filters):
                    terms = [str(t).lower().strip() for t in active_filters if str(t).strip()]
                    if not terms:
                        filtered_orders.append(order)
                        continue
                    order_text = json.dumps(order, default=str, ensure_ascii=False).lower()
                    # Lógica OU: se QUALQUER termo estiver no texto do pedido, inclui
                    if any(term in order_text for term in terms):
                        filtered_orders.append(order)
                    continue

                # 2. Se for estrutura de filtros em formato dict:
                match = True
                for filtro in active_filters:
                    if isinstance(filtro, str):
                        term = filtro.lower().strip()
                        order_text = json.dumps(order, default=str, ensure_ascii=False).lower()
                        if term and term not in order_text:
                            match = False
                        continue

                    field = filtro.get('field')
                    operator = filtro.get('operator', 'equals')
                    value = filtro.get('value', '')
                    
                    item_val = str(order.get(field) or "").lower()

                    if isinstance(value, list):
                        val_list = [str(v).lower() for v in value if str(v).strip()]
                        if not val_list:
                            continue
                        if operator == "contains":
                            if not any(v in item_val for v in val_list):
                                match = False
                        elif operator == "neq":
                            if item_val in val_list:
                                match = False
                        else:  # equals ou padrao
                            if item_val not in val_list:
                                match = False
                    else:
                        filter_val = str(value).lower()
                        if not filter_val:
                            continue
                        if operator == "contains":
                            if filter_val not in item_val: match = False
                        elif operator == "equals":
                            if item_val != filter_val: match = False
                        elif operator == "starts_with":
                            if not item_val.startswith(filter_val): match = False
                        elif operator == "ends_with":
                            if not item_val.endswith(filter_val): match = False
                        elif operator == "neq":
                            if item_val == filter_val: match = False
                    
                    if not match:
                        break
                
                if match:
                    filtered_orders.append(order)
            orders = filtered_orders

        total_count = len(orders)
        orders = orders[offset : offset + limit]

        formatted_items = []
        for order in orders:
            item_data = order.copy()
            formatted_items.append(item_data)

        dynamic_filters = [
            {
                "label": "Status",
                "value": "order_status",
                "type": "multiselect",
                "options": [
                    {"label": "Unpaid", "value": "UNPAID"},
                    {"label": "Awaiting Shipment", "value": "AWAITING_SHIPMENT"},
                    {"label": "Awaiting Collection", "value": "AWAITING_COLLECTION"},
                    {"label": "In Transit", "value": "IN_TRANSIT"},
                    {"label": "Delivered", "value": "DELIVERED"},
                    {"label": "Completed", "value": "COMPLETED"},
                    {"label": "Cancelled", "value": "CANCELLED"},
                ],
            },
            {
                "label": "Importado",
                "value": "ja_importado",
                "type": "multiselect",
                "options": [{"label": "Importado", "value": "true"}, {"label": "Não Importado", "value": "false"}],
            },
        ]

        return {
            "items": formatted_items,
            "total_count": total_count,
            "extra": {"available_filters": dynamic_filters}
        }

    def import_order(self, order_id: str):
        """Importa um pedido específico pelo order_id do Tiktok Shop (Open API v202309+)."""
        logger.info(f"Iniciando importação do pedido Tiktok {order_id} para empresa {self.id_empresa}")

        search_str = f"ID Tiktok: {order_id}"
        exists = self.db.query(models.Pedido).filter(
            models.Pedido.id_empresa == self.id_empresa,
            models.Pedido.situacao != 'cancelado',
            or_(
                models.Pedido.tiktok_order_id == str(order_id),
                models.Pedido.observacao.contains(search_str),
            ),
        ).first()
        if exists:
            logger.info(f"Pedido Tiktok {order_id} já foi importado anteriormente")
            raise HTTPException(status_code=409, detail=f"Pedido {order_id} já importado.")

        try:
            data = self._make_request("GET", "/order/202309/orders", params={"ids": str(order_id)})
            orders = data.get("orders", []) if isinstance(data, dict) else []
            if not orders:
                log_error(
                    "Integracoes",
                    "Tiktok",
                    "import_order",
                    TikTokErrorCode.ORDER_SYNC_FAILED,
                    f"Pedido {order_id} não encontrado no TikTok Shop.",
                    context={"id_empresa": self.id_empresa, "order_id": str(order_id)},
                )
                raise HTTPException(status_code=404, detail=f"Pedido {order_id} não encontrado no TikTok Shop.")

            order_data = orders[0]
            cliente_erp = self._find_or_create_customer(order_data)

            itens_erp = []
            produtos_criados = []
            total_calculado = 0.0

            line_items = order_data.get("line_items") or order_data.get("item_list") or []
            for item in line_items:
                sku = item.get("seller_sku") or item.get("sku_id") or "SKU-INDEFINIDO"
                product_name = item.get("product_name") or "Produto Importado Tiktok"
                sale_price = float(item.get("sale_price") or 0)
                quantity = int(float(item.get("quantity") or 1))

                produto = self.db.query(models.Produto).filter(
                    models.Produto.sku == sku,
                    models.Produto.id_empresa == self.id_empresa,
                ).first()

                if not produto:
                    produto = models.Produto(
                        id_empresa=self.id_empresa,
                        sku=sku,
                        descricao=str(product_name)[:255],
                        unidade=models.ProdutoUnidadeEnum.un,
                        tipo_produto=models.ProdutoTipoEnum.mercadoria_revenda,
                        origem=models.ProdutoOrigemEnum.nacional,
                        preco=sale_price,
                        custo=0,
                        situacao=True,
                    )
                    self.db.add(produto)
                    self.db.commit()
                    self.db.refresh(produto)
                    produtos_criados.append(sku)

                subtotal = round(quantity * sale_price, 2)
                itens_erp.append({
                    "id_produto": produto.id_sequencial if produto.id_sequencial is not None else produto.id,
                    "sku": produto.sku,
                    "descricao": produto.descricao,
                    "quantidade": quantity,
                    "valor_unitario": sale_price,
                    "subtotal": subtotal,
                })
                total_calculado += subtotal

            payment = order_data.get("payment") or order_data.get("payment_info") or {}
            shipping_amount = float(payment.get("shipping_fee") or 0)
            total_order = float(payment.get("total_amount") or total_calculado)
            address = order_data.get("recipient_address") or {}
            tiktok_status = order_data.get("status") or order_data.get("order_status")
            cep_raw = address.get("postal_code") or address.get("zipcode") or ""

            novo_pedido = models.Pedido(
                id_empresa=self.id_empresa,
                id_cliente=cliente_erp.id_sequencial if cliente_erp else None,
                id_vendedor=self.config.vendedor_padrao_id,
                situacao=self.config.situacao_pedido_inicial,
                data_orcamento=datetime.now(),
                data_validade=datetime.now(),
                origem_venda="Tiktok Shop",
                total=total_order,
                valor_frete=shipping_amount,
                modalidade_frete=PedidoModalidadeFreteEnum.cif,
                endereco_cep=str(cep_raw)[:9],
                endereco_logradouro=address.get("address_line1") or address.get("full_address"),
                endereco_numero=address.get("address_line2") or "S/N",
                endereco_cidade=self._extract_region_field(address, "city"),
                endereco_estado=self._extract_region_field(address, "state"),
                itens=itens_erp,
                tiktok_order_id=str(order_id),
                tiktok_order_status=tiktok_status,
                tiktok_historico=[
                    {
                        "evento": "IMPORTACAO",
                        "status": tiktok_status,
                        "data": datetime.now(timezone.utc).isoformat(),
                    }
                ],
                observacao=f"Pedido importado do Tiktok Shop. ID Tiktok: {order_id}",
            )

            self.db.add(novo_pedido)
            self.db.commit()
            self.db.refresh(novo_pedido)

            log_info(
                "Integracoes",
                "Tiktok",
                "import_order",
                LogStatus.SUCCESS,
                f"Pedido Tiktok {order_id} importado com sucesso",
                context={"id_empresa": self.id_empresa, "order_id": str(order_id), "pedido_id": novo_pedido.id},
            )
            return novo_pedido, produtos_criados

        except HTTPException:
            raise
        except Exception as e:
            log_error(
                "Integracoes",
                "Tiktok",
                "import_order",
                TikTokErrorCode.ORDER_SYNC_FAILED,
                f"Erro ao importar pedido Tiktok {order_id}",
                exc=e,
                context={"id_empresa": self.id_empresa, "order_id": str(order_id)},
            )
            raise

    def _find_or_create_customer(self, order_data: dict) -> models.Cadastro:
        address = order_data.get("recipient_address") or {}
        email_raw = order_data.get("buyer_email")
        email = email_raw.strip() if isinstance(email_raw, str) and email_raw.strip() else None
        phone = address.get("phone_number") or address.get("phone")

        cliente = None
        if email:
            cliente = self.db.query(models.Cadastro).filter(
                models.Cadastro.email == email,
                models.Cadastro.id_empresa == self.id_empresa,
            ).first()

        if cliente:
            return cliente

        nome_raw = address.get("name") or "CLIENTE TIKTOK"
        nome_razao = str(nome_raw).strip().upper() or "CLIENTE TIKTOK"
        cpf_cnpj = str(order_data.get("cpf") or address.get("cpf") or "00000000000")
        cep_raw = address.get("postal_code") or address.get("zipcode") or ""

        novo_cliente = models.Cadastro(
            id_empresa=self.id_empresa,
            cpf_cnpj=cpf_cnpj,
            nome_razao=nome_razao,
            tipo_cadastro=CadastroTipoCadastroEnum.cliente,
            tipo_pessoa=CadastroTipoPessoaEnum.fisica,
            email=email,
            telefone="".join(filter(str.isdigit, str(phone or "")))[:20],
            cep="".join(filter(str.isdigit, str(cep_raw)))[:9],
            estado=self._extract_region_field(address, "state"),
            cidade=self._extract_region_field(address, "city"),
            logradouro=address.get("address_line1") or address.get("full_address"),
            numero=address.get("address_line2") or "S/N",
            situacao=True,
        )
        self.db.add(novo_cliente)
        self.db.commit()
        self.db.refresh(novo_cliente)
        return novo_cliente

    @staticmethod
    def verify_webhook_signature(app_key: str, app_secret: str, raw_body: bytes, auth_header: str) -> bool:
        """Valida assinatura HMAC-SHA256(app_secret, app_key + raw_body) do webhook TikTok Shop."""
        if not auth_header or not app_key or not app_secret:
            return False
        try:
            body_text = raw_body.decode("utf-8") if isinstance(raw_body, (bytes, bytearray)) else str(raw_body)
        except UnicodeDecodeError:
            return False

        base_string = f"{app_key}{body_text}"
        expected = hmac.new(
            app_secret.encode("utf-8"),
            base_string.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        return hmac.compare_digest(auth_header.strip().lower(), expected.lower())

    @classmethod
    def process_webhook(cls, db: Session, raw_body: bytes, auth_header: str) -> dict:
        """Processa webhook do TikTok Shop com validação HMAC e deduplicação por tts_notification_id."""
        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except Exception:
            raise HTTPException(status_code=400, detail="Payload JSON inválido")

        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="Payload JSON inválido")

        shop_id = str(payload.get("shop_id") or "")
        if not shop_id:
            raise HTTPException(status_code=404, detail="shop_id ausente no payload do webhook")

        config = db.query(models.TiktokConfiguracao).filter(
            models.TiktokConfiguracao.shop_id == shop_id
        ).first()
        if not config:
            raise HTTPException(status_code=404, detail="Configuração TikTok Shop não encontrada para o shop_id")

        if not cls.verify_webhook_signature(config.app_key, config.app_secret, raw_body, auth_header):
            log_warning(
                "Integracoes",
                "Tiktok",
                "process_webhook",
                TikTokErrorCode.AUTH_FAILED,
                "Assinatura do webhook TikTok Shop inválida",
                context={"shop_id": shop_id, "id_empresa": config.id_empresa},
            )
            raise HTTPException(status_code=401, detail="Assinatura do webhook inválida")

        notification_id = payload.get("tts_notification_id")
        event_type = payload.get("type")
        data = payload.get("data") or {}
        order_id = str(data.get("order_id") or "")

        if order_id:
            pedido = db.query(models.Pedido).filter(
                models.Pedido.tiktok_order_id == order_id,
                models.Pedido.id_empresa == config.id_empresa,
            ).first()
            if pedido:
                historico = list(pedido.tiktok_historico or [])
                if notification_id is not None and any(
                    isinstance(h, dict) and h.get("tts_notification_id") == notification_id
                    for h in historico
                ):
                    log_info(
                        "Integracoes",
                        "Tiktok",
                        "process_webhook",
                        LogStatus.IGNORED_DUPLICATE,
                        f"Webhook duplicado ignorado: {notification_id}",
                        context={"shop_id": shop_id, "order_id": order_id, "tts_notification_id": notification_id},
                    )
                    return {"status": "duplicate", "tts_notification_id": notification_id}

                pedido.tiktok_order_status = data.get("order_status") or pedido.tiktok_order_status
                historico.append({
                    "tts_notification_id": notification_id,
                    "type": event_type,
                    "order_status": data.get("order_status"),
                    "timestamp": payload.get("timestamp"),
                })
                pedido.tiktok_historico = historico
                db.commit()

        log_info(
            "Integracoes",
            "Tiktok",
            "process_webhook",
            LogStatus.SUCCESS,
            "Webhook TikTok Shop processado com sucesso",
            context={
                "shop_id": shop_id,
                "order_id": order_id,
                "event_type": event_type,
                "tts_notification_id": notification_id,
            },
        )
        return {"status": "ok", "tts_notification_id": notification_id}
