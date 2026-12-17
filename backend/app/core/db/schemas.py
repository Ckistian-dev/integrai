from pydantic import BaseModel as PydanticBaseModel, EmailStr, Field, ValidationInfo, field_serializer, field_validator, model_validator, ConfigDict
from typing import Optional, List, Any, Dict, Type
import enum
import re
from app.utils.validators import validar_cpf, validar_cnpj
from app.fiscal.sanitizer import only_digits, sanitize_sefaz_text

_FISCAL_RAW_EXCLUDED_FIELDS = frozenset({
    "senha",
    "password",
    "certificado_senha",
    "url_logo",
    "url_imagem",
    "xml_autorizado",
    "xml_retorno",
    "xml_completo",
    "pdf_danfe",
    "pdf_cce",
    "cor_sidebar",
    "intelipost_tracking_url",
    "api_key",
    "partner_key",
    "client_secret",
    "consumer_secret",
    "app_secret",
    "access_token",
    "refresh_token",
    "token_secret",
    "webhook_token",
    "payload_origem",
    "xml_origem",
})
_FISCAL_MULTILINE_SEMI_FIELDS = frozenset({"observacoes_nf", "correcao"})
_FISCAL_PRESERVE_NEWLINE_FIELDS = frozenset({"observacao", "observacoes"})


def sanitize_fiscal_field_value(field_name: Optional[str], value: Any) -> Any:
    """Sanitize a string field value according to its fiscal schema field category."""
    if isinstance(value, enum.Enum) or not isinstance(value, str):
        return value
    if field_name in _FISCAL_RAW_EXCLUDED_FIELDS:
        return value
    if field_name in _FISCAL_MULTILINE_SEMI_FIELDS:
        return sanitize_sefaz_text(value, newline_sep="; ")
    if field_name in _FISCAL_PRESERVE_NEWLINE_FIELDS:
        lines = [sanitize_sefaz_text(line) for line in value.splitlines()]
        return "\n".join(line for line in lines if line).strip()
    return sanitize_sefaz_text(value)


class BaseModel(PydanticBaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, from_attributes=True)
    id_sequencial: Optional[int] = None


class FiscalBaseModel(BaseModel):
    """Base schema applying whitespace stripping and SEFAZ-safe text cleaning without truncating ERP fields."""

    model_config = ConfigDict(str_strip_whitespace=True, from_attributes=True)

    @field_validator("*", mode="before")
    @classmethod
    def sanitize_fiscal_strings(cls, value: Any, info: ValidationInfo) -> Any:
        return sanitize_fiscal_field_value(info.field_name, value)
from datetime import datetime, date
from decimal import Decimal

# Importar Enums do models.py para garantir consistência
# Assumindo que os Enums estão acessíveis (via .models ou definidos localmente)
from .models import (
    EmpresaCRTEnum, EmpresaAmbienteSefazEnum, UsuarioPerfilEnum, 
    CadastroTipoPessoaEnum, CadastroTipoCadastroEnum, ProdutoUnidadeEnum,
    ProdutoTipoEnum, ProdutoOrigemEnum, ContaTipoEnum, ContaSituacaoEnum,
    EstoqueSituacaoEnum, PedidoSituacaoEnum, PedidoIndicadorPresencaEnum,
    RegraRegimeEmitenteEnum, RegraTipoOperacaoEnum, RegraTipoClienteEnum,
    RegraLocalizacaoDestinoEnum, CadastroIndicadorIEEnum, PedidoModalidadeFreteEnum, EstadoEnum, 
    FiscalICMSCSTEnum, FiscalIPICSTEnum, FiscalPISCOFINSCSTEnum, FiscalOrigemEnum, FiscalPagamentoEnum,
    ModalidadeImportacaoEnum, StatusProcessoImportacaoEnum, CriterioRateioImportacaoEnum
)

# --- Schemas de Autenticação e Suporte ---
class Token(BaseModel):
    access_token: str
    token_type: str

class TokenData(BaseModel):
    """Schema do payload do JWT, atualizado para o modelo Usuario."""
    id_usuario: Optional[int] = None
    id_empresa: Optional[int] = None
    empresa_fantasia: Optional[str] = None
    perfil: Optional[str] = None
    email: Optional[str] = None
    permissoes: Optional[Dict[str, Any]] = None
    cor_sidebar: Optional[str] = None

class Page(BaseModel):
    """Schema genérico para paginação."""
    items: List[Any]
    total_count: int
    extra: Optional[Dict[str, Any]] = None

    class Config:
        from_attributes = True

# --- Schemas de Metadados ---
class FieldMetadata(BaseModel):
    name: str
    label: str
    placeholder: Optional[str] = None
    type: str
    required: bool
    options: Optional[List[Dict[str, Any]]] = None
    default_value: Optional[Any] = None
    format_mask: Optional[str] = None
    tab: Optional[str] = None
    sub_tab: Optional[str] = None
    foreign_key_model: Optional[str] = None # Modelo que a FK aponta (ex: "cadastros")
    foreign_key_label_field: Optional[str] = None # Campo de label (ex: "nome_razao")
    filename_field: Optional[str] = None
    col_span: Optional[int] = None
    read_only: bool = False
    visible: bool = True
    ui_type: Optional[str] = None
    max_length: Optional[int] = None
    xml_max_length: Optional[int] = None
    fiscal_sanitize: Optional[bool] = None

class ModelMetadata(BaseModel):
    model_name: str
    display_name: str
    display_name_singular: Optional[str] = None
    display_name_plural: Optional[str] = None
    display_field: Optional[str] = None # O campo principal de display do modelo (ex: "nome_razao")
    is_single_record: bool = False
    fields: List[FieldMetadata]


# --- 1. Schemas da Empresa ---

class EmpresaBase(FiscalBaseModel):
    cnpj: str = Field(..., max_length=18)
    razao: str
    fantasia: Optional[str] = None
    url_logo: Optional[str] = None
    inscricao_estadual: Optional[str] = None
    inscricao_municipal: Optional[str] = None
    telefone: Optional[str] = None
    cep: str = Field(..., max_length=9)
    estado: Optional[EstadoEnum] = None
    cidade: Optional[str] = None
    cidade_ibge: Optional[str] = Field(None, max_length=7)
    bairro: Optional[str] = None
    logradouro: Optional[str] = None
    numero: Optional[str] = None
    complemento: Optional[str] = None
    cnae: Optional[str] = None
    crt: EmpresaCRTEnum = EmpresaCRTEnum.simples_nacional
    situacao: bool = True
    cor_sidebar: Optional[str] = "#1f2937"
    # Campos Fiscais
    nfe_serie: Optional[int] = Field(1, ge=0, le=999)
    nfce_serie: Optional[int] = Field(1, ge=0, le=999)
    ambiente_sefaz: Optional[EmpresaAmbienteSefazEnum] = EmpresaAmbienteSefazEnum.homologacao
    certificado_senha: Optional[str] = None
    certificado_nome_arquivo: Optional[str] = None
    id_classificacao_contabil_padrao: Optional[int] = None
    id_classificacao_contabil_cancelamento: Optional[int] = None
    validade_orcamento: Optional[int] = 7

class EmpresaCreate(EmpresaBase):
    certificado_arquivo: Optional[bytes] = None

    @model_validator(mode='after')
    def validate_cnpj_and_cep(self):
        if not validar_cnpj(self.cnpj):
            raise ValueError("CNPJ informado é inválido.")
        if len(only_digits(self.cep)) != 8:
            raise ValueError("CEP deve conter exatamente 8 dígitos.")
        return self

    @field_serializer('crt')
    def serialize_crt(self, crt: EmpresaCRTEnum, _info):
        return crt.name

class EmpresaUpdate(FiscalBaseModel):
    cnpj: Optional[str] = Field(None, max_length=18)
    razao: Optional[str] = None
    fantasia: Optional[str] = None
    url_logo: Optional[str] = None
    inscricao_estadual: Optional[str] = None
    inscricao_municipal: Optional[str] = None
    telefone: Optional[str] = None
    cep: Optional[str] = Field(None, max_length=9)
    estado: Optional[EstadoEnum] = None
    cidade: Optional[str] = None
    cidade_ibge: Optional[str] = Field(None, max_length=7)
    bairro: Optional[str] = None
    logradouro: Optional[str] = None
    numero: Optional[str] = None
    complemento: Optional[str] = None
    cnae: Optional[str] = None
    crt: Optional[EmpresaCRTEnum] = None
    situacao: Optional[bool] = None
    cor_sidebar: Optional[str] = None
    certificado_arquivo: Optional[bytes] = None
    certificado_senha: Optional[str] = None
    certificado_nome_arquivo: Optional[str] = None
    ambiente_sefaz: Optional[EmpresaAmbienteSefazEnum] = None
    nfe_serie: Optional[int] = Field(None, ge=0, le=999)
    nfce_serie: Optional[int] = Field(None, ge=0, le=999)
    id_classificacao_contabil_padrao: Optional[int] = None
    id_classificacao_contabil_cancelamento: Optional[int] = None
    validade_orcamento: Optional[int] = None

    @model_validator(mode='after')
    def validate_cnpj_and_cep(self):
        if self.cnpj is not None and not validar_cnpj(self.cnpj):
            raise ValueError("CNPJ informado é inválido.")
        if self.cep is not None and len(only_digits(self.cep)) != 8:
            raise ValueError("CEP deve conter exatamente 8 dígitos.")
        return self

    @field_serializer('crt')
    def serialize_crt(self, crt: Optional[EmpresaCRTEnum], _info):
        return crt.name if crt else None

