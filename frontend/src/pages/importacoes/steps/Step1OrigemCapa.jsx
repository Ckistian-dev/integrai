import React, { Fragment, useRef, useState } from 'react';
import { Dialog, Transition } from '@headlessui/react';
import {
  UploadCloud,
  FileCode2,
  Plus,
  Loader2,
  CheckCircle2,
  ArrowRight,
  Save,
  X,
  Globe,
} from 'lucide-react';
import { toast } from 'react-toastify';
import api from '../../../api/axiosConfig';
import { SEFAZ_FIELD_LIMITS, sanitizeSefazText } from '../../../utils/fiscalSanitizer';
import { parseFastApiErrors } from '../../../utils/fiscalFormHelpers';

const MOEDAS = ['USD', 'EUR', 'CNY', 'GBP', 'JPY', 'CHF', 'CAD', 'BRL'];

const Step1OrigemCapa = ({
  processo,
  setProcesso,
  fornecedores,
  onFornecedorCreated,
  onImported,
  onSave,
  onNext,
  saving,
  isReadOnly,
}) => {
  const fileInputRef = useRef(null);
  const [isDragging, setIsDragging] = useState(false);
  const [uploading, setUploading] = useState(false);

  // Modal de Cadastro Rápido de Fornecedor EX
  const [isFornecedorModalOpen, setIsFornecedorModalOpen] = useState(false);
  const [savingFornecedor, setSavingFornecedor] = useState(false);
  const [novoFornecedor, setNovoFornecedor] = useState({
    nome_razao: '',
    id_estrangeiro: '',
    codigo_pais: '1600',
    nome_pais: 'CHINA',
    cidade: '',
    email: '',
  });

  const handleFieldChange = (field, value) => {
    setProcesso((prev) => ({ ...prev, [field]: value }));
  };

  const handleFileUpload = async (file) => {
    if (!file || isReadOnly) return;
    setUploading(true);
    try {
      const formData = new FormData();
      formData.append('arquivo', file);
      if (processo.modalidade) formData.append('modalidade', processo.modalidade);
      if (processo.id_sequencial) formData.append('id_processo', String(processo.id_sequencial));

      const res = await api.post('/importacoes/importar-arquivo', formData, {
        headers: { 'Content-Type': 'multipart/form-data' },
      });
      onImported(res.data);
      toast.success(
        `Arquivo importado! ${(res.data.adicoes || []).length} adição(ões) e ${(res.data.itens || []).length} item(ns) extraídos.`
      );
    } catch (err) {
      toast.error(parseFastApiErrors(err.response?.data?.detail).summary || 'Falha ao ler arquivo DI/DUIMP.');
    } finally {
      setUploading(false);
    }
  };

  const handleDrop = (e) => {
    e.preventDefault();
    setIsDragging(false);
    const file = e.dataTransfer?.files?.[0];
    if (file) handleFileUpload(file);
  };

  const handleCreateFornecedorEX = async (e) => {
    e.preventDefault();
    const nomeRazao = sanitizeSefazText(novoFornecedor.nome_razao);
    if (!nomeRazao) {
      toast.warning('Informe a razão social do fornecedor.');
      return;
    }
    const idEstrangeiro = sanitizeSefazText(novoFornecedor.id_estrangeiro, {
      maxLength: SEFAZ_FIELD_LIMITS.idEstrangeiro,
    }).replace(/\s+/g, '');
    if (idEstrangeiro && idEstrangeiro.length < 5) {
      toast.warning('ID Estrangeiro deve ter entre 5 e 20 caracteres quando preenchido.');
      return;
    }
    setSavingFornecedor(true);
    try {
      const res = await api.post('/generic/cadastros', {
        tipo_pessoa: 'juridica',
        tipo_cadastro: 'fornecedor',
        estado: 'EX',
        nome_razao: nomeRazao,
        id_estrangeiro: idEstrangeiro || null,
        codigo_pais: sanitizeSefazText(novoFornecedor.codigo_pais, { maxLength: 4 }) || null,
        nome_pais: sanitizeSefazText(novoFornecedor.nome_pais) || null,
        cidade: sanitizeSefazText(novoFornecedor.cidade) || null,
        email: sanitizeSefazText(novoFornecedor.email, { maxLength: SEFAZ_FIELD_LIMITS.email }) || null,
        situacao: true,
      });
      const created = res.data;
      onFornecedorCreated({
        id_sequencial: created.id_sequencial,
        nome_razao: created.nome_razao,
        cpf_cnpj: created.cpf_cnpj,
        estado: 'EX',
        id_estrangeiro: created.id_estrangeiro,
      });
      handleFieldChange('id_fornecedor', created.id_sequencial);
      toast.success(`Fornecedor ${created.nome_razao} (EX) cadastrado!`);
      setIsFornecedorModalOpen(false);
      setNovoFornecedor({
        nome_razao: '',
        id_estrangeiro: '',
        codigo_pais: '1600',
        nome_pais: 'CHINA',
        cidade: '',
        email: '',
      });
    } catch (err) {
      toast.error(parseFastApiErrors(err.response?.data?.detail).summary || 'Erro ao cadastrar fornecedor EX.');
    } finally {
      setSavingFornecedor(false);
    }
  };

  const hasExtracted = Boolean(
    processo.numero_di || (processo.adicoes && processo.adicoes.length > 0) || (processo.itens && processo.itens.length > 0)
  );

  // Ordena fornecedores EX primeiro para facilitar seleção
  const fornecedoresOrdenados = [...fornecedores].sort((a, b) => {
    const aEx = a.estado === 'EX' ? 0 : 1;
    const bEx = b.estado === 'EX' ? 0 : 1;
    if (aEx !== bEx) return aEx - bEx;
    return String(a.nome_razao || '').localeCompare(String(b.nome_razao || ''));
  });

  return (
    <div className="space-y-6">
      {/* Zona de Drag-and-Drop DI / DUIMP */}
      <div
        onDragOver={(e) => {
          e.preventDefault();
          if (!isReadOnly) setIsDragging(true);
        }}
        onDragLeave={() => setIsDragging(false)}
        onDrop={handleDrop}
        className={`border-2 border-dashed rounded-xl p-6 transition-colors text-center ${
          isReadOnly
            ? 'border-gray-200 bg-gray-50 opacity-75 cursor-not-allowed'
            : isDragging
            ? 'border-teal-500 bg-teal-50/60'
            : 'border-gray-300 bg-gray-50/50 hover:border-teal-400'
        }`}
      >
        <input
          ref={fileInputRef}
          type="file"
          accept=".xml,.json"
          className="hidden"
          disabled={isReadOnly || uploading}
          onChange={(e) => {
            const file = e.target.files?.[0];
            if (file) handleFileUpload(file);
            e.target.value = '';
          }}
        />
        <div className="flex flex-col items-center gap-2">
          {uploading ? (
            <Loader2 className="w-8 h-8 text-teal-600 animate-spin" />
          ) : (
            <UploadCloud className="w-8 h-8 text-teal-600" />
          )}
          <div className="text-sm font-semibold text-gray-800">
            {uploading
              ? 'Processando arquivo DI / DUIMP...'
              : 'Importar XML da DI (Siscomex) ou JSON/XML da DUIMP'}
          </div>
          <p className="text-xs text-gray-500 max-w-lg">
            Arraste e solte o arquivo aqui para extrair automaticamente capa, adições, NCMs, alíquotas e itens, ou preencha os campos abaixo manualmente.
          </p>
          {!isReadOnly && (
            <button
              type="button"
              disabled={uploading}
              onClick={() => fileInputRef.current?.click()}
              className="mt-1 inline-flex items-center gap-1.5 px-3.5 py-1.5 text-xs font-semibold text-teal-700 bg-white border border-teal-300 rounded-lg hover:bg-teal-50 shadow-sm"
            >
              <FileCode2 className="w-4 h-4" />
              Selecionar Arquivo (.xml / .json)
            </button>
          )}
        </div>
      </div>

      {/* Resumo Imediato da Extração */}
      {hasExtracted && (
        <div className="bg-emerald-50/70 border border-emerald-200 rounded-xl p-4 flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-2.5">
            <CheckCircle2 className="w-5 h-5 text-emerald-600 flex-shrink-0" />
            <div>
              <div className="text-xs font-bold text-emerald-900 uppercase tracking-wide">
                Dados Extraídos / Carregados
              </div>
              <div className="text-sm text-emerald-800">
                {processo.numero_di ? `Documento: ${processo.numero_di} • ` : ''}
                <strong>{(processo.adicoes || []).length}</strong> adição(ões) •{' '}
                <strong>{(processo.itens || []).length}</strong> item(ns)
                {processo.local_desembaraco ? ` • ${processo.local_desembaraco}/${processo.uf_desembaraco || ''}` : ''}
              </div>
            </div>
          </div>
          <div className="text-xs font-medium text-emerald-700 tabular-nums">
            FOB Total ({processo.moeda}): {Number(processo.total_fob_moeda || 0).toFixed(2)}
          </div>
        </div>
      )}

      {/* Formulário da Capa do Processo */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
        <div>
          <label className="block text-xs font-semibold text-gray-700 mb-1">
            Nº do Processo *
          </label>
          <input
            type="text"
            maxLength={50}
            disabled={isReadOnly}
            value={processo.numero_processo || ''}
            onChange={(e) => handleFieldChange('numero_processo', e.target.value)}
            className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-teal-500 disabled:bg-gray-100"
          />
        </div>

        <div>
          <label className="block text-xs font-semibold text-gray-700 mb-1">
            Modalidade de Importação *
          </label>
          <select
            disabled={isReadOnly}
            value={processo.modalidade || 'DI'}
            onChange={(e) => handleFieldChange('modalidade', e.target.value)}
            className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm bg-white focus:outline-none focus:ring-2 focus:ring-teal-500 disabled:bg-gray-100"
          >
            <option value="DI">DI (Siscomex Tradicional)</option>
            <option value="DUIMP">DUIMP (Portal Único)</option>
            <option value="SIMPLIFICADA_COURIER">Simplificada / Courier</option>
            <option value="CONTA_ORDEM_ENCOMENDA">Conta e Ordem / Encomenda</option>
          </select>
        </div>

        <div>
          <label className="block text-xs font-semibold text-gray-700 mb-1">
            Nº DI / DUIMP
          </label>
          <input
            type="text"
            maxLength={SEFAZ_FIELD_LIMITS.nDI}
            disabled={isReadOnly}
            value={processo.numero_di || ''}
            onChange={(e) => handleFieldChange('numero_di', e.target.value)}
            placeholder="Ex: 24/1234567-8"
            className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm font-mono focus:outline-none focus:ring-2 focus:ring-teal-500 disabled:bg-gray-100"
          />
        </div>

        <div className="md:col-span-2">
          <div className="flex items-center justify-between mb-1">
            <label className="block text-xs font-semibold text-gray-700">
              Fornecedor / Exportador Estrangeiro (EX)
            </label>
            {!isReadOnly && (
              <button
                type="button"
                onClick={() => setIsFornecedorModalOpen(true)}
                className="inline-flex items-center gap-1 text-xs font-semibold text-teal-700 hover:text-teal-800"
              >
                <Plus className="w-3.5 h-3.5" />
                Cadastro Rápido EX
              </button>
            )}
          </div>
          <select
            disabled={isReadOnly}
            value={processo.id_fornecedor || ''}
            onChange={(e) =>
              handleFieldChange('id_fornecedor', e.target.value ? Number(e.target.value) : null)
            }
            className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm bg-white focus:outline-none focus:ring-2 focus:ring-teal-500 disabled:bg-gray-100"
          >
            <option value="">Selecione o fornecedor...</option>
            {fornecedoresOrdenados.map((f) => (
              <option key={f.id_sequencial} value={f.id_sequencial}>
                {f.estado === 'EX' ? '[EX] ' : `[${f.estado || 'BR'}] `}
                {f.nome_razao}
                {f.id_estrangeiro ? ` (${f.id_estrangeiro})` : ''}
              </option>
            ))}
          </select>
        </div>

        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="block text-xs font-semibold text-gray-700 mb-1">
              Moeda *
            </label>
            <select
              disabled={isReadOnly}
              value={processo.moeda || 'USD'}
              onChange={(e) => handleFieldChange('moeda', e.target.value)}
              className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm bg-white focus:outline-none focus:ring-2 focus:ring-teal-500 disabled:bg-gray-100"
            >
              {MOEDAS.map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-xs font-semibold text-gray-700 mb-1">
              Taxa PTAX *
            </label>
            <input
              type="number"
              step="0.0001"
              min="0"
              disabled={isReadOnly}
              value={processo.taxa_cambio ?? ''}
              onChange={(e) => handleFieldChange('taxa_cambio', e.target.value)}
              className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm text-right tabular-nums focus:outline-none focus:ring-2 focus:ring-teal-500 disabled:bg-gray-100"
            />
          </div>
        </div>

        <div className="md:col-span-3">
          <label className="block text-xs font-semibold text-gray-700 mb-1">
            Observações Gerais / Informações Complementares
          </label>
          <textarea
            rows={2}
            disabled={isReadOnly}
            value={processo.observacoes || ''}
            onChange={(e) => handleFieldChange('observacoes', e.target.value)}
            placeholder="Referência do embarque, BL/AWB, container, etc."
            className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-teal-500 disabled:bg-gray-100"
          />
        </div>
      </div>

      {/* Rodapé de Ações */}
      <div className="flex items-center justify-end gap-2.5 pt-4 border-t border-gray-200">
        {!isReadOnly && (
          <button
            type="button"
            disabled={saving}
            onClick={onSave}
            className="inline-flex items-center gap-1.5 px-4 py-2 text-sm font-medium text-gray-700 bg-white border border-gray-300 rounded-lg hover:bg-gray-50 disabled:opacity-60"
          >
            {saving ? <Loader2 className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
            Salvar Rascunho
          </button>
        )}
        <button
          type="button"
          disabled={saving}
          onClick={onNext}
          className="inline-flex items-center gap-1.5 px-4 py-2 text-sm font-semibold text-white bg-teal-600 rounded-lg hover:bg-teal-700 disabled:opacity-60"
        >
          Próxima Etapa: Aduana & Despesas
          <ArrowRight className="w-4 h-4" />
        </button>
      </div>

      {/* Modal Cadastro Rápido Fornecedor EX */}
      <Transition.Root show={isFornecedorModalOpen} as={Fragment}>
        <Dialog as="div" className="relative z-50" onClose={() => setIsFornecedorModalOpen(false)}>
          <Transition.Child
            as={Fragment}
            enter="ease-out duration-200"
            enterFrom="opacity-0"
            enterTo="opacity-100"
            leave="ease-in duration-150"
            leaveFrom="opacity-100"
            leaveTo="opacity-0"
          >
            <div className="fixed inset-0 bg-gray-900/40" />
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
                <Dialog.Panel className="w-full max-w-lg rounded-xl bg-white p-6 shadow-xl border border-gray-200">
                  <div className="flex items-center justify-between mb-4">
                    <div className="flex items-center gap-2 text-gray-900">
                      <Globe className="w-5 h-5 text-teal-600" />
                      <Dialog.Title className="text-base font-bold">
                        Cadastro Rápido de Fornecedor Exterior (EX)
                      </Dialog.Title>
                    </div>
                    <button
                      type="button"
                      onClick={() => setIsFornecedorModalOpen(false)}
                      className="text-gray-400 hover:text-gray-600"
                    >
                      <X className="w-5 h-5" />
                    </button>
                  </div>

                  <form onSubmit={handleCreateFornecedorEX} className="space-y-3">
                    <div>
                      <label className="block text-xs font-semibold text-gray-700 mb-1">
                        Razão Social / Nome do Exportador *
                      </label>
                      <input
                        type="text"
                        required
                        value={novoFornecedor.nome_razao}
                        onChange={(e) =>
                          setNovoFornecedor((p) => ({ ...p, nome_razao: e.target.value }))
                        }
                        placeholder="Ex: SHENZHEN TECH CO., LTD"
                        className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-teal-500"
                      />
                    </div>

                    <div className="grid grid-cols-2 gap-3">
                      <div>
                        <label className="block text-xs font-semibold text-gray-700 mb-1">
                          ID Estrangeiro (Tax ID / Passport)
                        </label>
                        <input
                          type="text"
                          maxLength={SEFAZ_FIELD_LIMITS.idEstrangeiro}
                          value={novoFornecedor.id_estrangeiro}
                          onChange={(e) =>
                            setNovoFornecedor((p) => ({ ...p, id_estrangeiro: e.target.value }))
                          }
                          placeholder="Opcional"
                          className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-teal-500"
                        />
                      </div>
                      <div>
                        <label className="block text-xs font-semibold text-gray-700 mb-1">
                          Código País BACEN (4 dígitos)
                        </label>
                        <input
                          type="text"
                          maxLength={4}
                          value={novoFornecedor.codigo_pais}
                          onChange={(e) =>
                            setNovoFornecedor((p) => ({ ...p, codigo_pais: e.target.value }))
                          }
                          placeholder="1600 (China) / 2496 (EUA)"
                          className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-teal-500"
                        />
                      </div>
                    </div>

                    <div className="grid grid-cols-2 gap-3">
                      <div>
                        <label className="block text-xs font-semibold text-gray-700 mb-1">
                          País
                        </label>
                        <input
                          type="text"
                          value={novoFornecedor.nome_pais}
                          onChange={(e) =>
                            setNovoFornecedor((p) => ({ ...p, nome_pais: e.target.value }))
                          }
                          className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-teal-500"
                        />
                      </div>
                      <div>
                        <label className="block text-xs font-semibold text-gray-700 mb-1">
                          Cidade
                        </label>
                        <input
                          type="text"
                          value={novoFornecedor.cidade}
                          onChange={(e) =>
                            setNovoFornecedor((p) => ({ ...p, cidade: e.target.value }))
                          }
                          className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-teal-500"
                        />
                      </div>
                    </div>

                    <div className="flex justify-end gap-2 pt-3 border-t border-gray-100">
                      <button
                        type="button"
                        onClick={() => setIsFornecedorModalOpen(false)}
                        className="px-4 py-2 text-sm font-medium text-gray-700 bg-white border border-gray-300 rounded-lg hover:bg-gray-50"
                      >
                        Cancelar
                      </button>
                      <button
                        type="submit"
                        disabled={savingFornecedor}
                        className="inline-flex items-center gap-1.5 px-4 py-2 text-sm font-semibold text-white bg-teal-600 rounded-lg hover:bg-teal-700 disabled:opacity-60"
                      >
                        {savingFornecedor && <Loader2 className="w-4 h-4 animate-spin" />}
                        Cadastrar Fornecedor EX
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

export default Step1OrigemCapa;
