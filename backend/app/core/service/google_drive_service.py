import logging
import json
from google.oauth2 import service_account
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from app.core.config import settings

logger = logging.getLogger(__name__)

class GoogleDriveService:
    def __init__(self):
        self.service = None
        self.creds = None
        self.scopes = ['https://www.googleapis.com/auth/drive']
        
        try:
            if (
                settings.GOOGLE_DRIVE_CLIENT_ID
                and settings.GOOGLE_DRIVE_CLIENT_SECRET
                and settings.GOOGLE_DRIVE_REFRESH_TOKEN
            ):
                logger.info("Drive: Autenticando via OAuth2 Refresh Token (conta pessoal 5TB)...")
                self.creds = Credentials(
                    token=None,
                    refresh_token=settings.GOOGLE_DRIVE_REFRESH_TOKEN,
                    token_uri="https://oauth2.googleapis.com/token",
                    client_id=settings.GOOGLE_DRIVE_CLIENT_ID,
                    client_secret=settings.GOOGLE_DRIVE_CLIENT_SECRET,
                    scopes=self.scopes,
                )
                self.creds.refresh(Request())
                self.service = build('drive', 'v3', credentials=self.creds)
                logger.info("Drive: Serviço OAuth2 inicializado com sucesso.")
                return

            json_str = settings.GOOGLE_SERVICE_ACCOUNT_JSON
            
            if not json_str:
                logger.warning("Drive: Credenciais OAuth2 e GOOGLE_SERVICE_ACCOUNT_JSON não configuradas no .env. Serviço não inicializado.")
                return
            
            # Convertemos a string para dicionário
            creds_info = json.loads(json_str)
            
            logger.info("Drive: Autenticando via credenciais Service Account do Settings...")
            self.creds = service_account.Credentials.from_service_account_info(
                creds_info, scopes=self.scopes
            )

            self.service = build('drive', 'v3', credentials=self.creds)
            logger.info("Drive: Serviço inicializado com sucesso.")

        except json.JSONDecodeError as e:
            logger.error("Drive: Erro ao decodificar o JSON da variável GOOGLE_SERVICE_ACCOUNT_JSON. Verifique a formatação no .env.", exc_info=True)
            self.service = None
        except Exception as e:
            logger.error(f"Drive: Erro crítico ao iniciar serviço: {e}", exc_info=True)
            self.service = None

    def _get_readable_type(self, mime_type: str) -> str:
        """Converte MimeTypes técnicos do Google em nomes amigáveis para a IA."""
        if 'image' in mime_type: return 'Imagem'
        if 'video' in mime_type: return 'Vídeo'
        if 'audio' in mime_type: return 'Áudio'
        if 'pdf' in mime_type: return 'PDF'
        if 'word' in mime_type or 'document' in mime_type: return 'Documento Word'
        if 'sheet' in mime_type or 'excel' in mime_type: return 'Planilha'
        if 'presentation' in mime_type or 'powerpoint' in mime_type: return 'Apresentação'
        if 'folder' in mime_type: return 'Pasta'
        return 'Arquivo'

    async def list_files_in_folder(self, root_folder_id: str):
        """
        Lista arquivos recursivamente e retorna uma estrutura de árvore (Nested JSON).
        Formato:
        {
            "nome": "Raiz",
            "arquivos": [...],
            "subpastas": [
                { "nome": "Subpasta A", "arquivos": [...], "subpastas": [...] }
            ]
        }
        """
        if not self.service:
            logger.error("Drive: Tentativa de uso sem serviço inicializado.")
            return {"tree": {}, "count": 0}

        try:
            root_meta = self.service.files().get(fileId=root_folder_id, fields='name').execute()
            root_name = root_meta.get('name', 'Raiz')
        except Exception:
            root_name = 'Pasta Principal'

        root_structure = {
            "nome": root_name,
            "arquivos": [],
            "subpastas": []
        }

        folder_map = {root_folder_id: root_structure}
        folders_to_scan = [root_folder_id]
        scanned_folders = set()
        
        MAX_FILES_LIMIT = 500
        total_files_count = 0

        try:
            while folders_to_scan and total_files_count < MAX_FILES_LIMIT:
                current_folder_id = folders_to_scan.pop(0)
                current_folder_node = folder_map.get(current_folder_id)

                if current_folder_id in scanned_folders:
                    continue
                
                scanned_folders.add(current_folder_id)
                
                page_token = None
                while True:
                    if total_files_count >= MAX_FILES_LIMIT: break

                    query = f"'{current_folder_id}' in parents and trashed = false"
                    
                    results = self.service.files().list(
                        q=query,
                        pageSize=100,
                        fields="nextPageToken, files(id, name, mimeType, webViewLink)",
                        pageToken=page_token
                    ).execute()
                    
                    items = results.get('files', [])
                    
                    for item in items:
                        if item['mimeType'] == 'application/vnd.google-apps.folder':
                            new_folder_node = {
                                "nome": item['name'],
                                "arquivos": [],
                                "subpastas": []
                            }
                            current_folder_node['subpastas'].append(new_folder_node)
                            folder_map[item['id']] = new_folder_node
                            folders_to_scan.append(item['id'])
                        else:
                            current_folder_node['arquivos'].append({
                                "nome": item['name'],
                                "id": item['id'],
                                "tipo": self._get_readable_type(item['mimeType']),
                                "mimeType": item.get('mimeType', ''),
                                "link": item.get('webViewLink', '')
                            })
                            total_files_count += 1
                    
                    page_token = results.get('nextPageToken')
                    if not page_token:
                        break
            
            logger.info(f"Drive: Varredura completa. {total_files_count} arquivos organizados em árvore.")
            return {"tree": root_structure, "count": total_files_count}

        except Exception as e:
            logger.error(f"Drive: Erro ao listar arquivos recursivamente: {e}")
            raise e

    def download_file_bytes(self, file_id: str):
        """Baixa o conteúdo do arquivo em memória (bytes)."""
        from googleapiclient.http import MediaIoBaseDownload
        import io

        if not self.service: return None
        
        try:
            request = self.service.files().get_media(fileId=file_id)
            file_io = io.BytesIO()
            downloader = MediaIoBaseDownload(file_io, request)
            done = False
            while done is False:
                status, done = downloader.next_chunk()
            
            return file_io.getvalue()
        except Exception as e:
            logger.error(f"Drive: Erro no download: {e}")
            return None

    async def copy_file_and_share(self, base_file_id: str, new_title: str, emails: list) -> str:
        """Copia um arquivo base e compartilha com os emails fornecidos."""
        if not self.service: raise Exception("Serviço do Google Drive não inicializado.")
        try:
            body = {'name': new_title}
            new_file = self.service.files().copy(fileId=base_file_id, body=body, supportsAllDrives=True).execute()
            new_file_id = new_file.get('id')
            
            for email in emails:
                if email and "@" in email:
                    perm = {'type': 'user', 'role': 'writer', 'emailAddress': email.strip()}
                    self.service.permissions().create(fileId=new_file_id, body=perm, sendNotificationEmail=True).execute()
            return new_file_id
        except Exception as e:
            logger.error(f"Erro ao copiar arquivo {base_file_id}: {e}")
            raise e

    async def create_folder_and_share(self, folder_name: str, emails: list) -> str:
        """Cria uma nova pasta no Drive e a compartilha."""
        if not self.service: raise Exception("Serviço do Google Drive não inicializado.")
        try:
            file_metadata = {'name': folder_name, 'mimeType': 'application/vnd.google-apps.folder'}
            folder = self.service.files().create(body=file_metadata, fields='id').execute()
            folder_id = folder.get('id')
            
            for email in emails:
                if email and "@" in email:
                    perm = {'type': 'user', 'role': 'writer', 'emailAddress': email.strip()}
                    self.service.permissions().create(fileId=folder_id, body=perm, sendNotificationEmail=True).execute()
            return folder_id
        except Exception as e:
            logger.error(f"Erro ao criar pasta: {e}")
            raise e

    def upload_file(
        self,
        file_content_bytes: bytes = None,
        file_name: str = None,
        parent_folder_id: str = None,
        mime_type: str = 'application/octet-stream',
        file_path: str = None,
        chunksize: int = 50 * 1024 * 1024
    ) -> str:
        """
        Faz upload de arquivo para uma pasta específica do Google Drive.
        Se `file_path` for fornecido, realiza upload via streaming direto do disco com
        `MediaFileUpload` em chunks (resumable=True), evitando o consumo excessivo de memória RAM.
        Caso contrário, utiliza `MediaInMemoryUpload` a partir dos bytes em memória.
        """
        import os
        from googleapiclient.http import MediaFileUpload, MediaInMemoryUpload
        if not self.service: raise Exception("Serviço do Google Drive não inicializado.")
        try:
            file_metadata = {
                'name': file_name,
                'parents': [parent_folder_id]
            }
            if file_path and os.path.exists(file_path):
                file_size = os.path.getsize(file_path)
                logger.info(
                    f"Drive: Iniciando upload via streaming de disco para '{file_name}' "
                    f"({file_size / (1024*1024):.2f} MB, chunks de {chunksize / (1024*1024):.1f} MB)..."
                )
                media = MediaFileUpload(
                    file_path,
                    mimetype=mime_type,
                    resumable=True,
                    chunksize=chunksize
                )
                request = self.service.files().create(
                    body=file_metadata,
                    media_body=media,
                    fields='id'
                )
                response = None
                while response is None:
                    status, response = request.next_chunk()
                    if status:
                        progress_pct = int(status.progress() * 100)
                        logger.info(f"Drive: Upload de '{file_name}' - {progress_pct}% concluído.")
                file_id = response.get('id')
                logger.info(f"Drive: Upload de '{file_name}' concluído com sucesso. ID: {file_id}")
                return file_id
            elif file_content_bytes is not None:
                media = MediaInMemoryUpload(file_content_bytes, mimetype=mime_type, resumable=True)
                file = self.service.files().create(
                    body=file_metadata,
                    media_body=media,
                    fields='id'
                ).execute()
                return file.get('id')
            else:
                raise ValueError("Nenhum 'file_path' ou 'file_content_bytes' fornecido para upload.")
        except Exception as e:
            logger.error(f"Erro ao fazer upload de arquivo para a pasta {parent_folder_id}: {e}")
            raise e

    def delete_old_backups(self, folder_id: str, days: int = 30) -> int:
        """
        Lista os arquivos da pasta informada e exclui permanentemente
        aqueles criados há mais de `days` dias.
        Retorna o número de arquivos excluídos.
        """
        if not self.service:
            logger.error("Drive: Tentativa de limpeza sem serviço inicializado.")
            return 0

        from datetime import datetime, timezone, timedelta

        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        cutoff_str = cutoff.strftime('%Y-%m-%dT%H:%M:%SZ')

        deleted_count = 0
        page_token = None

        try:
            while True:
                query = (
                    f"'{folder_id}' in parents "
                    f"and trashed = false "
                    f"and createdTime < '{cutoff_str}'"
                )
                results = self.service.files().list(
                    q=query,
                    pageSize=100,
                    fields="nextPageToken, files(id, name, createdTime)",
                    pageToken=page_token
                ).execute()

                items = results.get('files', [])
                for item in items:
                    try:
                        self.service.files().delete(fileId=item['id']).execute()
                        logger.info(
                            f"Drive: Backup antigo excluído — '{item['name']}' "
                            f"(criado em {item.get('createdTime', 'desconhecido')})"
                        )
                        deleted_count += 1
                    except Exception as del_ex:
                        logger.warning(
                            f"Drive: Não foi possível excluir '{item['name']}' "
                            f"(ID: {item['id']}): {del_ex}"
                        )

                page_token = results.get('nextPageToken')
                if not page_token:
                    break

            logger.info(f"Drive: Limpeza concluída. {deleted_count} backup(s) antigo(s) excluído(s).")
        except Exception as e:
            logger.error(f"Drive: Erro ao limpar backups antigos da pasta {folder_id}: {e}", exc_info=True)

        return deleted_count

    def delete_old_files_by_prefix(self, folder_id: str, prefix: str, days: int = 30) -> int:
        """
        Lista os arquivos da pasta que começam com `prefix` e exclui permanentemente
        aqueles criados há mais de `days` dias.
        """
        if not self.service:
            logger.error("Drive: Tentativa de limpeza sem serviço inicializado.")
            return 0

        from datetime import datetime, timezone, timedelta

        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        cutoff_str = cutoff.strftime('%Y-%m-%dT%H:%M:%SZ')

        deleted_count = 0
        page_token = None

        try:
            while True:
                query = (
                    f"'{folder_id}' in parents "
                    f"and trashed = false "
                    f"and createdTime < '{cutoff_str}'"
                )
                results = self.service.files().list(
                    q=query,
                    pageSize=100,
                    fields="nextPageToken, files(id, name, createdTime)",
                    pageToken=page_token
                ).execute()

                items = results.get('files', [])
                for item in items:
                    name = item.get('name', '')
                    if not name.startswith(prefix):
                        continue
                    try:
                        self.service.files().delete(fileId=item['id']).execute()
                        logger.info(
                            f"Drive: Arquivo antigo excluído — '{name}' "
                            f"(criado em {item.get('createdTime', 'desconhecido')})"
                        )
                        deleted_count += 1
                    except Exception as del_ex:
                        logger.warning(
                            f"Drive: Não foi possível excluir '{name}' "
                            f"(ID: {item['id']}): {del_ex}"
                        )

                page_token = results.get('nextPageToken')
                if not page_token:
                    break

            logger.info(f"Drive: Limpeza por prefixo '{prefix}' concluída. {deleted_count} arquivo(s) excluído(s).")
        except Exception as e:
            logger.error(f"Drive: Erro ao limpar arquivos antigos com prefixo '{prefix}': {e}", exc_info=True)

        return deleted_count

    def watch_file(self, file_id: str, channel_id: str, webhook_url: str):
        """Registra um canal de watch (push notifications) para um arquivo ou pasta."""
        if not self.service:
            logger.error("Drive: Tentativa de watch sem serviço inicializado.")
            return None
        try:
            body = {
                'id': channel_id,
                'type': 'web_hook',
                'address': webhook_url
            }
            logger.info(f"Drive: Registrando watch para o arquivo/pasta {file_id} no canal {channel_id} (URL: {webhook_url})")
            return self.service.files().watch(fileId=file_id, body=body).execute()
        except Exception as e:
            logger.error(f"Drive: Erro ao registrar watch para {file_id}: {e}", exc_info=True)
            raise e

_drive_service = None
def get_drive_service():
    global _drive_service
    if _drive_service is None:
        _drive_service = GoogleDriveService()
    return _drive_service