class Empresa(EmpresaBase):  # RENOMEADO de EmpresaRead para Empresa
    id: int
    cidade_ibge: Optional[str] = None
    criado_em: datetime
    atualizado_em: Optional[datetime] = None
    certificado_arquivo: Optional[bytes] = Field(default=None, exclude=True)
    certificado_senha: Optional[str] = Field(default=None, exclude=True)
    tem_certificado: Optional[bool] = False
    
    nfe_numero_sequencial: Optional[int] = None
    nfce_numero_sequencial: Optional[int] = None
    nfe_ultimo_nsu: Optional[str] = None

    class Config:
        from_attributes = True

# --- 1.1 Schemas de Perfil ---

class PerfilBase(BaseModel):
    nome: str
    descricao: Optional[str] = None
    permissoes: Optional[Dict[str, Any]] = {}
    situacao: bool = True

class PerfilCreate(PerfilBase):
    pass

class PerfilUpdate(BaseModel):
    nome: Optional[str] = None
    descricao: Optional[str] = None
    permissoes: Optional[Dict[str, Any]] = None
    situacao: Optional[bool] = None

class Perfil(PerfilBase):
    id: int
    id_sequencial: Optional[int] = None
    id_empresa: int
    criado_em: datetime
    atualizado_em: Optional[datetime] = None

    class Config:
        from_attributes = True

# --- 2. Schemas do Usuário ---

class UsuarioBase(BaseModel):
    nome: str
    email: str
    senha: Optional[str] = None
    situacao: bool = True
    id_perfil: Optional[int] = None


class UsuarioCreate(BaseModel):
    nome: str
    email: str
    senha: str = Field(..., min_length=8)
    situacao: bool = True
    id_perfil: Optional[int] = None

class UsuarioUpdate(BaseModel):
    nome: Optional[str] = None
    email: Optional[str] = None
    senha: Optional[str] = Field(None, min_length=8)
    situacao: Optional[bool] = None
    id_perfil: Optional[int] = None

class Usuario(UsuarioBase):  # RENOMEADO de UsuarioRead para Usuario
    id: int
    id_sequencial: Optional[int] = None
    id_empresa: int
    senha: Optional[str] = Field(default=None, exclude=True)
    situacao: Optional[bool] = None
    criado_em: datetime
    atualizado_em: Optional[datetime] = None
    empresa: "Empresa" # Atualizada a referência aninhada
    perfil_rel: Optional["Perfil"] = Field(None, serialization_alias="perfil")

    class Config:
        from_attributes = True

# --- 3. Schemas de Cadastro (Cliente, Fornecedor, etc.) ---

def _validate_cpf_cnpj_value(v: str, tipo: Any) -> None:
    clean = re.sub(r'[^a-zA-Z0-9]', '', str(v))
    if clean in ("00000000000", "00000000000000"):
        return
    tipo_str = (tipo.value if hasattr(tipo, "value") else str(tipo or "").lower()) if tipo is not None else None
    if tipo_str == "fisica":
        if len(clean) != 11 or not clean.isdigit() or not validar_cpf(clean):
            raise ValueError("CPF informado é inválido.")
    elif tipo_str == "juridica":
        if len(clean) != 14 or not validar_cnpj(clean):
            raise ValueError("CNPJ informado é inválido.")
    else:
        if len(clean) == 11 and clean.isdigit():
            if not validar_cpf(clean):
                raise ValueError("CPF informado é inválido.")
        elif len(clean) == 14:
            if not validar_cnpj(clean):
                raise ValueError("CNPJ informado é inválido.")
        else:
            raise ValueError("Documento CPF/CNPJ inválido (deve conter 11 dígitos para CPF ou 14 dígitos/caracteres para CNPJ).")


class CadastroBase(FiscalBaseModel):
    tipo_pessoa: CadastroTipoPessoaEnum = CadastroTipoPessoaEnum.fisica
    cpf_cnpj: Optional[str] = Field(None, max_length=18)
    id_estrangeiro: Optional[str] = Field(None, max_length=20)
    nome_razao: str
    fantasia: Optional[str] = None
    tipo_cadastro: CadastroTipoCadastroEnum = CadastroTipoCadastroEnum.cliente
    email: Optional[str] = Field(None, max_length=60)
    telefone: Optional[str] = None
    celular: Optional[str] = None
    indicador_ie: Optional[CadastroIndicadorIEEnum] = CadastroIndicadorIEEnum.nao_contribuinte
    inscricao_estadual: Optional[str] = None
    cep: Optional[str] = Field(None, max_length=9)
    estado: Optional[EstadoEnum] = None
    cidade: Optional[str] = None
    cidade_ibge: Optional[str] = Field(None, max_length=7)
    codigo_pais: Optional[str] = Field(None, max_length=4)
    nome_pais: Optional[str] = None
    bairro: Optional[str] = None
    logradouro: Optional[str] = None
    numero: Optional[str] = None
    complemento: Optional[str] = None
    situacao: bool = True
    criar_pedido_intelipost: Optional[bool] = True
    delivery_method_id_intelipost: Optional[str] = None

class CadastroCreate(CadastroBase):
    @model_validator(mode='after')
    def validate_cpf_cnpj(self):
        is_ex = self.estado == EstadoEnum.EX
        if is_ex:
            pais = (self.codigo_pais or "").strip()
            if not pais or pais == "1058":
                raise ValueError("Para cadastro no exterior (EX), informe um código de país válido diferente de 1058 (Brasil).")
            if self.cpf_cnpj:
                _validate_cpf_cnpj_value(self.cpf_cnpj, self.tipo_pessoa)
            return self

        if not self.cpf_cnpj or not str(self.cpf_cnpj).strip():
            raise ValueError("CPF/CNPJ é obrigatório para cadastros nacionais.")
        _validate_cpf_cnpj_value(self.cpf_cnpj, self.tipo_pessoa)

        cep_digits = re.sub(r'\D', '', str(self.cep or ""))
        if len(cep_digits) != 8:
            raise ValueError("CEP deve conter exatamente 8 dígitos para cadastros nacionais.")
        return self

class CadastroUpdate(FiscalBaseModel):
    tipo_pessoa: Optional[CadastroTipoPessoaEnum] = None
    cpf_cnpj: Optional[str] = Field(None, max_length=18)
    id_estrangeiro: Optional[str] = Field(None, max_length=20)
    nome_razao: Optional[str] = None
    fantasia: Optional[str] = None
    tipo_cadastro: Optional[CadastroTipoCadastroEnum] = None
    email: Optional[str] = Field(None, max_length=60)
    telefone: Optional[str] = None
    celular: Optional[str] = None
    indicador_ie: Optional[CadastroIndicadorIEEnum] = None
    inscricao_estadual: Optional[str] = None
    cep: Optional[str] = Field(None, max_length=9)
    estado: Optional[EstadoEnum] = None
    cidade: Optional[str] = None
    cidade_ibge: Optional[str] = Field(None, max_length=7)
    codigo_pais: Optional[str] = Field(None, max_length=4)
    nome_pais: Optional[str] = None
    bairro: Optional[str] = None
    logradouro: Optional[str] = None
    numero: Optional[str] = None
    complemento: Optional[str] = None
    situacao: Optional[bool] = None
    criar_pedido_intelipost: Optional[bool] = None
    delivery_method_id_intelipost: Optional[str] = None

    @model_validator(mode='after')
    def validate_cpf_cnpj(self):
        if self.estado == EstadoEnum.EX and self.codigo_pais is not None:
            pais = self.codigo_pais.strip()
            if not pais or pais == "1058":
                raise ValueError("Para cadastro no exterior (EX), informe um código de país válido diferente de 1058 (Brasil).")
        if self.estado is not None and self.estado != EstadoEnum.EX and self.cep is not None:
            cep_digits = re.sub(r'\D', '', str(self.cep))
            if len(cep_digits) != 8:
                raise ValueError("CEP deve conter exatamente 8 dígitos para cadastros nacionais.")
        if self.cpf_cnpj:
            _validate_cpf_cnpj_value(self.cpf_cnpj, getattr(self, "tipo_pessoa", None))
        return self

