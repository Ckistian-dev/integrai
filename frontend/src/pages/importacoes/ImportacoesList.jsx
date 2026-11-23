import React, { Fragment, useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Dialog, Transition } from '@headlessui/react';
import {
  Plus,
  Search,
  RefreshCw,
  FileText,
  FileCode,
  ArrowRight,
  Ban,
  Ship,
  AlertTriangle,
  Loader2,
  X,
  CheckCircle2,
  Package,
  Landmark,
} from 'lucide-react';
import { toast } from 'react-toastify';
import api from '../../api/axiosConfig';

const STATUS_META = {
  rascunho: {
    label: 'Rascunho',
    className: 'bg-gray-100 text-gray-700 border-gray-300',
  },
  conferencia: {
    label: 'Em Conferência',
    className: 'bg-amber-50 text-amber-800 border-amber-300',
  },
  pronto_emissao: {
    label: 'Pronto p/ Emissão',
    className: 'bg-blue-50 text-blue-800 border-blue-300',
  },
  nfe_emitida: {
    label: 'NF-e Emitida',
    className: 'bg-emerald-50 text-emerald-800 border-emerald-300',
  },
  cancelado: {
    label: 'Cancelado',
    className: 'bg-red-50 text-red-700 border-red-300',
  },
};

const MODALIDADE_LABELS = {
  DI: 'DI (Siscomex)',
  DUIMP: 'DUIMP (Portal Único)',
  SIMPLIFICADA_COURIER: 'Simplificada / Courier',
  CONTA_ORDEM_ENCOMENDA: 'Conta e Ordem / Encomenda',
};

const formatBRL = (val) =>
  new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' }).format(Number(val || 0));

const formatNum = (val, decimals = 4) =>
  new Intl.NumberFormat('pt-BR', {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  }).format(Number(val || 0));

