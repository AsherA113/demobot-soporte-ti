import argparse
import importlib.util
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import sys
import time

from .config import Config
from .domain import ExternalError
from .store import Store, single_instance

ROOT = Path(__file__).resolve().parent.parent


def configure_logging(path):
    path.mkdir(parents=True, exist_ok=True)
    log = logging.getLogger("demobot")
    log.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    for handler in (logging.StreamHandler(), RotatingFileHandler(path / "demobot.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")):
        handler.setFormatter(fmt)
        log.addHandler(handler)
    return log


def dependencies():
    missing = []
    for name, package in (("pypdf", "pypdf"), ("google.auth", "google-auth[requests]"), ("requests", "requests")):
        try:
            found = importlib.util.find_spec(name)
        except ModuleNotFoundError:
            found = None
        if not found:
            missing.append(package)
    return missing


def main():
    parser = argparse.ArgumentParser(description="DemoBot Python: soporte TI independiente de Saturn")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="Valida configuración local sin llamadas ni envíos")
    sub.add_parser("run", help="Inicia el bot y sus integraciones reales")
    sub.add_parser("init-sheet", help="Agrega encabezados únicamente si la pestaña está vacía")
    sub.add_parser("issues", help="Lista eventos pendientes sin mostrar mensajes privados")
    p = sub.add_parser("resolve", help="Retoma un evento tras verificar manualmente los efectos externos")
    p.add_argument("event_key")
    p.add_argument("--sheet", choices=["absent", "present"])
    p.add_argument("--email", choices=["sent", "not-sent"])
    p.add_argument("--reply", choices=["sent", "not-sent"])
    args = parser.parse_args()
    if sys.version_info < (3, 11):
        parser.error("Instala Python 3.11 o posterior.")
    try:
        c = Config.from_env(ROOT)
        if args.command in {"issues", "resolve"}:
            with single_instance(c.data_path):
                store = Store(c.data_path / "demobot.sqlite3")
                try:
                    if args.command == "issues":
                        rows = store.issues()
                        for row in rows:
                            print(" | ".join(f"{k}={v}" for k, v in row.items()))
                        if not rows:
                            print("No hay eventos pendientes de revisión.")
                    else:
                        store.resolve(args.event_key, args.sheet, args.email, args.reply)
                        print("Evento preparado para continuar en el próximo inicio.")
                finally:
                    store.close()
            return 0
        errors = c.problems(google_only=args.command == "init-sheet")
        missing = dependencies()
        if missing:
            errors.append("Instala las dependencias con: python -m pip install -r requirements.txt")
        if errors:
            for error in errors:
                print(error)
            return 1
        if args.command == "check":
            print("Configuración local completa. Las conexiones reales todavía no han sido comprobadas.")
            return 0
        from .adapters import Telegram, Sheets, OpenRouter, PDFExtractor, SMTPMailer
        sheets = Sheets(c.credentials_path, c.spreadsheet_id, c.sheet_title)
        if args.command == "init-sheet":
            with single_instance(c.data_path):
                sheets.init_headers()
            print("Encabezados de Sheets verificados.")
            return 0
        from .service import BotService
        with single_instance(c.data_path):
            log = configure_logging(c.data_path)
            telegram = Telegram(c.telegram_token)
            telegram.ensure_polling()
            identity = telegram.identity()
            sheets.check_headers()
            store = Store(c.data_path / "demobot.sqlite3")
            try:
                store.bind_bot(identity["id"])
                ai = OpenRouter(c.openrouter_key, c.model, (ROOT / "prompts" / "soporte_ti.txt").read_text(encoding="utf-8"))
                service = BotService(store, telegram, ai, sheets, SMTPMailer(c), PDFExtractor(), c.data_path)
                log.info("DemoBot iniciado. Ctrl+C para detener. Solo se admiten los chats configurados.")
                while True:
                    for key in store.pending():
                        service.handle(key)
                    try:
                        updates = telegram.updates(store.offset)
                        store.ingest(updates, c.allowed_chats)
                    except ExternalError as exc:
                        log.warning("Recepción: %s", exc)
                        time.sleep(5)
            finally:
                store.close()
    except KeyboardInterrupt:
        print("\nDemoBot detenido; los eventos pendientes se conservan.")
        return 0
    except (ValueError, KeyError):
        print("No se pudo iniciar. Revisa la configuración o el identificador del evento. No se muestran datos privados.")
        return 1
    except ExternalError as exc:
        print(str(exc))
        return 1
    except Exception as exc:
        print(f"No se pudo iniciar ({type(exc).__name__}). Revisa las dependencias y la configuración.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