class Cadastro(CadastroBase):  # RENOMEADO de CadastroRead para Cadastro
    id: int
    id_empresa: int
    cpf_cnpj: Optional[str] = None
    email: Optional[str] = None
    cidade_ibge: Optional[str] = None
    criado_em: datetime
    atualizado_em: Optional[datetime] = None

    class Config:
        from_attributes = True

# --- 4. Schemas de Embalagem ---

class EmbalagemBase(FiscalBaseModel):
    descricao: str
    regras: Optional[Dict[str, Any]] = None
    simulacao_exemplo: Optional[Dict[str, Any]] = None
    situacao: bool = True

class EmbalagemCreate(EmbalagemBase):
    pass

class EmbalagemUpdate(FiscalBaseModel):
    descricao: Optional[str] = None
    regras: Optional[Dict[str, Any]] = None
    simulacao_exemplo: Optional[Dict[str, Any]] = None
    situacao: Optional[bool] = None

class Embalagem(EmbalagemBase):  # RENOMEADO de EmbalagemRead para Embalagem
    id: int
    id_sequencial: Optional[int] = None
    id_empresa: int

    class Config:
        from_attributes = True

# --- 5. Schemas de Produto ---

class ProdutoBase(FiscalBaseModel):
    sku: str
    gtin: Optional[str] = None
    variacoes: Optional[List[str]] = []
    descricao: str
    unidade: ProdutoUnidadeEnum = ProdutoUnidadeEnum.un
    tipo_produto: ProdutoTipoEnum = ProdutoTipoEnum.mercadoria_revenda
    grupo: Optional[str] = None
    subgrupo1: Optional[str] = None
    subgrupo2: Optional[str] = None
    subgrupo3: Optional[str] = None
    subgrupo4: Optional[str] = None
    subgrupo5: Optional[str] = None
    url_imagem: Optional[str] = None
    classificacao_fiscal: Optional[str] = None
    origem: ProdutoOrigemEnum = ProdutoOrigemEnum.nacional
    ncm: Optional[str] = Field(None, max_length=10)
    cest: Optional[str] = Field(None, max_length=9)
    anp: Optional[str] = None
    escala_relevante: bool = True
    cnpj_fabricante: Optional[str] = Field(None, max_length=18)
    ipi_aliquota: Decimal = Field(0)
    preco: Optional[Decimal] = Field(None)
    custo: Optional[Decimal] = Field(None)
    estoque_negativo: bool = False
    peso: Optional[Decimal] = Field(None)
    altura: Optional[Decimal] = Field(None)
    largura: Optional[Decimal] = Field(None)
    comprimento: Optional[Decimal] = Field(None)
    situacao: bool = True
    
    id_embalagem: Optional[int] = None
    id_fornecedor: Optional[int] = None

class ProdutoCreate(ProdutoBase):
    pass

class ProdutoUpdate(FiscalBaseModel):
    sku: Optional[str] = None
    gtin: Optional[str] = None
    descricao: Optional[str] = None
    unidade: Optional[ProdutoUnidadeEnum] = None
    tipo_produto: Optional[ProdutoTipoEnum] = None
    grupo: Optional[str] = None
    subgrupo1: Optional[str] = None
    subgrupo2: Optional[str] = None
    subgrupo3: Optional[str] = None
    subgrupo4: Optional[str] = None
    subgrupo5: Optional[str] = None
    url_imagem: Optional[str] = None
    classificacao_fiscal: Optional[str] = None
    origem: Optional[ProdutoOrigemEnum] = None
    ncm: Optional[str] = Field(None, max_length=10)
    cest: Optional[str] = Field(None, max_length=9)
    anp: Optional[str] = None
    escala_relevante: Optional[bool] = None
    cnpj_fabricante: Optional[str] = Field(None, max_length=18)
    ipi_aliquota: Optional[Decimal] = Field(None)
    preco: Optional[Decimal] = Field(None)
    custo: Optional[Decimal] = Field(None)
    estoque_negativo: Optional[bool] = None
    peso: Optional[Decimal] = Field(None)
    altura: Optional[Decimal] = Field(None)
    largura: Optional[Decimal] = Field(None)
    comprimento: Optional[Decimal] = Field(None)
    situacao: Optional[bool] = None
    id_embalagem: Optional[int] = None
    id_fornecedor: Optional[int] = None

class Produto(ProdutoBase):  # RENOMEADO de ProdutoRead para Produto
    id: int
    id_sequencial: Optional[int] = None
    id_empresa: int
    ncm: Optional[str] = None
    cest: Optional[str] = None
    cnpj_fabricante: Optional[str] = None
    
    embalagem: Optional["Embalagem"] = None # Atualizada a referência
    fornecedor: Optional["Cadastro"] = None # Atualizada a referência
    
    criado_em: datetime
    atualizado_em: Optional[datetime] = None

    class Config:
        from_attributes = True

class NotaFiscalRecebida(FiscalBaseModel):
    id: int
    chave_acesso: Optional[str] = None
    nsu: Optional[str] = None
    tipo_documento: Optional[str] = None
    cnpj_emitente: Optional[str] = None
    nome_emitente: Optional[str] = None
    valor_total: Optional[Decimal] = None
    data_emissao: Optional[datetime] = None
    situacao_manifestacao: Optional[str] = "Pendente"
    ja_importado: bool = False

    class Config:
        from_attributes = True

class NotaFiscalRecebidaCreate(FiscalBaseModel):
    pass

class NotaFiscalRecebidaUpdate(FiscalBaseModel):
    ja_importado: Optional[bool] = None
    situacao_manifestacao: Optional[str] = None

Nfe_recebida = NotaFiscalRecebida
Nfe_recebidaCreate = NotaFiscalRecebidaCreate
Nfe_recebidaUpdate = NotaFiscalRecebidaUpdate

# --- Schemas de Inutilização de NF-e ---
class NfeInutilizacao(FiscalBaseModel):
    id: int
    modelo: str = "55"
    serie: int = 1
    numero_inicial: int
    numero_final: int
    ano: int
    justificativa: str
    cstat: Optional[str] = None
    xmotivo: Optional[str] = None
    protocolo: Optional[str] = None
    data_recebimento: Optional[datetime] = None
    sucesso: bool = False
    created_at: Optional[datetime] = None
    id_usuario: Optional[int] = None
    id_empresa: int

    class Config:
        from_attributes = True

class NfeInutilizacaoCreate(FiscalBaseModel):
    modelo: Optional[str] = "55"
    serie: int = 1
    numero_inicial: int
    numero_final: int
    ano: Optional[int] = None
    justificativa: str

class NfeInutilizacaoUpdate(FiscalBaseModel):
    justificativa: Optional[str] = None

Nfe_inutilizacao = NfeInutilizacao
Nfe_inutilizacaoCreate = NfeInutilizacaoCreate
Nfe_inutilizacaoUpdate = NfeInutilizacaoUpdate
Nfe_inutilizacoes = NfeInutilizacao
Nfe_inutilizacoesCreate = NfeInutilizacaoCreate
Nfe_inutilizacoesUpdate = NfeInutilizacaoUpdate

# --- 6. Schemas de Conta (Pagar/Receber) ---

class ContaBase(FiscalBaseModel):
    tipo_conta: ContaTipoEnum = ContaTipoEnum.a_receber
    situacao: ContaSituacaoEnum = ContaSituacaoEnum.em_aberto
    descricao: Optional[str] = None
    numero_conta: Optional[str] = None
    data_emissao: Optional[date] = None
    data_vencimento: Optional[date] = None # Corrigido de data_vendimento no models para data_vencimento
    data_baixa: Optional[date] = None
    id_classificacao_contabil: int
    caixa_destino_origem: Optional[str] = None
    observacoes: Optional[str] = None
    pagamento: Optional[FiscalPagamentoEnum] = None
    valor: Decimal = Field(...)
    
    id_fornecedor: int

class ContaCreate(ContaBase):
    pass

class ContaUpdate(FiscalBaseModel):
    tipo_conta: Optional[ContaTipoEnum] = None
    situacao: Optional[ContaSituacaoEnum] = None
    descricao: Optional[str] = None
    numero_conta: Optional[str] = None
    data_emissao: Optional[date] = None
    data_vencimento: Optional[date] = None
    data_baixa: Optional[date] = None
    id_classificacao_contabil: Optional[int] = None
    caixa_destino_origem: Optional[str] = None
    observacoes: Optional[str] = None
    pagamento: Optional[FiscalPagamentoEnum] = None
    valor: Optional[Decimal] = Field(None)
    id_fornecedor: Optional[int] = None

class Conta(ContaBase):  # RENOMEADO de ContaRead para Conta
    id: int
    id_empresa: int
    id_classificacao_contabil: Optional[int] = None
    
    fornecedor: Optional["Cadastro"] = None # Atualizada a referência
    classificacao_contabil: Optional["ClassificacaoContabil"] = None
    
    criado_em: datetime
    atualizado_em: Optional[datetime] = None

    class Config:
        from_attributes = True

# --- 7. Schemas de Estoque ---

