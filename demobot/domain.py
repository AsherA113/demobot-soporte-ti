from dataclasses import dataclass, asdict
from datetime import datetime, timezone
import json
import re

MAX_PDF_BYTES = 10 * 1024 * 1024
MAX_PDF_TEXT = 12000
HEADERS = ["ticket_id", "fecha_utc", "chat_id", "solicitante", "resumen", "detalle",
           "prioridad", "estado", "escalamiento", "referencia_pdf"]
FALLBACK = "No pude completar la solicitud. No des por confirmado un ticket o un correo sin recibir su confirmación. Puedes solicitar atención humana."


class ExternalError(Exception):
    """Error público y seguro; nunca contiene tokens, cuerpos HTTP ni URLs privadas."""


class ReviewRequired(ExternalError):
    pass


class MailUncertain(ReviewRequired):
    pass


class ReplyUncertain(ReviewRequired):
    pass


@dataclass
class Context:
    event_key: str
    chat_id: int
    message_id: int
    timestamp: int
    requester: str
    text: str
    pdf_file_id: str = ""
    pdf_name: str = ""
    pdf_text: str = ""
    pdf_status: str = "no_aplica"
    pdf_partial: bool = False
    pdf_path: str = ""
    pdf_size: int = 0
    invalid_attachment: bool = False

    @classmethod
    def from_message(cls, message: dict):
        chat_id = message.get("chat", {}).get("id")
        message_id = message.get("message_id")
        if type(chat_id) is not int or type(message_id) is not int or message_id < 1:
            raise ValueError("El mensaje no contiene identificadores válidos.")
        doc = message.get("document") or {}
        pdf = doc.get("mime_type") == "application/pdf" or str(doc.get("file_name", "")).lower().endswith(".pdf")
        text = str(message.get("text") or message.get("caption") or "").strip()[:5000]
        return cls(
            event_key=f"TG-{chat_id}-{message_id}", chat_id=chat_id, message_id=message_id,
            timestamp=int(message.get("date") or datetime.now(timezone.utc).timestamp()),
            requester=str((message.get("from") or {}).get("first_name") or "Usuario Telegram")[:120],
            text=text,
            pdf_file_id=str(doc.get("file_id") or "") if pdf else "",
            pdf_name=str(doc.get("file_name") or "adjunto.pdf")[:120] if pdf else "",
            pdf_size=int(doc.get("file_size") or 0),
            invalid_attachment=bool(doc and not pdf) or bool(message.get("photo") or message.get("voice") or message.get("video") or message.get("audio") or message.get("sticker")),
        )


@dataclass
class Decision:
    accion: str = "ninguna"
    respuesta: str = ""
    resumen: str = ""
    detalle: str = ""
    prioridad: str = "baja"
    solicitante: str = ""

    def dumps(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)

    @classmethod
    def loads(cls, text: str):
        return cls(**json.loads(text))


def decode_json(value):
    """Tolera un bloque JSON o el envoltorio del proveedor; rechaza objetos ambiguos."""
    for _ in range(6):
        if isinstance(value, dict):
            if "accion" in value:
                return value
            choices = value.get("choices")
            if choices:
                value = choices[0].get("message", {}).get("content")
            else:
                value = next((value[k] for k in ("generatedText", "output", "content", "text") if k in value), None)
        elif isinstance(value, list):
            value = value[0] if len(value) == 1 else None
        elif isinstance(value, str) and len(value) <= 30000:
            s = re.sub(r"```(?:json)?", "", value, flags=re.I).strip()
            try:
                value = json.loads(s)
                continue
            except ValueError:
                decoder, candidates, pos = json.JSONDecoder(), [], 0
                while pos < len(s):
                    start = s.find("{", pos)
                    if start < 0:
                        break
                    try:
                        obj, size = decoder.raw_decode(s[start:])
                    except ValueError:
                        pos = start + 1
                        continue
                    if isinstance(obj, dict) and "accion" in obj:
                        candidates.append(obj)
                    pos = start + size
                value = candidates[0] if len(candidates) == 1 else None
        else:
            return None
    return value if isinstance(value, dict) and "accion" in value else None


