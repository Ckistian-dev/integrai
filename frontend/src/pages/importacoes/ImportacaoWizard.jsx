import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate, useOutletContext, useParams } from 'react-router-dom';
import {
  ArrowLeft,
  ArrowRight,
  Check,
  FileCheck2,
  FileUp,
  Loader2,
  Lock,
  Save,
} from 'lucide-react';
import { toast } from 'react-toastify';
import api from '../../api/axiosConfig';
import { Breadcrumb } from '../../components/layout/breadcrumbUtils';
import LoadingSpinner from '../../components/ui/LoadingSpinner';
import Modal from '../../components/ui/Modal';
import { isValidCnpj } from '../../utils/validators';
import { sanitizeImportacaoPayload, parseFastApiErrors } from '../../utils/fiscalFormHelpers';
import {
  createWizardSnapshot,
  ensureClientKeys,
  getImportacaoStepCompletion,
  isProcessoDirty,
} from '../../utils/importacaoUiHelpers';
import Step1OrigemCapa from './steps/Step1OrigemCapa';
import Step2AduanaDespesas from './steps/Step2AduanaDespesas';
import Step3AdicoesItens from './steps/Step3AdicoesItens';
import Step4SimulacaoCustos from './steps/Step4SimulacaoCustos';
import Step5IntegracaoEmissao from './steps/Step5IntegracaoEmissao';

const STEPS = [
  { id: 1, title: '1. Origem e capa' },
  { id: 2, title: '2. Aduana e despesas' },
  { id: 3, title: '3. Adições e itens' },
  { id: 4, title: '4. Simulação e custos' },
  { id: 5, title: '5. Integração e emissão' },
];

const STATUS_META = {
  rascunho: {
    label: 'Rascunho',
    className: 'bg-white text-gray-700 border-gray-300',
  },
  conferencia: {
    label: 'Em conferência',
    className: 'bg-amber-50 text-amber-800 border-amber-300',
  },
  pronto_emissao: {
    label: 'Pronto para emissão',
    className: 'bg-blue-50 text-blue-800 border-blue-300',
  },
  nfe_emitida: {
    label: 'NF-e emitida',
    className: 'bg-emerald-50 text-emerald-800 border-emerald-300',
  },
  cancelado: {
    label: 'Cancelado',
    className: 'bg-red-50 text-red-700 border-red-300',
  },
};

const createInitialProcesso = () => ({
  numero_processo: `IMP-${new Date().getFullYear()}-${String(Math.floor(1000 + Math.random() * 9000))}`,
  modalidade: 'DI',
  status: 'rascunho',
  id_fornecedor: null,
  id_despachante: null,
  id_adquirente_encomendante: null,
  moeda: 'USD',
  taxa_cambio: '5.0000',
  criterio_rateio: 'valor',
  numero_di: '',
  data_registro: '',
  local_desembaraco: '',
  uf_desembaraco: 'SP',
  data_desembaraco: '',
  via_transporte: '1',
  valor_afrmm: '0',
  tipo_intermedio: '1',
  cnpj_terceiro: '',
  uf_terceiro: '',
  codigo_exportador: '',
  valor_frete_intl: '0',
  valor_seguro_intl: '0',
  valor_siscomex: '0',
  valor_capatazia: '0',
  valor_despachante: '0',
  outras_despesas_aduaneiras: '0',
  observacoes: '',
  adicoes: [],
  itens: [],
});

const getDefaultVencimento = () => new Date(Date.now() + 30 * 86400000).toISOString().slice(0, 10);

const createInitialStep5Config = (proc = null) => ({
  id_regra_tributaria: proc?.id_regra_tributaria ? String(proc.id_regra_tributaria) : '',
  id_classificacao_contabil: proc?.id_classificacao_contabil ? String(proc.id_classificacao_contabil) : '',
  id_fornecedor_receita: proc?.id_fornecedor_receita ? String(proc.id_fornecedor_receita) : '',
  id_fornecedor_sefaz: proc?.id_fornecedor_sefaz ? String(proc.id_fornecedor_sefaz) : '',
  id_fornecedor_despachante: proc?.id_fornecedor_despachante
    ? String(proc.id_fornecedor_despachante)
    : proc?.id_despachante
    ? String(proc.id_despachante)
    : '',
  data_vencimento: proc?.data_vencimento || getDefaultVencimento(),
});