class EstoqueBase(FiscalBaseModel):
    id_produto: int
    lote: Optional[str] = None
    deposito: Optional[str] = None
    rua: Optional[str] = None
    nivel: Optional[str] = None
    cor: Optional[str] = None
    quantidade: Decimal
    situacao: EstoqueSituacaoEnum = EstoqueSituacaoEnum.entrada
    observacoes: Optional[str] = None

class EstoqueCreate(EstoqueBase):
    pass

class EstoqueUpdate(FiscalBaseModel):
    id_produto: Optional[int] = None
    lote: Optional[str] = None
    deposito: Optional[str] = None
    rua: Optional[str] = None
    nivel: Optional[str] = None
    cor: Optional[str] = None
    quantidade: Optional[Decimal] = None
    situacao: Optional[EstoqueSituacaoEnum] = None
    observacoes: Optional[str] = None

class Estoque(EstoqueBase):  # RENOMEADO de EstoqueRead para Estoque
    id: int
    id_empresa: int
    
    produto: "Produto" # Atualizada a referência
    
    criado_em: datetime
    atualizado_em: Optional[datetime] = None

    class Config:
        from_attributes = True

# --- 8. Schemas de Pedido ---

class PedidoBase(FiscalBaseModel):
    data_orcamento: Optional[date] = None
    data_validade: Optional[date] = None
    data_pedido: Optional[date] = None
    data_despacho: Optional[date] = None
    data_entrega: Optional[date] = None
    data_finalizacao: Optional[date] = None
    origem_venda: Optional[str] = None
    indicador_presenca: Optional[PedidoIndicadorPresencaEnum] = PedidoIndicadorPresencaEnum.presencial
    modalidade_frete: Optional[PedidoModalidadeFreteEnum] = None
    valor_frete: Optional[Decimal] = Field(None)
    ipi_frete: Optional[Decimal] = Field(None)
    total_frete: Optional[Decimal] = Field(None)
    
    delivery_method_id_intelipost: Optional[str] = None
    quote_id: Optional[str] = None
    intelipost_id: Optional[str] = None
    id_pedido_intelipost: Optional[str] = None
    status_intelipost: Optional[str] = None
    intelipost_tracking_code: Optional[str] = None
    intelipost_tracking_url: Optional[str] = None
    intelipost_mensagem: Optional[str] = None
    intelipost_data_ocorrencia: Optional[datetime] = None
    intelipost_data_entrega_estimada: Optional[date] = None
    intelipost_historico: Optional[List[Dict[str, Any]]] = None

    meli_order_id: Optional[str] = None
    meli_pack_id: Optional[str] = None
    meli_shipment_id: Optional[str] = None
    meli_buyer_nickname: Optional[str] = None
    meli_tracking_number: Optional[str] = None
    meli_logistic_type: Optional[str] = None
    meli_shipping_service: Optional[str] = None
    meli_status_envio: Optional[str] = None
    meli_xml_enviado: Optional[bool] = False
    meli_historico: Optional[List[Dict[str, Any]]] = None

    shopee_order_sn: Optional[str] = None
    shopee_order_status: Optional[str] = None
    shopee_buyer_username: Optional[str] = None
    shopee_tracking_number: Optional[str] = None
    shopee_shipping_carrier: Optional[str] = None
    shopee_xml_enviado: Optional[bool] = False
    shopee_historico: Optional[List[Dict[str, Any]]] = None

    tiktok_order_id: Optional[str] = None
    tiktok_package_id: Optional[str] = None
    tiktok_order_status: Optional[str] = None
    tiktok_xml_enviado: Optional[bool] = False
    tiktok_historico: Optional[Any] = []

    veiculo_placa: Optional[str] = Field(None, max_length=8)
    veiculo_uf: Optional[EstadoEnum] = None
    veiculo_antt: Optional[str] = Field(None, max_length=20)
    
    volumes_quantidade: Optional[int] = None
    volumes_especie: Optional[str] = None
    volumes_marca: Optional[str] = None
    volumes_numeracao: Optional[str] = None
    volumes_peso_bruto: Optional[Decimal] = Field(None)
    volumes_peso_liquido: Optional[Decimal] = Field(None)
    embalador: Optional[str] = None
    
    # Campos de Endereço de Entrega
    endereco_cep: Optional[str] = Field(None, max_length=9)
    endereco_estado: Optional[EstadoEnum] = None
    endereco_cidade: Optional[str] = None
    endereco_bairro: Optional[str] = None
    endereco_logradouro: Optional[str] = None
    endereco_numero: Optional[str] = None
    endereco_complemento: Optional[str] = None
    
    total: Optional[Decimal] = Field(None)
    desconto: Optional[Decimal] = Field(None)
    total_desconto: Optional[Decimal] = Field(None)
    itens: Optional[List[Dict[str, Any]]] = None
    pagamento: Optional[FiscalPagamentoEnum] = None
    pagamento_descricao: Optional[str] = None
    caixa_destino_origem: Optional[str] = None
    pagamentos: Optional[List[Dict[str, Any]]] = None
    observacao: Optional[str] = None
    observacoes_nf: Optional[str] = None
    ordem_finalizacao: Optional[Decimal] = Field(None)
    tipo_operacao: Optional[RegraTipoOperacaoEnum] = RegraTipoOperacaoEnum.venda_mercadoria
    natureza_operacao: Optional[int] = None
    retiradas_detalhadas: Optional[List[Dict[str, Any]]] = None
    
    numero_nf: Optional[str] = None
    data_nf: Optional[date] = None
    chave_acesso: Optional[str] = None
    chave_nfe_referencia: Optional[str] = None
    protocolo_autorizacao: Optional[str] = None
    status_sefaz: Optional[str] = None
    xml_autorizado: Optional[str] = None
    pdf_danfe: Optional[str] = None
    pdf_cce: Optional[str] = None
    modelo_fiscal: Optional[int] = 55
    
    situacao: PedidoSituacaoEnum = PedidoSituacaoEnum.orcamento
    
    id_cliente: Optional[int] = None
    id_vendedor: Optional[int] = None
    id_transportadora: Optional[int] = None
    
    meli_xml_enviado: Optional[bool] = False
    intelipost_criado: Optional[bool] = False
    email_enviado: Optional[bool] = False
    rastreio_enviado: Optional[bool] = False

class PedidoCreate(PedidoBase):
    pass

class PedidoUpdate(FiscalBaseModel):
    data_orcamento: Optional[date] = None
    data_validade: Optional[date] = None
    data_pedido: Optional[date] = None
    data_despacho: Optional[date] = None
    data_entrega: Optional[date] = None
    data_finalizacao: Optional[date] = None
    origem_venda: Optional[str] = None
    indicador_presenca: Optional[PedidoIndicadorPresencaEnum] = None
    modalidade_frete: Optional[PedidoModalidadeFreteEnum] = None
    valor_frete: Optional[Decimal] = Field(None)
    ipi_frete: Optional[Decimal] = Field(None)
    total_frete: Optional[Decimal] = Field(None)
    
    delivery_method_id_intelipost: Optional[str] = None
    quote_id: Optional[str] = None
    intelipost_id: Optional[str] = None
    id_pedido_intelipost: Optional[str] = None
    status_intelipost: Optional[str] = None
    intelipost_tracking_code: Optional[str] = None
    intelipost_tracking_url: Optional[str] = None
    intelipost_mensagem: Optional[str] = None
    intelipost_data_ocorrencia: Optional[datetime] = None
    intelipost_data_entrega_estimada: Optional[date] = None
    intelipost_historico: Optional[List[Dict[str, Any]]] = None

    meli_order_id: Optional[str] = None
    meli_pack_id: Optional[str] = None
    meli_shipment_id: Optional[str] = None
    meli_buyer_nickname: Optional[str] = None
    meli_tracking_number: Optional[str] = None
    meli_logistic_type: Optional[str] = None
    meli_shipping_service: Optional[str] = None
    meli_status_envio: Optional[str] = None
    meli_xml_enviado: Optional[bool] = None
    meli_historico: Optional[List[Dict[str, Any]]] = None

    veiculo_placa: Optional[str] = Field(None, max_length=8)
    veiculo_uf: Optional[EstadoEnum] = None
    veiculo_antt: Optional[str] = Field(None, max_length=20)
    
    volumes_quantidade: Optional[int] = None
    volumes_especie: Optional[str] = None
    volumes_marca: Optional[str] = None
    volumes_numeracao: Optional[str] = None
    volumes_peso_bruto: Optional[Decimal] = Field(None)
    volumes_peso_liquido: Optional[Decimal] = Field(None)
    embalador: Optional[str] = None
    validar_situacao_embalagem: Optional[bool] = None
    
    total: Optional[Decimal] = Field(None)
    desconto: Optional[Decimal] = Field(None)
    total_desconto: Optional[Decimal] = Field(None)
    itens: Optional[List[Dict[str, Any]]] = None
    pagamento: Optional[FiscalPagamentoEnum] = None
    pagamento_descricao: Optional[str] = None
    caixa_destino_origem: Optional[str] = None
    pagamentos: Optional[List[Dict[str, Any]]] = None
    observacao: Optional[str] = None
    observacoes_nf: Optional[str] = None
    ordem_finalizacao: Optional[Decimal] = Field(None)
    tipo_operacao: Optional[RegraTipoOperacaoEnum] = None
    natureza_operacao: Optional[int] = None
    retiradas_detalhadas: Optional[List[Dict[str, Any]]] = None
    
    numero_nf: Optional[str] = None
    data_nf: Optional[date] = None
    chave_acesso: Optional[str] = None
    chave_nfe_referencia: Optional[str] = None
    protocolo_autorizacao: Optional[str] = None
    status_sefaz: Optional[str] = None
    xml_autorizado: Optional[str] = None
    pdf_danfe: Optional[str] = None
    pdf_cce: Optional[str] = None
    modelo_fiscal: Optional[int] = None
    
    situacao: Optional[PedidoSituacaoEnum] = None
    id_cliente: Optional[int] = None
    id_vendedor: Optional[int] = None
    id_transportadora: Optional[int] = None

    # Campos de Endereço de Entrega
    endereco_cep: Optional[str] = Field(None, max_length=9)
    endereco_estado: Optional[EstadoEnum] = None
    endereco_cidade: Optional[str] = None
    endereco_bairro: Optional[str] = None
    endereco_logradouro: Optional[str] = None
    endereco_numero: Optional[str] = None
    endereco_complemento: Optional[str] = None
    
    meli_xml_enviado: Optional[bool] = None
    shopee_order_sn: Optional[str] = None
    shopee_order_status: Optional[str] = None
    shopee_buyer_username: Optional[str] = None
    shopee_tracking_number: Optional[str] = None
    shopee_shipping_carrier: Optional[str] = None
    shopee_xml_enviado: Optional[bool] = None
    shopee_historico: Optional[List[Dict[str, Any]]] = None
    tiktok_order_id: Optional[str] = None
    tiktok_package_id: Optional[str] = None
    tiktok_order_status: Optional[str] = None
    tiktok_xml_enviado: Optional[bool] = None
    tiktok_historico: Optional[Any] = None
    intelipost_criado: Optional[bool] = None
    email_enviado: Optional[bool] = None
    rastreio_enviado: Optional[bool] = None

