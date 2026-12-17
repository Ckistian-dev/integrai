from datetime import date
from decimal import Decimal
import unittest
from unittest.mock import MagicMock, patch

import httpx

# Compatibilidade entre Starlette 0.36 e HTTPX 0.28
_orig_client_init = httpx.Client.__init__


def _compat_client_init(self, *args, app=None, **kwargs):
    return _orig_client_init(self, *args, **kwargs)


httpx.Client.__init__ = _compat_client_init

from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.dependencies import get_current_active_user
from app.core.db import models, schemas
from app.core.db.database import Base, get_db
from app.core.service.importacao_service import ImportacaoService
from app.main import app


def _create_sqlite_session():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_conn, _connection_record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=OFF")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    return SessionLocal()


def _seed_empresa_e_produtos(db, id_empresa: int = 1):
    empresa = models.Empresa(
        id=id_empresa,
        cnpj="12345678000195",
        razao="IMPORTADORA TESTE LTDA",
        cep="01001-000",
        estado=models.EstadoEnum.SP,
        crt=models.EmpresaCRTEnum.lucro_real,
        ambiente_sefaz=models.EmpresaAmbienteSefazEnum.homologacao,
        nfe_numero_sequencial=1,
        nfe_serie=1,
    )
    db.add(empresa)

    fornecedor_ex = models.Cadastro(
        id_empresa=id_empresa,
        id_sequencial=10,
        tipo_pessoa=models.CadastroTipoPessoaEnum.juridica,
        cpf_cnpj=None,
        id_estrangeiro="US-EXP-001",
        nome_razao="ACME EXPORTS INC",
        tipo_cadastro=models.CadastroTipoCadastroEnum.fornecedor,
        estado=models.EstadoEnum.EX,
        codigo_pais="2496",
        nome_pais="ESTADOS UNIDOS",
    )
    db.add(fornecedor_ex)

    despachante = models.Cadastro(
        id_empresa=id_empresa,
        id_sequencial=11,
        tipo_pessoa=models.CadastroTipoPessoaEnum.juridica,
        cpf_cnpj="00000000000000",
        nome_razao="DESPACHANTE ADUANEIRO LTDA",
        tipo_cadastro=models.CadastroTipoCadastroEnum.fornecedor,
        estado=models.EstadoEnum.SP,
    )
    db.add(despachante)

    plano = models.ClassificacaoContabil(
        id_empresa=id_empresa,
        id_sequencial=1,
        grupo="Importação",
        descricao="Custos de Importação",
        tipo="Variável",
        tipo_movimentacao="Saída",
    )
    db.add(plano)

    prod1 = models.Produto(
        id_empresa=id_empresa,
        id_sequencial=101,
        sku="IMP-SKU-101",
        descricao="Componente Eletronico A",
        ncm="84713012",
        custo=Decimal("100.00"),
        preco=Decimal("250.00"),
    )
    prod2 = models.Produto(
        id_empresa=id_empresa,
        id_sequencial=102,
        sku="IMP-SKU-102",
        descricao="Modulo Sensor B",
        ncm="84713012",
        custo=Decimal("50.00"),
        preco=Decimal("150.00"),
    )
    db.add_all([prod1, prod2])

    # Saldo inicial de 10.0000 unidades para prod1 (custo atual = 100.00).
    # prod2 permanece sem saldo (saldo_atual == 0) para testar caso de borda <= 0.
    estoque_inicial = models.Estoque(
        id_empresa=id_empresa,
        id_sequencial=1,
        id_produto=101,
        quantidade=Decimal("10.0000"),
        situacao="Entrada",
        lote="SALDO-INICIAL",
    )
    db.add(estoque_inicial)
    db.commit()
    return empresa, fornecedor_ex, despachante, plano, prod1, prod2


