# Padronização da Interface de Processos de Importação

**Data:** 2026-12-17
**Status:** Aprovado pelo usuário
**Escopo:** `frontend/src/pages/importacoes/*`, `frontend/src/components/ui/TableSkeleton.jsx`, `frontend/src/components/ui/Modal.jsx`, `frontend/src/pages/GenericList.jsx` (reuso do `TableSkeleton`), `frontend/src/App.jsx`, `frontend/src/components/layout/MainLayout.jsx`

---

## 1. Contexto e objetivo

A interface do módulo de Processos de Importação (`ImportacoesList.jsx`, `ImportacaoWizard.jsx` e etapas `Step1OrigemCapa.jsx` a `Step5IntegracaoEmissao.jsx`) foi implementada fora do padrão estrutural e visual do ERP Talatto (`GenericList.jsx`, `GenericForm.jsx`, `InputFields.jsx`, `Modal.jsx` e `breadcrumbUtils.jsx`).

Este documento define o redesenho e a padronização da interface aplicando:

1. Alinhamento integral ao padrão visual, de layout, de componentes e de navegação do ERP.
2. Diretrizes de UI/UX Pro Max para aplicações internas operacionais de alta densidade (`density 8/10`), com foco visível, associação explícita entre rótulos e controles, preservação de dados em erros e confirmação antes de ações irreversíveis.
3. Diretrizes de Unslop para textos da interface: português claro, cabeçalhos em sentence case, remoção de tags XML e termos em inglês expostos ao usuário, eliminação de backticks literais e de textos explicativos redundantes.

### Objetivos

- Unificar a experiência visual e de interação entre Processos de Importação e as demais telas do ERP (`Notas Fiscais`, `GenericList`, `GenericForm`).
- Eliminar gargalos de uso causados por `<select>` nativos em listas extensas (como produtos e fornecedores) e campos numéricos/fiscais sem máscara.
- Corrigir falhas de fluxo no assistente de importação (criação prematura de rascunho ao clicar em etapas, recálculo ignorado ao ir direto para a etapa 5, perda de seleções na etapa 5 ao voltar de etapa e ausência de confirmação na emissão da NF-e).
- Limpar toda a copy da interface conforme as regras de Unslop.

### Não-escopo

- Alterações no backend (`backend/`), criação de novos endpoints na API ou mudança nos contratos JSON esperados pelos endpoints de importação e cadastros.
- Refatoração geral de `GenericList.jsx` ou `GenericForm.jsx`, exceto a extração do `TableSkeleton` para componente compartilhado sem mudança de comportamento.

### Anti-objetivos

- Não alterar o formato de payload enviado para `POST /api/v1/importacoes`, `PUT /api/v1/importacoes/{id}`, `POST /api/v1/importacoes/{id}/recalcular`, `POST /api/v1/importacoes/{id}/emitir-nfe`, `POST /api/v1/importacoes/{id}/cancelar`, `POST /api/v1/importacoes/importar-arquivo` e `POST /api/v1/generic/cadastros`.
- Não limpar valores preenchidos pelo usuário após erro de validação ou erro retornado pelo servidor.
- Não converter o fluxo guiado em abas completamente desconectadas que permitam emissão sem conferência e recálculo prévio.

---

## 2. Padrões visuais e tokens do ERP a seguir

Todas as telas de importação devem seguir os mesmos tokens observados em `GenericList.jsx`, `GenericForm.jsx`, `CustomDashboard.jsx` e `InputFields.jsx`:

- **Container externo da página:** `bg-gray-100 min-h-screen p-8` com `<div className="container mx-auto">` em `ImportacoesList.jsx` e `<div className="container mx-auto max-w-7xl">` em `ImportacaoWizard.jsx`.
- **Cabeçalho da página (`mb-6`):**
  - Renderizado diretamente sobre o fundo `bg-gray-100` (sem card branco envolvendo o título).
  - Contém `<Breadcrumb crumbs={...} />` de `components/layout/breadcrumbUtils.jsx` acima de `<h1 className="text-2xl font-bold text-gray-800 tracking-tight">`.
  - Sem ícone decorativo ao lado do `h1` e sem parágrafo de subtítulo.
  - Integra com `useOutletContext()?.setPageHeader({ title, crumbs })` seguindo `GenericList.jsx` e `GenericForm.jsx`.
