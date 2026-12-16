from fastapi import APIRouter, HTTPException, Depends
from app.api.dependencies import get_current_active_user
from app.core.db import models
from typing import Any, Dict, List, Optional
from sqlalchemy.sql.type_api import TypeEngine
from sqlalchemy import String, Integer, Boolean, Numeric, Date, DateTime, JSON, LargeBinary, Enum as SQLAlchemyEnum
from sqlalchemy.sql.elements import ClauseElement

from app.core.db.schemas import ModelMetadata, FieldMetadata
from app.api.v1.model_dispatch import get_registry_entry

router = APIRouter()


# Mapeia nomes de colunas para labels amigáveis
def get_field_label(col_name: str) -> str:
    if col_name.lower() == "id_sequencial":
        return "ID"
    if col_name.lower() == "id":
        return "ID Interno"
    # 🎯 1. Remove prefixos e sufixos de ID
    if col_name.startswith("id_"):
        col_name = col_name[3:] # "id_vendedor" -> "vendedor"
    elif col_name.endswith("_id"):
        col_name = col_name[:-3] # "vendedor_id" -> "vendedor"
    
    # 2. Substitui underscores por espaços
    text_with_spaces = col_name.replace("_", " ") # "nome_razao" -> "nome razao"
    
    # 3. Capitaliza a primeira letra de cada palavra
    return text_with_spaces.title() # "nome razao" -> "Nome Razao", "vendedor" -> "Vendedor"

# Campos que não devem aparecer no formulário do frontend
SKIPPED_FIELDS = ["id_empresa", "id"]

# Metadados fiscais (limites estritos de código/documento vs. limites informativos de truncamento no XML SEFAZ)
_ADDRESS_FISCAL_METADATA: Dict[str, Dict[str, Any]] = {
    "cep": {"max_length": 9, "fiscal_sanitize": True},
    "cidade_ibge": {"max_length": 7, "fiscal_sanitize": True},
    "logradouro": {"xml_max_length": 60, "fiscal_sanitize": True},
    "bairro": {"xml_max_length": 60, "fiscal_sanitize": True},
    "cidade": {"xml_max_length": 60, "fiscal_sanitize": True},
    "numero": {"xml_max_length": 60, "fiscal_sanitize": True},
    "complemento": {"xml_max_length": 60, "fiscal_sanitize": True},
}

FISCAL_METADATA_MAP: Dict[str, Dict[str, Dict[str, Any]]] = {
    "cadastros": {
        **_ADDRESS_FISCAL_METADATA,
        "cpf_cnpj": {"max_length": 18, "fiscal_sanitize": True},
        "id_estrangeiro": {"max_length": 20, "fiscal_sanitize": True},
        "nome_razao": {"xml_max_length": 60, "fiscal_sanitize": True},
        "fantasia": {"xml_max_length": 60, "fiscal_sanitize": True},
        "email": {"max_length": 60, "fiscal_sanitize": True},
        "inscricao_estadual": {"fiscal_sanitize": True},
        "telefone": {"fiscal_sanitize": True},
        "celular": {"fiscal_sanitize": True},
        "codigo_pais": {"max_length": 4, "fiscal_sanitize": True},
        "nome_pais": {"xml_max_length": 60, "fiscal_sanitize": True},
    },
    "empresas": {
        **_ADDRESS_FISCAL_METADATA,
        "cnpj": {"max_length": 18, "fiscal_sanitize": True},
        "razao": {"xml_max_length": 60, "fiscal_sanitize": True},
        "fantasia": {"xml_max_length": 60, "fiscal_sanitize": True},
        "inscricao_estadual": {"fiscal_sanitize": True},
        "inscricao_municipal": {"xml_max_length": 15, "fiscal_sanitize": True},
        "cnae": {"fiscal_sanitize": True},
        "telefone": {"fiscal_sanitize": True},
    },
    "produtos": {
        "sku": {"xml_max_length": 60, "fiscal_sanitize": True},
        "gtin": {"fiscal_sanitize": True},
        "descricao": {"xml_max_length": 120, "fiscal_sanitize": True},
        "ncm": {"max_length": 10, "fiscal_sanitize": True},
        "cest": {"max_length": 9, "fiscal_sanitize": True},
        "cnpj_fabricante": {"max_length": 18, "fiscal_sanitize": True},
    },
    "pedidos": {
        "endereco_cep": {"max_length": 9, "fiscal_sanitize": True},
        "endereco_logradouro": {"xml_max_length": 60, "fiscal_sanitize": True},
        "endereco_bairro": {"xml_max_length": 60, "fiscal_sanitize": True},
        "endereco_cidade": {"xml_max_length": 60, "fiscal_sanitize": True},
        "endereco_numero": {"xml_max_length": 60, "fiscal_sanitize": True},
        "endereco_complemento": {"xml_max_length": 60, "fiscal_sanitize": True},
        "veiculo_placa": {"max_length": 8, "fiscal_sanitize": True},
        "veiculo_antt": {"max_length": 20, "fiscal_sanitize": True},
        "volumes_especie": {"xml_max_length": 60, "fiscal_sanitize": True},
        "volumes_marca": {"xml_max_length": 60, "fiscal_sanitize": True},
        "volumes_numeracao": {"xml_max_length": 60, "fiscal_sanitize": True},
        "observacao": {"fiscal_sanitize": True},
        "observacoes_nf": {"xml_max_length": 5000, "fiscal_sanitize": True},
    },
    "nfe_inutilizacoes": {
        "justificativa": {"max_length": 255, "fiscal_sanitize": True},
    },
    "processos_importacao": {
        "numero_di": {"max_length": 15, "fiscal_sanitize": True},
        "local_desembaraco": {"xml_max_length": 60, "fiscal_sanitize": True},
        "cnpj_terceiro": {"max_length": 18, "fiscal_sanitize": True},
        "codigo_exportador": {"xml_max_length": 60, "fiscal_sanitize": True},
        "observacoes": {"fiscal_sanitize": True},
    },
}

