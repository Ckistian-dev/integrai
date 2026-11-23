import React, { useMemo, useState } from 'react';
import {
  ArrowLeft,
  CheckCircle2,
  FileCode,
  FileText,
  Landmark,
  Loader2,
  Package,
  Send,
  AlertTriangle,
} from 'lucide-react';
import { toast } from 'react-toastify';
import api from '../../../api/axiosConfig';

const formatBRL = (val) =>
  new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' }).format(Number(val || 0));

const Step5IntegracaoEmissao = ({
  processo,
  setProcesso,
  fornecedores,
  planosContas,
  regrasTributarias,
  onPrev,
  onReload,
  isReadOnly,
}) => {
  const [emitting, setEmitting] = useState(false);
  const [emitResult, setEmitResult] = useState(null);

  const [idRegraTributaria, setIdRegraTributaria] = useState('');
  const [idClassificacaoContabil, setIdClassificacaoContabil] = useState('');
  const [idFornecedorReceita, setIdFornecedorReceita] = useState('');
  const [idFornecedorSefaz, setIdFornecedorSefaz] = useState('');
  const [idFornecedorDespachante, setIdFornecedorDespachante] = useState(
    processo.id_despachante ? String(processo.id_despachante) : ''
  );
  const [dataVencimento, setDataVencimento] = useState(
    new Date(Date.now() + 30 * 86400000).toISOString().slice(0, 10)
  );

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

  // Pré-visualização dos até 4 títulos financeiros gerados na autorização
  const titulosPrevistos = useMemo(() => {
    const valMercadoria = Number(processo.total_fob_brl || 0);
    const valFederal =
      Number(processo.total_ii || 0) +
      Number(processo.total_ipi || 0) +
      Number(processo.total_pis || 0) +
      Number(processo.total_cofins || 0);
    const valIcms = Number(processo.total_icms || 0) + Number(processo.total_fcp || 0);
    const valDesp =
      Number(processo.valor_frete_intl || 0) +
      Number(processo.valor_seguro_intl || 0) +
      Number(processo.valor_afrmm || 0) +
      Number(processo.valor_siscomex || 0) +
      Number(processo.valor_capatazia || 0) +
      Number(processo.valor_despachante || 0) +
      Number(processo.outras_despesas_aduaneiras || 0);

    return [
      {
        titulo: '1. Mercadoria (Fornecedor EX)',
        valor: valMercadoria,
        detalhe: 'Valor FOB convertido em BRL',
      },
      {
        titulo: '2. Tributos Federais (Receita Federal)',
        valor: valFederal,
        detalhe: 'II + IPI + PIS + COFINS',
      },
      {
        titulo: '3. ICMS + FCP (SEFAZ Estadual)',
        valor: valIcms,
        detalhe: 'Guia ICMS Importação',
      },
      {
        titulo: '4. Despesas Aduaneiras / Despachante',
        valor: valDesp,
        detalhe: 'Frete + Seguro + AFRMM + Siscomex + Capatazia + Despachante',
      },
    ];
  }, [processo]);

  const handleEmitirNFe = async () => {
    if (!processo.id_sequencial) {
      toast.error('Salve o processo antes de emitir a NF-e.');
      return;
    }
    if (!processo.itens || processo.itens.length === 0) {
      toast.error('O processo não possui itens para emissão.');
      return;
    }
    setEmitting(true);
    try {
      const payload = {
        id_regra_tributaria: idRegraTributaria ? Number(idRegraTributaria) : null,
        id_classificacao_contabil: idClassificacaoContabil ? Number(idClassificacaoContabil) : null,
        id_fornecedor_receita: idFornecedorReceita ? Number(idFornecedorReceita) : null,
        id_fornecedor_sefaz: idFornecedorSefaz ? Number(idFornecedorSefaz) : null,
        id_fornecedor_despachante: idFornecedorDespachante ? Number(idFornecedorDespachante) : null,
        data_vencimento: dataVencimento || null,
      };
      const res = await api.post(`/importacoes/${processo.id_sequencial}/emitir-nfe`, payload);
      setEmitResult(res.data);
      if (res.data?.processo) {
        setProcesso(res.data.processo);
      }
      if (res.data?.nfe?.success) {
        toast.success('NF-e de Importação autorizada! Estoque e Financeiro atualizados.');
      } else {
        toast.warning(res.data?.nfe?.message || 'NF-e enviada, verifique o retorno da SEFAZ.');
      }
      if (onReload) onReload();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Erro ao emitir NF-e de Importação.');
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
      toast.error(err.response?.data?.detail || 'Erro ao baixar DANFE.');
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
      toast.error(err.response?.data?.detail || 'Erro ao baixar XML.');
    }
  };

  const isEmitida = processo.status === 'nfe_emitida';

  return (
    <div className="space-y-6">
      {/* Banner de Sucesso quando já Emitida */}
      {isEmitida && (
        <div className="bg-emerald-50 border border-emerald-300 rounded-xl p-5 flex flex-col md:flex-row md:items-center md:justify-between gap-4">
          <div className="flex items-start gap-3">
            <CheckCircle2 className="w-6 h-6 text-emerald-600 flex-shrink-0 mt-0.5" />
            <div>
              <h3 className="text-base font-bold text-emerald-900">
                NF-e de Importação Emitida e Integrada
              </h3>
              <p className="text-xs text-emerald-800 mt-1">
                Pedido NF-e #{processo.id_pedido_nfe || '-'} • Total NF-e: <strong>{formatBRL(processo.total_nf)}</strong>
              </p>
              <div className="flex flex-wrap gap-3 mt-2 text-xs text-emerald-800">
                <span className="inline-flex items-center gap-1">
                  <Package className="w-3.5 h-3.5" />
                  Estoque: {processo.estoque_movimentado ? 'Movimentado (Custo Médio Atualizado)' : 'Pendente'}
                </span>
                <span className="inline-flex items-center gap-1">
                  <Landmark className="w-3.5 h-3.5" />
                  Financeiro: {processo.financeiro_gerado ? 'Contas a Pagar Geradas' : 'Pendente'}
                </span>
              </div>
            </div>
          </div>

          {processo.id_pedido_nfe && (
            <div className="flex items-center gap-2.5">
              <button
                type="button"
                onClick={handleDownloadDanfe}
                className="inline-flex items-center gap-1.5 px-4 py-2 text-sm font-semibold text-white bg-blue-600 rounded-lg hover:bg-blue-700 shadow-xs"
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

      {/* Pré-visualização dos 4 Títulos a Pagar */}
      <div>
        <h2 className="text-sm font-bold text-gray-900 uppercase tracking-wide mb-3">
          1. Previsão de Títulos no Contas a Pagar (Pós-Autorização)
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

      {/* Configuração Fiscal e Financeira para Emissão */}
      {!isReadOnly && (
        <div className="pt-4 border-t border-gray-200">
          <h2 className="text-sm font-bold text-gray-900 uppercase tracking-wide mb-3">
            2. Parâmetros de Emissão & Integração Financeira
          </h2>
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            <div>
              <label className="block text-xs font-semibold text-gray-700 mb-1">
                Regra Tributária (Opcional)
              </label>
              <select
                value={idRegraTributaria}
                onChange={(e) => setIdRegraTributaria(e.target.value)}
                className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm bg-white focus:outline-none focus:ring-2 focus:ring-teal-500"
              >
                <option value="">Usar configuração padrão da DI</option>
                {regrasOrdenadas.map((r) => (
                  <option key={r.id_sequencial || r.id} value={r.id_sequencial || r.id}>
                    {r.nome || r.tipo_operacao} ({r.localizacao_destino || 'Geral'})
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="block text-xs font-semibold text-gray-700 mb-1">
                Classificação Contábil (Plano de Contas)
              </label>
              <select
                value={idClassificacaoContabil}
                onChange={(e) => setIdClassificacaoContabil(e.target.value)}
                className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm bg-white focus:outline-none focus:ring-2 focus:ring-teal-500"
              >
                <option value="">Padrão automático (Importação)</option>
                {planosContas.map((p) => (
                  <option key={p.id_sequencial} value={p.id_sequencial}>
                    {p.grupo ? `${p.grupo} - ` : ''}{p.descricao}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="block text-xs font-semibold text-gray-700 mb-1">
                Vencimento Base dos Títulos
              </label>
              <input
                type="date"
                value={dataVencimento}
                onChange={(e) => setDataVencimento(e.target.value)}
                className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-teal-500"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold text-gray-700 mb-1">
                Favorecido: Receita Federal (Tributos Federais)
              </label>
              <select
                value={idFornecedorReceita}
                onChange={(e) => setIdFornecedorReceita(e.target.value)}
                className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm bg-white focus:outline-none focus:ring-2 focus:ring-teal-500"
              >
                <option value="">Automático (Receita Federal do Brasil)</option>
                {fornecedores.map((f) => (
                  <option key={f.id_sequencial} value={f.id_sequencial}>
                    {f.nome_razao}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="block text-xs font-semibold text-gray-700 mb-1">
                Favorecido: SEFAZ Estadual (ICMS)
              </label>
              <select
                value={idFornecedorSefaz}
                onChange={(e) => setIdFornecedorSefaz(e.target.value)}
                className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm bg-white focus:outline-none focus:ring-2 focus:ring-teal-500"
              >
                <option value="">Automático (SEFAZ Estadual)</option>
                {fornecedores.map((f) => (
                  <option key={f.id_sequencial} value={f.id_sequencial}>
                    {f.nome_razao}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="block text-xs font-semibold text-gray-700 mb-1">
                Favorecido: Despachante / Despesas
              </label>
              <select
                value={idFornecedorDespachante}
                onChange={(e) => setIdFornecedorDespachante(e.target.value)}
                className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm bg-white focus:outline-none focus:ring-2 focus:ring-teal-500"
              >
                <option value="">Automático (Despachante Aduaneiro)</option>
                {fornecedores.map((f) => (
                  <option key={f.id_sequencial} value={f.id_sequencial}>
                    {f.nome_razao}
                  </option>
                ))}
              </select>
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

      {/* Navegação & Emissão */}
      <div className="flex items-center justify-between pt-4 border-t border-gray-200">
        <button
          type="button"
          disabled={emitting}
          onClick={onPrev}
          className="inline-flex items-center gap-1.5 px-4 py-2 text-sm font-medium text-gray-700 bg-white border border-gray-300 rounded-lg hover:bg-gray-50"
        >
          <ArrowLeft className="w-4 h-4" />
          Voltar à Simulação
        </button>

        {!isReadOnly && (
          <button
            type="button"
            disabled={emitting}
            onClick={handleEmitirNFe}
            className="inline-flex items-center gap-2 px-5 py-2.5 text-sm font-semibold text-white bg-emerald-600 rounded-lg hover:bg-emerald-700 shadow-sm disabled:opacity-60"
          >
            {emitting ? <Loader2 className="w-4 h-4 animate-spin" /> : <Send className="w-4 h-4" />}
            {emitting ? 'Transmitindo NF-e à SEFAZ...' : 'Emitir NF-e de Importação'}
          </button>
        )}
      </div>
    </div>
  );
};

export default Step5IntegracaoEmissao;
