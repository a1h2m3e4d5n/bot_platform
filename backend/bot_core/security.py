from typing import Optional
from cryptography.fernet import Fernet
from django.conf import settings

fernet = Fernet(settings.ENCRYPTION_KEY.encode())

def encrypt_secret(plain_secret: Optional[str]) -> Optional[str]:
    if not plain_secret:
        return None
    return fernet.encrypt(plain_secret.encode()).decode()

def decrypt_secret(encrypted_secret: Optional[str]) -> Optional[str]:
    if not encrypted_secret:
        return None
    try:
        return fernet.decrypt(encrypted_secret.encode()).decode()
    except Exception:
        return None

def mask_secret(plain_secret: Optional[str]) -> Optional[str]:
    if not plain_secret:
        return None
    if len(plain_secret) <= 8:
        return "****"
    return f"{plain_secret[:4]}...{plain_secret[-4:]}"


def validate_public_http_url(url: str) -> str:
    """Validate an HTTP(S) URL and reject local/private network destinations."""
    import ipaddress
    import socket
    from urllib.parse import urlsplit

    value = (url or "").strip()
    try:
        parsed = urlsplit(value)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError("يسمح بروابط HTTP وHTTPS العامة فقط.")
        if parsed.username or parsed.password:
            raise ValueError("لا يسمح بروابط تحتوي على بيانات دخول.")
        if parsed.port not in (None, 80, 443):
            raise ValueError("منفذ الرابط غير مسموح.")
        host = parsed.hostname.rstrip(".").lower()
        if host in {"localhost", "localhost.localdomain"} or host.endswith((".local", ".internal", ".localhost")):
            raise ValueError("لا يسمح بالوصول إلى عناوين الشبكات الداخلية.")
        try:
            addresses = [ipaddress.ip_address(host)]
        except ValueError:
            records = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
            addresses = [ipaddress.ip_address(record[4][0]) for record in records]
        if not addresses or any(not address.is_global for address in addresses):
            raise ValueError("الرابط يشير إلى عنوان محلي أو خاص وغير مسموح.")
    except (ValueError, socket.gaierror) as exc:
        if isinstance(exc, ValueError) and str(exc).startswith(("يسمح", "لا يسمح", "منفذ", "الرابط")):
            raise
        raise ValueError("تعذر التحقق من عنوان الموقع أو أنه غير مسموح.") from exc
    return value
