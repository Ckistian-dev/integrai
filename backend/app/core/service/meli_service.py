import httpx
import requests
import re
import json
import unicodedata
import secrets
import hashlib
import base64
import logging
import io
from datetime import datetime, timedelta, timezone
from typing import Dict, Any, List, Optional
from sqlalchemy import func, cast, String
from sqlalchemy.orm import Session
from fastapi import HTTPException, status
from app.core.db import models
from app.core.db.models import (
    CadastroTipoPessoaEnum, CadastroTipoCadastroEnum, CadastroIndicadorIEEnum,
    PedidoSituacaoEnum, PedidoModalidadeFreteEnum, FiscalPagamentoEnum
)
from app.core.config import settings
from app.core.logger import log_info, log_error, log_warning
from app.core.error_codes import MeliErrorCode, LogStatus
from app.core.service.cadastro_utils import (
    DUMMY_CPF_CNPJS,
    ensure_cadastro_id_sequencial,
    find_cadastro_by_cpf_cnpj,
    uppercase_cadastro_names,
)

logger = logging.getLogger(__name__)

# Mapeamento de service_id por país conforme documentação oficial:
# https://developers.mercadolivre.com.br/pt_br/status-de-pedidos-rastreamento#service-id-por-pais
MELI_SERVICE_ID_MAP = {
    "MLB": 11,      # Brasil
    "MLA": 154,     # Argentina
    "MLM": 231876,  # México
    "MLC": 282578,  # Chile
    "MCO": 282579,  # Colômbia
    "MLU": 282604,  # Uruguai
    "MPE": 361180,  # Peru
}

# Tabela oficial de status e substatus para o endpoint V2 de seller_notifications:
# POST https://api.mercadolibre.com/v2/shipments/$SHIPMENT_ID/seller_notifications
MELI_V2_STATUS_MAP = {
    # --- shipped: Em trânsito ---
    "shipped": {
        "status": "shipped",
        "substatus": None,
        "name": "A caminho",
        "comment": "O vendedor despachou a compra para sua transportadora."
    },
    "out_for_delivery": {
        "status": "shipped",
        "substatus": "out_for_delivery",
        "name": "Saiu para última milha / chega hoje",
        "comment": "O envio saiu para entrega e será entregue durante o dia."
    },
    "saiu_para_entrega": {
        "status": "shipped",
        "substatus": "out_for_delivery",
        "name": "Saiu para última milha / chega hoje",
        "comment": "O envio saiu para entrega e será entregue durante o dia."
    },
    "soon_deliver": {
        "status": "shipped",
        "substatus": "soon_deliver",
        "name": "Próxima entrega",
        "comment": "A transportadora avisa que o destino do comprador é a próxima parada da rota."
    },
    "at_the_door": {
        "status": "shipped",
        "substatus": "at_the_door",
        "name": "Na porta",
        "comment": "A transportadora avisa que está no endereço do comprador aguardando ser atendida."
    },

    # --- shipped: Visitas falhas ---
    "receiver_absent": {
        "status": "shipped",
        "substatus": "receiver_absent",
        "name": "Comprador ausente",
        "comment": "O comprador não se encontrava no endereço ou não respondeu no momento da visita."
    },
    "bad_address": {
        "status": "shipped",
        "substatus": "bad_address",
        "name": "Endereço incorreto",
        "comment": "A transportadora não encontrou o endereço de entrega no momento da visita."
    },
    "dangerous_area": {
        "status": "shipped",
        "substatus": "dangerous_area",
        "name": "Zona perigosa",
        "comment": "A transportadora não pôde realizar a visita por condições de segurança na zona."
    },
    "unauthorized_receiver": {
        "status": "shipped",
        "substatus": "unauthorized_receiver",
        "name": "Pessoa não autorizada para receber",
        "comment": "Não havia alguém autorizado para receber o envio em nome do comprador."
    },
    "impassable_zone": {
        "status": "shipped",
        "substatus": "impassable_zone",
        "name": "Zona intransitável",
        "comment": "A transportadora não pôde acessar a zona de entrega."
    },
    "not_visited": {
        "status": "shipped",
        "substatus": "not_visited",
        "name": "Endereço não visitado",
        "comment": "A transportadora teve um imprevisto e não conseguiu visitar o endereço na data prevista."
    },

    # --- shipped: Problemas de transporte ---
    "documentation_issue": {
        "status": "shipped",
        "substatus": "documentation_issue",
        "name": "Retido por falta de documentação",
        "comment": "O pacote está retido por falta de documentação."
    },
    "taxes_issue": {
        "status": "shipped",
        "substatus": "taxes_issue",
        "name": "Retido por falta de pagamento de imposto",
        "comment": "O pacote está retido por falta de pagamento de imposto."
    },
    "fiscalization_issue": {
        "status": "shipped",
        "substatus": "fiscalization_issue",
        "name": "Retido por fiscalização",
        "comment": "O pacote está retido por fiscalização."
    },

    # --- delivered: Finalizador ---
    "delivered": {
        "status": "delivered",
        "substatus": None,
        "name": "Entregue",
        "comment": "A compra foi entregue com sucesso ao comprador."
    },
    "entregue": {
        "status": "delivered",
        "substatus": None,
        "name": "Entregue",
        "comment": "A compra foi entregue com sucesso ao comprador."
    },

    # --- not_delivered: Finalizador ---
    "refused_delivery": {
        "status": "not_delivered",
        "substatus": "refused_delivery",
        "name": "Compra recusada",
        "comment": "O comprador recusou a entrega no momento da visita."
    },
    "returned": {
        "status": "not_delivered",
        "substatus": "returned",
        "name": "Não entregue",
        "comment": "Não foi possível entregar por máximo de tentativas ou outro problema de força maior."
    },
    "not_delivered": {
        "status": "not_delivered",
        "substatus": "returned",
        "name": "Não entregue",
        "comment": "Envio finalizado como não entregue."
    },
    "returning_to_sender": {
        "status": "not_delivered",
        "substatus": "returned",
        "name": "Devolvendo ao remetente",
        "comment": "Tentativas esgotadas, envio retornando ao remetente."
    },
    "returned_to_sender": {
        "status": "not_delivered",
        "substatus": "returned",
        "name": "Devolvido ao remetente",
        "comment": "Envio finalizado e devolvido ao remetente."
    },
    "damaged": {
        "status": "not_delivered",
        "substatus": "returned",
        "name": "Avariado / Sinistro",
        "comment": "Não foi possível entregar devido a avaria ou sinistro no transporte."
    }
}

