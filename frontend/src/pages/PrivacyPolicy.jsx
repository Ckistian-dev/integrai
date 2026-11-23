import React from 'react';
import { Link } from 'react-router-dom';
import { ShieldCheck, ArrowLeft } from 'lucide-react';

const PrivacyPolicy = () => {
  return (
    <div className="min-h-screen bg-gray-50 dark:bg-slate-900 text-gray-800 dark:text-gray-100 py-10 px-4 sm:px-6 lg:px-8">
      <div className="max-w-4xl mx-auto bg-white dark:bg-slate-800 rounded-2xl shadow-sm border border-gray-200 dark:border-slate-700 p-6 sm:p-10">
        <div className="flex items-center justify-between flex-wrap gap-4 pb-6 border-b border-gray-200 dark:border-slate-700">
          <div className="flex items-center gap-3">
            <div className="p-2.5 rounded-xl bg-teal-50 dark:bg-teal-900/40 text-teal-700 dark:text-teal-300">
              <ShieldCheck size={28} />
            </div>
            <div>
              <h1 className="text-2xl sm:text-3xl font-bold text-gray-900 dark:text-white">
                Política de Privacidade
              </h1>
              <p className="text-sm text-gray-500 dark:text-gray-400">
                Integra AI / ERP Talatto — CJS Soluções • Última atualização: 23/11/2026
              </p>
            </div>
          </div>
          <Link
            to="/login"
            className="inline-flex items-center gap-2 text-sm font-medium text-teal-700 dark:text-teal-300 hover:underline"
          >
            <ArrowLeft size={16} />
            Voltar ao Login
          </Link>
        </div>

        <div className="mt-8 space-y-6 text-sm sm:text-base leading-relaxed text-gray-700 dark:text-gray-300">
          <section>
            <h2 className="text-lg font-semibold text-gray-900 dark:text-white mb-2">
              1. Escopo e Responsável pelo Tratamento
            </h2>
            <p>
              Esta Política de Privacidade descreve como o sistema <strong>Integra AI / ERP Talatto</strong>,
              desenvolvido pela <strong>CJS Soluções</strong>, coleta, utiliza, armazena, protege e elimina dados
              pessoais e operacionais no contexto da gestão empresarial e de integrações com marketplaces
              (incluindo <strong>TikTok Shop</strong>, Mercado Livre, Shopee e Magento), em conformidade com a
              <strong> Lei Geral de Proteção de Dados (LGPD — Lei nº 13.709/2018)</strong>.
            </p>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-gray-900 dark:text-white mb-2">
              2. Dados Coletados e Finalidades
            </h2>
            <p className="mb-2">
              Tratamos apenas os dados estritamente necessários para a execução operacional contratada pelos lojistas:
            </p>
            <ul className="list-disc pl-6 space-y-1">
              <li><strong>Dados de Autenticação da Loja:</strong> identificadores de loja (`shop_id`, `shop_cipher`) e tokens OAuth (`access_token`, `refresh_token`) necessários para comunicação autorizada via API oficial.</li>
              <li><strong>Dados de Pedidos e Logística:</strong> número do pedido, itens adquiridos, valores, status de envio, nome do destinatário, endereço de entrega, telefone e documentos fiscais quando aplicável, exclusivamente para importação no ERP, emissão de NF-e e expedição.</li>
              <li><strong>Dados de Usuários do ERP:</strong> nome, e-mail e permissões de acesso (RBAC) para controle operacional e auditoria.</li>
            </ul>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-gray-900 dark:text-white mb-2">
              3. Segurança e Armazenamento dos Dados
            </h2>
            <ul className="list-disc pl-6 space-y-1">
              <li><strong>Criptografia em Trânsito:</strong> todas as comunicações entre cliente, servidor e APIs de terceiros utilizam HTTPS/TLS 1.2+.</li>
              <li><strong>Criptografia em Repouso:</strong> credenciais sensíveis e tokens de integração (`App Secret`, `Access Token`, `Refresh Token`) são armazenados de forma criptografada no banco de dados.</li>
              <li><strong>Controle de Acesso e Isolamento:</strong> o acesso aos dados é restrito por empresa (multi-tenant) e por perfis de permissão baseados em função (RBAC), seguindo o princípio do menor privilégio.</li>
              <li><strong>Validação de Webhooks e Auditoria:</strong> notificações recebidas de marketplaces são autenticadas via assinatura HMAC-SHA256 e registradas em logs estruturados para rastreabilidade e resposta a incidentes.</li>
            </ul>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-gray-900 dark:text-white mb-2">
              4. Retenção, Desautorização e Exclusão de Dados
            </h2>
            <p>
              Os dados são mantidos apenas pelo período necessário ao cumprimento das finalidades operacionais,
              fiscais e legais vigentes. Caso o lojista revogue a autorização do aplicativo (<em>Seller Deauthorization</em>)
              ou encerre o vínculo contratual, os tokens de acesso são invalidados e os dados pessoais vinculados à
              integração podem ser excluídos ou anonimizados mediante solicitação, respeitados os prazos legais de guarda fiscal.
            </p>
          </section>

          <section>
            <h2 className="text-lg font-semibold text-gray-900 dark:text-white mb-2">
              5. Direitos dos Titulares e Contato
            </h2>
            <p>
              Nos termos da LGPD, os titulares podem solicitar confirmação de tratamento, acesso, correção,
              portabilidade ou eliminação de seus dados pessoais. O sistema também oferece suporte operacional aos
              lojistas e plataformas parceiras para atender solicitações de exclusão ou atualização de dados de compradores.
            </p>
            <p className="mt-2">
              Para dúvidas, solicitações de privacidade ou comunicação de incidentes, entre em contato com a equipe
              responsável da <strong>CJS Soluções / Integra AI</strong> pelos canais oficiais de suporte cadastrados no sistema.
            </p>
          </section>
        </div>
      </div>
    </div>
  );
};

export default PrivacyPolicy;

