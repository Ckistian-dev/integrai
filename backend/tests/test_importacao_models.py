from decimal import Decimal
import unittest
from pydantic import ValidationError

from app.core.db import models, schemas


class TestImportacaoModelsAndSchemas(unittest.TestCase):
    def test_cadastro_create_ex_allows_null_cpf_cnpj_and_cep(self):
        """CadastroCreate com estado='EX' aceita cpf_cnpj=None e cep=None quando codigo_pais != '1058'."""
        cad = schemas.CadastroCreate(
            tipo_pessoa=models.CadastroTipoPessoaEnum.juridica,
            cpf_cnpj=None,
            nome_razao="ACME EXPORTS INC",
            tipo_cadastro=models.CadastroTipoCadastroEnum.fornecedor,
            cep=None,
            estado=models.EstadoEnum.EX,
            cidade="MIAMI",
            logradouro="100 BRICKELL AVE",
            numero="S/N",
            id_estrangeiro="US-99887766",
            codigo_pais="2496",
            nome_pais="ESTADOS UNIDOS",
        )
        self.assertEqual(cad.estado, models.EstadoEnum.EX)
        self.assertIsNone(cad.cpf_cnpj)
        self.assertIsNone(cad.cep)
        self.assertEqual(cad.codigo_pais, "2496")
        self.assertEqual(cad.nome_pais, "ESTADOS UNIDOS")
        self.assertEqual(cad.id_estrangeiro, "US-99887766")

    def test_cadastro_create_ex_rejects_brazil_country_code_1058(self):
        """CadastroCreate com estado='EX' deve rejeitar codigo_pais='1058' (Brasil) ou ausente."""
        with self.assertRaises(ValidationError):
            schemas.CadastroCreate(
                tipo_pessoa=models.CadastroTipoPessoaEnum.juridica,
                cpf_cnpj=None,
                nome_razao="FAKE EXPORTER",
                tipo_cadastro=models.CadastroTipoCadastroEnum.fornecedor,
                cep=None,
                estado=models.EstadoEnum.EX,
                codigo_pais="1058",
                nome_pais="BRASIL",
            )

        with self.assertRaises(ValidationError):
            schemas.CadastroCreate(
                tipo_pessoa=models.CadastroTipoPessoaEnum.juridica,
                cpf_cnpj=None,
                nome_razao="NO COUNTRY EXPORTER",
                tipo_cadastro=models.CadastroTipoCadastroEnum.fornecedor,
                cep=None,
                estado=models.EstadoEnum.EX,
                codigo_pais=None,
            )

    def test_cadastro_create_national_requires_cpf_cnpj_and_valid_cep(self):
        """CadastroCreate nacional (ex: SP) continua exigindo cpf_cnpj e CEP de 8 dígitos."""
        with self.assertRaises(ValidationError):
            schemas.CadastroCreate(
                tipo_pessoa=models.CadastroTipoPessoaEnum.juridica,
                cpf_cnpj=None,
                nome_razao="EMPRESA NACIONAL LTDA",
                tipo_cadastro=models.CadastroTipoCadastroEnum.fornecedor,
                cep="01001000",
                estado=models.EstadoEnum.SP,
            )

        with self.assertRaises(ValidationError):
            schemas.CadastroCreate(
                tipo_pessoa=models.CadastroTipoPessoaEnum.juridica,
                cpf_cnpj="00000000000000",
                nome_razao="EMPRESA NACIONAL LTDA",
                tipo_cadastro=models.CadastroTipoCadastroEnum.fornecedor,
                cep="123",
                estado=models.EstadoEnum.SP,
            )

    def test_importacao_enums_available(self):
        """Verifica RegraTipoOperacaoEnum.importacao e novos enums de importação."""
        self.assertEqual(models.RegraTipoOperacaoEnum.importacao.value, "Importação")
        self.assertEqual(models.ModalidadeImportacaoEnum.DI.value, "DI")
        self.assertEqual(models.ModalidadeImportacaoEnum.DUIMP.value, "DUIMP")
        self.assertEqual(models.ModalidadeImportacaoEnum.SIMPLIFICADA_COURIER.value, "SIMPLIFICADA_COURIER")
        self.assertEqual(models.ModalidadeImportacaoEnum.CONTA_ORDEM_ENCOMENDA.value, "CONTA_ORDEM_ENCOMENDA")

        self.assertEqual(models.StatusProcessoImportacaoEnum.rascunho.value, "rascunho")
        self.assertEqual(models.StatusProcessoImportacaoEnum.conferencia.value, "conferencia")
        self.assertEqual(models.StatusProcessoImportacaoEnum.pronto_emissao.value, "pronto_emissao")
        self.assertEqual(models.StatusProcessoImportacaoEnum.nfe_emitida.value, "nfe_emitida")
        self.assertEqual(models.StatusProcessoImportacaoEnum.cancelado.value, "cancelado")

        self.assertEqual(models.CriterioRateioImportacaoEnum.valor.value, "valor")
        self.assertEqual(models.CriterioRateioImportacaoEnum.peso.value, "peso")
        self.assertEqual(models.CriterioRateioImportacaoEnum.quantidade.value, "quantidade")

    def test_processo_importacao_models_and_decimal_estoque(self):
        """Instanciação de ProcessoImportacao, Adicao, Item e Estoque com quantidade Decimal."""
        proc = models.ProcessoImportacao(
            id_empresa=1,
            id_sequencial=10,
            numero_processo="IMP-2026-0001",
            modalidade=models.ModalidadeImportacaoEnum.DI,
            status=models.StatusProcessoImportacaoEnum.rascunho,
            moeda="USD",
            taxa_cambio=Decimal("5.5000"),
            criterio_rateio=models.CriterioRateioImportacaoEnum.valor,
            estoque_movimentado=False,
            financeiro_gerado=False,
        )
        self.assertEqual(proc.numero_processo, "IMP-2026-0001")
        self.assertFalse(proc.estoque_movimentado)
        self.assertFalse(proc.financeiro_gerado)
        self.assertTrue(hasattr(proc, "custo_anterior_snapshot"))

        adicao = models.ProcessoImportacaoAdicao(
            id_empresa=1,
            id_sequencial=1,
            n_adicao=1,
            ncm="84713012",
            aliquota_ii=Decimal("16.0000"),
            aliquota_ipi=Decimal("15.0000"),
            aliquota_pis=Decimal("2.1000"),
            aliquota_cofins=Decimal("9.6500"),
            aliquota_icms=Decimal("18.0000"),
        )
        self.assertEqual(adicao.n_adicao, 1)
        self.assertEqual(adicao.ncm, "84713012")

        item = models.ProcessoImportacaoItem(
            id_empresa=1,
            id_sequencial=1,
            n_seq_adic=1,
            quantidade=Decimal("12.5000"),
            peso_liquido=Decimal("25.1250"),
            valor_unitario_moeda=Decimal("100.0000"),
            custo_anterior_snapshot=Decimal("420.1234"),
        )
        self.assertEqual(item.quantidade, Decimal("12.5000"))
        self.assertEqual(item.custo_anterior_snapshot, Decimal("420.1234"))

        estoque = models.Estoque(
            id_empresa=1,
            id_produto=5,
            quantidade=Decimal("12.5000"),
            situacao="Entrada",
        )
        self.assertEqual(estoque.quantidade, Decimal("12.5000"))

        estoque_schema = schemas.EstoqueCreate(
            id_produto=5,
            quantidade=Decimal("12.5000"),
        )
        self.assertEqual(estoque_schema.quantidade, Decimal("12.5000"))

    def test_processo_importacao_pydantic_schemas(self):
        """Valida schemas Create, Update e Read de ProcessoImportacao."""
        create_schema = schemas.ProcessoImportacaoCreate(
            numero_processo="IMP-2026-0002",
            modalidade=models.ModalidadeImportacaoEnum.DUIMP,
            moeda="EUR",
            taxa_cambio=Decimal("6.1200"),
            adicoes=[
                schemas.ProcessoImportacaoAdicaoCreate(
                    n_adicao=1,
                    ncm="85044090",
                    aliquota_ii=Decimal("14.00"),
                )
            ],
            itens=[
                schemas.ProcessoImportacaoItemCreate(
                    n_seq_adic=1,
                    quantidade=Decimal("3.2500"),
                    valor_unitario_moeda=Decimal("200.0000"),
                )
            ],
        )
        self.assertEqual(create_schema.modalidade, models.ModalidadeImportacaoEnum.DUIMP)
        self.assertEqual(len(create_schema.adicoes), 1)
        self.assertEqual(len(create_schema.itens), 1)

        update_schema = schemas.ProcessoImportacaoUpdate(
            status=models.StatusProcessoImportacaoEnum.conferencia,
            criterio_rateio=models.CriterioRateioImportacaoEnum.peso,
        )
        self.assertEqual(update_schema.status, models.StatusProcessoImportacaoEnum.conferencia)
        self.assertTrue(hasattr(schemas, "ProcessoImportacao"))