class MeliService:
    def __init__(self, db: Session, id_empresa: int):
        self.db = db
        self.id_empresa = id_empresa
        self.base_url = "https://api.mercadolibre.com"
        self.last_sync_info: Dict[str, Any] = {}
        logger.debug(f"Inicializando MeliService para empresa {id_empresa}")
        
        # Carrega configurações
        self.config = self.db.query(models.MeliConfiguracao).filter(
            models.MeliConfiguracao.id_empresa == self.id_empresa
        ).first()

        if not self.config:
            logger.error(f"Configuração ML não encontrada para empresa {self.id_empresa}. Verifique a tabela meli_configuracoes.")
            raise HTTPException(status_code=400, detail="Configuração do Mercado Livre não encontrada.")
            
        logger.debug(f"Configuração ML carregada com sucesso para empresa {self.id_empresa}")
        self.credentials = self.db.query(models.MeliCredentials).filter(
            models.MeliCredentials.id_empresa == self.id_empresa
        ).first()

        if not self.credentials:
            logger.info(f"Empresa {self.id_empresa} possui configuração, mas ainda não está autenticada (tabela meli_credentials vazia).")

    _CADASTRO_ADDR_FIELDS = {
        'cep': 'cep',
        'logradouro': 'logradouro',
        'numero': 'numero',
        'complemento': 'complemento',
        'cidade': 'cidade',
        'estado': 'estado',
        'bairro': 'bairro',
    }

    _PEDIDO_ADDR_FIELDS = {
        'cep': 'endereco_cep',
        'logradouro': 'endereco_logradouro',
        'numero': 'endereco_numero',
        'complemento': 'endereco_complemento',
        'cidade': 'endereco_cidade',
        'estado': 'endereco_estado',
        'bairro': 'endereco_bairro',
    }

    @staticmethod
    def _is_masked_address_value(value) -> bool:
        """Retorna True se o valor for vazio ou mascarado pelo Mercado Livre (ex: 'XXXXXXX')."""
        if value is None:
            return True
        s = str(value).strip()
        if not s:
            return True
        return all(ch in ('X', 'x', '*') for ch in s)

    @classmethod
    def _clean_address_value(cls, value, max_len: int = 255) -> str:
        """Sanitiza um campo textual de endereço, descartando valores mascarados."""
        if cls._is_masked_address_value(value):
            return ''
        return str(value).strip()[:max_len]

    @classmethod
    def _clean_cep(cls, value) -> str:
        """Extrai apenas dígitos do CEP se o valor não estiver mascarado."""
        if cls._is_masked_address_value(value):
            return ''
        return "".join(filter(str.isdigit, str(value)))[:9]

    _UF_BY_STATE_NAME = {
        "ACRE": "AC",
        "ALAGOAS": "AL",
        "AMAPA": "AP",
        "AMAZONAS": "AM",
        "BAHIA": "BA",
        "CEARA": "CE",
        "DISTRITO FEDERAL": "DF",
        "ESPIRITO SANTO": "ES",
        "GOIAS": "GO",
        "MARANHAO": "MA",
        "MATO GROSSO": "MT",
        "MATO GROSSO DO SUL": "MS",
        "MINAS GERAIS": "MG",
        "PARA": "PA",
        "PARAIBA": "PB",
        "PARANA": "PR",
        "PERNAMBUCO": "PE",
        "PIAUI": "PI",
        "RIO DE JANEIRO": "RJ",
        "RIO GRANDE DO NORTE": "RN",
        "RIO GRANDE DO SUL": "RS",
        "RONDONIA": "RO",
        "RORAIMA": "RR",
        "SANTA CATARINA": "SC",
        "SAO PAULO": "SP",
        "SERGIPE": "SE",
        "TOCANTINS": "TO",
        "EXTERIOR": "EX",
    }

    @classmethod
    def _normalize_uf(cls, state_val) -> Optional[models.EstadoEnum]:
        if state_val is None or cls._is_masked_address_value(state_val):
            return None
        raw = str(state_val).strip()
        if not raw:
            return None
        nfkd = unicodedata.normalize("NFKD", raw)
        ascii_upper = "".join(c for c in nfkd if not unicodedata.combining(c)).upper().strip()
        ascii_upper = re.sub(r"\s+", " ", ascii_upper)
        if ascii_upper.startswith("BR-") or ascii_upper.startswith("BR "):
            ascii_upper = ascii_upper[3:].strip()
        if ascii_upper in models.EstadoEnum.__members__:
            return models.EstadoEnum[ascii_upper]
        mapped = cls._UF_BY_STATE_NAME.get(ascii_upper)
        if mapped and mapped in models.EstadoEnum.__members__:
            return models.EstadoEnum[mapped]
        return None

    @classmethod
    def _lookup_viacep(cls, cep_digits: str) -> Optional[dict]:
        clean_cep = "".join(filter(str.isdigit, str(cep_digits or "")))
        if len(clean_cep) != 8:
            return None
        try:
            resp = requests.get(f"https://viacep.com.br/ws/{clean_cep}/json/", timeout=2.5)
            if getattr(resp, "status_code", None) != 200:
                return None
            data = resp.json()
            if not isinstance(data, dict) or data.get("erro"):
                return None
            return data
        except Exception:
            return None

    @classmethod
    def _extract_named_field(cls, value, max_len: int = 255) -> str:
        if isinstance(value, dict):
            return cls._clean_address_value(value.get("name"), max_len)
        return cls._clean_address_value(value, max_len)

    @classmethod
    def _parse_address_line(cls, address_line) -> tuple[str, str]:
        cleaned = cls._clean_address_value(address_line, 255)
        if not cleaned:
            return "", ""
        if "," in cleaned:
            street_part, num_part = cleaned.split(",", 1)
            street_clean = street_part.strip()[:255]
            num_token = num_part.strip().split(",")[0].strip()
            m_num = re.match(r"^(?:n[º°.]?\s*)?(\d+[a-zA-Z]?(?:\s+[qQlL]\d+)?|s/?n)\b", num_token, re.IGNORECASE)
            num_clean = m_num.group(1).strip()[:20] if m_num else num_token[:20]
            return street_clean, num_clean
        return cleaned, ""

    def _extract_state_code(self, address_data: dict) -> models.EstadoEnum:
        """Extrai e valida o código do estado (UF) de um endereço do ML."""
        if not isinstance(address_data, dict):
            return None
        state_obj = address_data.get('state')
        country_obj = address_data.get('country')
        state_id = (state_obj.get('id') or state_obj.get('name') if isinstance(state_obj, dict) else state_obj) or ''
        country_id = (country_obj.get('id') if isinstance(country_obj, dict) else country_obj) or 'BR'

        # Se for exterior, mapeia para EX
        if country_id != 'BR':
            return models.EstadoEnum.EX

        return self._normalize_uf(state_id)

    def _extract_billing_address(self, billing_info: dict) -> dict:
        """Extrai endereço fiscal (não mascarado) do payload de billing_info do ML."""
        if not isinstance(billing_info, dict) or not billing_info:
            return {}

        info_map = {}
        add_info = billing_info.get('additional_info') or []
        if isinstance(add_info, list):
            for entry in add_info:
                if isinstance(entry, dict) and entry.get('type'):
                    info_map[str(entry['type']).upper()] = entry.get('value')

        addr_obj = billing_info.get('address') if isinstance(billing_info.get('address'), dict) else {}

        state_obj = addr_obj.get('state')
        state_fallback = (
            state_obj.get('id') or state_obj.get('name')
            if isinstance(state_obj, dict)
            else state_obj
        )
        estado = self._normalize_uf(info_map.get('STATE_NAME')) or self._normalize_uf(state_fallback)

        return {
            'cep': self._clean_cep(info_map.get('ZIP_CODE') or addr_obj.get('zip_code')),
            'logradouro': self._clean_address_value(info_map.get('STREET_NAME') or addr_obj.get('street_name'), 255),
            'numero': self._clean_address_value(info_map.get('STREET_NUMBER') or addr_obj.get('street_number'), 20),
            'complemento': self._clean_address_value(info_map.get('COMMENT') or addr_obj.get('comment'), 255),
            'cidade': self._clean_address_value(
                info_map.get('CITY_NAME'), 255
            ) or self._extract_named_field(addr_obj.get('city'), 255),
            'estado': estado,
            'bairro': self._clean_address_value(
                info_map.get('NEIGHBORHOOD'), 255
            ) or self._extract_named_field(addr_obj.get('neighborhood'), 255),
        }

    def _extract_address_fields_from_ml_dict(self, shipping_addr: dict) -> dict:
        if not isinstance(shipping_addr, dict) or not shipping_addr:
            return {}
        logradouro = self._clean_address_value(shipping_addr.get('street_name'), 255)
        numero = self._clean_address_value(shipping_addr.get('street_number'), 20)
        if not logradouro and shipping_addr.get('address_line'):
            parsed_street, parsed_num = self._parse_address_line(shipping_addr.get('address_line'))
            if parsed_street:
                logradouro = parsed_street
            if not numero and parsed_num:
                numero = parsed_num
        return {
            'cep': self._clean_cep(shipping_addr.get('zip_code')),
            'logradouro': logradouro,
            'numero': numero,
            'complemento': self._clean_address_value(shipping_addr.get('comment'), 255),
            'cidade': self._extract_named_field(shipping_addr.get('city'), 255),
            'estado': self._extract_state_code(shipping_addr),
            'bairro': self._extract_named_field(shipping_addr.get('neighborhood'), 255),
        }

    def _extract_delivery_address(self, shipment_details: dict, billing_info: dict = None, allow_viacep_all_fields: bool = False) -> dict:
        """Extrai endereço de entrega do shipment, descartando mascaramentos e usando billing_info e ViaCEP como fallback."""
        details = shipment_details if isinstance(shipment_details, dict) else {}
        receiver_addr = details.get('receiver_address')
        dest = details.get('destination')
        dest_addr = dest.get('shipping_address') if isinstance(dest, dict) else None

        primary_addr = receiver_addr if isinstance(receiver_addr, dict) and receiver_addr else (
            dest_addr if isinstance(dest_addr, dict) else {}
        )
        addr = {
            'cep': '',
            'logradouro': '',
            'numero': '',
            'complemento': '',
            'cidade': '',
            'estado': None,
            'bairro': '',
        }
        addr.update(self._extract_address_fields_from_ml_dict(primary_addr))

        if isinstance(dest_addr, dict) and dest_addr and primary_addr is not dest_addr:
            dest_extracted = self._extract_address_fields_from_ml_dict(dest_addr)
            for key, fallback_val in dest_extracted.items():
                if not addr.get(key) and fallback_val:
                    addr[key] = fallback_val

        if billing_info:
            billing_addr = self._extract_billing_address(billing_info)
            for key, fallback_val in billing_addr.items():
                if not addr.get(key) and fallback_val:
                    addr[key] = fallback_val

        needs_viacep = not addr.get('logradouro') or (
            allow_viacep_all_fields and (not addr.get('bairro') or not addr.get('cidade') or not addr.get('estado'))
        )
        if len(addr.get('cep') or '') == 8 and needs_viacep:
            viacep_data = self._lookup_viacep(addr['cep'])
            if isinstance(viacep_data, dict):
                if not addr.get('logradouro') and viacep_data.get('logradouro'):
                    addr['logradouro'] = str(viacep_data['logradouro']).strip()[:255]
                if not addr.get('bairro') and viacep_data.get('bairro'):
                    addr['bairro'] = str(viacep_data['bairro']).strip()[:255]
                if not addr.get('cidade') and viacep_data.get('localidade'):
                    addr['cidade'] = str(viacep_data['localidade']).strip()[:255]
                if not addr.get('estado') and viacep_data.get('uf'):
                    addr['estado'] = self._normalize_uf(viacep_data['uf'])

        return addr

    def _merge_address_with_customer_fallback(self, addr: dict, cliente_erp) -> dict:
        """Completa campos ausentes no endereço do pedido usando cadastro do cliente compatível (mesmo CEP ou CEP ausente)."""
        merged = dict(addr or {})
        if not cliente_erp:
            return merged
        order_cep = self._clean_cep(merged.get('cep'))
        cust_cep = self._clean_cep(getattr(cliente_erp, 'cep', None))
        if order_cep and cust_cep and order_cep != cust_cep:
            return merged
        order_uf = merged.get('estado')
        cust_uf = getattr(cliente_erp, 'estado', None)
        if order_uf and cust_uf and str(getattr(order_uf, 'value', order_uf)) != str(getattr(cust_uf, 'value', cust_uf)):
            return merged
        for addr_key, cust_attr in self._CADASTRO_ADDR_FIELDS.items():
            if not merged.get(addr_key):
                cust_val = getattr(cliente_erp, cust_attr, None)
                if addr_key == 'estado':
                    if cust_val is not None:
                        merged['estado'] = cust_val
                elif addr_key == 'cep':
                    clean = self._clean_cep(cust_val)
                    if clean:
                        merged['cep'] = clean
                elif not self._is_masked_address_value(cust_val):
                    merged[addr_key] = str(cust_val).strip()
        return merged

    def _sync_delivery_address_from_shipment(self, pedido, shipment_details: dict, billing_info: dict = None) -> bool:
        """Atualiza endereço de entrega no Pedido (e no Cadastro) caso esteja vazio ou mascarado."""
        if not pedido or not isinstance(shipment_details, dict):
            return False
        addr = self._extract_delivery_address(shipment_details, billing_info, allow_viacep_all_fields=True)
        if not any(addr.values()):
            return False
        updated_pedido = self._apply_address_to_record(pedido, addr, self._PEDIDO_ADDR_FIELDS)
        if updated_pedido:
            logger.info(f"Endereço de entrega do Pedido ERP #{pedido.id} atualizado a partir do shipment ML.")
        id_cliente = getattr(pedido, 'id_cliente', None)
        if isinstance(id_cliente, int):
            cliente_erp = self.db.query(models.Cadastro).filter(
                models.Cadastro.id_sequencial == id_cliente,
                models.Cadastro.id_empresa == self.id_empresa
            ).first()
            if self._apply_address_to_record(cliente_erp, addr, self._CADASTRO_ADDR_FIELDS):
                logger.info(f"Endereço do Cliente ERP #{cliente_erp.id} atualizado a partir do shipment ML.")
        return updated_pedido

    def _apply_address_to_record(self, record, addr: dict, field_map: dict) -> bool:
        """Preenche campos de endereço vazios ou mascarados em um modelo (Pedido ou Cadastro)."""
        if not record or not addr:
            return False
        updated = False
        for addr_key, model_attr in field_map.items():
            new_val = addr.get(addr_key)
            if not new_val:
                continue
            current_val = getattr(record, model_attr, None)
            if current_val is None or (addr_key != 'estado' and self._is_masked_address_value(current_val)):
                setattr(record, model_attr, new_val)
                updated = True
        return updated

    async def get_auth_url(self):
        """Gera URL para iniciar OAuth com PKCE"""
        logger.info(f"Gerando URL de autorização ML para empresa {self.id_empresa}")
        if not self.config.app_id or not self.config.redirect_uri:
            logger.error(f"App ID ou Redirect URI ausentes na configuração da empresa {self.id_empresa}")
            raise HTTPException(status_code=400, detail="App ID e Redirect URI são obrigatórios.")

        # PKCE Generation
        code_verifier = secrets.token_urlsafe(64)
        hashed = hashlib.sha256(code_verifier.encode('utf-8')).digest()
        code_challenge = base64.urlsafe_b64encode(hashed).decode('utf-8').replace('=', '')
        logger.debug(f"PKCE gerado. Challenge: {code_challenge}")
        
        # Na prática real, você deve salvar o code_verifier temporariamente (ex: Redis ou Cache)
        # associado a um 'state' para validar no callback. 
        # Para simplificar aqui, retornamos o verifier para o front mandar de volta ou usamos cookie.
        
        auth_url = (
            f"https://auth.mercadolivre.com.br/authorization?"
            f"response_type=code&client_id={self.config.app_id}&redirect_uri={self.config.redirect_uri}"
            f"&code_challenge={code_challenge}&code_challenge_method=S256"
        )
        logger.debug(f"URL de autenticação construída: {auth_url}")
        return {"url": auth_url, "verifier": code_verifier}

    async def _refresh_token(self):
        """Renova o token se expirado"""
        logger.info(f"Iniciando renovação de token ML para empresa {self.id_empresa}")
        url = f"{self.base_url}/oauth/token"
        payload = {
            "grant_type": "refresh_token",
            "client_id": self.config.app_id,
            "client_secret": self.config.client_secret,
            "refresh_token": self.credentials.refresh_token,
        }
        async with httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=10.0)) as client:
            logger.debug(f"Enviando requisição de refresh para {url}")
            resp = await client.post(url, data=payload)
            if resp.status_code != 200:
                error_resp = resp.text
                
                # Se o erro indicar incompatibilidade de Client ID (troca de conta/app), limpamos as credenciais antigas
                if "client_id does not match" in error_resp or "invalid_grant" in error_resp:
                    logger.warning(f"Erro de renovação esperado (troca de credenciais): {resp.status_code} - {error_resp}")
                    logger.warning("Token incompatível com o App ID atual. Removendo credenciais antigas.")
                    self.db.delete(self.credentials)
                    self.db.commit()
                    raise HTTPException(
                        status_code=403, 
                        detail="As credenciais salvas não correspondem ao novo App ID. Por favor, realize a conexão (Login) novamente."
                    )

                logger.error(f"Erro ao renovar token ML para empresa {self.id_empresa}: {resp.status_code} - {error_resp}")
                raise HTTPException(status_code=403, detail=f"Falha ao renovar token ML: {error_resp}")
            
            data = resp.json()
            self.credentials.access_token = data['access_token']
            self.credentials.refresh_token = data['refresh_token']
            self.credentials.expires_in = data['expires_in']
            self.credentials.last_updated = datetime.now(timezone.utc)
            logger.info(f"Token renovado com sucesso para empresa {self.id_empresa}. Expira em {data['expires_in']}s")
            self.db.commit()

    def disconnect(self):
        """Remove as credenciais do banco de dados para forçar re-autenticação"""
        if self.credentials:
            logger.info(f"Removendo credenciais ML para empresa {self.id_empresa} a pedido do usuário.")
            self.db.delete(self.credentials)
            self.db.commit()
            self.credentials = None
        else:
            logger.info(f"Solicitação de desconexão para empresa {self.id_empresa}, mas não havia credenciais.")

    async def force_refresh_token(self):
        """Força a renovação do token (Sincronização de Conexão)"""
        if not self.credentials:
            raise HTTPException(status_code=403, detail="Não há credenciais para sincronizar. Por favor, realize a conexão (Login) novamente.")
        await self._refresh_token()

    async def get_client(self, timeout: float = 30.0, connect_timeout: float = 15.0):
        """Retorna um cliente HTTP autenticado com timeouts e pool configurados"""
        logger.debug(f"Solicitando cliente HTTP autenticado para empresa {self.id_empresa}")
        if not self.credentials:
             logger.warning(f"Tentativa de usar API do Mercado Livre sem tokens para empresa {self.id_empresa}. O usuário precisa realizar o login via OAuth.")
             raise HTTPException(status_code=403, detail="Não conectado ao Mercado Livre. Realize o login novamente.")

        # Verifica expiração (margem de 2 min)
        expiration = self.credentials.last_updated + timedelta(seconds=self.credentials.expires_in - 120)
        now = datetime.now(timezone.utc)
        if now > expiration:
            logger.info(f"Token da empresa {self.id_empresa} expirado ou prestes a expirar (Expiração: {expiration}, Agora: {now}). Renovando...")
            await self._refresh_token()
            
        logger.debug(f"Cliente HTTP pronto para uso (Empresa {self.id_empresa})")
        custom_timeout = httpx.Timeout(timeout, connect=connect_timeout, read=timeout, write=15.0, pool=30.0)
        limits = httpx.Limits(max_keepalive_connections=20, max_connections=50)
        return httpx.AsyncClient(
            headers={"Authorization": f"Bearer {self.credentials.access_token}"},
            timeout=custom_timeout,
            limits=limits
        )

    async def list_orders(self, limit=10, offset=0):
        """Lista todos os pedidos (qualquer status e qualquer data) da API do ML de forma otimizada"""
        logger.info(f"Listando pedidos ML para empresa {self.id_empresa} (limit={limit}, offset={offset})")
        client = await self.get_client()
        
        # Reutiliza o user_id_ml salvo nas credenciais para evitar chamada HTTP extra a cada página
        user_id = self.credentials.user_id_ml if self.credentials else None
        if not user_id:
            logger.debug("Buscando dados do usuário autenticado (/users/me)...")
            me_resp = await client.get(f"{self.base_url}/users/me")
            if me_resp.status_code != 200:
                logger.error(f"Erro ao buscar dados do usuário (me) no ML: {me_resp.status_code} - {me_resp.text}")
                raise HTTPException(status_code=me_resp.status_code, detail=f"Erro ao buscar dados do usuário no ML: {me_resp.text}")
            user_id = me_resp.json().get('id')
            if self.credentials:
                self.credentials.user_id_ml = user_id
                self.db.commit()
            
        logger.debug(f"User ID ML identificado: {user_id}. Iniciando busca total de pedidos...")

        agora = datetime.now().isoformat()
        
        # Busca Pedidos
        url = f"{self.base_url}/orders/search"
        params = {
            "seller": user_id,
            "sort": "date_desc",
            "limit": limit,
            "offset": offset,
            "order.date_created.from": "2015-01-01T00:00:00.000-00:00",
            "order.date_created.to": f"{agora}-03:00",
        }
        
        logger.debug(f"Enviando GET para {url} com params: {params}")
        resp = await client.get(url, params=params)
        if resp.status_code != 200:
            logger.error(f"Erro ao buscar pedidos ML para empresa {self.id_empresa}: {resp.status_code} - {resp.text}")
            raise HTTPException(status_code=resp.status_code, detail=f"Erro ao buscar pedidos ML: {resp.text}")
            
        data = resp.json()
        results = data.get("results", [])
        total = data.get("paging", {}).get("total", 0)
        
        logger.info(f"API do ML retornou {len(results)} resultados (Total disponível no filtro: {total})")

        # Verificação em LOTE (Batch Query) de pedidos já importados no ERP
        order_ids = [str(order.get('id')) for order in results if order.get('id')]
        imported_ids = set()
        if order_ids:
            from sqlalchemy import or_
            obs_conditions = [models.Pedido.observacao.contains(oid) for oid in order_ids]
            existing_pedidos = self.db.query(models.Pedido.meli_order_id, models.Pedido.observacao).filter(
                models.Pedido.id_empresa == self.id_empresa,
                models.Pedido.situacao != 'cancelado',
                or_(
                    models.Pedido.meli_order_id.in_(order_ids),
                    *obs_conditions
                )
            ).all()
            for p in existing_pedidos:
                if p.meli_order_id:
                    imported_ids.add(str(p.meli_order_id))
                if p.observacao:
                    for oid in order_ids:
                        if oid in p.observacao:
                            imported_ids.add(oid)

        formatted_items = []
        for order in results:
            order_id = str(order.get('id'))
            
            item_title = "Vários itens"
            if order.get('order_items') and len(order['order_items']) > 0:
                item_title = order['order_items'][0].get('item', {}).get('title', 'Item sem título')

            item_data = order.copy()
            item_data.update({
                "id": order_id,
                "buyer_nickname": order.get('buyer', {}).get('nickname', 'Comprador ML'),
                "item_title": item_title,
                "ja_importado": order_id in imported_ids
            })

            formatted_items.append(item_data)
            
        return {
            "items": formatted_items,
            "total_count": total
        }

    async def authenticate(self, code: str, code_verifier: str = None):
        """Troca o Code pelo Token e salva/atualiza no banco"""
        logger.info(f"Iniciando processo de troca de code por token para empresa {self.id_empresa}")
        url = "https://api.mercadolibre.com/oauth/token"
        payload = {
            "grant_type": "authorization_code",
            "client_id": self.config.app_id,
            "code": code,
            "redirect_uri": self.config.redirect_uri,
        }

        if self.config.client_secret:
            payload["client_secret"] = self.config.client_secret

        if code_verifier:
            payload["code_verifier"] = code_verifier
        
        async with httpx.AsyncClient() as client:
            logger.debug(f"Enviando requisição de autenticação para {url}")
            resp = await client.post(url, data=payload)
            if resp.status_code != 200:
                logger.error(f"Erro ao obter token ML para empresa {self.id_empresa}: {resp.status_code} - {resp.text}")
                raise HTTPException(status_code=400, detail=f"Erro ao obter token: {resp.text}")
            
            data = resp.json()
            
            # Validação defensiva para evitar KeyError
            access_token = data.get('access_token')
            refresh_token = data.get('refresh_token')
            user_id = data.get('user_id')
            expires_in = data.get('expires_in', 21600) # Default 6h se não vier

            if not access_token or not user_id:
                logger.error(f"Resposta do ML incompleta para empresa {self.id_empresa}. Chaves recebidas: {list(data.keys())}")
                raise HTTPException(status_code=400, detail="O Mercado Livre não retornou os tokens de acesso necessários.")

            # Atualiza ou cria credenciais
            if not self.credentials:
                logger.info(f"Criando novas credenciais para empresa {self.id_empresa} (User ML: {user_id})")
                self.credentials = models.MeliCredentials(
                    user_id_ml=user_id,
                    id_empresa=self.id_empresa,
                    access_token=access_token,
                    refresh_token=refresh_token or "", # Evita KeyError se o ML não retornar
                    expires_in=expires_in
                )
                self.db.add(self.credentials)
            else:
                logger.info(f"Atualizando credenciais existentes para empresa {self.id_empresa}")
                self.credentials.access_token = access_token
                if refresh_token:
                    self.credentials.refresh_token = refresh_token
                self.credentials.expires_in = expires_in
                self.credentials.last_updated = datetime.now(timezone.utc)
            
            self.db.commit()
            logger.info(f"Autenticação finalizada com sucesso para empresa {self.id_empresa}")
            return {"message": "Autenticado com sucesso!", "user_id": data['user_id']}

    def _find_or_create_customer(self, ml_order: dict, shipment_details: dict, billing_info: dict = None) -> models.Cadastro:
        """Lógica portada do sistema antigo para SQLAlchemy"""
        logger.info(f"Buscando ou criando cliente para o pedido ML {ml_order['id']}")
        
        # 1. Prioridade: Billing Info (Endpoint específico, com dados fiscais/CPF do comprador)
        doc_number = billing_info.get('doc_number') if billing_info else None
        doc_type = billing_info.get('doc_type') if billing_info else None
        
        if not doc_number:
            # 2. Fallback: Dados fiscais/billing do comprador dentro do pedido
            buyer_billing = ml_order.get('buyer', {}).get('billing_info', {})
            doc_number = buyer_billing.get('doc_number')
            if not doc_type:
                doc_type = buyer_billing.get('doc_type')

        if not doc_number:
            # 3. Fallback Final: CPF dummy compatível com Cadastro.validate_cpf_cnpj
            doc_number = "00000000000"
            logger.debug("Documento não encontrado nos dados do comprador. Usando fallback padrão 00000000000.")
        else:
            doc_number = "".join(c for c in str(doc_number) if c.isalnum()).upper()

        # Extração do nome do comprador (usada tanto no fallback por nome quanto na criação)
        nome_completo = None

        # 1. Tenta obter o nome/razão social a partir do billing_info (adicional ou principal)
        if billing_info:
            add_info = billing_info.get('additional_info') or []
            if isinstance(add_info, list):
                bus_name = next((x.get('value') for x in add_info if x.get('type') == 'BUSINESS_NAME'), None)
                if bus_name:
                    nome_completo = bus_name
                else:
                    first = next((x.get('value') for x in add_info if x.get('type') == 'FIRST_NAME'), '')
                    last = next((x.get('value') for x in add_info if x.get('type') == 'LAST_NAME'), '')
                    full = f"{first} {last}".strip()
                    if full:
                        nome_completo = full

            if not nome_completo:
                b_name = billing_info.get('name')
                b_last = billing_info.get('last_name')
                if b_name:
                    nome_completo = f"{b_name} {b_last or ''}".strip()

        # 2. Fallback para os dados de billing dentro do objeto do comprador no pedido
        if not nome_completo:
            buyer_billing = ml_order.get('buyer', {}).get('billing_info', {})
            if buyer_billing:
                b_name = buyer_billing.get('name')
                b_last = buyer_billing.get('last_name')
                if b_name:
                    nome_completo = f"{b_name} {b_last or ''}".strip()

        # 3. Fallback final para os dados gerais do comprador (first_name, last_name ou nickname)
        if not nome_completo:
            nome = ml_order.get('buyer', {}).get('first_name')
            sobrenome = ml_order.get('buyer', {}).get('last_name')
            nome_completo = f"{nome or ''} {sobrenome or ''}".strip()
            if not nome_completo:
                nome_completo = ml_order.get('buyer', {}).get('nickname')

        nome_razao_seguro = (nome_completo or "CLIENTE MERCADO LIVRE").strip().upper()[:255] or "CLIENTE MERCADO LIVRE"

        # 2. Verifica se cliente existe (exclui documentos dummy 00000000000 / 00000000000000)
        cliente = find_cadastro_by_cpf_cnpj(self.db, self.id_empresa, doc_number)

        if not cliente and doc_number in DUMMY_CPF_CNPJS and nome_razao_seguro != "CLIENTE MERCADO LIVRE":
            cliente = self.db.query(models.Cadastro).filter(
                func.upper(func.trim(models.Cadastro.nome_razao)) == nome_razao_seguro,
                models.Cadastro.id_empresa == self.id_empresa,
                models.Cadastro.tipo_cadastro == CadastroTipoCadastroEnum.cliente,
            ).first()

        addr = self._extract_delivery_address(shipment_details, billing_info)

        if cliente:
            logger.info(f"Cliente {doc_number} já existe no ERP para empresa {self.id_empresa}")
            changed = self._apply_address_to_record(cliente, addr, self._CADASTRO_ADDR_FIELDS)
            if ensure_cadastro_id_sequencial(self.db, cliente, self.id_empresa):
                changed = True
            if uppercase_cadastro_names(cliente, default_nome=nome_razao_seguro, nome_max_len=255):
                changed = True
            if changed:
                try:
                    self.db.commit()
                    self.db.refresh(cliente)
                except Exception:
                    self.db.rollback()
                    raise
            return cliente

        # 3. Se não existe, cria novo
        shipping_addr = (shipment_details or {}).get('receiver_address') or {}

        # Determina tipo de pessoa
        tipo_pessoa = CadastroTipoPessoaEnum.fisica
        if doc_type == 'CNPJ':
            tipo_pessoa = CadastroTipoPessoaEnum.juridica
        elif len(str(doc_number)) > 11:
             tipo_pessoa = CadastroTipoPessoaEnum.juridica

        logger.info(f"Criando novo cliente {doc_number} ({nome_razao_seguro}) para empresa {self.id_empresa}")
        novo_cliente = models.Cadastro(
            id_empresa=self.id_empresa,
            cpf_cnpj=str(doc_number),
            nome_razao=nome_razao_seguro, # Limita tamanho e converte para caixa alta
            fantasia="CLIENTE MERCADO LIVRE",
            tipo_pessoa=tipo_pessoa,
            tipo_cadastro=CadastroTipoCadastroEnum.cliente,
            email=None, 
            telefone="".join(filter(str.isdigit, str(shipping_addr.get('receiver_phone') or '')))[:20],
            
            # Endereço
            cep=addr['cep'],
            logradouro=addr['logradouro'],
            numero=addr['numero'],
            complemento=addr['complemento'],
            cidade=addr['cidade'],
            estado=addr['estado'],
            bairro=addr['bairro'],
            
            indicador_ie=CadastroIndicadorIEEnum.nao_contribuinte,
            situacao=True
        )
        
        self.db.add(novo_cliente)
        try:
            self.db.commit()
            self.db.refresh(novo_cliente)
        except Exception:
            self.db.rollback()
            raise
        logger.info(f"Novo cliente criado com ID ERP: {novo_cliente.id}")
        return novo_cliente

    @staticmethod
    def _extract_attr_value(attributes: Optional[List[dict]], target_ids: tuple) -> Optional[str]:
        """Extrai o primeiro value_name não vazio de uma lista de atributos do ML."""
        if not attributes:
            return None
        for attr in attributes:
            if not isinstance(attr, dict):
                continue
            attr_id = str(attr.get("id") or "").upper()
            attr_name = str(attr.get("name") or "").upper()
            if attr_id in target_ids or attr_name in target_ids:
                val = attr.get("value_name")
                if val is not None and str(val).strip():
                    return str(val).strip()
        return None

    def _extract_gtin_from_ml_item(self, item_data: dict) -> Optional[str]:
        """Extrai GTIN/EAN do item do ML quando disponível."""
        item_info = item_data.get("item") or {}
        for key in ("gtin", "ean"):
            val = item_info.get(key)
            if val is not None and str(val).strip():
                return str(val).strip()
        return self._extract_attr_value(item_info.get("variation_attributes"), ("GTIN", "EAN"))

    async def _extract_sku_from_ml_item(self, item_data: dict, client_http=None) -> str:
        """Extrai o SKU real do item/variação do ML antes de recorrer ao fallback ML-{id}."""
        item_info = item_data.get("item") or {}

        for candidate in (
            item_info.get("seller_sku"),
            item_info.get("seller_custom_field"),
            self._extract_attr_value(item_info.get("variation_attributes"), ("SELLER_SKU", "SKU")),
        ):
            if candidate is not None and str(candidate).strip():
                return str(candidate).strip()

        item_id = item_info.get("id")
        variation_id = item_info.get("variation_id")

        if client_http and item_id:
            if variation_id:
                try:
                    var_resp = await client_http.get(f"{self.base_url}/items/{item_id}/variations/{variation_id}")
                    if var_resp.status_code == 200:
                        var_data = var_resp.json() or {}
                        for candidate in (
                            var_data.get("seller_sku"),
                            var_data.get("seller_custom_field"),
                            self._extract_attr_value(var_data.get("attributes"), ("SELLER_SKU", "SKU")),
                        ):
                            if candidate is not None and str(candidate).strip():
                                return str(candidate).strip()
                except Exception as e:
                    logger.warning(f"Falha ao consultar variação {variation_id} do item {item_id} no ML: {e}")

            try:
                item_resp = await client_http.get(f"{self.base_url}/items/{item_id}")
                if item_resp.status_code == 200:
                    full_item = item_resp.json() or {}
                    for candidate in (
                        full_item.get("seller_custom_field"),
                        self._extract_attr_value(full_item.get("attributes"), ("SELLER_SKU", "SKU")),
                    ):
                        if candidate is not None and str(candidate).strip():
                            return str(candidate).strip()
            except Exception as e:
                logger.warning(f"Falha ao consultar item {item_id} no ML para obter SKU: {e}")

        return f"ML-{item_id}"

    def _find_product_for_ml_item(self, sku: str, item_data: dict) -> Optional[models.Produto]:
        """Busca produto existente no ERP por SKU (case-insensitive), GTIN ou variações."""
        sku_clean = str(sku).strip() if sku else ""

        if sku_clean:
            produto = self.db.query(models.Produto).filter(
                func.lower(models.Produto.sku) == sku_clean.lower(),
                models.Produto.id_empresa == self.id_empresa,
            ).first()
            if produto:
                return produto

        gtin = self._extract_gtin_from_ml_item(item_data)
        if gtin:
            produto = self.db.query(models.Produto).filter(
                models.Produto.gtin == gtin,
                models.Produto.id_empresa == self.id_empresa,
            ).first()
            if produto:
                return produto

        if sku_clean:
            produto = self.db.query(models.Produto).filter(
                models.Produto.id_empresa == self.id_empresa,
                cast(models.Produto.variacoes, String).ilike(f'%"{sku_clean}"%'),
            ).first()
            if produto:
                return produto

        return None

    def _create_product_from_ml_item(self, item_data: dict, sku: str) -> models.Produto:
        """Cria um produto novo baseado nos dados do item do ML"""
        logger.info(f"Criando produto automático para SKU: {sku}")
        
        title = item_data['item'].get('title', 'Produto Importado ML')
        price = float(item_data.get('unit_price', 0))
        
        novo_produto = models.Produto(
            id_empresa=self.id_empresa,
            sku=sku,
            descricao=title[:255],
            unidade=models.ProdutoUnidadeEnum.un,
            tipo_produto=models.ProdutoTipoEnum.mercadoria_revenda,
            preco=price,
            custo=0,
            situacao=True,
            origem=models.ProdutoOrigemEnum.nacional
        )
        
        self.db.add(novo_produto)
        try:
            self.db.commit()
            self.db.refresh(novo_produto)
        except Exception:
            self.db.rollback()
            raise
        return novo_produto

    def _find_or_create_carrier(self, shipment_details: dict) -> models.Cadastro:
        """Busca ou cria transportadora com lógica avançada de assemelhação para ME1 e ME2"""
        if not shipment_details:
            return None

        # Extração de campos nativos do ML
        logistic_type = shipment_details.get('logistic_type')
        tracking_method = shipment_details.get('tracking_method')
        mode = shipment_details.get('mode')
        carrier_info = shipment_details.get('carrier_info')
        shipping_option = shipment_details.get('shipping_option') or {}

        carrier_name = None

        # 1. Prioridade: carrier_info estruturado
        if carrier_info:
            if isinstance(carrier_info, str):
                carrier_name = carrier_info
            elif isinstance(carrier_info, dict):
                carrier_name = carrier_info.get('description') or carrier_info.get('new_description')

        # 2. Se for ME1 (Logística Própria), valida pelo método de rastreio
        if not carrier_name and mode == 'me1':
            if tracking_method and tracking_method not in ['common_carrier', 'custom']:
                carrier_name = tracking_method.title() 

        # 3. Tenta pelo nome da opção selecionada pelo comprador
        if not carrier_name and shipping_option:
            opt_name = shipping_option.get('name', '')
            termos_genericos = ['normal', 'expresso', 'express', 'standard', 'grátis', 'super expresso']
            if opt_name and opt_name.lower() not in termos_genericos:
                carrier_name = opt_name

        # 4. Fallbacks baseados no tipo de logística interna do ML
        if not carrier_name:
            if logistic_type == 'fulfillment':
                carrier_name = "Mercado Livre Full"
            elif logistic_type == 'cross_docking':
                carrier_name = "Mercado Envíos (Coleta)"
            elif logistic_type == 'drop_off':
                carrier_name = "Mercado Envíos (Agência)"
            elif mode == 'me2':
                carrier_name = "Mercado Envíos"
            else:
                carrier_name = "Transportadora Padrão"

        carrier_name = str(carrier_name).strip()
        
        # --- ESTRATÉGIA DE ASSEMLHAÇÃO / NORMALIZAÇÃO ---
        normalized_lower = carrier_name.lower()
        search_terms = [carrier_name] # Lista de variações aceitáveis para o banco

        # Se for qualquer variação de logística oficial do ML, mira nos termos core do seu ERP
        if any(x in normalized_lower for x in ["mercado livre", "mercado envios", "meli"]):
            search_terms.extend(["Mercado Envios", "Mercado Livre", "MercadoLivre"])
        
        # Se for Correios
        elif "correios" in normalized_lower or "ect" in normalized_lower:
            search_terms.extend(["Correios", "ECT", "Empresa Brasileira de Correios"])
            
        # Para transportadoras ME1 de terceiros (ex: remove " - SP" de "Rodonaves - SP")
        else:
            clean_name = re.sub(r'\s*-\s*.*', '', carrier_name).strip()
            if clean_name and clean_name != carrier_name:
                search_terms.append(clean_name)

        # --- CONSULTA DINÂMICA COM OR NO BANCO ---
        from sqlalchemy import or_
        
        # Monta os filtros de aproximação baseados nos termos mapeados
        or_conditions = []
        for term in search_terms:
            or_conditions.append(models.Cadastro.nome_razao.ilike(f"%{term}%"))
            or_conditions.append(models.Cadastro.fantasia.ilike(f"%{term}%"))

        carrier = self.db.query(models.Cadastro).filter(
            models.Cadastro.tipo_cadastro == CadastroTipoCadastroEnum.transportadora,
            models.Cadastro.id_empresa == self.id_empresa,
            models.Cadastro.situacao == True,
            or_(*or_conditions)
        ).first()

        if carrier:
            logger.info(f"Transportadora vinculada com sucesso no ERP: '{carrier.nome_razao}' para o envio do ML '{carrier_name}'")
            changed = ensure_cadastro_id_sequencial(self.db, carrier, self.id_empresa)
            if uppercase_cadastro_names(carrier):
                changed = True
            if changed:
                try:
                    self.db.commit()
                    self.db.refresh(carrier)
                except Exception:
                    self.db.rollback()
                    raise
            return carrier

        # --- FALLBACK: CRIA SE NÃO EXISTIR ---
        # Garante o fluxo criando uma entidade limpa baseada no termo core principal encontrado
        display_name = ("MERCADO ENVIOS" if "Mercado Envios" in search_terms else carrier_name.upper())[:100]
        
        logger.warning(f"Nenhuma transportadora compatível encontrada no ERP para '{carrier_name}'. Criando registro virtual.")
        new_carrier = models.Cadastro(
            id_empresa=self.id_empresa,
            cpf_cnpj='00000000000000',  # Dummy fiscal padrão para e-commerce
            nome_razao=display_name,
            fantasia=display_name,
            tipo_cadastro=CadastroTipoCadastroEnum.transportadora,
            tipo_pessoa=CadastroTipoPessoaEnum.juridica,
            situacao=True,
            criar_pedido_intelipost=False,
            cep="00000-000",
            logradouro="Endereço Virtual Logística ML",
            numero="S/N",
            cidade="Indefinida",
            estado=models.EstadoEnum.SP
        )
        self.db.add(new_carrier)
        try:
            self.db.commit()
            self.db.refresh(new_carrier)
        except Exception:
            self.db.rollback()
            raise
        return new_carrier

    def _extract_weight_from_item(self, item_ml: dict) -> float:
        """
        Tenta extrair o peso (em KG) dos atributos do item do ML.
        Procura por IDs comuns de atributos de peso (ex: 'WEIGHT', 'PACKAGE_WEIGHT').
        """
        weight_kg = 0.0
        attributes = item_ml.get('item', {}).get('attributes', []) or []
        
        for attr in attributes:
            # IDs comuns para peso no ML
            if attr.get('id') in ['WEIGHT', 'PACKAGE_WEIGHT', 'NET_WEIGHT']:
                val = attr.get('value_name')
                if val:
                    try:
                        # Ex: "200 g" ou "1 kg"
                        parts = val.split()
                        if len(parts) == 2:
                            numero = float(parts[0].replace(',', '.'))
                            unidade = parts[1].lower()
                            if 'kg' in unidade:
                                weight_kg = numero
                            elif 'g' in unidade:
                                weight_kg = numero / 1000
                            elif 'lb' in unidade:
                                weight_kg = numero * 0.453592
                        # Se achou, para o loop (prioriza peso da embalagem se houver)
                        if attr.get('id') == 'PACKAGE_WEIGHT': 
                            break
                    except:
                        pass
        return weight_kg

    def _map_payment_method(self, payments_data: list) -> FiscalPagamentoEnum:
        """
        Mapeia os tipos de pagamento do ML para os da NFe (Sefaz).
        """
        if not payments_data:
            return FiscalPagamentoEnum.sem_pagamento

        # 1. Prioriza pagamentos aprovados e pega o de maior valor
        approved = [p for p in payments_data if p.get('status') == 'approved']
        if approved:
            target = max(approved, key=lambda x: float(x.get('transaction_amount', 0)))
        else:
            target = payments_data[0] # Fallback

        # Normaliza para string e lower case para evitar erro
        pay_type = str(target.get('payment_type_id') or target.get('payment_type') or '').lower()
        pay_method = str(target.get('payment_method_id') or '').lower()

        # LOG DEBUG ESSENCIAL PARA DESCOBRIR O QUE O ML MANDOU
        logger.info(f"DEBUG PAGAMENTO ML - Type: {pay_type} | Method: {pay_method}")

        # --- Lógica de Mapeamento ---

        # PIX (O ML pode retornar como 'bank_transfer' com method 'pix' ou 'pec')
        if 'bank_transfer' in pay_type or 'pix' in pay_method:
            return FiscalPagamentoEnum.pix  # 17

        # Cartão de Crédito
        if 'credit_card' in pay_type:
            return FiscalPagamentoEnum.cartao_credito # 03

        # Cartão de Débito
        if 'debit_card' in pay_type or 'prepaid_card' in pay_type:
            return FiscalPagamentoEnum.cartao_debito # 04

        # Boleto
        if 'ticket' in pay_type or 'bolbradesco' in pay_method:
            return FiscalPagamentoEnum.boleto_bancario # 15

        # Saldo em Conta (Account Money)
        # Contadores geralmente pedem para usar 99 (Outros) ou 05 (Crédito Loja).
        # Vamos manter 99 (Outros) pois é o mais seguro fiscalmente para "Saldo Virtual".
        if 'account_money' in pay_type:
            return FiscalPagamentoEnum.outros # 99

        # Fallback
        return FiscalPagamentoEnum.outros # 99

    async def import_order(self, order_id_ml: str):
        """Lógica principal de importação com dados completos de frete"""
        logger.info(f"Iniciando importação detalhada do pedido ML {order_id_ml}")

        # 1. Verifica duplicidade
        search_str = f"{order_id_ml}"
        exists = self.db.query(models.Pedido).filter(
            models.Pedido.observacao.contains(search_str),
            models.Pedido.id_empresa == self.id_empresa,
            models.Pedido.situacao != 'cancelado'
        ).first()
        if exists:
            logger.info(f"Pedido {order_id_ml} já importado.")
            raise HTTPException(status_code=409, detail=f"Pedido {order_id_ml} já importado.")

        client_http = await self.get_client()
        
        # 2. Busca dados do Pedido e Envio
        try:
            order_resp = await client_http.get(f"{self.base_url}/orders/{order_id_ml}")
            order_resp.raise_for_status()
            ml_order = order_resp.json()
            logger.info(f"Resultado da busca do pedido {order_id_ml} na API do Mercado Livre: {json.dumps(ml_order, default=str)}")
            
            shipping_data = ml_order.get('shipping') or {}
            ship_id = shipping_data.get('id')
            shipment_details = {}
            billing_info = {}

            # Busca Shipment (Detalhes do Frete)
            if ship_id:
                try:
                    ship_resp = await client_http.get(f"{self.base_url}/shipments/{ship_id}")
                    if ship_resp.status_code == 200:
                        shipment_details = ship_resp.json()
                    else:
                        logger.warning(f"Erro ao buscar shipment {ship_id}: {ship_resp.status_code}")
                except Exception as e:
                    logger.warning(f"Falha na requisição de shipment: {e}")

            # Busca Billing Info (Dados Fiscais/CPF)
            try:
                billing_resp = await client_http.get(f"{self.base_url}/orders/{order_id_ml}/billing_info")
                if billing_resp.status_code == 200:
                    billing_info = billing_resp.json().get('billing_info', {})
            except:
                pass
            if not billing_info:
                buyer_billing = ml_order.get('buyer', {}).get('billing_info')
                if isinstance(buyer_billing, dict) and buyer_billing:
                    billing_info = buyer_billing

        except Exception as e:
            logger.exception(f"Erro fatal ao buscar dados ML: {e}")
            raise HTTPException(status_code=400, detail="Erro de comunicação com Mercado Livre")

        # 3. Busca ou Cria Cliente
        cliente_erp = self._find_or_create_customer(ml_order, shipment_details, billing_info)
        addr = self._extract_delivery_address(shipment_details, billing_info, allow_viacep_all_fields=True)
        addr = self._merge_address_with_customer_fallback(addr, cliente_erp)

        # 4. Processa Itens e Calcula Peso Total
        itens_erp = []
        total_produtos = 0.0
        total_ipi_global = 0.0
        peso_bruto_total = 0.0
        
        for item in ml_order.get('order_items', []):
            sku = await self._extract_sku_from_ml_item(item, client_http=client_http)
            produto = self._find_product_for_ml_item(sku, item)

            if not produto:
                produto = self._create_product_from_ml_item(item, sku)

            # --- Lógica de Peso ---
            # 1. Tenta pegar peso do cadastro do produto no ERP
            peso_unitario = float(produto.peso) if produto.peso else 0.0
            
            # 2. Se for zero, tenta extrair dos atributos do JSON do ML (agora em tempo real)
            if peso_unitario == 0:
                peso_unitario = self._extract_weight_from_item(item)

            qtd = int(float(item['quantity']))
            preco_unit = float(item['unit_price'])
            subtotal = preco_unit * qtd
            
            peso_bruto_total += (peso_unitario * qtd)
            total_produtos += subtotal

            # --- Lógica de IPI e Totais Detalhados (IPI automático desativado na importação) ---
            ipi_aliquota = 0.0
            valor_ipi = 0.0
            total_com_ipi = subtotal
            total_ipi_global = 0.0

            itens_erp.append({
                "id_produto": produto.id_sequencial if produto.id_sequencial is not None else produto.id,
                "sku": produto.sku,
                "descricao": produto.descricao,
                "gtin": produto.gtin or "SEM GTIN",
                "ncm": produto.ncm,
                "unidade": produto.unidade.value if hasattr(produto.unidade, 'value') else str(produto.unidade),
                "quantidade": qtd,
                "valor_unitario": preco_unit,
                "subtotal": subtotal,
                "peso_unitario": peso_unitario,
                "ipi_aliquota": ipi_aliquota,
                "valor_ipi": valor_ipi,
                "total_com_ipi": total_com_ipi
            })

        # 5. Processamento Detalhado do Frete (O PULO DO GATO)
        valor_frete = 0.0
        modalidade_frete = PedidoModalidadeFreteEnum.sem_frete
        data_entrega = None
        transportadora_id = None
        
        # Dados de Volumes
        volumes_qtd = 0
        volumes_especie = None
        volumes_marca = None
        
        # Extração de Custos
        shipping_option = shipment_details.get('shipping_option') or {}
        
        # Tenta pegar o custo do objeto detalhado de envio (shipment_details) - ONDE ESTÁ O 112.46
        cost_shipment = shipping_option.get('cost')
        
        # Tenta pegar do objeto do pedido (fallback)
        cost_order = ml_order.get('shipping', {}).get('cost')

        # Lógica de Prioridade
        if cost_shipment is not None:
            valor_frete = float(cost_shipment)
        elif cost_order is not None:
            valor_frete = float(cost_order)

        # Definição da Modalidade (FOB vs CIF)
        # Forçado para CIF (0) conforme regra de negócio (99.99% dos casos)
        modalidade_frete = PedidoModalidadeFreteEnum.cif

        logger.info(f"Frete Calculado: R$ {valor_frete} (Modalidade: {modalidade_frete.value})")

        # Data de Entrega
        est_time = shipping_option.get('estimated_delivery_time') or {}
        est_date_str = est_time.get('date')
        if est_date_str:
            try:
                data_entrega = datetime.fromisoformat(est_date_str.replace('Z', '+00:00')).date()
            except ValueError:
                pass

        # Transportadora
        carrier_erp = self._find_or_create_carrier(shipment_details)
        transportadora_id = carrier_erp.id_sequencial if carrier_erp else None
            
        # --- Preenchimento de Campos de Volumes (Logística) ---
        tracking_number = shipment_details.get('tracking_number')
        
        if tracking_number or shipment_details.get('status'):
            # Se tem rastreio ou status de envio, assumimos ao menos 1 volume
            volumes_qtd = 1 
            volumes_especie = "VOLUME"
            
            # Marca vazia na importação
            volumes_marca = None
        else:
            # Produto digital ou a combinar
            volumes_qtd = 0
            volumes_especie = None

        # Total do Pedido
        # Se for FOB, o valor do frete soma ao total da nota. Se for CIF, já está embutido ou é por conta da casa.
        total_pedido = total_produtos + total_ipi_global
        if modalidade_frete == PedidoModalidadeFreteEnum.fob:
            total_pedido += valor_frete

        # Observações ricas
        pack_id = ml_order.get('pack_id')
        if pack_id:
            obs_text = f"Pedido ML: {pack_id} | ID: {ml_order['id']} | Comprador: {ml_order['buyer']['nickname']}"
        else:
            obs_text = f"Pedido ML: {ml_order['id']} | Comprador: {ml_order['buyer']['nickname']}"
            
        if tracking_number:
            obs_text += f" | Rastreio: {tracking_number}"
        if shipping_option.get('name'):
            obs_text += f" | Serviço: {shipping_option.get('name')}"
        if shipment_details.get('logistic_type'):
            obs_text += f" | Logística: {shipment_details.get('logistic_type')}"
        
        # Identifica se não há endereço para marcar como "A Combinar"
        if not shipment_details.get('receiver_address') and not any(addr.values()):
            obs_text += " | Entrega a Combinar"

        # --- DETERMINAÇÃO DO PAGAMENTO ---
        payments_list = ml_order.get('payments', [])
        
        # LOG BRUTO PARA DEBUG (Se der erro de novo, me mande esse log)
        logger.info(f"DEBUG PAYMENTS JSON: {json.dumps(payments_list, default=str)}")
        
        forma_pagamento = self._map_payment_method(payments_list)
        logger.info(f"Pagamento detectado no ERP: {forma_pagamento.description if forma_pagamento else 'N/A'}")

        # --- MELHORIA NA OBSERVAÇÃO E PAGAMENTO ---
        # Adiciona detalhe do pagamento na obs se for algo específico
        pagamento_descricao_erp = None
        if payments_list:
            # Pega o primeiro pagamento relevante
            p_resumo = payments_list[0]
            metodo_real = p_resumo.get('payment_method_id', '').upper()
            tipo_real = p_resumo.get('payment_type_id', '')
            
            # Se a forma mapeada for "Outros", preenchemos o campo específico para a NFe
            if forma_pagamento == FiscalPagamentoEnum.outros:
                pagamento_descricao_erp = f"{metodo_real} ({tipo_real})"
                obs_text += f" | Pagamento: {pagamento_descricao_erp}"
            elif forma_pagamento == FiscalPagamentoEnum.cartao_credito:
                # Ex: Cartão: VISA
                obs_text += f" | Cartão: {metodo_real}"

        # Verifica se já existe um pedido importado com o mesmo pack_id
        pack_id = ml_order.get('pack_id')
        if pack_id:
            search_pack = f"Pedido ML: {pack_id}"
            existing_pedido = self.db.query(models.Pedido).filter(
                models.Pedido.observacao.contains(search_pack),
                models.Pedido.id_empresa == self.id_empresa,
                models.Pedido.situacao != 'cancelado'
            ).first()

            if existing_pedido:
                logger.info(f"Encontrado pedido existente {existing_pedido.id} com o mesmo pack_id {pack_id}. Unificando itens...")
                # Unifica itens
                current_items = list(existing_pedido.itens) if existing_pedido.itens else []
                for new_item in itens_erp:
                    found = False
                    for existing_item in current_items:
                        if existing_item.get('id_produto') == new_item['id_produto'] and existing_item.get('valor_unitario') == new_item['valor_unitario']:
                            existing_item['quantidade'] += new_item['quantidade']
                            existing_item['subtotal'] = round(existing_item['subtotal'] + new_item['subtotal'], 2)
                            existing_item['valor_ipi'] = round(float(existing_item.get('valor_ipi') or 0.0) + new_item['valor_ipi'], 2)
                            existing_item['total_com_ipi'] = round(existing_item['subtotal'] + existing_item['valor_ipi'], 2)
                            found = True
                            break
                    if not found:
                        current_items.append(new_item)
                existing_pedido.itens = current_items
                from sqlalchemy.orm.attributes import flag_modified
                flag_modified(existing_pedido, "itens")

                # Atualiza volumes e pesos
                peso_bruto_total_merged = (float(existing_pedido.volumes_peso_bruto) if existing_pedido.volumes_peso_bruto else 0.0) + peso_bruto_total
                existing_pedido.volumes_peso_bruto = peso_bruto_total_merged if peso_bruto_total_merged > 0 else None
                existing_pedido.volumes_peso_liquido = peso_bruto_total_merged if peso_bruto_total_merged > 0 else None

                # Atualiza valor de frete (soma se houver frete adicional)
                existing_pedido.valor_frete = float(existing_pedido.valor_frete or 0) + valor_frete
                existing_pedido.total_frete = round(float(existing_pedido.valor_frete or 0.0) + float(existing_pedido.ipi_frete or 0.0), 2)

                # Recalcula total final
                total_prod_merged = sum(float(item['subtotal']) for item in current_items)
                total_ipi_merged = sum(float(item.get('valor_ipi') or 0) for item in current_items)
                
                total_pedido_merged = total_prod_merged + total_ipi_merged
                if existing_pedido.modalidade_frete == PedidoModalidadeFreteEnum.fob:
                    total_pedido_merged += float(existing_pedido.valor_frete or 0)
                existing_pedido.total = total_pedido_merged

                # Atualiza observação para incluir os dois IDs reais do Mercado Livre
                obs = existing_pedido.observacao or ""
                match_id = re.search(r"ID:\s*([\d,\s]+)", obs)
                if match_id:
                    old_ids = match_id.group(1).strip()
                    existing_ids_list = [x.strip() for x in old_ids.split(',')]
                    if order_id_ml not in existing_ids_list:
                        new_ids_str = f"{old_ids}, {order_id_ml}"
                        obs = obs.replace(match_id.group(0), f"ID: {new_ids_str}")
                else:
                    obs += f" | ID: {order_id_ml}"
                existing_pedido.observacao = obs

                # Atualiza campos dedicados de integração
                if existing_pedido.meli_order_id:
                    existing_ids = [x.strip() for x in str(existing_pedido.meli_order_id).split(',')]
                    if str(order_id_ml) not in existing_ids:
                        existing_pedido.meli_order_id = f"{existing_pedido.meli_order_id}, {order_id_ml}"
                else:
                    existing_pedido.meli_order_id = str(order_id_ml)
                if not existing_pedido.meli_pack_id and pack_id:
                    existing_pedido.meli_pack_id = str(pack_id)
                if not existing_pedido.meli_shipment_id and ship_id:
                    existing_pedido.meli_shipment_id = str(ship_id)
                if not existing_pedido.meli_tracking_number and tracking_number:
                    existing_pedido.meli_tracking_number = tracking_number
                if not existing_pedido.meli_logistic_type and shipment_details.get('logistic_type'):
                    existing_pedido.meli_logistic_type = shipment_details.get('logistic_type')
                if not existing_pedido.meli_shipping_service and shipping_option.get('name'):
                    existing_pedido.meli_shipping_service = shipping_option.get('name')
                if shipment_details.get('status'):
                    existing_pedido.meli_status_envio = str(shipment_details.get('status'))

                self._sync_delivery_address_from_shipment(existing_pedido, shipment_details, billing_info)

                self.db.add(existing_pedido)
                self.db.commit()
                self.db.refresh(existing_pedido)
                logger.info(f"Pedido unificado com sucesso no ID ERP {existing_pedido.id}")
                return existing_pedido

        # 6. Criação do Pedido
        data_ml = datetime.fromisoformat(ml_order['date_created'].replace('Z', '+00:00'))
        
        novo_pedido = models.Pedido(
            id_empresa=self.id_empresa,
            id_cliente=cliente_erp.id_sequencial,
            id_vendedor=self.config.vendedor_padrao_id,
            situacao=self.config.situacao_pedido_inicial or PedidoSituacaoEnum.orcamento,
            data_orcamento=data_ml.date(),
            data_validade=data_ml.date(),
            data_entrega=data_entrega,
            origem_venda="Mercado Livre",
            
            # --- CAMPOS DEDICADOS MERCADO LIVRE ---
            meli_order_id=str(ml_order['id']),
            meli_pack_id=str(pack_id) if pack_id else None,
            meli_shipment_id=str(ship_id) if ship_id else None,
            meli_buyer_nickname=ml_order.get('buyer', {}).get('nickname'),
            meli_tracking_number=tracking_number,
            meli_logistic_type=shipment_details.get('logistic_type'),
            meli_shipping_service=shipping_option.get('name'),
            meli_status_envio=str(shipment_details.get('status')) if shipment_details.get('status') else None,

            # --- DADOS FINANCEIROS E TOTAIS ---
            total=total_pedido,
            pagamento=forma_pagamento,
            pagamento_descricao=pagamento_descricao_erp,
            caixa_destino_origem=self.config.caixa_padrao,
            
            # --- DADOS DE FRETE COMPLETOS ---
            valor_frete=valor_frete,
            ipi_frete=0.0,
            total_frete=round(valor_frete, 2),
            modalidade_frete=modalidade_frete,
            id_transportadora=transportadora_id,
            
            # --- ENDEREÇO DE ENTREGA IMPORTADO DO ML ---
            endereco_cep=addr['cep'],
            endereco_logradouro=addr['logradouro'],
            endereco_numero=addr['numero'],
            endereco_complemento=addr['complemento'],
            endereco_cidade=addr['cidade'],
            endereco_estado=addr['estado'],
            endereco_bairro=addr['bairro'],
            
            # Veículo (ML não fornece placa, deixamos NULL)
            veiculo_placa=None, 
            veiculo_uf=None,
            
            # Volumes e Pesos
            volumes_quantidade=volumes_qtd,
            volumes_especie=volumes_especie,
            volumes_marca=volumes_marca,
            volumes_numeracao=None, # ML não manda numeração sequencial de volume
            volumes_peso_bruto=peso_bruto_total if peso_bruto_total > 0 else None,
            volumes_peso_liquido=peso_bruto_total if peso_bruto_total > 0 else None, # Assumindo liq = bruto se não tiver info

            itens=itens_erp,
            observacao=obs_text
        )

        logger.info(f"Salvando pedido {order_id_ml} no ERP para empresa {self.id_empresa}")
        self.db.add(novo_pedido)
        try:
            self.db.commit()
            self.db.refresh(novo_pedido)
        except Exception:
            self.db.rollback()
            raise
        
        logger.info(f"Pedido {order_id_ml} importado com frete completo. ID ERP: {novo_pedido.id}")
        return novo_pedido

    async def _resolve_all_ml_ids(self, client, order_id_ml: str):
        """
        Resolve todos os IDs (order_id, pack_id, shipment_id) a partir de qualquer ID do Mercado Livre.
        """
        logger.info(f"Resolvendo estrutura de IDs ML para: {order_id_ml}")
        ids = {
            "order_id": None,
            "pack_id": None,
            "shipment_id": None
        }

        # 1. Tenta como Order ID
        try:
            order_resp = await client.get(f"{self.base_url}/orders/{order_id_ml}")
            if order_resp.status_code == 200:
                order_data = order_resp.json()
                ids["order_id"] = str(order_data.get('id'))
                if order_data.get('pack_id'):
                    ids["pack_id"] = str(order_data.get('pack_id'))
                ship_id = order_data.get('shipping', {}).get('id')
                if ship_id:
                    ids["shipment_id"] = str(ship_id)
                logger.info(f"IDs resolvidos via Order: {ids}")
                return ids
        except Exception as e:
            logger.debug(f"Falha ao resolver como Order ID: {e}")

        # 2. Tenta como Pack ID
        try:
            pack_resp = await client.get(f"{self.base_url}/packs/{order_id_ml}")
            if pack_resp.status_code == 200:
                pack_data = pack_resp.json()
                ids["pack_id"] = str(order_id_ml)
                orders = pack_data.get('orders', [])
                if orders:
                    first_order_id = orders[0].get('id')
                    if first_order_id:
                        ids["order_id"] = str(first_order_id)
                        try:
                            order_resp = await client.get(f"{self.base_url}/orders/{first_order_id}")
                            if order_resp.status_code == 200:
                                ship_id = order_resp.json().get('shipping', {}).get('id')
                                if ship_id:
                                    ids["shipment_id"] = str(ship_id)
                        except:
                            pass
                logger.info(f"IDs resolvidos via Pack: {ids}")
                return ids
        except Exception as e:
            logger.debug(f"Falha ao resolver como Pack ID: {e}")

        # 3. Tenta como Shipment ID
        try:
            ship_resp = await client.get(f"{self.base_url}/shipments/{order_id_ml}")
            if ship_resp.status_code == 200:
                ship_data = ship_resp.json()
                ids["shipment_id"] = str(order_id_ml)
                if ship_data.get('order_id'):
                    ids["order_id"] = str(ship_data.get('order_id'))
                logger.info(f"IDs resolvidos via Shipment: {ids}")
                return ids
        except Exception as e:
            logger.debug(f"Falha ao resolver como Shipment ID: {e}")

        # Fallback se nada respondeu 200
        ids["order_id"] = str(order_id_ml)
        return ids

    async def _resolve_shipment_id(self, client, order_id_ml: str):
        """
        Método de compatibilidade para obter apenas o shipment_id.
        """
        all_ids = await self._resolve_all_ml_ids(client, order_id_ml)
        return all_ids.get("shipment_id")

    async def upload_xml(
        self,
        order_id_ml: str,
        xml_content: str,
        chave_acesso: str = None,
        numero_nf: str = None,
        data_emissao: str = None
    ):
        """
        Envia o XML da NFe para o Mercado Livre utilizando estratégias adaptativas
        para Mercado Envios (ME2) e Envio Próprio / Outras Transportadoras (Custom, ME1, Packs, etc.).
        """
        if settings.ENVIRONMENT != "production":
            logger.info(f"Simulando upload de XML para pedido ML {order_id_ml} (Ambiente: {settings.ENVIRONMENT})")
            return {"status": "success", "message": "Simulado: XML enviado (Ambiente de Testes)"}

        logger.info(f"Iniciando upload de XML para pedido ML {order_id_ml}")
        client = await self.get_client()

        # 1. Parse de metadados do XML se ausentes
        xml_str = xml_content if isinstance(xml_content, str) else xml_content.decode('utf-8')
        xml_str = xml_str.strip()
        if not xml_str.startswith('<?xml'):
            xml_str = '<?xml version="1.0" encoding="UTF-8"?>' + xml_str
        xml_bytes = xml_str.encode('utf-8')

        serie = "1"
        try:
            if not chave_acesso:
                ch_match = re.search(r"<chNFe>([^<]+)</chNFe>", xml_str)
                if ch_match:
                    chave_acesso = ch_match.group(1)
                else:
                    id_match = re.search(r'infNFe\s+Id="NFe([^"]+)"', xml_str)
                    if id_match:
                        chave_acesso = id_match.group(1)

            if not numero_nf:
                n_nf_match = re.search(r"<nNF>([^<]+)</nNF>", xml_str)
                if n_nf_match:
                    numero_nf = n_nf_match.group(1)

            s_match = re.search(r"<serie>([^<]+)</serie>", xml_str)
            if s_match:
                serie = s_match.group(1)

            if not data_emissao:
                dh_emi_match = re.search(r"<dhEmi>([^<]+)</dhEmi>", xml_str)
                if dh_emi_match:
                    dh_emi = dh_emi_match.group(1)
                    if "." not in dh_emi:
                        tz_match = re.search(r"([+-]\d{2}:\d{2}|Z)$", dh_emi)
                        if tz_match:
                            tz = tz_match.group(1)
                            base_time = dh_emi[:-len(tz)]
                            data_emissao = f"{base_time}.000{tz}"
                        else:
                            data_emissao = f"{dh_emi}.000"
                    else:
                        data_emissao = dh_emi
                else:
                    data_emissao = datetime.now().isoformat()
        except Exception as parse_err:
            logger.warning(f"Erro ao extrair metadados do XML no upload_xml: {parse_err}")

        # 2. Resolve a estrutura completa de IDs
        resolved_ids = await self._resolve_all_ml_ids(client, order_id_ml)
        shipment_id = resolved_ids.get("shipment_id")
        pack_id = resolved_ids.get("pack_id")
        order_id = resolved_ids.get("order_id") or order_id_ml

        logger.info(f"Tentando upload XML Mercado Livre com IDs: shipment_id={shipment_id}, pack_id={pack_id}, order_id={order_id}")

        params = {"siteId": "MLB"}
        errors_logged = []

        def is_already_sent_response(resp_status: int, resp_text: str) -> bool:
            txt = resp_text.lower()
            if resp_status in [400, 409] and any(k in txt for k in ["already", "duplicat", "salva", "gerada", "existente"]):
                return True
            return False

        def check_biller_error(resp_status: int, resp_text: str):
            txt = resp_text.lower()
            if resp_status == 403 and ("biller" in txt or "not_allowed" in txt or "access denied" in txt):
                return {"status": "warning", "message": "Upload ignorado: Sua conta está configurada para usar o Faturador do Mercado Livre ou envio não permitido para esta modalidade."}
            return None

        # --- ESTRATÉGIA 1: POST /shipments/{shipment_id}/invoice_data com Raw XML (Content-Type: application/xml) ---
        if shipment_id:
            try:
                url_ship = f"{self.base_url}/shipments/{shipment_id}/invoice_data"
                logger.debug(f"Tentativa 1 (Raw application/xml): {url_ship}")
                resp1 = await client.post(url_ship, content=xml_bytes, headers={"Content-Type": "application/xml"}, params=params)
                
                biller_warn = check_biller_error(resp1.status_code, resp1.text)
                if biller_warn:
                    return biller_warn

                if resp1.status_code in [200, 201]:
                    logger.info(f"✅ XML anexado com sucesso via raw application/xml (shipment {shipment_id})")
                    return {"status": "success"}
                elif is_already_sent_response(resp1.status_code, resp1.text):
                    logger.warning(f"XML já consta no ML para shipment {shipment_id}")
                    return {"status": "already_sent"}
                else:
                    err_str = f"Raw application/xml ({resp1.status_code}): {resp1.text}"
                    errors_logged.append(err_str)
                    logger.debug(f"Tentativa 1 não concluída: {err_str}")
            except Exception as e:
                logger.debug(f"Exceção na tentativa 1: {e}")
                errors_logged.append(f"Raw application/xml erro interno: {e}")

        # --- ESTRATÉGIA 2: POST /shipments/{shipment_id}/invoice_data com Raw XML (Content-Type: text/xml) ---
        if shipment_id:
            try:
                url_ship_txt = f"{self.base_url}/shipments/{shipment_id}/invoice_data"
                logger.debug(f"Tentativa 2 (Raw text/xml): {url_ship_txt}")
                resp2 = await client.post(url_ship_txt, content=xml_bytes, headers={"Content-Type": "text/xml; charset=utf-8"}, params=params)
                
                biller_warn = check_biller_error(resp2.status_code, resp2.text)
                if biller_warn:
                    return biller_warn

                if resp2.status_code in [200, 201]:
                    logger.info(f"✅ XML anexado com sucesso via raw text/xml (shipment {shipment_id})")
                    return {"status": "success"}
                elif is_already_sent_response(resp2.status_code, resp2.text):
                    logger.warning(f"XML já consta no ML para shipment {shipment_id}")
                    return {"status": "already_sent"}
                else:
                    err_str = f"Raw text/xml ({resp2.status_code}): {resp2.text}"
                    errors_logged.append(err_str)
                    logger.debug(f"Tentativa 2 não concluída: {err_str}")
            except Exception as e:
                logger.debug(f"Exceção na tentativa 2: {e}")
                errors_logged.append(f"Raw text/xml erro interno: {e}")

        # --- ESTRATÉGIA 3: POST /packs/{pack_id}/fiscal_documents com Multipart (Apenas quando pack_id existe) ---
        if pack_id:
            try:
                url_pack_mp = f"{self.base_url}/packs/{pack_id}/fiscal_documents"
                logger.debug(f"Tentativa 3 (Pack Multipart): {url_pack_mp}")
                files = {
                    'fiscal_document': ('nfe.xml', xml_bytes, 'application/xml')
                }
                resp4 = await client.post(url_pack_mp, files=files, params=params)
                
                biller_warn = check_biller_error(resp4.status_code, resp4.text)
                if biller_warn:
                    return biller_warn

                if resp4.status_code in [200, 201]:
                    logger.info(f"✅ XML anexado com sucesso via multipart em pack {pack_id}")
                    return {"status": "success"}
                elif is_already_sent_response(resp4.status_code, resp4.text):
                    return {"status": "already_sent"}
                else:
                    err_str = f"Pack Fiscal Documents ({resp4.status_code}): {resp4.text}"
                    errors_logged.append(err_str)
                    logger.debug(f"Tentativa 3 não concluída: {err_str}")
            except Exception as e:
                logger.debug(f"Exceção na tentativa 3: {e}")
                errors_logged.append(f"Pack Fiscal Documents erro interno: {e}")

        # Se todas as tentativas válidas falharam
        main_error = errors_logged[0] if errors_logged else "Envio recusado pelo Mercado Livre"
        all_details = " | ".join(errors_logged)
        logger.error(f"❌ Todas as tentativas de upload de XML para o pedido ML {order_id_ml} falharam. Detalhes: {all_details}")
        return {"status": "error", "message": f"Erro na API do Mercado Livre ao anexar XML da NF-e: {main_error}"}

    def _extract_ml_ids_from_pedido(self, pedido):
        """
        Extrai os IDs do Mercado Livre do pedido (order_id, pack_id, shipment_id),
        com fallback inteligente para extração a partir do campo 'observacao'
        caso as colunas dedicadas ainda não tenham sido preenchidas.
        Retorna uma lista de identificadores únicos com prioridade para shipment_id.
        """
        ids = []
        if getattr(pedido, 'meli_shipment_id', None):
            s_id = str(pedido.meli_shipment_id).strip()
            if s_id and s_id not in ids:
                ids.append(s_id)
        if getattr(pedido, 'meli_pack_id', None):
            for part in str(pedido.meli_pack_id).split(','):
                clean = part.strip()
                if clean and clean not in ids:
                    ids.append(clean)
        if getattr(pedido, 'meli_order_id', None):
            for part in str(pedido.meli_order_id).split(','):
                clean = part.strip()
                if clean and clean not in ids:
                    ids.append(clean)

        # Fallback para parsing de observacao
        if not ids and getattr(pedido, 'observacao', None):
            obs = pedido.observacao
            m_pack_and_id = re.search(r"Pedido ML:\s*(\d+)\s*\|\s*ID:\s*([\d,\s]+)", obs)
            if m_pack_and_id:
                pack_id = m_pack_and_id.group(1).strip()
                order_id = m_pack_and_id.group(2).strip()
                if pack_id and pack_id not in ids:
                    ids.append(pack_id)
                for o_id in order_id.split(','):
                    clean = o_id.strip()
                    if clean and clean not in ids:
                        ids.append(clean)
                if not pedido.meli_pack_id:
                    pedido.meli_pack_id = pack_id
                if not pedido.meli_order_id:
                    pedido.meli_order_id = order_id
            else:
                m_single_id = re.search(r"Pedido ML:\s*([\d,\s]+)", obs)
                if m_single_id:
                    order_id = m_single_id.group(1).strip()
                    for o_id in order_id.split(','):
                        clean = o_id.strip()
                        if clean and clean not in ids:
                            ids.append(clean)
                    if not pedido.meli_order_id:
                        pedido.meli_order_id = order_id
                else:
                    m_generic_id = re.search(r"(?:Pedido|ID ML:?)\s*(\d{15,})", obs)
                    if m_generic_id:
                        order_id = m_generic_id.group(1).strip()
                        if order_id not in ids:
                            ids.append(order_id)
                        if not pedido.meli_order_id:
                            pedido.meli_order_id = order_id

            m_buyer = re.search(r"Comprador:\s*([^|]+)", obs)
            if m_buyer and not pedido.meli_buyer_nickname:
                pedido.meli_buyer_nickname = m_buyer.group(1).strip()

            m_service = re.search(r"Servi[çc]o:\s*([^|]+)", obs)
            if m_service and not pedido.meli_shipping_service:
                pedido.meli_shipping_service = m_service.group(1).strip()

            m_log = re.search(r"Log[íi]stica:\s*([^|]+)", obs)
            if m_log and not pedido.meli_logistic_type:
                pedido.meli_logistic_type = m_log.group(1).strip()

            if ids:
                self.db.add(pedido)
                self._safe_commit(f"IDs ML extraídos no pedido #{getattr(pedido, 'id', '?')}")

        return ids

    def _safe_commit(self, context: str = "") -> bool:
        """Executa commit com rollback automático em caso de erro para não deixar a sessão em PendingRollbackError."""
        try:
            self.db.commit()
            return True
        except Exception as e:
            try:
                self.db.rollback()
            except Exception:
                pass
            if context:
                logger.warning(f"Erro ao salvar {context}: {e}")
            return False

    def _add_meli_history_entry(self, pedido, entry: dict):
        """Adiciona uma ocorrência ao histórico de eventos do Mercado Livre no pedido (similar ao da Intelipost)."""
        if not pedido:
            return
        from sqlalchemy.orm.attributes import flag_modified
        current = list(pedido.meli_historico) if isinstance(getattr(pedido, 'meli_historico', None), list) else []
        current.append(entry)
        pedido.meli_historico = current
        try:
            flag_modified(pedido, "meli_historico")
        except Exception:
            pass
        self.db.add(pedido)
        if self._safe_commit(f"meli_historico no pedido #{pedido.id}"):
            try:
                self.db.refresh(pedido)
            except Exception:
                pass

    def _get_status_ref_name(self, status: str, substatus: Optional[str] = None) -> str:
        """Retorna o nome de referência amigável do status/substatus no Mercado Livre."""
        if substatus:
            for item in MELI_V2_STATUS_MAP.values():
                if item.get("status") == status and item.get("substatus") == substatus:
                    return item.get("name", f"{status} - {substatus}")
            return f"{status} - {substatus}"
        elif status == "delivered":
            return "Entregue"
        elif status == "shipped":
            return "A caminho"
        elif status == "not_delivered":
            return "Não entregue"
        return str(status or "")

    async def update_shipment_status_by_order(
        self,
        order_id_ml: str,
        erp_status: str,
        tracking_number: str = None,
        target_ml_status: str = None,
        pedido = None,
        processed_shipments: set = None,
        tracking_url: str = None
    ):
        """
        Atualiza o status dos envios no Mercado Livre usando o endpoint oficial V2 (seller_notifications):
        POST https://api.mercadolibre.com/v2/shipments/$SHIPMENT_ID/seller_notifications
        Documentação de referência: https://developers.mercadolivre.com.br/pt_br/status-de-pedidos-rastreamento

        Regras rigorosamente seguidas:
        1. Endpoint V2 com payload JSON contendo payload (service_id, comment, date), status e substatus.
        2. service_id por país: MLB (Brasil) = 11.
        3. Para reportar qualquer substatus de Shipped, primeiro enviamos status 'shipped' com substatus null (A caminho).
        4. delivered e not_delivered são status finalizadores e irreversíveis.
        5. tracking_number e tracking_url vão sempre juntos (ambos ou nenhum).
        6. Gravação de histórico em pedido.meli_historico similar ao webhook da Intelipost.
        """
        client = None
        try:
            client = await self.get_client()

            # 1. Resolve shipment_id e order_id a partir do ID fornecido
            resolved = await self._resolve_all_ml_ids(client, order_id_ml)
            shipment_id = resolved.get("shipment_id")
            resolved_order_id = resolved.get("order_id") or order_id_ml

            if not shipment_id:
                logger.warning(f"ID Mercado Livre {order_id_ml} não possui shipment_id associado.")
                return False

            if processed_shipments is not None:
                if str(shipment_id) in processed_shipments:
                    logger.debug(f"Envio {shipment_id} já foi processado nesta execução. Ignorando chamada redundante.")
                    return True
                processed_shipments.add(str(shipment_id))

            # 2. Busca dados do envio para verificar modalidade, site e status
            ship_resp = await client.get(f"{self.base_url}/shipments/{shipment_id}")
            if ship_resp.status_code != 200:
                logger.error(f"Erro ao buscar envio {shipment_id}: {ship_resp.status_code} - {ship_resp.text}")
                return False

            shipment_details = ship_resp.json()
            mode = str(shipment_details.get('mode') or '').lower()
            site_id = shipment_details.get('site_id') or 'MLB'
            current_status = shipment_details.get('status')
            current_substatus = shipment_details.get('substatus')
            logistic_type = shipment_details.get('logistic_type') or ''

            logger.info(f"Envio {shipment_id} - Mode: '{mode}' | Logistic Type: '{logistic_type}' | Site: '{site_id}' | Status ML Atual: '{current_status}' (substatus: '{current_substatus}')")

            # Atualiza no pedido local o shipment_id e tipo de logística
            if pedido:
                pedido.meli_shipment_id = str(shipment_id)
                if current_status:
                    status_display = current_status if not current_substatus else f"{current_status} ({current_substatus})"
                    pedido.meli_status_envio = str(status_display)
                if logistic_type and not pedido.meli_logistic_type:
                    pedido.meli_logistic_type = str(logistic_type)

                # Atualiza endereço de entrega se estava vazio ou mascarado (ex: 'XXXXXXX' antes do ready_to_ship)
                self._sync_delivery_address_from_shipment(pedido, shipment_details)

                # Sincroniza situacao caso o status no ML já esteja em estágio avançado
                if current_status == 'delivered':
                    if not pedido.data_entrega:
                        pedido.data_entrega = datetime.now(timezone.utc).date()
                    if not pedido.data_finalizacao:
                        pedido.data_finalizacao = datetime.now(timezone.utc).date()
                    if hasattr(models, 'PedidoSituacaoEnum') and hasattr(models.PedidoSituacaoEnum, 'entregue'):
                        pedido.situacao = models.PedidoSituacaoEnum.entregue
                elif current_substatus == 'out_for_delivery' and pedido.situacao != getattr(models.PedidoSituacaoEnum, 'entregue', None):
                    if hasattr(models, 'PedidoSituacaoEnum') and hasattr(models.PedidoSituacaoEnum, 'saiu_para_entrega'):
                        pedido.situacao = models.PedidoSituacaoEnum.saiu_para_entrega
                elif current_status in ['shipped', 'in_transit']:
                    if not pedido.data_despacho:
                        pedido.data_despacho = datetime.now(timezone.utc).date()
                    if hasattr(models, 'PedidoSituacaoEnum') and pedido.situacao in [
                        models.PedidoSituacaoEnum.orcamento, models.PedidoSituacaoEnum.aprovacao,
                        models.PedidoSituacaoEnum.programacao, models.PedidoSituacaoEnum.producao,
                        models.PedidoSituacaoEnum.embalagem, models.PedidoSituacaoEnum.faturamento,
                        models.PedidoSituacaoEnum.expedicao
                    ]:
                        pedido.situacao = models.PedidoSituacaoEnum.despachado

                self.db.add(pedido)
                self._safe_commit(f"metadados do envio {shipment_id}")

            # 3. Validação de Modalidade: seller_notifications é exclusivo de ME1
            if mode != 'me1':
                mode_label = mode.upper() if mode else "DESCONHECIDA"
                logger.info(f"Envio {shipment_id} é modalidade '{mode or 'vazia'}'. O endpoint seller_notifications V2 é exclusivo para ME1. O Mercado Livre gerencia o rastreio automaticamente.")
                self.last_sync_info = {
                    "updated": False,
                    "skipped_mode": mode or "unknown",
                    "shipment_id": str(shipment_id),
                    "message": f"Envio {shipment_id} é modalidade {mode_label} (gerenciada pelo Mercado Livre); alteração de status via API não é permitida."
                }
                if pedido:
                    self._add_meli_history_entry(pedido, {
                        "status": current_status,
                        "substatus": current_substatus,
                        "nome_referencia": f"Modalidade {mode_label}",
                        "comentario": f"Envio {shipment_id} é modalidade {mode_label}. O rastreamento é gerenciado diretamente pela malha logística do Mercado Livre.",
                        "data_evento": datetime.now(timezone.utc).isoformat(),
                        "tracking_number": tracking_number,
                        "tracking_url": tracking_url,
                        "service_id": None,
                        "shipment_id": str(shipment_id),
                        "origem": "envio_erp",
                        "sucesso": True,
                        "mensagem": f"Modalidade {mode_label} gerenciada pelo Mercado Livre",
                        "registrado_em": datetime.now(timezone.utc).isoformat()
                    })
                return True

            # 4. Mapeamento do status alvo solicitado conforme tabela oficial
            if not target_ml_status:
                logger.debug(f"Nenhum status alvo do Mercado Livre definido para o envio {shipment_id}.")
                return False

            norm_target = str(target_ml_status).strip().lower()
            status_config = MELI_V2_STATUS_MAP.get(norm_target)
            if not status_config:
                if norm_target in ['shipped', 'delivered', 'not_delivered']:
                    status_config = {
                        "status": norm_target,
                        "substatus": None,
                        "name": norm_target,
                        "comment": f"Atualização de status: {norm_target}"
                    }
                else:
                    logger.warning(f"Status '{target_ml_status}' não possui mapeamento válido para a API V2 do Mercado Livre.")
                    return False

            target_macro = status_config["status"]
            target_substatus = status_config["substatus"]
            ref_name = status_config["name"]
            default_comment = status_config["comment"]

            # 5. Validação de transições finais e irreversíveis
            if current_status == 'delivered':
                logger.info(f"Envio {shipment_id} já está finalizado como 'delivered' (irreversível). Nenhuma alteração permitida.")
                self.last_sync_info = {"updated": False, "already_final": True, "status": "delivered", "shipment_id": str(shipment_id)}
                if pedido and pedido.situacao != getattr(models.PedidoSituacaoEnum, 'entregue', None):
                    if hasattr(models, 'PedidoSituacaoEnum') and hasattr(models.PedidoSituacaoEnum, 'entregue'):
                        pedido.situacao = models.PedidoSituacaoEnum.entregue
                    if not pedido.data_entrega:
                        pedido.data_entrega = datetime.now(timezone.utc).date()
                    if not pedido.data_finalizacao:
                        pedido.data_finalizacao = datetime.now(timezone.utc).date()
                    self.db.add(pedido)
                    self._safe_commit(f"pedido #{pedido.id} já delivered")
                return True

            if current_status == 'not_delivered':
                logger.info(f"Envio {shipment_id} já está finalizado como 'not_delivered' (irreversível). Nenhuma alteração permitida.")
                self.last_sync_info = {"updated": False, "already_final": True, "status": "not_delivered", "shipment_id": str(shipment_id)}
                return True

            if current_status == target_macro and current_substatus == target_substatus:
                logger.info(f"Envio {shipment_id} já se encontra no status '{target_macro}' com substatus '{target_substatus}'. Nenhuma alteração necessária.")
                self.last_sync_info = {"updated": False, "already_synced": True, "status": target_macro, "substatus": target_substatus, "shipment_id": str(shipment_id)}
                return True

            # 6. Resolução de service_id (MLB = 11 para Brasil)
            service_id = MELI_SERVICE_ID_MAP.get(str(site_id).upper(), 11)

            # 7. Resolução de tracking_number e tracking_url (devem ir sempre juntos ou nenhum)
            resolved_track_code = tracking_number
            resolved_track_url = tracking_url

            if not resolved_track_url and self.config and getattr(self.config, 'campo_link_rastreio', None):
                val_cfg = getattr(pedido, self.config.campo_link_rastreio, None) if pedido else None
                if val_cfg and (str(val_cfg).startswith("http://") or str(val_cfg).startswith("https://")):
                    resolved_track_url = str(val_cfg).strip()

            if not resolved_track_url and pedido and getattr(pedido, 'intelipost_tracking_url', None):
                resolved_track_url = str(pedido.intelipost_tracking_url).strip()

            if not resolved_track_code and pedido:
                code_cand = (
                    getattr(pedido, 'meli_tracking_number', None) or
                    getattr(pedido, 'intelipost_tracking_code', None) or
                    getattr(pedido, 'numero_nf', None)
                )
                if code_cand and not str(code_cand).startswith("http") and not str(code_cand).upper().startswith("ERP-"):
                    resolved_track_code = str(code_cand).strip()

            # Se tracking_number for uma URL por engano
            if resolved_track_code and (str(resolved_track_code).startswith("http://") or str(resolved_track_code).startswith("https://")):
                if not resolved_track_url:
                    resolved_track_url = str(resolved_track_code).strip()
                resolved_track_code = None

            # Regra estrita da documentação: tracking_number e tracking_url vão sempre juntos
            has_both_tracking = bool(
                resolved_track_code and str(resolved_track_code).strip() and
                resolved_track_url and (str(resolved_track_url).startswith("http://") or str(resolved_track_url).startswith("https://"))
            )

            # 8. Data do evento (ISO 8601 com timezone UTC 'Z')
            # Recua 15 segundos para evitar qualquer rejeição de clock skew (data no futuro) pela API do Mercado Livre
            now_dt = datetime.now(timezone.utc)
            base_event_dt = now_dt - timedelta(seconds=15)
            date_iso = base_event_dt.strftime("%Y-%m-%dT%H:%M:%S.000Z")

            # Helper para chamada POST à V2 de seller_notifications
            url_v2 = f"{self.base_url}/v2/shipments/{shipment_id}/seller_notifications"

            async def _send_notification(status_val: str, substatus_val: Optional[str], comment_val: str, custom_iso_date: Optional[str] = None):
                target_date_iso = custom_iso_date or date_iso
                payload_body = {
                    "payload": {
                        "service_id": int(service_id),
                        "comment": comment_val,
                        "date": target_date_iso
                    },
                    "status": status_val,
                    "substatus": substatus_val
                }
                if has_both_tracking:
                    payload_body["tracking_number"] = str(resolved_track_code).strip()
                    payload_body["tracking_url"] = str(resolved_track_url).strip()

                logger.info(f"POST {url_v2} | status='{status_val}', substatus={substatus_val} | Body: {payload_body}")
                resp = await client.post(url_v2, json=payload_body)
                logger.info(f"Resposta ML V2 ({resp.status_code}): {resp.text}")

                is_ok = resp.status_code in [200, 201]
                try:
                    data_resp = resp.json()
                except Exception:
                    data_resp = {"status_code": resp.status_code, "text": resp.text}

                # Tratamento de status já atingido (idempotência amigável)
                if not is_ok and resp.status_code in [400, 409]:
                    resp_txt_lower = str(resp.text).lower()
                    if "already" in resp_txt_lower:
                        logger.info(f"Mercado Livre indicou que o envio {shipment_id} já se encontra no status '{status_val}'. Tratando como sucesso idempotente.")
                        is_ok = True

                return is_ok, data_resp

            # 9. Envio com respeito à sequência obrigatória
            # Documentação: "Para reportar qualquer substatus de Shipped, primeiro você deve enviar o evento com status null (A caminho)."
            if target_macro == 'shipped' and target_substatus is not None:
                if current_status != 'shipped':
                    logger.info(f"Envio {shipment_id} está em '{current_status}'. Enviando transição preliminar obrigatória 'shipped' (substatus: null)...")
                    pre_shipped_iso = (base_event_dt - timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
                    pre_ok, pre_resp = await _send_notification('shipped', None, "A caminho - Despachado para a transportadora", custom_iso_date=pre_shipped_iso)
                    if pedido:
                        self._add_meli_history_entry(pedido, {
                            "status": "shipped",
                            "substatus": None,
                            "nome_referencia": "A caminho",
                            "comentario": "Transição preliminar obrigatória: A caminho",
                            "data_evento": pre_shipped_iso,
                            "tracking_number": resolved_track_code if has_both_tracking else None,
                            "tracking_url": resolved_track_url if has_both_tracking else None,
                            "service_id": service_id,
                            "shipment_id": str(shipment_id),
                            "origem": "envio_erp",
                            "sucesso": pre_ok,
                            "mensagem": pre_resp,
                            "registrado_em": datetime.now(timezone.utc).isoformat()
                        })
                    if not pre_ok:
                        logger.error(f"Falha na transição preliminar 'shipped' do envio {shipment_id}: {pre_resp}")
                        self.last_sync_info = {"updated": False, "error": str(pre_resp), "shipment_id": str(shipment_id)}
                        return False

            elif target_macro in ['delivered', 'not_delivered']:
                if current_status not in ['shipped', target_macro]:
                    logger.info(f"Envio {shipment_id} está em '{current_status}'. Enviando transição preliminar 'shipped' antes da finalização como '{target_macro}'...")
                    pre_shipped_iso = (base_event_dt - timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
                    pre_ok, pre_resp = await _send_notification('shipped', None, "A caminho - Em trânsito", custom_iso_date=pre_shipped_iso)
                    if pedido:
                        self._add_meli_history_entry(pedido, {
                            "status": "shipped",
                            "substatus": None,
                            "nome_referencia": "A caminho",
                            "comentario": "Transição preliminar antes da finalização",
                            "data_evento": pre_shipped_iso,
                            "tracking_number": resolved_track_code if has_both_tracking else None,
                            "tracking_url": resolved_track_url if has_both_tracking else None,
                            "service_id": service_id,
                            "shipment_id": str(shipment_id),
                            "origem": "envio_erp",
                            "sucesso": pre_ok,
                            "mensagem": pre_resp,
                            "registrado_em": datetime.now(timezone.utc).isoformat()
                        })
                    if not pre_ok:
                        logger.error(f"Falha na transição preliminar 'shipped' antes de '{target_macro}' no envio {shipment_id}: {pre_resp}")
                        self.last_sync_info = {"updated": False, "error": str(pre_resp), "shipment_id": str(shipment_id)}
                        return False

            # 10. Envia a notificação principal
            success, resp_data = await _send_notification(target_macro, target_substatus, default_comment)

            # 11. Grava no histórico de eventos do Mercado Livre no Pedido
            if pedido:
                self._add_meli_history_entry(pedido, {
                    "status": target_macro,
                    "substatus": target_substatus,
                    "nome_referencia": ref_name,
                    "comentario": default_comment,
                    "data_evento": date_iso,
                    "tracking_number": resolved_track_code if has_both_tracking else None,
                    "tracking_url": resolved_track_url if has_both_tracking else None,
                    "service_id": service_id,
                    "shipment_id": str(shipment_id),
                    "origem": "envio_erp",
                    "sucesso": success,
                    "mensagem": resp_data,
                    "registrado_em": datetime.now(timezone.utc).isoformat()
                })

            # 12. Atualiza campos locais do Pedido se teve sucesso
            if success:
                logger.info(f"Envio {shipment_id} atualizado com sucesso no Mercado Livre para '{target_macro}' (substatus: {target_substatus})!")
                self.last_sync_info = {"updated": True, "status": target_macro, "substatus": target_substatus, "shipment_id": str(shipment_id)}
                if pedido:
                    status_display = target_macro if not target_substatus else f"{target_macro} ({target_substatus})"
                    pedido.meli_status_envio = status_display
                    if resolved_track_code and not pedido.meli_tracking_number:
                        pedido.meli_tracking_number = resolved_track_code
                    if target_macro == 'shipped':
                        if not pedido.data_despacho:
                            pedido.data_despacho = now_dt.date()
                        if target_substatus == 'out_for_delivery' and pedido.situacao != getattr(models.PedidoSituacaoEnum, 'entregue', None):
                            if hasattr(models, 'PedidoSituacaoEnum') and hasattr(models.PedidoSituacaoEnum, 'saiu_para_entrega'):
                                pedido.situacao = models.PedidoSituacaoEnum.saiu_para_entrega
                        elif hasattr(models, 'PedidoSituacaoEnum') and pedido.situacao in [
                            models.PedidoSituacaoEnum.orcamento, models.PedidoSituacaoEnum.aprovacao,
                            models.PedidoSituacaoEnum.programacao, models.PedidoSituacaoEnum.producao,
                            models.PedidoSituacaoEnum.embalagem, models.PedidoSituacaoEnum.faturamento,
                            models.PedidoSituacaoEnum.expedicao
                        ]:
                            pedido.situacao = models.PedidoSituacaoEnum.despachado
                    elif target_macro == 'delivered':
                        if not pedido.data_entrega:
                            pedido.data_entrega = now_dt.date()
                        if not pedido.data_finalizacao:
                            pedido.data_finalizacao = now_dt.date()
                        if hasattr(models, 'PedidoSituacaoEnum') and hasattr(models.PedidoSituacaoEnum, 'entregue'):
                            pedido.situacao = models.PedidoSituacaoEnum.entregue
                    self.db.add(pedido)
                    if self._safe_commit(f"atualização do pedido #{pedido.id}"):
                        try:
                            self.db.refresh(pedido)
                        except Exception:
                            pass
                return True
            else:
                logger.error(f"Falha ao atualizar envio {shipment_id} para '{target_macro}' (substatus: {target_substatus}): {resp_data}")
                self.last_sync_info = {"updated": False, "error": str(resp_data), "shipment_id": str(shipment_id)}
                return False

        except Exception as e:
            logger.exception(f"Erro ao atualizar status de envio no Mercado Livre: {e}")
            if pedido:
                self._add_meli_history_entry(pedido, {
                    "status": target_ml_status,
                    "substatus": None,
                    "nome_referencia": "Erro de Execução",
                    "comentario": str(e),
                    "data_evento": datetime.now(timezone.utc).isoformat(),
                    "tracking_number": tracking_number,
                    "tracking_url": tracking_url,
                    "service_id": None,
                    "shipment_id": str(order_id_ml),
                    "origem": "envio_erp",
                    "sucesso": False,
                    "mensagem": str(e),
                    "registrado_em": datetime.now(timezone.utc).isoformat()
                })
            return False
        finally:
            if client:
                try:
                    await client.aclose()
                except Exception:
                    pass

    async def update_meli_order_status(self, pedido, target_status: Optional[str] = None, is_manual: bool = False):
        """
        Atualiza o status dos envios no Mercado Livre associados a um pedido do ERP.
        Utiliza os campos dedicados com fallback para parsing da observação.
        Mapeia tanto a situacao do pedido quanto o status de rastreio (Intelipost/Transportadora)
        com hierarquia de prioridades estrita para garantir transições corretas (ex: finalizado/entregue sobrepõe despachado).
        """
        import unicodedata

        self.last_sync_info = {}

        def normalize_str(val):
            if not val:
                return ""
            val_str = str(val).strip().lower()
            return ''.join(c for c in unicodedata.normalize('NFD', val_str) if unicodedata.category(c) != 'Mn')

        ml_order_ids = self._extract_ml_ids_from_pedido(pedido)
        if not ml_order_ids:
            logger.debug(f"Nenhum ID do Mercado Livre configurado ou localizado no pedido {pedido.id}")
            self.last_sync_info = {
                "updated": False,
                "skipped_reason": "missing_ml_ids",
                "message": "Pedido marcado como Mercado Livre sem IDs do ML vinculados.",
            }
            return False
            
        situacao_para_str = pedido.situacao.value if hasattr(pedido.situacao, 'value') else str(pedido.situacao or "")
        status_intelipost_str = str(getattr(pedido, 'status_intelipost', '') or '')
        
        # Resolução multinível do link de rastreamento e código de rastreamento
        tracking_link = None
        if self.config and getattr(self.config, 'campo_link_rastreio', None):
            tracking_link = getattr(pedido, self.config.campo_link_rastreio, None)
        if not tracking_link:
            tracking_link = getattr(pedido, 'intelipost_tracking_url', None)

        meli_track = getattr(pedido, 'meli_tracking_number', None)
        if meli_track and str(meli_track).strip().upper().startswith("ERP-"):
            meli_track = None

        tracking_number = (
            meli_track or 
            getattr(pedido, 'intelipost_tracking_code', None) or
            getattr(pedido, 'numero_nf', None) or
            getattr(pedido, 'chave_acesso', None)
        )
        if tracking_number and (str(tracking_number).startswith("http://") or str(tracking_number).startswith("https://")):
            if not tracking_link:
                tracking_link = str(tracking_number).strip()
            tracking_number = None

        # 1. Hierarquia de prioridades dos status Mercado Livre
        STATUS_HIERARCHY_MELI = {
            'DELIVERED': 40,
            'ENTREGUE': 40,
            'NOT_DELIVERED': 40,
            'DELIVERY_FAILED': 40,
            'FALHA NA ENTREGA': 40,
            'DAMAGED': 40,
            'REFUSED_DELIVERY': 40,
            'RETURNED': 40,
            'RETURNING_TO_SENDER': 40,
            'RETURNED_TO_SENDER': 40,
            'OUT_FOR_DELIVERY': 35,
            'SAIU_PARA_ENTREGA': 35,
            'SAIU PARA ENTREGA': 35,
            'SOON_DELIVER': 34,
            'AT_THE_DOOR': 33,
            'RECEIVER_ABSENT': 32,
            'BAD_ADDRESS': 32,
            'DANGEROUS_AREA': 32,
            'UNAUTHORIZED_RECEIVER': 32,
            'IMPASSABLE_ZONE': 32,
            'NOT_VISITED': 32,
            'DOCUMENTATION_ISSUE': 31,
            'TAXES_ISSUE': 31,
            'FISCALIZATION_ISSUE': 31,
            'SHIPPED': 30,
            'DESPACHADO': 30,
            'EM TRANSITO': 30,
            'A CAMINHO': 30,
            'HANDLING': 20,
            'READY_TO_SHIP': 20,
            'FATURAMENTO': 20,
            'EXPEDICAO': 20,
            'EMBALAGEM': 20,
        }

        manual_target_provided = bool(target_status and str(target_status).strip())
        target_ml_status = str(target_status).strip() if manual_target_provided else None
        matched_rule_column = None

        # 2. Avaliação de Regras Customizadas (MeliConfiguracao.regras_atualizacao_status) com hierarquia
        regras = getattr(self.config, 'regras_atualizacao_status', None) or []
        if not target_ml_status and isinstance(regras, list):
            matched_rules = []
            for regra in regras:
                if not isinstance(regra, dict):
                    continue
                coluna = regra.get('coluna_pedido')
                valor_esperado = regra.get('valor_coluna')
                status_alvo_ml = regra.get('status_meli')
                
                if not coluna or valor_esperado is None or valor_esperado == '' or not status_alvo_ml:
                    continue

                val_atual = getattr(pedido, coluna, None)
                if val_atual is None:
                    continue

                val_atual_str = str(val_atual.value if hasattr(val_atual, 'value') else val_atual).strip()
                val_esperado_norm = normalize_str(valor_esperado)
                val_atual_norm = normalize_str(val_atual_str)
                
                matched = False
                if val_atual_norm == val_esperado_norm:
                    matched = True
                elif hasattr(val_atual, 'name') and normalize_str(val_atual.name) == val_esperado_norm:
                    matched = True
                elif val_esperado_norm in ["entregue", "finalizado", "delivered", "completed", "concluido"] and val_atual_norm in ["entregue", "finalizado", "delivered", "completed", "concluido"]:
                    matched = True
                elif val_esperado_norm in ["saiu para entrega", "saiu_para_entrega", "out_for_delivery"] and val_atual_norm in ["saiu para entrega", "saiu_para_entrega", "out_for_delivery"]:
                    matched = True
                elif val_esperado_norm in ["em transito", "shipped", "despachado", "a caminho"] and val_atual_norm in ["em transito", "shipped", "despachado", "a caminho"]:
                    matched = True

                if matched:
                    prio = STATUS_HIERARCHY_MELI.get(status_alvo_ml.upper(), 10)
                    matched_rules.append((prio, status_alvo_ml, coluna, val_atual))

            if matched_rules:
                matched_rules.sort(key=lambda x: x[0], reverse=True)
                target_ml_status = matched_rules[0][1]
                matched_rule_column = matched_rules[0][2]
                logger.info(f"Regra ML casou! Campo '{matched_rule_column}' = '{matched_rules[0][3]}' -> Status ML Alvo: '{target_ml_status}' (prioridade {matched_rules[0][0]})")

        # 3. Mapeamento Padrão de Fallback e Elevação de Prioridade (somente se não foi passado target_status manual)
        if not manual_target_provided:
            sit_norm = normalize_str(situacao_para_str)
            inteli_norm = normalize_str(status_intelipost_str)

            sit_default = None
            if sit_norm in ['finalizado', 'entregue', 'delivered', 'completed']:
                sit_default = 'delivered'
            elif sit_norm in ['saiu para entrega', 'saiu_para_entrega', 'out_for_delivery']:
                sit_default = 'out_for_delivery'
            elif sit_norm in ['despachado', 'em transito', 'shipped', 'a caminho']:
                sit_default = 'shipped'

            inteli_default = None
            if inteli_norm in ['delivered', 'entregue', 'entrega realizada', 'entregue ao destinatario', 'pedido entregue']:
                inteli_default = 'delivered'
            elif inteli_norm in ['delivery_failed', 'not_delivered', 'falha na entrega', 'nao entregue']:
                inteli_default = 'not_delivered'
            elif inteli_norm in ['out_for_delivery', 'to_be_delivered', 'saiu para entrega', 'saiu_para_entrega']:
                inteli_default = 'out_for_delivery'
            elif inteli_norm in ['shipped', 'in_transit', 'in transit', 'despachado', 'em transito']:
                inteli_default = 'shipped'

            # Se regra customizada em status_intelipost já resolveu um substatus específico de transporte (ex: receiver_absent),
            # não deixa situacao='Saiu para Entrega' (prio 35) rebaixar/sobrescrever esse substatus.
            default_status = inteli_default
            if sit_default:
                sit_prio = STATUS_HIERARCHY_MELI.get(sit_default.upper(), 10)
                inteli_prio = STATUS_HIERARCHY_MELI.get(inteli_default.upper(), 0) if inteli_default else 0
                if not (matched_rule_column == 'status_intelipost' and sit_default == 'out_for_delivery'):
                    if not default_status or sit_prio > inteli_prio:
                        default_status = sit_default

            if default_status:
                default_prio = STATUS_HIERARCHY_MELI.get(default_status.upper(), 10)
                target_prio = STATUS_HIERARCHY_MELI.get(target_ml_status.upper() if target_ml_status else '', 0)
                if not target_ml_status or default_prio > target_prio:
                    target_ml_status = default_status
                    logger.info(f"Mapeamento padrão ML aplicado: '{target_ml_status}' (situacao='{situacao_para_str}', status_intelipost='{status_intelipost_str}')")

        if not target_ml_status:
            logger.debug(f"Nenhuma regra ou mapeamento padrão ML casou para o pedido ERP #{pedido.id}. Nenhuma atualização enviada ao Mercado Livre.")
            self.last_sync_info = {
                "updated": False,
                "skipped_reason": "no_target_status",
                "message": "Nenhuma regra ou mapeamento ML aplicável para o status atual.",
            }
            return False

        # 4. Prevenção de regressão de status (preservando substatus de meli_status_envio)
        current_meli_status = (getattr(pedido, 'meli_status_envio', None) or '').strip()
        curr_macro = current_meli_status.split('(')[0].strip().lower()
        curr_sub = None
        if '(' in current_meli_status and ')' in current_meli_status:
            curr_sub = current_meli_status.split('(', 1)[1].split(')', 1)[0].strip().lower()

        curr_key = (curr_sub or curr_macro).upper()
        curr_prio = STATUS_HIERARCHY_MELI.get(curr_key, STATUS_HIERARCHY_MELI.get(curr_macro.upper(), 0))
        target_norm_key = target_ml_status.split('(')[0].strip().lower()
        target_cfg = MELI_V2_STATUS_MAP.get(target_norm_key)
        target_macro = target_cfg["status"] if target_cfg else target_norm_key
        target_sub = target_cfg["substatus"] if target_cfg else None
        target_prio = STATUS_HIERARCHY_MELI.get(target_norm_key.upper(), 0)

        # Bloqueia se: já está em estado final (40), ou mesmo macro+substatus exato, ou regressão para macro anterior (<30 quando já >=30),
        # ou tentativa automática de rebaixar substatus de envio (>30) para shipped genérico (substatus None)
        is_exact_same = bool(curr_macro and curr_macro == target_macro and (curr_sub or None) == (target_sub or None))
        is_substatus_to_plain_shipped = (curr_prio > 30 and target_macro == 'shipped' and target_sub is None and target_prio <= 30)
        is_final_or_macro_regression = (curr_prio >= 40 and curr_prio >= target_prio) or (
            curr_prio >= 30 and target_prio < 30
        ) or (is_exact_same and curr_prio >= 30) or is_substatus_to_plain_shipped

        if not is_manual and is_final_or_macro_regression:
            logger.info(f"Pedido ERP #{pedido.id} já está em status ML '{current_meli_status}' (nível {curr_prio}), igual ou superior ao alvo '{target_ml_status}' (nível {target_prio}). Nenhuma ação necessária.")
            return True

        logger.info(f"Enviando atualização ao Mercado Livre para pedido ERP #{pedido.id} -> IDs ML: {ml_order_ids} | Status ML Alvo: '{target_ml_status}'")
        
        # Se meli_shipment_id já está definido no pedido, atualiza apenas ele diretamente
        if getattr(pedido, 'meli_shipment_id', None):
            return await self.update_shipment_status_by_order(
                str(pedido.meli_shipment_id).strip(),
                "",
                tracking_number=tracking_number,
                target_ml_status=target_ml_status,
                pedido=pedido,
                tracking_url=tracking_link
            )

        success = False
        processed_shipments = set()
        for ml_order_id in ml_order_ids:
            res = await self.update_shipment_status_by_order(
                ml_order_id,
                "",
                tracking_number=tracking_number,
                target_ml_status=target_ml_status,
                pedido=pedido,
                processed_shipments=processed_shipments,
                tracking_url=tracking_link
            )
            if res:
                success = True
        return success

    async def send_meli_tracking_link(self, pedido, tracking_url: str = None, force: bool = False) -> Dict[str, Any]:
        """
        Envia o link / código de rastreamento do pedido para o Mercado Livre:
        1. Em envios ME1 ainda não finalizados, atualiza via POST /v2/shipments/{shipment_id}/seller_notifications.
        2. Transmite mensagem pós-venda com o link de rastreio via /messages/packs/{pack_id_ou_order_id}/sellers/{seller_id}?tag=post_sale.
        3. Só marca rastreio_enviado = True se houver transmissão efetiva (ou se modalidade for gerenciada pelo ML sem falha).
        """
        if getattr(pedido, 'rastreio_enviado', False) and not force:
            logger.info(f"Pedido #{pedido.id_sequencial or pedido.id} já possui rastreio_enviado=True. Ignorando envio para Mercado Livre.")
            return {
                "status": "skipped",
                "message": "Link de rastreio já foi enviado anteriormente para este pedido.",
                "rastreio_enviado": True
            }

        ml_order_ids = self._extract_ml_ids_from_pedido(pedido)
        if not ml_order_ids:
            logger.warning(f"Pedido #{pedido.id_sequencial or pedido.id} não possui IDs do Mercado Livre configurados.")
            return {"status": "skipped", "message": "Pedido não possui identificador do Mercado Livre."}

        # Resolução segura de URL e Código de rastreio (sem enviar 'None' nem trocar código pela URL)
        raw_val = str(tracking_url or "").strip()
        if not raw_val and self.config and getattr(self.config, 'campo_link_rastreio', None):
            val_cfg = getattr(pedido, self.config.campo_link_rastreio, None)
            if val_cfg:
                raw_val = str(val_cfg).strip()

        if not raw_val:
            raw_val = str(
                getattr(pedido, 'intelipost_tracking_url', None) or
                getattr(pedido, 'intelipost_tracking_code', None) or
                ""
            ).strip()

        if not raw_val and getattr(pedido, 'meli_tracking_number', None):
            cand = str(pedido.meli_tracking_number).strip()
            if not cand.upper().startswith("ERP-"):
                raw_val = cand

        if not raw_val:
            return {"status": "error", "message": "Nenhum link ou código de rastreio fornecido para envio ao Mercado Livre."}

        is_url = raw_val.startswith("http://") or raw_val.startswith("https://")
        fallback_url = getattr(pedido, 'intelipost_tracking_url', None)
        if fallback_url and not (str(fallback_url).startswith("http://") or str(fallback_url).startswith("https://")):
            fallback_url = None

        final_tracking_url = raw_val if is_url else (str(fallback_url).strip() if fallback_url else None)

        code_candidates = [
            getattr(pedido, 'intelipost_tracking_code', None),
            getattr(pedido, 'meli_tracking_number', None),
            None if is_url else raw_val,
        ]
        final_tracking_code = None
        for cand in code_candidates:
            if cand:
                c_str = str(cand).strip()
                if c_str and not c_str.upper().startswith("ERP-") and not c_str.startswith(("http://", "https://")):
                    final_tracking_code = c_str
                    break

        final_tracking_number = final_tracking_code or final_tracking_url

        logger.info(f"Enviando dados de rastreio para Mercado Livre ({ml_order_ids}): URL='{final_tracking_url}', Código='{final_tracking_number}'")

        client = None
        results: Dict[str, Any] = {}
        processed_shipments = set()
        processed_conversations = set()
        any_api_success = False
        all_shipments_me2_or_final = True
        saw_me1_shipment = False

        try:
            client = await self.get_client()
            seller_id = self.credentials.user_id_ml if self.credentials else None
            if not seller_id:
                me_resp = await client.get(f"{self.base_url}/users/me")
                if me_resp.status_code == 200:
                    seller_id = me_resp.json().get('id')

            for order_id_ml in ml_order_ids:
                resolved = await self._resolve_all_ml_ids(client, order_id_ml)
                shipment_id = resolved.get("shipment_id") or getattr(pedido, 'meli_shipment_id', None)
                resolved_order_id = resolved.get("order_id") or (order_id_ml if str(order_id_ml) != str(shipment_id) else None)
                pack_id = resolved.get("pack_id") or getattr(pedido, 'meli_pack_id', None)

                # 1. Atualização no Recurso de Envio via API V2 (somente ME1 não finalizado e com URL válida)
                if shipment_id and str(shipment_id) not in processed_shipments:
                    processed_shipments.add(str(shipment_id))
                    try:
                        ship_info_resp = await client.get(f"{self.base_url}/shipments/{shipment_id}")
                        if ship_info_resp.status_code == 200:
                            ship_data_info = ship_info_resp.json()
                            s_mode = str(ship_data_info.get('mode') or '').lower()
                            s_site = ship_data_info.get('site_id') or 'MLB'
                            s_status = ship_data_info.get('status') or 'shipped'
                            s_substatus = ship_data_info.get('substatus')
                            s_svc_id = MELI_SERVICE_ID_MAP.get(str(s_site).upper(), 11)
                            if not resolved_order_id and ship_data_info.get('order_id'):
                                resolved_order_id = str(ship_data_info.get('order_id'))

                            if s_mode == 'me1':
                                saw_me1_shipment = True
                                all_shipments_me2_or_final = False
                                if s_status in ['delivered', 'not_delivered']:
                                    logger.info(f"Envio {shipment_id} já está em '{s_status}'. Ignorando seller_notifications de rastreio.")
                                    results["v2_seller_notification"] = {"skipped": f"already_{s_status}"}
                                    all_shipments_me2_or_final = True
                                elif final_tracking_number and final_tracking_url:
                                    url_v2_notif = f"{self.base_url}/v2/shipments/{shipment_id}/seller_notifications"
                                    now_iso = (datetime.now(timezone.utc) - timedelta(seconds=15)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
                                    v2_payload = {
                                        "payload": {
                                            "service_id": int(s_svc_id),
                                            "comment": "Rastreamento atualizado via ERP",
                                            "date": now_iso
                                        },
                                        "status": s_status if s_status in ['shipped', 'delivered', 'not_delivered'] else 'shipped',
                                        "substatus": s_substatus if s_status == 'shipped' else None,
                                        "tracking_number": str(final_tracking_number),
                                        "tracking_url": str(final_tracking_url)
                                    }
                                    v2_resp = await client.post(url_v2_notif, json=v2_payload)
                                    logger.info(f"POST {url_v2_notif} (tracking update) -> {v2_resp.status_code}: {v2_resp.text}")
                                    if v2_resp.status_code in [200, 201]:
                                        any_api_success = True
                                        try:
                                            results["v2_seller_notification"] = v2_resp.json()
                                        except Exception:
                                            results["v2_seller_notification"] = {"status_code": v2_resp.status_code}
                                    else:
                                        results["v2_seller_notification_error"] = {"status_code": v2_resp.status_code, "text": v2_resp.text}
                            else:
                                logger.info(f"Envio {shipment_id} é modalidade '{s_mode or 'desconhecida'}' (gerenciada pelo ML). Ignorando PUT /shipments legado.")
                                results["shipment_mode"] = s_mode or "unknown"
                    except Exception as v2_err:
                        logger.warning(f"Erro ao enviar rastreio via seller_notifications para envio {shipment_id}: {v2_err}")
                        results["v2_seller_notification_error"] = str(v2_err)
                        all_shipments_me2_or_final = False

                # 2. Envio de Mensagem Pós-Venda ao Comprador via /messages/packs/{pack_or_order_id}/sellers/{seller_id}
                target_pack_or_order = pack_id or resolved_order_id
                if resolved_order_id and seller_id and target_pack_or_order and str(target_pack_or_order) not in processed_conversations:
                    processed_conversations.add(str(target_pack_or_order))
                    try:
                        buyer_id = None
                        ord_resp = await client.get(f"{self.base_url}/orders/{resolved_order_id}")
                        if ord_resp.status_code == 200:
                            ord_data = ord_resp.json()
                            buyer_id = ord_data.get('buyer', {}).get('id')
                            if not pack_id and ord_data.get('pack_id'):
                                pack_id = str(ord_data.get('pack_id'))
                                target_pack_or_order = pack_id

                        if buyer_id and final_tracking_url:
                            msg_text = f"Olá! Segue o link para acompanhar a entrega do seu pedido: {final_tracking_url}"
                            url_msg = f"{self.base_url}/messages/packs/{target_pack_or_order}/sellers/{seller_id}?tag=post_sale"
                            payload_msg = {
                                "from": {"user_id": int(seller_id)},
                                "to": {"user_id": int(buyer_id)},
                                "text": msg_text
                            }
                            resp_msg = await client.post(url_msg, json=payload_msg)
                            logger.info(f"POST {url_msg} -> {resp_msg.status_code}: {resp_msg.text}")
                            if resp_msg.status_code in [200, 201]:
                                any_api_success = True
                                try:
                                    results["message_result"] = resp_msg.json()
                                except Exception:
                                    results["message_result"] = {"status_code": resp_msg.status_code}
                            elif resp_msg.status_code == 403 and "blocked_by_time" in str(resp_msg.text):
                                logger.info(f"Mensageria pós-venda encerrada por prazo (blocked_by_time) para pack {target_pack_or_order}.")
                                results["message_skipped"] = "blocked_by_time"
                            else:
                                results["message_error"] = {"status_code": resp_msg.status_code, "text": resp_msg.text}
                    except Exception as msg_err:
                        logger.warning(f"Erro ao enviar mensagem pós-venda no ML: {msg_err}")
                        results["message_error"] = str(msg_err)

            shipment_ref = getattr(pedido, 'meli_shipment_id', None) or (ml_order_ids[0] if ml_order_ids else "")

            # Só marca rastreio_enviado=True se houve transmissão real com sucesso (ou modalidade ML-gerenciada sem erro em ME1)
            effective_success = any_api_success or (not saw_me1_shipment and all_shipments_me2_or_final and "message_error" not in results and "v2_seller_notification_error" not in results)

            if effective_success:
                if final_tracking_code:
                    pedido.meli_tracking_number = str(final_tracking_code)
                elif final_tracking_number and not getattr(pedido, 'meli_tracking_number', None):
                    pedido.meli_tracking_number = str(final_tracking_number)
                if not pedido.data_despacho:
                    pedido.data_despacho = datetime.now(timezone.utc).date()
                pedido.rastreio_enviado = True

                self._add_meli_history_entry(pedido, {
                    "status": getattr(pedido, 'meli_status_envio', 'shipped'),
                    "substatus": None,
                    "nome_referencia": "Envio de Rastreio",
                    "comentario": f"Link e código de rastreamento registrados no Mercado Livre (URL: {final_tracking_url}, Código: {final_tracking_number})",
                    "data_evento": datetime.now(timezone.utc).isoformat(),
                    "tracking_number": str(final_tracking_number),
                    "tracking_url": str(final_tracking_url or ""),
                    "service_id": 11,
                    "shipment_id": str(shipment_ref),
                    "origem": "envio_erp",
                    "sucesso": True,
                    "mensagem": "Link de rastreio transmitido ao Mercado Livre" if any_api_success else "Envio gerenciado pelo Mercado Livre",
                    "registrado_em": datetime.now(timezone.utc).isoformat()
                })

                self.db.add(pedido)
                if self._safe_commit(f"rastreio enviado no pedido #{pedido.id}"):
                    try:
                        self.db.refresh(pedido)
                    except Exception:
                        pass

                return {
                    "status": "success",
                    "message": "Link de rastreio enviado com sucesso para o Mercado Livre!",
                    "details": results
                }
            else:
                self._add_meli_history_entry(pedido, {
                    "status": getattr(pedido, 'meli_status_envio', 'error'),
                    "substatus": None,
                    "nome_referencia": "Falha Envio Rastreio",
                    "comentario": "Não foi possível transmitir o rastreio ao Mercado Livre",
                    "data_evento": datetime.now(timezone.utc).isoformat(),
                    "tracking_number": str(final_tracking_number or ""),
                    "tracking_url": str(final_tracking_url or ""),
                    "service_id": 11,
                    "shipment_id": str(shipment_ref),
                    "origem": "envio_erp",
                    "sucesso": False,
                    "mensagem": results,
                    "registrado_em": datetime.now(timezone.utc).isoformat()
                })
                return {
                    "status": "error",
                    "message": "Falha ao transmitir rastreio ao Mercado Livre.",
                    "details": results
                }

        except Exception as e:
            logger.exception(f"Erro ao enviar link de rastreio para o Mercado Livre: {e}")
            if pedido:
                self._add_meli_history_entry(pedido, {
                    "status": "error",
                    "substatus": None,
                    "nome_referencia": "Erro Envio Rastreio",
                    "comentario": str(e),
                    "data_evento": datetime.now(timezone.utc).isoformat(),
                    "tracking_number": str(tracking_url or ""),
                    "tracking_url": str(tracking_url or ""),
                    "service_id": None,
                    "shipment_id": str(pedido.meli_shipment_id or ""),
                    "origem": "envio_erp",
                    "sucesso": False,
                    "mensagem": str(e),
                    "registrado_em": datetime.now(timezone.utc).isoformat()
                })
            return {"status": "error", "message": str(e)}
        finally:
            if client:
                try:
                    await client.aclose()
                except Exception:
                    pass

    async def process_meli_webhook(self, topic: str, resource: str, user_id_ml: int = None):
        """
        Processa notificações (Webhooks) do Mercado Livre para manter os pedidos atualizados no ERP.
        Suporta tópicos: 'shipments', 'orders_v2', 'orders', 'packs'.
        Registra cada evento no histórico 'meli_historico' do pedido (similar ao webhook da Intelipost).
        """
        import asyncio
        from sqlalchemy import or_
        logger.info(f"Processando Webhook ML: topic={topic}, resource={resource}, user_id={user_id_ml} para empresa {self.id_empresa}")
        client = await self.get_client()

        try:
            # Helper para get com retentativas com backoff em caso de falha de conexão/timeout
            async def _get_with_retry(url: str, max_retries: int = 3):
                for attempt in range(1, max_retries + 1):
                    try:
                        return await client.get(url)
                    except (httpx.TimeoutException, httpx.NetworkError) as err:
                        if attempt == max_retries:
                            logger.error(f"Erro de rede/timeout ao consultar {url} no ML após {max_retries} tentativas: {err}")
                            raise
                        wait_time = attempt * 1.5
                        logger.warning(f"Tentativa {attempt}/{max_retries} falhou ({type(err).__name__}) ao consultar {url}. Tentando novamente em {wait_time}s...")
                        await asyncio.sleep(wait_time)

            if topic == "shipments" or "/shipments/" in resource:
                shipment_id = resource.strip().split('/')[-1]
                if not shipment_id.isdigit():
                    return {"status": "ignored", "reason": "invalid_shipment_id"}

                ship_resp = await _get_with_retry(f"{self.base_url}/shipments/{shipment_id}")
                if ship_resp.status_code != 200:
                    logger.error(f"Erro ao consultar shipment {shipment_id} no webhook: {ship_resp.status_code}")
                    return {"status": "error", "message": ship_resp.text}

                ship_data = ship_resp.json()
                order_id = str(ship_data.get('order_id') or '')
                ml_status = ship_data.get('status')
                ml_substatus = ship_data.get('substatus')
                tracking_number = ship_data.get('tracking_number')
                logistic_type = ship_data.get('logistic_type')
                
                logger.info(f"Webhook ML Shipment {shipment_id}: Status={ml_status}, Substatus={ml_substatus}, OrderID={order_id}")

                # Localiza o pedido no ERP
                pedido = self.db.query(models.Pedido).filter(
                    models.Pedido.id_empresa == self.id_empresa,
                    or_(
                        models.Pedido.meli_shipment_id == str(shipment_id),
                        models.Pedido.meli_order_id.contains(str(order_id)) if order_id else False,
                        models.Pedido.observacao.contains(str(order_id)) if order_id else False,
                        models.Pedido.observacao.contains(str(shipment_id))
                    )
                ).first()

                if not pedido:
                    logger.info(f"Pedido correspondente ao shipment {shipment_id} / order {order_id} não encontrado no banco local.")
                    return {"status": "not_found", "shipment_id": shipment_id}

                # Atualiza campos dedicados
                pedido.meli_shipment_id = str(shipment_id)
                if ml_status:
                    status_display = ml_status if not ml_substatus else f"{ml_status} ({ml_substatus})"
                    pedido.meli_status_envio = status_display
                if tracking_number and not pedido.meli_tracking_number:
                    pedido.meli_tracking_number = str(tracking_number)
                if logistic_type and not pedido.meli_logistic_type:
                    pedido.meli_logistic_type = str(logistic_type)

                # Atualiza endereço de entrega se estava vazio ou mascarado (ex: 'XXXXXXX' antes do ready_to_ship)
                self._sync_delivery_address_from_shipment(pedido, ship_data)

                # Atualiza datas de despacho / entrega e situação do pedido
                if ml_status in ['delivered']:
                    if not pedido.data_finalizacao:
                        pedido.data_finalizacao = datetime.now(timezone.utc).date()
                    if not pedido.data_entrega:
                        pedido.data_entrega = datetime.now(timezone.utc).date()
                    if hasattr(models, 'PedidoSituacaoEnum') and hasattr(models.PedidoSituacaoEnum, 'entregue'):
                        pedido.situacao = models.PedidoSituacaoEnum.entregue
                elif ml_substatus == 'out_for_delivery' and pedido.situacao != getattr(models.PedidoSituacaoEnum, 'entregue', None):
                    if hasattr(models, 'PedidoSituacaoEnum') and hasattr(models.PedidoSituacaoEnum, 'saiu_para_entrega'):
                        pedido.situacao = models.PedidoSituacaoEnum.saiu_para_entrega
                elif ml_status in ['shipped', 'in_transit']:
                    if not pedido.data_despacho:
                        pedido.data_despacho = datetime.now(timezone.utc).date()
                    if hasattr(models, 'PedidoSituacaoEnum') and pedido.situacao in [
                        models.PedidoSituacaoEnum.orcamento, models.PedidoSituacaoEnum.aprovacao,
                        models.PedidoSituacaoEnum.programacao, models.PedidoSituacaoEnum.producao,
                        models.PedidoSituacaoEnum.embalagem, models.PedidoSituacaoEnum.faturamento,
                        models.PedidoSituacaoEnum.expedicao
                    ]:
                        pedido.situacao = models.PedidoSituacaoEnum.despachado
                elif ml_status in ['cancelled'] and pedido.situacao != getattr(models.PedidoSituacaoEnum, 'entregue', None):
                    if hasattr(models, 'PedidoSituacaoEnum') and hasattr(models.PedidoSituacaoEnum, 'cancelado'):
                        pedido.situacao = models.PedidoSituacaoEnum.cancelado

                # Registra no histórico de eventos do Mercado Livre (similar ao webhook da Intelipost)
                ref_name = self._get_status_ref_name(str(ml_status), str(ml_substatus) if ml_substatus else None)
                self._add_meli_history_entry(pedido, {
                    "status": str(ml_status) if ml_status else None,
                    "substatus": str(ml_substatus) if ml_substatus else None,
                    "nome_referencia": ref_name,
                    "comentario": f"Evento de rastreamento recebido via Webhook ML (Status: {ml_status}, Substatus: {ml_substatus})",
                    "data_evento": datetime.now(timezone.utc).isoformat(),
                    "tracking_number": tracking_number or pedido.meli_tracking_number,
                    "tracking_url": ship_data.get('tracking_url') or getattr(pedido, 'intelipost_tracking_url', None),
                    "service_id": ship_data.get('service_id'),
                    "shipment_id": str(shipment_id),
                    "origem": "webhook_ml",
                    "sucesso": True,
                    "mensagem": f"Webhook processado com sucesso para shipment {shipment_id}",
                    "registrado_em": datetime.now(timezone.utc).isoformat()
                })

                self.db.commit()
                self.db.refresh(pedido)
                logger.info(f"Pedido ERP #{pedido.id} atualizado via Webhook ML! meli_status_envio={pedido.meli_status_envio}")
                return {"status": "success", "pedido_id": pedido.id, "meli_status_envio": pedido.meli_status_envio}

            elif topic in ["orders_v2", "orders"] or "/orders/" in resource:
                order_id = resource.strip().split('/')[-1]
                if not order_id.isdigit():
                    return {"status": "ignored", "reason": "invalid_order_id"}

                order_resp = await _get_with_retry(f"{self.base_url}/orders/{order_id}")
                if order_resp.status_code != 200:
                    return {"status": "error", "message": order_resp.text}

                order_data = order_resp.json()
                shipping_id = order_data.get('shipping', {}).get('id')
                
                pedido = self.db.query(models.Pedido).filter(
                    models.Pedido.id_empresa == self.id_empresa,
                    or_(
                        models.Pedido.meli_order_id.contains(str(order_id)),
                        models.Pedido.observacao.contains(str(order_id)),
                        models.Pedido.meli_shipment_id == str(shipping_id) if shipping_id else False
                    )
                ).first()

                if pedido:
                    if shipping_id and not pedido.meli_shipment_id:
                        pedido.meli_shipment_id = str(shipping_id)
                    self.db.commit()
                    return {"status": "success", "pedido_id": pedido.id}

            return {"status": "ok"}
        finally:
            await client.aclose()