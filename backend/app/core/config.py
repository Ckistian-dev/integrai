import os
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import PostgresDsn, validator
from typing import Any, Dict, Optional

# Localiza arquivo .env tanto se executado de backend/ quanto da raiz do repositório
BASE_DIR = Path(__file__).resolve().parent.parent.parent
ENV_FILE = str(BASE_DIR / ".env") if (BASE_DIR / ".env").exists() else ".env"

DEFAULT_INSECURE_SECRET = "09d25e094faa6ca2556c818166b7a9563b93f7099f6f0f4caa6cf63b88e8d3e7"

class Settings(BaseSettings):
    # Carrega as variáveis do .env com defaults seguros para evitar falha em testes unitários
    POSTGRES_USER: str = "postgres"
    POSTGRES_PASSWORD: str = "postgres"
    POSTGRES_DB: str = "erp_talatto"
    POSTGRES_SERVER: str = "localhost" # Nome do serviço do DB no docker-compose.yml ou localhost
    ENVIRONMENT: str = "development"

    backend_cors_origins: str | list[str] = []

    # Monta a URL de conexão do banco de dados dinamicamente
    DATABASE_URL: Optional[PostgresDsn] = None

    @validator("DATABASE_URL", pre=True)
    def assemble_db_connection(cls, v: Optional[str], values: Dict[str, Any]) -> Any:
        if isinstance(v, str):
            return v
        return PostgresDsn.build(
            scheme="postgresql+psycopg2", # Usar psycopg2, que está no requirements.txt
            username=values.get("POSTGRES_USER"),
            password=values.get("POSTGRES_PASSWORD"),
            host=values.get("POSTGRES_SERVER"), # Conecta ao serviço 'db'
            path=f"{values.get('POSTGRES_DB') or ''}",
        )

    # Chave secreta para assinar os tokens JWT
    # Em produção, deve sempre vir do ambiente (.env)
    SECRET_KEY: str = DEFAULT_INSECURE_SECRET
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24 # 24 horas

    @validator("SECRET_KEY")
    def validate_secret_key(cls, v: str, values: Dict[str, Any]) -> str:
        env = values.get("ENVIRONMENT", "development")
        if env == "production" and v == DEFAULT_INSECURE_SECRET:
            raise ValueError(
                "SEGURANÇA CRÍTICA: SECRET_KEY padrão detectada em ambiente de produção! "
                "Defina uma chave forte aleatória no arquivo .env (ex: openssl rand -hex 32)."
            )
        return v

    # Configurações do Responsável Técnico (NFe)
    RESP_TECNICO_CNPJ: Optional[str] = None
    RESP_TECNICO_CONTATO: Optional[str] = None
    RESP_TECNICO_EMAIL: Optional[str] = None
    RESP_TECNICO_FONE: Optional[str] = None
    RESP_TECNICO_ID_CSRT: Optional[str] = None
    RESP_TECNICO_CSRT: Optional[str] = None

    RESP_TECNICO_ID_CSRT_HOMOLOGACAO: Optional[str] = None
    RESP_TECNICO_CSRT_HOMOLOGACAO: Optional[str] = None
    RESP_TECNICO_ID_CSRT_PRODUCAO: Optional[str] = None
    RESP_TECNICO_CSRT_PRODUCAO: Optional[str] = None

    # Google Drive Backup Settings
    GOOGLE_SERVICE_ACCOUNT_JSON: Optional[str] = None
    GOOGLE_DRIVE_CLIENT_ID: Optional[str] = None
    GOOGLE_DRIVE_CLIENT_SECRET: Optional[str] = None
    GOOGLE_DRIVE_REFRESH_TOKEN: Optional[str] = None
    GOOGLE_DRIVE_FOLDER_ID: str = "1fX92LyLxIvwx44gXMA_7v10pbQ-a_q-B"

    # Configuração para o Pydantic ler o arquivo .env (sintaxe Pydantic V2)
    model_config = SettingsConfigDict(env_file=ENV_FILE, env_file_encoding="utf-8", extra="ignore")

settings = Settings()
