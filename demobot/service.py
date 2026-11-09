from dataclasses import asdict
import json
import logging
import time

from .domain import (Context, Decision, ExternalError, ReviewRequired, MailUncertain,
                     ReplyUncertain, MAX_PDF_BYTES, validate_decision, ticket_row, FALLBACK)

log = logging.getLogger("demobot")


class BotService:
    def __init__(self, store, telegram, ai, sheets, mailer, pdf, data_path):
        self.store, self.telegram, self.ai, self.sheets = store, telegram, ai, sheets
        self.mailer, self.pdf, self.data_path = mailer, pdf, data_path

    def prepare(self, message):
        c = Context.from_message(message)
        if c.invalid_attachment:
            return c, Decision(respuesta="Esta demo recibe texto o un PDF de hasta 10 MB. Envía tu consulta escrita o un PDF con texto seleccionable.")
        if c.pdf_size > MAX_PDF_BYTES:
            return c, Decision(respuesta="El PDF supera 10 MB. Envía un PDF más pequeño. No he creado un ticket con este mensaje.")
        if c.pdf_file_id:
            path = self.data_path / "attachments" / (c.event_key + ".pdf")
            try:
                self.telegram.download_pdf(c.pdf_file_id, path)
            except ValueError as exc:
                return c, Decision(respuesta=str(exc))
            c.pdf_path = str(path)
            extracted = self.pdf.extract(path)
            c.pdf_text, c.pdf_status, c.pdf_partial = extracted["text"], extracted["status"], extracted["partial"]
            if c.pdf_status != "leido":
                return c, Decision(respuesta="Recibí el PDF, pero no pude extraer texto legible. Si es un escaneo o una imagen, necesita OCR. Envía un PDF con texto seleccionable. No he creado un ticket con este mensaje.")
        if not c.text and not c.pdf_file_id:
            return c, Decision(respuesta="Envía una consulta escrita o un PDF con texto seleccionable.")
        if c.text in {"/start", "/help", "/ayuda"}:
            return c, Decision(respuesta="Soy DemoBot, una demo de soporte TI. Puedo orientarte o resumir un PDF de hasta 10 MB. Para abrir un caso escribe: Crea un ticket: la aplicación no abre en EQUIPO-PRUEBA. Para escalar describe el incidente y solicita atención humana.")
        decision = validate_decision(self.ai.classify(c), c)
        if c.pdf_partial and "parcial" not in decision.respuesta.lower():
            decision.respuesta = (decision.respuesta + " Solo se procesó una parte del PDF.")[:3500]
        return c, decision

    def handle(self, key):
        row = self.store.get(key)
        if row["state"] in {"done", "review"}:
            return
        try:
            if row["decision"]:
                c, d = Context(**json.loads(row["context"])), Decision.loads(row["decision"])
            else:
                c, d = self.prepare(json.loads(row["payload"]))
                self.store.set(key, context=json.dumps(asdict(c), ensure_ascii=False), decision=d.dumps())
            if d.accion == "ninguna":
                self.reply(key, c.chat_id, d.respuesta)
                return
            preexisting = self.ensure_ticket(key, c, d)
            if preexisting:
                self.reply(key, c.chat_id, f"El ticket {key} ya está registrado. No se repitió el registro ni el correo.")
                return
            escalation = d.accion == "escalar" or d.prioridad == "alta"
            if escalation:
                self.ensure_email(key, d)
            text = f"Ticket {key} registrado y verificado en la hoja de soporte. Prioridad: {d.prioridad}. Resumen: {d.resumen}."
            if escalation:
                text += " El servidor de correo aceptó el aviso de escalamiento a soporte."
            if c.pdf_file_id:
                text += " PDF leído y adjunto registrado."
                if c.pdf_partial:
                    text += " Solo se procesó una parte del PDF."
            else:
                text += " Sin PDF adjunto en este mensaje."
            self.reply(key, c.chat_id, text)
        except ReviewRequired as exc:
            self.store.set(key, state="review", error=str(exc))
            log.warning("%s requiere revisión: %s", key, exc)
            # Puede existir ya un ticket; no afirmar que no se registró.
            current = self.store.get(key)
            if current["reply_state"] == "none":
                known = current["sheet_state"] == "confirmed"
                text = (f"Ticket {key} registrado y verificado. El aviso por correo requiere revisión; aún no confirmo su envío."
                        if known else f"La solicitud {key} requiere revisión del registro antes de confirmar. No generes otro ticket hasta verificarla.")
                try:
                    self.reply(key, json.loads(current["payload"])["chat"]["id"], text, done=False)
                except ExternalError:
                    pass
        except ExternalError as exc:
            self.retry(key, str(exc))
        except Exception as exc:
            # Nunca registrar str(exc): las bibliotecas podrían incluir credenciales.
            self.retry(key, "Error interno " + type(exc).__name__)

    def ensure_ticket(self, key, c, d):
        state = self.store.get(key)["sheet_state"]
        # Revalidar incluso tras reinicio; no confiar solo en el indicador local.
        count = self.sheets.count(key)
        if count > 1:
            raise ReviewRequired("Hay varias filas con el mismo ticket; revisar la hoja.")
        if count == 1:
            preexisting = state in {"none", "preexisting"}
            self.store.set(key, sheet_state="preexisting" if preexisting else "confirmed")
            return preexisting
        if state in {"writing", "confirmed", "preexisting"}:
            raise ReviewRequired("No se confirmó una escritura previa en Sheets. Verificar manualmente antes de repetirla.")
        self.store.set(key, sheet_state="writing")
        self.sheets.append(ticket_row(c, d))
        if self.sheets.count(key) != 1:
            raise ReviewRequired("No se confirmó una única fila después de escribir en Sheets.")
        self.store.set(key, sheet_state="confirmed")
        return False

    def ensure_email(self, key, d):
        state = self.store.get(key)["email_state"]
        if state == "sent":
            return
        if state in {"sending", "review"}:
            raise ReviewRequired("Correo de resultado incierto; revisar el servidor antes de repetirlo.")
        self.store.set(key, email_state="sending")
        try:
            self.mailer.send(key, d)
        except MailUncertain:
            self.store.set(key, email_state="review")
            raise
        except ExternalError:
            self.store.set(key, email_state="none")
            raise
        self.store.set(key, email_state="sent")

    def reply(self, key, chat_id, text, done=True):
        row = self.store.get(key)
        if row["reply_state"] == "sent":
            if done:
                self.store.set(key, state="done", error=None)
            return
        if row["reply_state"] in {"sending", "review"}:
            raise ReplyUncertain("Respuesta de Telegram incierta; revisar el chat antes de reenviar.")
        self.store.set(key, response=text, reply_state="sending")
        try:
            self.telegram.send(chat_id, text)
        except ExternalError:
            self.store.set(key, reply_state="review")
            raise
        self.store.set(key, reply_state="sent", **({"state": "done", "error": None} if done else {}))

    def retry(self, key, error):
        row = self.store.get(key)
        attempt = row["attempts"] + 1
        state = "review" if attempt >= 4 else "retry"
        self.store.set(key, state=state, attempts=attempt,
                       next_attempt=time.time() + min(300, 5 * (2 ** attempt)), error=error)
        log.warning("%s: %s; intento %d/4", key, error, attempt)
        if state == "review" and row["reply_state"] == "none":
            prefix = f"El ticket {key} está registrado, pero quedan pasos pendientes. " if row["sheet_state"] == "confirmed" else ""
            try:
                self.reply(key, json.loads(row["payload"])["chat"]["id"], prefix + FALLBACK, done=False)
            except ExternalError:
                pass