- **Superfícies de conteúdo:** `bg-white rounded-lg shadow-md` para containers principais de tabela e seções do processo, evitando múltiplos cards empilhados com `rounded-xl border border-gray-200 shadow-sm`.
- **Rótulos de formulário:** `block text-sm font-medium text-gray-700 mb-1.5` com marcador obrigatório `<span className="text-red-500">*</span>` e atributo `htmlFor` ligado ao `id` do controle.
- **Campos de entrada padrão:** altura `h-[38px]`, `rounded-md border border-gray-300 text-sm text-gray-800 bg-white`, foco `focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500`, erro com `border-red-500 focus:ring-red-500`.
- **Seletores pesquisáveis:** `react-select` / `react-select/async` usando `REACT_SELECT_CUSTOM_STYLES` de `InputFields.jsx` (altura `38px`, raio `0.375rem`).
- **Botões padrão:**
  - Criação na listagem: `bg-green-600 hover:bg-green-700 text-white rounded-md shadow-sm px-4 py-2 text-sm font-medium`.
  - Ação principal de formulário/avanço: `bg-teal-600 hover:bg-teal-700 text-white rounded-lg shadow-md px-4 py-2 text-sm font-medium`.
  - Ação secundária / voltar: `bg-gray-200 hover:bg-gray-300 text-gray-800 rounded-lg px-4 py-2 text-sm font-medium` ou `bg-white border border-gray-300 hover:bg-gray-50 text-gray-700 rounded-md shadow-sm px-4 py-2 text-sm font-medium`.
  - Ação destrutiva / emissão SEFAZ crítica: `bg-red-600 hover:bg-red-700 text-white rounded-md shadow-sm` (ou `bg-emerald-600 hover:bg-emerald-700` apenas na ação final positiva com confirmação explícita).

---

## 3. Especificação por tela e componente

### 3.1 `TableSkeleton` compartilhado (`frontend/src/components/ui/TableSkeleton.jsx`)

- Extrair o componente `TableSkeleton` atualmente local em `GenericList.jsx` (`lines 129-147`) para `frontend/src/components/ui/TableSkeleton.jsx` aceitando `{ columns, rows = 5 }` (onde `columns` aceita número de colunas ou array de cabeçalhos).
- Atualizar `GenericList.jsx` para importar `TableSkeleton` desse arquivo compartilhado sem alterar sua aparência ou comportamento.

### 3.2 `Modal.jsx` (`frontend/src/components/ui/Modal.jsx`)

- Manter compatibilidade total com todas as chamadas atuais (`isOpen`, `onClose`, `onConfirm`, `title`, `children`, `confirmText`, `cancelText`, `variant`).
- Adicionar suporte opcional a:
  - `isLoading = false`: desabilita os botões de confirmar/cancelar, bloqueia fechamento pelo backdrop/ESC enquanto `isLoading` for verdadeiro e exibe `<Loader2 className="w-4 h-4 animate-spin mr-2" />` no botão de confirmação.
  - `confirmDisabled = false`: desabilita o botão de confirmação independentemente de `isLoading` (usado para validação de justificativa antes do envio).
  - `maxWidth = 'sm:max-w-lg'`: permite modal ligeiramente mais largo quando houver conteúdo de resumo.
  - Renderizar `children` dentro de `<div className="mt-2 text-sm text-gray-600">` (em vez de `<p>`) para aceitar tanto texto simples quanto blocos estruturados (motivo do cancelamento, resumo de emissão NF-e) sem HTML inválido.
  - Garantir `aria-label="Fechar modal"` no botão de fechar quando presente.

### 3.3 Listagem: `ImportacoesList.jsx`

1. **Estrutura da página e cabeçalho:**
   - Wrapper `<div className="bg-gray-100 min-h-screen p-8"><div className="container mx-auto">`.
   - `<Breadcrumb crumbs={[{ label: 'Início', path: '/' }, { label: 'Notas Fiscais', path: '/notas_fiscais' }, { label: 'Processos de Importação' }]} />`.
   - `<h1 className="text-2xl font-bold text-gray-800 tracking-tight">Processos de Importação</h1>`.
   - Atualizar `setPageHeader` via `useOutletContext()`.

