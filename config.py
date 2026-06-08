import os
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
PRIVATE_DIR = BASE_DIR / "private"
VAULT_DIR = PRIVATE_DIR / "vault"
OUTPUT_DIR = BASE_DIR / "generated_pdfs"
TEMPLATE_DIR = BASE_DIR / "templates"
DB_PATH = PRIVATE_DIR / "document_handler.db"
KEY_PATH = PRIVATE_DIR / "master.key"
PUBLIC_BASE_URL = os.getenv("DOCUMENT_HANDLER_PUBLIC_BASE_URL", "http://localhost:8502")


def make_access_url(token: str) -> str:
    return f"{PUBLIC_BASE_URL.rstrip('/')}?token={token}"


def ensure_app_dirs() -> None:
    PRIVATE_DIR.mkdir(parents=True, exist_ok=True)
    VAULT_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
