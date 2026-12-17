import React, { Fragment, useMemo, useRef, useState } from 'react';
import { Dialog, Transition } from '@headlessui/react';
import Select from 'react-select';
import { IMaskInput } from 'react-imask';
import {
  UploadCloud,
  FileCode2,
  Plus,
  Loader2,
  CheckCircle2,
  X,
  Globe,
} from 'lucide-react';
import { toast } from 'react-toastify';
import api from '../../../api/axiosConfig';
import { MASKS, REACT_SELECT_CUSTOM_STYLES } from '../../../components/ui/InputFields';
import { SEFAZ_FIELD_LIMITS, sanitizeSefazText } from '../../../utils/fiscalSanitizer';
import { parseFastApiErrors } from '../../../utils/fiscalFormHelpers';
import {
  formatApiDecimalToBr,
  formatCountLabel,
  parseDecimalBrToApi,
} from '../../../utils/importacaoUiHelpers';

const MOEDAS = ['USD', 'EUR', 'CNY', 'GBP', 'JPY', 'CHF', 'CAD', 'BRL'];

const INPUT_CLASS =
  'w-full h-[38px] px-3 rounded-md border border-gray-300 text-sm text-gray-800 bg-white focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 disabled:bg-gray-100';
const LABEL_CLASS = 'block text-sm font-medium text-gray-700 mb-1.5';