class Pedido(PedidoBase):  # RENOMEADO de PedidoRead para Pedido
    id: int
    id_sequencial: Optional[int] = None
    id_empresa: int
    veiculo_placa: Optional[str] = None
    veiculo_antt: Optional[str] = None
    endereco_cep: Optional[str] = None
    
    cliente: Optional["Cadastro"] = None # Atualizada a referência
    vendedor: Optional["Cadastro"] = None # Atualizada a referência
    transportadora: Optional["Cadastro"] = None # Atualizada a referência
    
    criado_em: datetime
    atualizado_em: Optional[datetime] = None

    class Config:
        from_attributes = True

# --- 9. Schemas de Regra Tributária ---

class TributacaoBase(FiscalBaseModel):
    descricao: Optional[str] = None
    regime_emitente: Optional[RegraRegimeEmitenteEnum] = None
    tipo_operacao: Optional[RegraTipoOperacaoEnum] = None
    tipo_cliente: Optional[RegraTipoClienteEnum] = None
    localizacao_destino: Optional[RegraLocalizacaoDestinoEnum] = None
    origem_produto: Optional[FiscalOrigemEnum] = None
    ncm_chave: Optional[str] = None
    prioridade: int = 10
    
    cfop: Optional[str] = None
    icms_cst: Optional[FiscalICMSCSTEnum] = None
    icms_reducao_bc_perc: Decimal = Field(0)
    icms_p_dif: Decimal = Field(0)
    icms_st_cst: Optional[FiscalICMSCSTEnum] = None
    icms_st_mva_perc: Decimal = Field(0)
    icms_st_aliquota: Decimal = Field(0)
    fcp_aliquota: Decimal = Field(0)
    ipi_cst: Optional[FiscalIPICSTEnum] = None
    ipi_codigo_enquadramento: Optional[str] = None
    incluir_ipi_base_icms: bool = Field(default=True, description="Indica se o valor do IPI compõe a base de cálculo do ICMS")
    pis_cst: Optional[FiscalPISCOFINSCSTEnum] = None
    pis_aliquota: Decimal = Field(0)
    cofins_cst: Optional[FiscalPISCOFINSCSTEnum] = None
    cofins_aliquota: Decimal = Field(0)
    cbenef: Optional[str] = None
    ibs_aliquota: Decimal = Field(0)
    cbs_aliquota: Decimal = Field(0)
    is_aliquota: Decimal = Field(0)
    reforma_cst: Optional[str] = '000'
    reforma_c_class_trib: Optional[str] = '000001'
    
    fcp_aliquota_destino: Decimal = Field(0)
    
    regras_uf: Optional[Dict[str, Any]] = Field(default_factory=dict)
    
    situacao: bool = True

class TributacaoCreate(TributacaoBase):
    pass

class TributacaoUpdate(FiscalBaseModel):
    descricao: Optional[str] = None
    regime_emitente: Optional[RegraRegimeEmitenteEnum] = None
    tipo_operacao: Optional[RegraTipoOperacaoEnum] = None
    tipo_cliente: Optional[RegraTipoClienteEnum] = None
    localizacao_destino: Optional[RegraLocalizacaoDestinoEnum] = None
    origem_produto: Optional[FiscalOrigemEnum] = None
    ncm_chave: Optional[str] = None
    prioridade: Optional[int] = None
    
    cfop: Optional[str] = None
    icms_cst: Optional[FiscalICMSCSTEnum] = None
    icms_reducao_bc_perc: Optional[Decimal] = Field(None)
    icms_p_dif: Optional[Decimal] = Field(None)
    icms_st_cst: Optional[FiscalICMSCSTEnum] = None
    icms_st_mva_perc: Optional[Decimal] = Field(None)
    icms_st_aliquota: Optional[Decimal] = Field(None)
    fcp_aliquota: Optional[Decimal] = Field(None)
    ipi_cst: Optional[FiscalIPICSTEnum] = None
    ipi_codigo_enquadramento: Optional[str] = None
    incluir_ipi_base_icms: Optional[bool] = Field(None, description="Indica se o valor do IPI compõe a base de cálculo do ICMS")
    pis_cst: Optional[FiscalPISCOFINSCSTEnum] = None
    pis_aliquota: Optional[Decimal] = Field(None)
    cofins_cst: Optional[FiscalPISCOFINSCSTEnum] = None
    cofins_aliquota: Optional[Decimal] = Field(None)
    cbenef: Optional[str] = None
    ibs_aliquota: Optional[Decimal] = Field(None)
    cbs_aliquota: Optional[Decimal] = Field(None)
    is_aliquota: Optional[Decimal] = Field(None)
    reforma_cst: Optional[str] = None
    reforma_c_class_trib: Optional[str] = None
    
    fcp_aliquota_destino: Optional[Decimal] = Field(None)
    
    regras_uf: Optional[Dict[str, Any]] = {}
    
    situacao: Optional[bool] = None

class Tributacao(TributacaoBase):  # RENOMEADO de TributacaoRead para Tributacao
    id: int
    id_empresa: int
    criado_em: datetime
    atualizado_em: Optional[datetime] = None

    class Config:
        from_attributes = True

# --- 13. Schemas de Classificação Contábil ---

class ClassificacaoContabilBase(FiscalBaseModel):
    grupo: str
    descricao: str
    tipo: str
    tipo_movimentacao: str = "Saída"
    considerar: bool = True

class ClassificacaoContabilCreate(ClassificacaoContabilBase):
    pass

class ClassificacaoContabilUpdate(FiscalBaseModel):
    grupo: Optional[str] = None
    descricao: Optional[str] = None
    tipo: Optional[str] = None
    tipo_movimentacao: Optional[str] = None
    considerar: Optional[bool] = None

class ClassificacaoContabil(ClassificacaoContabilBase):
    id: int
    id_empresa: int
    criado_em: datetime
    atualizado_em: Optional[datetime] = None

    class Config:
        from_attributes = True

# --- 10. Schemas de IntelipostConfiguracao ---

class IntelipostConfiguracaoBase(BaseModel):
    api_key: str
    origin_zip_code: str = Field(..., max_length=9)
    origin_warehouse_code: Optional[str] = None

class IntelipostConfiguracaoCreate(IntelipostConfiguracaoBase):
    pass

class IntelipostConfiguracaoUpdate(BaseModel):
    api_key: Optional[str] = None
    origin_zip_code: Optional[str] = Field(None, max_length=9)
    origin_warehouse_code: Optional[str] = None

class IntelipostConfiguracao(IntelipostConfiguracaoBase):
    id: int
    id_empresa: int
    criado_em: datetime
    atualizado_em: Optional[datetime] = None

    @field_serializer('api_key', check_fields=False)
    def mask_api_key(self, v: Optional[str], _info):
        return "********" if v else None

    class Config:
        from_attributes = True

