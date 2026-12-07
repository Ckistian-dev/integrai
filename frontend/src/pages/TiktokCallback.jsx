import React, { useEffect, useRef } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { toast } from 'react-toastify';
import api from '../api/axiosConfig';
import LoadingSpinner from '../components/ui/LoadingSpinner';

const TiktokCallback = () => {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const hasRunRef = useRef(false);

  useEffect(() => {
    if (hasRunRef.current) return;
    hasRunRef.current = true;

    const processAuth = async () => {
      const code = searchParams.get('code') || searchParams.get('auth_code');
      const shop_id = searchParams.get('shop_id');
      const state = searchParams.get('state');

      if (!code) {
        toast.error('Parâmetros de autorização do TikTok Shop ausentes.');
        navigate('/tiktok_pedidos');
        return;
      }

      try {
        const response = await api.post('/tiktok/auth', { code, shop_id, state });
        toast.success(response.data.message || 'Integração com o TikTok Shop realizada com sucesso!');
        navigate('/tiktok_pedidos');
      } catch (err) {
        const errorDetail = err.response?.data?.detail || 'Erro ao conectar com o TikTok Shop.';
        toast.error(`Falha na autorização TikTok Shop: ${errorDetail}`);
        navigate('/tiktok_pedidos');
      }
    };

    processAuth();
  }, [searchParams, navigate]);

  return (
    <div className="min-h-screen flex flex-col items-center justify-center bg-gray-50 dark:bg-slate-900 px-4">
      <div className="p-8 bg-white dark:bg-slate-800 rounded-xl shadow-lg text-center max-w-md w-full border border-gray-100 dark:border-slate-700">
        <LoadingSpinner size="lg" />
        <h2 className="mt-4 text-xl font-semibold text-gray-800 dark:text-gray-100">
          Autenticando com o TikTok Shop...
        </h2>
        <p className="mt-2 text-sm text-gray-500 dark:text-gray-400">
          Por favor, aguarde enquanto finalizamos a conexão da sua loja.
        </p>
      </div>
    </div>
  );
};

export default TiktokCallback;