const Step1OrigemCapa = ({
  processo,
  setProcesso,
  fornecedores,
  onFornecedorCreated,
  onImported,
  isReadOnly,
}) => {
  const fileInputRef = useRef(null);
  const [isDragging, setIsDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [isCambioFocused, setIsCambioFocused] = useState(false);
  const [cambioDraft, setCambioDraft] = useState('');
  const [localFornecedores, setLocalFornecedores] = useState([]);

  // Modal de cadastro rápido de fornecedor EX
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
      const adicoesCount = (res.data.adicoes || []).length;
      const itensCount = (res.data.itens || []).length;
      toast.success(
        `Arquivo importado: ${formatCountLabel(adicoesCount, 'adição', 'adições')} e ${formatCountLabel(itensCount, 'item', 'itens')}.`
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

  const handleCloseFornecedorModal = () => {
    if (savingFornecedor) return;
    setIsFornecedorModalOpen(false);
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
      toast.warning('Identificação fiscal no exterior deve ter entre 5 e 20 caracteres quando preenchida.');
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
      const createdFornecedor = {
        id_sequencial: created.id_sequencial,
        nome_razao: created.nome_razao,
        cpf_cnpj: created.cpf_cnpj,
        estado: 'EX',
        id_estrangeiro: created.id_estrangeiro,
      };
      setLocalFornecedores((prev) => {
        if (prev.some((item) => Number(item.id_sequencial) === Number(createdFornecedor.id_sequencial))) {
          return prev;
        }
        return [...prev, createdFornecedor];
      });
      onFornecedorCreated(createdFornecedor);
      handleFieldChange('id_fornecedor', created.id_sequencial);
      toast.success(`Fornecedor ${created.nome_razao} (EX) cadastrado.`);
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

  // Combina fornecedores recebidos com eventuais recém-criados e ordena EX primeiro
  const fornecedorOptions = useMemo(() => {
    const mergedMap = new Map();
    [...(fornecedores || []), ...localFornecedores].forEach((f) => {
      if (f && f.id_sequencial !== undefined && f.id_sequencial !== null) {
        mergedMap.set(Number(f.id_sequencial), f);
      }
    });
    const ordenados = Array.from(mergedMap.values()).sort((a, b) => {
      const aEx = a.estado === 'EX' ? 0 : 1;
      const bEx = b.estado === 'EX' ? 0 : 1;
      if (aEx !== bEx) return aEx - bEx;
      return String(a.nome_razao || '').localeCompare(String(b.nome_razao || ''));
    });

    return ordenados.map((f) => ({
      value: Number(f.id_sequencial),
      label: `${f.estado === 'EX' ? '[EX]' : `[${f.estado || 'BR'}]`} ${f.nome_razao}${
        f.id_estrangeiro ? ` (${f.id_estrangeiro})` : ''
      }`,
    }));
  }, [fornecedores, localFornecedores]);

  const selectedFornecedorOption = useMemo(() => {
    if (!processo.id_fornecedor) return null;
    const targetId = Number(processo.id_fornecedor);
    return (
      fornecedorOptions.find((opt) => Number(opt.value) === targetId) || {
        value: targetId,
        label: `Fornecedor #${targetId}`,
      }
    );
  }, [fornecedorOptions, processo.id_fornecedor]);

  const formattedCambio = useMemo(() => {
    if (processo.taxa_cambio === '' || processo.taxa_cambio === null || processo.taxa_cambio === undefined) {
      return '';
    }
    return formatApiDecimalToBr(processo.taxa_cambio, 4);
  }, [processo.taxa_cambio]);

  const adicoesCount = (processo.adicoes || []).length;
  const itensCount = (processo.itens || []).length;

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
              ? 'Processando arquivo DI/DUIMP...'
              : 'Importar DI (Siscomex) ou DUIMP'}
          </div>
          <p className="text-xs text-gray-500 max-w-lg">
            Arraste e solte o arquivo para preencher capa, adições, NCMs, alíquotas e itens automaticamente, ou preencha os campos manualmente.
          </p>
          {!isReadOnly && (
            <button
              type="button"
              disabled={uploading}
              onClick={() => fileInputRef.current?.click()}
              className="mt-1 inline-flex items-center gap-1.5 px-3.5 py-1.5 text-xs font-semibold text-teal-700 bg-white border border-teal-300 rounded-lg hover:bg-teal-50 shadow-sm"
            >
              <FileCode2 className="w-4 h-4" />
              Selecionar arquivo (.xml / .json)
            </button>
          )}
        </div>
      </div>

      {/* Resumo imediato da extração */}
      {hasExtracted && (
        <div className="bg-emerald-50/70 border border-emerald-200 rounded-xl p-4 flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-2.5">
            <CheckCircle2 className="w-5 h-5 text-emerald-600 flex-shrink-0" />
            <div>
              <div className="text-xs font-bold text-emerald-900 uppercase tracking-wide">
                Dados extraídos
              </div>
              <div className="text-sm text-emerald-800">
                {processo.numero_di ? `Documento: ${processo.numero_di} • ` : ''}
                {formatCountLabel(adicoesCount, 'adição', 'adições')} •{' '}
                {formatCountLabel(itensCount, 'item', 'itens')}
                {processo.local_desembaraco ? ` • ${processo.local_desembaraco}/${processo.uf_desembaraco || ''}` : ''}
              </div>
            </div>
          </div>
          <div className="text-xs font-medium text-emerald-700 tabular-nums">
            FOB total ({processo.moeda || 'USD'}): {formatApiDecimalToBr(Number(processo.total_fob_moeda || 0), 2)}
          </div>
        </div>
      )}

      {/* Formulário da capa do processo */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
        <div>
          <label htmlFor="step1-numero-processo" className={LABEL_CLASS}>
            Nº do processo <span className="text-red-500">*</span>
          </label>
          <input
            id="step1-numero-processo"
            type="text"
            maxLength={50}
            disabled={isReadOnly}
            value={processo.numero_processo || ''}
            onChange={(e) => handleFieldChange('numero_processo', e.target.value)}
            className={INPUT_CLASS}
          />
        </div>

        <div>
          <label htmlFor="step1-modalidade" className={LABEL_CLASS}>
            Modalidade de importação <span className="text-red-500">*</span>
          </label>
          <select
            id="step1-modalidade"
            disabled={isReadOnly}
            value={processo.modalidade || 'DI'}
            onChange={(e) => handleFieldChange('modalidade', e.target.value)}
            className={INPUT_CLASS}
          >
            <option value="DI">DI (Siscomex tradicional)</option>
            <option value="DUIMP">DUIMP (Portal Único)</option>
            <option value="SIMPLIFICADA_COURIER">Simplificada / Courier</option>
            <option value="CONTA_ORDEM_ENCOMENDA">Conta e ordem / Encomenda</option>
          </select>
        </div>

        <div>
          <label htmlFor="step1-numero-di" className={LABEL_CLASS}>
            Nº DI / DUIMP
          </label>
          <input
            id="step1-numero-di"
            type="text"
            maxLength={SEFAZ_FIELD_LIMITS.nDI}
            disabled={isReadOnly}
            value={processo.numero_di || ''}
            onChange={(e) => handleFieldChange('numero_di', e.target.value)}
            placeholder="Ex: 24/1234567-8"
            className={`${INPUT_CLASS} font-mono`}
          />
        </div>

        <div className="md:col-span-2">
          <div className="flex items-center justify-between mb-1.5">
            <label htmlFor="step1-fornecedor" className="block text-sm font-medium text-gray-700">
              Fornecedor / exportador estrangeiro
            </label>
            {!isReadOnly && (
              <button
                type="button"
                onClick={() => setIsFornecedorModalOpen(true)}
                className="inline-flex items-center gap-1 text-xs font-semibold text-teal-700 hover:text-teal-800"
              >
                <Plus className="w-3.5 h-3.5" />
                Cadastro rápido EX
              </button>
            )}
          </div>
          <Select
            inputId="step1-fornecedor"
            isDisabled={isReadOnly}
            isClearable
            isSearchable
            options={fornecedorOptions}
            value={selectedFornecedorOption}
            onChange={(option) =>
              handleFieldChange('id_fornecedor', option ? Number(option.value) : null)
            }
            placeholder="Selecione o fornecedor..."
            noOptionsMessage={() => 'Nenhum fornecedor encontrado'}
            menuPortalTarget={typeof document !== 'undefined' ? document.body : null}
            styles={REACT_SELECT_CUSTOM_STYLES()}
          />
        </div>

        <div className="grid grid-cols-2 gap-3">
          <div>
            <label htmlFor="step1-moeda" className={LABEL_CLASS}>
              Moeda <span className="text-red-500">*</span>
            </label>
            <select
              id="step1-moeda"
              disabled={isReadOnly}
              value={processo.moeda || 'USD'}
              onChange={(e) => handleFieldChange('moeda', e.target.value)}
              className={INPUT_CLASS}
            >
              {MOEDAS.map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label htmlFor="step1-taxa-cambio" className={LABEL_CLASS}>
              Taxa PTAX <span className="text-red-500">*</span>
            </label>
            <IMaskInput
              id="step1-taxa-cambio"
              {...MASKS['decimal:2']}
              scale={4}
              min={0}
              unmask={false}
              disabled={isReadOnly}
              value={isCambioFocused ? cambioDraft : formattedCambio}
              onFocus={() => {
                setIsCambioFocused(true);
                setCambioDraft(formattedCambio);
              }}
              onAccept={(val) => {
                if (isCambioFocused) {
                  setCambioDraft(val);
                }
                const nextApi = val === '' ? '' : parseDecimalBrToApi(val, 4);
                const prevApi =
                  processo.taxa_cambio === '' || processo.taxa_cambio === null || processo.taxa_cambio === undefined
                    ? ''
                    : parseDecimalBrToApi(processo.taxa_cambio, 4);
                if (nextApi !== prevApi) {
                  handleFieldChange('taxa_cambio', nextApi);
                }
              }}
              onBlur={() => {
                const normalized = cambioDraft.trim() === '' ? '' : parseDecimalBrToApi(cambioDraft, 4);
                const prevApi = parseDecimalBrToApi(processo.taxa_cambio ?? '', 4);
                setIsCambioFocused(false);
                if (normalized !== prevApi) {
                  handleFieldChange('taxa_cambio', normalized);
                }
              }}
              placeholder="0,0000"
              className={`${INPUT_CLASS} text-right tabular-nums`}
            />
          </div>
        </div>

        <div className="md:col-span-3">
          <label htmlFor="step1-observacoes" className={LABEL_CLASS}>
            Observações gerais
          </label>
          <textarea
            id="step1-observacoes"
            rows={2}
            disabled={isReadOnly}
            value={processo.observacoes || ''}
            onChange={(e) => handleFieldChange('observacoes', e.target.value)}
            placeholder="Referência do embarque, BL/AWB, contêiner, etc."
            className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm text-gray-800 bg-white focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 disabled:bg-gray-100"
          />
        </div>
      </div>

      {/* Modal cadastro rápido fornecedor EX */}
      <Transition.Root show={isFornecedorModalOpen} as={Fragment}>
        <Dialog as="div" className="relative z-50" onClose={handleCloseFornecedorModal}>
          <Transition.Child
            as={Fragment}
            enter="ease-out duration-200"
            enterFrom="opacity-0"
            enterTo="opacity-100"
            leave="ease-in duration-150"
            leaveFrom="opacity-100"
            leaveTo="opacity-0"
          >
            <div className="fixed inset-0 bg-gray-900 bg-opacity-70 backdrop-blur-sm transition-opacity" />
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
                        Cadastro rápido de fornecedor estrangeiro
                      </Dialog.Title>
                    </div>
                    <button
                      type="button"
                      disabled={savingFornecedor}
                      onClick={handleCloseFornecedorModal}
                      aria-label="Fechar modal"
                      className="text-gray-400 hover:text-gray-600 disabled:opacity-50"
                    >
                      <span className="sr-only">Fechar modal</span>
                      <X className="w-5 h-5" />
                    </button>
                  </div>

                  <form onSubmit={handleCreateFornecedorEX} className="space-y-3">
                    <div>
                      <label htmlFor="ex-nome-razao" className={LABEL_CLASS}>
                        Razão social / nome do exportador <span className="text-red-500">*</span>
                      </label>
                      <input
                        id="ex-nome-razao"
                        type="text"
                        required
                        value={novoFornecedor.nome_razao}
                        onChange={(e) =>
                          setNovoFornecedor((p) => ({ ...p, nome_razao: e.target.value }))
                        }
                        placeholder="Ex: SHENZHEN TECH CO., LTD"
                        className={INPUT_CLASS}
                      />
                    </div>

                    <div className="grid grid-cols-2 gap-3">
                      <div>
                        <label htmlFor="ex-id-estrangeiro" className={LABEL_CLASS}>
                          Identificação fiscal no exterior
                        </label>
                        <input
                          id="ex-id-estrangeiro"
                          type="text"
                          maxLength={SEFAZ_FIELD_LIMITS.idEstrangeiro}
                          value={novoFornecedor.id_estrangeiro}
                          onChange={(e) =>
                            setNovoFornecedor((p) => ({ ...p, id_estrangeiro: e.target.value }))
                          }
                          placeholder="Opcional"
                          className={INPUT_CLASS}
                        />
                      </div>
                      <div>
                        <label htmlFor="ex-codigo-pais" className={LABEL_CLASS}>
                          Código país BACEN (4 dígitos)
                        </label>
                        <input
                          id="ex-codigo-pais"
                          type="text"
                          maxLength={4}
                          value={novoFornecedor.codigo_pais}
                          onChange={(e) =>
                            setNovoFornecedor((p) => ({ ...p, codigo_pais: e.target.value }))
                          }
                          placeholder="1600 (China) / 2496 (EUA)"
                          className={INPUT_CLASS}
                        />
                      </div>
                    </div>

                    <div className="grid grid-cols-2 gap-3">
                      <div>
                        <label htmlFor="ex-nome-pais" className={LABEL_CLASS}>
                          País
                        </label>
                        <input
                          id="ex-nome-pais"
                          type="text"
                          value={novoFornecedor.nome_pais}
                          onChange={(e) =>
                            setNovoFornecedor((p) => ({ ...p, nome_pais: e.target.value }))
                          }
                          className={INPUT_CLASS}
                        />
                      </div>
                      <div>
                        <label htmlFor="ex-cidade" className={LABEL_CLASS}>
                          Cidade
                        </label>
                        <input
                          id="ex-cidade"
                          type="text"
                          value={novoFornecedor.cidade}
                          onChange={(e) =>
                            setNovoFornecedor((p) => ({ ...p, cidade: e.target.value }))
                          }
                          className={INPUT_CLASS}
                        />
                      </div>
                    </div>

                    <div>
                      <label htmlFor="ex-email" className={LABEL_CLASS}>
                        E-mail
                      </label>
                      <input
                        id="ex-email"
                        type="email"
                        maxLength={60}
                        value={novoFornecedor.email}
                        onChange={(e) =>
                          setNovoFornecedor((p) => ({ ...p, email: e.target.value }))
                        }
                        placeholder="contato@exportador.com"
                        className={INPUT_CLASS}
                      />
                    </div>

                    <div className="flex justify-end gap-2 pt-3 border-t border-gray-100">
                      <button
                        type="button"
                        disabled={savingFornecedor}
                        onClick={handleCloseFornecedorModal}
                        className="px-4 py-2 text-sm font-medium text-gray-700 bg-white border border-gray-300 rounded-lg hover:bg-gray-50 disabled:opacity-50"
                      >
                        Cancelar
                      </button>
                      <button
                        type="submit"
                        disabled={savingFornecedor}
                        className="inline-flex items-center gap-1.5 px-4 py-2 text-sm font-semibold text-white bg-teal-600 rounded-lg hover:bg-teal-700 disabled:opacity-60"
                      >
                        {savingFornecedor && <Loader2 className="w-4 h-4 animate-spin" />}
                        Cadastrar fornecedor EX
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