2. **Barra de filtros e ações (padrão `GenericList.jsx`, sem card envolvente):**
   - Linha de ferramentas com `mb-6 flex flex-wrap items-center justify-between gap-3`:
     - À esquerda: botão `Novo processo de importação` (`bg-green-600 hover:bg-green-700 text-white rounded-md shadow-sm px-4 py-2 text-sm font-medium`), busca textual (`h-[38px] bg-white rounded-md shadow-sm border border-gray-300`, com `aria-label="Buscar processo por número, DI ou fornecedor"`), filtro de Status e filtro de Modalidade usando `SelectInput` (ou `<select>` padronizado em `h-[38px] rounded-md border-gray-300 bg-white shadow-sm text-sm`) com `aria-label` adequado.
     - À direita: botão `Atualizar` (`bg-white border border-gray-300 hover:bg-gray-50 text-gray-700 rounded-md shadow-sm px-4 py-2 text-sm font-medium`).

3. **Tabela, densidade, esqueleto e paginação:**
   - Container `bg-white rounded-lg shadow-md overflow-hidden`.
   - `thead`: `bg-gray-50 border-b border-gray-200`, `th` com `px-6 py-4 text-left text-sm font-semibold text-gray-600 uppercase tracking-wider`.
   - `tbody`: linhas com altura fixa `style={{ height: '53px' }}`, `border-b border-gray-200 hover:bg-gray-50`, células `px-6 py-0 whitespace-nowrap text-sm text-gray-700`.
   - Carga inicial exibe `<TableSkeleton columns={8} rows={10} />` (alinhado às 8 colunas existentes, mantendo `Status / Integração` agrupada e `colSpan={8}` no estado vazio; decisão de escopo para evitar alargamento horizontal da tabela); recarregamento subsequente aplica `opacity-60` no `tbody`.
   - Ações rápidas por linha mantidas na coluna `Ações` (`Abrir`/`Continuar`, `DANFE`, `XML`, `Cancelar`):
     - Todo botão de ícone possui `aria-label` descritivo com o número do processo (ex.: `Visualizar DANFE do processo IMP-2026-0001`).
     - Processo cancelado exibe tooltip e `aria-label` `"Visualizar processo"` em vez de `"Continuar conferência"`.
     - Na coluna `Status / Integração`, as pílulas pós-emissão exibem textos completos `"Estoque"` e `"Financeiro"` em vez de `"Est."` e `"Fin."`.
   - **Paginação client-side (compatível com o backend atual):**
     - `GET /api/v1/importacoes` atualmente aceita apenas `status`, `skip` e `limit` (máximo `500`) e retorna um array direto. A listagem busca com `limit: 500`, aplica os filtros de busca e modalidade em memória e pagina no cliente com seletor de itens por página (`10`, `20`, `50`; padrão `20`).
     - Barra de rodapé da tabela idêntica ao `GenericList.jsx`: `"Mostrando X a Y de Z registros"` (ou `"N registro(s)"` quando houver apenas 1 página) e botões `Anterior`, números de página (`bg-teal-600 text-white` na página ativa) e `Próxima`.

4. **Modal de cancelamento / estorno:**
   - Substituir o `<Dialog>` manual em `ImportacoesList.jsx` pelo componente `Modal.jsx` (`variant="danger"`, `isLoading={cancelling}`, `confirmDisabled={!isJustificativaValida}`), mantendo o textarea de motivo com `<label htmlFor="motivo-cancelamento">` e contador de caracteres em tempo real:
     - Quando `cancelTarget?.status === 'nfe_emitida'`: exigir mínimo de 15 caracteres (regra SEFAZ), mantendo o botão `Confirmar cancelamento` desabilitado enquanto `justificativa.trim().length < 15`.
     - Para os demais status (`rascunho`, `conferencia`, `pronto_emissao`): exigir mínimo de 5 caracteres.

### 3.4 Assistente do Processo: `ImportacaoWizard.jsx`

1. **Estrutura da página e cabeçalho:**
   - Wrapper `<div className="bg-gray-100 min-h-screen p-8"><div className="container mx-auto max-w-7xl">`.
   - `<Breadcrumb crumbs={[..., { label: 'Processos de Importação', path: '/importacoes' }, { label: isNew ? 'Novo processo' : processo.numero_processo }]} />`.
   - Linha de título (`mb-6 flex flex-wrap items-center justify-between gap-4`):
     - Esquerda: `<h1 className="text-2xl font-bold text-gray-800 tracking-tight">` com `Novo processo de importação` ou `processo.numero_processo`, acompanhado do badge de status (e badge `Somente leitura` quando `nfe_emitida` ou `cancelado`).
     - Direita: resumo numérico discreto (`Valor aduaneiro` e `Total NF-e estimado` em `tabular-nums`) exibido apenas quando houver valores calculados ou processo salvo.
   - Estado de loading inicial usa `<LoadingSpinner />` centralizado (mesmo padrão de `GenericForm.jsx`).

