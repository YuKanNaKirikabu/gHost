"""Public defaults; private settings from the previous local installation stay local."""
import os
import secrets

try:
    from config_local import Config as _LocalConfig
except ModuleNotFoundError as exc:
    if exc.name != "config_local":
        raise
    _LocalConfig = object


class Config(_LocalConfig):
    SECRET_KEY = os.environ.get("GHOST_SECRET_KEY") or getattr(_LocalConfig, "SECRET_KEY", "") or secrets.token_hex(32)
    BASE_PATH = os.environ.get("GHOST_MEDIA_DIR") or getattr(_LocalConfig, "BASE_PATH", "")
    PASSWORD = os.environ.get("GHOST_PASSWORD") or getattr(_LocalConfig, "PASSWORD", "")
    DEBUG = False
    HOST = os.environ.get("GHOST_HOST") or getattr(_LocalConfig, "HOST", "127.0.0.1")
    PORT = getattr(_LocalConfig, "PORT", 5000)
    PORT_RANGE = getattr(_LocalConfig, "PORT_RANGE", (5000, 5100))

    if not PASSWORD:
        raise RuntimeError("Set GHOST_PASSWORD before starting gHost")
    if not BASE_PATH or not os.path.isdir(BASE_PATH):
        raise RuntimeError("Set GHOST_MEDIA_DIR to an existing media folder")
