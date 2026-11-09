from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3
import time

from .domain import Context


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS inbox (
          event_key TEXT PRIMARY KEY, update_id INTEGER UNIQUE NOT NULL,
          payload TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending',
          attempts INTEGER NOT NULL DEFAULT 0, next_attempt REAL NOT NULL DEFAULT 0,
          decision TEXT, context TEXT, sheet_state TEXT NOT NULL DEFAULT 'none',
          email_state TEXT NOT NULL DEFAULT 'none', reply_state TEXT NOT NULL DEFAULT 'none',
          response TEXT, error TEXT, created_at REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS ix_inbox_pending ON inbox(state,next_attempt,created_at);
        """)

    def close(self):
        self.db.close()

    def bind_bot(self, bot_id: int):
        row = self.db.execute("SELECT value FROM metadata WHERE key='bot_id'").fetchone()
        if row and row[0] != str(bot_id):
            raise ValueError("DATA_DIR pertenece a otro bot. Usa otra carpeta de datos.")
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO metadata VALUES ('bot_id',?)", (str(bot_id),))

    @property
    def offset(self) -> int:
        row = self.db.execute("SELECT value FROM metadata WHERE key='offset'").fetchone()
        return int(row[0]) if row else 0

    def ingest(self, updates: list, allowed_chats: tuple[int, ...]):
        """Persiste antes de confirmar el offset a Telegram, incluso mensajes no admitidos."""
        with self.db:
            offset = self.offset
            for update in updates:
                uid = update.get("update_id")
                if type(uid) is not int:
                    continue
                offset = max(offset, uid + 1)
                message = update.get("message")
                if not isinstance(message, dict):
                    continue
                try:
                    c = Context.from_message(message)
                except (ValueError, TypeError):
                    continue
                if c.chat_id not in allowed_chats:
                    continue
                self.db.execute("INSERT OR IGNORE INTO inbox(event_key,update_id,payload,created_at) VALUES (?,?,?,?)",
                                (c.event_key, uid, json.dumps(message, ensure_ascii=False), time.time()))
            self.db.execute("INSERT INTO metadata(key,value) VALUES ('offset',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(offset),))

    def get(self, key):
        row = self.db.execute("SELECT * FROM inbox WHERE event_key=?", (key,)).fetchone()
        if row is None:
            raise ValueError("No existe ese evento.")
        return dict(row)

    def set(self, key, **fields):
        allowed = {"state", "attempts", "next_attempt", "decision", "context", "sheet_state", "email_state", "reply_state", "response", "error"}
        if not fields or not fields.keys() <= allowed:
            raise ValueError("Actualización de estado inválida.")
        with self.db:
            self.db.execute("UPDATE inbox SET " + ",".join(k + "=?" for k in fields) + " WHERE event_key=?", (*fields.values(), key))

    def pending(self):
        return [r[0] for r in self.db.execute("SELECT event_key FROM inbox WHERE state IN ('pending','retry') AND next_attempt<=? ORDER BY created_at LIMIT 20", (time.time(),))]

    def issues(self):
        return [dict(r) for r in self.db.execute("SELECT event_key,state,sheet_state,email_state,reply_state,attempts,error FROM inbox WHERE state IN ('retry','review') ORDER BY created_at")]

    def resolve(self, key, sheet=None, email=None, reply=None):
        row = self.get(key)
        if row["state"] not in {"review", "retry"}:
            raise ValueError("Ese evento no está pendiente de revisión o reintento.")
        fields = {}
        if sheet:
            fields["sheet_state"] = "confirmed" if sheet == "present" else "none"
        if email:
            fields["email_state"] = "sent" if email == "sent" else "none"
        if reply:
            fields["reply_state"] = "sent" if reply == "sent" else "none"
        for field in ("sheet_state", "email_state", "reply_state"):
            current = fields.get(field, row[field])
            if current in {"writing", "sending", "review"}:
                raise ValueError(f"Falta verificar manualmente {field} y especificar su resultado.")
        self.set(key, **fields, state="pending", attempts=0, next_attempt=0, error=None)


@contextmanager
def single_instance(directory: Path):
    """Bloqueo del sistema operativo; se libera incluso al finalizar el proceso."""
    directory.mkdir(parents=True, exist_ok=True)
    stream = (directory / "worker.lock").open("a+b")
    stream.seek(0, 2)
    if stream.tell() == 0:
        stream.write(b"0")
        stream.flush()
    stream.seek(0)
    try:
        if __import__("os").name == "nt":
            import msvcrt
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        stream.close()
        raise ValueError("Ya hay una instancia utilizando esta carpeta de datos.") from None
    try:
        yield
    finally:
        stream.close()