# Aliases para compatibilidade com o dispatcher
Intelipost_configuracao = IntelipostConfiguracao
Intelipost_configuracaoCreate = IntelipostConfiguracaoCreate
Intelipost_configuracaoUpdate = IntelipostConfiguracaoUpdate

# --- Schemas de Outras Empresas ---

class OutrasEmpresasConfiguracaoBase(BaseModel):
    nome: str
    email: str
    senha: str
    ativo: bool = True
    token: Optional[str] = None
    token_expiracao: Optional[datetime] = None

class OutrasEmpresasConfiguracaoCreate(OutrasEmpresasConfiguracaoBase):
    pass

class OutrasEmpresasConfiguracaoUpdate(BaseModel):
    nome: Optional[str] = None
    email: Optional[str] = None
    senha: Optional[str] = None
    ativo: Optional[bool] = None
    token: Optional[str] = None
    token_expiracao: Optional[datetime] = None

class OutrasEmpresasConfiguracao(OutrasEmpresasConfiguracaoBase):
    id: int
    id_empresa: int
    criado_em: datetime
    atualizado_em: Optional[datetime] = None

    class Config:
        from_attributes = True

Outra_empresa_configuracao = OutrasEmpresasConfiguracao
Outra_empresa_configuracaoCreate = OutrasEmpresasConfiguracaoCreate
Outra_empresa_configuracaoUpdate = OutrasEmpresasConfiguracaoUpdate
Outras_empresas_configuracao = OutrasEmpresasConfiguracao
Outras_empresas_configuracaoCreate = OutrasEmpresasConfiguracaoCreate
Outras_empresas_configuracaoUpdate = OutrasEmpresasConfiguracaoUpdate


class MeliConfiguracaoBase(BaseModel):
    app_id: Optional[str] = None
    client_secret: Optional[str] = None
    redirect_uri: Optional[str] = None
    cliente_padrao_id: Optional[int] = None
    vendedor_padrao_id: Optional[int] = None
    situacao_pedido_inicial: Optional[str] = "Orçamento"
    caixa_padrao: Optional[str] = None
    filtros_padrao: Optional[Any] = []
    campo_link_rastreio: Optional[str] = None
    regras_atualizacao_status: Optional[List[Dict[str, Any]]] = []

class MeliConfiguracaoCreate(MeliConfiguracaoBase):
    pass

class MeliConfiguracaoUpdate(MeliConfiguracaoBase):
    campo_link_rastreio: Optional[str] = None

class MeliConfiguracao(MeliConfiguracaoBase):
    id: int
    id_empresa: int
    criado_em: datetime
    atualizado_em: Optional[datetime] = None

    class Config:
        from_attributes = True

# --- Schema "Virtual" para Listagem de Pedidos ML ---
# Este schema não reflete uma tabela do banco, mas sim o retorno da API do ML formatado
class MeliPedidoListItem(BaseModel):
    id: str  # ID do ML (ex: "200000333")
    date_created: datetime
    total_amount: float
    status: str
    buyer_nickname: str
    item_title: str # Primeiro item ou resumo
    ja_importado: bool = False # Flag para o frontend bloquear importação duplicada

# Aliases para o Dispatcher
Meli_configuracao = MeliConfiguracao
Meli_configuracoes = MeliConfiguracao
Meli_configuracaoCreate = MeliConfiguracaoCreate
Meli_configuracaoUpdate = MeliConfiguracaoUpdate


class MagentoConfiguracaoBase(BaseModel):
    base_url: str
    consumer_key: str
    consumer_secret: str
    access_token: str
    token_secret: str
    store_view_code: Optional[str] = 'default'
    vendedor_padrao_id: Optional[int] = None
    situacao_pedido_inicial: Optional[PedidoSituacaoEnum] = PedidoSituacaoEnum.orcamento
    caixa_padrao: Optional[str] = None
    payment_method_contains: Optional[str] = None
    filtros_padrao: Optional[Any] = []

class MagentoConfiguracaoCreate(MagentoConfiguracaoBase):
    pass

class MagentoConfiguracaoUpdate(MagentoConfiguracaoBase):
    base_url: Optional[str] = None
    consumer_key: Optional[str] = None
    consumer_secret: Optional[str] = None
    access_token: Optional[str] = None
    token_secret: Optional[str] = None
    store_view_code: Optional[str] = None
    vendedor_padrao_id: Optional[int] = None
    situacao_pedido_inicial: Optional[PedidoSituacaoEnum] = None
    caixa_padrao: Optional[str] = None
    payment_method_contains: Optional[str] = None
    filtros_padrao: Optional[Any] = None

class MagentoConfiguracao(MagentoConfiguracaoBase):
    id: int
    id_empresa: int
    criado_em: datetime
    atualizado_em: Optional[datetime] = None

    class Config:
        from_attributes = True

# --- Schema "Virtual" para Listagem de Pedidos Magento (Proxy) ---
class MagentoPedidoListItem(BaseModel):
    entity_id: int        # ID interno do Magento (Chave Primária)
    increment_id: str     # Número do Pedido visível (ex: 000000001)
    created_at: datetime
    grand_total: float
    status: str
    customer_name: str
    items_count: int
    payment_method: Optional[str] = None
    ja_importado: bool = False

# Aliases para o Dispatcher
Magento_configuracao = MagentoConfiguracao
Magento_configuracoes = MagentoConfiguracao
Magento_configuracaoCreate = MagentoConfiguracaoCreate
Magento_configuracaoUpdate = MagentoConfiguracaoUpdate

class TiktokConfiguracaoBase(BaseModel):
    app_key: str
    app_secret: str
    service_id: Optional[str] = None
    access_token: Optional[str] = None
    refresh_token: Optional[str] = None
    shop_id: Optional[str] = None
    shop_cipher: Optional[str] = None
    ambiente: Optional[str] = "producao"
    seller_name: Optional[str] = None
    access_token_expires_at: Optional[datetime] = None
    refresh_token_expires_at: Optional[datetime] = None
    vendedor_padrao_id: Optional[int] = None
    transportadora_padrao_id: Optional[int] = None
    situacao_pedido_inicial: Optional[PedidoSituacaoEnum] = PedidoSituacaoEnum.orcamento
    caixa_padrao: Optional[str] = None
    filtros_padrao: Optional[Any] = []

class TiktokConfiguracaoCreate(TiktokConfiguracaoBase):
    pass

class TiktokConfiguracaoUpdate(TiktokConfiguracaoBase):
    app_key: Optional[str] = None
    app_secret: Optional[str] = None
    ambiente: Optional[str] = None
    transportadora_padrao_id: Optional[int] = None
    caixa_padrao: Optional[str] = None
    filtros_padrao: Optional[Any] = None

class TiktokConfiguracao(TiktokConfiguracaoBase):
    id: int
    id_empresa: int
    criado_em: datetime
    atualizado_em: Optional[datetime] = None

    @field_serializer('app_secret', 'access_token', 'refresh_token', check_fields=False)
    def mask_tiktok_secrets(self, v: Optional[str], _info):
        return "********" if v else None

    class Config:
        from_attributes = True

class TiktokPedidoListItem(BaseModel):
    id: Optional[str] = None
    order_id: Optional[str] = None
    create_time: datetime
    order_status: str
    payment_method: Optional[str] = None
    payment_amount: Optional[float] = 0.0
    total_amount: Optional[float] = 0.0
    buyer_email: Optional[str] = None
    ja_importado: bool = False

Tiktok_configuracao = TiktokConfiguracao
Tiktok_configuracoes = TiktokConfiguracao
Tiktok_configuracaoCreate = TiktokConfiguracaoCreate
Tiktok_configuracaoUpdate = TiktokConfiguracaoUpdate


class ShopeeConfiguracaoBase(BaseModel):
    partner_id: str
    partner_key: str
    shop_id: Optional[str] = None
    environment: Optional[str] = "production"
    access_token: Optional[str] = None
    refresh_token: Optional[str] = None
    token_expires_at: Optional[datetime] = None
    refresh_expires_at: Optional[datetime] = None
    vendedor_padrao_id: Optional[int] = None
    situacao_pedido_inicial: Optional[PedidoSituacaoEnum] = PedidoSituacaoEnum.orcamento
    caixa_padrao: Optional[str] = None
    filtros_padrao: Optional[Any] = []
    campo_link_rastreio: Optional[str] = None
    regras_atualizacao_status: Optional[List[Dict[str, Any]]] = []

class ShopeeConfiguracaoCreate(ShopeeConfiguracaoBase):
    pass

class ShopeeConfiguracaoUpdate(ShopeeConfiguracaoBase):
    partner_id: Optional[str] = None
    partner_key: Optional[str] = None
    caixa_padrao: Optional[str] = None
    filtros_padrao: Optional[Any] = None
    campo_link_rastreio: Optional[str] = None
    regras_atualizacao_status: Optional[List[Dict[str, Any]]] = None

