import React, { useCallback, useEffect, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  ArrowLeft,
  Check,
  FileUp,
  Ship,
  Layers,
  Calculator,
  FileCheck2,
  Loader2,
  Lock,
} from 'lucide-react';
import { toast } from 'react-toastify';
import api from '../../api/axiosConfig';
import Step1OrigemCapa from './steps/Step1OrigemCapa';
import Step2AduanaDespesas from './steps/Step2AduanaDespesas';
import Step3AdicoesItens from './steps/Step3AdicoesItens';
import Step4SimulacaoCustos from './steps/Step4SimulacaoCustos';
import Step5IntegracaoEmissao from './steps/Step5IntegracaoEmissao';

const STEPS = [
  { id: 1, title: 'Origem & Capa', icon: FileUp },
  { id: 2, title: 'Aduana & Despesas', icon: Ship },
  { id: 3, title: 'Adições & Itens', icon: Layers },
  { id: 4, title: 'Simulação & Custos', icon: Calculator },
  { id: 5, title: 'Integração & Emissão', icon: FileCheck2 },
];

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

const formatBRL = (val) =>
  new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' }).format(Number(val || 0));

const ImportacaoWizard = () => {
  const { id } = useParams();
  const navigate = useNavigate();
  const isNew = !id || id === 'new';

  const [currentStep, setCurrentStep] = useState(1);
  const [processo, setProcesso] = useState(() => createInitialProcesso());
  const [loading, setLoading] = useState(!isNew);
  const [saving, setSaving] = useState(false);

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
    } catch (err) {
      toast.error('Erro ao carregar cadastros auxiliares.');
    }
  }, []);

  const loadProcesso = useCallback(async (targetId) => {
    setLoading(true);
    try {
      const res = await api.get(`/importacoes/${targetId}`);
      setProcesso(res.data);
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Processo de importação não encontrado.');
      navigate('/importacoes');
    } finally {
      setLoading(false);
    }
  }, [navigate]);

  useEffect(() => {
    loadAuxiliares();
  }, [loadAuxiliares]);

  useEffect(() => {
    if (!isNew) {
      loadProcesso(id);
    } else {
      setProcesso(createInitialProcesso());
      setLoading(false);
    }
  }, [id, isNew, loadProcesso]);

  const isReadOnly = processo.status === 'nfe_emitida' || processo.status === 'cancelado';

  const sanitizePayload = (proc) => {
    const cleanDate = (v) => (v ? v : null);
    const cleanStr = (v) => (v === '' ? null : v);
    return {
      numero_processo: proc.numero_processo || `IMP-${Date.now()}`,
      modalidade: proc.modalidade || 'DI',
      status: proc.status || 'rascunho',
      id_fornecedor: proc.id_fornecedor ? Number(proc.id_fornecedor) : null,
      id_despachante: proc.id_despachante ? Number(proc.id_despachante) : null,
      id_adquirente_encomendante: proc.id_adquirente_encomendante
        ? Number(proc.id_adquirente_encomendante)
        : null,
      moeda: (proc.moeda || 'USD').toUpperCase().slice(0, 3),
      taxa_cambio: Number(proc.taxa_cambio || 1),
      criterio_rateio: proc.criterio_rateio || 'valor',
      numero_di: cleanStr(proc.numero_di),
      data_registro: cleanDate(proc.data_registro),
      local_desembaraco: cleanStr(proc.local_desembaraco),
      uf_desembaraco: cleanStr(proc.uf_desembaraco),
      data_desembaraco: cleanDate(proc.data_desembaraco),
      via_transporte: cleanStr(proc.via_transporte),
      valor_afrmm: Number(proc.valor_afrmm || 0),
      tipo_intermedio: cleanStr(proc.tipo_intermedio),
      cnpj_terceiro: cleanStr(proc.cnpj_terceiro),
      uf_terceiro: cleanStr(proc.uf_terceiro),
      codigo_exportador: cleanStr(proc.codigo_exportador),
      valor_frete_intl: Number(proc.valor_frete_intl || 0),
      valor_seguro_intl: Number(proc.valor_seguro_intl || 0),
      valor_siscomex: Number(proc.valor_siscomex || 0),
      valor_capatazia: Number(proc.valor_capatazia || 0),
      valor_despachante: Number(proc.valor_despachante || 0),
      outras_despesas_aduaneiras: Number(proc.outras_despesas_aduaneiras || 0),
      observacoes: cleanStr(proc.observacoes),
      adicoes: Array.isArray(proc.adicoes) ? proc.adicoes : [],
      itens: Array.isArray(proc.itens) ? proc.itens : [],
    };
  };

  const saveProcesso = async (nextData = null, { recalc = false, silent = false } = {}) => {
    const merged = nextData ? { ...processo, ...nextData } : processo;
    setSaving(true);
    try {
      const payload = sanitizePayload(merged);
      let saved;
      if (!merged.id_sequencial) {
        const res = await api.post('/importacoes', payload);
        saved = res.data;
        navigate(`/importacoes/${saved.id_sequencial}`, { replace: true });
      } else {
        const res = await api.put(`/importacoes/${merged.id_sequencial}`, payload);
        saved = res.data;
      }

      if (recalc && saved?.id_sequencial) {
        const calcRes = await api.post(`/importacoes/${saved.id_sequencial}/recalcular`, {});
        saved = calcRes.data;
      }

      setProcesso(saved);
      if (!silent) toast.success('Rascunho salvo.');
      return saved;
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Erro ao salvar processo de importação.');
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
    // Salva automaticamente ao avançar de etapa (recalcula ao entrar na etapa 4)
    const shouldRecalc = targetStep === 4;
    const saved = await saveProcesso(null, { recalc: shouldRecalc, silent: true });
    if (saved) {
      setCurrentStep(targetStep);
    }
  };

  if (loading) {
    return (
      <div className="bg-white border border-gray-200 rounded-xl p-12 flex flex-col items-center justify-center text-gray-500 gap-2">
        <Loader2 className="w-7 h-7 animate-spin text-teal-600" />
        <span className="text-sm">Carregando processo de importação...</span>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {/* Barra Superior do Processo */}
      <div className="bg-white border border-gray-200 rounded-xl p-4 shadow-sm flex flex-col md:flex-row md:items-center md:justify-between gap-3">
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={() => navigate('/importacoes')}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium text-gray-700 bg-gray-100 hover:bg-gray-200 rounded-lg transition-colors"
          >
            <ArrowLeft className="w-3.5 h-3.5" />
            Voltar
          </button>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-lg font-bold text-gray-900">
                {processo.id_sequencial ? `Processo ${processo.numero_processo}` : 'Novo Processo de Importação'}
              </h1>
              {isReadOnly && (
                <span className="inline-flex items-center gap-1 px-2 py-0.5 text-xs font-medium rounded-full bg-gray-100 text-gray-700 border border-gray-300">
                  <Lock className="w-3 h-3" />
                  {processo.status === 'nfe_emitida' ? 'NF-e Emitida' : 'Cancelado'}
                </span>
              )}
            </div>
            <p className="text-xs text-gray-500">
              {processo.numero_di ? `DI/DUIMP: ${processo.numero_di} • ` : ''}
              Modalidade: {processo.modalidade} • Câmbio: {processo.moeda} {Number(processo.taxa_cambio || 1).toFixed(4)}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-4 text-right">
          <div>
            <div className="text-[11px] uppercase tracking-wide text-gray-500 font-medium">
              Valor Aduaneiro
            </div>
            <div className="text-sm font-semibold text-gray-800 tabular-nums">
              {formatBRL(processo.total_valor_aduaneiro)}
            </div>
          </div>
          <div className="h-8 w-px bg-gray-200" />
          <div>
            <div className="text-[11px] uppercase tracking-wide text-gray-500 font-medium">
              Total NF-e Estimado
            </div>
            <div className="text-base font-bold text-teal-700 tabular-nums">
              {formatBRL(processo.total_nf)}
            </div>
          </div>
        </div>
      </div>

      {/* Stepper Horizontal */}
      <div className="bg-white border border-gray-200 rounded-xl p-3 shadow-sm">
        <nav aria-label="Etapas do processo de importação" className="grid grid-cols-2 sm:grid-cols-5 gap-2">
          {STEPS.map((step) => {
            const Icon = step.icon;
            const isActive = currentStep === step.id;
            const isDone = currentStep > step.id;
            return (
              <button
                key={step.id}
                type="button"
                disabled={saving}
                onClick={() => handleGoToStep(step.id)}
                className={`flex items-center gap-2.5 px-3 py-2.5 rounded-lg border text-left transition-all ${
                  isActive
                    ? 'bg-teal-50 border-teal-500 text-teal-900 shadow-sm'
                    : isDone
                    ? 'bg-white border-emerald-200 text-gray-700 hover:bg-emerald-50/40'
                    : 'bg-white border-gray-200 text-gray-500 hover:bg-gray-50'
                }`}
              >
                <div
                  className={`w-7 h-7 rounded-full flex items-center justify-center flex-shrink-0 text-xs font-bold ${
                    isActive
                      ? 'bg-teal-600 text-white'
                      : isDone
                      ? 'bg-emerald-600 text-white'
                      : 'bg-gray-100 text-gray-600'
                  }`}
                >
                  {isDone ? <Check className="w-4 h-4" /> : <Icon className="w-3.5 h-3.5" />}
                </div>
                <div className="min-w-0">
                  <div className="text-[10px] uppercase tracking-wider font-semibold opacity-70">
                    Etapa {step.id}
                  </div>
                  <div className="text-xs font-semibold truncate">{step.title}</div>
                </div>
              </button>
            );
          })}
        </nav>
      </div>

      {/* Conteúdo da Etapa Atual */}
      <div className="bg-white border border-gray-200 rounded-xl p-5 shadow-sm">
        {currentStep === 1 && (
          <Step1OrigemCapa
            processo={processo}
            setProcesso={setProcesso}
            fornecedores={fornecedores}
            onFornecedorCreated={(novo) => setFornecedores((prev) => [...prev, novo])}
            onImported={(importedProc) => {
              setProcesso(importedProc);
              if (importedProc?.id_sequencial && isNew) {
                navigate(`/importacoes/${importedProc.id_sequencial}`, { replace: true });
              }
            }}
            onSave={() => saveProcesso(null, { silent: false })}
            onNext={() => handleGoToStep(2)}
            saving={saving}
            isReadOnly={isReadOnly}
          />
        )}

        {currentStep === 2 && (
          <Step2AduanaDespesas
            processo={processo}
            setProcesso={setProcesso}
            fornecedores={fornecedores}
            onPrev={() => handleGoToStep(1)}
            onSave={() => saveProcesso(null, { recalc: true })}
            onNext={() => handleGoToStep(3)}
            saving={saving}
            isReadOnly={isReadOnly}
          />
        )}

        {currentStep === 3 && (
          <Step3AdicoesItens
            processo={processo}
            setProcesso={setProcesso}
            produtos={produtos}
            onPrev={() => handleGoToStep(2)}
            onSave={() => saveProcesso(null, { recalc: true })}
            onNext={() => handleGoToStep(4)}
            saving={saving}
            isReadOnly={isReadOnly}
          />
        )}

        {currentStep === 4 && (
          <Step4SimulacaoCustos
            processo={processo}
            setProcesso={setProcesso}
            produtos={produtos}
            onRecalculate={() => saveProcesso(null, { recalc: true, silent: false })}
            onPrev={() => handleGoToStep(3)}
            onNext={() => handleGoToStep(5)}
            saving={saving}
            isReadOnly={isReadOnly}
          />
        )}

        {currentStep === 5 && (
          <Step5IntegracaoEmissao
            processo={processo}
            setProcesso={setProcesso}
            fornecedores={fornecedores}
            planosContas={planosContas}
            regrasTributarias={regrasTributarias}
            onPrev={() => handleGoToStep(4)}
            onReload={() => processo.id_sequencial && loadProcesso(processo.id_sequencial)}
            isReadOnly={isReadOnly}
          />
        )}
      </div>
    </div>
  );
};

export default ImportacaoWizard;