2. **Navegação em 5 etapas no padrão visual de abas do `GenericForm.jsx`:**
   - Container de abas: `<div className="mb-4 border-b border-gray-200"><nav className="-mb-px flex flex-wrap space-x-2" aria-label="Etapas do processo de importação">`.
   - Etapas (sentence case, sem `&`):
     1. `1. Origem e capa`
     2. `2. Aduana e despesas`
     3. `3. Adições e itens`
     4. `4. Simulação e custos`
     5. `5. Integração e emissão`
   - Estilo das abas:
     - Ativa: `bg-teal-600 text-white rounded-t-lg border-b-2 border-teal-600 py-3 px-4 font-medium text-sm sm:text-base` com `aria-current="step"`.
     - Inativa: `border-b-2 border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300 py-3 px-4 font-medium text-sm sm:text-base`.
     - Indicador de conclusão: calculado por critério real de preenchimento da etapa (função pura determinística por etapa, ex.: Etapa 1 concluída quando há `id_fornecedor` e `numero_di` ou itens importados; Etapa 2 concluída quando `local_desembaraco` e `uf_desembaraco` estão preenchidos; Etapa 3 concluída quando há ao menos 1 item e todos possuem produto vinculado; Etapa 4 concluída quando `valor_total_nf_estimado > 0`), exibindo ícone `Check` discreto sem depender apenas de `currentStep > step.id`.
   - Regras de navegação, detecção de rascunho em branco e salvamento:
     - **Definição de "em branco" vs "alterado":** ao iniciar um novo processo (`isNew`), armazenar um snapshot inicial do retorno de `createInitialProcesso()` (mantendo `numero_processo` e demais defaults como baseline). O formulário é considerado `isDirty` quando o estado atual difere do snapshot salvo/inicial.
     - **Etapas 1 a 3 em memória:** quando `isNew` e sem `id_sequencial`, navegar entre as etapas 1, 2 e 3 pelas abas superiores troca apenas `currentStep` localmente, sem disparar `POST /importacoes`.
     - **Quando ocorre `POST /importacoes`:** apenas ao clicar em `Salvar rascunho`, ao concluir upload via `importar-arquivo`, ao clicar em `Avançar` tendo `isDirty === true`, ou ao clicar diretamente nas abas 4 ou 5 tendo `isDirty === true` (ou processo já salvo).
     - **Etapas 4 e 5 sem rascunho salvo:** se `isNew && !processo.id_sequencial && !isDirty`, ao clicar em `Avançar` na etapa 3 ou selecionar as abas 4 ou 5, não cria registro fantasma no banco; exibe na área de conteúdo das etapas 4 e 5 um aviso objetivo informando que é necessário preencher os dados ou importar uma DI/DUIMP e salvar o rascunho antes de simular custos ou emitir a NF-e, com atalho para a Etapa 1.
     - **Recálculo garantido:** sempre que o usuário entrar na etapa 4 ou na etapa 5 com um processo existente (`id_sequencial` presente ou recém-criado por `isDirty`), executar `recalc: true` para que os totais da NF-e e o rateio de custos estejam sempre atualizados.
     - **Preservação de estado em falhas:** erros de validação ou da API exibem feedback claro e preservam 100% dos valores digitados pelo usuário.

3. **Estado elevado da Etapa 5 e proteção contra saída com alterações (`dirty state`):**
   - Mover os campos de configuração da Etapa 5 (`id_regra_tributaria`, `id_classificacao_contabil`, `id_fornecedor_receita`, `id_fornecedor_sefaz`, `id_fornecedor_despachante`, `data_vencimento`) para estado controlado em `ImportacaoWizard.jsx`, passando valor e setter para `Step5IntegracaoEmissao.jsx`. Assim, alternar para etapas anteriores e retornar para a Etapa 5 não perde nenhuma escolha.
   - Rastrear `isDirty` (comparando snapshot salvo após `loadProcesso` / `saveProcesso` / `onImported` com o estado atual de `processo`). Ao clicar em `Voltar para lista` com alterações não salvas (quando `!isReadOnly`), abrir confirmação via `Modal.jsx` (`"Descartar alterações não salvas?"`).