const ImportacoesList = () => {
  const navigate = useNavigate();
  const [processos, setProcessos] = useState([]);
  const [fornecedoresMap, setFornecedoresMap] = useState({});
  const [loading, setLoading] = useState(true);
  const [searchTerm, setSearchTerm] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [modalidadeFilter, setModalidadeFilter] = useState('');

  // Modal de Cancelamento / Estorno
  const [cancelTarget, setCancelTarget] = useState(null);
  const [justificativa, setJustificativa] = useState('');
  const [cancelling, setCancelling] = useState(false);

  const fetchData = async () => {
    setLoading(true);
    try {
      const [procRes, fornRes] = await Promise.all([
        api.get('/importacoes', {
          params: statusFilter ? { status: statusFilter, limit: 200 } : { limit: 200 },
        }),
        api.get('/importacoes/auxiliares/fornecedores'),
      ]);
      setProcessos(Array.isArray(procRes.data) ? procRes.data : []);
      const map = {};
      (Array.isArray(fornRes.data) ? fornRes.data : []).forEach((f) => {
        map[f.id_sequencial] = f;
      });
      setFornecedoresMap(map);
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Erro ao carregar processos de importação.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchData();
  }, [statusFilter]);

  const filteredProcessos = useMemo(() => {
    const q = searchTerm.trim().toLowerCase();
    return processos.filter((p) => {
      if (modalidadeFilter && p.modalidade !== modalidadeFilter) return false;
      if (!q) return true;
      const forn = fornecedoresMap[p.id_fornecedor];
      const fornName = forn?.nome_razao?.toLowerCase() || '';
      return (
        String(p.numero_processo || '').toLowerCase().includes(q) ||
        String(p.numero_di || '').toLowerCase().includes(q) ||
        fornName.includes(q)
      );
    });
  }, [processos, modalidadeFilter, searchTerm, fornecedoresMap]);

  const handleDownloadDanfe = async (proc) => {
    if (!proc.id_pedido_nfe) {
      toast.warning('Este processo não possui pedido de NF-e vinculado.');
      return;
    }
    try {
      const res = await api.get(`/nfe/danfe/${proc.id_pedido_nfe}?tipo=completa`, {
        responseType: 'blob',
      });
      const blob = new Blob([res.data], { type: 'application/pdf' });
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `DANFE_Importacao_${proc.numero_processo || proc.id_sequencial}.pdf`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
      toast.success('DANFE baixada com sucesso.');
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Erro ao baixar DANFE.');
    }
  };

  const handleDownloadXml = async (proc) => {
    if (!proc.id_pedido_nfe) {
      toast.warning('Este processo não possui NF-e vinculada.');
      return;
    }
    try {
      const res = await api.get(`/generic/pedidos/${proc.id_pedido_nfe}`);
      const xml = res.data?.xml_autorizado;
      if (!xml) {
        toast.warning('XML autorizado ainda não disponível para este pedido.');
        return;
      }
      const blob = new Blob([xml], { type: 'application/xml;charset=utf-8' });
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      const chave = res.data?.chave_nfe || proc.numero_processo || proc.id_sequencial;
      a.download = `NFe_Importacao_${chave}.xml`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
      toast.success('XML autorizado baixado.');
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Erro ao baixar XML da NF-e.');
    }
  };

  const handleConfirmCancel = async (e) => {
    e.preventDefault();
    if (!cancelTarget) return;
    setCancelling(true);
    try {
      await api.post(`/importacoes/${cancelTarget.id_sequencial}/cancelar`, {
        justificativa: justificativa.trim() || 'Cancelamento solicitado pelo usuário.',
      });
      toast.success(`Processo ${cancelTarget.numero_processo} cancelado e estornado.`);
      setCancelTarget(null);
      setJustificativa('');
      fetchData();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Erro ao cancelar processo de importação.');
    } finally {
      setCancelling(false);
    }
  };

  return (
    <div className="space-y-4">
      {/* Cabeçalho Operacional */}
      <div className="bg-white border border-gray-200 rounded-xl p-5 shadow-sm flex flex-col md:flex-row md:items-center md:justify-between gap-4">
        <div>
          <div className="flex items-center gap-2.5">
            <Ship className="w-5 h-5 text-teal-600" />
            <h1 className="text-xl font-bold text-gray-900">Processos de Importação</h1>
          </div>
          <p className="text-sm text-gray-500 mt-0.5">
            Conferência aduaneira (DI / DUIMP), cálculo de impostos e custo landed, entrada em estoque e emissão de NF-e de Importação.
          </p>
        </div>
        <div className="flex items-center gap-2.5">
          <button
            type="button"
            onClick={fetchData}
            disabled={loading}
            className="inline-flex items-center gap-1.5 px-3 py-2 text-sm font-medium text-gray-700 bg-white border border-gray-300 rounded-lg hover:bg-gray-50 transition-colors"
          >
            <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
            Atualizar
          </button>
          <button
            type="button"
            onClick={() => navigate('/importacoes/new')}
            className="inline-flex items-center gap-2 px-4 py-2 text-sm font-semibold text-white bg-teal-600 rounded-lg hover:bg-teal-700 shadow-sm transition-colors"
          >
            <Plus className="w-4 h-4" />
            Novo Processo de Importação
          </button>
        </div>
      </div>

      {/* Barra de Filtros */}
      <div className="bg-white border border-gray-200 rounded-xl p-4 shadow-sm flex flex-col lg:flex-row gap-3 items-stretch lg:items-center justify-between">
        <div className="relative flex-1 max-w-md">
          <Search className="w-4 h-4 text-gray-400 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
            placeholder="Buscar por nº processo, DI/DUIMP ou fornecedor..."
            className="w-full pl-9 pr-3 py-2 text-sm border border-gray-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-teal-500 focus:border-teal-500"
          />
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="text-sm border border-gray-300 rounded-lg px-3 py-2 bg-white text-gray-700 focus:outline-none focus:ring-2 focus:ring-teal-500"
          >
            <option value="">Todos os Status</option>
            <option value="rascunho">Rascunho</option>
            <option value="conferencia">Em Conferência</option>
            <option value="pronto_emissao">Pronto p/ Emissão</option>
            <option value="nfe_emitida">NF-e Emitida</option>
            <option value="cancelado">Cancelado</option>
          </select>

          <select
            value={modalidadeFilter}
            onChange={(e) => setModalidadeFilter(e.target.value)}
            className="text-sm border border-gray-300 rounded-lg px-3 py-2 bg-white text-gray-700 focus:outline-none focus:ring-2 focus:ring-teal-500"
          >
            <option value="">Todas as Modalidades</option>
            <option value="DI">DI (Siscomex)</option>
            <option value="DUIMP">DUIMP (Portal Único)</option>
            <option value="SIMPLIFICADA_COURIER">Simplificada / Courier</option>
            <option value="CONTA_ORDEM_ENCOMENDA">Conta e Ordem / Encomenda</option>
          </select>
        </div>
      </div>

      {/* Tabela Densa Operacional */}
      <div className="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
        {loading ? (
          <div className="p-12 flex flex-col items-center justify-center text-gray-500 gap-2">
            <Loader2 className="w-7 h-7 animate-spin text-teal-600" />
            <span className="text-sm">Carregando processos de importação...</span>
          </div>
        ) : filteredProcessos.length === 0 ? (
          <div className="p-12 text-center">
            <Ship className="w-10 h-10 text-gray-300 mx-auto mb-3" />
            <h3 className="text-sm font-semibold text-gray-800">Nenhum processo encontrado</h3>
            <p className="text-xs text-gray-500 mt-1 mb-4">
              {searchTerm || statusFilter || modalidadeFilter
                ? 'Ajuste os filtros aplicados ou limpe a busca.'
                : 'Inicie um novo processo importando um XML de DI/DUIMP ou preenchendo manualmente.'}
            </p>
            {!searchTerm && !statusFilter && !modalidadeFilter && (
              <button
                type="button"
                onClick={() => navigate('/importacoes/new')}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 text-xs font-semibold text-white bg-teal-600 rounded-lg hover:bg-teal-700"
              >
                <Plus className="w-4 h-4" />
                Criar Primeiro Processo
              </button>
            )}
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-gray-200 text-sm">
              <thead className="bg-gray-50 text-xs font-semibold text-gray-600 uppercase tracking-wider">
                <tr>
                  <th className="px-4 py-3 text-left">Processo / DI-DUIMP</th>
                  <th className="px-4 py-3 text-left">Modalidade</th>
                  <th className="px-4 py-3 text-left">Fornecedor</th>
                  <th className="px-4 py-3 text-right">Moeda / PTAX</th>
                  <th className="px-4 py-3 text-right">Valor Aduaneiro</th>
                  <th className="px-4 py-3 text-right">Total NF-e</th>
                  <th className="px-4 py-3 text-center">Status / Integração</th>
                  <th className="px-4 py-3 text-right">Ações</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100 bg-white">
                {filteredProcessos.map((proc) => {
                  const statusInfo = STATUS_META[proc.status] || STATUS_META.rascunho;
                  const forn = fornecedoresMap[proc.id_fornecedor];
                  return (
                    <tr
                      key={proc.id_sequencial}
                      className="hover:bg-gray-50/80 transition-colors"
                    >
                      <td className="px-4 py-3 whitespace-nowrap">
                        <div className="font-semibold text-gray-900">
                          {proc.numero_processo}
                        </div>
                        <div className="text-xs text-gray-500 font-mono">
                          {proc.numero_di ? `DI/DUIMP: ${proc.numero_di}` : `ID #${proc.id_sequencial}`}
                        </div>
                      </td>

                      <td className="px-4 py-3 whitespace-nowrap text-xs text-gray-700">
                        {MODALIDADE_LABELS[proc.modalidade] || proc.modalidade}
                      </td>

                      <td className="px-4 py-3">
                        {forn ? (
                          <div className="flex items-center gap-1.5">
                            <span className="text-gray-800 font-medium truncate max-w-[220px]">
                              {forn.nome_razao}
                            </span>
                            {forn.estado && (
                              <span className="px-1.5 py-0.5 text-[10px] font-semibold rounded bg-slate-100 text-slate-700 border border-slate-200">
                                {forn.estado}
                              </span>
                            )}
                          </div>
                        ) : (
                          <span className="text-xs text-gray-400 italic">Não vinculado</span>
                        )}
                      </td>

                      <td className="px-4 py-3 whitespace-nowrap text-right tabular-nums text-gray-700">
                        <span className="font-medium">{proc.moeda || 'USD'}</span>{' '}
                        <span className="text-gray-500">{formatNum(proc.taxa_cambio, 4)}</span>
                      </td>

                      <td className="px-4 py-3 whitespace-nowrap text-right tabular-nums text-gray-800">
                        {formatBRL(proc.total_valor_aduaneiro)}
                      </td>

                      <td className="px-4 py-3 whitespace-nowrap text-right tabular-nums font-semibold text-gray-900">
                        {formatBRL(proc.total_nf)}
                      </td>

                      <td className="px-4 py-3 whitespace-nowrap text-center">
                        <div className="inline-flex flex-col items-center gap-1">
                          <span
                            className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium border ${statusInfo.className}`}
                          >
                            {statusInfo.label}
                          </span>
                          {(proc.estoque_movimentado || proc.financeiro_gerado) && (
                            <div className="flex items-center gap-1.5 text-[10px] text-gray-500">
                              {proc.estoque_movimentado && (
                                <span className="inline-flex items-center gap-0.5 text-emerald-700" title="Estoque movimentado">
                                  <Package className="w-3 h-3" /> Est.
                                </span>
                              )}
                              {proc.financeiro_gerado && (
                                <span className="inline-flex items-center gap-0.5 text-blue-700" title="Títulos gerados">
                                  <Landmark className="w-3 h-3" /> Fin.
                                </span>
                              )}
                            </div>
                          )}
                        </div>
                      </td>

                      <td className="px-4 py-3 whitespace-nowrap text-right">
                        <div className="inline-flex items-center justify-end gap-1.5">
                          <button
                            type="button"
                            onClick={() => navigate(`/importacoes/${proc.id_sequencial}`)}
                            className="inline-flex items-center gap-1 px-2.5 py-1.5 text-xs font-medium text-teal-700 bg-teal-50 border border-teal-200 rounded-md hover:bg-teal-100 transition-colors"
                            title={proc.status === 'nfe_emitida' ? 'Visualizar processo' : 'Continuar conferência'}
                          >
                            {proc.status === 'nfe_emitida' || proc.status === 'cancelado' ? 'Abrir' : 'Continuar'}
                            <ArrowRight className="w-3.5 h-3.5" />
                          </button>

                          {proc.id_pedido_nfe && proc.status === 'nfe_emitida' && (
                            <>
                              <button
                                type="button"
                                onClick={() => handleDownloadDanfe(proc)}
                                className="p-1.5 text-gray-600 hover:text-blue-700 hover:bg-blue-50 rounded-md border border-gray-200 transition-colors"
                                title="Baixar DANFE (PDF)"
                              >
                                <FileText className="w-4 h-4" />
                              </button>
                              <button
                                type="button"
                                onClick={() => handleDownloadXml(proc)}
                                className="p-1.5 text-gray-600 hover:text-emerald-700 hover:bg-emerald-50 rounded-md border border-gray-200 transition-colors"
                                title="Baixar XML Autorizado"
                              >
                                <FileCode className="w-4 h-4" />
                              </button>
                            </>
                          )}

                          {proc.status !== 'cancelado' && (
                            <button
                              type="button"
                              onClick={() => {
                                setCancelTarget(proc);
                                setJustificativa('');
                              }}
                              className="p-1.5 text-gray-500 hover:text-red-700 hover:bg-red-50 rounded-md border border-gray-200 transition-colors"
                              title="Cancelar / Estornar Processo"
                            >
                              <Ban className="w-4 h-4" />
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Modal de Cancelamento / Estorno */}
      <Transition.Root show={Boolean(cancelTarget)} as={Fragment}>
        <Dialog as="div" className="relative z-50" onClose={() => !cancelling && setCancelTarget(null)}>
          <Transition.Child
            as={Fragment}
            enter="ease-out duration-200"
            enterFrom="opacity-0"
            enterTo="opacity-100"
            leave="ease-in duration-150"
            leaveFrom="opacity-100"
            leaveTo="opacity-0"
          >
            <div className="fixed inset-0 bg-gray-900/40 backdrop-blur-xs" />
          </Transition.Child>

          <div className="fixed inset-0 overflow-y-auto">
            <div className="flex min-h-full items-center justify-center p-4">
              <Transition.Child
                as={Fragment}
                enter="ease-out duration-200"
                enterFrom="opacity-0 scale-95"
                enterTo="opacity-100 scale-100"
                leave="ease-in duration-150"
                leaveFrom="opacity-100 scale-100"
                leaveTo="opacity-0 scale-95"
              >
                <Dialog.Panel className="w-full max-w-md rounded-xl bg-white p-6 shadow-xl border border-gray-200">
                  <div className="flex items-start justify-between">
                    <div className="flex items-center gap-2.5 text-red-700">
                      <AlertTriangle className="w-5 h-5" />
                      <Dialog.Title className="text-base font-bold">
                        Cancelar Processo de Importação
                      </Dialog.Title>
                    </div>
                    <button
                      type="button"
                      onClick={() => setCancelTarget(null)}
                      className="text-gray-400 hover:text-gray-600"
                    >
                      <X className="w-5 h-5" />
                    </button>
                  </div>

                  <p className="text-sm text-gray-600 mt-3">
                    Deseja cancelar o processo <strong>{cancelTarget?.numero_processo}</strong>?
                    {cancelTarget?.status === 'nfe_emitida' && (
                      <span className="block mt-1.5 text-xs text-amber-700 bg-amber-50 border border-amber-200 rounded-md p-2">
                        Como a NF-e já foi emitida, o cancelamento estornará as movimentações de estoque, restaurará o custo anterior dos produtos e cancelará os títulos financeiros vinculados.
                      </span>
                    )}
                  </p>

                  <form onSubmit={handleConfirmCancel} className="mt-4 space-y-4">
                    <div>
                      <label className="block text-xs font-semibold text-gray-700 mb-1">
                        Justificativa
                      </label>
                      <textarea
                        rows={3}
                        required
                        minLength={5}
                        value={justificativa}
                        onChange={(e) => setJustificativa(e.target.value)}
                        placeholder="Informe o motivo do cancelamento/estorno..."
                        className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-red-500"
                      />
                    </div>
                    <div className="flex justify-end gap-2">
                      <button
                        type="button"
                        disabled={cancelling}
                        onClick={() => setCancelTarget(null)}
                        className="px-4 py-2 text-sm font-medium text-gray-700 bg-white border border-gray-300 rounded-lg hover:bg-gray-50"
                      >
                        Voltar
                      </button>
                      <button
                        type="submit"
                        disabled={cancelling}
                        className="inline-flex items-center gap-1.5 px-4 py-2 text-sm font-semibold text-white bg-red-600 rounded-lg hover:bg-red-700 disabled:opacity-60"
                      >
                        {cancelling && <Loader2 className="w-4 h-4 animate-spin" />}
                        Confirmar Cancelamento
                      </button>
                    </div>
                  </form>
                </Dialog.Panel>
              </Transition.Child>
            </div>
          </div>
        </Dialog>
      </Transition.Root>
    </div>
  );
};

export default ImportacoesList;