def get_format_mask(col_name: str, col_type: TypeEngine) -> Optional[str]:
    # Converte para minúsculas para facilitar a comparação
    name = col_name.lower()
    
    if isinstance(col_type, DateTime):
        return 'datetime' # Ex: 31/12/2025 14:30
    if isinstance(col_type, Date):
        return 'date'     # Ex: 31/12/2025
    
    # Máscaras de CPF/CNPJ
    if 'cnpj' in name or 'cpf_cnpj' in name:
        return 'cnpj' # O frontend decide qual aplicar com base no tamanho
    # Máscaras de CEP
    if 'cep' in name:
        return 'cep'
    # Máscaras de Telefone/Celular
    if 'telefone' in name or 'celular' in name:
        return 'phone' # O frontend pode usar uma máscara dinâmica
    
    # 🎯 CORREÇÃO: Detecta explicitamente a classe Currency criada no models.py
    # Verifica pelo nome da classe para evitar importação circular
    if col_type.__class__.__name__ == 'Currency':
        return 'currency'

    # Percentuais (aliquota, reducao_bc_perc, etc.)
    if name.endswith('aliquota') or name.endswith('perc'):
         return 'percent:2'

    # Campos Numéricos (Peso, Dimensões, etc)
    if isinstance(col_type, Numeric):
        scale = getattr(col_type, 'scale', None)
        if scale == 3:
            return 'decimal:3'
        # Default para 2 casas decimais (inclui scale=2 e scale=None)
        if scale == 2 or scale is None:
            return 'decimal:2'

    return None # Nenhuma máscara especial


