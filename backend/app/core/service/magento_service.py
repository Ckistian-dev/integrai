import requests
import logging
import json
import re
import time
import unicodedata
from typing import Dict, Any, Optional
from datetime import datetime, timedelta
from sqlalchemy.orm import Session
from sqlalchemy import or_
from fastapi import HTTPException
from requests_oauthlib import OAuth1
from oauthlib.oauth1 import SIGNATURE_HMAC_SHA256
from app.core.db import models
from app.core.db.models import (
    CadastroTipoPessoaEnum, CadastroTipoCadastroEnum, CadastroIndicadorIEEnum,
    PedidoModalidadeFreteEnum, FiscalPagamentoEnum
)

from app.core.logger import log_info, log_error, log_warning
from app.core.error_codes import MagentoErrorCode, LogStatus

logger = logging.getLogger(__name__)

# Cache em memória para os pedidos do Magento por empresa: { id_empresa: { "timestamp": float, "raw_orders": list } }
_MAGENTO_ORDERS_CACHE: Dict[int, Dict[str, Any]] = {}
_MAGENTO_CACHE_TTL = 60.0  # 60 segundos de cache para navegação instantânea entre páginas, filtros e ordenações

class MagentoService:
    def __init__(self, db: Session, id_empresa: int):
        self.db = db
        self.id_empresa = id_empresa
        
        # Carrega configurações
        self.config = self.db.query(models.MagentoConfiguracao).filter(
            models.MagentoConfiguracao.id_empresa == self.id_empresa
        ).first()

        if not self.config:
            raise HTTPException(status_code=400, detail="Configuração Magento não encontrada.")
            
        # Normaliza a URL base (garante que não tenha barra no final e inclui o protocolo se faltar)
        self.base_url = self.config.base_url.rstrip('/')
        if not self.base_url.startswith('http'):
            self.base_url = f"https://{self.base_url}"
            
        self.api_base = f"{self.base_url}/rest/{self.config.store_view_code}/V1"

    @classmethod
    def clear_cache(cls, id_empresa: Optional[int] = None):
        """Limpa o cache em memória para uma empresa específica ou para todas."""
        if id_empresa is not None:
            _MAGENTO_ORDERS_CACHE.pop(id_empresa, None)
            logger.info(f"Cache de pedidos Magento limpo para empresa {id_empresa}")
        else:
            _MAGENTO_ORDERS_CACHE.clear()
            logger.info("Todo o cache de pedidos Magento foi limpo.")

    def _get_auth(self):
        """
        Retorna o objeto de autenticação OAuth 1.0 com HMAC-SHA256.
        """
        # Validação de segurança
        if not all([
            self.config.consumer_key, 
            self.config.consumer_secret, 
            self.config.access_token, 
            self.config.token_secret
        ]):
            logger.error(f"Credenciais OAuth incompletas para empresa {self.id_empresa}.")
            raise HTTPException(
                status_code=500, 
                detail="Configuração de integração incompleta (Chaves OAuth faltando)."
            )

        return OAuth1(
            self.config.consumer_key,
            client_secret=self.config.consumer_secret,
            resource_owner_key=self.config.access_token,
            resource_owner_secret=self.config.token_secret,
            signature_method=SIGNATURE_HMAC_SHA256
        )

    @staticmethod
    def _normalize_text(text: Any) -> str:
        """Remove acentos, normaliza pontuação para espaços e converte para minúsculas."""
        if not text:
            return ""
        nfd = unicodedata.normalize("NFD", str(text))
        sem_acento = "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
        limpo = re.sub(r"[^a-z0-9]+", " ", sem_acento.lower())
        return " ".join(limpo.split())

    def _map_payment_method(self, method_str: str) -> tuple:
        """Mapeia método de pagamento do Magento para FiscalPagamentoEnum do ERP."""
        if not method_str:
            return FiscalPagamentoEnum.outros, "Outros"

        norm = self._normalize_text(method_str)
        tokens = set(norm.split())

        if "pix" in tokens or "pix" in norm:
            return FiscalPagamentoEnum.pix, "PIX"
        if any(term in norm for term in ["credito loja", "storecredit", "store credit"]):
            return FiscalPagamentoEnum.credito_loja, "CRÉDITO LOJA"
        if "vale alimentacao" in norm:
            return FiscalPagamentoEnum.vale_alimentacao, "VALE ALIMENTAÇÃO"
        if "vale refeicao" in norm:
            return FiscalPagamentoEnum.vale_refeicao, "VALE REFEIÇÃO"
        if any(term in norm for term in ["vale presente", "giftcard", "gift card"]):
            return FiscalPagamentoEnum.vale_presente, "VALE PRESENTE"
        if "vale combustivel" in norm:
            return FiscalPagamentoEnum.vale_combustivel, "VALE COMBUSTÍVEL"
        if "debito em conta" in norm:
            return FiscalPagamentoEnum.debito_em_conta, "DÉBITO EM CONTA"
        if any(d in norm for d in ["debit", "debito"]):
            return FiscalPagamentoEnum.cartao_debito, "CARTÃO DÉBITO"
        if any(c in norm for c in ["credit", "credito", "cartao", "card"]) or "cc" in tokens:
            return FiscalPagamentoEnum.cartao_credito, "CARTÃO DE CRÉDITO"
        if any(b in norm for b in ["boleto", "ticket"]):
            return FiscalPagamentoEnum.boleto_bancario, "BOLETO BANCÁRIO"
        if any(t in norm for t in ["banktransfer", "transferencia", "deposito"]):
            return FiscalPagamentoEnum.deposito_bancario, "DEPÓSITO BANCÁRIO"
        if any(m in norm for m in ["cashondelivery", "dinheiro"]) or "cash" in tokens:
            return FiscalPagamentoEnum.dinheiro, "DINHEIRO"
        if any(q in norm for q in ["checkmo", "cheque"]):
            return FiscalPagamentoEnum.cheque, "CHEQUE"
        if any(s in norm for s in ["sem pagamento"]) or "free" in tokens:
            return FiscalPagamentoEnum.sem_pagamento, "SEM PAGAMENTO"
        if "duplicata" in norm:
            return FiscalPagamentoEnum.duplicata_mercantil, "DUPLICATA MERCANTIL"

        return FiscalPagamentoEnum.outros, str(method_str).replace('_', ' ').strip().title()

    def _collect_payment_candidates(self, order_data: dict) -> list:
        """Coleta textos candidatos de pagamento em method, additional_information e extension_attributes."""
        payment_info = order_data.get('payment') or {}
        candidates = []

        raw_method = payment_info.get('method')
        if raw_method:
            candidates.append(str(raw_method).strip())

        add_info = payment_info.get('additional_information')
        if isinstance(add_info, list):
            for entry in add_info:
                if entry and not isinstance(entry, (dict, list)):
                    candidates.append(str(entry).strip())
                elif isinstance(entry, dict):
                    for v in entry.values():
                        if v and not isinstance(v, (dict, list)):
                            candidates.append(str(v).strip())
        elif isinstance(add_info, dict):
            for v in add_info.values():
                if v and not isinstance(v, (dict, list)):
                    candidates.append(str(v).strip())
        elif isinstance(add_info, str) and add_info.strip():
            candidates.append(add_info.strip())

        ext_attrs = order_data.get('extension_attributes') or {}
        ext_pay_info = ext_attrs.get('payment_additional_info')
        if isinstance(ext_pay_info, list):
            for item in ext_pay_info:
                if isinstance(item, dict) and item.get('value'):
                    candidates.append(str(item['value']).strip())

        if payment_info.get('cc_type') or payment_info.get('cc_last4'):
            candidates.append("credit_card")

        return candidates

    def _extract_payment_method(self, order_data: dict) -> tuple:
        """Resolve a forma de pagamento considerando gateway, additional_information e extension_attributes."""
        candidates = self._collect_payment_candidates(order_data)
        fallback = None

        for candidate in candidates:
            mapped_enum, mapped_desc = self._map_payment_method(candidate)
            if mapped_enum != FiscalPagamentoEnum.outros:
                return mapped_enum, mapped_desc
            if fallback is None and mapped_desc:
                fallback = (mapped_enum, mapped_desc)

        if fallback:
            return fallback
        return FiscalPagamentoEnum.outros, "Outros"

    def _extract_field_value(self, order, field):
        """Helper para extrair valor do pedido para filtragem, tratando campos virtuais"""
        if field == 'payment_method':
            return order.get('payment', {}).get('method')
        elif field == 'customer_name':
            first = order.get('customer_firstname') or order.get('billing_address', {}).get('firstname', '')
            last = order.get('customer_lastname') or order.get('billing_address', {}).get('lastname', '')
            return f"{first} {last}".strip()
        elif field == 'ja_importado':
            return str(order.get('ja_importado', False)).lower()
        return order.get(field)

    def list_orders(self, limit=10, offset=0, filters=None, force_refresh=False):
        """
        Lista pedidos do Magento usando SearchCriteria com cache inteligente.
        """
        logger.info(f"Listando pedidos Magento para empresa {self.id_empresa} (limit={limit}, offset={offset}, force_refresh={force_refresh})")
        
        cached_entry = _MAGENTO_ORDERS_CACHE.get(self.id_empresa)
        now_ts = time.time()
        
        # Se temos cache fresco e não foi solicitado force_refresh, usa o cache
        if not force_refresh and cached_entry and (now_ts - cached_entry.get("timestamp", 0)) < _MAGENTO_CACHE_TTL:
            logger.debug(f"Utilizando cache em memória para pedidos Magento da empresa {self.id_empresa}")
            raw_orders = cached_entry.get("raw_orders", [])
        else:
            # Busca do servidor Magento
            page_size = 100
            current_page = 1

            url = f"{self.api_base}/orders"
            params = {
                "searchCriteria[pageSize]": page_size,
                "searchCriteria[currentPage]": current_page,
                "searchCriteria[sortOrders][0][field]": "created_at",
                "searchCriteria[sortOrders][0][direction]": "DESC",
                "searchCriteria[filter_groups][0][filters][0][field]": "status",
                "searchCriteria[filter_groups][0][filters][0][value]": "processing,complete,em_producao",
                "searchCriteria[filter_groups][0][filters][0][condition_type]": "in"
            }

            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                "Accept": "application/json",
                "Content-Type": "application/json"
            }

            session = requests.Session()
            try:
                logger.debug(f"Enviando requisição GET para {url} com params: {params}")
                resp = session.get(url, auth=self._get_auth(), params=params, headers=headers, timeout=25.0)
                if resp.status_code == 401:
                    logger.error(f"Erro de autenticação no Magento para empresa {self.id_empresa}: Token inválido.")
                    raise HTTPException(status_code=401, detail="Token de acesso Magento inválido.")
                resp.raise_for_status()
                data = resp.json()
            except requests.RequestException as e:
                logger.error(f"Erro de conexão Magento para empresa {self.id_empresa}: {str(e)}")
                raise HTTPException(status_code=400, detail=f"Erro na comunicação com Magento: {str(e)}")
            finally:
                session.close()

            raw_orders = data.get('items', [])
            _MAGENTO_ORDERS_CACHE[self.id_empresa] = {
                "timestamp": now_ts,
                "raw_orders": raw_orders
            }

        # Cria cópia para processamento de filtros sem alterar o cache bruto
        orders = [dict(o) for o in raw_orders]

        # --- PRE-PROCESSAMENTO: Verificar status de importação em LOTE (Batch Query) ---
        magento_ids = [str(order.get('entity_id')) for order in orders if order.get('entity_id')]
        imported_set = set()
        if magento_ids:
            from sqlalchemy import or_
            obs_conditions = [models.Pedido.observacao.contains(f"ID Magento: {mid}") for mid in magento_ids]
            existing_pedidos = self.db.query(models.Pedido.observacao).filter(
                models.Pedido.id_empresa == self.id_empresa,
                models.Pedido.situacao != 'cancelado',
                or_(*obs_conditions)
            ).all()
            for p in existing_pedidos:
                if p.observacao:
                    for mid in magento_ids:
                        if f"ID Magento: {mid}" in p.observacao:
                            imported_set.add(mid)

        for order in orders:
            mid = str(order.get('entity_id'))
            order['ja_importado'] = mid in imported_set

        # --- FILTRAGEM GLOBAL POR CONFIGURAÇÃO (NOVO) ---
        if self.config.payment_method_contains:
            term = self.config.payment_method_contains.lower()
            orders = [
                o for o in orders 
                if term in str(o.get('payment', {}).get('method', '')).lower()
            ]

        # --- GERAÇÃO DINÂMICA DE FILTROS ---
        # Extraímos os valores únicos presentes no lote de 200 pedidos para popular o filtro
        unique_statuses = sorted(list(set(o.get('status') for o in orders if o.get('status'))))
        
        pm_map = {} # value -> label
        for o in orders:
            pm_code = o.get('payment', {}).get('method')
            if pm_code:
                # Tenta capitalizar ou formatar o nome do método
                label = pm_code.replace('_', ' ').title()
                pm_map[pm_code] = label
        
        dynamic_filters = [
            {
                "label": "Status", 
                "value": "status", 
                "type": "multiselect", 
                "options": [{"label": s.replace('_', ' ').title(), "value": s} for s in unique_statuses]
            },
            {
                "label": "Método de Pagamento", 
                "value": "payment_method", 
                "type": "multiselect", 
                "options": [{"label": v, "value": k} for k, v in pm_map.items()]
            },
            {
                "label": "Importado", 
                "value": "ja_importado", 
                "type": "multiselect", 
                "options": [{"label": "Importado", "value": "true"}, {"label": "Não Importado", "value": "false"}]
            }
        ]

        # --- FILTRAGEM LOCAL (Evita erro 500 por URL muito longa no Magento) ---
        # Prioriza filtros passados via argumento (do Modal Novo), senão usa os da config (Legado)
        active_filters = []
        # CORREÇÃO: Verifica se filters não é None (pode ser lista vazia [], que deve sobrepor o default)
        if filters is not None:
            # Se vier como string JSON (do endpoint generic), faz parse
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
                    operator = filtro.get('operator', 'equals') # Default para legado
                    value = filtro.get('value', '')
                    
                    order_val_raw = self._extract_field_value(order, field)
                    item_val = str(order_val_raw or "").lower()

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
        
        # Paginação manual no resultado filtrado
        orders = orders[offset : offset + limit]

        formatted_items = []
        for order in orders:
            # Verifica duplicidade via observação
            magento_id = order.get('entity_id')
            increment_id = order.get('increment_id')

            # Formata nome do cliente
            cust_first = order.get('customer_firstname') or order.get('billing_address', {}).get('firstname', '')
            cust_last = order.get('customer_lastname') or order.get('billing_address', {}).get('lastname', '')
            
            payment = order.get('payment', {})
            payment_method = payment.get('method')

            # Captura desconto do pedido (no Magento pode vir negativo ou positivo)
            desconto_val = abs(float(order.get('discount_amount') or order.get('base_discount_amount') or 0.0))

            # Copia todos os dados originais do pedido para incluir todas as colunas da API
            item_data = order.copy()
            
            # Adiciona/Sobrescreve com campos calculados/formatados essenciais
            item_data.update({
                "entity_id": magento_id,
                "increment_id": increment_id,
                "payment_method": payment_method,
                "customer_name": f"{cust_first} {cust_last}",
                "items_count": len(order.get('items', [])),
                "desconto": round(desconto_val, 2),
                "discount_amount": round(desconto_val, 2),
                "ja_importado": order.get('ja_importado', False)
            })
            
            formatted_items.append(item_data)

        return {
            "items": formatted_items,
            "total_count": total_count,
            "extra": {"available_filters": dynamic_filters}
        }

    def _calculate_delivery_date(self, shipping_description: str, created_at_str: str) -> datetime.date:
        """Calcula data de entrega estimada baseada na descrição do frete (Considerando dias úteis)"""
        days = 0
        if shipping_description:
            # Procura por "X dias" ou "X dia"
            match = re.search(r'(\d+)\s*dia', shipping_description, re.IGNORECASE)
            if match:
                days = int(match.group(1))
        
        base_date = datetime.now()
        if created_at_str:
            try:
                base_date = datetime.strptime(created_at_str, "%Y-%m-%d %H:%M:%S")
            except:
                pass
        
        # Adiciona dias úteis
        current_date = base_date
        while days > 0:
            current_date += timedelta(days=1)
            if current_date.weekday() < 5: # 0-4 = Segunda a Sexta
                days -= 1
                
        return current_date.date()

    _CARRIER_STOPWORDS = {
        "frete", "opcoes", "opcao", "selecione", "tabela", "entrega", "envio",
        "normal", "standard", "express", "expresso", "economico", "economica",
        "rodoviario", "rodoviaria", "package", "com", "media", "dias", "dia",
        "uteis", "util", "gratis", "fixo", "padrao", "melhor", "frenet",
        "intelipost", "transportes", "transporte", "transportadora", "logistica",
        "encomendas", "cargas", "ltda", "eireli", "me", "epp", "sa", "de", "da", "do", "e", "em"
    }

    def _extract_carrier_label(self, shipping_description: Optional[str]) -> str:
        """Remove prefixos comuns de módulos de frete do Magento e extrai o nome principal."""
        if not shipping_description:
            return ""
        clean = str(shipping_description).strip()
        clean = re.sub(
            r"^(?:op[çc][õo]es de frete|selecione o frete|tabela de frete|frete|envio)\s*-\s*",
            "",
            clean,
            flags=re.IGNORECASE
        )
        parts = [p.strip() for p in clean.split(" - ") if p.strip()]
        return parts[0] if parts else clean

    def _significant_tokens(self, text: str) -> set:
        """Extrai tokens significativos para comparação entre descrição do Magento e cadastro do ERP."""
        norm = self._normalize_text(text)
        return {
            t for t in norm.split()
            if len(t) >= 3 and not t.isdigit() and t not in self._CARRIER_STOPWORDS
        }

    def _find_carrier(self, shipping_description: Optional[str], shipping_method: Optional[str] = None) -> Optional[models.Cadastro]:
        """Busca transportadora ativa do ERP por descrição de frete ou shipping_method do Magento."""
        if not shipping_description and not shipping_method:
            return None

        clean_desc = str(shipping_description or "").strip()
        clean_desc = re.sub(
            r"^(?:op[çc][õo]es de frete|selecione o frete|tabela de frete|frete|envio)\s*-\s*",
            "",
            clean_desc,
            flags=re.IGNORECASE
        )
        carrier_name = self._extract_carrier_label(shipping_description)

        carriers = self.db.query(models.Cadastro).filter(
            models.Cadastro.tipo_cadastro == CadastroTipoCadastroEnum.transportadora,
            models.Cadastro.id_empresa == self.id_empresa,
            models.Cadastro.situacao == True
        ).all()

        if not carriers:
            return None

        carrier_norm = self._normalize_text(carrier_name)
        desc_norm = self._normalize_text(clean_desc)
        method_norm = self._normalize_text(shipping_method or "")
        combined_norm = f"{desc_norm} {method_norm}".strip()
        combined_tokens = set(combined_norm.split())

        # 1. Substring normalizada direta em nome_razao ou fantasia (somente termos não genéricos)
        if carrier_norm and carrier_norm not in self._CARRIER_STOPWORDS and len(carrier_norm) >= 3:
            for c in carriers:
                for field_val in (c.fantasia, c.nome_razao):
                    f_norm = self._normalize_text(field_val)
                    if f_norm and (carrier_norm in f_norm or f_norm in desc_norm):
                        return c

        # 2. Aliases conhecidos (ex: SEDEX / PAC / Mini Envios -> Correios)
        if combined_tokens & {"sedex", "pac", "correios"} or "mini envios" in combined_norm:
            for c in carriers:
                for field_val in (c.fantasia, c.nome_razao):
                    f_norm = self._normalize_text(field_val)
                    if "correios" in f_norm or "ect" in f_norm.split():
                        return c

        # 3. Correspondência por tokens significativos (descrição principal primeiro, depois shipping_method)
        for source_text in (carrier_name, clean_desc, shipping_method or ""):
            sig_tokens = self._significant_tokens(source_text)
            if not sig_tokens:
                continue
            best_carrier = None
            best_score = 0
            for c in carriers:
                c_tokens = self._significant_tokens(c.fantasia or "") | self._significant_tokens(c.nome_razao or "")
                overlap = len(sig_tokens & c_tokens)
                if overlap > best_score:
                    best_score = overlap
                    best_carrier = c
            if best_carrier and best_score > 0:
                return best_carrier

        return None

    def import_order(self, magento_entity_id: int):
        """Importa um pedido específico pelo entity_id"""
        logger.info(f"Iniciando importação do pedido Magento {magento_entity_id} para empresa {self.id_empresa}")
        
        # 1. Busca detalhes completos do pedido
        url = f"{self.api_base}/orders/{magento_entity_id}"
        
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept": "application/json",
            "Content-Type": "application/json"
        }

        logger.debug(f"Enviando requisição GET para {url}")
        resp = requests.get(url, auth=self._get_auth(), headers=headers, timeout=30.0)
        logger.debug(f"Resposta Magento (import_order): Status {resp.status_code} - Body: {resp.text}")
        if resp.status_code != 200:
            logger.error(f"Erro ao buscar pedido {magento_entity_id} no Magento: {resp.status_code} - {resp.text}")
            raise HTTPException(status_code=400, detail="Erro ao buscar pedido no Magento.")
        order_data = resp.json()

        # Verifica duplicidade novamente para segurança
        search_str = f"ID Magento: {magento_entity_id}"
        exists = self.db.query(models.Pedido).filter(
            models.Pedido.observacao.contains(search_str),
            models.Pedido.id_empresa == self.id_empresa,
            models.Pedido.situacao != 'cancelado'
        ).first()
        if exists:
            logger.info(f"Pedido Magento {magento_entity_id} já foi importado anteriormente para empresa {self.id_empresa}")
            raise HTTPException(status_code=409, detail=f"Pedido {order_data.get('increment_id')} já importado.")

        # 2. Busca ou Cria Cliente
        cliente_erp = self._find_or_create_customer(order_data)

        # 3. Processa Itens
        itens_erp = []
        total_calculado = 0
        total_ipi_global = 0
        produtos_criados = []
        
        logger.debug(f"Processando {len(order_data.get('items', []))} itens do pedido Magento")
        for item in order_data.get('items', []):
            # Magento retorna itens pai (Configurable) e filhos (Simple). 
            # Geralmente importamos o pai ou filho dependendo da lógica.
            # Aqui vamos ignorar itens filhos se o pai já estiver na lista para evitar duplicidade de valor,
            # OU ignorar o pai se quisermos controle de estoque do filho.
            # Lógica simples: Se tem parent_item_id, é um filho.
            
            # Se for um item filho (componente de um configurável), pegamos o preço do pai geralmente.
            # Simplificação: Importar itens que não tem parent_item_id ou tratar tipo 'simple'
            
            # CORREÇÃO: Ignora itens filhos (que possuem parent_item_id) para evitar duplicidade de linhas
            if item.get('parent_item_id'):
                continue
            
            # SKU
            sku = item.get('sku')
            
            # Busca Produto no ERP
            logger.debug(f"Buscando produto com SKU '{sku}' no ERP")
            produto = self.db.query(models.Produto).filter(
                models.Produto.sku == sku,
                models.Produto.id_empresa == self.id_empresa
            ).first()

            if not produto:
                logger.info(f"SKU '{sku}' não encontrado. Criando produto automaticamente para empresa {self.id_empresa}")
                produto = models.Produto(
                    id_empresa=self.id_empresa,
                    sku=sku,
                    descricao=item.get('name', 'Produto Importado')[:255],
                    unidade=models.ProdutoUnidadeEnum.un,
                    tipo_produto=models.ProdutoTipoEnum.mercadoria_revenda,
                    origem=models.ProdutoOrigemEnum.nacional,
                    preco=float(item.get('price', 0)),
                    custo=0,
                    peso=float(item.get('weight', 0)),
                    situacao=True
                )
                self.db.add(produto)
                self.db.commit()
                self.db.refresh(produto)
                produtos_criados.append(sku)

            qtd = int(float(item.get('qty_ordered', 0)))
            preco = float(item.get('price', 0)) 
            
            # Desconto específico do item (Magento armazena em discount_amount/base_discount_amount)
            item_desconto = abs(float(item.get('discount_amount') or item.get('base_discount_amount') or 0.0))
            item_desconto = round(item_desconto, 2)
            
            # --- Lógica de IPI e Totais Detalhados (IPI automático desativado na importação) ---
            ipi_aliquota = 0.0
            subtotal = round(qtd * preco, 2)
            valor_ipi = 0.0
            total_com_ipi = subtotal
            total_ipi_global = 0.0

            itens_erp.append({
                "id_produto": produto.id_sequencial,
                "sku": produto.sku,
                "descricao": produto.descricao,
                "gtin": produto.gtin or "SEM GTIN",
                "ncm": produto.ncm,
                "unidade": produto.unidade.value if hasattr(produto.unidade, 'value') else str(produto.unidade),
                "quantidade": qtd,
                "valor_unitario": preco,
                "desconto": item_desconto,
                "subtotal": subtotal,
                "peso_unitario": float(produto.peso or 0),
                "ipi_aliquota": ipi_aliquota,
                "valor_ipi": valor_ipi,
                "total_com_ipi": total_com_ipi
            })
            total_calculado += qtd * preco

        logger.debug(f"Total calculado dos itens: {total_calculado}")
        
        # --- Extrair Endereço de Entrega (Shipping) e shipping_method ---
        shipping_address = {}
        shipping_method_raw = order_data.get('shipping_method') or ''
        extension_attributes = order_data.get('extension_attributes') or {}
        shipping_assignments = extension_attributes.get('shipping_assignments', [])
        if shipping_assignments:
            first_shipping = shipping_assignments[0].get('shipping') or {}
            shipping_address = first_shipping.get('address') or {}
            if not shipping_method_raw:
                shipping_method_raw = first_shipping.get('method') or ''
        if not shipping_address:
            shipping_address = order_data.get('billing_address', {}) # Fallback

        # --- Extração de Frete e Transportadora ---
        shipping_amount = float(order_data.get('base_shipping_amount') or order_data.get('shipping_amount') or 0.0)
        shipping_desc = order_data.get('shipping_description', '')
        payment_info = order_data.get('payment') or {}

        log_info(
            "MAGENTO",
            "magento_service",
            "import_order",
            LogStatus.PROCESSING,
            f"Dados brutos de frete e pagamento do pedido Magento {magento_entity_id}",
            context={
                "empresa_id": self.id_empresa,
                "entity_id": magento_entity_id,
                "increment_id": order_data.get('increment_id'),
                "shipping_description": shipping_desc,
                "shipping_method": shipping_method_raw,
                "payment_method": payment_info.get('method'),
                "payment_additional_information": payment_info.get('additional_information'),
                "payment_additional_info": extension_attributes.get('payment_additional_info'),
            },
        )

        data_entrega = self._calculate_delivery_date(shipping_desc, order_data.get('created_at'))
        transportadora = self._find_carrier(shipping_desc, shipping_method=shipping_method_raw)
        id_transportadora = transportadora.id_sequencial if transportadora else None
        
        carrier_warning = None
        if transportadora:
            log_info(
                "MAGENTO",
                "magento_service",
                "import_order",
                LogStatus.SUCCESS,
                f"Transportadora vinculada no ERP para pedido Magento {magento_entity_id}: '{transportadora.nome_razao}'",
                context={
                    "empresa_id": self.id_empresa,
                    "entity_id": magento_entity_id,
                    "carrier_id": transportadora.id_sequencial,
                    "carrier_nome_razao": transportadora.nome_razao,
                    "carrier_fantasia": transportadora.fantasia,
                    "shipping_description": shipping_desc,
                    "shipping_method": shipping_method_raw,
                },
            )
        elif shipping_desc or shipping_method_raw:
            carrier_name = self._extract_carrier_label(shipping_desc) or shipping_method_raw
            if carrier_name:
                carrier_warning = f"Transportadora '{carrier_name}' não encontrada. Campo deixado vazio."
            log_warning(
                "MAGENTO",
                "magento_service",
                "import_order",
                MagentoErrorCode.ORDER_SYNC_FAILED,
                f"Transportadora não encontrada no ERP para pedido Magento {magento_entity_id}",
                context={
                    "empresa_id": self.id_empresa,
                    "entity_id": magento_entity_id,
                    "carrier_extraido": carrier_name,
                    "shipping_description": shipping_desc,
                    "shipping_method": shipping_method_raw,
                },
            )

        street_lines = shipping_address.get('street', [])
        rua = street_lines[0] if len(street_lines) > 0 else ''
        numero = street_lines[1] if len(street_lines) > 1 else 'S/N'
        complemento = ''
        bairro = ''
        if len(street_lines) >= 4:
            complemento = street_lines[2]
            bairro = street_lines[3]
        elif len(street_lines) == 3:
            bairro = street_lines[2]
        else:
            bairro = street_lines[2] if len(street_lines) > 2 else ''

        # --- Cálculo dos Totais e Descontos do Pedido ---
        # No Magento, discount_amount vem na raiz do pedido (geralmente negativo, ex: -15.87)
        desconto_order = abs(float(order_data.get('discount_amount') or order_data.get('base_discount_amount') or 0.0))
        # Se na raiz não veio mas os itens têm desconto somado:
        soma_desconto_itens = sum(float(it.get('desconto', 0.0) or 0.0) for it in itens_erp)
        if desconto_order == 0.0 and soma_desconto_itens > 0.0:
            desconto_order = soma_desconto_itens
        desconto_order = round(desconto_order, 2)

        total_itens_com_ipi = sum(it["total_com_ipi"] for it in itens_erp)
        total_bruto = round(total_itens_com_ipi + shipping_amount, 2)
        total_com_descontos = round(max(0.0, total_bruto - desconto_order), 2)

        # Mapeamento do Pagamento
        pagamento_enum, pagamento_desc = self._extract_payment_method(order_data)
        caixa_padrao = getattr(self.config, 'caixa_padrao', None)
        ind_pag = 1 if pagamento_enum.value in ['03', '05', '14', '15'] else 0

        if pagamento_enum == FiscalPagamentoEnum.outros:
            log_warning(
                "MAGENTO",
                "magento_service",
                "import_order",
                MagentoErrorCode.ORDER_SYNC_FAILED,
                f"Meio de pagamento do pedido Magento {magento_entity_id} caiu em Outros (99)",
                context={
                    "empresa_id": self.id_empresa,
                    "entity_id": magento_entity_id,
                    "payment_method": payment_info.get('method'),
                    "payment_additional_information": payment_info.get('additional_information'),
                    "mapped_code": pagamento_enum.value,
                    "mapped_desc": pagamento_desc,
                },
            )
        else:
            log_info(
                "MAGENTO",
                "magento_service",
                "import_order",
                LogStatus.SUCCESS,
                f"Meio de pagamento mapeado para pedido Magento {magento_entity_id}: {pagamento_enum.value} ({pagamento_desc})",
                context={
                    "empresa_id": self.id_empresa,
                    "entity_id": magento_entity_id,
                    "payment_method": payment_info.get('method'),
                    "mapped_code": pagamento_enum.value,
                    "mapped_desc": pagamento_desc,
                    "caixa_padrao": caixa_padrao,
                },
            )

        # Observações ricas com informações de desconto e cupom
        obs_parts = [f"Pedido importado do Magento. ID Magento: {magento_entity_id}. Increment ID: {order_data.get('increment_id')}."]
        if desconto_order > 0:
            obs_parts.append(f"Desconto Magento: R$ {desconto_order:.2f}.")
        coupon_code = order_data.get('coupon_code')
        if coupon_code:
            obs_parts.append(f"Cupom: {coupon_code}.")
        discount_desc = order_data.get('discount_description')
        if discount_desc:
            obs_parts.append(f"Regra Desconto: {discount_desc}.")
        obs_magento = " ".join(obs_parts).strip()

        # 4. Cria Pedido
        novo_pedido = models.Pedido(
            id_empresa=self.id_empresa,
            id_cliente=cliente_erp.id_sequencial,
            id_vendedor=self.config.vendedor_padrao_id,
            situacao=self.config.situacao_pedido_inicial,
            data_orcamento=datetime.now(),
            data_validade=datetime.now(),
            data_entrega=data_entrega,
            origem_venda="Magento Ecommerce",
            total=total_bruto,
            desconto=desconto_order if desconto_order > 0 else 0.0,
            total_desconto=total_com_descontos if desconto_order > 0 else total_bruto,
            valor_frete=shipping_amount,
            ipi_frete=0.0,
            total_frete=round(shipping_amount, 2),
            modalidade_frete=PedidoModalidadeFreteEnum.cif,
            id_transportadora=id_transportadora,
            
            # --- ENDEREÇO DE ENTREGA IMPORTADO DO MAGENTO ---
            endereco_cep="".join(filter(str.isdigit, str(shipping_address.get('postcode') or '')))[:9],
            endereco_logradouro=rua,
            endereco_numero=numero,
            endereco_complemento=complemento,
            endereco_bairro=bairro,
            endereco_cidade=shipping_address.get('city'),
            endereco_estado=shipping_address.get('region_code'),
            
            # --- FORMA DE PAGAMENTO ---
            pagamento=pagamento_enum,
            pagamento_descricao=pagamento_desc,
            caixa_destino_origem=caixa_padrao,
            pagamentos=[{
                "pagamento": pagamento_enum.value,
                "pagamento_descricao": pagamento_desc,
                "caixa_destino_origem": caixa_padrao or "",
                "valor": total_com_descontos,
                "ind_pag": ind_pag
            }],

            itens=itens_erp,
            observacao=obs_magento
        )

        logger.info(f"Salvando pedido Magento {magento_entity_id} no ERP para empresa {self.id_empresa}")
        self.db.add(novo_pedido)
        self.db.commit()
        self.db.refresh(novo_pedido)
        
        logger.info(f"Pedido Magento {magento_entity_id} importado com sucesso. ID ERP: {novo_pedido.id}")
        
        warnings_list = []
        if carrier_warning:
            warnings_list.append(carrier_warning)
            
        # Alerta preventivo se for PJ e não contribuinte
        if cliente_erp.tipo_pessoa == CadastroTipoPessoaEnum.juridica and cliente_erp.indicador_ie == CadastroIndicadorIEEnum.nao_contribuinte:
            warnings_list.append("Atenção: Cliente PJ importado como Não Contribuinte (sem Inscrição Estadual). Verifique antes de emitir a NF-e.")

        if warnings_list:
            setattr(novo_pedido, 'import_warning', " | ".join(warnings_list))
            
        return novo_pedido, produtos_criados

    def _collect_custom_attributes(self, source: Optional[dict]) -> list:
        """Helper para extrair custom_attributes normalizados tanto em lista quanto em dicionário."""
        if not source or not isinstance(source, dict):
            return []
        attrs = source.get('custom_attributes')
        if isinstance(attrs, list):
            return [a for a in attrs if isinstance(a, dict)]
        elif isinstance(attrs, dict):
            return [{"attribute_code": k, "value": v} for k, v in attrs.items()]
        return []

    def get_customer(self, customer_id: int) -> Optional[dict]:
        """
        Busca dados completos de um cliente específico no Magento via GET /V1/customers/{customer_id}.
        """
        if not customer_id:
            return None

        url = f"{self.api_base}/customers/{customer_id}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept": "application/json",
            "Content-Type": "application/json"
        }
        try:
            logger.debug(f"Buscando cliente {customer_id} no Magento: {url}")
            resp = requests.get(url, auth=self._get_auth(), headers=headers, timeout=15.0)
            if resp.status_code == 200:
                return resp.json()
            elif resp.status_code == 404:
                logger.warning(f"Cliente {customer_id} não encontrado no Magento.")
                return None
            else:
                logger.warning(f"Erro ao buscar cliente {customer_id} no Magento: {resp.status_code} - {resp.text}")
                return None
        except Exception as e:
            logger.warning(f"Exceção ao buscar cliente {customer_id} no Magento: {e}")
            return None

    def search_customer_by_email(self, email: str) -> Optional[dict]:
        """
        Busca dados de um cliente no Magento pelo e-mail via GET /V1/customers/search.
        """
        if not email:
            return None

        url = f"{self.api_base}/customers/search"
        params = {
            "searchCriteria[filter_groups][0][filters][0][field]": "email",
            "searchCriteria[filter_groups][0][filters][0][value]": email,
            "searchCriteria[filter_groups][0][filters][0][condition_type]": "eq",
            "searchCriteria[pageSize]": 1
        }
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept": "application/json",
            "Content-Type": "application/json"
        }
        try:
            logger.debug(f"Buscando cliente por e-mail {email} no Magento: {url}")
            resp = requests.get(url, auth=self._get_auth(), params=params, headers=headers, timeout=15.0)
            if resp.status_code == 200:
                data = resp.json()
                items = data.get('items', [])
                if items:
                    return items[0]
            return None
        except Exception as e:
            logger.warning(f"Exceção ao buscar cliente por e-mail {email} no Magento: {e}")
            return None

    def _extract_magento_ie(
        self,
        order_data: Optional[dict] = None,
        billing: Optional[dict] = None,
        customer_data: Optional[dict] = None
    ) -> Optional[str]:
        """
        Tenta extrair a Inscrição Estadual informada no cliente, pedido ou endereço de cobrança do Magento.
        Suporta custom_attributes, extension_attributes ou campos específicos.
        """
        # Se order_data for passado com estrutura de cliente Magento (ex: possui 'group_id' ou 'addresses' sem 'items'),
        # ou se apenas um argumento for passado, trata como customer_data se este estiver vazio.
        order_dict = order_data if isinstance(order_data, dict) else {}
        billing_dict = billing if isinstance(billing, dict) else {}
        cust_dict = customer_data if isinstance(customer_data, dict) else {}

        if not cust_dict and ('group_id' in order_dict or ('addresses' in order_dict and 'items' not in order_dict)):
            cust_dict = order_dict
            order_dict = {}

        # 1. Coleta todos os custom_attributes possíveis (Customer, Endereços do Customer, Billing, Order)
        custom_attrs = []
        custom_attrs.extend(self._collect_custom_attributes(cust_dict))
        if isinstance(cust_dict.get('addresses'), list):
            for addr in cust_dict['addresses']:
                custom_attrs.extend(self._collect_custom_attributes(addr))
        custom_attrs.extend(self._collect_custom_attributes(billing_dict))
        custom_attrs.extend(self._collect_custom_attributes(order_dict))

        # Códigos de atributos com prioridade: específicos de IE primeiro, depois genéricos (ex: 'rg')
        priority_1_codes = ['ie', 'inscricao_estadual', 'rg_ie', 'ie_rg', 'inscricaoestadual']
        priority_2_codes = ['rg', 'inscricao']

        for target_codes in [priority_1_codes, priority_2_codes]:
            for attr in custom_attrs:
                code = str(attr.get('attribute_code', '')).lower()
                val = attr.get('value')
                if code in target_codes and val is not None and not isinstance(val, (bool, dict, list)):
                    val_str = str(val).strip()
                    if val_str.upper() in ['ISENTO', 'ISENTA', 'ISENTO/ISENTA', 'ISENTO / ISENTA']:
                        return 'ISENTO'
                    clean = "".join(c for c in val_str if c.isalnum()).upper()
                    if clean in ['ISENTO', 'ISENTA']:
                        return 'ISENTO'
                    if clean and clean not in ['0', '00', '000', 'NAOINFORMADO', 'NAOPOSSUI', 'SEMIE', 'SEM', 'NULL', 'NONE']:
                        return clean

        # 2. Busca em extension_attributes (Customer, Billing e Order)
        ext_attrs = []
        for src in [cust_dict, billing_dict, order_dict]:
            if isinstance(src.get('extension_attributes'), dict):
                ext_attrs.append(src.get('extension_attributes', {}))

        for target_codes in [priority_1_codes, priority_2_codes]:
            for ext in ext_attrs:
                for k, v in ext.items():
                    if k.lower() in target_codes and v is not None and not isinstance(v, (bool, dict, list)):
                        val_str = str(v).strip()
                        if val_str.upper() in ['ISENTO', 'ISENTA', 'ISENTO/ISENTA', 'ISENTO / ISENTA']:
                            return 'ISENTO'
                        clean = "".join(c for c in val_str if c.isalnum()).upper()
                        if clean in ['ISENTO', 'ISENTA']:
                            return 'ISENTO'
                        if clean and clean not in ['0', '00', '000', 'NAOINFORMADO', 'NAOPOSSUI', 'SEMIE', 'SEM', 'NULL', 'NONE']:
                            return clean

        # 3. Se vat_id e taxvat forem diferentes, e um for CNPJ e o outro for IE
        vat_id = billing_dict.get('vat_id', '')
        taxvat = order_dict.get('customer_taxvat', '') or cust_dict.get('taxvat', '')
        clean_vat = "".join(c for c in str(vat_id) if c.isalnum()).upper()
        clean_tax = "".join(c for c in str(taxvat) if c.isalnum()).upper()

        if len(clean_vat) == 14 and clean_tax and clean_tax != clean_vat:
            if clean_tax in ['ISENTO', 'ISENTA']:
                return 'ISENTO'
            if 8 <= len(clean_tax) <= 14:
                return clean_tax
        elif len(clean_tax) == 14 and clean_vat and clean_vat != clean_tax:
            if clean_vat in ['ISENTO', 'ISENTA']:
                return 'ISENTO'
            if 8 <= len(clean_vat) <= 14:
                return clean_vat

        return None

    def _find_or_create_customer(self, order_data: dict) -> models.Cadastro:
        """Busca cliente por email ou CPF (taxvat) usando dados do Magento com enriquecimento do perfil do cliente"""
        logger.info(f"Buscando ou criando cliente para o pedido Magento {order_data.get('increment_id')}")

        # Se for passado diretamente o payload de um cliente Magento (sem increment_id e com 'group_id' ou 'addresses')
        customer_data = None
        if 'group_id' in order_data or ('addresses' in order_data and 'increment_id' not in order_data):
            customer_data = order_data
            order_data = {}

        billing = order_data.get('billing_address', {})
        if not billing and customer_data and isinstance(customer_data.get('addresses'), list):
            # Procura endereço default_billing ou o primeiro disponível
            default_billing_id = str(customer_data.get('default_billing', ''))
            billing = next(
                (a for a in customer_data['addresses'] if str(a.get('id', '')) == default_billing_id or a.get('default_billing')),
                customer_data['addresses'][0] if customer_data['addresses'] else {}
            )

        customer_id = order_data.get('customer_id') or (customer_data.get('id') if customer_data else None)
        email = order_data.get('customer_email') or billing.get('email') or (customer_data.get('email') if customer_data else None)

        # Se temos o ID do cliente mas ainda não buscamos seus dados completos da API Magento, busca agora
        if not customer_data and customer_id:
            try:
                customer_data = self.get_customer(customer_id)
            except Exception as e:
                logger.warning(f"Não foi possível buscar cliente {customer_id} no Magento: {e}")

        # Se ainda não temos dados do cliente e temos email, tenta buscar pelo e-mail
        if not customer_data and email:
            try:
                customer_data = self.search_customer_by_email(email)
            except Exception as e:
                logger.debug(f"Busca de cliente por e-mail {email} no Magento não retornou dados: {e}")

        # Documento fiscal (taxvat / vat_id / custom_attributes.cnpj)
        taxvat = order_data.get('customer_taxvat') or billing.get('vat_id') or (customer_data.get('taxvat') if customer_data else None)
        if not taxvat and customer_data:
            for attr in self._collect_custom_attributes(customer_data):
                c_code = str(attr.get('attribute_code', '')).lower()
                if c_code in ['cnpj', 'cpf', 'taxvat', 'vat_id', 'documento']:
                    v_val = attr.get('value')
                    if v_val and not isinstance(v_val, (bool, dict, list)):
                        taxvat = str(v_val).strip()
                        break

        # Tenta buscar por CPF/CNPJ se existir
        clean_doc = "".join(c for c in taxvat if c.isalnum()).upper() if taxvat else ""
        cliente = None
        if clean_doc:
            cliente = self.db.query(models.Cadastro).filter(
                models.Cadastro.cpf_cnpj == clean_doc,
                models.Cadastro.id_empresa == self.id_empresa
            ).first()

        # Se não achou, tenta por email
        if not cliente and email:
             cliente = self.db.query(models.Cadastro).filter(
                models.Cadastro.email == email,
                models.Cadastro.id_empresa == self.id_empresa
            ).first()

        # Determina UF do cliente
        uf = billing.get('region_code') or (billing.get('region', {}).get('region_code') if isinstance(billing.get('region'), dict) else None)
        if not uf:
            shipping_assignments = order_data.get('extension_attributes', {}).get('shipping_assignments', [])
            if shipping_assignments:
                uf = shipping_assignments[0].get('shipping', {}).get('address', {}).get('region_code')
        if not uf and customer_data and isinstance(customer_data.get('addresses'), list):
            for addr in customer_data['addresses']:
                addr_uf = addr.get('region_code') or (addr.get('region', {}).get('region_code') if isinstance(addr.get('region'), dict) else None)
                if addr_uf:
                    uf = addr_uf
                    break

        # 1. Tenta extrair IE do Magento (consultando fontes: customer_data, billing e order_data)
        ie_extraida = self._extract_magento_ie(order_data, billing, customer_data=customer_data)
        sefaz_data = None
        is_pj = len(clean_doc) == 14

        # 2. Se for PJ e não houver IE informada pelo Magento, consulta SEFAZ
        if is_pj and not ie_extraida and uf:
            try:
                from app.core.service.nfe_service import NFeService
                nfe_svc = NFeService(self.db, self.id_empresa)
                sefaz_data = nfe_svc.consultar_cadastro_sefaz(clean_doc, uf)
                if sefaz_data and sefaz_data.get('ie'):
                    ie_extraida = sefaz_data['ie']
                    logger.info(f"IE encontrada via SEFAZ para CNPJ {clean_doc} ({uf}): {ie_extraida} (cSit={sefaz_data.get('cSit')})")
            except Exception as e:
                logger.warning(f"Não foi possível consultar SEFAZ para CNPJ {clean_doc} ({uf}): {e}")

        # 3. Lógica para definição do Indicador de IE e Inscrição Estadual
        if ie_extraida and ie_extraida.upper() in ['ISENTO', 'ISENTA']:
            indicador_ie = CadastroIndicadorIEEnum.isento
            inscricao_estadual = "ISENTO"
        elif ie_extraida and (sefaz_data is None or sefaz_data.get('habilitado', True)):
            indicador_ie = CadastroIndicadorIEEnum.contribuinte_icms
            inscricao_estadual = ie_extraida
        else:
            indicador_ie = CadastroIndicadorIEEnum.nao_contribuinte
            inscricao_estadual = None

        # 4. Se cliente já existe na empresa atual, atualiza dados fiscais se necessário
        if cliente:
            logger.info(f"Cliente {clean_doc or email} já existe no ERP para empresa {self.id_empresa}")
            mudou = False
            # Atualiza IE se estava vazia ou se era ISENTO e agora temos IE numérica
            if not cliente.inscricao_estadual and inscricao_estadual:
                cliente.inscricao_estadual = inscricao_estadual
                mudou = True
            elif inscricao_estadual and inscricao_estadual != "ISENTO" and str(cliente.inscricao_estadual).upper() == "ISENTO":
                cliente.inscricao_estadual = inscricao_estadual
                mudou = True

            # Atualiza indicador de IE se era não contribuinte e descobrimos que é contribuinte ou isento
            val_ind_atual = cliente.indicador_ie.value if hasattr(cliente.indicador_ie, 'value') else cliente.indicador_ie
            if (not val_ind_atual or val_ind_atual == '9') and indicador_ie in (CadastroIndicadorIEEnum.contribuinte_icms, CadastroIndicadorIEEnum.isento):
                cliente.indicador_ie = indicador_ie
                mudou = True

            # Enriquece dados complementares da SEFAZ se vazios
            if sefaz_data:
                if not cliente.fantasia and sefaz_data.get('nome_fantasia'):
                    cliente.fantasia = sefaz_data['nome_fantasia'].upper()
                    mudou = True
                if not cliente.cidade_ibge and sefaz_data.get('cidade_ibge'):
                    cliente.cidade_ibge = sefaz_data['cidade_ibge']
                    mudou = True
            if mudou:
                self.db.commit()
                self.db.refresh(cliente)
                logger.info(f"Cliente #{cliente.id} atualizado com IE {cliente.inscricao_estadual} e Indicador IE {cliente.indicador_ie}")
            return cliente

        # 5. Cria novo cliente com dados do billing_address / customer_data e enriquecimento SEFAZ
        logger.info(f"Criando novo cliente {clean_doc or email} para empresa {self.id_empresa}")
        street_lines = billing.get('street', [])
        rua = street_lines[0] if len(street_lines) > 0 else ''
        numero = street_lines[1] if len(street_lines) > 1 else 'S/N'

        # Mapeamento de endereço (Padrão 4 linhas: Rua, Numero, Complemento, Bairro)
        complemento = ''
        bairro = ''
        if len(street_lines) >= 4:
            complemento = street_lines[2]
            bairro = street_lines[3]
        elif len(street_lines) == 3:
            bairro = street_lines[2]
        else:
            bairro = street_lines[2] if len(street_lines) > 2 else ''

        clean_doc_create = clean_doc if clean_doc else '00000000000'

        # Nome / Razão Social: prioriza razão oficial da SEFAZ se houver, senão usa Firstname + Lastname do Magento
        firstname = billing.get('firstname') or (customer_data.get('firstname') if customer_data else '') or ''
        lastname = billing.get('lastname') or (customer_data.get('lastname') if customer_data else '') or ''
        magento_name = f"{firstname} {lastname}".strip()
        nome_razao = (sefaz_data.get('razao_social') if sefaz_data and sefaz_data.get('razao_social') else magento_name).strip().upper()
        fantasia = sefaz_data.get('nome_fantasia', '').strip().upper() if sefaz_data and sefaz_data.get('nome_fantasia') else None
        cidade_ibge = sefaz_data.get('cidade_ibge') if sefaz_data else None

        novo_cliente = models.Cadastro(
            id_empresa=self.id_empresa,
            cpf_cnpj=clean_doc_create,
            nome_razao=nome_razao,
            fantasia=fantasia,
            tipo_cadastro=CadastroTipoCadastroEnum.cliente,
            tipo_pessoa=CadastroTipoPessoaEnum.juridica if len(clean_doc_create) > 11 else CadastroTipoPessoaEnum.fisica,
            indicador_ie=indicador_ie,
            inscricao_estadual=inscricao_estadual,
            email=email,
            telefone="".join(filter(str.isdigit, str(billing.get('telephone') or '')))[:20],
            cep="".join(filter(str.isdigit, str(billing.get('postcode') or '')))[:9],
            estado=billing.get('region_code') or (billing.get('region', {}).get('region_code') if isinstance(billing.get('region'), dict) else None),
            cidade=billing.get('city'),
            cidade_ibge=cidade_ibge,
            logradouro=rua,
            numero=numero,
            complemento=complemento,
            bairro=bairro,
            situacao=True
        )
        self.db.add(novo_cliente)
        self.db.commit()
        self.db.refresh(novo_cliente)
        logger.info(f"Novo cliente criado com ID ERP: {novo_cliente.id} (IE: {novo_cliente.inscricao_estadual}, Indicador IE: {novo_cliente.indicador_ie})")
        return novo_cliente


    def update_magento_order_status(self, pedido):
        """
        Atualiza a situação do pedido no Magento com base na mudança de status do ERP.
        """
        # Extrai o ID do Magento da observação do pedido
        observacao = pedido.observacao or ""
        match = re.search(r"ID Magento:\s*(\d+)", observacao)
        if not match:
            logger.info(f"Nenhum ID do Magento encontrado na observação do pedido ERP #{pedido.id}")
            return False
        magento_entity_id = int(match.group(1))

        # Obter o valor da situação do ERP
        erp_status = pedido.situacao.value if hasattr(pedido.situacao, 'value') else str(pedido.situacao)
        erp_status_lower = erp_status.lower()

        # Mapeamento do status do ERP para o status do Magento
        status_mapping = {
            "orcamento": "pending",
            "orçamento": "pending",
            "aprovacao": "processing",
            "aprovação": "processing",
            "programacao": "processing",
            "programação": "processing",
            "producao": "em_producao",
            "produção": "em_producao",
            "embalagem": "processing",
            "faturamento": "processing",
            "expedicao": "processing",
            "expedição": "processing",
            "despachado": "complete",
            "cancelado": "canceled"
        }

        new_magento_status = status_mapping.get(erp_status_lower)
        if not new_magento_status:
            logger.info(f"Nenhum status correspondente no Magento para o status ERP '{erp_status}'. Sincronização ignorada.")
            return False

        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept": "application/json",
            "Content-Type": "application/json"
        }

        try:
            if new_magento_status == "canceled":
                url = f"{self.api_base}/orders/{magento_entity_id}/cancel"
                logger.info(f"Cancelando pedido Magento {magento_entity_id} via API")
                resp = requests.post(url, auth=self._get_auth(), json={}, headers=headers, timeout=30.0)
            else:
                url = f"{self.api_base}/orders/{magento_entity_id}/comments"
                payload = {
                    "statusHistory": {
                        "status": new_magento_status,
                        "comment": f"Status atualizado pelo ERP para {erp_status}.",
                        "is_customer_notified": 0,
                        "is_visible_on_front": 0
                    }
                }
                logger.info(f"Atualizando status do pedido Magento {magento_entity_id} para {new_magento_status} via API")
                resp = requests.post(url, auth=self._get_auth(), json=payload, headers=headers, timeout=30.0)

            logger.info(f"Resposta Magento para pedido {magento_entity_id}: Status {resp.status_code} - {resp.text[:200]}")
            resp.raise_for_status()
            return True
        except Exception as e:
            logger.error(f"Erro ao atualizar status do pedido Magento {magento_entity_id}: {e}")
            raise e