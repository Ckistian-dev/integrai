import React, { useCallback, useEffect, useMemo, useState } from 'react';
import Select from 'react-select';
import {
  AlertTriangle,
  CheckCircle2,
  FileCode,
  FileText,
  FileUp,
  Landmark,
  Package,
} from 'lucide-react';
import { toast } from 'react-toastify';
import api from '../../../api/axiosConfig';
import { REACT_SELECT_CUSTOM_STYLES } from '../../../components/ui/InputFields';
import Modal from '../../../components/ui/Modal';
import { parseFastApiErrors } from '../../../utils/fiscalFormHelpers';
import { formatCountLabel, getDefaultRegraLabel } from '../../../utils/importacaoUiHelpers';

const formatBRL = (val) =>
  new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' }).format(Number(val || 0));

const LABEL_CLASS = 'block text-sm font-medium text-gray-700 mb-1.5';
const INPUT_CLASS =
  'w-full h-[38px] px-3 rounded-md border border-gray-300 text-sm text-gray-800 bg-white focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 disabled:bg-gray-100';

const Step5IntegracaoEmissao = ({
  processo,
  fornecedores,
  planosContas,
  regrasTributarias,
  step5Config,
  setStep5Config,
  registerEmitAction,
  onEmitirSuccess,
  onGoToStep,
  isReadOnly,
}) => {
  const [emitting, setEmitting] = useState(false);
  const [emitResult, setEmitResult] = useState(null);
  const [isEmitModalOpen, setIsEmitModalOpen] = useState(false);

  const config = useMemo(
    () => ({
      id_regra_tributaria: step5Config?.id_regra_tributaria ?? '',
      id_classificacao_contabil: step5Config?.id_classificacao_contabil ?? '',
      id_fornecedor_receita: step5Config?.id_fornecedor_receita ?? '',
      id_fornecedor_sefaz: step5Config?.id_fornecedor_sefaz ?? '',
      id_fornecedor_despachante: step5Config?.id_fornecedor_despachante ?? '',
      data_vencimento: step5Config?.data_vencimento ?? '',
    }),
    [step5Config],
  );

  const updateConfigField = (field, value) => {
    setStep5Config?.((prev) => ({ ...(prev || {}), [field]: value }));
  };

  // Ordena regras priorizando Importação / Exterior
  const regrasOrdenadas = useMemo(() => {
    return [...(regrasTributarias || [])].sort((a, b) => {
      const aImp =
        String(a.tipo_operacao || '').toLowerCase().includes('import') ||
        String(a.localizacao_destino || '').toLowerCase() === 'exterior'
          ? 0
          : 1;
      const bImp =
        String(b.tipo_operacao || '').toLowerCase().includes('import') ||
        String(b.localizacao_destino || '').toLowerCase() === 'exterior'
          ? 0
          : 1;
      return aImp - bImp;
    });
  }, [regrasTributarias]);

  const regraOptions = useMemo(() => {
    const defaultOpt = {
      value: '',
      label: getDefaultRegraLabel(processo.modalidade),
    };
    const items = regrasOrdenadas.map((r) => ({
      value: String(r.id_sequencial || r.id),
      label: `${r.nome || r.tipo_operacao} (${r.localizacao_destino || 'Geral'})`,
    }));
    return [defaultOpt, ...items];
  }, [processo.modalidade, regrasOrdenadas]);

  const planoContasOptions = useMemo(() => {
    const defaultOpt = {
      value: '',
      label: 'Padrão automático (importação)',
    };
    const items = (planosContas || []).map((p) => ({
      value: String(p.id_sequencial),
      label: `${p.grupo ? `${p.grupo} - ` : ''}${p.descricao}`,
    }));
    return [defaultOpt, ...items];
  }, [planosContas]);

  const buildFornecedorOptions = useCallback(
    (defaultLabel) => [
      { value: '', label: defaultLabel },
      ...(fornecedores || []).map((f) => ({
        value: String(f.id_sequencial),
        label: f.nome_razao,
      })),
    ],
    [fornecedores],
  );

  const fornecedorReceitaOptions = useMemo(
    () => buildFornecedorOptions('Automático (Receita Federal do Brasil)'),
    [buildFornecedorOptions],
  );
  const fornecedorSefazOptions = useMemo(
    () => buildFornecedorOptions('Automático (SEFAZ Estadual)'),
    [buildFornecedorOptions],
  );
  const fornecedorDespachanteOptions = useMemo(
    () => buildFornecedorOptions('Automático (Despachante aduaneiro)'),
    [buildFornecedorOptions],
  );

  const findOption = (options, rawValue, fallbackPrefix) => {
    const strVal = rawValue === null || rawValue === undefined ? '' : String(rawValue);
    return (
      options.find((opt) => opt.value === strVal) || {
        value: strVal,
        label: `${fallbackPrefix} #${strVal}`,
      }
    );
  };

  // Pré-visualização dos até 4 títulos financeiros gerados na autorização
  const titulosPrevistos = useMemo(() => {
    const valMercadoria = Number(processo.total_fob_brl || 0);
    const valFederal =
      Number(processo.total_ii || 0) +
      Number(processo.total_ipi || 0) +
      Number(processo.total_pis || 0) +
      Number(processo.total_cofins || 0) +
      Number(processo.valor_siscomex || 0) +
      Number(processo.valor_afrmm || 0);
    const valIcms = Number(processo.total_icms || 0) + Number(processo.total_fcp || 0);
    const valDesp =
      Number(processo.valor_despachante || 0) +
      Number(processo.valor_capatazia || 0) +
      Number(processo.outras_despesas_aduaneiras || 0);

    return [
      {
        titulo: '1. Mercadoria (fornecedor EX)',
        valor: valMercadoria,
        detalhe: 'Valor FOB convertido em R$',
      },
      {
        titulo: '2. DARF federal (Receita Federal)',
        valor: valFederal,
        detalhe: 'II + IPI + PIS + COFINS + Siscomex + AFRMM',
      },
      {
        titulo: '3. GNRE / ICMS estadual (SEFAZ)',
        valor: valIcms,
        detalhe: 'ICMS + FCP importação',
      },
      {
        titulo: '4. Despachante / outras despesas',
        valor: valDesp,
        detalhe: 'Despachante + capatazia + outras despesas aduaneiras',
      },
    ];
  }, [processo]);

  const titulosAGerarCount = useMemo(
    () => titulosPrevistos.filter((t) => Number(t.valor || 0) > 0).length,
    [titulosPrevistos],
  );

  const handleOpenEmitModal = useCallback(() => {
    if (!processo.id_sequencial) {
      toast.error('Salve o processo antes de emitir a NF-e.');
      return;
    }
    if (!processo.itens || processo.itens.length === 0) {
      toast.error('O processo não possui itens para emissão.');
      return;
    }
    setIsEmitModalOpen(true);
  }, [processo.id_sequencial, processo.itens]);

  useEffect(() => {
    if (!registerEmitAction) return undefined;
    if (isReadOnly) {
      registerEmitAction(null);
      return undefined;
    }
    return registerEmitAction({
      handler: handleOpenEmitModal,
      emitting,
    });
  }, [registerEmitAction, isReadOnly, emitting, handleOpenEmitModal]);

  const handleConfirmEmitirNFe = async () => {
    if (!processo.id_sequencial || emitting) return;
    setEmitting(true);
    try {
      const payload = {
        id_regra_tributaria: config.id_regra_tributaria ? Number(config.id_regra_tributaria) : null,
        id_classificacao_contabil: config.id_classificacao_contabil
          ? Number(config.id_classificacao_contabil)
          : null,
        id_fornecedor_receita: config.id_fornecedor_receita ? Number(config.id_fornecedor_receita) : null,
        id_fornecedor_sefaz: config.id_fornecedor_sefaz ? Number(config.id_fornecedor_sefaz) : null,
        id_fornecedor_despachante: config.id_fornecedor_despachante
          ? Number(config.id_fornecedor_despachante)
          : null,
        data_vencimento: config.data_vencimento || null,
      };
      const res = await api.post(`/importacoes/${processo.id_sequencial}/emitir-nfe`, payload);
      setEmitResult(res.data);
      setIsEmitModalOpen(false);
      if (res.data?.nfe?.success !== false) {
        await onEmitirSuccess?.(res.data);
      }
      if (res.data?.nfe?.success) {
        toast.success('NF-e de importação autorizada. Estoque e contas a pagar atualizados.');
      } else {
        toast.warning(res.data?.nfe?.message || 'NF-e enviada; verifique o retorno da SEFAZ.');
      }
    } catch (err) {
      toast.error(parseFastApiErrors(err.response?.data?.detail).summary || 'Erro ao emitir NF-e de importação.');
    } finally {
      setEmitting(false);
    }
  };

  const handleDownloadDanfe = async () => {
    if (!processo.id_pedido_nfe) return;
    try {
      const res = await api.get(`/nfe/danfe/${processo.id_pedido_nfe}?tipo=completa`, {
        responseType: 'blob',
      });
      const blob = new Blob([res.data], { type: 'application/pdf' });
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `DANFE_Importacao_${processo.numero_processo || processo.id_sequencial}.pdf`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
      toast.success('DANFE baixada com sucesso.');
    } catch (err) {
      toast.error(parseFastApiErrors(err.response?.data?.detail).summary || 'Erro ao baixar DANFE.');
    }
  };

  const handleDownloadXml = async () => {
    if (!processo.id_pedido_nfe) return;
    try {
      const res = await api.get(`/generic/pedidos/${processo.id_pedido_nfe}`);
      const xml = res.data?.xml_autorizado;
      if (!xml) {
        toast.warning('XML autorizado não disponível para este pedido.');
        return;
      }
      const blob = new Blob([xml], { type: 'application/xml;charset=utf-8' });
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `NFe_Importacao_${res.data?.chave_nfe || processo.numero_processo}.xml`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
      toast.success('XML autorizado baixado.');
    } catch (err) {
      toast.error(parseFastApiErrors(err.response?.data?.detail).summary || 'Erro ao baixar XML.');
    }
  };

  const isEmitida = processo.status === 'nfe_emitida';
  const totalNfe = Number(processo.total_nf ?? processo.valor_total_nf_estimado ?? 0);
  const itensCount = (processo.itens || []).length;

  if (!processo.id_sequencial) {
    return (
      <div className="py-10 px-6 text-center max-w-lg mx-auto">
        <div className="w-12 h-12 rounded-full bg-gray-100 text-gray-500 flex items-center justify-center mx-auto mb-3">
          <FileUp className="w-6 h-6" />
        </div>
        <h2 className="text-base font-semibold text-gray-800">
          Nenhum rascunho salvo para emissão
        </h2>
        <p className="text-sm text-gray-500 mt-1.5">
          Salve o rascunho do processo antes de configurar a integração financeira e emitir a NF-e.
        </p>
        {onGoToStep && (
          <div className="mt-5">
            <button
              type="button"
              onClick={() => onGoToStep(1)}
              className="inline-flex items-center gap-2 px-4 py-2 text-sm font-medium text-white bg-teal-600 hover:bg-teal-700 rounded-lg transition-colors"
            >
              Ir para 1. Origem e capa
            </button>
          </div>
        )}
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Banner de sucesso quando já emitida */}
      {isEmitida && (
        <div className="bg-emerald-50 border border-emerald-300 rounded-xl p-5 flex flex-col md:flex-row md:items-center md:justify-between gap-4">
          <div className="flex items-start gap-3">
            <CheckCircle2 className="w-6 h-6 text-emerald-600 flex-shrink-0 mt-0.5" />
            <div>
              <h3 className="text-base font-bold text-emerald-900">
                NF-e de importação emitida e integrada
              </h3>
              <p className="text-xs text-emerald-800 mt-1">
                Pedido NF-e #{processo.id_pedido_nfe || '-'} • Total da NF-e:{' '}
                <strong className="tabular-nums">{formatBRL(totalNfe)}</strong>
              </p>
              <div className="flex flex-wrap gap-3 mt-2 text-xs text-emerald-800">
                <span className="inline-flex items-center gap-1">
                  <Package className="w-3.5 h-3.5" />
                  Estoque:{' '}
                  {processo.estoque_movimentado
                    ? 'Movimentado (custo médio atualizado)'
                    : 'Pendente'}
                </span>
                <span className="inline-flex items-center gap-1">
                  <Landmark className="w-3.5 h-3.5" />
                  Contas a pagar:{' '}
                  {processo.financeiro_gerado
                    ? 'Títulos gerados no contas a pagar'
                    : 'Pendente'}
                </span>
              </div>
            </div>
          </div>

          {processo.id_pedido_nfe && (
            <div className="flex items-center gap-2.5">
              <button
                type="button"
                onClick={handleDownloadDanfe}
                className="inline-flex items-center gap-1.5 px-4 py-2 text-sm font-semibold text-white bg-blue-600 rounded-lg hover:bg-blue-700 shadow-sm"
              >
                <FileText className="w-4 h-4" />
                Baixar DANFE (PDF)
              </button>
              <button
                type="button"
                onClick={handleDownloadXml}
                className="inline-flex items-center gap-1.5 px-4 py-2 text-sm font-semibold text-emerald-800 bg-white border border-emerald-400 rounded-lg hover:bg-emerald-100"
              >
                <FileCode className="w-4 h-4" />
                Baixar XML
              </button>
            </div>
          )}
        </div>
      )}

      {/* Pré-visualização dos títulos no contas a pagar */}
      <div>
        <h2 className="text-sm font-bold text-gray-900 uppercase tracking-wide mb-3">
          1. Previsão de títulos no contas a pagar
        </h2>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
          {titulosPrevistos.map((t) => (
            <div key={t.titulo} className="border border-gray-200 rounded-lg p-3.5 bg-gray-50/70">
              <div className="text-xs font-semibold text-gray-700">{t.titulo}</div>
              <div className="text-base font-bold text-gray-900 tabular-nums mt-1">
                {formatBRL(t.valor)}
              </div>
              <div className="text-[11px] text-gray-500 mt-0.5">{t.detalhe}</div>
            </div>
          ))}
        </div>
      </div>

      {/* Configuração fiscal e financeira para emissão */}
      {!isReadOnly && (
        <div className="pt-4 border-t border-gray-200">
          <h2 className="text-sm font-bold text-gray-900 uppercase tracking-wide mb-3">
            2. Parâmetros de emissão e integração financeira
          </h2>
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            <div>
              <label htmlFor="step5-regra-tributaria" className={LABEL_CLASS}>
                Regra tributária (opcional)
              </label>
              <Select
                inputId="step5-regra-tributaria"
                isDisabled={isReadOnly || emitting}
                isSearchable
                options={regraOptions}
                value={findOption(regraOptions, config.id_regra_tributaria, 'Regra')}
                onChange={(opt) => updateConfigField('id_regra_tributaria', opt ? opt.value : '')}
                noOptionsMessage={() => 'Nenhuma regra encontrada'}
                menuPortalTarget={typeof document !== 'undefined' ? document.body : null}
                styles={REACT_SELECT_CUSTOM_STYLES()}
              />
            </div>

            <div>
              <label htmlFor="step5-classificacao-contabil" className={LABEL_CLASS}>
                Classificação contábil (plano de contas)
              </label>
              <Select
                inputId="step5-classificacao-contabil"
                isDisabled={isReadOnly || emitting}
                isSearchable
                options={planoContasOptions}
                value={findOption(planoContasOptions, config.id_classificacao_contabil, 'Plano')}
                onChange={(opt) => updateConfigField('id_classificacao_contabil', opt ? opt.value : '')}
                noOptionsMessage={() => 'Nenhuma classificação encontrada'}
                menuPortalTarget={typeof document !== 'undefined' ? document.body : null}
                styles={REACT_SELECT_CUSTOM_STYLES()}
              />
            </div>

            <div>
              <label htmlFor="step5-data-vencimento" className={LABEL_CLASS}>
                Vencimento base dos títulos
              </label>
              <input
                id="step5-data-vencimento"
                type="date"
                disabled={isReadOnly || emitting}
                value={config.data_vencimento}
                onChange={(e) => updateConfigField('data_vencimento', e.target.value)}
                className={INPUT_CLASS}
              />
            </div>

            <div>
              <label htmlFor="step5-fornecedor-receita" className={LABEL_CLASS}>
                Favorecido: Receita Federal (tributos federais)
              </label>
              <Select
                inputId="step5-fornecedor-receita"
                isDisabled={isReadOnly || emitting}
                isSearchable
                options={fornecedorReceitaOptions}
                value={findOption(fornecedorReceitaOptions, config.id_fornecedor_receita, 'Fornecedor')}
                onChange={(opt) => updateConfigField('id_fornecedor_receita', opt ? opt.value : '')}
                noOptionsMessage={() => 'Nenhum fornecedor encontrado'}
                menuPortalTarget={typeof document !== 'undefined' ? document.body : null}
                styles={REACT_SELECT_CUSTOM_STYLES()}
              />
            </div>

            <div>
              <label htmlFor="step5-fornecedor-sefaz" className={LABEL_CLASS}>
                Favorecido: SEFAZ estadual (ICMS)
              </label>
              <Select
                inputId="step5-fornecedor-sefaz"
                isDisabled={isReadOnly || emitting}
                isSearchable
                options={fornecedorSefazOptions}
                value={findOption(fornecedorSefazOptions, config.id_fornecedor_sefaz, 'Fornecedor')}
                onChange={(opt) => updateConfigField('id_fornecedor_sefaz', opt ? opt.value : '')}
                noOptionsMessage={() => 'Nenhum fornecedor encontrado'}
                menuPortalTarget={typeof document !== 'undefined' ? document.body : null}
                styles={REACT_SELECT_CUSTOM_STYLES()}
              />
            </div>

            <div>
              <label htmlFor="step5-fornecedor-despachante" className={LABEL_CLASS}>
                Favorecido: despachante / despesas
              </label>
              <Select
                inputId="step5-fornecedor-despachante"
                isDisabled={isReadOnly || emitting}
                isSearchable
                options={fornecedorDespachanteOptions}
                value={findOption(fornecedorDespachanteOptions, config.id_fornecedor_despachante, 'Fornecedor')}
                onChange={(opt) => updateConfigField('id_fornecedor_despachante', opt ? opt.value : '')}
                noOptionsMessage={() => 'Nenhum fornecedor encontrado'}
                menuPortalTarget={typeof document !== 'undefined' ? document.body : null}
                styles={REACT_SELECT_CUSTOM_STYLES()}
              />
            </div>
          </div>
        </div>
      )}

      {/* Retorno detalhado se houve tentativa recente não autorizada */}
      {emitResult?.nfe && !emitResult.nfe.success && (
        <div className="bg-amber-50 border border-amber-300 rounded-lg p-3.5 text-xs text-amber-900 flex items-start gap-2">
          <AlertTriangle className="w-4 h-4 flex-shrink-0 mt-0.5" />
          <div>
            <strong>Retorno SEFAZ:</strong> {emitResult.nfe.message || JSON.stringify(emitResult.nfe)}
          </div>
        </div>
      )}

      <Modal
        isOpen={isEmitModalOpen}
        onClose={() => {
          if (!emitting) setIsEmitModalOpen(false);
        }}
        onConfirm={handleConfirmEmitirNFe}
        title="Confirmar emissão da NF-e de importação?"
        confirmText={emitting ? 'Emitindo NF-e...' : 'Confirmar e emitir NF-e'}
        cancelText="Cancelar"
        variant="info"
        isLoading={emitting}
      >
        <div className="space-y-3 text-sm text-gray-600">
          <p>
            Ao confirmar, a NF-e de importação será transmitida à SEFAZ com atualização de estoque e geração dos títulos no contas a pagar.
          </p>
          <div className="bg-gray-50 border border-gray-200 rounded-lg p-3 space-y-1.5 text-xs">
            <div className="flex justify-between gap-4">
              <span className="text-gray-500">Processo</span>
              <span className="font-semibold text-gray-800">{processo.numero_processo}</span>
            </div>
            <div className="flex justify-between gap-4">
              <span className="text-gray-500">Total da NF-e</span>
              <span className="font-semibold text-teal-700 tabular-nums">{formatBRL(totalNfe)}</span>
            </div>
            <div className="flex justify-between gap-4">
              <span className="text-gray-500">Quantidade de itens</span>
              <span className="font-semibold text-gray-800">
                {formatCountLabel(itensCount, 'item', 'itens')}
              </span>
            </div>
            <div className="flex justify-between gap-4">
              <span className="text-gray-500">Títulos no contas a pagar</span>
              <span className="font-semibold text-gray-800">
                {formatCountLabel(titulosAGerarCount, 'título', 'títulos')}
              </span>
            </div>
          </div>
        </div>
      </Modal>
    </div>
  );
};

export default Step5IntegracaoEmissao;
