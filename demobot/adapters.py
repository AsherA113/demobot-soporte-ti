from email.message import EmailMessage
from email.utils import formatdate
import json
from pathlib import Path
import smtplib
import ssl
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

from .domain import ExternalError, MailUncertain, ReplyUncertain, MAX_PDF_BYTES, HEADERS


class Transport:
    """HTTP sin reintentos implícitos de escrituras ni exposición de URLs con token."""
    def json(self, url, body=None, timeout=40, headers=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                raw = response.read(2 * 1024 * 1024 + 1)
                if len(raw) > 2 * 1024 * 1024:
                    raise ExternalError("La respuesta HTTP supera el límite permitido.")
                return json.loads(raw)
        except urllib.error.HTTPError as exc:
            raise ExternalError(f"El servicio devolvió HTTP {exc.code}.") from None
        except (OSError, ValueError, urllib.error.URLError):
            raise ExternalError("No se pudo completar la conexión con el servicio.") from None


class Telegram:
    def __init__(self, token, transport=None):
        self.base = f"https://api.telegram.org/bot{token}/"
        self.file_base = f"https://api.telegram.org/file/bot{token}/"
        self.http = transport or Transport()

    def call(self, method, body=None, timeout=40):
        result = self.http.json(self.base + method, body or {}, timeout=timeout)
        if not isinstance(result, dict) or result.get("ok") is not True:
            raise ExternalError("Telegram no aceptó la operación.")
        return result.get("result")

    def identity(self):
        return self.call("getMe")

    def ensure_polling(self):
        if self.call("getWebhookInfo").get("url"):
            raise ExternalError("Este bot tiene un webhook activo. Usa un bot de prueba independiente o retira su webhook manualmente cuando migres. No se modificó la configuración.")

    def updates(self, offset):
        return self.call("getUpdates", {"offset": offset, "timeout": 25, "allowed_updates": ["message"]}, timeout=35)

    def send(self, chat_id, text):
        try:
            self.call("sendMessage", {"chat_id": chat_id, "text": text[:3500]})
        except ExternalError:
            # No hay clave de idempotencia en sendMessage: no repetir a ciegas.
            raise ReplyUncertain("No se pudo confirmar la respuesta de Telegram; revisar el chat antes de reenviar.") from None

    def download_pdf(self, file_id, destination: Path):
        info = self.call("getFile", {"file_id": file_id})
        if int(info.get("file_size") or 0) > MAX_PDF_BYTES:
            raise ValueError("El PDF supera 10 MB. Envía uno más pequeño.")
        file_path = info.get("file_path")
        if not isinstance(file_path, str) or not file_path or ".." in file_path or ":" in file_path or file_path.startswith("/"):
            raise ExternalError("Telegram devolvió una referencia de archivo inválida.")
        destination.parent.mkdir(parents=True, exist_ok=True)
        temp = destination.with_suffix(".part")
        try:
            with urllib.request.urlopen(self.file_base + urllib.parse.quote(file_path, safe="/"), timeout=40) as response, temp.open("wb") as out:
                count = 0
                while chunk := response.read(65536):
                    count += len(chunk)
                    if count > MAX_PDF_BYTES:
                        raise ValueError("El PDF supera 10 MB. Envía uno más pequeño.")
                    out.write(chunk)
            with temp.open("rb") as source:
                if b"%PDF-" not in source.read(1024):
                    raise ValueError("El archivo recibido no contiene un PDF válido.")
            temp.replace(destination)
        except (OSError, urllib.error.URLError):
            raise ExternalError("No se pudo descargar el PDF de Telegram.") from None
        finally:
            temp.unlink(missing_ok=True)


class PDFExtractor:
    def extract(self, path: Path):
        try:
            result = subprocess.run(
                [sys.executable, "-m", "demobot.pdf_worker", str(path)],
                capture_output=True, text=True, encoding="utf-8", timeout=20,
            )
            if result.returncode:
                return {"text": "", "status": "sin_texto", "partial": False}
            return json.loads(result.stdout)
        except (OSError, subprocess.TimeoutExpired, ValueError):
            return {"text": "", "status": "sin_texto", "partial": False}


class OpenRouter:
    # Exige los nombres del contrato; validate_decision conserva las reglas de negocio.
    RESPONSE_FORMAT = {
        "type": "json_schema",
        "json_schema": {
            "name": "demobot_decision", "strict": True,
            "schema": {
                "type": "object", "additionalProperties": False,
                "required": ["accion", "respuesta", "ticket"],
                "properties": {
                    "accion": {"type": "string", "enum": ["ninguna", "crear_ticket", "escalar"]},
                    "respuesta": {"type": "string", "description": "Texto no vacío de orientación para el usuario, en español."},
                    "ticket": {
                        "type": "object", "additionalProperties": False,
                        "required": ["resumen", "detalle", "prioridad", "solicitante"],
                        "properties": {
                            "resumen": {"type": "string"},
                            "detalle": {"type": "string"},
                            "prioridad": {"type": "string", "enum": ["baja", "media", "alta"]},
                            "solicitante": {"type": "string"},
                        },
                    },
                },
            },
        },
    }

    def __init__(self, key, model, prompt: str, transport=None):
        self.key, self.model, self.prompt = key, model, prompt
        self.http = transport or Transport()

    def classify(self, context):
        # Datos separados del sistema; el modelo no tiene herramientas ejecutables.
        user = {"mensaje_telegram": context.text, "nombre_pdf": context.pdf_name,
                "lectura_pdf": context.pdf_status, "texto_parcial": context.pdf_partial,
                "texto_extraido_pdf": context.pdf_text}
        result = self.http.json("https://openrouter.ai/api/v1/chat/completions", {
            "model": self.model, "temperature": 0.1, "max_tokens": 1800,
            "response_format": self.RESPONSE_FORMAT,
            "provider": {"require_parameters": True},
            "messages": [{"role": "system", "content": self.prompt},
                         {"role": "user", "content": json.dumps(user, ensure_ascii=False)}],
        }, timeout=90, headers={"Authorization": "Bearer " + self.key})
        if not isinstance(result, dict) or "error" in result:
            raise ExternalError("La IA no pudo completar la consulta.")
        return result


class Sheets:
    def __init__(self, credentials_path: Path, spreadsheet_id, title):
        from google.oauth2 import service_account
        from google.auth.transport.requests import AuthorizedSession
        from requests.adapters import HTTPAdapter
        credentials = service_account.Credentials.from_service_account_file(
            str(credentials_path), scopes=["https://www.googleapis.com/auth/spreadsheets"])
        self.session = AuthorizedSession(credentials, max_refresh_attempts=0)
        # La biblioteca tampoco debe repetir automáticamente un append tras 401/timeout.
        self.session.mount("https://", HTTPAdapter(max_retries=0))
        self.base = "https://sheets.googleapis.com/v4/spreadsheets/" + urllib.parse.quote(spreadsheet_id, safe="") + "/values/"
        self.title = "'" + title.replace("'", "''") + "'"

    def _request(self, method, area, suffix="", **kwargs):
        try:
            response = self.session.request(method, self.base + urllib.parse.quote(f"{self.title}!{area}", safe="") + suffix, timeout=40, **kwargs)
            if not response.ok:
                raise ExternalError(f"Google Sheets devolvió HTTP {response.status_code}.")
            return response.json()
        except ExternalError:
            raise
        except Exception:
            raise ExternalError("No se pudo completar la operación con Google Sheets.") from None

    def check_headers(self):
        rows = self._request("GET", "A1:J1").get("values", [])
        if not rows or rows[0] != HEADERS:
            raise ExternalError("La hoja no tiene los encabezados esperados. Revisa README.md y ejecuta init-sheet solo si la pestaña está vacía.")

    def init_headers(self):
        rows = self._request("GET", "A1:J").get("values", [])
        if rows:
            self.check_headers()
            return
        self._request("PUT", "A1:J1", params={"valueInputOption": "RAW"}, json={"values": [HEADERS]})
        self.check_headers()

    def count(self, ticket_id):
        # Toda la columna: no se conserva el límite A1:J1000 del robot original.
        rows = self._request("GET", "A2:A").get("values", [])
        return sum(bool(r) and str(r[0]) == ticket_id for r in rows)

    def append(self, row):
        # RAW evita interpretar fórmulas introducidas en el texto del usuario o de IA.
        self._request("POST", "A1:J", suffix=":append", params={"valueInputOption": "RAW", "insertDataOption": "INSERT_ROWS"}, json={"values": [row]})


class SMTPMailer:
    def __init__(self, config):
        self.c = config

    def send(self, ticket_id, decision):
        msg = EmailMessage()
        msg["From"], msg["To"] = self.c.mail_from, self.c.mail_to
        msg["Subject"] = f"[DemoBot] Escalamiento de soporte TI - {ticket_id}"
        msg["Date"] = formatdate(localtime=False)
        # Identificador estable para que soporte pueda rastrear un envío incierto.
        msg["Message-ID"] = f"<{ticket_id.lower()}@demobot.local>"
        msg.set_content(f"DemoBot solicita atención humana para {ticket_id}.\n\nResumen: {decision.resumen}\nDetalle: {decision.detalle}\nPrioridad: {decision.prioridad}\n\nRevisar el registro antes de contactar al solicitante.")
        server = None
        submitting = False
        try:
            tls = ssl.create_default_context()
            if self.c.smtp_security == "ssl":
                server = smtplib.SMTP_SSL(self.c.smtp_host, self.c.smtp_port, timeout=35, context=tls)
            else:
                server = smtplib.SMTP(self.c.smtp_host, self.c.smtp_port, timeout=35)
                server.ehlo()
                server.starttls(context=tls)
                server.ehlo()
            if self.c.smtp_user:
                server.login(self.c.smtp_user, self.c.smtp_password)
            submitting = True
            refused = server.send_message(msg)
            if refused:
                raise MailUncertain("El servidor no confirmó todos los destinatarios; revisar el envío.")
        except MailUncertain:
            raise
        except (OSError, smtplib.SMTPException):
            if submitting:
                raise MailUncertain("El resultado del correo es incierto; revisar el servidor antes de reenviar.") from None
            raise ExternalError("No se pudo conectar o autenticar con el correo de soporte.") from None
        finally:
            if server is not None:
                try:
                    server.close()
                except OSError:
                    pass
