"""Extracción aislada con tiempo límite impuesto por el proceso principal."""
import json
from pathlib import Path
import sys


def main():
    # En Linux/macOS limita memoria virtual del proceso aislado. Windows usa timeout.
    if sys.platform != "win32":
        try:
            import resource
            resource.setrlimit(resource.RLIMIT_AS, (384 * 1024 * 1024, 384 * 1024 * 1024))
        except (ImportError, ValueError, OSError):
            pass
    from pypdf import PdfReader
    path = Path(sys.argv[1])
    if path.stat().st_size > 10 * 1024 * 1024:
        return 1
    try:
        reader = PdfReader(path)
        if reader.is_encrypted:
            raise ValueError("PDF protegido")
        parts, size, partial = [], 0, False
        for index, page in enumerate(reader.pages):
            if index >= 60:
                partial = True
                break
            text = (page.extract_text() or "").strip()
            parts.append(text[:12001 - size])
            size += len(parts[-1]) + 1
            if size > 12000:
                partial = True
                break
        text = "\n".join(parts).strip()
        partial = partial or len(text) > 12000
        print(json.dumps({"text": text[:12000], "status": "leido" if len(text) >= 20 else "sin_texto", "partial": partial}))
    except Exception:
        print(json.dumps({"text": "", "status": "sin_texto", "partial": False}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
