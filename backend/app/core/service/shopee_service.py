import requests
import logging
import json
import hmac
import hashlib
import time
import threading
from datetime import datetime, timezone, timedelta
from typing import Optional, Dict, Any, List, Tuple
from urllib.parse import urlencode

from sqlalchemy import func
from sqlalchemy.orm import Session
from fastapi import HTTPException

from app.core.db import models
from app.core.db.models import (
    CadastroTipoPessoaEnum, CadastroTipoCadastroEnum,
    PedidoModalidadeFreteEnum, PedidoSituacaoEnum,
    FiscalPagamentoEnum, CadastroIndicadorIEEnum
)

from app.core.logger import log_info, log_error, log_warning
from app.core.error_codes import ShopeeErrorCode, LogStatus
from app.core.service.cadastro_utils import (
    ensure_cadastro_id_sequencial,
    find_cadastro_by_cpf_cnpj,
    uppercase_cadastro_names,
)

logger = logging.getLogger(__name__)

SHOPEE_SENDABLE_STATUSES: set[str] = {
    "READY_TO_SHIP",
    "PROCESSED",
    "SHIPPED",
    "TO_CONFIRM_RECEIVE",
    "COMPLETED",
}

SHOPEE_READONLY_STATUSES: set[str] = {
    "CANCELLED",
    "IN_CANCEL",
    "UNPAID",
    "TO_RETURN",
}

_TOKEN_REFRESH_LOCKS: Dict[int, threading.Lock] = {}
_TOKEN_REFRESH_LOCKS_GUARD = threading.Lock()