class ShopeeConfiguracao(ShopeeConfiguracaoBase):
    id: int
    id_empresa: int
    criado_em: datetime
    atualizado_em: Optional[datetime] = None

    @field_serializer('partner_key', 'access_token', 'refresh_token', check_fields=False)
    def mask_shopee_secrets(self, v: Optional[str], _info):
        return "********" if v else None

    class Config:
        from_attributes = True

class ShopeePedidoListItem(BaseModel):
    order_sn: str
    create_time: datetime
    order_status: str
    payment_method: Optional[str] = None
    total_amount: float
    buyer_username: Optional[str] = None
    tracking_number: Optional[str] = None
    shipping_carrier: Optional[str] = None
    ja_importado: bool = False

Shopee_configuracao = ShopeeConfiguracao
Shopee_configuracoes = ShopeeConfiguracao
Shopee_configuracaoCreate = ShopeeConfiguracaoCreate
Shopee_configuracaoUpdate = ShopeeConfiguracaoUpdate

# Aliases para ClassificacaoContabil
Classificacao_contabil = ClassificacaoContabil
Classificacao_contabilCreate = ClassificacaoContabilCreate
Classificacao_contabilUpdate = ClassificacaoContabilUpdate

class ElasticEmailConfiguracaoBase(BaseModel):
    api_key: str
    from_email: str
    from_name: Optional[str] = None
    ativo: bool = True

class ElasticEmailConfiguracaoCreate(ElasticEmailConfiguracaoBase):
    pass

class ElasticEmailConfiguracaoUpdate(ElasticEmailConfiguracaoBase):
    pass

class ElasticEmailConfiguracao(ElasticEmailConfiguracaoBase):
    id: int
    id_empresa: int

    class Config:
        from_attributes = True

Elastic_email_configuracao = ElasticEmailConfiguracao
Elastic_email_configuracoes = ElasticEmailConfiguracao
Elastic_email_configuracaoCreate = ElasticEmailConfiguracaoCreate
Elastic_email_configuracaoUpdate = ElasticEmailConfiguracaoUpdate


# --- Schemas de AtendaiConfiguracao ---

class AtendaiConfiguracaoBase(BaseModel):
    url_webhook: str
    webhook_token: Optional[str] = None
    ativo: bool = True

class AtendaiConfiguracaoCreate(AtendaiConfiguracaoBase):
    pass

class AtendaiConfiguracaoUpdate(BaseModel):
    url_webhook: Optional[str] = None
    webhook_token: Optional[str] = None
    ativo: Optional[bool] = None

class AtendaiConfiguracao(AtendaiConfiguracaoBase):
    id: int
    id_empresa: int
    criado_em: Optional[datetime] = None
    atualizado_em: Optional[datetime] = None

    class Config:
        from_attributes = True

Atendai_configuracao = AtendaiConfiguracao
Atendai_configuracoes = AtendaiConfiguracao
Atendai_configuracaoCreate = AtendaiConfiguracaoCreate
Atendai_configuracaoUpdate = AtendaiConfiguracaoUpdate



# --- Schemas de EmailRegra ---

class EmailRegraBase(BaseModel):
    nome: str
    trigger: str  # ex: "Orçamento → Aprovação"
    subject: str = "Atualização do Pedido {pedido_id}"
    body_html: Optional[str] = None
    anexos: List[str] = []
    ativo: bool = True

class EmailRegraCreate(EmailRegraBase):
    pass

class EmailRegraUpdate(BaseModel):
    nome: Optional[str] = None
    trigger: Optional[str] = None
    subject: Optional[str] = None
    body_html: Optional[str] = None
    anexos: Optional[List[str]] = None
    ativo: Optional[bool] = None

class EmailRegra(EmailRegraBase):
    id: int
    id_empresa: int
    criado_em: datetime
    atualizado_em: Optional[datetime] = None

    class Config:
        from_attributes = True

# Aliases para o dispatcher
Email_regra = EmailRegra
Email_regras = EmailRegra
Email_regraCreate = EmailRegraCreate
Email_regraUpdate = EmailRegraUpdate

# --- 11. Schemas de Opções de Campos (CreatableSelect) ---

class OpcaoCampoBase(BaseModel):
    model_name: str
    field_name: str
    valor: str

class OpcaoCampoCreate(OpcaoCampoBase):
    pass

class OpcaoCampoUpdate(BaseModel):
    valor: str

class OpcaoCampo(OpcaoCampoBase):
    id: int
    id_empresa: int
    criado_em: datetime
    atualizado_em: Optional[datetime] = None

    class Config:
        from_attributes = True

# --- 12. Schemas de Preferências de Usuário ---

class UsuarioPreferenciaBase(BaseModel):
    model_name: str
    config: Dict[str, Any]

class UsuarioPreferencia(UsuarioPreferenciaBase):
    id: int
    id_usuario: int
    id_empresa: Optional[int] = None

# --- 13. Schemas de Dashboard Customizável ---

class DashboardPreferenciaUpdate(BaseModel):
    layout: List[Dict[str, Any]]
    cards_config: Dict[str, Any]

class CardQuery(BaseModel):
    modelo: str
    tipo: str
    operacao: str
    campo: str
    agrupar_por: Optional[str] = None
    formato: Optional[str] = "numero"
    filtros: Optional[List[Dict[str, Any]]] = []
    titulo: Optional[str] = ""
    colunas: Optional[List[str]] = []


# --- 14. Schemas de Relatórios ---

class RelatorioBase(BaseModel):
    nome: str
    descricao: Optional[str] = None
    modelo: str
    config: Optional[Dict[str, Any]] = {}

class RelatorioCreate(RelatorioBase):
    pass

class RelatorioUpdate(RelatorioBase):
    pass

class Relatorio(RelatorioBase):
    id: int
    id_empresa: int
    criado_em: datetime
    atualizado_em: Optional[datetime] = None

    class Config:
        from_attributes = True


# --- 15. Schemas de Processo de Importação ---

class ProcessoImportacaoAdicaoBase(FiscalBaseModel):
    n_adicao: int = 1
    ncm: Optional[str] = Field(None, max_length=10)
    aliquota_ii: Decimal = Decimal("0")
    aliquota_ipi: Decimal = Decimal("0")
    aliquota_pis: Decimal = Decimal("0")
    aliquota_cofins: Decimal = Decimal("0")
    aliquota_icms: Decimal = Decimal("0")
    aliquota_fcp: Decimal = Decimal("0")
    reducao_bc_icms: Decimal = Decimal("0")
    beneficio_fiscal: Optional[str] = None
    diferimento: bool = False


class ProcessoImportacaoAdicaoCreate(ProcessoImportacaoAdicaoBase):
    pass


class ProcessoImportacaoAdicaoUpdate(FiscalBaseModel):
    n_adicao: Optional[int] = None
    ncm: Optional[str] = Field(None, max_length=10)
    aliquota_ii: Optional[Decimal] = None
    aliquota_ipi: Optional[Decimal] = None
    aliquota_pis: Optional[Decimal] = None
    aliquota_cofins: Optional[Decimal] = None
    aliquota_icms: Optional[Decimal] = None
    aliquota_fcp: Optional[Decimal] = None
    reducao_bc_icms: Optional[Decimal] = None
    beneficio_fiscal: Optional[str] = None
    diferimento: Optional[bool] = None


