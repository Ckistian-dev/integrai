"""Add ProcessoImportacao tables, EX cadastro fields, and decimal Estoque.quantidade

Revision ID: 20261123_add_processo_importacao_and_ex_fields
Revises: 20261104_add_nfe_inutilizacao_and_rbac
Create Date: 2026-11-23 12:00:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '20261123_add_processo_importacao_and_ex_fields'
down_revision: Union[str, Sequence[str], None] = '20261104_add_nfe_inutilizacao_and_rbac'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    tables = inspector.get_table_names()

    # 1. Extensão de RegraTipoOperacaoEnum (PostgreSQL enum nativo se aplicável)
    if conn.dialect.name == 'postgresql':
        op.execute("ALTER TYPE regratipooperacaoenum ADD VALUE IF NOT EXISTS 'Importação'")

    # 2. Extensão de Cadastros para exportadores estrangeiros (EX)
    if 'cadastros' in tables:
        cad_cols = {c['name'] for c in inspector.get_columns('cadastros')}
        if 'id_estrangeiro' not in cad_cols:
            op.add_column('cadastros', sa.Column('id_estrangeiro', sa.String(length=20), nullable=True))
            op.create_index('ix_cadastros_id_estrangeiro', 'cadastros', ['id_estrangeiro'])
        if 'codigo_pais' not in cad_cols:
            op.add_column('cadastros', sa.Column('codigo_pais', sa.String(length=4), nullable=True))
        if 'nome_pais' not in cad_cols:
            op.add_column('cadastros', sa.Column('nome_pais', sa.String(), nullable=True))

        op.alter_column('cadastros', 'cpf_cnpj', existing_type=sa.String(length=18), nullable=True)
        op.alter_column('cadastros', 'cep', existing_type=sa.String(length=9), nullable=True)

    # 3. Estoque.quantidade para Numeric(15, 4)
    if 'estoque' in tables:
        op.alter_column(
            'estoque',
            'quantidade',
            existing_type=sa.Integer(),
            type_=sa.Numeric(15, 4),
            existing_nullable=False,
        )

    # 4. Tabela processos_importacao
    if 'processos_importacao' not in tables:
        op.create_table(
            'processos_importacao',
            sa.Column('id', sa.Integer(), primary_key=True, index=True),
            sa.Column('id_empresa', sa.Integer(), sa.ForeignKey('empresas.id'), nullable=False, index=True),
            sa.Column('id_sequencial', sa.Integer(), nullable=True, index=True),
            sa.Column('numero_processo', sa.String(length=50), nullable=False, index=True),
            sa.Column('modalidade', sa.String(length=40), nullable=False, server_default='DI'),
            sa.Column('status', sa.String(length=30), nullable=False, server_default='rascunho'),
            sa.Column('id_fornecedor', sa.Integer(), nullable=True),
            sa.Column('id_despachante', sa.Integer(), nullable=True),
            sa.Column('id_adquirente_encomendante', sa.Integer(), nullable=True),
            sa.Column('moeda', sa.String(length=3), nullable=False, server_default='USD'),
            sa.Column('taxa_cambio', sa.Numeric(15, 6), nullable=False, server_default='1'),
            sa.Column('criterio_rateio', sa.String(length=20), nullable=False, server_default='valor'),
            sa.Column('numero_di', sa.String(length=50), nullable=True, index=True),
            sa.Column('data_registro', sa.Date(), nullable=True),
            sa.Column('local_desembaraco', sa.String(length=120), nullable=True),
            sa.Column('uf_desembaraco', sa.String(length=2), nullable=True),
            sa.Column('data_desembaraco', sa.Date(), nullable=True),
            sa.Column('via_transporte', sa.String(length=4), nullable=True),
            sa.Column('valor_afrmm', sa.Numeric(15, 2), nullable=False, server_default='0'),
            sa.Column('tipo_intermedio', sa.String(length=2), nullable=True),
            sa.Column('cnpj_terceiro', sa.String(length=18), nullable=True),
            sa.Column('uf_terceiro', sa.String(length=2), nullable=True),
            sa.Column('codigo_exportador', sa.String(length=60), nullable=True),
            sa.Column('valor_frete_intl', sa.Numeric(15, 2), nullable=False, server_default='0'),
            sa.Column('valor_seguro_intl', sa.Numeric(15, 2), nullable=False, server_default='0'),
            sa.Column('valor_siscomex', sa.Numeric(15, 2), nullable=False, server_default='0'),
            sa.Column('valor_capatazia', sa.Numeric(15, 2), nullable=False, server_default='0'),
            sa.Column('valor_despachante', sa.Numeric(15, 2), nullable=False, server_default='0'),
            sa.Column('outras_despesas_aduaneiras', sa.Numeric(15, 2), nullable=False, server_default='0'),
            sa.Column('total_fob_moeda', sa.Numeric(15, 2), nullable=False, server_default='0'),
            sa.Column('total_fob_brl', sa.Numeric(15, 2), nullable=False, server_default='0'),
            sa.Column('total_valor_aduaneiro', sa.Numeric(15, 2), nullable=False, server_default='0'),
            sa.Column('total_ii', sa.Numeric(15, 2), nullable=False, server_default='0'),
            sa.Column('total_ipi', sa.Numeric(15, 2), nullable=False, server_default='0'),
            sa.Column('total_pis', sa.Numeric(15, 2), nullable=False, server_default='0'),
            sa.Column('total_cofins', sa.Numeric(15, 2), nullable=False, server_default='0'),
            sa.Column('total_icms', sa.Numeric(15, 2), nullable=False, server_default='0'),
            sa.Column('total_fcp', sa.Numeric(15, 2), nullable=False, server_default='0'),
            sa.Column('total_outros_nfe', sa.Numeric(15, 2), nullable=False, server_default='0'),
            sa.Column('total_nf', sa.Numeric(15, 2), nullable=False, server_default='0'),
            sa.Column('id_pedido_nfe', sa.Integer(), nullable=True),
            sa.Column('xml_origem', sa.Text(), nullable=True),
            sa.Column('payload_origem', sa.JSON(), nullable=True),
            sa.Column('custo_anterior_snapshot', sa.JSON(), nullable=True),
            sa.Column('estoque_movimentado', sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column('financeiro_gerado', sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column('observacoes', sa.Text(), nullable=True),
            sa.Column('criado_em', sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.Column('atualizado_em', sa.DateTime(timezone=True), nullable=True),
            sa.UniqueConstraint('id_empresa', 'id_sequencial', name='uq_processos_importacao_empresa_sequencial'),
        )
        op.create_index('idx_processos_importacao_empresa_status', 'processos_importacao', ['id_empresa', 'status'])
        op.create_index('idx_processos_importacao_empresa_di', 'processos_importacao', ['id_empresa', 'numero_di'])

    # 5. Tabela processos_importacao_adicoes
    if 'processos_importacao_adicoes' not in tables:
        op.create_table(
            'processos_importacao_adicoes',
            sa.Column('id', sa.Integer(), primary_key=True, index=True),
            sa.Column('id_empresa', sa.Integer(), sa.ForeignKey('empresas.id'), nullable=False, index=True),
            sa.Column('id_sequencial', sa.Integer(), nullable=True, index=True),
            sa.Column('id_processo', sa.Integer(), sa.ForeignKey('processos_importacao.id', ondelete='CASCADE'), nullable=False, index=True),
            sa.Column('n_adicao', sa.Integer(), nullable=False, server_default='1'),
            sa.Column('ncm', sa.String(length=10), nullable=True),
            sa.Column('aliquota_ii', sa.Numeric(8, 4), nullable=False, server_default='0'),
            sa.Column('aliquota_ipi', sa.Numeric(8, 4), nullable=False, server_default='0'),
            sa.Column('aliquota_pis', sa.Numeric(8, 4), nullable=False, server_default='0'),
            sa.Column('aliquota_cofins', sa.Numeric(8, 4), nullable=False, server_default='0'),
            sa.Column('aliquota_icms', sa.Numeric(8, 4), nullable=False, server_default='0'),
            sa.Column('aliquota_fcp', sa.Numeric(8, 4), nullable=False, server_default='0'),
            sa.Column('reducao_bc_icms', sa.Numeric(8, 4), nullable=False, server_default='0'),
            sa.Column('beneficio_fiscal', sa.String(length=100), nullable=True),
            sa.Column('diferimento', sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column('criado_em', sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.Column('atualizado_em', sa.DateTime(timezone=True), nullable=True),
            sa.UniqueConstraint('id_empresa', 'id_sequencial', name='uq_proc_imp_adicoes_empresa_seq'),
        )
        op.create_index('idx_proc_imp_adicoes_proc', 'processos_importacao_adicoes', ['id_empresa', 'id_processo'])

    # 6. Tabela processos_importacao_itens
    if 'processos_importacao_itens' not in tables:
        op.create_table(
            'processos_importacao_itens',
            sa.Column('id', sa.Integer(), primary_key=True, index=True),
            sa.Column('id_empresa', sa.Integer(), sa.ForeignKey('empresas.id'), nullable=False, index=True),
            sa.Column('id_sequencial', sa.Integer(), nullable=True, index=True),
            sa.Column('id_processo', sa.Integer(), sa.ForeignKey('processos_importacao.id', ondelete='CASCADE'), nullable=False, index=True),
            sa.Column('id_adicao', sa.Integer(), sa.ForeignKey('processos_importacao_adicoes.id', ondelete='SET NULL'), nullable=True, index=True),
            sa.Column('id_produto', sa.Integer(), nullable=True, index=True),
            sa.Column('n_adicao', sa.Integer(), nullable=False, server_default='1'),
            sa.Column('n_seq_adic', sa.Integer(), nullable=False, server_default='1'),
            sa.Column('codigo_fabricante', sa.String(length=60), nullable=True),
            sa.Column('descricao', sa.String(length=255), nullable=True),
            sa.Column('ncm', sa.String(length=10), nullable=True),
            sa.Column('unidade', sa.String(length=10), nullable=True),
            sa.Column('quantidade', sa.Numeric(15, 4), nullable=False, server_default='1'),
            sa.Column('peso_liquido', sa.Numeric(15, 4), nullable=False, server_default='0'),
            sa.Column('valor_unitario_moeda', sa.Numeric(15, 6), nullable=False, server_default='0'),
            sa.Column('valor_fob_brl', sa.Numeric(15, 2), nullable=False, server_default='0'),
            sa.Column('valor_aduaneiro_brl', sa.Numeric(15, 2), nullable=False, server_default='0'),
            sa.Column('rateio_frete', sa.Numeric(15, 2), nullable=False, server_default='0'),
            sa.Column('rateio_seguro', sa.Numeric(15, 2), nullable=False, server_default='0'),
            sa.Column('rateio_afrmm', sa.Numeric(15, 2), nullable=False, server_default='0'),
            sa.Column('rateio_siscomex', sa.Numeric(15, 2), nullable=False, server_default='0'),
            sa.Column('rateio_despesas_aduaneiras', sa.Numeric(15, 2), nullable=False, server_default='0'),
            sa.Column('bc_ii', sa.Numeric(15, 2), nullable=False, server_default='0'),
            sa.Column('valor_ii', sa.Numeric(15, 2), nullable=False, server_default='0'),
            sa.Column('valor_iof', sa.Numeric(15, 2), nullable=False, server_default='0'),
            sa.Column('bc_ipi', sa.Numeric(15, 2), nullable=False, server_default='0'),
            sa.Column('valor_ipi', sa.Numeric(15, 2), nullable=False, server_default='0'),
            sa.Column('bc_pis', sa.Numeric(15, 2), nullable=False, server_default='0'),
            sa.Column('valor_pis', sa.Numeric(15, 2), nullable=False, server_default='0'),
            sa.Column('bc_cofins', sa.Numeric(15, 2), nullable=False, server_default='0'),
            sa.Column('valor_cofins', sa.Numeric(15, 2), nullable=False, server_default='0'),
            sa.Column('bc_icms', sa.Numeric(15, 2), nullable=False, server_default='0'),
            sa.Column('valor_icms', sa.Numeric(15, 2), nullable=False, server_default='0'),
            sa.Column('valor_fcp', sa.Numeric(15, 2), nullable=False, server_default='0'),
            sa.Column('aliquota_ii', sa.Numeric(8, 4), nullable=True),
            sa.Column('aliquota_ipi', sa.Numeric(8, 4), nullable=True),
            sa.Column('aliquota_pis', sa.Numeric(8, 4), nullable=True),
            sa.Column('aliquota_cofins', sa.Numeric(8, 4), nullable=True),
            sa.Column('aliquota_icms', sa.Numeric(8, 4), nullable=True),
            sa.Column('aliquota_fcp', sa.Numeric(8, 4), nullable=True),
            sa.Column('reducao_bc_icms', sa.Numeric(8, 4), nullable=True),
            sa.Column('custo_unitario_landed', sa.Numeric(15, 4), nullable=False, server_default='0'),
            sa.Column('custo_anterior_snapshot', sa.Numeric(15, 4), nullable=True),
            sa.Column('cfop', sa.String(length=4), nullable=True, server_default='3102'),
            sa.Column('cst_icms', sa.String(length=4), nullable=True),
            sa.Column('csosn', sa.String(length=4), nullable=True),
            sa.Column('cst_ipi', sa.String(length=4), nullable=True),
            sa.Column('cst_pis_cofins', sa.String(length=4), nullable=True),
            sa.Column('numero_drawback', sa.String(length=20), nullable=True),
            sa.Column('criado_em', sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.Column('atualizado_em', sa.DateTime(timezone=True), nullable=True),
            sa.UniqueConstraint('id_empresa', 'id_sequencial', name='uq_proc_imp_itens_empresa_seq'),
        )
        op.create_index('idx_proc_imp_itens_proc', 'processos_importacao_itens', ['id_empresa', 'id_processo'])


def downgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    tables = inspector.get_table_names()

    if 'processos_importacao_itens' in tables:
        op.drop_table('processos_importacao_itens')
    if 'processos_importacao_adicoes' in tables:
        op.drop_table('processos_importacao_adicoes')
    if 'processos_importacao' in tables:
        op.drop_table('processos_importacao')

    if 'estoque' in tables:
        op.alter_column(
            'estoque',
            'quantidade',
            existing_type=sa.Numeric(15, 4),
            type_=sa.Integer(),
            existing_nullable=False,
        )

    if 'cadastros' in tables:
        cad_cols = {c['name'] for c in inspector.get_columns('cadastros')}
        if 'nome_pais' in cad_cols:
            op.drop_column('cadastros', 'nome_pais')
        if 'codigo_pais' in cad_cols:
            op.drop_column('cadastros', 'codigo_pais')
        if 'id_estrangeiro' in cad_cols:
            op.drop_index('ix_cadastros_id_estrangeiro', table_name='cadastros')
            op.drop_column('cadastros', 'id_estrangeiro')