def action_authorized(text: str, action: str) -> bool:
    """La autorización procede del mensaje, nunca del PDF ni de la salida de IA."""
    t = text.lower()
    if re.search(r"\bno\s+(?:me\s+)?(?:cre\w*|registr\w*|gener\w*|abr\w*)\b.{0,35}\b(?:ticket|caso|incidente)\b|\bno\s+(?:escal\w*|env[ií]\w*)\b.{0,35}\b(?:ticket|caso|incidente|correo)\b|\bsin\s+(?:crear\s+|registrar\s+)?(?:ticket|correo|escalar)\b", t):
        return False
    ticket = bool(re.search(
        r"\b(?:crea\w*|registr\w*|gener\w*|abre|abrir|levanta\w*|reporta\w*|necesito|quiero|solicito)\b.{0,70}\b(?:ticket|caso|incidente)\b", t))
    human = bool(re.search(r"\b(?:atenci[oó]n\s+humana|soporte\s+humano|hablar\s+con\s+(?:un[a]?\s+)?(?:persona|asesor|t[eé]cnico)|escal\w*\s+(?:el|este|mi|un)\s+(?:caso|ticket|incidente))\b", t))
    critical = bool(re.search(r"\b(?:varios|muchos|todos\s+los)\s+usuarios\b|\bservicio\s+cr[ií]tico\b|\bproducci[oó]n\s+(?:detenida|paralizada)\b", t))
    return ticket if action == "crear_ticket" else (ticket or human or critical)


def validate_decision(raw, context: Context) -> Decision:
    invalid = Decision(respuesta="La IA no devolvió una respuesta válida. No registré un ticket para este mensaje. Intenta nuevamente o solicita atención humana.")
    try:
        obj = decode_json(raw)
    except (AttributeError, TypeError, IndexError, ValueError):
        return invalid
    if not obj or obj.get("accion") not in ("ninguna", "crear_ticket", "escalar"):
        return invalid
    def txt(v, n):
        return v.strip()[:n] if isinstance(v, str) else ""
    ticket = obj.get("ticket") if isinstance(obj.get("ticket"), dict) else {}
    d = Decision(accion=obj["accion"], respuesta=txt(obj.get("respuesta"), 3500),
                 resumen=txt(ticket.get("resumen"), 200), detalle=txt(ticket.get("detalle"), 3000),
                 prioridad=ticket.get("prioridad") if ticket.get("prioridad") in ("baja", "media", "alta") else "baja",
                 solicitante=txt(ticket.get("solicitante"), 120))
    if d.accion != "ninguna":
        if not action_authorized(context.text, d.accion):
            return Decision(respuesta="Puedo orientarte o resumir el PDF. Para registrar un ticket, solicítalo en el mensaje e indica el problema y el equipo afectado.")
        if not d.resumen or not d.detalle:
            return Decision(respuesta="Para registrar tu solicitud, describe el problema y el equipo afectado.")
        if d.accion == "escalar":
            d.prioridad = "alta"
        d.respuesta = "Procesaré la solicitud y verificaré el registro antes de confirmarlo."
    elif not d.respuesta or re.search(r"\b(?:registr[eé]|cre[eé]|envi[eé])\b.{0,40}\b(?:ticket|correo)\b|\b(?:ticket|correo)\b.{0,40}\b(?:registrado|creado|enviado)\b", d.respuesta.lower()):
        return invalid
    return d


def ticket_row(c: Context, d: Decision) -> list:
    return [c.event_key, datetime.fromtimestamp(c.timestamp, timezone.utc).isoformat(),
            str(c.chat_id), d.solicitante or c.requester, d.resumen, d.detalle,
            d.prioridad, "abierto", d.accion == "escalar" or d.prioridad == "alta",
            "telegram:" + c.pdf_file_id if c.pdf_file_id else ""]