4. **Rodapé unificado de ações (padrão `GenericForm.jsx`):**
   - Remover os rodapés duplicados de dentro de cada `Step*.jsx` e centralizar a barra de ações no `ImportacaoWizard.jsx` abaixo do card do conteúdo:
     - Esquerda: `Voltar para lista` (`bg-gray-200 hover:bg-gray-300 text-gray-800 rounded-lg px-4 py-2 text-sm font-medium`) e `Etapa anterior` (quando `currentStep > 1`).
     - Direita: `Salvar rascunho` (`bg-white border border-gray-300 hover:bg-gray-50 text-gray-700 rounded-lg px-4 py-2 text-sm font-medium`, oculto quando `isReadOnly`), `Avançar` (`bg-teal-600 hover:bg-teal-700 text-white rounded-lg shadow-md px-5 py-2 text-sm font-medium`, etapas 1 a 4) ou `Emitir NF-e de importação` (etapa 5, quando `!isReadOnly`).

### 3.5 Etapas 1 a 5 (`frontend/src/pages/importacoes/steps/`)

1. **`Step1OrigemCapa.jsx`:**
   - Upload DI/DUIMP: manter zona de arrastar e soltar, limpando copy e pluralização condicional (`1 adição e 2 itens extraídos`).
   - Seletor de fornecedor: substituir `<select>` nativo por `react-select` pesquisável (ou `AsyncSelect` consultando `/generic/cadastros` com filtro `tipo_cadastro = 'fornecedor'`, combinando fornecedores recém-criados via modal e priorizando `estado === 'EX'`), estilizado com `REACT_SELECT_CUSTOM_STYLES` (`38px`).
   - `taxa_cambio`: usar `MaskedInput` / `IMaskInput` decimal de 4 casas (`radix: ','`, `scale: 4`) com altura `h-[38px]` e `focus:ring-2 focus:ring-blue-500`, evitando `0` travado ao editar.
   - **Modal de Cadastro Rápido de Fornecedor Estrangeiro:**
     - Padronizar com `@headlessui/react` `<Dialog>` no padrão de `ModalInutilizarNFe.jsx` (`z-50`, `bg-gray-900 bg-opacity-70 backdrop-blur-sm`, bloqueio de fechamento durante `savingFornecedor`, botão fechar com `aria-label="Fechar modal"` e `sr-only`).
     - Adicionar o campo **`E-mail`** (`type="email"`, `maxLength={60}`) que já existe no estado e no payload enviado a `/generic/cadastros`, mas estava ausente no formulário.
     - Rótulo `"Identificação fiscal no exterior"` (sem `"Tax ID / Passport"`).

2. **`Step2AduanaDespesas.jsx`:**
   - Remover backticks literais dos rótulos:
     - `Forma de intermediação` (em vez de ``Forma de Intermediação (`tpIntermedio`)``)
     - `UF do terceiro` (em vez de ``UF Terceiro (`UFTerceiro`)``)
   - `id_despachante`: substituir `<select>` nativo por `Select` pesquisável (`react-select` com `REACT_SELECT_CUSTOM_STYLES`) listando apenas fornecedores nacionais (`estado !== 'EX'`).
   - `cnpj_terceiro`: usar `MaskedInput` com `MASKS.cnpj` durante a digitação (em vez de formatar apenas no `onBlur`).
   - `valor_afrmm`, `valor_frete_intl`, `valor_seguro_intl`, `valor_siscomex`, `valor_capatazia`, `valor_despachante`, `outras_despesas_aduaneiras`: usar `MaskedInput` monetário (`MASKS.currency` ou decimal 2 casas com `radix: ','`, `thousandsSeparator: '.'`, mantendo valor numérico limpo no estado do `processo` via `onAccept` sem prefixo string quebrando cálculos).
   - `data_registro` e `data_desembaraco`: permanecem na Etapa 2 (sem mover `data_registro` para a Etapa 1; decisão de consistência com o layout atual), padronizados com `h-[38px]`, `rounded-md`, `focus:ring-2 focus:ring-blue-500` e associação `htmlFor`/`id`.

