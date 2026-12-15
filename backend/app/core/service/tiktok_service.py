import requests
import logging
import json
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from sqlalchemy.orm import Session
from sqlalchemy import func, or_
from fastapi import HTTPException
from app.core.db import models
from app.core.db.models import (
    CadastroTipoPessoaEnum, CadastroTipoCadastroEnum,
    CadastroIndicadorIEEnum,
    PedidoModalidadeFreteEnum, EstadoEnum,
    FiscalPagamentoEnum,
)

import hmac
import hashlib
import time
import base64
from urllib.parse import urlencode

from app.core.logger import log_info, log_error, log_warning
from app.core.error_codes import TikTokErrorCode, LogStatus
from app.core.service.cadastro_utils import (
    ensure_cadastro_id_sequencial,
    find_cadastro_by_cpf_cnpj,
    uppercase_cadastro_names,
)

logger = logging.getLogger(__name__)

class TiktokService:
    EXCLUDED_ORDER_STATUSES = {"UNPAID", "CANCELLED"}

    _VALID_UFS = {e.value for e in EstadoEnum}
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
    _STREET_PREFIX_RE = re.compile(
        r"^(?:rua|r\.|av\.?|avenida|travessa|tv\.?|alameda|al\.?|rodovia|rod\.?|"
        r"estrada|est\.?|pra[çc]a|p[çc]a\.?|largo|servid[ãa]o|beco|viela|"
        r"quadra|setor|via)\b",
        re.IGNORECASE,
    )
    _SHORT_NON_STREET_RE = re.compile(
        r"^(?:s/?n|sn|sem\s*n[uú]mero|\d+[a-zA-Z]?(?:[-/\s]\d+[a-zA-Z]?)?|"
        r"n[º°.]?\s*\d+[a-zA-Z]?|"
        r"(?:casa|apto\.?|apartamento|ap\.?|bloco|bl\.?|sala|sl\.?|lote|lt\.?|"
        r"conj\.?|conjunto|fundos|loja|lj\.?|andar|torre|km)\b.*)$",
        re.IGNORECASE,
    )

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

    def disconnect(self) -> bool:
        """Desconecta e limpa os tokens e dados da loja do TikTok Shop."""
        self.config.access_token = None
        self.config.refresh_token = None
        self.config.shop_id = None
        self.config.shop_cipher = None
        self.config.seller_name = None
        self.config.access_token_expires_at = None
        self.config.refresh_token_expires_at = None
        self.db.commit()
        log_info(
            "Integracoes",
            "Tiktok",
            "disconnect",
            LogStatus.SUCCESS,
            "Conexão TikTok Shop desconectada",
            context={"id_empresa": self.id_empresa},
        )
        return True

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

    @classmethod
    def _normalize_uf(cls, state_val: str | None) -> str | None:
        if state_val is None:
            return None
        raw = str(state_val).strip()
        if not raw:
            return None
        nfkd = unicodedata.normalize("NFKD", raw)
        ascii_upper = "".join(c for c in nfkd if not unicodedata.combining(c)).upper().strip()
        ascii_upper = re.sub(r"\s+", " ", ascii_upper)
        if ascii_upper.startswith("BR-") or ascii_upper.startswith("BR "):
            candidate = ascii_upper[3:].strip()
            if candidate in cls._VALID_UFS:
                return candidate
            ascii_upper = candidate
        if ascii_upper in cls._VALID_UFS:
            return ascii_upper
        mapped = cls._UF_BY_STATE_NAME.get(ascii_upper)
        if mapped and mapped in cls._VALID_UFS:
            return mapped
        return None

    @classmethod
    def _extract_region_field(cls, address: dict, field_name: str) -> str | None:
        if not isinstance(address, dict):
            return None

        direct = address.get(field_name)
        if direct:
            if field_name == "state":
                norm = cls._normalize_uf(direct)
                if norm:
                    return norm
            else:
                direct_str = str(direct).strip()
                if direct_str:
                    return direct_str

        target_level_names = {
            "state": ("STATE", "PROVINCE"),
            "city": ("CITY", "COUNTY"),
            "district": ("DISTRICT", "TOWN"),
        }.get(field_name, ())
        target_levels = {
            "state": ("L1",),
            "city": ("L2",),
            "district": ("L3", "L4"),
        }.get(field_name, ())

        for container in (address.get("district_info"), address.get("region_info")):
            if isinstance(container, dict):
                if field_name == "state":
                    for cand in (container.get("iso_code"), container.get("address_code"), container.get(field_name)):
                        norm = cls._normalize_uf(cand)
                        if norm:
                            return norm
                else:
                    val = container.get(field_name)
                    if val and str(val).strip():
                        return str(val).strip()
            elif isinstance(container, list):
                for entry in container:
                    if not isinstance(entry, dict):
                        continue
                    level_name = str(entry.get("address_level_name") or entry.get("level") or "").strip().upper()
                    level_code = str(entry.get("address_level") or "").strip().upper()
                    if level_name in target_level_names or level_code in target_levels:
                        if field_name == "state":
                            for cand in (entry.get("iso_code"), entry.get("address_code"), entry.get("address_name")):
                                norm = cls._normalize_uf(cand)
                                if norm:
                                    return norm
                        else:
                            name = entry.get("address_name")
                            if name and str(name).strip():
                                return str(name).strip()
        return None

    @staticmethod
    def _is_masked_or_empty(value) -> bool:
        if value is None:
            return True
        s = str(value).strip()
        if not s:
            return True
        return all(ch in ("*", "x", "X") for ch in s)

    @classmethod
    def _lookup_viacep(cls, cep_digits: str) -> dict | None:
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

    _ADDR_ABBREV_MAP = {
        "av": "avenida",
        "r": "rua",
        "tv": "travessa",
        "al": "alameda",
        "rod": "rodovia",
        "est": "estrada",
        "pca": "praca",
        "ap": "apartamento",
        "apto": "apartamento",
        "bl": "bloco",
        "cj": "conjunto",
        "conj": "conjunto",
        "lj": "loja",
        "sl": "sala",
        "lt": "lote",
        "qd": "quadra",
    }

    _DETAIL_STREET_PREFIX_RE = re.compile(
        r"(?<!\w)(?:rua|r\.|av\.?|avenida|travessa|tv\.?|alameda|al\.?|rodovia|rod\.?|"
        r"estrada|est\.?|pra[çc]a|p[çc]a\.?|largo|servid[ãa]o|beco|viela)\b",
        re.IGNORECASE,
    )

    @staticmethod
    def _normalize_addr_cmp(text: str | None) -> str:
        if not text:
            return ""
        s = str(text).strip()
        s = re.sub(r"(\d)-(\d)", r"\1\2", s)
        nfkd = unicodedata.normalize("NFKD", s)
        no_accents = "".join(c for c in nfkd if not unicodedata.combining(c)).lower()
        cleaned = re.sub(r"[^a-z0-9]+", " ", no_accents)
        return re.sub(r"\s+", " ", cleaned).strip()

    @classmethod
    def _normalize_addr_cmp_expanded(cls, text: str | None) -> str:
        norm = cls._normalize_addr_cmp(text)
        if not norm:
            return ""
        tokens = [cls._ADDR_ABBREV_MAP.get(tok, tok) for tok in norm.split()]
        return " ".join(tokens)

    @classmethod
    def _is_redundant_complement_part(cls, text: str, known_fields: list[str]) -> bool:
        norm_text = cls._normalize_addr_cmp_expanded(text)
        if not norm_text:
            return True
        normalized_known = sorted(
            {cls._normalize_addr_cmp_expanded(f) for f in known_fields if f and cls._normalize_addr_cmp_expanded(f)},
            key=len,
            reverse=True,
        )
        if norm_text in normalized_known:
            return True
        remaining = norm_text
        for kf in normalized_known:
            remaining = re.sub(rf"(?<!\w){re.escape(kf)}(?!\w)", " ", remaining)
            remaining = re.sub(r"\s+", " ", remaining).strip()
            if not remaining:
                return True
        return not remaining

    @classmethod
    def _extract_from_address_detail(
        cls,
        address_detail: str,
        known_numero: str | None = None,
    ) -> tuple[str | None, str | None, str | None, str | None]:
        """Extrai (bairro, logradouro, numero, complemento) de strings concatenadas como 'Centro Av. X 415 Loja'."""
        detail = str(address_detail or "").strip()
        if not detail:
            return None, None, None, None
        m_street = cls._DETAIL_STREET_PREFIX_RE.search(detail)
        if not m_street:
            return None, None, None, None

        bairro_cand = detail[:m_street.start()].strip(" ,-/") or None
        street_rest = detail[m_street.start():].strip()
        if not street_rest:
            return bairro_cand, None, None, None

        logradouro_cand = None
        numero_cand = None
        comp_cand = None

        if known_numero and str(known_numero).upper() != "S/N":
            m_known = re.search(rf"(?<!\w){re.escape(str(known_numero).strip())}(?!\w)", street_rest, re.IGNORECASE)
            if m_known:
                logradouro_cand = street_rest[:m_known.start()].strip(" ,-/") or None
                numero_cand = str(known_numero).strip()
                comp_cand = street_rest[m_known.end():].strip(" ,-/") or None

        if logradouro_cand is None:
            # Procura primeiro token numérico isolado após o prefixo da via (evita cortar 'Av.' ou 'Rua')
            after_prefix = street_rest[len(m_street.group(0)):]
            m_num = re.search(r"(?:^|\s)(?:n[º°.]?\s*)?(\d+[a-zA-Z]?(?:\s+[qQlL]\d+)?|s/?n)(?!\s+d[aeo]s?\b)(?=\s|$|,)", after_prefix, re.IGNORECASE)
            if m_num:
                split_pos = len(m_street.group(0)) + m_num.start()
                end_pos = len(m_street.group(0)) + m_num.end()
                logradouro_cand = street_rest[:split_pos].strip(" ,-/") or None
                raw_n = m_num.group(1).strip()
                numero_cand = "S/N" if raw_n.upper() in ("SN", "S/N") else raw_n
                comp_cand = street_rest[end_pos:].strip(" ,-/") or None
            else:
                logradouro_cand = street_rest

        return bairro_cand, logradouro_cand, numero_cand, comp_cand

    @classmethod
    def _map_payment_method(cls, method_str: str | None) -> tuple[FiscalPagamentoEnum, str]:
        if not method_str or not str(method_str).strip():
            return FiscalPagamentoEnum.outros, "Outros"
        raw = str(method_str).strip()
        nfkd = unicodedata.normalize("NFKD", raw)
        m_norm = "".join(c for c in nfkd if not unicodedata.combining(c)).upper()
        if "PIX" in m_norm:
            return FiscalPagamentoEnum.pix, "PIX"
        if "CREDIT" in m_norm or "CREDITO" in m_norm or "CCDC" in m_norm:
            return FiscalPagamentoEnum.cartao_credito, "CARTÃO DE CRÉDITO"
        if "DEBIT" in m_norm or "DEBITO" in m_norm:
            return FiscalPagamentoEnum.cartao_debito, "CARTÃO DÉBITO"
        if "BOLETO" in m_norm:
            return FiscalPagamentoEnum.boleto_bancario, "BOLETO BANCÁRIO"
        return FiscalPagamentoEnum.outros, raw.upper()

    @staticmethod
    def _parse_number_and_complement(part: str) -> tuple[str | None, str | None]:
        s = str(part or "").strip()
        if not s:
            return None, None
        m_sn = re.match(r"^(?:n[º°.]?\s*)?(s/?n|sn|sem\s*n[uú]mero)(?:\s*[,;\-\s]\s*(.+))?$", s, re.IGNORECASE)
        if m_sn:
            rem = m_sn.group(2).strip() if m_sn.group(2) else None
            return "S/N", rem
        m_num = re.match(r"^(?:n[º°.]?\s*)?(\d+[a-zA-Z]?)(?:\s*[,;\-\s]\s*([^º°].+))?$", s, re.IGNORECASE)
        if m_num:
            num = m_num.group(1).strip()
            rem = m_num.group(2).strip() if m_num.group(2) else None
            return num, rem
        return None, s

    @classmethod
    def _parse_tiktok_address(cls, address: dict) -> dict:
        if not isinstance(address, dict):
            address = {}

        cep_raw = address.get("postal_code") or address.get("zipcode") or ""
        cep_digits = "".join(filter(str.isdigit, str(cep_raw)))
        cep = cep_digits[:9]
        estado = cls._extract_region_field(address, "state")
        cidade = cls._extract_region_field(address, "city")
        district = cls._extract_region_field(address, "district")
        if cls._is_masked_or_empty(cidade):
            cidade = None
        if cls._is_masked_or_empty(district):
            district = None

        line1 = "" if cls._is_masked_or_empty(address.get("address_line1")) else str(address.get("address_line1")).strip()
        line2 = "" if cls._is_masked_or_empty(address.get("address_line2")) else str(address.get("address_line2")).strip()
        line3 = "" if cls._is_masked_or_empty(address.get("address_line3")) else str(address.get("address_line3")).strip()
        line4 = "" if cls._is_masked_or_empty(address.get("address_line4")) else str(address.get("address_line4")).strip()
        address_detail = "" if cls._is_masked_or_empty(address.get("address_detail")) else str(address.get("address_detail")).strip()
        full_address = "" if cls._is_masked_or_empty(address.get("full_address")) else str(address.get("full_address")).strip()

        is_masked = not line1 and bool(str(address.get("address_line1") or "").strip())
        line1_is_street = bool(line1 and cls._STREET_PREFIX_RE.match(line1))
        line2_is_street = bool(line2 and cls._STREET_PREFIX_RE.match(line2))
        line1_matches_district = bool(district and line1 and line1.lower() == district.lower())

        is_br_layout = False
        if not is_masked and line1 and line2:
            if line1_matches_district or line2_is_street:
                is_br_layout = True
            elif not line1_is_street and (
                line3
                or line4
                or (len(line2) > len(line1) and not cls._SHORT_NON_STREET_RE.match(line2))
            ):
                is_br_layout = True

        logradouro = None
        numero = None
        complemento_parts = []
        bairro = district

        if is_br_layout:
            bairro = district or line1
            if "," in line2:
                parts = [p.strip() for p in line2.split(",") if p.strip()]
                if parts:
                    logradouro = parts[0]
                    for part in parts[1:]:
                        if numero is None:
                            parsed_num, rem = cls._parse_number_and_complement(part)
                            if parsed_num is not None:
                                numero = parsed_num
                                if rem:
                                    complemento_parts.append(rem)
                                continue
                        complemento_parts.append(part)
            else:
                m_trailing = re.match(
                    r"^(.+?)\s+(?:n[º°.]?\s*)?(\d+[a-zA-Z]?|s/?n)$",
                    line2,
                    re.IGNORECASE,
                )
                if m_trailing:
                    prefix_words = m_trailing.group(1).strip().split()
                    last_word = prefix_words[-1].lower() if prefix_words else ""
                    if len(prefix_words) >= 2 and last_word not in (
                        "rua", "avenida", "av", "quadra", "setor", "via", "lote", "bloco", "km"
                    ):
                        logradouro = m_trailing.group(1).strip()
                        raw_t = m_trailing.group(2).strip()
                        numero = "S/N" if raw_t.upper() in ("SN", "S/N") else raw_t
                    else:
                        logradouro = line2
                else:
                    logradouro = line2

            for extra in (line3, line4):
                if not extra:
                    continue
                extra_parts = [p.strip() for p in extra.split(",") if p.strip()] if "," in extra else [extra]
                for ep in extra_parts:
                    if numero is None:
                        parsed_num, rem = cls._parse_number_and_complement(ep)
                        if parsed_num is not None:
                            numero = parsed_num
                            if rem:
                                complemento_parts.append(rem)
                            continue
                    if ep not in complemento_parts:
                        complemento_parts.append(ep)
        else:
            if line1 and "," in line1 and line1_is_street:
                l1_parts = [p.strip() for p in line1.split(",") if p.strip()]
                if l1_parts:
                    logradouro = l1_parts[0]
                    for part in l1_parts[1:]:
                        if numero is None:
                            parsed_num, rem = cls._parse_number_and_complement(part)
                            if parsed_num is not None:
                                numero = parsed_num
                                if rem:
                                    complemento_parts.append(rem)
                                continue
                        complemento_parts.append(part)
            else:
                logradouro = line1 or None

            if line2:
                if len(line2) > 20:
                    parsed_num, rem = cls._parse_number_and_complement(line2)
                    if parsed_num is not None:
                        numero = parsed_num
                        if rem:
                            complemento_parts.append(rem)
                    else:
                        numero = line2[:20]
                        rem = line2[20:].strip()
                        if rem:
                            complemento_parts.append(rem)
                elif numero is None:
                    numero = line2
                else:
                    complemento_parts.append(line2)

            for extra in (line3, line4):
                if not extra:
                    continue
                extra_parts = [p.strip() for p in extra.split(",") if p.strip()] if "," in extra else [extra]
                for ep in extra_parts:
                    if ep not in complemento_parts:
                        complemento_parts.append(ep)

        # Fallback inteligente de full_address (modo offline inclusive) antes do ViaCEP
        if full_address and (not logradouro or not bairro or not numero):
            state_names_for_uf = [
                name for name, uf in cls._UF_BY_STATE_NAME.items() if estado and uf == estado
            ]
            skip_norms = {
                cls._normalize_addr_cmp(v)
                for v in [cep_digits, cidade, estado, "brasil", "brazil", *state_names_for_uf]
                if v and cls._normalize_addr_cmp(v)
            }
            filtered = []
            for p in full_address.split(","):
                p_clean = p.strip()
                if not p_clean:
                    continue
                p_norm = cls._normalize_addr_cmp(p_clean)
                if p_norm in skip_norms:
                    continue
                filtered.append(p_clean)

            if not estado and len(filtered) >= 4:
                last_clean = filtered[-1].strip()
                last_norm_upper = cls._normalize_addr_cmp(last_clean).upper()
                if len(last_clean) == 2 or last_norm_upper in cls._UF_BY_STATE_NAME:
                    uf_cand = cls._normalize_uf(last_clean)
                    if uf_cand:
                        estado = uf_cand
                        filtered.pop()

            if not cidade and estado and len(filtered) >= 4:
                cidade = filtered.pop()

            if (
                logradouro
                and not bairro
                and not cls._STREET_PREFIX_RE.match(logradouro)
                and len(filtered) >= 2
                and cls._STREET_PREFIX_RE.match(filtered[0])
                and cls._normalize_addr_cmp(logradouro) in [cls._normalize_addr_cmp(p) for p in filtered[1:]]
            ):
                bairro = logradouro
                logradouro = None

            already_norms = {
                cls._normalize_addr_cmp(v)
                for v in [logradouro, bairro, numero]
                if v and cls._normalize_addr_cmp(v)
            }
            filtered = [p for p in filtered if cls._normalize_addr_cmp(p) not in already_norms]

            if not logradouro and filtered:
                logradouro = filtered.pop(0)

            if not numero and filtered:
                for idx, part in enumerate(filtered):
                    parsed_num, rem = cls._parse_number_and_complement(part)
                    if parsed_num is not None:
                        numero = parsed_num
                        filtered.pop(idx)
                        if rem:
                            complemento_parts.append(rem)
                        break

            if not bairro and filtered:
                non_comp_idx = next(
                    (i for i, p in enumerate(filtered) if not cls._SHORT_NON_STREET_RE.match(p)),
                    0,
                )
                bairro = filtered.pop(non_comp_idx)

            for rem_part in filtered:
                if rem_part not in complemento_parts:
                    complemento_parts.append(rem_part)

            if not logradouro:
                logradouro = full_address

        # Fallback estruturado via address_detail quando logradouro/bairro ainda estiverem ausentes
        if address_detail and (not logradouro or not bairro):
            d_bairro, d_logr, d_num, d_comp = cls._extract_from_address_detail(
                address_detail,
                known_numero=numero,
            )
            if not bairro and d_bairro:
                bairro = d_bairro
            if not logradouro and d_logr:
                logradouro = d_logr
            if (not numero or str(numero).upper() == "S/N") and d_num:
                numero = d_num
            if d_comp and d_comp not in complemento_parts:
                complemento_parts.append(d_comp)

        # ViaCEP: consultar apenas quando CEP tem 8 dígitos e falta algum campo essencial
        if len(cep_digits) == 8 and (not logradouro or not bairro or not cidade or not estado):
            viacep_data = cls._lookup_viacep(cep_digits)
            if isinstance(viacep_data, dict):
                if not logradouro and viacep_data.get("logradouro"):
                    logradouro = str(viacep_data["logradouro"]).strip()
                if not bairro and viacep_data.get("bairro"):
                    bairro = str(viacep_data["bairro"]).strip()
                if not cidade and viacep_data.get("localidade"):
                    cidade = str(viacep_data["localidade"]).strip()
                if not estado and viacep_data.get("uf"):
                    estado = cls._normalize_uf(viacep_data["uf"])

        if not numero or not str(numero).strip():
            numero = "S/N"
        elif len(str(numero).strip()) > 20:
            s_num = str(numero).strip()
            parsed_num, rem = cls._parse_number_and_complement(s_num)
            if parsed_num is not None and len(parsed_num) <= 20:
                numero = parsed_num
                if rem and rem not in complemento_parts:
                    complemento_parts.insert(0, rem)
            else:
                numero = s_num[:20]
                rem = s_num[20:].strip()
                if rem and rem not in complemento_parts:
                    complemento_parts.insert(0, rem)

        state_names_known = [
            name for name, uf in cls._UF_BY_STATE_NAME.items() if estado and uf == estado
        ]
        known_fields = [
            v
            for v in [
                logradouro,
                bairro,
                numero if numero and str(numero).upper() != "S/N" else None,
                cidade,
                estado,
                cep_digits,
                *state_names_known,
            ]
            if v
        ]
        deduped_complemento = []
        seen_comp_norms = set()
        for ep in complemento_parts:
            if cls._is_redundant_complement_part(ep, known_fields):
                continue
            ep_norm = cls._normalize_addr_cmp(ep)
            if ep_norm in seen_comp_norms:
                continue
            seen_comp_norms.add(ep_norm)
            deduped_complemento.append(ep)

        if address_detail and address_detail not in (line1, line2, line3, line4, full_address):
            extra_detail_parts = [p.strip() for p in address_detail.split(",") if p.strip()] if "," in address_detail else [address_detail]
            for ep in extra_detail_parts:
                if cls._is_redundant_complement_part(ep, [*known_fields, *deduped_complemento]):
                    continue
                ep_norm = cls._normalize_addr_cmp(ep)
                if ep_norm in seen_comp_norms:
                    continue
                seen_comp_norms.add(ep_norm)
                deduped_complemento.append(ep)

        complemento_raw = ", ".join(deduped_complemento) if deduped_complemento else None
        return {
            "cep": cep,
            "estado": estado,
            "cidade": str(cidade).strip()[:100] if cidade and str(cidade).strip() else None,
            "bairro": str(bairro).strip()[:100] if bairro and str(bairro).strip() else None,
            "logradouro": str(logradouro).strip()[:255] if logradouro and str(logradouro).strip() else None,
            "numero": (str(numero).strip() or "S/N")[:20],
            "complemento": str(complemento_raw).strip()[:100] if complemento_raw and str(complemento_raw).strip() else None,
        }

    @classmethod
    def _merge_address_with_customer_fallback(cls, parsed_address: dict, cliente_erp) -> dict:
        """Completa campos de endereço ausentes no pedido com o cadastro do cliente apenas quando compatível."""
        merged = dict(parsed_address or {})
        if not cliente_erp:
            return merged

        order_cep = "".join(filter(str.isdigit, str(merged.get("cep") or "")))
        cust_cep = "".join(filter(str.isdigit, str(getattr(cliente_erp, "cep", None) or "")))
        if order_cep and cust_cep and order_cep != cust_cep:
            return merged

        order_uf = cls._normalize_uf(merged.get("estado"))
        cust_uf = cls._normalize_uf(getattr(cliente_erp, "estado", None))
        if order_uf and cust_uf and order_uf != cust_uf:
            return merged

        for field in ("cep", "estado", "cidade", "bairro", "logradouro", "complemento"):
            if not merged.get(field):
                cust_val = getattr(cliente_erp, field, None)
                if not cls._is_masked_or_empty(cust_val):
                    merged[field] = str(cust_val).strip()

        cur_num = str(merged.get("numero") or "").strip()
        if not cur_num or cur_num.upper() == "S/N":
            cust_num = getattr(cliente_erp, "numero", None)
            if not cls._is_masked_or_empty(cust_num) and str(cust_num).strip().upper() != "S/N":
                merged["numero"] = str(cust_num).strip()[:20]

        return merged

    @staticmethod
    def _is_date_only_string(val) -> bool:
        if not isinstance(val, str):
            return False
        s = val.strip()
        return len(s) == 10 and s[4] == "-" and s[7] == "-" and s[:4].isdigit() and s[5:7].isdigit() and s[8:10].isdigit()

    @staticmethod
    def _parse_filter_datetime(val) -> datetime | None:
        if val is None or isinstance(val, bool):
            return None
        if isinstance(val, datetime):
            return val if val.tzinfo is not None else val.replace(tzinfo=timezone.utc)
        if isinstance(val, (int, float)):
            try:
                return datetime.fromtimestamp(val, tz=timezone.utc)
            except (TypeError, ValueError, OSError):
                return None
        if isinstance(val, str):
            s = val.strip()
            if not s:
                return None
            iso_candidate = f"{s[:-1]}+00:00" if s.endswith("Z") else s
            try:
                dt = datetime.fromisoformat(iso_candidate)
                return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
            except ValueError:
                pass
            for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%d/%m/%Y"):
                try:
                    dt = datetime.strptime(s, fmt)
                    return dt.replace(tzinfo=timezone.utc)
                except ValueError:
                    continue
            try:
                return datetime.fromtimestamp(float(s), tz=timezone.utc)
            except (TypeError, ValueError, OSError):
                return None
        return None

    @staticmethod
    def _normalize_bool_filter(val) -> bool | None:
        if isinstance(val, bool):
            return val
        if val is None:
            return None
        s = str(val).strip().lower()
        if s in ("true", "sim", "1", "yes", "s"):
            return True
        if s in ("false", "não", "nao", "0", "no", "n"):
            return False
        return None

    @classmethod
    def _matches_single_filter(cls, order: dict, filtro: dict) -> bool:
        field = filtro.get("field")
        if not field:
            return True
        operator = str(filtro.get("operator") or "equals").strip().lower()
        value = filtro.get("value")

        if value is None or (isinstance(value, str) and value.strip() == ""):
            return True

        if isinstance(value, str) and "," in value and (
            operator in ("equals", "eq", "neq", "in") or field == "ja_importado"
        ):
            parts = [p.strip() for p in value.split(",") if p.strip()]
            if not parts:
                return True
            value = parts

        order_raw = order.get(field)

        if field == "ja_importado" or isinstance(order_raw, bool):
            order_bool = bool(order_raw)
            if isinstance(value, list):
                bool_vals = [b for b in (cls._normalize_bool_filter(v) for v in value) if b is not None]
                if not bool_vals:
                    return True
                return (order_bool not in bool_vals) if operator == "neq" else (order_bool in bool_vals)
            target_bool = cls._normalize_bool_filter(value)
            if target_bool is None:
                return True
            return (order_bool != target_bool) if operator == "neq" else (order_bool == target_bool)

        if field in ("create_time", "update_time") and not isinstance(value, list):
            item_dt = cls._parse_filter_datetime(order_raw)
            target_dt = cls._parse_filter_datetime(value)
            if target_dt is None:
                return True
            if item_dt is None:
                return False
            if operator == "lte":
                if cls._is_date_only_string(value):
                    target_dt = target_dt.replace(hour=23, minute=59, second=59, microsecond=999999)
                return item_dt <= target_dt
            if operator == "gte":
                return item_dt >= target_dt
            if operator == "gt":
                return item_dt > target_dt
            if operator == "lt":
                return item_dt < target_dt
            if operator == "equals":
                if cls._is_date_only_string(value):
                    return item_dt.date() == target_dt.date()
                return item_dt == target_dt
            if operator == "neq":
                if cls._is_date_only_string(value):
                    return item_dt.date() != target_dt.date()
                return item_dt != target_dt

        if operator in ("gte", "lte", "gt", "lt") and not isinstance(value, list):
            try:
                item_num = float(order_raw)
                target_num = float(value)
                if operator == "gte":
                    return item_num >= target_num
                if operator == "lte":
                    return item_num <= target_num
                if operator == "gt":
                    return item_num > target_num
                return item_num < target_num
            except (TypeError, ValueError):
                return False

        if isinstance(value, list):
            val_list = [str(v).strip().lower() for v in value if v is not None and str(v).strip() != ""]
            if not val_list:
                return True
            item_val = str(order_raw or "").lower()
            if operator == "contains":
                return any(v in item_val for v in val_list)
            if operator == "neq":
                return item_val not in val_list
            return item_val in val_list

        filter_val = str(value).strip().lower()
        if not filter_val:
            return True
        item_val = str(order_raw or "").lower()
        if operator == "contains":
            return filter_val in item_val
        if operator == "starts_with":
            return item_val.startswith(filter_val)
        if operator == "ends_with":
            return item_val.endswith(filter_val)
        if operator == "neq":
            return item_val != filter_val
        return item_val == filter_val

    @staticmethod
    def _matches_search_term(order: dict, search_term: str | None) -> bool:
        if not search_term or not str(search_term).strip():
            return True
        term = str(search_term).strip().lower()
        recipient = order.get("recipient_address")
        recipient_dict = recipient if isinstance(recipient, dict) else {}
        candidates = (
            order.get("order_id"),
            order.get("id"),
            order.get("buyer_email"),
            order.get("order_status"),
            order.get("payment_method"),
            order.get("buyer_name"),
            order.get("package_id"),
            recipient_dict.get("name"),
            recipient_dict.get("first_name"),
            recipient_dict.get("last_name"),
        )
        return any(term in str(val).lower() for val in candidates if val)

    @classmethod
    def _sort_orders(
        cls,
        orders: list[dict],
        sort_by: str | None = "create_time",
        sort_order: str | None = "desc",
    ) -> list[dict]:
        effective_field = "create_time" if sort_by in (None, "", "id", "create_time") else sort_by
        reverse = str(sort_order or "desc").strip().lower() != "asc"

        def _sort_key(order: dict):
            val = order.get(effective_field)
            if effective_field in ("create_time", "update_time"):
                dt = cls._parse_filter_datetime(val)
                return dt.timestamp() if dt is not None else 0.0
            if effective_field in ("payment_amount", "total_amount"):
                try:
                    return float(val or 0.0)
                except (TypeError, ValueError):
                    return 0.0
            if effective_field == "ja_importado":
                return 1 if val else 0
            return str(val or "").lower()

        return sorted(orders, key=_sort_key, reverse=reverse)

    @classmethod
    def _build_search_body(cls, active_filters) -> dict:
        if not isinstance(active_filters, list):
            return {}
        search_body = {}
        status_candidates = []
        for filtro in active_filters:
            if not isinstance(filtro, dict):
                continue
            field = filtro.get("field")
            op = str(filtro.get("operator") or "equals").strip().lower()
            val = filtro.get("value")

            if field == "order_status" and op in ("equals", "eq"):
                if isinstance(val, str) and val.strip():
                    parts = [p.strip().upper() for p in val.split(",") if p.strip()]
                    if len(parts) == 1:
                        status_candidates.append(parts[0])
                    elif len(parts) > 1:
                        status_candidates.append("__MULTIPLE__")
                elif isinstance(val, list):
                    parts = [str(p).strip().upper() for p in val if p is not None and str(p).strip()]
                    if len(parts) == 1:
                        status_candidates.append(parts[0])
                    elif len(parts) > 1:
                        status_candidates.append("__MULTIPLE__")
            elif field == "create_time" and not isinstance(val, list):
                dt = cls._parse_filter_datetime(val)
                if dt is None:
                    continue
                if op in ("gte", "gt"):
                    search_body["create_time_ge"] = int(dt.timestamp()) + (1 if op == "gt" else 0)
                elif op in ("lte", "lt"):
                    if op == "lte" and cls._is_date_only_string(val):
                        dt = dt.replace(hour=23, minute=59, second=59)
                    search_body["create_time_lt"] = int(dt.timestamp()) + (1 if op == "lte" else 0)

        if len(status_candidates) == 1 and status_candidates[0] != "__MULTIPLE__":
            search_body["order_status"] = status_candidates[0]
        return search_body

    def list_orders(
        self,
        limit: int = 10,
        offset: int = 0,
        filters=None,
        sort_by: str = "create_time",
        sort_order: str = "desc",
        search_term: str = None,
    ) -> dict:
        """
        Lista pedidos do Tiktok Shop via Open API v202309+.
        """
        logger.info(
            f"Listando pedidos Tiktok Shop para empresa {self.id_empresa} "
            f"(limit={limit}, offset={offset}, sort_by={sort_by}, sort_order={sort_order})"
        )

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

        sort_field = "update_time" if sort_by == "update_time" else "create_time"
        api_sort_order = "ASC" if str(sort_order or "desc").strip().lower() == "asc" else "DESC"
        search_body = self._build_search_body(active_filters)

        max_pages = 5
        page_size = 100
        has_local_filter = bool(active_filters) or bool(search_term and str(search_term).strip())
        needs_local_sort = sort_by not in (None, "", "id", "create_time", "update_time")

        kept_raw_orders = []
        dropped_excluded_count = 0
        next_page_token = None
        api_total_count = None

        for _ in range(max_pages):
            req_params = {
                "page_size": page_size,
                "sort_field": sort_field,
                "sort_order": api_sort_order,
            }
            if next_page_token:
                req_params["page_token"] = next_page_token

            data = self._make_request(
                "POST",
                "/order/202309/orders/search",
                params=req_params,
                body=search_body,
            )
            if isinstance(data, dict):
                page_orders = data.get("orders") or []
                next_page_token = data.get("next_page_token")
                if data.get("total_count") is not None:
                    api_total_count = data.get("total_count")
            else:
                page_orders = []
                next_page_token = None

            for raw_order in page_orders:
                raw_status = str(raw_order.get("status") or raw_order.get("order_status") or "").strip().upper()
                if raw_status in self.EXCLUDED_ORDER_STATUSES:
                    dropped_excluded_count += 1
                    continue
                kept_raw_orders.append(raw_order)

            if not next_page_token:
                break
            if not has_local_filter and not needs_local_sort and len(kept_raw_orders) >= offset + limit:
                break

        orders = []
        for raw_order in kept_raw_orders:
            order_id = str(raw_order.get("id") or raw_order.get("order_id") or "")
            order_status = raw_order.get("status") or raw_order.get("order_status") or ""
            payment = raw_order.get("payment") or raw_order.get("payment_info") or {}
            total_amount = float(payment.get("total_amount") or 0)
            create_time = self._normalize_create_time(raw_order.get("create_time"))
            packages = raw_order.get("packages") or []
            package_id = (
                packages[0].get("id")
                if isinstance(packages, list) and packages and isinstance(packages[0], dict)
                else None
            )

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
                "package_id": package_id,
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
                    elif isinstance(filtro, dict):
                        if not self._matches_single_filter(order, filtro):
                            match = False
                    if not match:
                        break

                if match:
                    filtered_orders.append(order)
            orders = filtered_orders

        if search_term and str(search_term).strip():
            orders = [o for o in orders if self._matches_search_term(o, search_term)]

        orders = self._sort_orders(orders, sort_by=sort_by, sort_order=sort_order)

        total_count = len(orders)
        if (
            not has_local_filter
            and not needs_local_sort
            and dropped_excluded_count == 0
            and next_page_token
            and api_total_count is not None
        ):
            total_count = max(total_count, int(api_total_count))

        orders = orders[offset : offset + limit]

        formatted_items = [order.copy() for order in orders]

        dynamic_filters = [
            {
                "label": "Status",
                "value": "order_status",
                "type": "multiselect",
                "options": [
                    {"label": "On Hold", "value": "ON_HOLD"},
                    {"label": "Awaiting Shipment", "value": "AWAITING_SHIPMENT"},
                    {"label": "Partially Shipping", "value": "PARTIALLY_SHIPPING"},
                    {"label": "Awaiting Collection", "value": "AWAITING_COLLECTION"},
                    {"label": "In Transit", "value": "IN_TRANSIT"},
                    {"label": "Delivered", "value": "DELIVERED"},
                    {"label": "Completed", "value": "COMPLETED"},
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
            address = order_data.get("recipient_address") or {}
            parsed_address = self._parse_tiktok_address(address)
            cliente_erp = self._find_or_create_customer(order_data, parsed_address=parsed_address)
            parsed_address = self._merge_address_with_customer_fallback(parsed_address, cliente_erp)

            itens_erp = []
            produtos_criados = []
            total_calculado = 0.0
            total_peso = 0.0

            line_items = order_data.get("line_items") or order_data.get("item_list") or []
            grouped_items = []
            group_index = {}
            for item in line_items:
                sku = item.get("seller_sku") or item.get("sku_id") or "SKU-INDEFINIDO"
                product_name = item.get("product_name") or "Produto Importado Tiktok"
                sale_price = float(item.get("sale_price") or 0)
                quantity = int(float(item.get("quantity") or 1))
                group_key = (sku, round(sale_price, 4))
                if group_key in group_index:
                    grouped_items[group_index[group_key]]["quantity"] += quantity
                else:
                    group_index[group_key] = len(grouped_items)
                    grouped_items.append({
                        "sku": sku,
                        "product_name": product_name,
                        "sale_price": sale_price,
                        "quantity": quantity,
                    })

            produtos_cache = {}
            for item in grouped_items:
                sku = item["sku"]
                product_name = item["product_name"]
                sale_price = item["sale_price"]
                quantity = item["quantity"]

                if sku in produtos_cache:
                    produto = produtos_cache[sku]
                else:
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
                    produtos_cache[sku] = produto

                peso_unitario = float(getattr(produto, "peso", 0.0) or 0.0)
                subtotal = round(quantity * sale_price, 2)
                itens_erp.append({
                    "id_produto": produto.id_sequencial if produto.id_sequencial is not None else produto.id,
                    "sku": produto.sku,
                    "descricao": produto.descricao,
                    "quantidade": quantity,
                    "valor_unitario": sale_price,
                    "subtotal": subtotal,
                    "peso_unitario": peso_unitario,
                    "ipi_aliquota": 0.0,
                    "valor_ipi": 0.0,
                    "total_com_ipi": subtotal,
                })
                total_calculado += subtotal
                total_peso += peso_unitario * quantity

            payment = order_data.get("payment") or order_data.get("payment_info") or {}
            shipping_amount = float(payment.get("shipping_fee") or 0)
            total_order = float(payment.get("total_amount") or total_calculado)
            raw_payment_method = (
                order_data.get("payment_method_name")
                or order_data.get("payment_method")
                or order_data.get("payment_method_code")
                or payment.get("payment_method_name")
                or payment.get("payment_method")
            )
            pagamento_enum, pagamento_desc = self._map_payment_method(raw_payment_method)
            caixa_padrao = getattr(self.config, "caixa_padrao", None)
            ind_pag = 1 if pagamento_enum.value in ("03", "05", "14", "15") else 0

            tiktok_status = order_data.get("status") or order_data.get("order_status")
            packages = order_data.get("packages") or []
            package_id = str(packages[0].get("id")) if packages and isinstance(packages[0], dict) and packages[0].get("id") else None

            novo_pedido = models.Pedido(
                id_empresa=self.id_empresa,
                id_cliente=cliente_erp.id_sequencial if cliente_erp else None,
                id_vendedor=self.config.vendedor_padrao_id,
                id_transportadora=getattr(self.config, "transportadora_padrao_id", None),
                situacao=self.config.situacao_pedido_inicial,
                data_orcamento=datetime.now(),
                data_validade=datetime.now(),
                origem_venda="Tiktok Shop",
                total=total_order,
                total_desconto=total_order,
                valor_frete=shipping_amount,
                ipi_frete=0,
                total_frete=round(shipping_amount, 2),
                modalidade_frete=PedidoModalidadeFreteEnum.cif,
                volumes_quantidade=1,
                volumes_peso_bruto=round(total_peso, 3) if total_peso > 0 else None,
                volumes_peso_liquido=round(total_peso, 3) if total_peso > 0 else None,
                pagamento=pagamento_enum,
                pagamento_descricao=pagamento_desc,
                caixa_destino_origem=caixa_padrao,
                pagamentos=[{
                    "pagamento": pagamento_enum.value,
                    "pagamento_descricao": pagamento_desc,
                    "caixa_destino_origem": caixa_padrao or "",
                    "valor": total_order,
                    "ind_pag": ind_pag,
                }],
                endereco_cep=parsed_address["cep"],
                endereco_logradouro=parsed_address["logradouro"],
                endereco_numero=parsed_address["numero"],
                endereco_complemento=parsed_address["complemento"],
                endereco_bairro=parsed_address["bairro"],
                endereco_cidade=parsed_address["cidade"],
                endereco_estado=parsed_address["estado"],
                itens=itens_erp,
                tiktok_order_id=str(order_id),
                tiktok_package_id=package_id,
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
            try:
                self.db.rollback()
            except Exception:
                pass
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

    def _resolve_package_ids(
        self, order_id: str, pedido=None, package_id: str | None = None
    ) -> list[str]:
        """Resolve os package_ids de um pedido TikTok Shop, consultando a API se necessário."""
        if package_id:
            return [str(package_id)]
        existing_pkg = getattr(pedido, "tiktok_package_id", None) if pedido is not None else None
        if existing_pkg:
            return [str(existing_pkg)]

        data = self._make_request("GET", "/order/202309/orders", params={"ids": str(order_id)})
        orders = data.get("orders", []) if isinstance(data, dict) else []
        if not orders:
            return []

        order = orders[0] if isinstance(orders[0], dict) else {}
        package_ids = [
            str(p["id"])
            for p in (order.get("packages") or [])
            if isinstance(p, dict) and p.get("id")
        ]
        if package_ids and pedido is not None:
            pedido.tiktok_package_id = package_ids[0]
            self.db.commit()
        return package_ids

    def upload_xml(
        self,
        order_id: str,
        xml_content: str,
        chave_acesso: str | None = None,
        numero_nf: str | None = None,
        package_id: str | None = None,
    ) -> dict:
        """Transmite o XML da NF-e autorizada para o TikTok Shop via POST /fulfillment/202502/invoice/upload."""
        logger.info(f"Iniciando transmissão de XML da NF-e para o pedido TikTok {order_id}")

        if isinstance(xml_content, (bytes, bytearray)):
            xml_str = bytes(xml_content).decode("utf-8", errors="ignore").strip()
        else:
            xml_str = str(xml_content or "").strip()

        if not xml_str:
            return {"status": "error", "message": "Conteúdo XML da NF-e está vazio."}

        if not xml_str.startswith("<?xml"):
            xml_str = '<?xml version="1.0" encoding="UTF-8"?>' + xml_str

        xml_bytes = xml_str.encode("utf-8")
        if len(xml_bytes) > 1_048_576:
            return {
                "status": "error",
                "message": "XML da NF-e excede o limite máximo de 1 MB (1.048.576 bytes) do TikTok Shop.",
            }

        b64_xml = base64.b64encode(xml_bytes).decode("ascii")

        pedido = self.db.query(models.Pedido).filter(
            models.Pedido.tiktok_order_id == str(order_id),
            models.Pedido.id_empresa == self.id_empresa,
        ).first()

        try:
            package_ids = self._resolve_package_ids(
                str(order_id), pedido=pedido, package_id=package_id
            )
            if not package_ids:
                return {
                    "status": "error",
                    "message": "Package ID do TikTok Shop não encontrado para este pedido.",
                }

            body = {
                "invoices": [
                    {
                        "package_id": pid,
                        "order_ids": [str(order_id)],
                        "file_type": "XML",
                        "file": b64_xml,
                    }
                    for pid in package_ids
                ]
            }

            res = self._make_request("POST", "/fulfillment/202502/invoice/upload", body=body)
            res_dict = res if isinstance(res, dict) else {}
            data = res_dict.get("data") if isinstance(res_dict.get("data"), dict) else {}
            errors = res_dict.get("errors") or data.get("errors") or []
            if not isinstance(errors, list):
                errors = [errors]

            is_idempotent = bool(errors) and all(
                isinstance(err, dict) and str(err.get("code")) == "10007014"
                for err in errors
            )

            if not errors or is_idempotent:
                if pedido is not None:
                    pedido.tiktok_xml_enviado = True
                    historico = list(getattr(pedido, "tiktok_historico", None) or [])
                    historico.append({
                        "evento": "ENVIO_XML",
                        "status": "ALREADY_SENT" if is_idempotent else "SUCCESS",
                        "package_ids": package_ids,
                        "chave_acesso": chave_acesso,
                        "numero_nf": numero_nf,
                        "data": datetime.now(timezone.utc).isoformat(),
                    })
                    pedido.tiktok_historico = historico
                    self.db.commit()

                msg = (
                    "XML já constava enviado no TikTok Shop."
                    if is_idempotent
                    else "XML da NF-e transmitido com sucesso para o TikTok Shop!"
                )
                log_info(
                    "Integracoes",
                    "Tiktok",
                    "upload_xml",
                    LogStatus.SUCCESS,
                    msg,
                    context={
                        "id_empresa": self.id_empresa,
                        "order_id": str(order_id),
                        "package_ids": package_ids,
                    },
                )
                return {"status": "success", "message": msg, "response": res_dict}

            err_parts = []
            for err in errors:
                if isinstance(err, dict):
                    code = err.get("code")
                    detail_msg = err.get("message") or str(err)
                    err_parts.append(f"{code}: {detail_msg}" if code is not None else detail_msg)
                else:
                    err_parts.append(str(err))
            err_msg = "; ".join(err_parts) or "Erro ao enviar XML da NF-e para o TikTok Shop."

            log_error(
                "Integracoes",
                "Tiktok",
                "upload_xml",
                TikTokErrorCode.API_ERROR,
                f"Erro ao transmitir XML para TikTok Shop (Pedido {order_id}): {err_msg}",
                context={
                    "id_empresa": self.id_empresa,
                    "order_id": str(order_id),
                    "errors": errors,
                },
            )
            return {"status": "error", "message": err_msg, "details": res_dict}

        except HTTPException as he:
            log_error(
                "Integracoes",
                "Tiktok",
                "upload_xml",
                TikTokErrorCode.API_ERROR,
                f"Erro HTTP ao transmitir XML para TikTok Shop ({order_id}): {he.detail}",
                exc=he,
                context={"id_empresa": self.id_empresa, "order_id": str(order_id)},
            )
            return {"status": "error", "message": str(he.detail)}
        except Exception as e:
            log_error(
                "Integracoes",
                "Tiktok",
                "upload_xml",
                TikTokErrorCode.API_ERROR,
                f"Exceção ao transmitir XML para TikTok Shop ({order_id}): {str(e)}",
                exc=e,
                context={"id_empresa": self.id_empresa, "order_id": str(order_id)},
            )
            return {
                "status": "error",
                "message": f"Falha ao enviar XML para o TikTok Shop: {str(e)}",
            }

    def _find_or_create_customer(
        self, order_data: dict, parsed_address: dict | None = None
    ) -> models.Cadastro:
        address = order_data.get("recipient_address") or {}
        email_raw = order_data.get("buyer_email")
        email = email_raw.strip() if isinstance(email_raw, str) and email_raw.strip() else None
        phone = address.get("phone_number") or address.get("phone")

        buyer_user = (
            order_data.get("buyer_nickname")
            or order_data.get("buyer_username")
            or order_data.get("buyer_user_name")
        )
        cpf_name_raw = order_data.get("cpf_name")
        addr_name_raw = address.get("name")
        nome_raw = cpf_name_raw or addr_name_raw or buyer_user or "CLIENTE TIKTOK"
        nome_razao = str(nome_raw).strip().upper()[:100] or "CLIENTE TIKTOK"

        cpf_name_str = str(cpf_name_raw or "").strip()
        addr_name_str = str(addr_name_raw or "").strip()
        if buyer_user and str(buyer_user).strip():
            fantasia = str(buyer_user).strip().upper()[:100]
        elif cpf_name_str and addr_name_str and addr_name_str.upper() != cpf_name_str.upper():
            fantasia = addr_name_str.upper()[:100]
        else:
            fantasia = None

        payment = order_data.get("payment") or {}
        if not isinstance(payment, dict):
            payment = {}
        raw_doc = ""
        for candidate in (
            order_data.get("cpf"),
            order_data.get("cpf_number"),
            order_data.get("tax_id"),
            order_data.get("buyer_tax_id"),
            address.get("cpf"),
            address.get("tax_id"),
            payment.get("cpf"),
        ):
            if candidate and "".join(filter(str.isdigit, str(candidate))):
                raw_doc = candidate
                break
        clean_doc = "".join(filter(str.isdigit, str(raw_doc)))
        if len(clean_doc) == 14 and clean_doc != "00000000000000":
            cpf_cnpj = clean_doc
            tipo_pessoa = CadastroTipoPessoaEnum.juridica
        elif len(clean_doc) == 11 and clean_doc != "00000000000":
            cpf_cnpj = clean_doc
            tipo_pessoa = CadastroTipoPessoaEnum.fisica
        else:
            cpf_cnpj = "00000000000"
            tipo_pessoa = CadastroTipoPessoaEnum.fisica

        if parsed_address is None:
            parsed_address = self._parse_tiktok_address(address)

        cliente = find_cadastro_by_cpf_cnpj(self.db, self.id_empresa, cpf_cnpj)

        if not cliente and email:
            cliente = self.db.query(models.Cadastro).filter(
                models.Cadastro.email == email,
                models.Cadastro.id_empresa == self.id_empresa,
                models.Cadastro.tipo_cadastro == CadastroTipoCadastroEnum.cliente,
            ).first()

        if not cliente and nome_razao and nome_razao != "CLIENTE TIKTOK":
            cliente = self.db.query(models.Cadastro).filter(
                func.upper(models.Cadastro.nome_razao) == nome_razao,
                models.Cadastro.id_empresa == self.id_empresa,
                models.Cadastro.tipo_cadastro == CadastroTipoCadastroEnum.cliente,
            ).first()

        if cliente:
            changed = uppercase_cadastro_names(
                cliente,
                default_nome=nome_razao,
                backfill_fantasia=fantasia,
            )
            if ensure_cadastro_id_sequencial(self.db, cliente, self.id_empresa):
                changed = True
            existing_digits = "".join(filter(str.isdigit, str(getattr(cliente, "cpf_cnpj", None) or "")))
            if cpf_cnpj not in ("", "00000000000", "00000000000000") and existing_digits in ("", "00000000000", "00000000000000"):
                cliente.tipo_pessoa = tipo_pessoa
                cliente.cpf_cnpj = cpf_cnpj
                changed = True
            for addr_field in ("cep", "estado", "cidade", "bairro", "logradouro", "numero", "complemento"):
                new_val = parsed_address.get(addr_field)
                if not new_val:
                    continue
                cur_val = getattr(cliente, addr_field, None)
                is_empty_or_masked = self._is_masked_or_empty(cur_val)
                if addr_field == "numero" and not is_empty_or_masked:
                    if str(cur_val).strip().upper() == "S/N" and str(new_val).strip().upper() != "S/N":
                        is_empty_or_masked = True
                if is_empty_or_masked:
                    setattr(cliente, addr_field, new_val)
                    changed = True
            if changed:
                self.db.commit()
            return cliente

        novo_cliente = models.Cadastro(
            id_empresa=self.id_empresa,
            cpf_cnpj=cpf_cnpj,
            nome_razao=nome_razao,
            fantasia=fantasia,
            tipo_cadastro=CadastroTipoCadastroEnum.cliente,
            tipo_pessoa=tipo_pessoa,
            indicador_ie=CadastroIndicadorIEEnum.nao_contribuinte,
            email=email,
            telefone="".join(filter(str.isdigit, str(phone or "")))[:20],
            cep=parsed_address["cep"],
            estado=parsed_address["estado"],
            cidade=parsed_address["cidade"],
            bairro=parsed_address["bairro"],
            logradouro=parsed_address["logradouro"],
            numero=parsed_address["numero"],
            complemento=parsed_address["complemento"],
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
        if not isinstance(data, dict):
            data = {}

        order_ids: list[str] = []
        if data.get("order_id"):
            order_ids.append(str(data["order_id"]))
        raw_order_ids = data.get("order_ids")
        if isinstance(raw_order_ids, list):
            for oid in raw_order_ids:
                if oid is not None and str(oid).strip() and str(oid) not in order_ids:
                    order_ids.append(str(oid))

        invoice_status_raw = data.get("invoice_status")
        invoice_status = str(invoice_status_raw).strip().upper() if invoice_status_raw else None
        invalid_reason = data.get("invalid_reason")
        package_id = data.get("package_id")
        is_invoice_event = event_type == 36 or str(event_type) == "36" or bool(invoice_status)

        if order_ids:
            if len(order_ids) == 1:
                pedido_match = db.query(models.Pedido).filter(
                    models.Pedido.tiktok_order_id == order_ids[0],
                    models.Pedido.id_empresa == config.id_empresa,
                ).first()
                pedidos = [pedido_match] if pedido_match is not None else []
            else:
                pedidos = list(
                    db.query(models.Pedido).filter(
                        models.Pedido.tiktok_order_id.in_(order_ids),
                        models.Pedido.id_empresa == config.id_empresa,
                    ).all()
                    or []
                )

            updated_any = False
            duplicate_count = 0
            for pedido in pedidos:
                historico = list(getattr(pedido, "tiktok_historico", None) or [])
                if notification_id is not None and any(
                    isinstance(h, dict) and h.get("tts_notification_id") == notification_id
                    for h in historico
                ):
                    duplicate_count += 1
                    continue

                if data.get("order_status"):
                    pedido.tiktok_order_status = data.get("order_status") or pedido.tiktok_order_status

                if is_invoice_event:
                    if invoice_status == "SUCCESS":
                        pedido.tiktok_xml_enviado = True
                    elif invoice_status in ("FAILED", "INVALID"):
                        pedido.tiktok_xml_enviado = False

                if package_id and not getattr(pedido, "tiktok_package_id", None):
                    pedido.tiktok_package_id = str(package_id)

                historico.append({
                    "tts_notification_id": notification_id,
                    "type": event_type,
                    "order_status": data.get("order_status"),
                    "invoice_status": invoice_status_raw,
                    "invalid_reason": invalid_reason,
                    "package_id": package_id,
                    "timestamp": payload.get("timestamp"),
                })
                pedido.tiktok_historico = historico
                updated_any = True

            if pedidos and duplicate_count == len(pedidos) and not updated_any:
                log_info(
                    "Integracoes",
                    "Tiktok",
                    "process_webhook",
                    LogStatus.IGNORED_DUPLICATE,
                    f"Webhook duplicado ignorado: {notification_id}",
                    context={
                        "shop_id": shop_id,
                        "order_id": ",".join(order_ids),
                        "tts_notification_id": notification_id,
                    },
                )
                return {"status": "duplicate", "tts_notification_id": notification_id}

            if updated_any:
                db.commit()

        log_info(
            "Integracoes",
            "Tiktok",
            "process_webhook",
            LogStatus.SUCCESS,
            "Webhook TikTok Shop processado com sucesso",
            context={
                "shop_id": shop_id,
                "order_id": ",".join(order_ids),
                "event_type": event_type,
                "tts_notification_id": notification_id,
            },
        )
        return {"status": "ok", "tts_notification_id": notification_id}