class ProcessoImportacaoAdicao(ProcessoImportacaoAdicaoBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    id_empresa: int
    id_sequencial: Optional[int] = None
    id_processo: int
    criado_em: Optional[datetime] = None
    atualizado_em: Optional[datetime] = None


class ProcessoImportacaoItemBase(FiscalBaseModel):
    id_adicao: Optional[int] = None
    id_produto: Optional[int] = None
    n_adicao: int = 1
    n_seq_adic: int = 1
    codigo_fabricante: Optional[str] = None
    descricao: Optional[str] = None
    ncm: Optional[str] = Field(None, max_length=10)
    unidade: Optional[str] = None
    quantidade: Decimal = Decimal("1")
    peso_liquido: Decimal = Decimal("0")
    valor_unitario_moeda: Decimal = Decimal("0")
    valor_fob_brl: Decimal = Decimal("0")
    valor_aduaneiro_brl: Decimal = Decimal("0")
    rateio_frete: Decimal = Decimal("0")
    rateio_seguro: Decimal = Decimal("0")
    rateio_afrmm: Decimal = Decimal("0")
    rateio_siscomex: Decimal = Decimal("0")
    rateio_despesas_aduaneiras: Decimal = Decimal("0")
    bc_ii: Decimal = Decimal("0")
    valor_ii: Decimal = Decimal("0")
    valor_iof: Decimal = Decimal("0")
    bc_ipi: Decimal = Decimal("0")
    valor_ipi: Decimal = Decimal("0")
    bc_pis: Decimal = Decimal("0")
    valor_pis: Decimal = Decimal("0")
    bc_cofins: Decimal = Decimal("0")
    valor_cofins: Decimal = Decimal("0")
    bc_icms: Decimal = Decimal("0")
    valor_icms: Decimal = Decimal("0")
    valor_fcp: Decimal = Decimal("0")
    aliquota_ii: Optional[Decimal] = None
    aliquota_ipi: Optional[Decimal] = None
    aliquota_pis: Optional[Decimal] = None
    aliquota_cofins: Optional[Decimal] = None
    aliquota_icms: Optional[Decimal] = None
    aliquota_fcp: Optional[Decimal] = None
    reducao_bc_icms: Optional[Decimal] = None
    custo_unitario_landed: Decimal = Decimal("0")
    custo_anterior_snapshot: Optional[Decimal] = None
    cfop: Optional[str] = "3102"
    cst_icms: Optional[str] = None
    csosn: Optional[str] = None
    cst_ipi: Optional[str] = None
    cst_pis_cofins: Optional[str] = None
    numero_drawback: Optional[str] = None


class ProcessoImportacaoItemCreate(ProcessoImportacaoItemBase):
    pass


class ProcessoImportacaoItemUpdate(FiscalBaseModel):
    id_adicao: Optional[int] = None
    id_produto: Optional[int] = None
    n_adicao: Optional[int] = None
    n_seq_adic: Optional[int] = None
    codigo_fabricante: Optional[str] = None
    descricao: Optional[str] = None
    ncm: Optional[str] = Field(None, max_length=10)
    unidade: Optional[str] = None
    quantidade: Optional[Decimal] = None
    peso_liquido: Optional[Decimal] = None
    valor_unitario_moeda: Optional[Decimal] = None
    aliquota_ii: Optional[Decimal] = None
    aliquota_ipi: Optional[Decimal] = None
    aliquota_pis: Optional[Decimal] = None
    aliquota_cofins: Optional[Decimal] = None
    aliquota_icms: Optional[Decimal] = None
    aliquota_fcp: Optional[Decimal] = None
    reducao_bc_icms: Optional[Decimal] = None
    cfop: Optional[str] = None
    cst_icms: Optional[str] = None
    csosn: Optional[str] = None
    cst_ipi: Optional[str] = None
    cst_pis_cofins: Optional[str] = None
    numero_drawback: Optional[str] = None


class ProcessoImportacaoItem(ProcessoImportacaoItemBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    id_empresa: int
    id_sequencial: Optional[int] = None
    id_processo: int
    criado_em: Optional[datetime] = None
    atualizado_em: Optional[datetime] = None


class ProcessoImportacaoBase(FiscalBaseModel):
    numero_processo: str = Field(..., max_length=50)
    modalidade: ModalidadeImportacaoEnum = ModalidadeImportacaoEnum.DI
    status: StatusProcessoImportacaoEnum = StatusProcessoImportacaoEnum.rascunho
    id_fornecedor: Optional[int] = None
    id_despachante: Optional[int] = None
    id_adquirente_encomendante: Optional[int] = None
    moeda: str = Field("USD", max_length=3)
    taxa_cambio: Decimal = Decimal("1")
    criterio_rateio: CriterioRateioImportacaoEnum = CriterioRateioImportacaoEnum.valor
    numero_di: Optional[str] = Field(None, max_length=50)
    data_registro: Optional[date] = None
    local_desembaraco: Optional[str] = None
    uf_desembaraco: Optional[str] = Field(None, max_length=2)
    data_desembaraco: Optional[date] = None
    via_transporte: Optional[str] = Field(None, max_length=4)
    valor_afrmm: Decimal = Decimal("0")
    tipo_intermedio: Optional[str] = Field(None, max_length=2)
    cnpj_terceiro: Optional[str] = Field(None, max_length=18)
    uf_terceiro: Optional[str] = Field(None, max_length=2)
    codigo_exportador: Optional[str] = None
    valor_frete_intl: Decimal = Decimal("0")
    valor_seguro_intl: Decimal = Decimal("0")
    valor_siscomex: Decimal = Decimal("0")
    valor_capatazia: Decimal = Decimal("0")
    valor_despachante: Decimal = Decimal("0")
    outras_despesas_aduaneiras: Decimal = Decimal("0")
    observacoes: Optional[str] = None


class ProcessoImportacaoCreate(ProcessoImportacaoBase):
    adicoes: List[ProcessoImportacaoAdicaoCreate] = Field(default_factory=list)
    itens: List[ProcessoImportacaoItemCreate] = Field(default_factory=list)


class ProcessoImportacaoUpdate(FiscalBaseModel):
    numero_processo: Optional[str] = Field(None, max_length=50)
    modalidade: Optional[ModalidadeImportacaoEnum] = None
    status: Optional[StatusProcessoImportacaoEnum] = None
    id_fornecedor: Optional[int] = None
    id_despachante: Optional[int] = None
    id_adquirente_encomendante: Optional[int] = None
    moeda: Optional[str] = Field(None, max_length=3)
    taxa_cambio: Optional[Decimal] = None
    criterio_rateio: Optional[CriterioRateioImportacaoEnum] = None
    numero_di: Optional[str] = Field(None, max_length=50)
    data_registro: Optional[date] = None
    local_desembaraco: Optional[str] = None
    uf_desembaraco: Optional[str] = Field(None, max_length=2)
    data_desembaraco: Optional[date] = None
    via_transporte: Optional[str] = Field(None, max_length=4)
    valor_afrmm: Optional[Decimal] = None
    tipo_intermedio: Optional[str] = Field(None, max_length=2)
    cnpj_terceiro: Optional[str] = Field(None, max_length=18)
    uf_terceiro: Optional[str] = Field(None, max_length=2)
    codigo_exportador: Optional[str] = None
    valor_frete_intl: Optional[Decimal] = None
    valor_seguro_intl: Optional[Decimal] = None
    valor_siscomex: Optional[Decimal] = None
    valor_capatazia: Optional[Decimal] = None
    valor_despachante: Optional[Decimal] = None
    outras_despesas_aduaneiras: Optional[Decimal] = None
    observacoes: Optional[str] = None
    adicoes: Optional[List[ProcessoImportacaoAdicaoCreate]] = None
    itens: Optional[List[ProcessoImportacaoItemCreate]] = None


class ProcessoImportacao(ProcessoImportacaoBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    id_empresa: int
    id_sequencial: Optional[int] = None
    total_fob_moeda: Decimal = Decimal("0")
    total_fob_brl: Decimal = Decimal("0")
    total_valor_aduaneiro: Decimal = Decimal("0")
    total_ii: Decimal = Decimal("0")
    total_ipi: Decimal = Decimal("0")
    total_pis: Decimal = Decimal("0")
    total_cofins: Decimal = Decimal("0")
    total_icms: Decimal = Decimal("0")
    total_fcp: Decimal = Decimal("0")
    total_outros_nfe: Decimal = Decimal("0")
    total_nf: Decimal = Decimal("0")
    id_pedido_nfe: Optional[int] = None
    custo_anterior_snapshot: Optional[Any] = None
    estoque_movimentado: bool = False
    financeiro_gerado: bool = False
    criado_em: Optional[datetime] = None
    atualizado_em: Optional[datetime] = None
    adicoes: List[ProcessoImportacaoAdicao] = Field(default_factory=list)
    itens: List[ProcessoImportacaoItem] = Field(default_factory=list)

# --- Atualização de Referências (AGORA USA OS NOMES CURTOS) ---
def update_all_forward_refs():
    """Chame esta função no final do seu arquivo schemas.py."""
    # O Pydantic V2 usa model_rebuild() para resolver referências aninhadas
    Empresa.model_rebuild()
    Usuario.model_rebuild()
    Perfil.model_rebuild()
    Cadastro.model_rebuild()
    Embalagem.model_rebuild()
    Produto.model_rebuild()
    Conta.model_rebuild()
    Estoque.model_rebuild()
    Pedido.model_rebuild()
    Tributacao.model_rebuild()
    ClassificacaoContabil.model_rebuild()
    IntelipostConfiguracao.model_rebuild()
    MeliConfiguracaoBase.model_rebuild()
    MagentoConfiguracaoBase.model_rebuild()
    TiktokConfiguracaoBase.model_rebuild()
    ShopeeConfiguracaoBase.model_rebuild()
    OpcaoCampo.model_rebuild()
    UsuarioPreferencia.model_rebuild()
    Relatorio.model_rebuild()
    ElasticEmailConfiguracao.model_rebuild()
    AtendaiConfiguracao.model_rebuild()
    NotaFiscalRecebida.model_rebuild()
    NfeInutilizacao.model_rebuild()
    EmailRegra.model_rebuild()
    ProcessoImportacaoAdicao.model_rebuild()
    ProcessoImportacaoItem.model_rebuild()
    ProcessoImportacao.model_rebuild()
    
update_all_forward_refs()