3. **`Step3AdicoesItens.jsx`:**
   - **Chaves estáveis:** atribuir `_clientKey` único ao criar/carregar cada adição e cada item em vez de `key={idx}` em listas mutáveis.
   - **Seletor de produto por item:** substituir o `<select>` de até 500 `<option>` por `AsyncSelect` (`react-select/async` usando `REACT_SELECT_CUSTOM_STYLES`, consultando `GET /generic/produtos` com `search_term`, `limit: 50` e `situacao: 'true'`, carregando rótulo inicial quando `id_produto` já estiver definido). Isso remove o limite de 500 produtos e acelera a renderização de tabelas com muitos itens.
   - **Vínculo de `n_adicao`:** trocar input numérico livre na tabela de itens por `<select>` estilizado (`h-[34px] rounded-md`) populado com as adições existentes; ao remover uma adição, avisar caso existam itens vinculados ou desvincular/ajustar com clareza.
   - **NCM, quantidades, pesos e alíquotas:** `ncm` formatado/validado para 8 dígitos (`MASKS.ncm` ou máscara `0000.00.00` sanitizada para 8 dígitos no payload); inputs numéricos de tabela com `focus:outline-none focus:ring-2 focus:ring-blue-500`, `aria-label` em todos os controles da linha, e sem valor `0` preso ao apagar o campo.
   - **Copy e acessibilidade:** contador de descrição `"X / 120 caracteres (limite do XML)"`, placeholder `"Selecione um produto"` (sem `--`), e checkbox de rateio com `aria-label` por adição.

4. **`Step4SimulacaoCustos.jsx`:**
   - Remover tags XML entre parênteses dos cards (`(vProd)`, `(vII)`, `(vIPI)`, `(vPIS)`, `(vCOFINS)`, `(vICMS)`, `(vOutro)`, `(vNF)`), mantendo apenas os nomes fiscais claros em português (`Valor dos produtos`, `II`, `IPI`, `PIS`, `COFINS`, `ICMS`, `Outras despesas`, `Total da NF-e`).
   - Substituir `"Conferência Tributária & Custo Landed por Item"` e `"Custo Unit. Landed"` por `"Conferência tributária e custo nacionalizado por item"` e `"Custo unitário final"`.
   - Remover texto técnico `"Valores calculados pelo motor fiscal do ERP..."`.
   - Alinhar tabela com estilo padrão do ERP (`bg-white rounded-lg shadow-md`, cabeçalho `bg-gray-50 text-xs sm:text-sm font-semibold text-gray-600 uppercase`, valores com `tabular-nums`, rodapé de totais consistente).

5. **`Step5IntegracaoEmissao.jsx`:**
   - Consumir e atualizar os valores persistidos no pai (`ImportacaoWizard.jsx`).
   - Substituir os 5 `<select>` nativos (`regra tributária`, `classificação contábil`, `fornecedor Receita Federal`, `fornecedor SEFAZ`, `fornecedor despachante`) por `Select` pesquisável (`react-select` com `REACT_SELECT_CUSTOM_STYLES`), adaptando o texto da opção padrão conforme a modalidade (`"Usar configuração padrão da DI"`, `"Usar configuração padrão da DUIMP"` ou `"Usar configuração padrão da remessa expressa"`).
   - `data_vencimento`: input de data padronizado (`h-[38px] rounded-md focus:ring-2 focus:ring-blue-500`, `htmlFor`/`id`).
   - Remover rótulo parentético `"(Pós-Autorização)"` e unificar nomenclatura para `"Contas a pagar"` (`"Previsão de títulos no contas a pagar"` / `"Títulos gerados no contas a pagar"`).
   - **Confirmação de emissão:** clicar em `Emitir NF-e de importação` abre `Modal.jsx` de confirmação exibindo resumo objetivo (número do processo, total da NF-e, número de itens e quantidade de títulos a gerar) antes de chamar `POST /api/v1/importacoes/{id}/emitir-nfe`.

### 3.6 Rotas e menu lateral (`App.jsx` e `MainLayout.jsx`)

- **`frontend/src/App.jsx`:** adicionar rotas explícitas `/importacoes/new` e `/importacoes/edit/:id` apontando para `<PermissionRoute module="notas_fiscais"><ImportacaoWizard /></PermissionRoute>` (mantendo `/importacoes` e `/importacoes/:id`), evitando que `/importacoes/edit/:id` caia na rota genérica `/:model/edit/:id` (`GenericForm`).
- **`frontend/src/components/layout/MainLayout.jsx`:** atualizar `isNotasFiscaisListActive` para reconhecer também rotas filhas de `/importacoes` (`decodedPathname === '/importacoes' || decodedPathname.startsWith('/importacoes/')`), garantindo que o submenu `Notas Fiscais` permaneça aberto ao recarregar a página de edição ou criação de um processo de importação.