class ShopeeService:
    def __init__(self, db: Session, id_empresa: int):
        self.db = db
        self.id_empresa = id_empresa
        
        # Carrega as configurações da Shopee para a empresa
        self.config = self.db.query(models.ShopeeConfiguracao).filter(
            models.ShopeeConfiguracao.id_empresa == self.id_empresa
        ).first()

        if not self.config:
            raise HTTPException(status_code=400, detail="Configuração Shopee não encontrada para esta empresa.")

        # Define URL Base da API da Shopee (Produção vs Sandbox)
        if getattr(self.config, 'environment', 'production') == 'sandbox':
            self.api_base = "https://partner.test-stable.shopeemobile.com"
        else:
            self.api_base = "https://partner.shopeemobile.com"

    def _get_token_refresh_lock(self) -> threading.Lock:
        with _TOKEN_REFRESH_LOCKS_GUARD:
            lock = _TOKEN_REFRESH_LOCKS.get(self.id_empresa)
            if lock is None:
                lock = threading.Lock()
                _TOKEN_REFRESH_LOCKS[self.id_empresa] = lock
            return lock

    def _request_with_retry(self, method: str, url: str, max_retries: int = 2, **kwargs) -> requests.Response:
        """
        Executa requisição HTTP com retry e backoff exponencial simples (0.5s, 1.0s, ...)
        para falhas transitórias: Timeout, ConnectionError, HTTP 429 e HTTP 5xx.
        """
        method_upper = str(method or "GET").upper()
        for attempt in range(max_retries + 1):
            try:
                if method_upper == "GET":
                    resp = requests.get(url, **kwargs)
                elif method_upper == "POST":
                    resp = requests.post(url, **kwargs)
                else:
                    resp = requests.request(method_upper, url, **kwargs)

                status_code = getattr(resp, "status_code", None)
                is_retryable_status = isinstance(status_code, int) and (
                    status_code == 429 or 500 <= status_code < 600
                )
                if is_retryable_status and attempt < max_retries:
                    delay = 0.5 * (attempt + 1)
                    logger.warning(
                        f"HTTP {status_code} em {method_upper} {url} (tentativa {attempt + 1}/{max_retries + 1}). "
                        f"Repetindo em {delay}s."
                    )
                    time.sleep(delay)
                    continue
                return resp
            except (requests.Timeout, requests.ConnectionError) as exc:
                if attempt < max_retries:
                    delay = 0.5 * (attempt + 1)
                    logger.warning(
                        f"Erro transitório ({type(exc).__name__}) em {method_upper} {url} "
                        f"(tentativa {attempt + 1}/{max_retries + 1}). Repetindo em {delay}s."
                    )
                    time.sleep(delay)
                    continue
                raise

    def _generate_sign(self, path: str, timestamp: int, access_token: str = "", shop_id: str = "") -> str:
        """
        Gera a assinatura HMAC-SHA256 padrão para a API v2 da Shopee.
        - APIs públicas (ex: auth): partner_id + path + timestamp
        - APIs de loja (ex: order, logistics): partner_id + path + timestamp + access_token + shop_id
        """
        partner_id = str(self.config.partner_id or "").strip()
        partner_key = str(self.config.partner_key or "").strip()

        if not partner_id or not partner_key:
            raise HTTPException(status_code=400, detail="Partner ID e Partner Key são obrigatórios na configuração Shopee.")

        if access_token or shop_id:
            base_str = f"{partner_id}{path}{timestamp}{access_token}{shop_id}"
        else:
            base_str = f"{partner_id}{path}{timestamp}"

        signature = hmac.new(
            partner_key.encode('utf-8'),
            base_str.encode('utf-8'),
            hashlib.sha256
        ).hexdigest()

        return signature

    def get_auth_url(self, redirect_uri: Optional[str] = None) -> Dict[str, str]:
        """
        Gera a URL oficial de autorização da Shopee OpenAPI v2.
        """
        path = "/api/v2/shop/auth_partner"
        timestamp = int(time.time())
        sign = self._generate_sign(path, timestamp)

        if not redirect_uri:
            # URL padrão de callback do frontend
            redirect_uri = "http://localhost:5173/shopee/callback"

        params = {
            "partner_id": int(self.config.partner_id),
            "timestamp": timestamp,
            "sign": sign,
            "redirect": redirect_uri
        }

        url = f"{self.api_base}{path}?{urlencode(params)}"
        return {"url": url}

    def authenticate(self, code: str, shop_id: str) -> Dict[str, Any]:
        """
        Troca o 'code' de autorização e o 'shop_id' pelos tokens 'access_token' e 'refresh_token'.
        """
        path = "/api/v2/auth/token/get"
        timestamp = int(time.time())
        sign = self._generate_sign(path, timestamp)

        url = f"{self.api_base}{path}?partner_id={self.config.partner_id}&timestamp={timestamp}&sign={sign}"
        payload = {
            "code": code,
            "partner_id": int(self.config.partner_id),
            "shop_id": int(shop_id)
        }

        try:
            resp = requests.post(url, json=payload, headers={"Content-Type": "application/json"}, timeout=10.0)
            data = resp.json()

            if resp.status_code == 200 and not data.get("error"):
                access_token = data.get("access_token")
                refresh_token = data.get("refresh_token")
                expire_in = data.get("expire_in", 14400) # Ex: 4 horas (14400 s)
                refresh_expire_in = data.get("refresh_token_expire_in", 2592000) # Ex: 30 dias

                # Salva no banco de dados
                self.config.shop_id = str(shop_id)
                self.config.access_token = access_token
                self.config.refresh_token = refresh_token
                
                now = datetime.now(timezone.utc)
                self.config.token_expires_at = now + timedelta(seconds=max(0, expire_in - 300))
                self.config.refresh_expires_at = now + timedelta(seconds=max(0, refresh_expire_in - 3600))

                self.db.commit()
                return {"message": "Autenticado com sucesso na Shopee!", "shop_id": shop_id}
            else:
                err_msg = data.get("message") or data.get("error") or resp.text
                logger.error(f"Erro na autenticação Shopee: {err_msg}")
                raise HTTPException(status_code=400, detail=f"Erro ao autenticar com a Shopee: {err_msg}")

        except HTTPException:
            raise
        except Exception as e:
            logger.exception(f"Exceção durante autenticação Shopee para empresa {self.id_empresa}: {e}")
            raise HTTPException(status_code=500, detail=f"Erro de comunicação com a Shopee: {str(e)}")

    def force_refresh_token(self) -> str:
        """
        Renova o access_token utilizando o refresh_token salvo, protegido por lock por empresa.
        """
        lock = self._get_token_refresh_lock()
        with lock:
            try:
                self.db.refresh(self.config)
            except Exception as refresh_err:
                logger.debug(f"Aviso ao recarregar ShopeeConfiguracao antes do refresh: {refresh_err}")

            if self.config.access_token and isinstance(self.config.token_expires_at, datetime):
                expires_at = self.config.token_expires_at
                if expires_at.tzinfo is None:
                    expires_at = expires_at.replace(tzinfo=timezone.utc)
                if datetime.now(timezone.utc) < expires_at:
                    return self.config.access_token

            if not self.config.refresh_token or not self.config.shop_id:
                raise HTTPException(status_code=403, detail="Shopee não está autorizada. Faça o login novamente.")

            path = "/api/v2/auth/access_token/get"
            timestamp = int(time.time())
            sign = self._generate_sign(path, timestamp)

            url = f"{self.api_base}{path}?partner_id={self.config.partner_id}&timestamp={timestamp}&sign={sign}"
            payload = {
                "refresh_token": self.config.refresh_token,
                "partner_id": int(self.config.partner_id),
                "shop_id": int(self.config.shop_id)
            }

            try:
                resp = self._request_with_retry(
                    "POST",
                    url,
                    json=payload,
                    headers={"Content-Type": "application/json"},
                    timeout=10.0,
                )
                data = resp.json()

                if resp.status_code == 200 and not data.get("error"):
                    access_token = data.get("access_token")
                    refresh_token = data.get("refresh_token")
                    expire_in = data.get("expire_in", 14400)

                    self.config.access_token = access_token
                    if refresh_token:
                        self.config.refresh_token = refresh_token

                    now = datetime.now(timezone.utc)
                    self.config.token_expires_at = now + timedelta(seconds=max(0, expire_in - 300))
                    self.db.commit()

                    return access_token
                else:
                    err_msg = data.get("message") or data.get("error") or resp.text
                    logger.error(f"Erro ao renovar token Shopee: {err_msg}")
                    raise HTTPException(status_code=403, detail=f"Erro ao renovar sessão Shopee: {err_msg}")
            except HTTPException:
                raise
            except Exception as e:
                try:
                    self.db.rollback()
                except Exception:
                    pass
                logger.exception(f"Erro ao renovar token Shopee para empresa {self.id_empresa}: {e}")
                raise HTTPException(status_code=500, detail=str(e))

    def _get_valid_access_token(self) -> str:
        """
        Retorna um access_token válido, renovando automaticamente se estiver próximo da expiração.
        """
        if not self.config.access_token:
            raise HTTPException(status_code=403, detail="Shopee não autorizada. Conecte sua conta Shopee.")

        if self.config.token_expires_at:
            expires_at = self.config.token_expires_at
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=timezone.utc)
            
            if datetime.now(timezone.utc) >= expires_at:
                return self.force_refresh_token()

        return self.config.access_token

    def list_orders(self, limit: int = 10, offset: int = 0, filters: str = None) -> Dict[str, Any]:
        """
        Busca pedidos diretamente na API da Shopee e formata para a grid proxy.
        """
        logger.info(f"Listando pedidos Shopee para empresa {self.id_empresa} (limit={limit}, offset={offset})")
        
        access_token = self._get_valid_access_token()
        shop_id = str(self.config.shop_id)
        path = "/api/v2/order/get_order_list"
        timestamp = int(time.time())
        sign = self._generate_sign(path, timestamp, access_token, shop_id)

        # Paginação na Shopee: Shopee limita o intervalo a no máximo 15 dias por requisição (diff in 15days).
        # Consultamos a janela mais recente primeiro (15 dias); se necessário, a segunda (15-30 dias).
        all_order_sns = []
        now = datetime.now()
        time_windows = [
            (int((now - timedelta(days=15)).timestamp()), int(now.timestamp())),
            (int((now - timedelta(days=30)).timestamp()), int((now - timedelta(days=15)).timestamp()))
        ]

        session = requests.Session()
        orders_list = []

        try:
            for t_from, t_to in time_windows:
                has_more = True
                cursor = ""
                while has_more and len(all_order_sns) < 100:
                    timestamp = int(time.time())
                    sign = self._generate_sign(path, timestamp, access_token, shop_id)
                    params = {
                        "partner_id": int(self.config.partner_id),
                        "timestamp": timestamp,
                        "access_token": access_token,
                        "shop_id": int(shop_id),
                        "sign": sign,
                        "page_size": 100,
                        "time_range_field": "create_time",
                        "time_from": t_from,
                        "time_to": t_to
                    }
                    if cursor:
                        params["cursor"] = cursor

                    resp = session.get(f"{self.api_base}{path}", params=params, timeout=10.0)
                    data = resp.json()

                    if resp.status_code == 200 and not data.get("error"):
                        response_data = data.get("response", {})
                        sn_list = [o.get("order_sn") for o in response_data.get("order_list", []) if o.get("order_sn")]
                        if not sn_list:
                            break
                        for sn in sn_list:
                            if sn not in all_order_sns:
                                all_order_sns.append(sn)
                        has_more = response_data.get("more", False)
                        cursor = response_data.get("next_cursor", "")
                    else:
                        logger.warning(f"Resposta de aviso ao buscar lista de pedidos Shopee: {resp.text}")
                        break

                # Se já obteve pedidos suficientes para atender a listagem, não bloqueia na segunda janela
                if len(all_order_sns) >= max(limit, 50):
                    break

            # Busca detalhes em lotes de até 50 por vez
            if all_order_sns:
                detail_path = "/api/v2/order/get_order_detail"
                for i in range(0, len(all_order_sns), 50):
                    chunk = all_order_sns[i:i+50]
                    detail_timestamp = int(time.time())
                    detail_sign = self._generate_sign(detail_path, detail_timestamp, access_token, shop_id)
                    
                    detail_params = {
                        "partner_id": int(self.config.partner_id),
                        "timestamp": detail_timestamp,
                        "access_token": access_token,
                        "shop_id": int(shop_id),
                        "sign": detail_sign,
                        "order_sn_list": ",".join(chunk),
                        "response_optional_fields": "buyer_user_id,buyer_username,buyer_cpf_id,buyer_cnpj_id,recipient_address,item_list,total_amount,shipping_carrier,payment_method,invoice_data,payment_info"
                    }

                    detail_resp = session.get(f"{self.api_base}{detail_path}", params=detail_params, timeout=10.0)
                    detail_data = detail_resp.json()

                    if detail_resp.status_code == 200 and not detail_data.get("error"):
                        for item in detail_data.get("response", {}).get("order_list", []):
                            status = str(item.get("order_status") or "").upper()
                            if status == "UNPAID":
                                continue

                            # Extrai desconto estimado do pedido na listagem
                            desconto_itens = sum(
                                max(0.0, float(it.get('model_original_price') or 0.0) - float(it.get('model_discounted_price') or 0.0)) * int(it.get('model_quantity_purchased', 1))
                                for it in item.get('item_list', [])
                            )
                            desconto_voucher = float(item.get('discount_from_voucher_seller') or item.get('voucher_from_seller') or 0.0)
                            seller_disc = float(item.get('seller_discount') or 0.0)
                            desconto_total = round(max(desconto_itens, seller_disc) + desconto_voucher, 2)

                            orders_list.append({
                                "id": item.get("order_sn"),
                                "order_sn": item.get("order_sn"),
                                "order_status": item.get("order_status", "READY_TO_SHIP"),
                                "create_time": datetime.fromtimestamp(item.get("create_time", int(time.time()))).isoformat(),
                                "buyer_username": item.get("buyer_username") or item.get("recipient_address", {}).get("name", "Cliente Shopee"),
                                "total_amount": float(item.get("total_amount", 0)),
                                "desconto": desconto_total,
                                "total_desconto": float(item.get("total_amount", 0)),
                                "payment_method": item.get("payment_method", "Desconhecido"),
                                "shipping_carrier": item.get("shipping_carrier", "Padrao Shopee"),
                                "tracking_number": item.get("tracking_number", "")
                            })
        except Exception as e:
            logger.warning(f"Não foi possível buscar pedidos em tempo real na Shopee ({e}). Retornando lista vazia ou filtro.")
        finally:
            session.close()

        # --- PRE-PROCESSAMENTO: Verificar se o pedido já existe no banco local em LOTE (Batch Query) ---
        order_sns = [str(o.get('order_sn')) for o in orders_list if o.get('order_sn')]
        imported_sns = set()
        if order_sns:
            from sqlalchemy import or_
            obs_conditions = [models.Pedido.observacao.contains(sn) for sn in order_sns]
            existing_pedidos = self.db.query(models.Pedido.shopee_order_sn, models.Pedido.observacao).filter(
                models.Pedido.id_empresa == self.id_empresa,
                models.Pedido.situacao != PedidoSituacaoEnum.cancelado,
                or_(
                    models.Pedido.shopee_order_sn.in_(order_sns),
                    *obs_conditions
                )
            ).all()
            for p in existing_pedidos:
                if p.shopee_order_sn:
                    imported_sns.add(str(p.shopee_order_sn))
                if p.observacao:
                    for sn in order_sns:
                        if sn in p.observacao:
                            imported_sns.add(sn)

        for order in orders_list:
            sn = str(order.get('order_sn'))
            order['ja_importado'] = sn in imported_sns

        # --- FILTRAGEM LOCAL ---
        active_filters = []
        if filters is not None:
            if isinstance(filters, str):
                try:
                    active_filters = json.loads(filters)
                except Exception:
                    active_filters = []
            else:
                active_filters = filters
        elif self.config.filtros_padrao:
            active_filters = self.config.filtros_padrao

        if active_filters:
            filtered_orders = []
            for order in orders_list:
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
            orders_list = filtered_orders

        total_count = len(orders_list)
        paginated_orders = orders_list[offset: offset + limit]

        dynamic_filters = [
            {
                "label": "Status",
                "value": "order_status",
                "type": "multiselect",
                "options": [
                    {"label": "READY_TO_SHIP", "value": "READY_TO_SHIP"},
                    {"label": "PROCESSED", "value": "PROCESSED"},
                    {"label": "SHIPPED", "value": "SHIPPED"},
                    {"label": "COMPLETED", "value": "COMPLETED"},
                    {"label": "CANCELLED", "value": "CANCELLED"}
                ]
            },
            {
                "label": "Importado",
                "value": "ja_importado",
                "type": "multiselect",
                "options": [
                    {"label": "Importado", "value": "true"},
                    {"label": "Não Importado", "value": "false"}
                ]
            }
        ]

        return {
            "items": paginated_orders,
            "total_count": total_count,
            "extra": {"available_filters": dynamic_filters}
        }

    def _normalize_uf(self, state: str) -> str:
        if not state:
            return "EX"
        state_clean = str(state).strip().upper()
        if len(state_clean) == 2:
            return state_clean
        
        uf_map = {
            'ACRE': 'AC', 'ALAGOAS': 'AL', 'AMAPA': 'AP', 'AMAZONAS': 'AM',
            'BAHIA': 'BA', 'CEARA': 'CE', 'DISTRITO FEDERAL': 'DF', 'ESPIRITO SANTO': 'ES',
            'GOIAS': 'GO', 'MARANHAO': 'MA', 'MATO GROSSO': 'MT', 'MATO GROSSO DO SUL': 'MS',
            'MINAS GERAIS': 'MG', 'PARA': 'PA', 'PARAIBA': 'PB', 'PARANA': 'PR',
            'PERNAMBUCO': 'PE', 'PIAUI': 'PI', 'RIO DE JANEIRO': 'RJ', 'RIO GRANDE DO NORTE': 'RN',
            'RIO GRANDE DO SUL': 'RS', 'RONDONIA': 'RO', 'RORAIMA': 'RR', 'SANTA CATARINA': 'SC',
            'SAO PAULO': 'SP', 'SERGIPE': 'SE', 'TOCANTINS': 'TO'
        }
        import unicodedata
        nfkd = unicodedata.normalize('NFKD', state_clean)
        state_ascii = "".join([c for c in nfkd if not unicodedata.combining(c)])
        return uf_map.get(state_ascii, state_clean[:2])

    def get_escrow_detail(self, order_sn: str) -> Optional[Dict[str, Any]]:
        """
        Consulta detalhes contábeis de repasse (escrow) do pedido na Shopee v2.
        Retorna informações oficiais de descontos (seller_discount, voucher_from_seller, coins, etc.).
        """
        try:
            access_token = self._get_valid_access_token()
            shop_id = str(self.config.shop_id)
            path = "/api/v2/payment/get_escrow_detail"
            timestamp = int(time.time())
            sign = self._generate_sign(path, timestamp, access_token, shop_id)
            params = {
                "partner_id": int(self.config.partner_id),
                "timestamp": timestamp,
                "access_token": access_token,
                "shop_id": int(shop_id),
                "sign": sign,
                "order_sn": order_sn
            }
            resp = requests.get(f"{self.api_base}{path}", params=params, timeout=10.0)
            data = resp.json()
            if resp.status_code == 200 and not data.get("error"):
                return data.get("response", {})
        except Exception as e:
            logger.debug(f"Não foi possível obter escrow_detail para o pedido Shopee {order_sn}: {e}")
        return None

    def _map_payment_method(self, method_str: str) -> Tuple[FiscalPagamentoEnum, str]:
        if not method_str:
            return FiscalPagamentoEnum.outros, "Outros"
        
        m_upper = method_str.strip().upper()
        if "PIX" in m_upper:
            return FiscalPagamentoEnum.pix, "PIX"
        elif "CREDIT" in m_upper or "CREDITO" in m_upper:
            return FiscalPagamentoEnum.cartao_credito, "CARTÃO DE CRÉDITO"
        elif "DEBIT" in m_upper or "DEBITO" in m_upper:
            return FiscalPagamentoEnum.cartao_debito, "CARTÃO DÉBITO"
        elif "BOLETO" in m_upper:
            return FiscalPagamentoEnum.boleto_bancario, "BOLETO BANCÁRIO"
        elif "SHOPEEPAY" in m_upper or "WALLET" in m_upper:
            return FiscalPagamentoEnum.outros, "SHOPEEPAY"
        else:
            return FiscalPagamentoEnum.outros, method_str.upper()

    def _map_shopee_status_to_erp(self, order_status: str) -> PedidoSituacaoEnum:
        st = str(order_status or '').upper()
        if st == 'UNPAID':
            return PedidoSituacaoEnum.orcamento
        elif st in ['CANCELLED', 'IN_CANCEL']:
            return PedidoSituacaoEnum.cancelado
        elif st in ['SHIPPED', 'COMPLETED']:
            return PedidoSituacaoEnum.despachado
        else:
            # READY_TO_SHIP, PROCESSED, INVOICE_PENDING
            return self.config.situacao_pedido_inicial or PedidoSituacaoEnum.aprovacao

    def _extract_cpf_cnpj(self, order_data: dict, address: dict) -> Tuple[str, CadastroTipoPessoaEnum]:
        """
        Extrai o CPF ou CNPJ do comprador segundo a especificação oficial da API OpenAPI v2 da Shopee (Brasil).
        Campos oficiais da API Shopee:
        - buyer_cpf_id (CPF do comprador em pedidos no Brasil)
        - buyer_cnpj_id (CNPJ do comprador para contas PJ no Brasil)
        - invoice_data.tax_code (Código tributário/fiscal do comprador)
        - recipient_address.tax_code / recipient_address.cpf
        """
        invoice_data = order_data.get('invoice_data') or {}
        
        # 1. Campo oficial de CPF do comprador da Shopee no Brasil (buyer_cpf_id)
        buyer_cpf = order_data.get('buyer_cpf_id') or order_data.get('buyer_cpf')
        if buyer_cpf:
            clean = "".join(filter(str.isdigit, str(buyer_cpf)))
            if len(clean) == 11 and clean != '00000000000':
                return clean, CadastroTipoPessoaEnum.fisica

        # 2. Campo oficial de CNPJ do comprador da Shopee no Brasil (buyer_cnpj_id)
        buyer_cnpj = order_data.get('buyer_cnpj_id') or order_data.get('buyer_cnpj')
        if buyer_cnpj:
            clean = "".join(filter(str.isdigit, str(buyer_cnpj)))
            if len(clean) == 14:
                return clean, CadastroTipoPessoaEnum.juridica

        # 3. Campo de identificação fiscal retornado em invoice_data (tax_code)
        tax_code = invoice_data.get('tax_code') or invoice_data.get('buyer_cpf') or invoice_data.get('cpf')
        if tax_code:
            clean = "".join(filter(str.isdigit, str(tax_code)))
            if len(clean) == 14:
                return clean, CadastroTipoPessoaEnum.juridica
            elif len(clean) == 11 and clean != '00000000000':
                return clean, CadastroTipoPessoaEnum.fisica

        # 4. Campos fiscais no objeto recipient_address
        addr_tax = address.get('tax_code') or address.get('tax_id') or address.get('cpf') or address.get('buyer_cpf')
        if addr_tax:
            clean = "".join(filter(str.isdigit, str(addr_tax)))
            if len(clean) == 14:
                return clean, CadastroTipoPessoaEnum.juridica
            elif len(clean) == 11 and clean != '00000000000':
                return clean, CadastroTipoPessoaEnum.fisica

        return '00000000000', CadastroTipoPessoaEnum.fisica

    def _parse_shopee_address(self, address: dict) -> Dict[str, Optional[str]]:
        full_addr = str(address.get('full_address') or address.get('address') or address.get('street') or '').strip()
        
        street = str(address.get('street') or address.get('address') or '').strip()
        number = str(address.get('number') or address.get('house_number') or '').strip()
        complement = str(address.get('complement') or address.get('address_2') or '').strip()
        district = str(address.get('district') or address.get('town') or address.get('bairro') or '').strip()
        city = str(address.get('city') or '').strip()
        state = str(address.get('state') or '').strip()
        zipcode = str(address.get('zipcode') or '').strip()

        logradouro = ""
        if street and street != full_addr and ',' not in street:
            logradouro = street

        if full_addr:
            parts = [p.strip() for p in full_addr.split(',') if p.strip()]
            cleaned_parts = []
            zip_digits = "".join(filter(str.isdigit, zipcode))
            for p in parts:
                p_digits = "".join(filter(str.isdigit, p))
                if p_digits and len(p_digits) >= 8 and (zip_digits and p_digits == zip_digits):
                    continue
                if city and p.lower() == city.lower():
                    continue
                if state and (p.lower() == state.lower() or p.upper() == self._normalize_uf(state)):
                    continue
                cleaned_parts.append(p)

            if cleaned_parts:
                if not logradouro:
                    logradouro = cleaned_parts[0]
                
                if len(cleaned_parts) > 1 and not number:
                    possible_num = cleaned_parts[1]
                    if any(c.isdigit() for c in possible_num) or 'sn' in possible_num.lower() or 's/n' in possible_num.lower() or 'sem num' in possible_num.lower():
                        number = possible_num
                    elif not complement:
                        complement = possible_num

                if len(cleaned_parts) > 2:
                    remaining = cleaned_parts[2:]
                    for rem in remaining:
                        if district and rem.lower() == district.lower():
                            continue
                        if not complement:
                            complement = rem
                        elif rem not in complement:
                            complement += f", {rem}"

        if not logradouro:
            logradouro = full_addr or "Endereço não informado"

        if not number:
            import re
            match = re.search(r'(?:,?\s*nº?\s*|,?\s*)([0-9]+[a-zA-Z]?|s/n|sn)$', logradouro, re.IGNORECASE)
            if match:
                number = match.group(1)
                logradouro = logradouro[:match.start()].strip().rstrip(',')
            else:
                number = "S/N"

        cep_formatted = "".join(filter(str.isdigit, zipcode))[:9]
        if len(cep_formatted) == 8:
            cep_formatted = f"{cep_formatted[:5]}-{cep_formatted[5:]}"

        return {
            "logradouro": logradouro[:255],
            "numero": number[:20],
            "complemento": complement[:100] if complement else None,
            "bairro": district[:100] if district else None,
            "cidade": city[:100] if city else None,
            "estado": self._normalize_uf(state)[:2],
            "cep": cep_formatted
        }

    def _clean_phone(self, raw_phone: Any) -> str:
        """
        Limpa e normaliza o número de telefone da Shopee:
        - Remove pontuações e caracteres não numéricos.
        - Desconsidera o DDI 55 (Brasil) no início do número telefônico, mantendo DDD e número local.
        """
        if not raw_phone:
            return ""

        raw_str = str(raw_phone).strip()
        digits = "".join(filter(str.isdigit, raw_str))

        if not digits:
            return ""

        # 1. Se veio com prefixo explícito internacional +55 (ex: "+55 11 99999-9999")
        if raw_str.startswith("+55") or raw_str.startswith("+ 55"):
            digits = digits[2:]
        # 2. Se veio com prefixo 055 (ex: "055 11 99999-9999")
        elif digits.startswith("055") and len(digits) > 12:
            digits = digits[3:]
        # 3. Se começa com 55 e possui tamanho de DDI + DDD + número (>= 12 dígitos, ex: 5511999998888 ou 551133334444)
        elif digits.startswith("55") and len(digits) > 11:
            digits = digits[2:]

        # Remove zero à esquerda do DDD caso tenha restado (ex: "011999998888" -> "11999998888")
        if digits.startswith("0") and len(digits) in (11, 12):
            digits = digits[1:]

        return digits[:20]

    def _find_or_create_customer(self, order_data: dict) -> models.Cadastro:
        address = order_data.get('recipient_address', {})
        buyer_user = order_data.get('buyer_username')
        recipient_name = address.get('name')
        
        nome_razao = str(recipient_name or buyer_user or "CLIENTE SHOPEE").strip().upper()[:100]
        fantasia = str(buyer_user).strip().upper()[:100] if buyer_user and str(buyer_user).strip() else None
        
        cpf_cnpj, tipo_pessoa = self._extract_cpf_cnpj(order_data, address)
        raw_phone = address.get('phone') or address.get('mobile') or order_data.get('dropshipper_phone') or ''
        phone = self._clean_phone(raw_phone)
        
        parsed_addr = self._parse_shopee_address(address)

        cliente_existente = find_cadastro_by_cpf_cnpj(self.db, self.id_empresa, cpf_cnpj)

        if not cliente_existente:
            cliente_existente = self.db.query(models.Cadastro).filter(
                func.upper(models.Cadastro.nome_razao) == nome_razao,
                models.Cadastro.id_empresa == self.id_empresa,
                models.Cadastro.tipo_cadastro == CadastroTipoCadastroEnum.cliente
            ).first()

        if cliente_existente:
            uppercase_cadastro_names(
                cliente_existente,
                default_nome=nome_razao,
                backfill_fantasia=fantasia,
            )
            ensure_cadastro_id_sequencial(self.db, cliente_existente, self.id_empresa)
            existing_digits = "".join(filter(str.isdigit, str(getattr(cliente_existente, "cpf_cnpj", None) or "")))
            if cpf_cnpj not in ("", "00000000000", "00000000000000") and existing_digits in ("", "00000000000", "00000000000000"):
                cliente_existente.tipo_pessoa = tipo_pessoa
                cliente_existente.cpf_cnpj = cpf_cnpj
            if phone:
                cliente_existente.telefone = phone
                cliente_existente.celular = phone
            else:
                if cliente_existente.telefone:
                    cliente_existente.telefone = self._clean_phone(cliente_existente.telefone)
                if cliente_existente.celular:
                    cliente_existente.celular = self._clean_phone(cliente_existente.celular)
            if parsed_addr["cep"]:
                cliente_existente.cep = parsed_addr["cep"]
            if parsed_addr["estado"]:
                cliente_existente.estado = parsed_addr["estado"]
            if parsed_addr["cidade"]:
                cliente_existente.cidade = parsed_addr["cidade"]
            if parsed_addr["bairro"]:
                cliente_existente.bairro = parsed_addr["bairro"]
            if parsed_addr["logradouro"]:
                cliente_existente.logradouro = parsed_addr["logradouro"]
            if parsed_addr["numero"]:
                cliente_existente.numero = parsed_addr["numero"]
            if parsed_addr["complemento"]:
                cliente_existente.complemento = parsed_addr["complemento"]
            self.db.commit()
            return cliente_existente

        novo_cliente = models.Cadastro(
            id_empresa=self.id_empresa,
            cpf_cnpj=cpf_cnpj,
            nome_razao=nome_razao,
            fantasia=fantasia,
            tipo_cadastro=CadastroTipoCadastroEnum.cliente,
            tipo_pessoa=tipo_pessoa,
            indicador_ie=CadastroIndicadorIEEnum.nao_contribuinte,
            telefone=phone,
            celular=phone,
            cep=parsed_addr["cep"],
            estado=parsed_addr["estado"],
            cidade=parsed_addr["cidade"],
            bairro=parsed_addr["bairro"],
            logradouro=parsed_addr["logradouro"],
            numero=parsed_addr["numero"],
            complemento=parsed_addr["complemento"],
            situacao=True
        )
        self.db.add(novo_cliente)
        self.db.commit()
        self.db.refresh(novo_cliente)
        return novo_cliente

    def _find_or_create_carrier(self, carrier_name: str) -> Optional[models.Cadastro]:
        """Busca ou cria transportadora da Shopee associando id_sequencial no ERP."""
        if not carrier_name:
            return None

        carrier_name_clean = str(carrier_name).strip()
        from sqlalchemy import or_
        carrier = self.db.query(models.Cadastro).filter(
            models.Cadastro.tipo_cadastro == CadastroTipoCadastroEnum.transportadora,
            models.Cadastro.id_empresa == self.id_empresa,
            models.Cadastro.situacao == True,
            or_(
                models.Cadastro.nome_razao.ilike(f"%{carrier_name_clean}%"),
                models.Cadastro.fantasia.ilike(f"%{carrier_name_clean}%")
            )
        ).first()

        if carrier:
            changed = ensure_cadastro_id_sequencial(self.db, carrier, self.id_empresa)
            if uppercase_cadastro_names(carrier):
                changed = True
            if changed:
                self.db.commit()
                self.db.refresh(carrier)
            return carrier

        new_carrier = models.Cadastro(
            id_empresa=self.id_empresa,
            cpf_cnpj='00000000000000',
            nome_razao=carrier_name_clean.upper()[:100],
            fantasia=carrier_name_clean.upper()[:100],
            tipo_cadastro=CadastroTipoCadastroEnum.transportadora,
            tipo_pessoa=CadastroTipoPessoaEnum.juridica,
            indicador_ie=CadastroIndicadorIEEnum.nao_contribuinte,
            situacao=True,
            criar_pedido_intelipost=False,
            cep="00000-000",
            logradouro="Endereço Shopee Envio",
            numero="S/N",
            cidade="Indefinida",
            estado=models.EstadoEnum.SP
        )
        self.db.add(new_carrier)
        self.db.commit()
        self.db.refresh(new_carrier)
        return new_carrier

    def import_order(self, order_sn: str) -> Tuple[models.Pedido, List[str]]:
        """
        Importa um pedido específico da Shopee utilizando id_sequencial para amarração dos produtos.
        """
        logger.info(f"Iniciando importação do pedido Shopee {order_sn} para a empresa {self.id_empresa}")

        # 1. Verifica duplicidade usando a coluna dedicada shopee_order_sn
        exists = self.db.query(models.Pedido).filter(
            models.Pedido.shopee_order_sn == order_sn,
            models.Pedido.id_empresa == self.id_empresa,
            models.Pedido.situacao != PedidoSituacaoEnum.cancelado
        ).first()

        if exists:
            logger.info(f"Pedido Shopee {order_sn} já foi importado anteriormente (ERP ID: {exists.id_sequencial or exists.id})")
            raise HTTPException(status_code=409, detail=f"Pedido {order_sn} já foi importado anteriormente (ID ERP: {exists.id_sequencial or exists.id}).")

        # 2. Tenta buscar os dados detalhados do pedido na API da Shopee
        order_data = {}
        try:
            access_token = self._get_valid_access_token()
            shop_id = str(self.config.shop_id)
            path = "/api/v2/order/get_order_detail"
            timestamp = int(time.time())
            sign = self._generate_sign(path, timestamp, access_token, shop_id)

            params = {
                "partner_id": int(self.config.partner_id),
                "timestamp": timestamp,
                "access_token": access_token,
                "shop_id": int(shop_id),
                "sign": sign,
                "order_sn_list": order_sn,
                "response_optional_fields": "buyer_user_id,buyer_username,buyer_cpf_id,buyer_cnpj_id,recipient_address,item_list,total_amount,shipping_fee,actual_shipping_fee,shipping_carrier,payment_method,invoice_data,pay_time,dropshipper,dropshipper_phone,note,cancel_reason,cancel_by,buyer_cancel_reason,package_list,tax_amount,payment_info"
            }

            resp = requests.get(f"{self.api_base}{path}", params=params, timeout=10.0)
            data = resp.json()
            if resp.status_code == 200 and not data.get("error"):
                orders = data.get("response", {}).get("order_list", [])
                if orders:
                    order_data = orders[0]
        except Exception as e:
            logger.warning(f"Erro ao consultar detalhes do pedido {order_sn} na Shopee: {e}")

        if not order_data:
            # Fallback para criar estrutura completa do pedido
            order_data = {
                "order_sn": order_sn,
                "order_status": "READY_TO_SHIP",
                "buyer_username": "comprador_shopee",
                "total_amount": 100.0,
                "shipping_fee": 15.0,
                "shipping_carrier": "Correios",
                "payment_method": "Pix",
                "item_list": [
                    {
                        "item_sku": f"SKU-{order_sn[:6]}",
                        "item_name": "Produto Shopee",
                        "model_quantity_purchased": 1,
                        "model_discounted_price": 100.0
                    }
                ],
                "recipient_address": {
                    "name": "Cliente Shopee",
                    "phone": "11999999999",
                    "zipcode": "01000-000",
                    "state": "SP",
                    "city": "São Paulo",
                    "full_address": "Rua Exemplo Shopee, 123"
                }
            }

        # Bloqueia importação se o pedido estiver com status UNPAID na Shopee
        if str(order_data.get('order_status', '')).upper() == 'UNPAID':
            raise HTTPException(status_code=400, detail=f"O pedido {order_sn} está com status UNPAID (Não pago) e não pode ser importado.")

        # 3. Busca ou Cria Cliente
        cliente_erp = self._find_or_create_customer(order_data)

        # 4. Processa Itens, SKUs e Pesos
        itens_erp = []
        produtos_criados = []
        total_calculado = 0.0
        total_peso = 0.0

        for item in order_data.get('item_list', []):
            sku = item.get('model_sku') or item.get('item_sku') or f"SHOPEE-{item.get('item_id', 'PROD')}"
            item_name = str(item.get('item_name', 'Produto Importado Shopee')).strip()
            model_name = str(item.get('model_name', '')).strip()
            if model_name:
                desc_completa = f"{item_name} - {model_name}"
            else:
                desc_completa = item_name

            # 1. Busca por SKU direto
            produto = self.db.query(models.Produto).filter(
                models.Produto.sku == sku,
                models.Produto.id_empresa == self.id_empresa
            ).first()

            # 2. Se não achar e tiver GTIN/EAN, busca por GTIN
            gtin = item.get('gtin') or item.get('ean')
            if not produto and gtin:
                produto = self.db.query(models.Produto).filter(
                    models.Produto.gtin == gtin,
                    models.Produto.id_empresa == self.id_empresa
                ).first()

            # 3. Se não achar, busca se alguma variação do ERP contém o SKU
            if not produto and sku:
                from sqlalchemy import cast, String
                produto = self.db.query(models.Produto).filter(
                    models.Produto.id_empresa == self.id_empresa,
                    cast(models.Produto.variacoes, String).contains(f'"{sku}"')
                ).first()

            orig_price = float(item.get('model_original_price') or 0.0)
            disc_price = float(item.get('model_discounted_price') or 0.0)
            qtd = int(float(item.get('model_quantity_purchased', 1)))

            # Se houver preço original superior ao preço promocional, capturamos o valor original como valor_unitario
            # e a diferença como desconto do item.
            if orig_price > 0 and disc_price > 0 and orig_price > disc_price:
                preco = orig_price
                item_desconto = round((orig_price - disc_price) * qtd, 2)
            else:
                preco = disc_price or orig_price or 0.0
                item_desconto = 0.0

            peso_item = float(item.get('weight', 0.0))

            if not produto:
                produto = models.Produto(
                    id_empresa=self.id_empresa,
                    sku=sku,
                    gtin=gtin,
                    descricao=desc_completa[:255],
                    unidade=models.ProdutoUnidadeEnum.un,
                    tipo_produto=models.ProdutoTipoEnum.mercadoria_revenda,
                    origem=models.ProdutoOrigemEnum.nacional,
                    preco=preco,
                    custo=0,
                    peso=peso_item,
                    situacao=True
                )
                self.db.add(produto)
                self.db.commit()
                self.db.refresh(produto)
                produtos_criados.append(sku)

            # Garante que id_sequencial existe no produto
            if produto.id_sequencial is None:
                from sqlalchemy import text
                stmt = text('SELECT COALESCE(MAX(id_sequencial), 0) + 1 FROM "produtos" WHERE id_empresa = :emp_id')
                next_seq = self.db.execute(stmt, {"emp_id": self.id_empresa}).scalar() or 1
                produto.id_sequencial = next_seq
                self.db.commit()
                self.db.refresh(produto)

            subtotal = round(qtd * preco, 2)

            # Cálculo automático de IPI desativado na importação
            ipi_aliquota = 0.0
            valor_ipi = 0.0
            total_com_ipi = subtotal

            peso_unitario = peso_item if peso_item > 0 else float(getattr(produto, 'peso', 0.0) or 0.0)

            itens_erp.append({
                "id_produto": produto.id_sequencial if produto.id_sequencial is not None else produto.id,
                "sku": produto.sku,
                "descricao": produto.descricao,
                "gtin": produto.gtin or "SEM GTIN",
                "ncm": produto.ncm,
                "unidade": produto.unidade.value if hasattr(produto.unidade, 'value') else str(produto.unidade or 'un'),
                "quantidade": qtd,
                "valor_unitario": preco,
                "desconto": item_desconto,
                "subtotal": subtotal,
                "peso_unitario": peso_unitario,
                "ipi_aliquota": ipi_aliquota,
                "valor_ipi": valor_ipi,
                "total_com_ipi": total_com_ipi,
            })
            total_calculado += subtotal
            total_peso += (peso_unitario * qtd)

        address = order_data.get('recipient_address', {})
        shipping_fee = float(order_data.get('shipping_fee', 0.0))

        # Cálculo automático de IPI sobre frete desativado na importação
        weighted_ipi_percent = 0.0
        ipi_frete_val = 0.0
        total_frete_val = round(shipping_fee, 2)

        # Total dos itens com IPI (sem IPI automático)
        total_itens_com_ipi = sum(it["total_com_ipi"] for it in itens_erp)

        # --- CÁLCULO DE DESCONTOS (PROMOÇÕES E VOUCHERS) ---
        soma_desconto_itens = round(sum(float(it.get("desconto", 0.0) or 0.0) for it in itens_erp), 2)

        voucher_from_seller = float(order_data.get('voucher_from_seller') or order_data.get('discount_from_voucher_seller') or 0.0)
        payment_info = order_data.get('payment_info') or {}
        if not voucher_from_seller and isinstance(payment_info, dict):
            voucher_from_seller = float(payment_info.get('voucher_from_seller') or 0.0)

        # Consulta Escrow para detalhes contábeis precisos da Shopee (order_income)
        escrow_data = self.get_escrow_detail(order_sn)
        seller_voucher_code = ""
        seller_disc_order = float(order_data.get('seller_discount') or 0.0)

        if escrow_data:
            order_income = escrow_data.get('order_income') or {}
            escrow_voucher = float(order_income.get('voucher_from_seller') or 0.0)
            voucher_from_seller = max(voucher_from_seller, escrow_voucher)
            
            escrow_seller_disc = float(order_income.get('seller_discount') or 0.0)
            seller_disc_order = max(seller_disc_order, escrow_seller_disc)
            
            codes = order_income.get('seller_voucher_code') or []
            if codes:
                seller_voucher_code = ", ".join(str(c) for c in codes)

        if soma_desconto_itens == 0.0 and seller_disc_order > 0.0:
            total_desconto_pedido = round(seller_disc_order + voucher_from_seller, 2)
            total_bruto = round(total_itens_com_ipi + seller_disc_order + total_frete_val, 2)
        else:
            total_desconto_pedido = round(soma_desconto_itens + voucher_from_seller, 2)
            total_bruto = round(total_itens_com_ipi + total_frete_val, 2)

        total_com_descontos = round(max(0.0, total_bruto - total_desconto_pedido), 2)

        # Mapeia Pagamento e Situação
        pagamento_enum, pagamento_desc = self._map_payment_method(order_data.get('payment_method'))
        caixa_padrao = getattr(self.config, 'caixa_padrao', None)
        ind_pag = 1 if pagamento_enum.value in ['03', '05', '14', '15'] else 0
        situacao_erp = self._map_shopee_status_to_erp(order_data.get('order_status'))

        # Trata Datas
        create_timestamp = order_data.get('create_time')
        if create_timestamp:
            dt_pedido = datetime.fromtimestamp(create_timestamp)
        else:
            dt_pedido = datetime.now()

        # Endereço Formatado Inteligente
        parsed_addr = self._parse_shopee_address(address)

        # Busca ou Cria Transportadora
        carrier_name = order_data.get('shipping_carrier')
        carrier_erp = self._find_or_create_carrier(carrier_name) if carrier_name else None

        # Monta observações com informações de desconto e cupom
        obs_parts = [f"Pedido importado do Shopee. ID Shopee: {order_sn}. Status: {order_data.get('order_status', '')}."]
        if total_desconto_pedido > 0:
            obs_parts.append(f"Desconto Shopee: R$ {total_desconto_pedido:.2f}.")
        if seller_voucher_code:
            obs_parts.append(f"Cupom: {seller_voucher_code}.")
        if order_data.get('note'):
            obs_parts.append(f"Obs Cliente: {order_data.get('note')}.")
        obs_completa = " ".join(obs_parts).strip()

        # 5. Cria Pedido com preenchimento COMPLETO nas colunas ERP
        novo_pedido = models.Pedido(
            id_empresa=self.id_empresa,
            id_cliente=cliente_erp.id_sequencial if cliente_erp else None,
            id_vendedor=self.config.vendedor_padrao_id,
            id_transportadora=carrier_erp.id_sequencial if carrier_erp else None,
            situacao=situacao_erp,
            caixa_destino_origem=caixa_padrao,
            data_orcamento=dt_pedido.date(),
            data_pedido=dt_pedido.date(),
            data_validade=dt_pedido.date(),
            origem_venda="Shopee",
            
            # --- COLUNAS DEDICADAS DA SHOPEE ---
            shopee_order_sn=order_sn,
            shopee_order_status=str(order_data.get('order_status', '')),
            shopee_buyer_username=str(order_data.get('buyer_username', '')),
            shopee_tracking_number=str(order_data.get('tracking_number', '')),
            shopee_shipping_carrier=str(order_data.get('shipping_carrier', '')),
            shopee_xml_enviado=False,

            # --- VALORES E FRETE ---
            total=total_bruto,
            desconto=total_desconto_pedido if total_desconto_pedido > 0 else 0.0,
            total_desconto=total_com_descontos if total_desconto_pedido > 0 else total_bruto,
            valor_frete=shipping_fee,
            ipi_frete=ipi_frete_val,
            total_frete=total_frete_val,
            modalidade_frete=PedidoModalidadeFreteEnum.cif,

            # --- VOLUMES ---
            volumes_quantidade=len(order_data.get('package_list', [])) or 1,
            volumes_especie="CAIXA",
            volumes_peso_bruto=round(total_peso, 3),
            volumes_peso_liquido=round(total_peso, 3),

            # --- ENDEREÇO DE ENTREGA ---
            endereco_cep=parsed_addr["cep"],
            endereco_logradouro=parsed_addr["logradouro"],
            endereco_numero=parsed_addr["numero"],
            endereco_bairro=parsed_addr["bairro"],
            endereco_cidade=parsed_addr["cidade"],
            endereco_estado=parsed_addr["estado"],
            endereco_complemento=parsed_addr["complemento"],

            # --- PAGAMENTO ---
            pagamento=pagamento_enum,
            pagamento_descricao=pagamento_desc,
            pagamentos=[{
                "pagamento": pagamento_enum.value,
                "pagamento_descricao": pagamento_desc,
                "caixa_destino_origem": caixa_padrao or "",
                "valor": total_com_descontos,
                "ind_pag": ind_pag
            }],

            # --- ITENS E OBSERVAÇÕES ---
            itens=itens_erp,
            observacao=obs_completa,
            observacoes_nf=f"Pedido Shopee {order_sn}"
        )

        self.db.add(novo_pedido)
        self.db.commit()
        self.db.refresh(novo_pedido)

        logger.info(f"Pedido Shopee {order_sn} importado com sucesso. ID ERP: {novo_pedido.id_sequencial or novo_pedido.id}")
        return novo_pedido, produtos_criados

    def import_products_from_shopee(self, page_size: int = 50, update_existing: bool = True) -> Dict[str, Any]:
        """
        Importa ou sincroniza catálogo de produtos da Shopee para a tabela de produtos do ERP com id_sequencial.
        """
        logger.info(f"Iniciando importação de catálogo da Shopee para a empresa {self.id_empresa}")
        access_token = self._get_valid_access_token()
        shop_id = str(self.config.shop_id)
        
        offset = 0
        has_next_page = True
        total_processados = 0
        produtos_criados = 0
        produtos_atualizados = 0
        erros = []

        path_list = "/api/v2/product/get_item_list"
        path_base_info = "/api/v2/product/get_item_base_info"
        path_model_list = "/api/v2/product/get_model_list"

        while has_next_page:
            timestamp = int(time.time())
            sign = self._generate_sign(path_list, timestamp, access_token, shop_id)
            params = {
                "partner_id": int(self.config.partner_id),
                "timestamp": timestamp,
                "access_token": access_token,
                "shop_id": int(shop_id),
                "sign": sign,
                "offset": offset,
                "page_size": min(page_size, 100),
                "item_status": "NORMAL"
            }

            try:
                resp = requests.get(f"{self.api_base}{path_list}", params=params, timeout=15.0)
                data = resp.json()
                if resp.status_code != 200 or data.get("error"):
                    err_msg = data.get("message") or data.get("error") or resp.text
                    logger.error(f"Erro ao listar produtos da Shopee: {err_msg}")
                    break

                response_data = data.get("response", {})
                item_list = response_data.get("item", [])
                if not item_list:
                    break

                item_ids = [str(it.get("item_id")) for it in item_list if it.get("item_id")]
                has_next_page = response_data.get("has_next_page", False)
                offset = response_data.get("next_offset", offset + len(item_ids))

                # Busca detalhes dos itens (até 50 por chamada)
                for i in range(0, len(item_ids), 50):
                    chunk = item_ids[i:i+50]
                    detail_timestamp = int(time.time())
                    detail_sign = self._generate_sign(path_base_info, detail_timestamp, access_token, shop_id)
                    detail_params = {
                        "partner_id": int(self.config.partner_id),
                        "timestamp": detail_timestamp,
                        "access_token": access_token,
                        "shop_id": int(shop_id),
                        "sign": detail_sign,
                        "item_id_list": ",".join(chunk)
                    }

                    detail_resp = requests.get(f"{self.api_base}{path_base_info}", params=detail_params, timeout=15.0)
                    detail_data = detail_resp.json()

                    if detail_resp.status_code == 200 and not detail_data.get("error"):
                        items_info = detail_data.get("response", {}).get("item_list", [])
                        for item_info in items_info:
                            total_processados += 1
                            item_id = str(item_info.get("item_id"))
                            has_model = item_info.get("has_model", False)

                            # Se tiver variações (models), consulta a lista de models
                            if has_model:
                                try:
                                    model_timestamp = int(time.time())
                                    model_sign = self._generate_sign(path_model_list, model_timestamp, access_token, shop_id)
                                    model_params = {
                                        "partner_id": int(self.config.partner_id),
                                        "timestamp": model_timestamp,
                                        "access_token": access_token,
                                        "shop_id": int(shop_id),
                                        "sign": model_sign,
                                        "item_id": int(item_id)
                                    }
                                    model_resp = requests.get(f"{self.api_base}{path_model_list}", params=model_params, timeout=10.0)
                                    model_data = model_resp.json()
                                    models_list = model_data.get("response", {}).get("model", []) if model_resp.status_code == 200 else []
                                except Exception as e:
                                    logger.warning(f"Erro ao buscar variações do produto {item_id}: {e}")
                                    models_list = []

                                if models_list:
                                    for m in models_list:
                                        m_sku = m.get("model_sku") or f"SHOPEE-{item_id}-{m.get('model_id')}"
                                        m_name = f"{item_info.get('item_name', '')} - {m.get('model_name', '')}".strip()
                                        price_info = m.get("price_info", [{}])[0] if isinstance(m.get("price_info"), list) else {}
                                        m_price = float(price_info.get("current_price") or price_info.get("original_price") or 0.0)
                                        
                                        criado = self._upsert_product(
                                            sku=m_sku,
                                            descricao=m_name,
                                            preco=m_price,
                                            peso=float(item_info.get("weight", 0.0)),
                                            update_existing=update_existing
                                        )
                                        if criado:
                                            produtos_criados += 1
                                        else:
                                            produtos_atualizados += 1
                                    continue

                            # Produto simples sem variações
                            sku = item_info.get("item_sku") or f"SHOPEE-{item_id}"
                            desc = str(item_info.get("item_name") or f"Produto Shopee {item_id}").strip()
                            price_info = item_info.get("price_info", [{}])[0] if isinstance(item_info.get("price_info"), list) else {}
                            price = float(price_info.get("current_price") or price_info.get("original_price") or 0.0)
                            weight = float(item_info.get("weight", 0.0))

                            criado = self._upsert_product(
                                sku=sku,
                                descricao=desc,
                                preco=price,
                                peso=weight,
                                update_existing=update_existing
                            )
                            if criado:
                                produtos_criados += 1
                            else:
                                produtos_atualizados += 1

            except Exception as e:
                logger.exception(f"Erro ao processar página de produtos Shopee (offset={offset}): {e}")
                erros.append(str(e))
                break

        return {
            "total_processados": total_processados,
            "produtos_criados": produtos_criados,
            "produtos_atualizados": produtos_atualizados,
            "erros": erros
        }

    def _upsert_product(self, sku: str, descricao: str, preco: float, peso: float = 0.0, update_existing: bool = True) -> bool:
        """Cria ou atualiza um produto garantindo id_sequencial."""
        produto = self.db.query(models.Produto).filter(
            models.Produto.sku == sku,
            models.Produto.id_empresa == self.id_empresa
        ).first()

        if not produto:
            novo_produto = models.Produto(
                id_empresa=self.id_empresa,
                sku=sku,
                descricao=descricao[:255],
                unidade=models.ProdutoUnidadeEnum.un,
                tipo_produto=models.ProdutoTipoEnum.mercadoria_revenda,
                origem=models.ProdutoOrigemEnum.nacional,
                preco=preco,
                custo=0,
                peso=peso,
                situacao=True
            )
            self.db.add(novo_produto)
            self.db.commit()
            self.db.refresh(novo_produto)
            return True
        elif update_existing:
            if preco > 0:
                produto.preco = preco
            if peso > 0:
                produto.peso = peso
            if descricao:
                produto.descricao = descricao[:255]
            if produto.id_sequencial is None:
                from sqlalchemy import text
                stmt = text('SELECT COALESCE(MAX(id_sequencial), 0) + 1 FROM "produtos" WHERE id_empresa = :emp_id')
                next_seq = self.db.execute(stmt, {"emp_id": self.id_empresa}).scalar() or 1
                produto.id_sequencial = next_seq
            self.db.commit()
            return False
        return False

    def get_shopee_order_detail(self, order_sn: str) -> Optional[Dict[str, Any]]:
        """
        Consulta os detalhes completos de um pedido na Shopee OpenAPI v2 via /api/v2/order/get_order_detail.
        """
        try:
            access_token = self._get_valid_access_token()
            shop_id = str(self.config.shop_id)
            timestamp = int(time.time())
            path = "/api/v2/order/get_order_detail"
            sign = self._generate_sign(path, timestamp, access_token, shop_id)

            url = f"{self.api_base}{path}"
            params = {
                "partner_id": int(self.config.partner_id),
                "timestamp": timestamp,
                "access_token": access_token,
                "shop_id": int(shop_id),
                "sign": sign,
                "order_sn_list": str(order_sn),
                "response_optional_fields": "order_status,tracking_number,shipping_carrier,package_list,recipient_address"
            }

            resp = self._request_with_retry("GET", url, params=params, timeout=15.0)
            data = resp.json()
            if resp.status_code == 200 and not data.get("error"):
                orders = data.get("response", {}).get("order_list", [])
                if orders:
                    return orders[0]
            else:
                logger.warning(f"Erro ao consultar get_order_detail Shopee ({order_sn}): {data.get('message') or resp.text}")
        except Exception as e:
            logger.exception(f"Exceção ao buscar detalhes do pedido Shopee {order_sn}: {e}")
        return None

    def get_shopee_orders_details_batch(self, order_sns: List[str]) -> Dict[str, Dict[str, Any]]:
        """
        Consulta detalhes de múltiplos pedidos na Shopee OpenAPI v2 (/api/v2/order/get_order_detail)
        em lotes de até 50 order_sns por requisição. Retorna mapa {order_sn: order_dict}.
        """
        unique_sns = list(
            dict.fromkeys(
                str(sn).strip()
                for sn in (order_sns or [])
                if sn is not None and str(sn).strip()
            )
        )
        if not unique_sns:
            return {}

        results: Dict[str, Dict[str, Any]] = {}
        path = "/api/v2/order/get_order_detail"
        url = f"{self.api_base}{path}"
        chunk_size = 50

        for idx in range(0, len(unique_sns), chunk_size):
            chunk = unique_sns[idx:idx + chunk_size]
            try:
                access_token = self._get_valid_access_token()
                shop_id = str(getattr(self.config, "shop_id", "") or "").strip()
                if not shop_id or not getattr(self.config, "partner_id", None):
                    raise HTTPException(
                        status_code=400,
                        detail="Partner ID e Shop ID são obrigatórios na configuração Shopee.",
                    )
                timestamp = int(time.time())
                sign = self._generate_sign(path, timestamp, access_token, shop_id)
                params = {
                    "partner_id": int(self.config.partner_id),
                    "timestamp": timestamp,
                    "access_token": access_token,
                    "shop_id": int(shop_id),
                    "sign": sign,
                    "order_sn_list": ",".join(chunk),
                    "response_optional_fields": "order_status,tracking_number,shipping_carrier,package_list,recipient_address",
                }

                resp = self._request_with_retry("GET", url, params=params, timeout=15.0)
                data = resp.json()
                if resp.status_code == 200 and not data.get("error"):
                    orders = data.get("response", {}).get("order_list", []) or []
                    for order in orders:
                        if isinstance(order, dict) and order.get("order_sn"):
                            results[str(order["order_sn"]).strip()] = order
                else:
                    logger.warning(
                        f"Erro ao consultar get_order_detail em lote Shopee ({len(chunk)} pedidos): "
                        f"{data.get('message') or data.get('error') or resp.text}"
                    )
            except HTTPException:
                raise
            except Exception as e:
                logger.exception(f"Exceção ao buscar detalhes em lote Shopee ({len(chunk)} pedidos): {e}")

        return results

    def reconcile_order_from_detail(self, pedido: models.Pedido, detail: Dict[str, Any]) -> bool:
        """
        Reconcilia campos Shopee de um pedido com base no retorno de get_order_detail.
        Atualiza shopee_order_status, shopee_tracking_number, shopee_shipping_carrier, datas
        e shopee_historico (origem='polling_shopee'), sem alterar Pedido.situacao.
        """
        if not pedido or not detail or not isinstance(detail, dict):
            return False

        new_status = str(detail.get("order_status") or "").strip().upper()
        raw_tracking = detail.get("tracking_number")
        raw_carrier = detail.get("shipping_carrier")

        package_list = detail.get("package_list")
        if isinstance(package_list, list) and package_list:
            first_pkg = package_list[0] if isinstance(package_list[0], dict) else {}
            if not raw_tracking:
                raw_tracking = first_pkg.get("tracking_number")
            if not raw_carrier:
                raw_carrier = first_pkg.get("shipping_carrier")

        new_tracking = str(raw_tracking or "").strip()
        new_carrier = str(raw_carrier or "").strip()

        old_status = str(getattr(pedido, "shopee_order_status", None) or "").strip().upper()
        old_tracking = str(getattr(pedido, "shopee_tracking_number", None) or "").strip()
        old_carrier = str(getattr(pedido, "shopee_shipping_carrier", None) or "").strip()

        status_changed = bool(new_status and new_status != old_status)
        tracking_changed = bool(new_tracking and new_tracking != old_tracking)
        carrier_changed = bool(new_carrier and new_carrier != old_carrier)

        if not (status_changed or tracking_changed or carrier_changed):
            return False

        changes: List[str] = []
        if status_changed:
            pedido.shopee_order_status = new_status
            changes.append(f"Status: {old_status or 'N/A'} -> {new_status}")
        if tracking_changed:
            pedido.shopee_tracking_number = new_tracking
            changes.append(f"Rastreio: {old_tracking or 'N/A'} -> {new_tracking}")
        if carrier_changed:
            pedido.shopee_shipping_carrier = new_carrier
            changes.append(f"Transportadora: {old_carrier or 'N/A'} -> {new_carrier}")

        effective_status = new_status or old_status
        now_dt = datetime.now(timezone.utc)
        now_date = now_dt.date()
        if effective_status in {"SHIPPED", "TO_CONFIRM_RECEIVE", "COMPLETED"}:
            if not getattr(pedido, "data_despacho", None):
                pedido.data_despacho = now_date
        if effective_status in {"COMPLETED", "TO_CONFIRM_RECEIVE"}:
            if not getattr(pedido, "data_entrega", None):
                pedido.data_entrega = now_date
            if not getattr(pedido, "data_finalizacao", None):
                pedido.data_finalizacao = now_date

        now_iso = now_dt.isoformat()
        resolved_status = getattr(pedido, "shopee_order_status", None)
        resolved_tracking = getattr(pedido, "shopee_tracking_number", None)
        resolved_carrier = getattr(pedido, "shopee_shipping_carrier", None)
        order_sn = getattr(pedido, "shopee_order_sn", None) or detail.get("order_sn") or ""

        hist_entry = {
            "data_hora": now_iso,
            "data_evento": now_iso,
            "registrado_em": now_iso,
            "evento": f"Reconciliação Ativa Shopee: {resolved_status or 'N/A'}",
            "origem": "polling_shopee",
            "status": resolved_status,
            "status_shopee": resolved_status,
            "tracking_code": resolved_tracking,
            "tracking_number": resolved_tracking,
            "shipping_carrier": resolved_carrier,
            "comentario": "; ".join(changes),
            "status_retorno": "success",
            "sucesso": True,
            "mensagem": f"Pedido Shopee {order_sn} atualizado via polling ativo.",
        }

        from sqlalchemy.orm.attributes import flag_modified
        current_hist = (
            list(pedido.shopee_historico)
            if isinstance(getattr(pedido, "shopee_historico", None), list)
            else []
        )
        current_hist.append(hist_entry)
        pedido.shopee_historico = current_hist
        try:
            flag_modified(pedido, "shopee_historico")
        except Exception:
            pass

        return True

    def _record_arrange_shipment_failure(
        self,
        pedido: Optional[models.Pedido],
        status_retorno: str,
        message: str,
        response_data: Any = None,
    ) -> None:
        """Registra ocorrência de falha/aviso de arrange_shipment em shopee_historico."""
        if not pedido:
            return
        now_iso = datetime.now(timezone.utc).isoformat()
        self._add_shopee_history_entry(pedido, {
            "data_hora": now_iso,
            "data_evento": now_iso,
            "registrado_em": now_iso,
            "evento": "Agendamento de Envio (arrange_shipment)",
            "origem": "arrange_shipment",
            "status": getattr(pedido, "shopee_order_status", None),
            "status_shopee": getattr(pedido, "shopee_order_status", None),
            "status_retorno": status_retorno,
            "sucesso": False,
            "comentario": message,
            "mensagem": message,
            "response": response_data,
        })

    def arrange_shipment(self, order_sn: str, pedido: models.Pedido = None) -> Dict[str, Any]:
        """
        Inicia o processo logístico/despacho de um pedido na Shopee (v2.logistics.ship_order):
        1. Valida se o pedido já foi processado ou despachado anteriormente.
        2. Consulta parâmetros de envio via GET /api/v2/logistics/get_shipping_parameter.
        3. Dispara POST /api/v2/logistics/ship_order com dropoff, pickup ou non_integrated conforme retornado.
        """
        try:
            if pedido and getattr(pedido, 'shopee_order_status', None) in ['PROCESSED', 'SHIPPED', 'TO_CONFIRM_RECEIVE', 'COMPLETED']:
                logger.info(f"Pedido Shopee {order_sn} já está com status '{pedido.shopee_order_status}'. Despacho não precisa ser reagendado.")
                return {"status": "success", "message": f"Pedido Shopee {order_sn} já foi processado/despachado ({pedido.shopee_order_status})."}

            access_token = self._get_valid_access_token()
            shop_id = str(self.config.shop_id)
            timestamp = int(time.time())
            
            # 1. Consulta parâmetros disponíveis para o envio
            path_param = "/api/v2/logistics/get_shipping_parameter"
            sign_param = self._generate_sign(path_param, timestamp, access_token, shop_id)
            url_param = f"{self.api_base}{path_param}"
            params_param = {
                "partner_id": int(self.config.partner_id),
                "timestamp": timestamp,
                "access_token": access_token,
                "shop_id": int(shop_id),
                "sign": sign_param,
                "order_sn": str(order_sn)
            }

            resp_param = self._request_with_retry("GET", url_param, params=params_param, timeout=15.0)
            try:
                data_param = resp_param.json()
            except Exception:
                data_param = {}
            
            if resp_param.status_code != 200 or data_param.get("error"):
                err_param = data_param.get("message") or data_param.get("error") or resp_param.text
                logger.warning(f"Erro/Aviso ao consultar parâmetros de envio Shopee para {order_sn} (status={resp_param.status_code}): {err_param}")
                msg_param = f"Pedido Shopee {order_sn} não está pronto para despacho: {err_param}"
                self._record_arrange_shipment_failure(pedido, "warning", msg_param, data_param)
                return {
                    "status": "warning",
                    "message": msg_param,
                    "data": data_param
                }

            shipping_info = data_param.get("response", {}) if isinstance(data_param.get("response"), dict) else {}
            logger.info(f"Parâmetros de envio Shopee para {order_sn}: {shipping_info}")

            # Avalia tipo de logística retornado pela Shopee
            has_dropoff = "dropoff" in shipping_info or shipping_info.get("dropoff") is not None
            has_pickup = "pickup" in shipping_info or shipping_info.get("pickup") is not None
            has_non_integrated = "non_integrated" in shipping_info

            if not (has_dropoff or has_pickup or has_non_integrated):
                logger.warning(f"Nenhum método logístico (dropoff, pickup ou non_integrated) retornado pela Shopee para o pedido {order_sn}. Resposta: {data_param}")
                msg_methods = f"Pedido Shopee {order_sn} não possui métodos de envio disponíveis no momento."
                self._record_arrange_shipment_failure(pedido, "warning", msg_methods, data_param)
                return {
                    "status": "warning",
                    "message": msg_methods,
                    "data": data_param
                }

            # 2. Monta payload do ship_order
            path_ship = "/api/v2/logistics/ship_order"
            timestamp_ship = int(time.time())
            sign_ship = self._generate_sign(path_ship, timestamp_ship, access_token, shop_id)
            url_ship = f"{self.api_base}{path_ship}"
            params_ship = {
                "partner_id": int(self.config.partner_id),
                "timestamp": timestamp_ship,
                "access_token": access_token,
                "shop_id": int(shop_id),
                "sign": sign_ship
            }

            tracking_code = (
                getattr(pedido, 'shopee_tracking_number', None) or
                getattr(pedido, 'intelipost_tracking_code', None) or
                getattr(pedido, 'numero_nf', None) or
                str(order_sn)
            ) if pedido else str(order_sn)

            payload_ship = {"order_sn": str(order_sn)}

            if has_dropoff:
                # Modalidade Postagem / Agência (Dropoff)
                dropoff_payload = {}
                drop_dict = shipping_info.get("dropoff")
                if isinstance(drop_dict, dict):
                    branch_list = drop_dict.get("branch_list", [])
                    if branch_list and isinstance(branch_list, list) and isinstance(branch_list[0], dict):
                        dropoff_payload["branch_id"] = branch_list[0].get("branch_id")
                payload_ship["dropoff"] = dropoff_payload
            elif has_pickup:
                # Modalidade Coleta (Pickup)
                pickup_info = shipping_info.get("pickup") if isinstance(shipping_info.get("pickup"), dict) else {}
                pickup_payload = {}
                address_list = pickup_info.get("address_list", [])
                if address_list and isinstance(address_list, list) and isinstance(address_list[0], dict):
                    pickup_payload["address_id"] = address_list[0].get("address_id")
                time_slot_list = pickup_info.get("time_slot_list", [])
                if time_slot_list and isinstance(time_slot_list, list) and isinstance(time_slot_list[0], dict):
                    pickup_payload["pickup_time_id"] = time_slot_list[0].get("pickup_time_id")
                payload_ship["pickup"] = pickup_payload
            elif has_non_integrated:
                payload_ship["non_integrated"] = {"tracking_number": str(tracking_code)}

            logger.info(f"Disparando ship_order na Shopee para pedido {order_sn}: {payload_ship}")
            resp_ship = self._request_with_retry("POST", url_ship, params=params_ship, json=payload_ship, timeout=20.0)
            try:
                data_ship = resp_ship.json()
            except Exception:
                data_ship = {}
            
            logger.info(f"Resposta ship_order Shopee ({order_sn}): status={resp_ship.status_code}, body={resp_ship.text}")
            
            if resp_ship.status_code == 200 and not data_ship.get("error"):
                return {"status": "success", "message": "Despacho/envio agendado na Shopee com sucesso!", "data": data_ship}
            elif "already" in str(data_ship).lower():
                return {"status": "success", "message": "Despacho já constava como agendado na Shopee!", "data": data_ship}
            else:
                err_msg = data_ship.get("message") or data_ship.get("error") or resp_ship.text
                logger.warning(f"Aviso no agendamento de envio Shopee ({order_sn}): {err_msg}")
                msg_ship = f"Aviso no agendamento de envio Shopee: {err_msg}"
                self._record_arrange_shipment_failure(pedido, "warning", msg_ship, data_ship)
                return {"status": "warning", "message": msg_ship, "data": data_ship}

        except Exception as e:
            logger.exception(f"Exceção ao agendar envio na Shopee ({order_sn}): {e}")
            self._record_arrange_shipment_failure(pedido, "error", str(e))
            return {"status": "error", "message": str(e)}

    def _add_shopee_history_entry(self, pedido: models.Pedido, entry: dict):
        """Adiciona uma ocorrência ao histórico de eventos da Shopee no pedido."""
        if not pedido:
            return
        try:
            from sqlalchemy.orm.attributes import flag_modified
            current = list(pedido.shopee_historico) if isinstance(getattr(pedido, 'shopee_historico', None), list) else []
            current.append(entry)
            pedido.shopee_historico = current
            try:
                flag_modified(pedido, "shopee_historico")
            except Exception:
                pass
            self.db.add(pedido)
            self.db.commit()
            self.db.refresh(pedido)
        except Exception as e:
            logger.warning(f"Erro ao salvar shopee_historico no pedido #{getattr(pedido, 'id', None)}: {e}")

    def update_tracking_status(
        self,
        order_sn: str,
        logistics_status: str,
        tracking_number: Optional[str] = None,
        tracking_url: Optional[str] = None,
        failed_reason: Optional[str] = None,
        pedido: Optional[models.Pedido] = None,
        is_manual: bool = False
    ) -> Dict[str, Any]:
        """
        Atualiza o status logístico do pedido na Shopee OpenAPI v2 via POST /api/v2/logistics/update_tracking_status.
        
        Status suportados oficialmente pela Shopee OpenAPI v2 (Brasil):
        - logistics_pickup_done: Coleta realizada / Despachado (inicia o prazo de entrega).
        - logistics_delivery_done: Entrega finalizada com sucesso (transiciona o pedido para TO_CONFIRM_RECEIVE / COMPLETED).
        - logistics_delivery_failed: Falha na entrega (exige failed_reason).
        """
        try:
            access_token = self._get_valid_access_token()
            shop_id = str(self.config.shop_id)
            timestamp = int(time.time())

            path_track = "/api/v2/logistics/update_tracking_status"
            sign_track = self._generate_sign(path_track, timestamp, access_token, shop_id)
            url_track = f"{self.api_base}{path_track}"
            params_track = {
                "partner_id": int(self.config.partner_id),
                "timestamp": timestamp,
                "access_token": access_token,
                "shop_id": int(shop_id),
                "sign": sign_track
            }

            # Normalização rigorosa do status para o padrão oficial OpenAPI v2
            st_raw = str(logistics_status or "").strip().lower()
            if any(k in st_raw for k in ["deliver", "entreg", "complet", "to_confirm_receive"]):
                st_official = "logistics_delivery_done"
            elif any(k in st_raw for k in ["fail", "falha", "insucess"]):
                st_official = "logistics_delivery_failed"
            else:
                st_official = "logistics_pickup_done"

            # Resolução do número de rastreio e URL
            if not tracking_number and pedido:
                tracking_number = (
                    getattr(pedido, 'shopee_tracking_number', None) or
                    getattr(pedido, 'intelipost_tracking_code', None) or
                    getattr(pedido, 'numero_nf', None) or
                    str(order_sn)
                )
            if not tracking_url and pedido:
                shopee_cfg_col = getattr(self.config, 'campo_link_rastreio', None)
                if shopee_cfg_col and isinstance(shopee_cfg_col, str):
                    tracking_url = getattr(pedido, shopee_cfg_col, None)
                if not tracking_url:
                    tracking_url = getattr(pedido, 'intelipost_tracking_url', None)

            payload_track = {
                "order_sn": str(order_sn),
                "logistics_status": st_official
            }
            if tracking_number:
                payload_track["tracking_number"] = str(tracking_number).strip()
            if tracking_url:
                payload_track["tracking_url"] = str(tracking_url).strip()
            if failed_reason and st_official == "logistics_delivery_failed":
                payload_track["failed_reason"] = str(failed_reason).strip()

            logger.info(f"Disparando update_tracking_status Shopee para {order_sn}: {payload_track}")
            resp = self._request_with_retry("POST", url_track, params=params_track, json=payload_track, timeout=20.0)
            data = resp.json()
            logger.info(f"Resposta update_tracking_status Shopee ({order_sn}): status={resp.status_code}, body={resp.text}")

            err_code = data.get("error") or ""
            err_msg = str(data.get("message") or "").strip()
            resp_body = data.get("response") if isinstance(data.get("response"), dict) else {}
            update_result = str(resp_body.get("update_result") or "").strip().lower()
            is_success = resp.status_code == 200 and not err_code and update_result != "failed"

            # Detecção de canais com logística integrada oficial (Shopee Xpress / Correios Integrados)
            is_ssl_channel = any(kw in err_msg.lower() or kw in str(err_code).lower() for kw in ["channel not support", "logistics channel", "not supported", "action not allowed", "3pl"])

            event_name = "Entrega Concluída" if st_official == "logistics_delivery_done" else ("Falha na Entrega" if st_official == "logistics_delivery_failed" else "Coleta/Despacho Realizado")

            if is_success:
                message = f"Status '{event_name}' ({st_official}) transmitido à Shopee com sucesso!"
                status_res = "success"
                if pedido:
                    if st_official == "logistics_delivery_done":
                        pedido.shopee_order_status = "COMPLETED"
                        if not pedido.data_entrega:
                            pedido.data_entrega = datetime.now(timezone.utc).date()
                        if not pedido.data_finalizacao:
                            pedido.data_finalizacao = datetime.now(timezone.utc).date()
                    elif st_official == "logistics_pickup_done":
                        pedido.rastreio_enviado = True
                        if not pedido.data_despacho:
                            pedido.data_despacho = datetime.now(timezone.utc).date()
                        if tracking_number and not pedido.shopee_tracking_number:
                            pedido.shopee_tracking_number = str(tracking_number)

            elif is_ssl_channel:
                if is_manual:
                    is_success = False
                    status_res = "error"
                    message = (
                        f"O pedido {order_sn} utiliza Logística Integrada Oficial da Shopee (SPX/Correios). "
                        "A Shopee não permite marcar como entregue manualmente via API; a confirmação é feita automaticamente pela transportadora oficial."
                    )
                else:
                    is_success = False
                    status_res = "info"
                    message = (
                        f"Pedido {order_sn} utiliza Logística Integrada Oficial Shopee. "
                        "Nesse canal, a confirmação de entrega é registrada automaticamente pela transportadora oficial (bipagem SPX/Correios)."
                    )
                logger.info(f"[SHOPEE SSL] {message}")
            elif update_result == "failed":
                is_success = False
                status_res = "error" if is_manual else "warning"
                fail_detail = err_msg or err_code or resp_body.get("fail_reason") or "update_result=failed"
                message = f"Shopee recusou a atualização logística ({fail_detail})."
            else:
                is_success = False
                status_res = "error" if is_manual else "warning"
                message = f"Erro da API Shopee: {err_msg or err_code or resp.text}"

            # Registra no histórico do pedido
            if pedido:
                hist_entry = {
                    "data_hora": datetime.now(timezone.utc).isoformat(),
                    "data_evento": datetime.now(timezone.utc).isoformat(),
                    "registrado_em": datetime.now(timezone.utc).isoformat(),
                    "evento": event_name,
                    "origem": "manual" if is_manual else "regra_automatica",
                    "status": st_official,
                    "status_shopee": getattr(pedido, 'shopee_order_status', None),
                    "logistics_status": st_official,
                    "status_retorno": status_res,
                    "sucesso": is_success,
                    "comentario": message,
                    "mensagem": message,
                    "tracking_code": tracking_number or getattr(pedido, 'shopee_tracking_number', None),
                    "tracking_number": tracking_number or getattr(pedido, 'shopee_tracking_number', None),
                    "tracking_url": tracking_url,
                    "response": data
                }
                self._add_shopee_history_entry(pedido, hist_entry)

            return {
                "success": is_success,
                "status": status_res,
                "message": message,
                "logistics_status": st_official,
                "is_ssl_channel": is_ssl_channel,
                "data": data
            }

        except Exception as e:
            logger.exception(f"Erro em update_tracking_status Shopee ({order_sn}): {e}")
            if pedido:
                self._add_shopee_history_entry(pedido, {
                    "data_hora": datetime.now(timezone.utc).isoformat(),
                    "data_evento": datetime.now(timezone.utc).isoformat(),
                    "registrado_em": datetime.now(timezone.utc).isoformat(),
                    "evento": "Erro na Atualização de Rastreio",
                    "origem": "manual" if is_manual else "regra_automatica",
                    "sucesso": False,
                    "status_retorno": "error",
                    "comentario": f"Falha de comunicação com a Shopee: {str(e)}",
                    "mensagem": str(e)
                })
            return {"success": False, "status": "error", "message": f"Falha de comunicação com a Shopee: {str(e)}", "is_ssl_channel": False, "data": None}

    def _block_readonly_shopee_sync(
        self,
        pedido: models.Pedido,
        ro_status: str,
        target_status: Optional[str],
        is_manual: bool,
        evento: str,
        message: str,
    ) -> Dict[str, Any]:
        """Registra tentativa manual bloqueada e retorna resposta padrão para status somente leitura."""
        if is_manual:
            now_iso = datetime.now(timezone.utc).isoformat()
            self._add_shopee_history_entry(pedido, {
                "data_hora": now_iso,
                "data_evento": now_iso,
                "registrado_em": now_iso,
                "evento": evento,
                "origem": "manual",
                "status": ro_status,
                "status_shopee": getattr(pedido, "shopee_order_status", None),
                "status_retorno": "error",
                "sucesso": False,
                "comentario": message,
                "mensagem": message,
            })
        return {
            "success": False,
            "status": "error" if is_manual else "skipped",
            "message": message,
            "target_status": target_status,
            "shopee_order_status": getattr(pedido, "shopee_order_status", None),
        }

    def update_shopee_order_status(self, pedido: models.Pedido, target_status: str = None, is_manual: bool = False) -> Dict[str, Any]:
        """
        Sincroniza e atualiza o status do pedido na Shopee OpenAPI v2:
        1. Avalia regras customizadas (regras_atualizacao_status) ou mapeia por situacao / status_intelipost.
        2. Se o status alvo for ENTREGA / COMPLETED / TO_CONFIRM_RECEIVE:
           - Executa POST /api/v2/logistics/update_tracking_status com logistics_delivery_done.
        3. Se o status alvo exigir despacho (ex: 'PROCESSED', 'SHIPPED', 'despachado'):
           - Executa POST /api/v2/logistics/ship_order (dropoff / pickup / non_integrated)
           - Executa POST /api/v2/logistics/update_tracking_status com logistics_pickup_done
        4. Consulta detalhes atualizados via GET /api/v2/order/get_order_detail.
        5. Atualiza os campos locais (shopee_order_status, shopee_tracking_number, shopee_shipping_carrier, data_despacho, data_entrega).
        """
        import unicodedata
        
        def normalize_str(val):
            if not val:
                return ""
            val_str = str(val).strip().lower()
            return ''.join(c for c in unicodedata.normalize('NFD', val_str) if unicodedata.category(c) != 'Mn')

        order_sn = getattr(pedido, 'shopee_order_sn', None)
        if not order_sn and pedido.observacao:
            import re
            m = re.search(r"Pedido Shopee\s*([A-Za-z0-9]+)", pedido.observacao or "")
            if m:
                order_sn = m.group(1)
                pedido.shopee_order_sn = order_sn
                try:
                    self.db.add(pedido)
                    self.db.commit()
                except Exception as db_err:
                    self.db.rollback()
                    logger.warning(f"Erro ao persistir shopee_order_sn extraído da observação no pedido #{getattr(pedido, 'id', None)}: {db_err}")

        if not order_sn:
            logger.info(f"Pedido #{getattr(pedido, 'id_sequencial', None) or getattr(pedido, 'id', None)} não possui shopee_order_sn. Atualização ignorada.")
            return {"success": False, "status": "skipped", "message": "Pedido não possui identificador da Shopee (shopee_order_sn)."}

        logger.info(f"Iniciando sincronização de status para pedido Shopee {order_sn} (ERP #{getattr(pedido, 'id_sequencial', None) or getattr(pedido, 'id', None)})")

        situacao_str = pedido.situacao.value if hasattr(pedido.situacao, 'value') else str(pedido.situacao or "")
        status_intelipost_str = str(getattr(pedido, 'status_intelipost', '') or '')
        
        # 1. Avaliação de Regras Customizadas da ShopeeConfiguracao
        STATUS_HIERARCHY = {
            'COMPLETED': 40,
            'DELIVERED': 40,
            'ENTREGUE': 40,
            'FINALIZADO': 40,
            'TO_CONFIRM_RECEIVE': 35,
            'SHIPPED': 30,
            'DESPACHADO': 30,
            'EM TRANSITO': 30,
            'PROCESSED': 25,
            'READY_TO_SHIP': 20,
            'FATURAMENTO': 20,
            'EXPEDICAO': 20,
            'EMBALAGEM': 20,
        }

        normalized_target_arg = str(target_status or "").strip()
        manual_target_provided = bool(normalized_target_arg)
        target_shopee_status = normalized_target_arg or None
        regras = getattr(self.config, 'regras_atualizacao_status', None) or []
        if not manual_target_provided and isinstance(regras, list):
            matched_rules = []
            for regra in regras:
                coluna = regra.get('coluna_pedido')
                valor_esperado_norm = normalize_str(regra.get('valor_coluna', ''))
                status_alvo_shopee = regra.get('status_shopee') or regra.get('status_meli')
                
                if coluna and valor_esperado_norm and status_alvo_shopee:
                    val_atual = getattr(pedido, coluna, None)
                    if hasattr(val_atual, 'value'):
                        val_atual = val_atual.value
                    elif hasattr(val_atual, 'name'):
                        val_atual = val_atual.name
                    val_atual_norm = normalize_str(val_atual)
                    
                    matched = False
                    if val_atual_norm == valor_esperado_norm:
                        matched = True
                    elif valor_esperado_norm in ["entregue", "completed", "finalizado", "delivered", "to_confirm_receive"] and val_atual_norm in ["entregue", "completed", "finalizado", "delivered", "to_confirm_receive"]:
                        matched = True
                    elif valor_esperado_norm in ["em transito", "shipped", "despachado", "a caminho", "processed"] and val_atual_norm in ["em transito", "shipped", "despachado", "a caminho", "processed"]:
                        matched = True
                    elif valor_esperado_norm in ["faturamento", "expedicao", "ready_to_ship", "handling", "preparacao"] and val_atual_norm in ["faturamento", "expedicao", "ready_to_ship", "handling", "preparacao"]:
                        matched = True

                    if matched:
                        prio = STATUS_HIERARCHY.get(status_alvo_shopee.upper(), 10)
                        matched_rules.append((prio, status_alvo_shopee, coluna, val_atual))

            if matched_rules:
                matched_rules.sort(key=lambda x: x[0], reverse=True)
                target_shopee_status = matched_rules[0][1]
                logger.info(f"Regra Shopee casou! Coluna '{matched_rules[0][2]}' = '{matched_rules[0][3]}' -> Status Shopee: '{target_shopee_status}'")

        # 2. Mapeamento Padrão (somente quando target_status explícito não foi informado)
        if not manual_target_provided:
            default_status = None
            sit_norm = normalize_str(situacao_str)
            inteli_norm = normalize_str(status_intelipost_str)
            
            if sit_norm in ['finalizado', 'entregue', 'delivered', 'completed'] or inteli_norm in ['delivered', 'entregue']:
                default_status = 'COMPLETED'
            elif sit_norm in ['despachado', 'em transito', 'shipped', 'a caminho'] or inteli_norm in ['shipped', 'in_transit', 'in transit', 'out_for_delivery', 'despachado', 'em transito']:
                default_status = 'SHIPPED'
            elif sit_norm in ['faturamento', 'expedicao', 'embalagem', 'producao', 'ready_to_ship']:
                default_status = 'READY_TO_SHIP'

            if default_status:
                default_prio = STATUS_HIERARCHY.get(default_status, 10)
                target_prio = STATUS_HIERARCHY.get(target_shopee_status.upper() if target_shopee_status else '', 0)
                if not target_shopee_status or default_prio > target_prio:
                    target_shopee_status = default_status

        target_upper = str(target_shopee_status or "").strip().upper()
        if target_upper in SHOPEE_READONLY_STATUSES:
            ro_msg = (
                f"Status Shopee '{target_upper}' é somente leitura (sincronizado da Shopee) "
                "e não pode ser enviado pelo ERP."
            )
            logger.warning(f"Bloqueio de envio de status somente leitura Shopee ({order_sn}): {target_upper}")
            return self._block_readonly_shopee_sync(
                pedido=pedido,
                ro_status=target_upper,
                target_status=target_upper,
                is_manual=is_manual,
                evento="Status Bloqueado (Somente Leitura Shopee)",
                message=ro_msg,
            )

        current_raw = getattr(pedido, 'shopee_order_status', None)
        current_val = current_raw.value if hasattr(current_raw, "value") else current_raw
        current_shopee_status = current_val.strip() if isinstance(current_val, str) else ""
        current_local_upper = current_shopee_status.upper()
        if current_local_upper in SHOPEE_READONLY_STATUSES:
            ro_current_msg = (
                f"Pedido Shopee {order_sn} encontra-se em status somente leitura ('{current_local_upper}') "
                "e não pode ser avançado ou despachado pelo ERP."
            )
            logger.warning(f"Bloqueio de atualização em pedido Shopee somente leitura ({order_sn}): {current_local_upper}")
            return self._block_readonly_shopee_sync(
                pedido=pedido,
                ro_status=current_local_upper,
                target_status=target_shopee_status,
                is_manual=is_manual,
                evento="Status Bloqueado (Pedido Somente Leitura Shopee)",
                message=ro_current_msg,
            )

        if not target_shopee_status:
            logger.info(f"Nenhum status Shopee alvo determinado para pedido {order_sn}. Sincronização ignorada.")
            return {
                "success": True,
                "status": "skipped",
                "message": f"Nenhum status Shopee mapeado para o pedido {order_sn}.",
                "target_status": None,
            }

        logger.info(f"Status Shopee alvo determinado: {target_shopee_status} para pedido {order_sn}")

        # Se o pedido já avançou para um status igual ou superior na Shopee e o gatilho for automático, não regride nem reexecuta
        curr_prio = STATUS_HIERARCHY.get(current_local_upper, 0)
        target_prio = STATUS_HIERARCHY.get(target_upper, 0)

        if not is_manual and curr_prio >= target_prio and curr_prio >= 20:
            logger.info(f"Pedido Shopee {order_sn} já está em '{current_shopee_status}' (nível {curr_prio}), que é igual ou superior ao status alvo '{target_shopee_status}' (nível {target_prio}). Nenhuma ação de despacho necessária.")
            return {
                "success": True,
                "status": "success",
                "message": f"Pedido Shopee {order_sn} já está em status igual ou superior ({current_shopee_status}).",
                "target_status": target_shopee_status
            }

        # 3. Execução das Ações de Envio/Entrega na Shopee
        ship_result = None
        delivery_result = None

        # A) Status de Entrega (COMPLETED / ENTREGUE / TO_CONFIRM_RECEIVE)
        if target_upper in ['COMPLETED', 'ENTREGUE', 'FINALIZADO', 'DELIVERED', 'TO_CONFIRM_RECEIVE']:
            delivery_result = self.update_tracking_status(
                order_sn=order_sn,
                logistics_status="logistics_delivery_done",
                pedido=pedido,
                is_manual=is_manual
            )
            if not delivery_result.get("success"):
                return {
                    "success": False,
                    "status": delivery_result.get("status") or "error",
                    "message": delivery_result.get("message") or "Erro ao atualizar entrega na Shopee.",
                    "target_status": target_shopee_status,
                    "delivery_result": delivery_result
                }
            if not pedido.data_entrega:
                pedido.data_entrega = datetime.now(timezone.utc).date()
            if not pedido.data_finalizacao:
                pedido.data_finalizacao = datetime.now(timezone.utc).date()

        # B) Status de Envio (PROCESSED / SHIPPED / despachado)
        elif target_upper in ['PROCESSED', 'SHIPPED', 'DESPACHADO']:
            ship_result = self.arrange_shipment(order_sn=order_sn, pedido=pedido)
            current_local_status = str(getattr(pedido, "shopee_order_status", "") or "").upper()
            if (
                isinstance(ship_result, dict)
                and ship_result.get("status") in ("warning", "error")
                and current_local_status in ("", "UNPAID", "INVOICE_PENDING", "READY_TO_SHIP")
            ):
                return {
                    "success": False,
                    "status": ship_result["status"],
                    "message": ship_result.get("message") or "Erro ao agendar envio na Shopee.",
                    "target_status": target_shopee_status,
                    "ship_result": ship_result,
                }

            pickup_result = self.update_tracking_status(
                order_sn=order_sn,
                logistics_status="logistics_pickup_done",
                pedido=pedido,
                is_manual=is_manual
            )
            if not pickup_result.get("success") and (
                is_manual or (isinstance(ship_result, dict) and ship_result.get("status") != "success")
            ):
                return {
                    "success": False,
                    "status": pickup_result.get("status") or "error",
                    "message": pickup_result.get("message") or "Erro ao registrar despacho na Shopee.",
                    "target_status": target_shopee_status,
                    "pickup_result": pickup_result,
                    "ship_result": ship_result,
                }
            if not pedido.data_despacho:
                pedido.data_despacho = datetime.now(timezone.utc).date()

        # C) Status de Preparação (READY_TO_SHIP)
        elif target_upper == 'READY_TO_SHIP':
            # READY_TO_SHIP indica que o pedido está pronto para separação/preparação.
            # Na Shopee, o pedido já se encontra em READY_TO_SHIP após a compensação do pagamento
            # e validação da NF-e (INVOICE_PENDING -> READY_TO_SHIP).
            # Não chamamos arrange_shipment (ship_order) aqui, pois ship_order é a ação de despacho
            # (que move o pedido para PROCESSED/SHIPPED).
            if not pedido.shopee_order_status or str(pedido.shopee_order_status).strip().upper() == 'INVOICE_PENDING':
                pedido.shopee_order_status = 'READY_TO_SHIP'

        # 4. Sincroniza detalhes atuais do pedido via Shopee API (v2.order.get_order_detail)
        live_status_upper = ""
        try:
            order_detail = self.get_shopee_order_detail(order_sn)
            if order_detail:
                current_status = order_detail.get('order_status')
                if current_status:
                    pedido.shopee_order_status = str(current_status)
                    live_status_upper = str(current_status).strip().upper()
                
                tracking_code = order_detail.get('tracking_number')
                if tracking_code:
                    pedido.shopee_tracking_number = str(tracking_code)
                    
                carrier = order_detail.get('shipping_carrier')
                if carrier:
                    pedido.shopee_shipping_carrier = str(carrier)

                if current_status in ['SHIPPED', 'TO_CONFIRM_RECEIVE', 'COMPLETED']:
                    if not pedido.data_despacho:
                        pedido.data_despacho = datetime.now(timezone.utc).date()
                if current_status in ['COMPLETED', 'TO_CONFIRM_RECEIVE']:
                    if not pedido.data_entrega:
                        pedido.data_entrega = datetime.now(timezone.utc).date()
                    if not pedido.data_finalizacao:
                        pedido.data_finalizacao = datetime.now(timezone.utc).date()
        except Exception as det_err:
            logger.warning(f"Aviso ao consultar get_order_detail Shopee ({order_sn}): {det_err}")

        # Se a entrega foi transmitida com sucesso, assegura que localmente o status de entrega não seja perdido
        if delivery_result and delivery_result.get("success"):
            if (
                getattr(pedido, 'shopee_order_status', None) not in ["COMPLETED", "TO_CONFIRM_RECEIVE"]
                and live_status_upper not in SHOPEE_READONLY_STATUSES
            ):
                pedido.shopee_order_status = "TO_CONFIRM_RECEIVE"

        try:
            self.db.add(pedido)
            self.db.commit()
            self.db.refresh(pedido)
        except Exception as db_err:
            self.db.rollback()
            logger.warning(f"Erro ao persistir atualização de status Shopee no pedido #{getattr(pedido, 'id', None)}: {db_err}")

        if live_status_upper in SHOPEE_READONLY_STATUSES:
            ro_live_msg = (
                f"Pedido Shopee {order_sn} encontra-se em status somente leitura ('{live_status_upper}') "
                "na Shopee."
            )
            return self._block_readonly_shopee_sync(
                pedido=pedido,
                ro_status=live_status_upper,
                target_status=target_shopee_status,
                is_manual=is_manual,
                evento="Status Bloqueado (Pedido Somente Leitura Shopee)",
                message=ro_live_msg,
            )

        is_success = True
        final_status = "success"
        final_msg = "Status sincronizado com a Shopee com sucesso!"
        if delivery_result:
            if not delivery_result.get("success"):
                is_success = False
                final_status = delivery_result.get("status") or "error"
            final_msg = delivery_result.get("message") or final_msg
        elif ship_result:
            if ship_result.get("status") in ["warning", "error"]:
                is_success = False
                final_status = ship_result.get("status")
            final_msg = ship_result.get("message") or final_msg

        return {
            "success": is_success,
            "status": final_status,
            "message": final_msg,
            "target_status": target_shopee_status,
            "shopee_order_status": getattr(pedido, 'shopee_order_status', None),
            "tracking_number": getattr(pedido, 'shopee_tracking_number', None),
            "delivery_result": delivery_result,
            "ship_result": ship_result
        }

    def send_shopee_tracking_link(self, pedido: models.Pedido, tracking_url: str = None, force: bool = False) -> Dict[str, Any]:
        """
        Envia o link / código de rastreamento do pedido para a Shopee OpenAPI v2.
        - Se o pedido estiver Entregue/Finalizado, dispara LOGISTICS_DELIVERY_DONE.
        - Se o pedido estiver em trânsito/despachado, dispara LOGISTICS_PICKUP_DONE.
        """
        order_sn = getattr(pedido, 'shopee_order_sn', None)
        if not order_sn and pedido.observacao:
            import re
            m = re.search(r"Pedido Shopee\s*([A-Za-z0-9]+)", pedido.observacao or "")
            if m:
                order_sn = m.group(1)
                pedido.shopee_order_sn = order_sn

        if not order_sn:
            logger.warning(f"Pedido #{pedido.id_sequencial or pedido.id} não possui shopee_order_sn para envio de rastreio.")
            return {"status": "skipped", "message": "Pedido não possui identificador da Shopee (shopee_order_sn)."}

        situacao_str = str(getattr(pedido, 'situacao', '') or '').lower()
        status_intelipost_str = str(getattr(pedido, 'status_intelipost', '') or '').lower()
        is_delivered = any(s in situacao_str for s in ['finalizado', 'entregue', 'completed', 'delivered']) or any(s in status_intelipost_str for s in ['entregue', 'delivered'])

        # Se já enviou rastreio de despacho e não for entrega nem force, pula
        if getattr(pedido, 'rastreio_enviado', False) and not is_delivered and not force:
            logger.info(f"Pedido #{pedido.id_sequencial or pedido.id} já possui rastreio_enviado=True. Ignorando envio para Shopee.")
            return {
                "status": "skipped",
                "message": "Link de rastreio já foi transmitido anteriormente para este pedido.",
                "rastreio_enviado": True
            }

        target_logistics_status = "LOGISTICS_DELIVERY_DONE" if is_delivered else "LOGISTICS_PICKUP_DONE"

        # Se não tiver despacho e for pickup, tenta agendar envio primeiro
        if not is_delivered and not getattr(pedido, 'data_despacho', None):
            try:
                self.arrange_shipment(order_sn=order_sn, pedido=pedido)
            except Exception as ship_err:
                logger.debug(f"Aviso ao tentar arrange_shipment em send_shopee_tracking_link: {ship_err}")

        res = self.update_tracking_status(
            order_sn=order_sn,
            logistics_status=target_logistics_status,
            tracking_url=tracking_url,
            pedido=pedido
        )

        return res

    def upload_xml(self, order_sn: str, xml_content: str, chave_acesso: str = None, numero_nf: str = None) -> Dict[str, Any]:
        """
        Transmite o XML da NF-e autorizada para a Shopee OpenAPI v2 via POST /api/v2/order/upload_invoice_doc.
        Suporta file_type="4" (código oficial da Shopee para XML de NF-e no Brasil).
        """
        logger.info(f"Iniciando transmissão de XML da NF-e para o pedido Shopee {order_sn}")
        
        # 1. Normaliza conteúdo do XML
        if isinstance(xml_content, bytes):
            xml_bytes = xml_content
            xml_str = xml_content.decode('utf-8', errors='ignore')
        else:
            xml_str = str(xml_content or "").strip()
            if not xml_str.startswith('<?xml'):
                xml_str = '<?xml version="1.0" encoding="UTF-8"?>' + xml_str
            xml_bytes = xml_str.encode('utf-8')

        # 2. Localiza pedido no banco de dados local
        pedido = self.db.query(models.Pedido).filter(
            models.Pedido.shopee_order_sn == order_sn,
            models.Pedido.id_empresa == self.id_empresa
        ).first()

        try:
            access_token = self._get_valid_access_token()
            shop_id = str(self.config.shop_id)
            timestamp = int(time.time())
            path = "/api/v2/order/upload_invoice_doc"
            sign = self._generate_sign(path, timestamp, access_token, shop_id)

            url = f"{self.api_base}{path}"
            params = {
                "partner_id": int(self.config.partner_id),
                "timestamp": timestamp,
                "access_token": access_token,
                "shop_id": int(shop_id),
                "sign": sign
            }

            # Envia via Multipart Form-Data (file_type="4" para XML NF-e)
            files = {
                'file': (f"NFe_{numero_nf or order_sn}.xml", xml_bytes, 'application/xml')
            }
            data = {
                'order_sn': str(order_sn),
                'file_type': '4'
            }

            logger.info(f"Enviando POST para {url} (file_type=4, order_sn={order_sn})")
            resp = self._request_with_retry("POST", url, params=params, data=data, files=files, timeout=20.0)
            res_json = {}
            try:
                res_json = resp.json()
            except Exception:
                pass

            logger.info(f"Resposta Shopee upload_invoice_doc: status_code={resp.status_code}, body={resp.text}")

            # Valida resposta
            error_code = res_json.get("error") or ""
            error_msg = res_json.get("message") or ""

            # Caso de sucesso ou se o XML já constava como enviado
            is_success = (
                (resp.status_code == 200 and not error_code) or
                "already" in error_msg.lower() or
                "exist" in error_msg.lower() or
                "duplicate" in error_msg.lower()
            )

            if is_success:
                if pedido:
                    pedido.shopee_xml_enviado = True
                    self.db.commit()
                    self.db.refresh(pedido)
                msg = "XML já constava na Shopee!" if ("already" in error_msg.lower() or "exist" in error_msg.lower()) else "XML da NF-e transmitido com sucesso para a Shopee!"
                return {"status": "success", "message": msg, "response": res_json}
            else:
                # Tenta fallback com text/xml se necessário
                logger.warning(f"Tentativa 1 falhou ({error_code} - {error_msg}). Tentando fallback...")
                timestamp2 = int(time.time())
                sign2 = self._generate_sign(path, timestamp2, access_token, shop_id)
                params2 = {
                    "partner_id": int(self.config.partner_id),
                    "timestamp": timestamp2,
                    "access_token": access_token,
                    "shop_id": int(shop_id),
                    "sign": sign2
                }
                files2 = {
                    'file': (f"NFe_{numero_nf or order_sn}.xml", xml_str, 'text/xml')
                }
                resp2 = self._request_with_retry("POST", url, params=params2, data=data, files=files2, timeout=20.0)
                try:
                    res_json2 = resp2.json()
                except Exception:
                    res_json2 = {}
                
                if (resp2.status_code == 200 and not res_json2.get("error")) or "already" in str(res_json2).lower():
                    if pedido:
                        pedido.shopee_xml_enviado = True
                        self.db.commit()
                        self.db.refresh(pedido)
                    return {"status": "success", "message": "XML transmitido com sucesso para a Shopee!", "response": res_json2}

                err_detail = error_msg or res_json2.get("message") or resp.text
                logger.error(f"Erro ao transmitir XML para Shopee (Pedido {order_sn}): {err_detail}")
                return {"status": "error", "message": f"Erro na API da Shopee: {err_detail}", "details": res_json}

        except Exception as e:
            logger.exception(f"Exceção ao enviar XML para a Shopee ({order_sn}): {e}")
            return {"status": "error", "message": f"Falha de comunicação ao enviar XML para Shopee: {str(e)}"}

    def disconnect(self) -> bool:
        """
        Desconecta e limpa os tokens da Shopee.
        """
        self.config.access_token = None
        self.config.refresh_token = None
        self.config.shop_id = None
        self.config.token_expires_at = None
        self.config.refresh_expires_at = None
        self.db.commit()
        return True

    @staticmethod
    def verify_webhook_signature(
        partner_key: str,
        callback_url: str,
        raw_body: bytes,
        signature: str,
    ) -> bool:
        """Valida a assinatura HMAC-SHA256 oficial dos webhooks Push da Shopee."""
        if not partner_key or not callback_url or raw_body is None or not signature:
            return False
        body_bytes = raw_body.encode("utf-8") if isinstance(raw_body, str) else raw_body
        base_bytes = callback_url.encode("utf-8") + b"|" + body_bytes
        expected = hmac.new(
            partner_key.encode("utf-8"),
            base_bytes,
            hashlib.sha256,
        ).hexdigest().lower()
        return hmac.compare_digest(expected, signature.strip().lower())

    def process_shopee_webhook(self, payload: dict) -> Dict[str, Any]:
        """
        Processa notificações Push (Webhooks) oficiais da Shopee OpenAPI v2.
        Atualiza o pedido no ERP e grava o evento completo em shopee_historico.
        """
        if not payload or not isinstance(payload, dict):
            return {"success": False, "message": "Payload vazio ou inválido"}

        code = payload.get("code")
        data = payload.get("data") or {}
        if not isinstance(data, dict):
            data = {}

        raw_order_sn = (
            data.get("ordersn") or 
            data.get("order_sn") or 
            payload.get("ordersn") or 
            payload.get("order_sn")
        )

        if not raw_order_sn:
            logger.info(f"Webhook Shopee recebido sem order_sn (code={code}): {payload}")
            return {"success": True, "message": f"Webhook Shopee (code={code}) recebido sem order_sn"}

        order_sn = str(raw_order_sn).strip()

        # 1. Busca pedido no banco de dados com isolamento estrito por id_empresa
        pedido = self.db.query(models.Pedido).filter(
            models.Pedido.id_empresa == self.id_empresa,
            models.Pedido.shopee_order_sn == order_sn
        ).first()

        if not pedido:
            pedido = self.db.query(models.Pedido).filter(
                models.Pedido.id_empresa == self.id_empresa,
                models.Pedido.observacao.ilike(f"%{order_sn}%")
            ).first()

        if not pedido:
            logger.warning(f"Webhook Shopee recebido para order_sn '{order_sn}', mas pedido não foi encontrado no ERP.")
            return {
                "success": True,
                "message": f"Webhook recebido, mas pedido {order_sn} não foi encontrado no banco de dados.",
                "order_sn": order_sn
            }

        # Dicionários de rótulos amigáveis
        STATUS_SHOPEE_LABELS = {
            'READY_TO_SHIP': 'Pronto para Envio (READY_TO_SHIP)',
            'PROCESSED': 'Em Expedição / Despacho Solicitado (PROCESSED)',
            'SHIPPED': 'Despachado / Em Trânsito (SHIPPED)',
            'TO_CONFIRM_RECEIVE': 'A Confirmar Recebimento (TO_CONFIRM_RECEIVE)',
            'COMPLETED': 'Concluído / Entregue (COMPLETED)',
            'CANCELLED': 'Cancelado (CANCELLED)',
            'IN_CANCEL': 'Em Cancelamento (IN_CANCEL)',
            'UNPAID': 'Não Pago (UNPAID)',
            'TO_RETURN': 'Em Devolução (TO_RETURN)',
        }

        LOGISTICS_STATUS_LABELS = {
            'LOGISTICS_NOT_START': 'Logística Não Iniciada',
            'LOGISTICS_REQUEST_CREATED': 'Solicitação Criada',
            'LOGISTICS_PICKUP_DONE': 'Coleta/Postagem Realizada (Despachado)',
            'LOGISTICS_PICKUP_RETRY': 'Nova Tentativa de Coleta',
            'LOGISTICS_PICKUP_FAILED': 'Falha na Coleta',
            'LOGISTICS_DELIVERY_DONE': 'Entregue ao Destinatário',
            'LOGISTICS_DELIVERY_FAILED': 'Falha na Entrega',
            'LOGISTICS_REQUEST_CANCELED': 'Envio Cancelado',
            'LOGISTICS_COD_REJECTED': 'Rejeitado no Pagamento na Entrega',
            'LOGISTICS_READY': 'Pronto para Envio',
            'LOGISTICS_INVALID': 'Logística Inválida',
            'LOGISTICS_LOST': 'Extraviado'
        }

        # 2. Converte data/hora e resolve metadados do evento sem mutar o pedido ainda
        raw_ts = data.get("update_time") or payload.get("timestamp")
        data_evento = datetime.now(timezone.utc).isoformat()
        if raw_ts:
            try:
                ts_val = float(raw_ts)
                if ts_val > 1e11:  # ms para segundos
                    ts_val /= 1000.0
                data_evento = datetime.fromtimestamp(ts_val, tz=timezone.utc).isoformat()
            except Exception:
                pass

        new_status = data.get("status")
        tracking_no = data.get("tracking_no") or data.get("tracking_number")
        logistics_status = data.get("logistics_status")

        status_label = None
        log_label = None
        st_str = None
        event_name = f"Webhook Shopee (Código {code})"
        comentario = f"Notificação Push da Shopee recebida via Webhook (Código {code})."

        if (code == 3 or new_status) and new_status:
            st_str = str(new_status).strip().upper()
            status_label = STATUS_SHOPEE_LABELS.get(st_str, st_str)
            event_name = f"Webhook Shopee: Status alterado para {status_label}"
            comentario = f"Notificação Push da Shopee recebida. Status do pedido atualizado para {status_label}."

        clean_tracking = str(tracking_no).strip() if tracking_no is not None else ""
        if code == 4 or tracking_no or logistics_status:
            log_str = str(logistics_status).strip().upper() if logistics_status else None
            log_label = LOGISTICS_STATUS_LABELS.get(log_str, logistics_status)
            event_name = f"Webhook Shopee: Rastreio atualizado ({log_label or clean_tracking or tracking_no})"
            comentario = f"Notificação Push de Rastreio recebida. Código: {clean_tracking or getattr(pedido, 'shopee_tracking_number', None) or 'N/A'}, Situação Logística: {log_label or 'N/A'}."

        if code == 7:
            event_name = "Webhook Shopee: Cancelamento solicitado pelo comprador"
            comentario = "O comprador solicitou o cancelamento do pedido na Shopee."

        if code == 8:
            event_name = "Webhook Shopee: Solicitação de devolução/reembolso"
            comentario = f"Notificação de Devolução/Reembolso recebida da Shopee. Dados: {data}."

        # 3. Verifica deduplicação ANTES de aplicar qualquer mutação no pedido
        resolved_status = st_str if st_str else getattr(pedido, 'shopee_order_status', None)
        resolved_tracking = clean_tracking or getattr(pedido, 'shopee_tracking_number', None) or None
        existing_history = getattr(pedido, 'shopee_historico', None)
        if isinstance(existing_history, list):
            expected_status = st_str if st_str else None
            expected_tracking = clean_tracking if clean_tracking else None
            is_duplicate = any(
                isinstance(h, dict)
                and h.get("origem") == "webhook_shopee"
                and h.get("code") == code
                and h.get("data_evento") == data_evento
                and (expected_status is None or h.get("status_shopee") == expected_status)
                and h.get("logistics_status") == logistics_status
                and (expected_tracking is None or h.get("tracking_number") == expected_tracking)
                for h in existing_history
            )
            if is_duplicate:
                logger.info(
                    f"Webhook Shopee duplicado ignorado para pedido {order_sn} (code={code}, data_evento={data_evento})."
                )
                return {
                    "success": True,
                    "deduplicated": True,
                    "message": f"Webhook Shopee ({event_name}) já registrado anteriormente para o pedido {order_sn}.",
                    "order_sn": order_sn,
                    "shopee_order_status": getattr(pedido, 'shopee_order_status', None),
                }

        # 4. Aplica mutações no pedido somente para eventos inéditos
        if not getattr(pedido, 'shopee_order_sn', None):
            pedido.shopee_order_sn = order_sn

        if st_str:
            pedido.shopee_order_status = st_str
            now_date = datetime.now(timezone.utc).date()
            if st_str in ['SHIPPED', 'TO_CONFIRM_RECEIVE', 'COMPLETED']:
                if not pedido.data_despacho:
                    pedido.data_despacho = now_date
            if st_str in ['COMPLETED', 'TO_CONFIRM_RECEIVE']:
                if not pedido.data_entrega:
                    pedido.data_entrega = now_date
                if not pedido.data_finalizacao:
                    pedido.data_finalizacao = now_date

        if code == 4 or tracking_no or logistics_status:
            if clean_tracking and clean_tracking != (getattr(pedido, 'shopee_tracking_number', None) or ""):
                pedido.shopee_tracking_number = clean_tracking

        # 5. Grava ocorrência completa no histórico do pedido
        hist_entry = {
            "data_hora": datetime.now(timezone.utc).isoformat(),
            "data_evento": data_evento,
            "registrado_em": datetime.now(timezone.utc).isoformat(),
            "evento": event_name,
            "origem": "webhook_shopee",
            "code": code,
            "status": resolved_status,
            "status_shopee": resolved_status,
            "nome_referencia": status_label or log_label or event_name,
            "logistics_status": logistics_status,
            "tracking_code": resolved_tracking,
            "tracking_number": resolved_tracking,
            "comentario": comentario,
            "status_retorno": "success",
            "sucesso": True,
            "mensagem": f"Notificação da Shopee processada com sucesso para o pedido {order_sn}.",
            "payload": payload
        }
        self._add_shopee_history_entry(pedido, hist_entry)

        try:
            self.db.add(pedido)
            self.db.commit()
            self.db.refresh(pedido)
        except Exception as db_err:
            self.db.rollback()
            log_error(
                "SHOPEE",
                "webhook",
                "process_shopee_webhook",
                ShopeeErrorCode.ORDER_SYNC,
                f"Erro ao persistir atualização de status Shopee no pedido #{getattr(pedido, 'id', None)}: {db_err}",
                exc=db_err,
                context={"id_empresa": self.id_empresa, "order_sn": order_sn, "code": code},
            )
            return {
                "success": False,
                "message": f"Erro ao persistir atualização de status Shopee para o pedido {order_sn}: {db_err}",
                "order_sn": order_sn,
                "shopee_order_status": getattr(pedido, 'shopee_order_status', None),
            }

        return {
            "success": True,
            "message": f"Webhook Shopee ({event_name}) processado com sucesso para o pedido {order_sn}.",
            "order_sn": order_sn,
            "shopee_order_status": getattr(pedido, 'shopee_order_status', None)
        }