@router.get("/metadata/{model_name}", response_model=ModelMetadata)
def get_model_metadata(model_name: str, current_user: models.Usuario = Depends(get_current_active_user)):
    """
    Retorna os metadados de um modelo para o frontend construir
    formulários e tabelas dinamicamente.
    """
    # 1. INTERCEPTAÇÃO MANUAL PARA INTEGRAÇÕES
    if model_name == "magento_pedidos":
        return ModelMetadata(
            model_name="magento_pedidos",
            display_name="Pedidos Magento",
            display_field="increment_id",
            fields=[
                FieldMetadata(name="increment_id", label="ID Pedido", type="text", required=False, visible=True),
                FieldMetadata(name="created_at", label="Data Criação", type="datetime", format_mask="datetime", required=False, visible=True),
                FieldMetadata(name="status", label="Status", type="text", required=False, visible=True),
                FieldMetadata(name="grand_total", label="Valor Total", type="currency", format_mask="currency", required=False, visible=True),
                FieldMetadata(name="ja_importado", label="Importado", type="boolean", required=False, visible=True),
                FieldMetadata(name="customer_name", label="Cliente", type="text", required=False, visible=True),
                FieldMetadata(name="customer_email", label="E-mail", type="text", required=False, visible=True),
                FieldMetadata(name="payment_method", label="Método de Pagamento", type="text", required=False, visible=True),
                FieldMetadata(name="shipping_description", label="Frete / Transportadora", type="text", required=False, visible=True),
                FieldMetadata(name="shipping_amount", label="Valor Frete", type="currency", format_mask="currency", required=False, visible=True),
                FieldMetadata(name="discount_amount", label="Desconto", type="currency", format_mask="currency", required=False, visible=True),
                FieldMetadata(name="items_count", label="Qtd Itens", type="integer", required=False, visible=True),
                FieldMetadata(name="total_qty_ordered", label="Qtd Total Produtos", type="number", format_mask="decimal:2", required=False, visible=True),
                FieldMetadata(name="customer_firstname", label="Primeiro Nome", type="text", required=False, visible=False),
                FieldMetadata(name="customer_lastname", label="Sobrenome", type="text", required=False, visible=False),
                FieldMetadata(name="entity_id", label="ID Magento (Entity)", type="integer", required=False, visible=False),
            ]
        )

    if model_name == "mercadolivre_pedidos":
        return ModelMetadata(
            model_name="mercadolivre_pedidos",
            display_name="Pedidos Mercado Livre",
            display_field="id",
            fields=[
                FieldMetadata(name="id", label="ID Pedido ML", type="text", required=False, visible=True),
                FieldMetadata(name="date_created", label="Data Criação", type="datetime", format_mask="datetime", required=False, visible=True),
                FieldMetadata(name="status", label="Status", type="text", required=False, visible=True),
                FieldMetadata(name="total_amount", label="Valor Total", type="currency", format_mask="currency", required=False, visible=True),
                FieldMetadata(name="ja_importado", label="Importado", type="boolean", required=False, visible=True),
                FieldMetadata(name="buyer_nickname", label="Apelido Comprador", type="text", required=False, visible=True),
                FieldMetadata(name="item_title", label="Título do Item", type="text", required=False, visible=True),
            ]
        )

    if model_name == "tiktok_pedidos":
        return ModelMetadata(
            model_name="tiktok_pedidos",
            display_name="Pedidos Tiktok Shop",
            display_field="id",
            fields=[
                FieldMetadata(name="id", label="ID Pedido TikTok", type="text", required=False, visible=True),
                FieldMetadata(name="create_time", label="Data Criação", type="datetime", format_mask="datetime", required=False, visible=True),
                FieldMetadata(
                    name="order_status",
                    label="Status",
                    type="select",
                    options=[
                        {"label": "Em Espera (On Hold)", "value": "ON_HOLD"},
                        {"label": "Aguardando Envio (Awaiting Shipment)", "value": "AWAITING_SHIPMENT"},
                        {"label": "Envio Parcial (Partially Shipping)", "value": "PARTIALLY_SHIPPING"},
                        {"label": "Aguardando Coleta (Awaiting Collection)", "value": "AWAITING_COLLECTION"},
                        {"label": "Em Trânsito (In Transit)", "value": "IN_TRANSIT"},
                        {"label": "Entregue (Delivered)", "value": "DELIVERED"},
                        {"label": "Concluído (Completed)", "value": "COMPLETED"},
                    ],
                    required=False,
                    visible=True,
                ),
                FieldMetadata(name="payment_amount", label="Valor Total", type="currency", format_mask="currency", required=False, visible=True),
                FieldMetadata(
                    name="ja_importado",
                    label="Importado",
                    type="select",
                    options=[
                        {"label": "Importado", "value": "true"},
                        {"label": "Não Importado", "value": "false"},
                    ],
                    required=False,
                    visible=True,
                ),
                FieldMetadata(name="buyer_email", label="E-mail", type="text", required=False, visible=True),
            ]
        )

    if model_name == "shopee_pedidos":
        return ModelMetadata(
            model_name="shopee_pedidos",
            display_name="Pedidos Shopee",
            display_field="order_sn",
            fields=[
                FieldMetadata(name="order_sn", label="ID Pedido Shopee", type="text", required=False, visible=True),
                FieldMetadata(name="create_time", label="Data Criação", type="datetime", format_mask="datetime", required=False, visible=True),
                FieldMetadata(name="order_status", label="Status", type="text", required=False, visible=True),
                FieldMetadata(name="total_amount", label="Valor Total", type="currency", format_mask="currency", required=False, visible=True),
                FieldMetadata(name="ja_importado", label="Importado", type="boolean", required=False, visible=True),
                FieldMetadata(name="buyer_username", label="Comprador", type="text", required=False, visible=True),
                FieldMetadata(name="payment_method", label="Método de Pagamento", type="text", required=False, visible=True),
                FieldMetadata(name="shipping_carrier", label="Transportadora", type="text", required=False, visible=True),
                FieldMetadata(name="tracking_number", label="Rastreio", type="text", required=False, visible=True),
            ]
        )

    registry_entry = get_registry_entry(model_name)
    if not registry_entry:
        raise HTTPException(status_code=404, detail="Model not found")

    model = registry_entry["model"]
    display_name = registry_entry["display_name"]
    display_field = registry_entry.get("display_field", None)
    if hasattr(model, '__is_single_record__'):
        is_single_record = getattr(model, '__is_single_record__')
    else:
        is_single_record = (
            model_name == "empresas" or 
            (
                (model_name.endswith("_configuracao") or model_name.endswith("_configuracoes"))
                and model_name != "outras_empresas_configuracoes"
            )
        )
    fields: List[FieldMetadata] = []
    model_fiscal_map = FISCAL_METADATA_MAP.get(model_name, {})
    
    

    try:
        
        # Inspeciona as colunas do modelo SQLAlchemy
        for col in model.__table__.columns:
            if col.name in SKIPPED_FIELDS:
                continue
            
            tab_name = col.info.get('tab', 'Dados Gerais')
            sub_tab_name = col.info.get('sub_tab')
            
            # Tenta pegar label e placeholder do col.info
            label = col.info.get('label')
            if not label:
                label = get_field_label(col.name)
            placeholder = col.info.get('placeholder')
            
            # Tenta pegar o valor default (prioridade: info > model default)
            default_value = col.info.get('default')
            if default_value is None and col.default and hasattr(col.default, 'arg'):
                # Verifica se é um valor escalar (não função/callable) para enviar ao front
                arg = col.default.arg
                if not callable(arg) and not isinstance(arg, ClauseElement):
                    default_value = arg

            # Tenta pegar a máscara do col.info primeiro, se não, tenta detectar
            format_mask = col.info.get('format_mask')
            if not format_mask:
                format_mask = get_format_mask(col.name, col.type)
            
            required = col.info.get('required') if col.info.get('required') is not None else (not col.nullable and not col.primary_key)
            
            foreign_key_model = col.info.get('foreign_key_model')
            foreign_key_label_field = col.info.get('foreign_key_label_field')
            filename_field = col.info.get('filename_field')
            col_span = col.info.get('col_span')
            visible = col.info.get('visible', True)
            
            if not foreign_key_model and col.foreign_keys:
                fk = next(iter(col.foreign_keys), None)
                if fk:
                    # 1. Obtém o nome da tabela referenciada (ex: "cadastros")
                    fk_model_name = fk.column.table.name
                    foreign_key_model = fk_model_name
                    
                    # 2. Busca o registro desse modelo (usando sua função)
                    try:
                        fk_registry_entry = get_registry_entry(fk_model_name)
                        if fk_registry_entry:
                            # 3. Pega o display_field (ex: "nome_razao")
                            foreign_key_label_field = fk_registry_entry.get("display_field")
                        
                        if not foreign_key_label_field:
                            foreign_key_label_field = "id" # Fallback
                    except Exception:
                        foreign_key_label_field = "id" # Fallback

            # --- 3. LÓGICA DE TIPO (Agora respeitando a FK) ---
            field_type = "text" # Padrão
            options = None
            col_type = col.type
            
            # SÓ define os tipos se NÃO for uma FK (pois FK será tratada pelo AsyncSelect)
            if not foreign_key_model:
                # 0. Verifica se há um componente visual forçado no model (ex: creatable_select)
                if col.info.get('component'):
                    field_type = col.info.get('component')
                elif col.info.get('type'):
                    field_type = col.info.get('type')
                # 🎯 Adicionado para detectar o campo de regras e atribuir um tipo customizado
                elif isinstance(col_type, JSON) and col.name == 'regras':
                    field_type = "rule_builder"
                elif isinstance(col_type, JSON) and col.name == 'itens':
                    field_type = "order_items"
                elif isinstance(col_type, SQLAlchemyEnum):
                    field_type = "select"
                    if hasattr(col_type, 'python_type') and col_type.python_type:
                        options = [
                            {"label": getattr(item, 'description', item.name.replace('_', ' ').title()), "value": item.value}
                            for item in col_type.python_type
                        ]
                elif isinstance(col_type, (Integer, Numeric)):
                    field_type = "number"
                elif isinstance(col_type, Boolean):
                    field_type = "boolean"
                elif isinstance(col_type, DateTime):
                    field_type = "datetime" # Tipo específico
                elif isinstance(col_type, Date):
                    field_type = "date"     # Tipo específico
                elif isinstance(col_type, LargeBinary):
                    field_type = "file"     # Novo tipo para upload
                elif isinstance(col_type, String):
                    if "email" in col.name.lower():
                        field_type = "email"
                    else:
                        field_type = "text"
            
            # Se houver opções definidas manualmente no model (info), elas têm prioridade
            if col.info.get('options'):
                options = col.info.get('options')
            if col.info.get('available_fields'):
                options = col.info.get('available_fields')
            
            read_only = col.info.get('read_only', False)
            if col.name in ["criado_em", "atualizado_em", "id_sequencial"]:
                read_only = True
                if col.name == "id_sequencial":
                    label = col.info.get('label', "ID")
                    if col.info.get('visible') is not None:
                        visible = col.info.get('visible')
                    elif is_single_record:
                        visible = False
                    else:
                        visible = True
                    if not placeholder:
                        placeholder = "(Gerado automaticamente)"
                elif col.name in ["criado_em", "atualizado_em"]:
                    visible = False
            
            ui_type = col.info.get('ui_type')
            # Se não houver ui_type manual, mas o nome sugerir senha, define como password
            if not ui_type and ("senha" in col.name.lower() or "password" in col.name.lower()):
                ui_type = "password"

            # --- 3. CRIA O FIELDMETADATA (com a aba) ---
            fiscal_hints = model_fiscal_map.get(col.name, {})
            max_length = col.info.get('max_length', fiscal_hints.get('max_length'))
            xml_max_length = col.info.get('xml_max_length', fiscal_hints.get('xml_max_length'))
            fiscal_sanitize = col.info.get('fiscal_sanitize', fiscal_hints.get('fiscal_sanitize'))

            field = FieldMetadata(
                name=col.name,
                label=label,
                placeholder=placeholder,
                type=field_type,
                required=required,
                options=options,
                default_value=default_value,
                format_mask=format_mask,
                tab=tab_name,
                sub_tab=sub_tab_name,
                foreign_key_model=foreign_key_model,
                foreign_key_label_field=foreign_key_label_field,
                filename_field=filename_field,
                col_span=col_span,
                read_only=read_only,
                visible=visible,
                ui_type=ui_type,
                max_length=max_length,
                xml_max_length=xml_max_length,
                fiscal_sanitize=fiscal_sanitize,
            )
            fields.append(field)
            
        # --- NOVO: Adiciona campos das tabelas referenciadas (para filtros do dashboard) ---
        from sqlalchemy import inspect
        mapper = inspect(model)
        for rel in mapper.relationships:
            if rel.direction.name == 'MANYTOONE':
                related_model = rel.mapper.class_
                for rel_col in related_model.__table__.columns:
                    if rel_col.name in SKIPPED_FIELDS or "senha" in rel_col.name.lower() or "password" in rel_col.name.lower():
                        continue
                    
                    label = rel_col.info.get('label') or get_field_label(rel_col.name)
                    rel_label = get_field_label(rel.key)
                    label = f"{rel_label} - {label}"
                    
                    # Usa tipo select se for Enum, para manter as opções no front
                    rel_field_type = "text"
                    rel_options = None
                    if isinstance(rel_col.type, SQLAlchemyEnum) and hasattr(rel_col.type, 'python_type') and rel_col.type.python_type:
                        rel_field_type = "select"
                        rel_options = [
                            {"label": getattr(item, 'description', item.name.replace('_', ' ').title()), "value": item.value}
                            for item in rel_col.type.python_type
                        ]
                    
                    fields.append(FieldMetadata(
                        name=f"{rel.key}.{rel_col.name}",
                        label=label,
                        type=rel_field_type,
                        required=False,
                        options=rel_options,
                        tab="Relacionamentos",
                        visible=False
                    ))
            
        # 🎯 Adiciona campos virtuais para a visão de estoque
        if model_name == "estoque":
            fields.append(FieldMetadata(
                name="custo",
                label="Custo Unit.",
                type="number",
                required=False,
                format_mask="currency",
                visible=True,
                read_only=True,
                tab="Principal"
            ))
            fields.append(FieldMetadata(
                name="valor_total",
                label="Valor Total",
                type="number",
                required=False,
                format_mask="currency",
                visible=True,
                read_only=True,
                tab="Principal"
            ))

            
        return ModelMetadata(
            model_name=model_name,
            display_name=display_name,
            display_name_singular=registry_entry.get("display_name_singular", display_name),
            display_name_plural=registry_entry.get("display_name_plural", display_name),
            fields=fields,
            display_field=display_field,
            is_single_record=is_single_record
        )
    except Exception as e:
        from app.core.logger import log_error
        from app.core.error_codes import GenericErrorCode
        log_error("METADATA", "metadata_endpoint", "get_model_metadata", GenericErrorCode.VALIDATION_FAILED,
                  f"Erro crítico ao inspecionar modelo {model_name}: {e}", exc=e, context={"model_name": model_name})
        raise HTTPException(status_code=500, detail=f"Error inspecting model: {e}")