def _criar_processo_padrao(service: ImportacaoService) -> models.ProcessoImportacao:
    payload = schemas.ProcessoImportacaoCreate(
        numero_processo="IMP-2026-0001",
        modalidade=models.ModalidadeImportacaoEnum.DI,
        status=models.StatusProcessoImportacaoEnum.pronto_emissao,
        id_fornecedor=10,
        id_despachante=11,
        moeda="USD",
        taxa_cambio=Decimal("5.0000"),
        criterio_rateio=models.CriterioRateioImportacaoEnum.valor,
        numero_di="2600012345",
        data_registro=date(2026, 3, 10),
        local_desembaraco="SANTOS",
        uf_desembaraco="SP",
        via_transporte="1",
        valor_afrmm=Decimal("100.00"),
        valor_frete_intl=Decimal("500.00"),
        valor_seguro_intl=Decimal("50.00"),
        valor_siscomex=Decimal("154.23"),
        valor_capatazia=Decimal("200.00"),
        valor_despachante=Decimal("800.00"),
        outras_despesas_aduaneiras=Decimal("0.00"),
        adicoes=[
            schemas.ProcessoImportacaoAdicaoCreate(
                n_adicao=1,
                ncm="84713012",
                aliquota_ii=Decimal("10.0000"),
                aliquota_ipi=Decimal("5.0000"),
                aliquota_pis=Decimal("2.1000"),
                aliquota_cofins=Decimal("9.6500"),
                aliquota_icms=Decimal("18.0000"),
            )
        ],
        itens=[
            schemas.ProcessoImportacaoItemCreate(
                n_adicao=1,
                n_seq_adic=1,
                id_produto=101,
                codigo_fabricante="FAB-101",
                descricao="Componente Eletronico A",
                ncm="84713012",
                unidade="UN",
                quantidade=Decimal("10.0000"),
                peso_liquido=Decimal("5.0000"),
                valor_unitario_moeda=Decimal("20.000000"),
            ),
            schemas.ProcessoImportacaoItemCreate(
                n_adicao=1,
                n_seq_adic=2,
                id_produto=102,
                codigo_fabricante="FAB-102",
                descricao="Modulo Sensor B",
                ncm="84713012",
                unidade="UN",
                quantidade=Decimal("5.5000"),
                peso_liquido=Decimal("2.5000"),
                valor_unitario_moeda=Decimal("10.000000"),
            ),
        ],
    )
    return service.criar_processo(payload)


