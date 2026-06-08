from __future__ import annotations

import hashlib
import re
from datetime import datetime
from pathlib import Path

from cryptography.fernet import Fernet

from config import KEY_PATH, VAULT_DIR, ensure_app_dirs


def get_fernet() -> Fernet:
    ensure_app_dirs()
    if not KEY_PATH.exists():
        KEY_PATH.write_bytes(Fernet.generate_key())
    return Fernet(KEY_PATH.read_bytes())


def safe_filename(filename: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9_.-]+", "_", filename).strip("._")
    return clean or "document"


def encrypt_uploaded_file(filename: str, content: bytes) -> tuple[str, str]:
    fernet = get_fernet()
    digest = hashlib.sha256(content).hexdigest()[:12]
    timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
    encrypted_name = f"{timestamp}_{digest}_{safe_filename(filename)}.enc"
    encrypted_path = VAULT_DIR / encrypted_name
    encrypted_path.write_bytes(fernet.encrypt(content))
    return str(encrypted_path), digest


def decrypt_file(encrypted_path: str) -> bytes:
    return get_fernet().decrypt(Path(encrypted_path).read_bytes())

