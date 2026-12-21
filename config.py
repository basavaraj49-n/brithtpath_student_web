"""Application configuration for BrightPath."""
import os
import secrets
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent


class Config:
    SECRET_KEY = os.environ.get("BRIGHTPATH_SECRET_KEY") or secrets.token_hex(32)
    DATABASE = os.environ.get("BRIGHTPATH_DATABASE", str(BASE_DIR / "instance" / "brightpath.db"))
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("BRIGHTPATH_COOKIE_SECURE", "0") == "1"
    MAX_CONTENT_LENGTH = 1 * 1024 * 1024
    SMTP_HOST = os.environ.get("BRIGHTPATH_SMTP_HOST", "")
    SMTP_PORT = int(os.environ.get("BRIGHTPATH_SMTP_PORT", "587"))
    SMTP_USER = os.environ.get("BRIGHTPATH_SMTP_USER", "")
    SMTP_PASSWORD = os.environ.get("BRIGHTPATH_SMTP_PASSWORD", "")
    MAIL_FROM = os.environ.get("BRIGHTPATH_MAIL_FROM", "")
    PUBLIC_BASE_URL = os.environ.get("BRIGHTPATH_PUBLIC_BASE_URL", "")