const normalizeProcesso = (data) => {
  const base = data && typeof data === 'object' ? data : {};
  return {
    ...base,
    adicoes: ensureClientKeys(base.adicoes || [], 'adic'),
    itens: ensureClientKeys(base.itens || [], 'item'),
  };
};

const formatBRL = (val) =>
  new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' }).format(Number(val || 0));

const ImportacaoWizard = () => {
  const { id } = useParams();
  const navigate = useNavigate();
  const outletContext = useOutletContext();
  const setPageHeader = outletContext?.setPageHeader;
  const isNew = !id || id === 'new';

  const [currentStep, setCurrentStep] = useState(1);
  const [processo, setProcesso] = useState(() => normalizeProcesso(createInitialProcesso()));
  const [step5Config, setStep5Config] = useState(() => createInitialStep5Config());
  const [savedSnapshot, setSavedSnapshot] = useState(() =>
    createWizardSnapshot(normalizeProcesso(createInitialProcesso()), {}),
  );
  const [savedStep5Snapshot, setSavedStep5Snapshot] = useState(() =>
    createWizardSnapshot({}, createInitialStep5Config()),
  );
  const [loading, setLoading] = useState(!isNew);
  const [saving, setSaving] = useState(false);
  const [isExitModalOpen, setIsExitModalOpen] = useState(false);

  // Registro imperativo do botão de emissão da Etapa 5
  const emitHandlerRef = useRef(null);
  const [hasEmitAction, setHasEmitAction] = useState(false);
  const [emittingNfe, setEmittingNfe] = useState(false);
  const [emitPending, setEmitPending] = useState(false);
  const skipNextLoadIdRef = useRef(null);

  // Dados auxiliares compartilhados entre os steps
  const [fornecedores, setFornecedores] = useState([]);
  const [planosContas, setPlanosContas] = useState([]);
  const [produtos, setProdutos] = useState([]);
  const [regrasTributarias, setRegrasTributarias] = useState([]);

  const loadAuxiliares = useCallback(async () => {
    try {
      const [fornRes, planosRes, prodRes, tribRes] = await Promise.all([
        api.get('/importacoes/auxiliares/fornecedores'),
        api.get('/importacoes/auxiliares/planos-contas'),
        api.get('/generic/produtos', { params: { limit: 500 } }),
        api.get('/generic/tributacoes', { params: { limit: 200 } }),
      ]);
      setFornecedores(Array.isArray(fornRes.data) ? fornRes.data : []);
      setPlanosContas(Array.isArray(planosRes.data) ? planosRes.data : []);
      setProdutos(Array.isArray(prodRes.data?.items) ? prodRes.data.items : []);
      setRegrasTributarias(Array.isArray(tribRes.data?.items) ? tribRes.data.items : []);
    } catch {
      toast.error('Erro ao carregar cadastros auxiliares.');
    }
  }, []);

  const loadProcesso = useCallback(
    async (targetId) => {
      setLoading(true);
      try {
        const res = await api.get(`/importacoes/${targetId}`);
        const normalized = normalizeProcesso(res.data);
        const initialS5 = createInitialStep5Config(normalized);
        setProcesso(normalized);
        setStep5Config(initialS5);
        setSavedSnapshot(createWizardSnapshot(normalized, {}));
        setSavedStep5Snapshot(createWizardSnapshot({}, initialS5));
      } catch (err) {
        toast.error(err.response?.data?.detail || 'Processo de importação não encontrado.');
        navigate('/importacoes');
      } finally {
        setLoading(false);
      }
    },
    [navigate],
  );

  useEffect(() => {
    loadAuxiliares();
  }, [loadAuxiliares]);

  useEffect(() => {
    if (!isNew) {
      if (skipNextLoadIdRef.current === String(id)) {
        skipNextLoadIdRef.current = null;
        return;
      }
      loadProcesso(id);
    } else {
      const initialProc = normalizeProcesso(createInitialProcesso());
      const initialS5 = createInitialStep5Config(initialProc);
      setCurrentStep(1);
      setProcesso(initialProc);
      setStep5Config(initialS5);
      setSavedSnapshot(createWizardSnapshot(initialProc, {}));
      setSavedStep5Snapshot(createWizardSnapshot({}, initialS5));
      setLoading(false);
    }
  }, [id, isNew, loadProcesso]);

  const isReadOnly = processo.status === 'nfe_emitida' || processo.status === 'cancelado';
  const isProcessoSavedDirty = useMemo(
    () => isProcessoDirty(processo, {}, savedSnapshot),
    [processo, savedSnapshot],
  );
  const hasStep5Changes = useMemo(() => {
    if (isReadOnly) return false;
    return createWizardSnapshot({}, step5Config) !== savedStep5Snapshot;
  }, [isReadOnly, step5Config, savedStep5Snapshot]);
  const hasUnsavedChanges = !isReadOnly && (isProcessoSavedDirty || hasStep5Changes);

  const stepCompletion = useMemo(
    () => getImportacaoStepCompletion(processo, step5Config),
    [processo, step5Config],
  );

  const isNewRecord = isNew && !processo.id_sequencial;
  const pageTitle = isNewRecord
    ? 'Novo processo de importação'
    : `Processo ${processo.numero_processo || id}`;

  const breadcrumbCrumbs = useMemo(
    () => [
      { label: 'Início', path: '/' },
      { label: 'Notas Fiscais', path: '/notas_fiscais' },
      { label: 'Processos de Importação', path: '/importacoes' },
      { label: isNewRecord ? 'Novo processo' : processo.numero_processo || `Processo #${id}`, path: null },
    ],
    [isNewRecord, processo.numero_processo, id],
  );

  useEffect(() => {
    if (setPageHeader) {
      setPageHeader({
        title: pageTitle,
        crumbs: breadcrumbCrumbs,
      });
    }
  }, [setPageHeader, pageTitle, breadcrumbCrumbs]);

  const registerEmitAction = useCallback((actionOrConfig) => {
    if (typeof actionOrConfig === 'function') {
      emitHandlerRef.current = actionOrConfig;
      setHasEmitAction(true);
      return () => {
        if (emitHandlerRef.current === actionOrConfig) {
          emitHandlerRef.current = null;
          setHasEmitAction(false);
        }
      };
    }
    if (actionOrConfig && typeof actionOrConfig === 'object' && typeof actionOrConfig.handler === 'function') {
      const { handler, emitting } = actionOrConfig;
      emitHandlerRef.current = handler;
      setHasEmitAction(true);
      if (typeof emitting === 'boolean') {
        setEmittingNfe(emitting);
      }
      return () => {
        if (emitHandlerRef.current === handler) {
          emitHandlerRef.current = null;
          setHasEmitAction(false);
          setEmittingNfe(false);
        }
      };
    }
    emitHandlerRef.current = null;
    setHasEmitAction(false);
    setEmittingNfe(false);
    return undefined;
  }, []);

  const saveProcesso = async (nextData = null, { recalc = false, silent = false } = {}) => {
    const merged = nextData ? { ...processo, ...nextData } : processo;
    const payload = sanitizeImportacaoPayload(merged);

    if ((payload.tipo_intermedio === '2' || payload.tipo_intermedio === '3') && payload.cnpj_terceiro) {
      if (!isValidCnpj(payload.cnpj_terceiro)) {
        toast.error('CNPJ do adquirente/encomendante (terceiro) é inválido.');
        return null;
      }
    }

    setSaving(true);
    try {
      let saved;
      if (!merged.id_sequencial) {
        const res = await api.post('/importacoes', payload);
        saved = res.data;
        if (saved?.id_sequencial) {
          skipNextLoadIdRef.current = String(saved.id_sequencial);
          navigate(`/importacoes/${saved.id_sequencial}`, { replace: true });
        }
      } else {
        const res = await api.put(`/importacoes/${merged.id_sequencial}`, payload);
        saved = res.data;
      }

      if (recalc && saved?.id_sequencial) {
        const calcRes = await api.post(`/importacoes/${saved.id_sequencial}/recalcular`, {});
        saved = calcRes.data;
      }

      const normalizedSaved = normalizeProcesso(saved);
      setProcesso(normalizedSaved);
      setSavedSnapshot(createWizardSnapshot(normalizedSaved, {}));
      if (!silent) toast.success('Rascunho salvo.');
      return normalizedSaved;
    } catch (err) {
      toast.error(parseFastApiErrors(err.response?.data?.detail).summary || 'Erro ao salvar processo de importação.');
      return null;
    } finally {
      setSaving(false);
    }
  };

  const recalculateOnly = async (targetId, { silent = true } = {}) => {
    if (!targetId) return null;
    setSaving(true);
    try {
      const calcRes = await api.post(`/importacoes/${targetId}/recalcular`, {});
      const normalized = normalizeProcesso(calcRes.data);
      setProcesso(normalized);
      setSavedSnapshot(createWizardSnapshot(normalized, {}));
      if (!silent) toast.success('Impostos e rateios recalculados.');
      return normalized;
    } catch (err) {
      toast.error(parseFastApiErrors(err.response?.data?.detail).summary || 'Erro ao recalcular processo.');
      return null;
    } finally {
      setSaving(false);
    }
  };

  const handleGoToStep = async (targetStep) => {
    if (targetStep === currentStep) return;

    if (isReadOnly) {
      setCurrentStep(targetStep);
      return;
    }

    const isTargetSummaryStep = targetStep === 4 || targetStep === 5;

    // Etapas 1-3 sem alterações no processo navegam apenas em memória (sem criar rascunho fantasma)
    if (!isTargetSummaryStep && !isProcessoSavedDirty) {
      setCurrentStep(targetStep);
      return;
    }

    // Etapas 4-5 em rascunho novo e intacto exibem estado vazio orientativo sem POST /importacoes
    if (isTargetSummaryStep && !processo.id_sequencial && !isProcessoSavedDirty) {
      setCurrentStep(targetStep);
      return;
    }

    if (isProcessoSavedDirty) {
      const saved = await saveProcesso(null, { recalc: isTargetSummaryStep, silent: true });
      if (saved) {
        setCurrentStep(targetStep);
      }
      return;
    }

    // Processo existente entrando na Etapa 4 ou 5 sempre executa recálculo
    if (isTargetSummaryStep && processo.id_sequencial) {
      const recalculated = await recalculateOnly(processo.id_sequencial, { silent: true });
      if (recalculated) {
        setCurrentStep(targetStep);
      }
    }
  };

  const handleImported = async (importedProc) => {
    const normalized = normalizeProcesso(importedProc);
    if (normalized?.id_sequencial) {
      setProcesso(normalized);
      setSavedSnapshot(createWizardSnapshot(normalized, {}));
      if (isNew) {
        skipNextLoadIdRef.current = String(normalized.id_sequencial);
        navigate(`/importacoes/${normalized.id_sequencial}`, { replace: true });
      }
      return;
    }
    setProcesso(normalized);
    await saveProcesso(normalized, { recalc: false, silent: true });
  };

  const handleRecalculate = async () => {
    if (isReadOnly) return;
    if (isProcessoSavedDirty || !processo.id_sequencial) {
      await saveProcesso(null, { recalc: true, silent: false });
      return;
    }
    await recalculateOnly(processo.id_sequencial, { silent: false });
  };

  const handleEmitirSuccess = useCallback(
    async (updatedProcesso = null) => {
      if (updatedProcesso && typeof updatedProcesso === 'object') {
        const normalized = normalizeProcesso(updatedProcesso);
        setProcesso(normalized);
        setSavedSnapshot(createWizardSnapshot(normalized, {}));
        setSavedStep5Snapshot(createWizardSnapshot({}, step5Config));
        return;
      }
      if (processo.id_sequencial) {
        await loadProcesso(processo.id_sequencial);
      }
    },
    [loadProcesso, processo.id_sequencial, step5Config],
  );

  const handleTriggerEmit = async () => {
    if (!emitHandlerRef.current || emittingNfe || emitPending) return;
    setEmitPending(true);
    try {
      await emitHandlerRef.current();
    } finally {
      setEmitPending(false);
    }
  };

  const handleRequestExit = () => {
    if (hasUnsavedChanges) {
      setIsExitModalOpen(true);
      return;
    }
    navigate('/importacoes');
  };

  const statusMeta = STATUS_META[processo.status] || STATUS_META.rascunho;
  const valorAduaneiro = Number(processo.total_valor_aduaneiro || 0);
  const totalNfeEstimado = Number(processo.total_nf ?? processo.valor_total_nf_estimado ?? 0);
  const showFinancialSummary = Boolean(processo.id_sequencial) || valorAduaneiro > 0 || totalNfeEstimado > 0;
  const isUntouchedNewDraft = !processo.id_sequencial && !isProcessoSavedDirty;
  const isEmitting = emittingNfe || emitPending;
  const showEmitButton =
    currentStep === 5 && !isReadOnly && Boolean(processo.id_sequencial) && hasEmitAction;

  if (loading) {
    return (
      <div className="bg-gray-100 min-h-screen p-8">
        <div className="container mx-auto max-w-7xl">
          <LoadingSpinner />
        </div>
      </div>
    );
  }

  const renderEmptyDraftPrompt = (targetStep) => (
    <div className="py-10 px-6 text-center max-w-lg mx-auto">
      <div className="w-12 h-12 rounded-full bg-gray-100 text-gray-500 flex items-center justify-center mx-auto mb-3">
        <FileUp className="w-6 h-6" />
      </div>
      <h2 className="text-base font-semibold text-gray-800">
        {targetStep === 4
          ? 'Nenhum rascunho pronto para simulação'
          : 'Nenhum rascunho pronto para emissão'}
      </h2>
      <p className="text-sm text-gray-500 mt-1.5">
        Preencha os dados da operação ou importe um arquivo DI/DUIMP na etapa inicial antes de{' '}
        {targetStep === 4 ? 'simular impostos e custos.' : 'configurar a integração e emitir a NF-e.'}
      </p>
      <div className="mt-5">
        <button
          type="button"
          onClick={() => handleGoToStep(1)}
          className="inline-flex items-center gap-2 px-4 py-2 text-sm font-medium text-white bg-teal-600 hover:bg-teal-700 rounded-lg transition-colors"
        >
          Ir para 1. Origem e capa
        </button>
      </div>
    </div>
  );

  return (
    <div className="bg-gray-100 min-h-screen p-8">
      <div className="container mx-auto max-w-7xl">
        {/* Cabeçalho ERP direto sobre bg-gray-100 */}
        <div className="mb-6 flex flex-col gap-3 md:flex-row md:items-end md:justify-between">
          <div className="flex flex-col gap-1">
            <Breadcrumb crumbs={breadcrumbCrumbs} />
            <div className="flex flex-wrap items-center gap-2.5 mt-1">
              <h1 className="text-2xl font-bold text-gray-800 tracking-tight">{pageTitle}</h1>
              <span
                className={`inline-flex items-center px-2.5 py-0.5 text-xs font-medium rounded-full border ${statusMeta.className}`}
              >
                {statusMeta.label}
              </span>
              {isReadOnly && (
                <span className="inline-flex items-center gap-1 px-2.5 py-0.5 text-xs font-medium rounded-full bg-gray-200 text-gray-700 border border-gray-300">
                  <Lock className="w-3 h-3" />
                  Somente leitura
                </span>
              )}
            </div>
            <p className="text-xs text-gray-500">
              {processo.numero_di ? `DI/DUIMP: ${processo.numero_di} • ` : ''}
              Modalidade: {processo.modalidade || 'DI'} • Câmbio: {processo.moeda || 'USD'}{' '}
              {Number(processo.taxa_cambio || 1).toFixed(4)}
            </p>
          </div>

          {showFinancialSummary && (
            <div className="flex items-center gap-4 text-right">
              <div>
                <div className="text-[11px] uppercase tracking-wide text-gray-500 font-medium">
                  Valor aduaneiro
                </div>
                <div className="text-sm font-semibold text-gray-800 tabular-nums">
                  {formatBRL(valorAduaneiro)}
                </div>
              </div>
              <div className="h-8 w-px bg-gray-300" />
              <div>
                <div className="text-[11px] uppercase tracking-wide text-gray-500 font-medium">
                  Total NF-e estimado
                </div>
                <div className="text-base font-bold text-teal-700 tabular-nums">
                  {formatBRL(totalNfeEstimado)}
                </div>
              </div>
            </div>
          )}
        </div>

        {/* Navegação em abas estilo GenericForm */}
        <div className="mb-4 border-b border-gray-200">
          <nav
            className="-mb-px flex flex-wrap space-x-2"
            aria-label="Etapas do processo de importação"
          >
            {STEPS.map((step) => {
              const isActive = currentStep === step.id;
              const isCompleted = Boolean(stepCompletion[step.id]);
              return (
                <button
                  key={step.id}
                  type="button"
                  disabled={saving || isEmitting}
                  onClick={() => handleGoToStep(step.id)}
                  aria-current={isActive ? 'step' : undefined}
                  className={`whitespace-nowrap py-3 px-4 border-b-2 font-medium text-sm sm:text-base flex items-center gap-2 cursor-pointer transition-colors disabled:opacity-60 disabled:cursor-not-allowed ${
                    isActive
                      ? 'bg-teal-600 text-white rounded-t-lg border-teal-600'
                      : 'border-transparent text-gray-500 hover:text-gray-700'
                  }`}
                >
                  <span>{step.title}</span>
                  {isCompleted && (
                    <Check
                      className={`w-4 h-4 flex-shrink-0 ${
                        isActive ? 'text-white' : 'text-emerald-600'
                      }`}
                      aria-label="Etapa concluída"
                    />
                  )}
                </button>
              );
            })}
          </nav>
        </div>

        {/* Conteúdo da etapa ativa */}
        <div className="bg-white rounded-lg shadow-md p-6">
          {currentStep === 1 && (
            <Step1OrigemCapa
              processo={processo}
              setProcesso={setProcesso}
              fornecedores={fornecedores}
              onFornecedorCreated={(novo) => setFornecedores((prev) => [...prev, novo])}
              onImported={handleImported}
              onSave={() => saveProcesso(null, { recalc: false, silent: false })}
              onNext={() => handleGoToStep(2)}
              onGoToStep={handleGoToStep}
              saving={saving}
              isDirty={isProcessoSavedDirty}
              isReadOnly={isReadOnly}
              hideStepFooter
            />
          )}

          {currentStep === 2 && (
            <Step2AduanaDespesas
              processo={processo}
              setProcesso={setProcesso}
              fornecedores={fornecedores}
              onPrev={() => handleGoToStep(1)}
              onSave={() => saveProcesso(null, { recalc: true, silent: false })}
              onNext={() => handleGoToStep(3)}
              onGoToStep={handleGoToStep}
              saving={saving}
              isDirty={isProcessoSavedDirty}
              isReadOnly={isReadOnly}
              hideStepFooter
            />
          )}

          {currentStep === 3 && (
            <Step3AdicoesItens
              processo={processo}
              setProcesso={setProcesso}
              produtos={produtos}
              onPrev={() => handleGoToStep(2)}
              onSave={() => saveProcesso(null, { recalc: true, silent: false })}
              onNext={() => handleGoToStep(4)}
              onGoToStep={handleGoToStep}
              saving={saving}
              isDirty={isProcessoSavedDirty}
              isReadOnly={isReadOnly}
              hideStepFooter
            />
          )}

          {currentStep === 4 &&
            (isUntouchedNewDraft ? (
              renderEmptyDraftPrompt(4)
            ) : (
              <Step4SimulacaoCustos
                processo={processo}
                setProcesso={setProcesso}
                produtos={produtos}
                onRecalculate={handleRecalculate}
                onPrev={() => handleGoToStep(3)}
                onNext={() => handleGoToStep(5)}
                onGoToStep={handleGoToStep}
                saving={saving}
                isDirty={isProcessoSavedDirty}
                isReadOnly={isReadOnly}
                hideStepFooter
              />
            ))}

          {currentStep === 5 &&
            (isUntouchedNewDraft ? (
              renderEmptyDraftPrompt(5)
            ) : (
              <Step5IntegracaoEmissao
                processo={processo}
                setProcesso={setProcesso}
                fornecedores={fornecedores}
                planosContas={planosContas}
                regrasTributarias={regrasTributarias}
                step5Config={step5Config}
                setStep5Config={setStep5Config}
                registerEmitAction={registerEmitAction}
                onEmitirSuccess={handleEmitirSuccess}
                onGoToStep={handleGoToStep}
                onPrev={() => handleGoToStep(4)}
                onReload={() => processo.id_sequencial && loadProcesso(processo.id_sequencial)}
                saving={saving}
                isDirty={hasUnsavedChanges}
                isReadOnly={isReadOnly}
                hideStepFooter
              />
            ))}
        </div>

        {/* Barra de ações unificada */}
        <div className="mt-4 flex flex-wrap items-center justify-between gap-3 py-4">
          <button
            type="button"
            onClick={handleRequestExit}
            disabled={saving || isEmitting}
            className="inline-flex items-center gap-2 px-4 py-2 text-sm font-medium text-gray-800 bg-gray-200 hover:bg-gray-300 rounded-lg transition-colors disabled:opacity-50"
          >
            <ArrowLeft className="w-4 h-4" />
            Voltar para lista
          </button>

          <div className="flex flex-wrap items-center gap-2.5">
            {currentStep > 1 && (
              <button
                type="button"
                onClick={() => handleGoToStep(currentStep - 1)}
                disabled={saving || isEmitting}
                className="inline-flex items-center gap-2 px-4 py-2 text-sm font-medium text-gray-700 bg-white border border-gray-300 hover:bg-gray-50 rounded-lg transition-colors disabled:opacity-50"
              >
                <ArrowLeft className="w-4 h-4" />
                Etapa anterior
              </button>
            )}

            {!isReadOnly && (
              <button
                type="button"
                onClick={() => saveProcesso(null, { recalc: currentStep >= 2, silent: false })}
                disabled={saving || isEmitting}
                className="inline-flex items-center gap-2 px-4 py-2 text-sm font-medium text-gray-800 bg-white border border-gray-300 hover:bg-gray-50 rounded-lg transition-colors disabled:opacity-50"
              >
                {saving ? <Loader2 className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
                {saving ? 'Salvando...' : 'Salvar rascunho'}
              </button>
            )}

            {currentStep < 5 && (
              <button
                type="button"
                onClick={() => handleGoToStep(currentStep + 1)}
                disabled={saving || isEmitting}
                className="inline-flex items-center gap-2 px-4 py-2 text-sm font-medium text-white bg-teal-600 hover:bg-teal-700 rounded-lg shadow-sm transition-colors disabled:bg-teal-400 disabled:cursor-not-allowed"
              >
                Avançar
                <ArrowRight className="w-4 h-4" />
              </button>
            )}

            {showEmitButton && (
              <button
                type="button"
                onClick={handleTriggerEmit}
                disabled={saving || isEmitting}
                className="inline-flex items-center gap-2 px-4 py-2 text-sm font-medium text-white bg-teal-600 hover:bg-teal-700 rounded-lg shadow-sm transition-colors disabled:bg-teal-400 disabled:cursor-not-allowed"
              >
                {isEmitting ? (
                  <Loader2 className="w-4 h-4 animate-spin" />
                ) : (
                  <FileCheck2 className="w-4 h-4" />
                )}
                {isEmitting ? 'Emitindo NF-e...' : 'Emitir NF-e de importação'}
              </button>
            )}
          </div>
        </div>

        <Modal
          isOpen={isExitModalOpen}
          onClose={() => setIsExitModalOpen(false)}
          onConfirm={() => {
            setIsExitModalOpen(false);
            navigate('/importacoes');
          }}
          title="Descartar alterações não salvas?"
          confirmText="Descartar e sair"
          cancelText="Continuar editando"
          variant="danger"
        >
          <div className="space-y-2">
            <p>
              Existem alterações não salvas neste processo de importação. Se você voltar para a lista agora, essas alterações serão perdidas.
            </p>
            {hasStep5Changes && (
              <p className="text-xs text-amber-700 bg-amber-50 border border-amber-200 rounded px-2.5 py-1.5">
                As configurações tributárias e financeiras da Etapa 5 só são gravadas ao emitir a NF-e e não são persistidas em &ldquo;Salvar rascunho&rdquo;.
              </p>
            )}
          </div>
        </Modal>
      </div>
    </div>
  );
};

export default ImportacaoWizard;
