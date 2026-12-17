import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { useNavigate, useOutletContext } from 'react-router-dom';
import Select from 'react-select';
import {
  Plus,
  Search,
  RefreshCw,
  FileText,
  FileCode,
  ArrowRight,
  Ban,
  Ship,
  Package,
  Landmark,
  ChevronLeft,
  ChevronRight,
} from 'lucide-react';
import { toast } from 'react-toastify';
import api from '../../api/axiosConfig';
import { Breadcrumb } from '../../components/layout/breadcrumbUtils';
import TableSkeleton from '../../components/ui/TableSkeleton';
import Modal from '../../components/ui/Modal';
import { REACT_SELECT_CUSTOM_STYLES } from '../../components/ui/InputFields';
import {
  filterAndPaginateImportacoes,
  formatCountLabel,
  validateCancelJustificativa,
} from '../../utils/importacaoUiHelpers';

const STATUS_META = {
  rascunho: {
    label: 'Rascunho',
    className: 'bg-gray-100 text-gray-700 border-gray-300',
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

const STATUS_OPTIONS = [
  { value: '', label: 'Todos os status' },
  { value: 'rascunho', label: 'Rascunho' },
  { value: 'conferencia', label: 'Em conferência' },
  { value: 'pronto_emissao', label: 'Pronto para emissão' },
  { value: 'nfe_emitida', label: 'NF-e emitida' },
  { value: 'cancelado', label: 'Cancelado' },
];

const MODALIDADE_LABELS = {
  DI: 'DI (Siscomex)',
  DUIMP: 'DUIMP (Portal Único)',
  SIMPLIFICADA_COURIER: 'Simplificada / Courier',
  CONTA_ORDEM_ENCOMENDA: 'Conta e Ordem / Encomenda',
};

const MODALIDADE_OPTIONS = [
  { value: '', label: 'Todas as modalidades' },
  { value: 'DI', label: 'DI (Siscomex)' },
  { value: 'DUIMP', label: 'DUIMP (Portal Único)' },
  { value: 'SIMPLIFICADA_COURIER', label: 'Simplificada / Courier' },
  { value: 'CONTA_ORDEM_ENCOMENDA', label: 'Conta e Ordem / Encomenda' },
];

const PAGE_SIZE_OPTIONS = [10, 20, 50];

const formatBRL = (val) =>
  new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' }).format(Number(val || 0));

const formatNum = (val, decimals = 4) =>
  new Intl.NumberFormat('pt-BR', {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  }).format(Number(val || 0));

const buildPaginationPages = (currentPage, totalPages) => {
  const pages = [];
  const delta = 2;
  const left = Math.max(2, currentPage - delta);
  const right = Math.min(totalPages - 1, currentPage + delta);

  pages.push(1);
  if (left > 2) pages.push('...');
  for (let i = left; i <= right; i += 1) pages.push(i);
  if (right < totalPages - 1) pages.push('...');
  if (totalPages > 1) pages.push(totalPages);

  return pages;
};

const ImportacoesList = () => {
  const navigate = useNavigate();
  const outletContext = useOutletContext();
  const setPageHeader = outletContext?.setPageHeader;

  const [processos, setProcessos] = useState([]);
  const [fornecedoresMap, setFornecedoresMap] = useState({});
  const [loading, setLoading] = useState(true);
  const [searchTerm, setSearchTerm] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [modalidadeFilter, setModalidadeFilter] = useState('');
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);

  // Modal de cancelamento / estorno
  const [cancelTarget, setCancelTarget] = useState(null);
  const [justificativa, setJustificativa] = useState('');
  const [cancelling, setCancelling] = useState(false);

  const breadcrumbCrumbs = useMemo(
    () => [
      { label: 'Home', path: '/dashboard' },
      { label: 'Notas Fiscais', path: '/notas_fiscais' },
      { label: 'Processos de Importação', path: null },
    ],
    [],
  );

  useEffect(() => {
    if (setPageHeader) {
      setPageHeader({
        title: 'Processos de Importação',
        crumbs: breadcrumbCrumbs,
      });
    }
  }, [breadcrumbCrumbs, setPageHeader]);

  const fetchData = useCallback(async () => {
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
  }, [statusFilter]);

  useEffect(() => {
    fetchData();
  }, [fetchData]);

  const enrichedProcessos = useMemo(
    () =>
      processos.map((proc) => {
        const forn = fornecedoresMap[proc.id_fornecedor];
        if (!forn) return proc;
        return {
          ...proc,
          fornecedor: proc.fornecedor || forn,
          fornecedor_nome: proc.fornecedor_nome || forn.nome_razao || '',
        };
      }),
    [processos, fornecedoresMap],
  );

  const paginatedResult = useMemo(
    () =>
      filterAndPaginateImportacoes(enrichedProcessos, {
        search: searchTerm,
        status: statusFilter,
        modalidade: modalidadeFilter,
        page,
        pageSize,
      }),
    [enrichedProcessos, searchTerm, statusFilter, modalidadeFilter, page, pageSize],
  );

  const paginationPages = useMemo(
    () => buildPaginationPages(paginatedResult.currentPage, paginatedResult.totalPages),
    [paginatedResult.currentPage, paginatedResult.totalPages],
  );

  const cancelValidation = useMemo(
    () => validateCancelJustificativa(justificativa, cancelTarget?.status),
    [justificativa, cancelTarget?.status],
  );

  const selectStyles = useMemo(() => REACT_SELECT_CUSTOM_STYLES(), []);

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

  const handleConfirmCancel = async () => {
    if (!cancelTarget || !cancelValidation.valid) return;
    setCancelling(true);
    try {
      await api.post(`/importacoes/${cancelTarget.id_sequencial}/cancelar`, {
        justificativa: justificativa.trim(),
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
    <div className="bg-gray-100 min-h-screen p-8">
      <div className="container mx-auto">
        {/* Cabeçalho */}
        <div className="flex flex-col md:flex-row justify-between items-start md:items-center mb-6 gap-4">
          <div className="flex flex-col gap-1">
            <Breadcrumb crumbs={breadcrumbCrumbs} />
            <h1 className="text-2xl font-bold text-gray-800 tracking-tight">
              Processos de Importação
            </h1>
          </div>
        </div>

        {/* Barra de ações e filtros */}
        <div className="flex flex-wrap justify-between items-center gap-4 mb-6">
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => navigate('/importacoes/new')}
              className="flex items-center px-4 py-2 h-[38px] bg-green-600 text-white rounded-md shadow-sm hover:bg-green-700 text-sm font-medium transition-colors"
            >
              <Plus size={16} className="mr-2" />
              Novo processo de importação
            </button>

            <button
              type="button"
              onClick={fetchData}
              disabled={loading}
              aria-label="Atualizar lista de processos de importação"
              className="flex items-center px-4 py-2 h-[38px] bg-white border border-gray-300 text-gray-700 rounded-md shadow-sm hover:bg-gray-50 text-sm font-medium transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
            >
              <RefreshCw size={16} className={`mr-2 ${loading ? 'animate-spin' : ''}`} />
              Atualizar
            </button>
          </div>

          <div className="flex flex-wrap items-center gap-2 w-full lg:w-auto">
            <div className="flex items-center bg-white rounded-md shadow-sm border border-gray-300 h-[38px] w-full sm:w-72 focus-within:border-blue-500 focus-within:ring-1 focus-within:ring-blue-500">
              <Search size={16} className="text-gray-400 ml-3 flex-shrink-0" aria-hidden="true" />
              <input
                type="text"
                value={searchTerm}
                onChange={(e) => {
                  setSearchTerm(e.target.value);
                  setPage(1);
                }}
                placeholder="Buscar por nº processo, DI/DUIMP ou fornecedor..."
                aria-label="Buscar processos de importação"
                className="w-full h-full px-2.5 text-sm text-gray-700 bg-transparent rounded-md focus:outline-none"
              />
            </div>

            <div className="w-full sm:w-48">
              <Select
                aria-label="Filtrar por status"
                options={STATUS_OPTIONS}
                value={STATUS_OPTIONS.find((opt) => opt.value === statusFilter) || STATUS_OPTIONS[0]}
                onChange={(option) => {
                  setStatusFilter(option?.value ?? '');
                  setPage(1);
                }}
                styles={selectStyles}
                isSearchable={false}
                menuPortalTarget={typeof document !== 'undefined' ? document.body : null}
              />
            </div>

            <div className="w-full sm:w-56">
              <Select
                aria-label="Filtrar por modalidade"
                options={MODALIDADE_OPTIONS}
                value={
                  MODALIDADE_OPTIONS.find((opt) => opt.value === modalidadeFilter) ||
                  MODALIDADE_OPTIONS[0]
                }
                onChange={(option) => {
                  setModalidadeFilter(option?.value ?? '');
                  setPage(1);
                }}
                styles={selectStyles}
                isSearchable={false}
                menuPortalTarget={typeof document !== 'undefined' ? document.body : null}
              />
            </div>
          </div>
        </div>

        {/* Tabela */}
        <div
          className={`bg-white rounded-lg shadow-md overflow-hidden transition-opacity ${
            loading && processos.length > 0 ? 'opacity-60' : 'opacity-100'
          }`}
        >
          <div className="overflow-x-auto">
            <table className="w-full min-w-max">
              <thead className="bg-gray-50">
                <tr className="border-b border-gray-200">
                  <th className="px-6 py-4 text-sm font-semibold text-gray-600 uppercase tracking-wider text-left">
                    Processo / DI-DUIMP
                  </th>
                  <th className="px-6 py-4 text-sm font-semibold text-gray-600 uppercase tracking-wider text-left">
                    Modalidade
                  </th>
                  <th className="px-6 py-4 text-sm font-semibold text-gray-600 uppercase tracking-wider text-left">
                    Fornecedor
                  </th>
                  <th className="px-6 py-4 text-sm font-semibold text-gray-600 uppercase tracking-wider text-right">
                    Moeda / PTAX
                  </th>
                  <th className="px-6 py-4 text-sm font-semibold text-gray-600 uppercase tracking-wider text-right">
                    Valor aduaneiro
                  </th>
                  <th className="px-6 py-4 text-sm font-semibold text-gray-600 uppercase tracking-wider text-right">
                    Total NF-e
                  </th>
                  <th className="px-6 py-4 text-sm font-semibold text-gray-600 uppercase tracking-wider text-center">
                    Status / integração
                  </th>
                  <th className="px-6 py-4 text-sm font-semibold text-gray-600 uppercase tracking-wider text-right">
                    Ações
                  </th>
                </tr>
              </thead>

              <tbody
                className={`bg-white divide-y divide-gray-200 transition-opacity duration-150 ${
                  loading && processos.length > 0 ? 'opacity-60 pointer-events-none' : 'opacity-100'
                }`}
              >
                {loading && processos.length === 0 ? (
                  <TableSkeleton columns={8} rows={10} />
                ) : paginatedResult.items.length === 0 ? (
                  <tr>
                    <td colSpan={8} className="px-6 py-12 text-center align-middle text-gray-500">
                      <div className="flex flex-col items-center justify-center">
                        <Ship className="w-10 h-10 text-gray-300 mx-auto mb-3" aria-hidden="true" />
                        <h3 className="text-sm font-semibold text-gray-800">
                          Nenhum processo encontrado
                        </h3>
                        <p className="text-xs text-gray-500 mt-1 mb-4">
                          {searchTerm || statusFilter || modalidadeFilter
                            ? 'Ajuste os filtros aplicados ou limpe a busca.'
                            : 'Inicie um novo processo importando um XML de DI/DUIMP ou preenchendo manualmente.'}
                        </p>
                        {!searchTerm && !statusFilter && !modalidadeFilter && (
                          <button
                            type="button"
                            onClick={() => navigate('/importacoes/new')}
                            className="inline-flex items-center gap-1.5 px-4 py-2 text-sm font-medium text-white bg-green-600 rounded-md shadow-sm hover:bg-green-700 transition-colors"
                          >
                            <Plus size={16} />
                            Criar primeiro processo
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ) : (
                  paginatedResult.items.map((proc) => {
                    const statusInfo = STATUS_META[proc.status] || STATUS_META.rascunho;
                    const forn = proc.fornecedor || fornecedoresMap[proc.id_fornecedor];
                    const isReadOnlyProcess =
                      proc.status === 'nfe_emitida' || proc.status === 'cancelado';
                    const openTooltip = isReadOnlyProcess
                      ? 'Visualizar processo'
                      : 'Continuar conferência';
                    const procLabel = proc.numero_processo || `#${proc.id_sequencial}`;

                    return (
                      <tr
                        key={proc.id_sequencial}
                        style={{ height: '53px' }}
                        className="border-b border-gray-200 hover:bg-gray-50 transition-colors"
                      >
                        <td className="px-6 py-2 whitespace-nowrap text-sm">
                          <div className="font-semibold text-gray-900">{proc.numero_processo}</div>
                          <div className="text-xs text-gray-500 font-mono">
                            {proc.numero_di
                              ? `DI/DUIMP: ${proc.numero_di}`
                              : `ID #${proc.id_sequencial}`}
                          </div>
                        </td>

                        <td className="px-6 py-2 whitespace-nowrap text-sm text-gray-700">
                          {MODALIDADE_LABELS[proc.modalidade] || proc.modalidade}
                        </td>

                        <td className="px-6 py-2 whitespace-nowrap text-sm">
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

                        <td className="px-6 py-2 whitespace-nowrap text-sm text-right tabular-nums text-gray-700">
                          <span className="font-medium">{proc.moeda || 'USD'}</span>{' '}
                          <span className="text-gray-500">{formatNum(proc.taxa_cambio, 4)}</span>
                        </td>

                        <td className="px-6 py-2 whitespace-nowrap text-sm text-right tabular-nums text-gray-800">
                          {formatBRL(proc.total_valor_aduaneiro)}
                        </td>

                        <td className="px-6 py-2 whitespace-nowrap text-sm text-right tabular-nums font-semibold text-gray-900">
                          {formatBRL(proc.total_nf)}
                        </td>

                        <td className="px-6 py-2 whitespace-nowrap text-sm text-center">
                          <div className="inline-flex flex-col items-center gap-1">
                            <span
                              className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium border ${statusInfo.className}`}
                            >
                              {statusInfo.label}
                            </span>
                            {(proc.estoque_movimentado || proc.financeiro_gerado) && (
                              <div className="flex items-center gap-2 text-[11px] text-gray-600">
                                {proc.estoque_movimentado && (
                                  <span
                                    className="inline-flex items-center gap-1 text-emerald-700"
                                    title="Estoque movimentado"
                                  >
                                    <Package className="w-3 h-3" aria-hidden="true" />
                                    Estoque
                                  </span>
                                )}
                                {proc.financeiro_gerado && (
                                  <span
                                    className="inline-flex items-center gap-1 text-blue-700"
                                    title="Títulos financeiros gerados"
                                  >
                                    <Landmark className="w-3 h-3" aria-hidden="true" />
                                    Financeiro
                                  </span>
                                )}
                              </div>
                            )}
                          </div>
                        </td>

                        <td className="px-6 py-2 whitespace-nowrap text-sm text-right">
                          <div className="inline-flex items-center justify-end gap-1.5">
                            <button
                              type="button"
                              onClick={() => navigate(`/importacoes/${proc.id_sequencial}`)}
                              className="inline-flex items-center gap-1 px-2.5 py-1.5 text-xs font-medium text-teal-700 bg-teal-50 border border-teal-200 rounded-md hover:bg-teal-100 transition-colors"
                              title={openTooltip}
                              aria-label={`${openTooltip} ${procLabel}`}
                            >
                              {isReadOnlyProcess ? 'Abrir' : 'Continuar'}
                              <ArrowRight className="w-3.5 h-3.5" aria-hidden="true" />
                            </button>

                            {proc.id_pedido_nfe && proc.status === 'nfe_emitida' && (
                              <>
                                <button
                                  type="button"
                                  onClick={() => handleDownloadDanfe(proc)}
                                  className="p-1.5 text-gray-600 hover:text-blue-700 hover:bg-blue-50 rounded-md border border-gray-200 transition-colors"
                                  title="Baixar DANFE (PDF)"
                                  aria-label={`Baixar DANFE do processo ${procLabel}`}
                                >
                                  <FileText className="w-4 h-4" aria-hidden="true" />
                                </button>
                                <button
                                  type="button"
                                  onClick={() => handleDownloadXml(proc)}
                                  className="p-1.5 text-gray-600 hover:text-emerald-700 hover:bg-emerald-50 rounded-md border border-gray-200 transition-colors"
                                  title="Baixar XML autorizado"
                                  aria-label={`Baixar XML autorizado do processo ${procLabel}`}
                                >
                                  <FileCode className="w-4 h-4" aria-hidden="true" />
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
                                title="Cancelar ou estornar processo"
                                aria-label={`Cancelar processo ${procLabel}`}
                              >
                                <Ban className="w-4 h-4" aria-hidden="true" />
                              </button>
                            )}
                          </div>
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </div>

        {/* Paginação client-side */}
        {paginatedResult.totalItems > 0 && (
          <div className="flex flex-wrap items-center justify-between gap-4 mt-6">
            <div className="flex flex-wrap items-center gap-3 text-sm text-gray-500">
              {paginatedResult.totalPages > 1 ? (
                <span>
                  Mostrando{' '}
                  <span className="font-semibold text-gray-700">{paginatedResult.startIndex}</span> a{' '}
                  <span className="font-semibold text-gray-700">{paginatedResult.endIndex}</span> de{' '}
                  <span className="font-semibold text-gray-700">{paginatedResult.totalItems}</span>{' '}
                  registros
                </span>
              ) : (
                <span>
                  <span className="font-semibold text-gray-700">
                    {formatCountLabel(paginatedResult.totalItems, 'registro', 'registros')}
                  </span>
                </span>
              )}

              <div className="flex items-center gap-2">
                <label htmlFor="importacoes-page-size" className="text-xs text-gray-500">
                  Por página:
                </label>
                <select
                  id="importacoes-page-size"
                  aria-label="Registros por página"
                  value={pageSize}
                  onChange={(e) => {
                    setPageSize(Number(e.target.value));
                    setPage(1);
                  }}
                  className="h-[34px] px-2 text-sm text-gray-700 bg-white border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-1 focus:ring-blue-500 focus:border-blue-500"
                >
                  {PAGE_SIZE_OPTIONS.map((size) => (
                    <option key={size} value={size}>
                      {size}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            {paginatedResult.totalPages > 1 && (
              <div className="flex items-center gap-1">
                <button
                  type="button"
                  onClick={() => setPage((p) => Math.max(1, p - 1))}
                  disabled={paginatedResult.currentPage <= 1 || loading}
                  aria-label="Página anterior"
                  className="flex items-center gap-1 px-3 py-2 rounded-lg text-sm font-medium text-gray-600 hover:bg-gray-200/70 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
                >
                  <ChevronLeft size={16} aria-hidden="true" />
                  Anterior
                </button>

                <div className="flex items-center gap-1 mx-1">
                  {paginationPages.map((p, idx) =>
                    p === '...' ? (
                      <span
                        key={`ellipsis-${idx}`}
                        className="px-2 text-gray-400 text-sm select-none"
                      >
                        …
                      </span>
                    ) : (
                      <button
                        key={p}
                        type="button"
                        onClick={() => setPage(p)}
                        disabled={loading}
                        aria-label={`Página ${p}`}
                        aria-current={paginatedResult.currentPage === p ? 'page' : undefined}
                        className={`w-9 h-9 rounded-lg text-sm font-medium transition-colors ${
                          paginatedResult.currentPage === p
                            ? 'bg-teal-600 text-white shadow-sm'
                            : 'text-gray-600 hover:bg-gray-200/70 disabled:opacity-40 disabled:cursor-not-allowed'
                        }`}
                      >
                        {p}
                      </button>
                    ),
                  )}
                </div>

                <button
                  type="button"
                  onClick={() => setPage((p) => Math.min(paginatedResult.totalPages, p + 1))}
                  disabled={paginatedResult.currentPage >= paginatedResult.totalPages || loading}
                  aria-label="Próxima página"
                  className="flex items-center gap-1 px-3 py-2 rounded-lg text-sm font-medium text-gray-600 hover:bg-gray-200/70 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
                >
                  Próxima
                  <ChevronRight size={16} aria-hidden="true" />
                </button>
              </div>
            )}
          </div>
        )}

        {/* Modal de cancelamento / estorno */}
        <Modal
          isOpen={Boolean(cancelTarget)}
          onClose={() => {
            if (!cancelling) {
              setCancelTarget(null);
            }
          }}
          onConfirm={handleConfirmCancel}
          title="Cancelar processo de importação"
          confirmText="Confirmar cancelamento"
          cancelText="Voltar"
          variant="danger"
          isLoading={cancelling}
          confirmDisabled={!cancelValidation.valid}
        >
          <p className="text-sm text-gray-600">
            Deseja cancelar o processo{' '}
            <strong className="text-gray-900">{cancelTarget?.numero_processo}</strong>?
          </p>

          {cancelTarget?.status === 'nfe_emitida' && (
            <div className="mt-2.5 text-xs text-amber-800 bg-amber-50 border border-amber-200 rounded-md p-2.5">
              Como a NF-e já foi emitida, o cancelamento estornará as movimentações de estoque,
              restaurará o custo anterior dos produtos e cancelará os títulos financeiros
              vinculados.
            </div>
          )}

          <div className="mt-4">
            <label
              htmlFor="motivo-cancelamento"
              className="block text-xs font-semibold text-gray-700 mb-1"
            >
              Justificativa
            </label>
            <textarea
              id="motivo-cancelamento"
              rows={3}
              value={justificativa}
              onChange={(e) => setJustificativa(e.target.value)}
              disabled={cancelling}
              placeholder="Informe o motivo do cancelamento/estorno..."
              className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm text-gray-800 focus:outline-none focus:ring-2 focus:ring-red-500 focus:border-red-500 disabled:bg-gray-100"
            />
            <div className="mt-1.5 flex items-center justify-between gap-2 text-xs">
              <span className={cancelValidation.valid ? 'text-emerald-700' : 'text-amber-700'}>
                {cancelValidation.valid ? 'Justificativa válida.' : cancelValidation.message}
              </span>
              <span className="tabular-nums text-gray-500 flex-shrink-0">
                {cancelValidation.length}/{cancelValidation.minLength} mín.
              </span>
            </div>
          </div>
        </Modal>
      </div>
    </div>
  );
};

export default ImportacoesList;