class TestImportacaoService(unittest.TestCase):
    def setUp(self):
        self.db = _create_sqlite_session()
        _seed_empresa_e_produtos(self.db, id_empresa=1)
        self.service = ImportacaoService(self.db, id_empresa=1)

    def tearDown(self):
        self.db.close()
        app.dependency_overrides.clear()

    def test_pos_autorizacao_estoque_custo_medio_ponderado_e_borda_saldo_zero(self):
        proc = _criar_processo_padrao(self.service)
        item1 = next(i for i in proc.itens if i.id_produto == 101)
        item2 = next(i for i in proc.itens if i.id_produto == 102)

        custo_landed_1 = Decimal(str(item1.custo_unitario_landed))
        custo_landed_2 = Decimal(str(item2.custo_unitario_landed))
        # Custo medio esperado prod1: ((10 * 100.00) + (10 * custo_landed_1)) / 20
        esperado_prod1 = (
            (Decimal("10.0000") * Decimal("100.00"))
            + (Decimal("10.0000") * custo_landed_1)
        ) / Decimal("20.0000")

        res = self.service.efetivar_pos_autorizacao(proc.id_sequencial)
        self.assertTrue(res["estoque_movimentado"])
        self.assertTrue(res["financeiro_gerado"])

        self.db.refresh(proc)
        prod1 = self.db.query(models.Produto).filter_by(id_empresa=1, id_sequencial=101).first()
        prod2 = self.db.query(models.Produto).filter_by(id_empresa=1, id_sequencial=102).first()

        self.assertAlmostEqual(float(prod1.custo), float(esperado_prod1), places=2)
        # Borda: prod2 tinha saldo 0 -> assume custo_unitario_landed diretamente
        self.assertAlmostEqual(float(prod2.custo), float(custo_landed_2), places=2)

        # Snapshot salvo para rollback
        self.assertEqual(Decimal(str(item1.custo_anterior_snapshot)), Decimal("100.0000"))
        self.assertEqual(Decimal(str(item2.custo_anterior_snapshot)), Decimal("50.0000"))

        # Estoque criado com Numeric(15, 4) fracionario
        movs = (
            self.db.query(models.Estoque)
            .filter_by(id_empresa=1, lote=f"IMP-{proc.id_sequencial}", situacao="Entrada")
            .all()
        )
        self.assertEqual(len(movs), 2)
        mov_prod2 = next(m for m in movs if m.id_produto == 102)
        self.assertEqual(Decimal(str(mov_prod2.quantidade)), Decimal("5.5000"))

    def test_pos_autorizacao_cria_quatro_titulos_e_auto_cria_receita_e_sefaz(self):
        proc = _criar_processo_padrao(self.service)
        self.service.efetivar_pos_autorizacao(proc.id_sequencial)

        contas = (
            self.db.query(models.Conta)
            .filter(
                models.Conta.id_empresa == 1,
                models.Conta.numero_conta.like(f"IMP-{proc.id_sequencial}-%"),
            )
            .all()
        )
        self.assertEqual(len(contas), 4)
        sufixos = {c.numero_conta.split("-")[-1] for c in contas}
        self.assertEqual(sufixos, {"FOB", "DARF", "GNRE", "DESP"})

        for c in contas:
            self.assertEqual(c.tipo_conta, models.ContaTipoEnum.a_pagar)
            self.assertEqual(c.situacao, models.ContaSituacaoEnum.em_aberto)

        # Verifica auto-criacao de Receita Federal e SEFAZ em Cadastros
        cadastros_nomes = {
            c.nome_razao
            for c in self.db.query(models.Cadastro).filter_by(id_empresa=1).all()
        }
        self.assertIn("Receita Federal do Brasil", cadastros_nomes)
        self.assertIn("SEFAZ Estadual", cadastros_nomes)

    def test_pos_autorizacao_idempotencia_nao_duplica_estoque_nem_contas(self):
        proc = _criar_processo_padrao(self.service)
        self.service.efetivar_pos_autorizacao(proc.id_sequencial)
        self.service.efetivar_pos_autorizacao(proc.id_sequencial)

        movs = (
            self.db.query(models.Estoque)
            .filter_by(id_empresa=1, lote=f"IMP-{proc.id_sequencial}")
            .all()
        )
        contas = (
            self.db.query(models.Conta)
            .filter(
                models.Conta.id_empresa == 1,
                models.Conta.numero_conta.like(f"IMP-{proc.id_sequencial}-%"),
            )
            .all()
        )
        self.assertEqual(len(movs), 2)
        self.assertEqual(len(contas), 4)

    def test_cancelamento_estorna_estoque_restaura_custo_e_cancela_contas(self):
        proc = _criar_processo_padrao(self.service)
        self.service.efetivar_pos_autorizacao(proc.id_sequencial)

        res = self.service.cancelar_processo_importacao(proc.id_sequencial, justificativa="Cancelamento de teste")
        self.assertTrue(res["success"])

        self.db.refresh(proc)
        self.assertEqual(proc.status, models.StatusProcessoImportacaoEnum.cancelado)
        self.assertFalse(proc.estoque_movimentado)
        self.assertFalse(proc.financeiro_gerado)

        prod1 = self.db.query(models.Produto).filter_by(id_empresa=1, id_sequencial=101).first()
        prod2 = self.db.query(models.Produto).filter_by(id_empresa=1, id_sequencial=102).first()
        self.assertEqual(Decimal(str(prod1.custo)), Decimal("100.00"))
        self.assertEqual(Decimal(str(prod2.custo)), Decimal("50.00"))

        estornos = (
            self.db.query(models.Estoque)
            .filter_by(id_empresa=1, lote=f"ESTORNO-IMP-{proc.id_sequencial}", situacao="Saída")
            .all()
        )
        self.assertEqual(len(estornos), 2)

        contas = (
            self.db.query(models.Conta)
            .filter(
                models.Conta.id_empresa == 1,
                models.Conta.numero_conta.like(f"IMP-{proc.id_sequencial}-%"),
            )
            .all()
        )
        self.assertTrue(all(c.situacao == models.ContaSituacaoEnum.cancelado for c in contas))

    def test_cancelamento_bloqueado_quando_ha_titulo_pago(self):
        proc = _criar_processo_padrao(self.service)
        self.service.efetivar_pos_autorizacao(proc.id_sequencial)

        conta_darf = (
            self.db.query(models.Conta)
            .filter_by(id_empresa=1, numero_conta=f"IMP-{proc.id_sequencial}-DARF")
            .first()
        )
        conta_darf.situacao = models.ContaSituacaoEnum.pago
        self.db.commit()

        with self.assertRaises(HTTPException) as ctx:
            self.service.cancelar_processo_importacao(proc.id_sequencial)
        self.assertIn(ctx.exception.status_code, (400, 409))

    def test_emitir_nfe_importacao_vincula_pedido_e_efetiva_pos_autorizacao(self):
        proc = _criar_processo_padrao(self.service)

        with patch("app.core.service.importacao_service.NFeService") as mock_nfe_cls:
            mock_nfe_cls.return_value.emitir_nfe.return_value = {
                "success": True,
                "nfe": {"success": True, "message": "Nota Autorizada!", "chave": "35260312345678000195550010000000011000000010"},
            }
            res = self.service.emitir_nfe_importacao(proc.id_sequencial)

        self.assertTrue(res["nfe"]["success"])
        mock_nfe_cls.return_value.emitir_nfe.assert_called_once()
        self.db.refresh(proc)
        self.assertEqual(proc.status, models.StatusProcessoImportacaoEnum.nfe_emitida)
        self.assertIsNotNone(proc.id_pedido_nfe)
        self.assertTrue(proc.estoque_movimentado)
        self.assertTrue(proc.financeiro_gerado)

        pedido = self.db.query(models.Pedido).filter_by(id_empresa=1, id_sequencial=proc.id_pedido_nfe).first()
        self.assertIsNotNone(pedido)
        self.assertEqual(pedido.tipo_operacao, models.RegraTipoOperacaoEnum.importacao)
        self.assertEqual(pedido.natureza_operacao, 0)

    def test_endpoints_importacoes_crud_e_auxiliares(self):
        mock_user = MagicMock()
        mock_user.id = 1
        mock_user.id_empresa = 1
        mock_user.perfil = "admin"

        app.dependency_overrides[get_current_active_user] = lambda: mock_user
        app.dependency_overrides[get_db] = lambda: self.db
        client = TestClient(app)

        proc = _criar_processo_padrao(self.service)

        res_list = client.get("/api/v1/importacoes")
        self.assertEqual(res_list.status_code, 200)
        self.assertEqual(len(res_list.json()), 1)

        res_get = client.get(f"/api/v1/importacoes/{proc.id_sequencial}")
        self.assertEqual(res_get.status_code, 200)
        self.assertEqual(res_get.json()["numero_processo"], "IMP-2026-0001")

        res_aux = client.get("/api/v1/importacoes/auxiliares/planos-contas")
        self.assertEqual(res_aux.status_code, 200)
        self.assertGreaterEqual(len(res_aux.json()), 1)

        res_recalc = client.post(
            f"/api/v1/importacoes/{proc.id_sequencial}/recalcular",
            json={"taxa_cambio": "5.50"},
        )
        self.assertEqual(res_recalc.status_code, 200)
        self.assertEqual(Decimal(str(res_recalc.json()["taxa_cambio"])), Decimal("5.500000"))

    def test_data_vencimento_string_parse_e_invalida(self):
        proc = _criar_processo_padrao(self.service)
        self.service.efetivar_pos_autorizacao(
            proc.id_sequencial,
            financeiro_params={"data_vencimento": "2026-04-10"},
        )
        conta = (
            self.db.query(models.Conta)
            .filter_by(id_empresa=1, numero_conta=f"IMP-{proc.id_sequencial}-FOB")
            .first()
        )
        self.assertEqual(conta.data_vencimento, date(2026, 4, 10))

        proc2 = self.service.criar_processo(
            schemas.ProcessoImportacaoCreate(
                numero_processo="IMP-2026-BAD-DATE",
                modalidade=models.ModalidadeImportacaoEnum.DI,
                id_fornecedor=10,
                taxa_cambio=Decimal("5.0000"),
                itens=[
                    schemas.ProcessoImportacaoItemCreate(
                        n_adicao=1,
                        n_seq_adic=1,
                        id_produto=102,
                        quantidade=Decimal("1.0000"),
                        valor_unitario_moeda=Decimal("10.000000"),
                    )
                ],
            )
        )
        with self.assertRaises(HTTPException) as ctx:
            self.service.efetivar_pos_autorizacao(
                proc2.id_sequencial,
                financeiro_params={"data_vencimento": "10/04/2026-invalida"},
            )
        self.assertEqual(ctx.exception.status_code, 400)

    def test_guarda_reemissao_nfe_ja_emitida_retorna_409(self):
        proc = _criar_processo_padrao(self.service)
        proc.status = models.StatusProcessoImportacaoEnum.nfe_emitida
        self.db.commit()

        with patch("app.core.service.importacao_service.NFeService") as mock_nfe_cls:
            with self.assertRaises(HTTPException) as ctx:
                self.service.emitir_nfe_importacao(proc.id_sequencial)
            self.assertEqual(ctx.exception.status_code, 409)
            mock_nfe_cls.assert_not_called()

    def test_cancelamento_aborta_quando_sefaz_retorna_success_false(self):
        proc = _criar_processo_padrao(self.service)
        with patch("app.core.service.importacao_service.NFeService") as mock_nfe_cls:
            mock_nfe_cls.return_value.emitir_nfe.return_value = {"success": True}
            self.service.emitir_nfe_importacao(proc.id_sequencial)

        pedido = self.db.query(models.Pedido).filter_by(id_empresa=1, id_sequencial=proc.id_pedido_nfe).first()
        pedido.chave_acesso = "35260312345678000195550010000000011000000010"
        pedido.protocolo_autorizacao = "135260000000001"
        self.db.commit()

        with patch("app.core.service.importacao_service.NFeService") as mock_nfe_cls:
            mock_nfe_cls.return_value.cancelar_nfe.return_value = {
                "success": False,
                "error": "Rejeição SEFAZ: prazo expirado",
            }
            with self.assertRaises(HTTPException) as ctx:
                self.service.cancelar_processo_importacao(proc.id_sequencial, justificativa="Teste falha SEFAZ")
            self.assertEqual(ctx.exception.status_code, 400)

        self.db.refresh(proc)
        self.assertEqual(proc.status, models.StatusProcessoImportacaoEnum.nfe_emitida)
        self.assertTrue(proc.estoque_movimentado)
        self.assertTrue(proc.financeiro_gerado)

    def test_preserva_primeiro_snapshot_custo_quando_dois_itens_mesmo_produto(self):
        proc = self.service.criar_processo(
            schemas.ProcessoImportacaoCreate(
                numero_processo="IMP-2026-DUP-PROD",
                modalidade=models.ModalidadeImportacaoEnum.DI,
                id_fornecedor=10,
                taxa_cambio=Decimal("5.0000"),
                itens=[
                    schemas.ProcessoImportacaoItemCreate(
                        n_adicao=1,
                        n_seq_adic=1,
                        id_produto=101,
                        quantidade=Decimal("2.0000"),
                        valor_unitario_moeda=Decimal("30.000000"),
                    ),
                    schemas.ProcessoImportacaoItemCreate(
                        n_adicao=1,
                        n_seq_adic=2,
                        id_produto=101,
                        quantidade=Decimal("3.0000"),
                        valor_unitario_moeda=Decimal("40.000000"),
                    ),
                ],
            )
        )
        self.service.efetivar_pos_autorizacao(proc.id_sequencial)
        self.db.refresh(proc)
        self.assertEqual(Decimal(proc.custo_anterior_snapshot["101"]), Decimal("100.0000"))
        for it in proc.itens:
            self.assertEqual(Decimal(str(it.custo_anterior_snapshot)), Decimal("100.0000"))

    def test_importar_arquivo_create_update_parity_e_sanitizacao(self):
        from app.core.service.importacao_parser import (
            ParsedImportacaoAdicaoDTO,
            ParsedImportacaoDTO,
            ParsedImportacaoItemDTO,
        )

        long_local = "PORTO DE PARANAGUA TERMINAL DE CONTEINERES AREA ALFANDEGADA SUL " + ("A" * 30)
        self.assertGreater(len(long_local), 60)
        self.assertLessEqual(len(long_local), 120)

        parsed = ParsedImportacaoDTO(
            modalidade="DI",
            numero_documento="  26/0009999-1 \t",
            data_registro=date(2026, 3, 15),
            local_desembaraco=f"  {long_local}\xa0🚀  ",
            uf_desembaraco="PR",
            via_transporte="1",
            moeda="USD",
            taxa_cambio=Decimal("5.1000"),
            adicoes=[
                ParsedImportacaoAdicaoDTO(
                    n_adicao=1,
                    ncm="84713012",
                )
            ],
            itens=[
                ParsedImportacaoItemDTO.model_construct(
                    nAdicao=1,
                    nSeqAdic=1,
                    ncm=None,
                    descricao="  Componente\xa0Importado 🚀  ",
                    quantidade=Decimal("2.0000"),
                    peso_liquido=Decimal("1.0000"),
                    valor_unitario_moeda=Decimal("15.000000"),
                    unidade="   ",
                    codigo_produto="IMP-SKU-101",
                )
            ],
        )

        with patch("app.core.service.importacao_service.parse_di_xml", return_value=parsed):
            proc_created = self.service.importar_arquivo(b"<di/>", nome_arquivo="di.xml")
            self.assertEqual(proc_created.numero_di, "26/0009999-1")
            self.assertEqual(proc_created.local_desembaraco, long_local)
            self.assertEqual(len(proc_created.itens), 1)
            self.assertIsNone(proc_created.itens[0].ncm)
            self.assertEqual(proc_created.itens[0].unidade, "UN")

            proc_updated = self.service.importar_arquivo(
                b"<di/>",
                nome_arquivo="di.xml",
                id_processo=proc_created.id_sequencial,
            )
            self.assertEqual(proc_updated.numero_di, proc_created.numero_di)
            self.assertEqual(proc_updated.local_desembaraco, proc_created.local_desembaraco)
            self.assertEqual(len(proc_updated.itens), 1)
            self.assertIsNone(proc_updated.itens[0].ncm)
            self.assertEqual(proc_updated.itens[0].unidade, "UN")


