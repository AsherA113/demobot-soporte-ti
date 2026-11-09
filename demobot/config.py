from dataclasses import dataclass
from pathlib import Path
import os


def load_env(path: Path) -> None:
    """Formato literal KEY=VALUE; no ejecuta ni interpola el contenido."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition("=")
        if not sep or not key.strip().replace("_", "").isalnum():
            raise ValueError("Revisa el formato KEY=VALUE del archivo .env.")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ.setdefault(key.strip(), value)


@dataclass(frozen=True)
class Config:
    root: Path
    telegram_token: str = ""
    openrouter_key: str = ""
    model: str = "openrouter/free"
    google_credentials: str = ""
    spreadsheet_id: str = ""
    sheet_title: str = "Tickets"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_security: str = "starttls"
    smtp_user: str = ""
    smtp_password: str = ""
    mail_from: str = ""
    mail_to: str = ""
    allowed_chats: tuple[int, ...] = ()
    data_dir: str = "data"

    @classmethod
    def from_env(cls, root: Path):
        load_env(root / ".env")
        env = os.environ
        return cls(
            root=root,
            telegram_token=env.get("TELEGRAM_BOT_TOKEN", ""),
            openrouter_key=env.get("OPENROUTER_API_KEY", ""),
            model=env.get("OPENROUTER_MODEL", "openrouter/free"),
            google_credentials=env.get("GOOGLE_SERVICE_ACCOUNT_FILE", ""),
            spreadsheet_id=env.get("GOOGLE_SPREADSHEET_ID", ""),
            sheet_title=env.get("GOOGLE_SHEET_TITLE", "Tickets"),
            smtp_host=env.get("SMTP_HOST", ""),
            smtp_port=int(env.get("SMTP_PORT", "587")),
            smtp_security=env.get("SMTP_SECURITY", "starttls"),
            smtp_user=env.get("SMTP_USERNAME", ""),
            smtp_password=env.get("SMTP_PASSWORD", ""),
            mail_from=env.get("SMTP_FROM", ""),
            mail_to=env.get("SUPPORT_EMAIL", ""),
            allowed_chats=tuple(int(s.strip()) for s in env.get("ALLOWED_CHAT_IDS", "").split(",") if s.strip()),
            data_dir=env.get("DATA_DIR", "data"),
        )

    @property
    def data_path(self) -> Path:
        return (self.root / self.data_dir).resolve()

    @property
    def credentials_path(self) -> Path:
        return (self.root / self.google_credentials).resolve()

    def problems(self, google_only=False) -> list[str]:
        required = {
            "GOOGLE_SERVICE_ACCOUNT_FILE": self.google_credentials,
            "GOOGLE_SPREADSHEET_ID": self.spreadsheet_id,
            "GOOGLE_SHEET_TITLE": self.sheet_title,
        }
        if not google_only:
            required.update({
                "TELEGRAM_BOT_TOKEN": self.telegram_token,
                "OPENROUTER_API_KEY": self.openrouter_key,
                "OPENROUTER_MODEL": self.model,
                "SMTP_HOST": self.smtp_host,
                "SMTP_FROM": self.mail_from,
                "SUPPORT_EMAIL": self.mail_to,
                "ALLOWED_CHAT_IDS": self.allowed_chats,
            })
        errors = [f"Falta configurar {k}." for k, v in required.items() if not v]
        if self.google_credentials and not self.credentials_path.is_file():
            errors.append("No existe GOOGLE_SERVICE_ACCOUNT_FILE.")
        if not google_only:
            if self.smtp_security not in {"starttls", "ssl"}:
                errors.append("SMTP_SECURITY debe ser starttls o ssl.")
            if not 1 <= self.smtp_port <= 65535:
                errors.append("SMTP_PORT no es válido.")
            if bool(self.smtp_user) != bool(self.smtp_password):
                errors.append("Configura SMTP_USERNAME y SMTP_PASSWORD juntos.")
            for name, value in (("SMTP_FROM", self.mail_from), ("SUPPORT_EMAIL", self.mail_to)):
                if value and ("@" not in value or any(c in value for c in "\r\n,;")):
                    errors.append(f"{name} debe contener una sola dirección de correo.")
        return errors