---

## 4. Tabela de revisão de textos (`unslop`)

| Local | Texto atual | Texto padronizado |
|---|---|---|
| `ImportacoesList.jsx` | Subtítulo longo com `"custo landed"` | Removido (cabeçalho limpo apenas com `Breadcrumb` e `h1`) |
| `ImportacoesList.jsx` | `"Pronto p/ Emissão"` | `"Pronto para emissão"` |
| `ImportacoesList.jsx` | `"Est."` / `"Fin."` | `"Estoque"` / `"Financeiro"` |
| `ImportacoesList.jsx` | Tooltip `"Continuar conferência"` em cancelado | `"Visualizar processo"` |
| `ImportacaoWizard.jsx` | `"Origem & Capa"`, `"Aduana & Despesas"`, `"Adições & Itens"`, `"Simulação & Custos"`, `"Integração & Emissão"` | `"Origem e capa"`, `"Aduana e despesas"`, `"Adições e itens"`, `"Simulação e custos"`, `"Integração e emissão"` |
| `Step1OrigemCapa.jsx` | `"Cadastro Rápido de Fornecedor Exterior (EX)"` | `"Cadastro rápido de fornecedor estrangeiro"` |
| `Step1OrigemCapa.jsx` | `"ID Estrangeiro (Tax ID / Passport)"` | `"Identificação fiscal no exterior"` |
| `Step1OrigemCapa.jsx` | `"adição(ões)"` / `"item(ns)"` | Pluralização condicional (`adição`/`adições`, `item`/`itens`) |
| `Step2AduanaDespesas.jsx` | ``Forma de Intermediação (`tpIntermedio`)`` | `"Forma de intermediação"` |
| `Step2AduanaDespesas.jsx` | ``UF Terceiro (`UFTerceiro`)`` | `"UF do terceiro"` |
| `Step3AdicoesItens.jsx` | `"-- Vincular Produto --"` | `"Selecione um produto"` |
| `Step3AdicoesItens.jsx` | `"120 chars (XML truncará)"` | `"120 caracteres (limite do XML)"` |
| `Step4SimulacaoCustos.jsx` | `"(vProd)"`, `"(vII)"`, ..., `"(vNF)"` | Removidas as tags XML dos cards |
| `Step4SimulacaoCustos.jsx` | `"Conferência Tributária & Custo Landed por Item"` / `"Custo Unit. Landed"` | `"Conferência tributária e custo nacionalizado por item"` / `"Custo unitário final"` |
| `Step4SimulacaoCustos.jsx` | `"Valores calculados pelo motor fiscal do ERP..."` | Removido |
| `Step5IntegracaoEmissao.jsx` | `"Previsão de Títulos no Contas a Pagar (Pós-Autorização)"` | `"Previsão de títulos no contas a pagar"` |
| `Step5IntegracaoEmissao.jsx` | `"Usar configuração padrão da DI"` (fixo) | Adapta conforme modalidade (`DI`, `DUIMP` ou `remessa expressa`) |

---

## 5. Decisões deixadas para o construtor

- Organização interna de eventuais helpers puros de importação (por exemplo: paginação/filtragem da lista, pluralização, cálculo de conclusão por etapa, normalização de máscaras numéricas para payload decimal).
- Estratégia de carregamento inicial e cache de opções no `AsyncSelect` de produtos/fornecedores para evitar requisições redundantes quando vários itens compartilham a tabela.
- Cobertura de testes unitários no frontend para os novos helpers puros e comportamento dos fluxos críticos (conforme infraestrutura de testes disponível no `frontend/`).

---

## 6. Critérios de verificação

- Build do frontend (`npm run build` em `frontend/`) executa sem erros ou warnings bloqueantes.
- Testes automatizados do frontend (se existentes/adicionados) passam integralmente.
- Verificação visual e funcional dos fluxos: listagem com paginação, filtros e cancelamento; criação, edição, alternância entre etapas preservando estado da Etapa 5, cadastro rápido EX com e-mail, recálculo ao pular para Etapa 4 ou 5, modal de confirmação de emissão e guarda de alterações não salvas.
