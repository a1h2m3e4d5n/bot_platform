import os
from pathlib import Path
from urllib.parse import urlparse, unquote

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BASE_DIR.parent


def load_env_file(env_path: Path):
    """Load a local .env without overriding variables supplied by the process/container."""
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


# Keep supporting the existing local backend/.env and the root .env used by Docker.
load_env_file(BASE_DIR / ".env")
load_env_file(PROJECT_ROOT / ".env")


def env_str(key: str, default: str = "") -> str:
    return os.environ.get(key, default).strip()


def env_bool(key: str, default: bool = False) -> bool:
    return env_str(key, str(default)).lower() in ("1", "true", "yes", "on")


DEBUG = env_bool("DJANGO_DEBUG", True)
SECRET_KEY = env_str(
    "DJANGO_SECRET_KEY",
    "django-insecure-local-development-key-change-before-deployment",
)

if not DEBUG and (
    not env_str("DJANGO_SECRET_KEY")
    or SECRET_KEY.startswith("django-insecure-")
    or "CHANGE_ME" in SECRET_KEY
):
    raise ImproperlyConfigured("Set a strong DJANGO_SECRET_KEY in the production environment.")

allowed_hosts_raw = env_str("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1" if DEBUG else "")
ALLOWED_HOSTS = [host.strip() for host in allowed_hosts_raw.split(",") if host.strip()]
for internal_host in ("localhost", "127.0.0.1"):
    if internal_host not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(internal_host)
if not ALLOWED_HOSTS or (not DEBUG and "*" in ALLOWED_HOSTS):
    raise ImproperlyConfigured("Set DJANGO_ALLOWED_HOSTS explicitly; wildcard hosts are not allowed in production.")

render_hostname = env_str("RENDER_EXTERNAL_HOSTNAME")
if render_hostname and render_hostname not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(render_hostname)

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "rest_framework.authtoken",
    "corsheaders",
    "bot_core",
]

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]
WSGI_APPLICATION = "config.wsgi.application"

# PostgreSQL is the default and production database. SQL Server remains an explicit
# opt-in for an existing local environment; there is intentionally no SQLite fallback.
db_engine = env_str("DB_ENGINE", "postgresql").lower()
database_url = env_str("DATABASE_URL")

if database_url:
    parsed = urlparse(database_url)
    if parsed.scheme not in ("postgres", "postgresql", "postgresql+psycopg", "postgresql+psycopg2"):
        raise ImproperlyConfigured("DATABASE_URL must use PostgreSQL.")
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": unquote(parsed.path.lstrip("/")),
            "USER": unquote(parsed.username or ""),
            "PASSWORD": unquote(parsed.password or ""),
            "HOST": parsed.hostname or "",
            "PORT": str(parsed.port or 5432),
            "CONN_MAX_AGE": int(env_str("DB_CONN_MAX_AGE", "60")),
            "OPTIONS": {"connect_timeout": int(env_str("DB_CONNECT_TIMEOUT", "5"))},
        }
    }
elif db_engine in ("postgresql", "postgres"):
    required = ["DB_NAME", "DB_USER", "DB_PASSWORD", "DB_HOST"]
    missing = [name for name in required if not env_str(name)]
    if missing:
        raise ImproperlyConfigured(
            "PostgreSQL selected but these settings are missing: " + ", ".join(missing)
        )
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": env_str("DB_NAME"),
            "USER": env_str("DB_USER"),
            "PASSWORD": env_str("DB_PASSWORD"),
            "HOST": env_str("DB_HOST"),
            "PORT": env_str("DB_PORT", "5432"),
            "CONN_MAX_AGE": int(env_str("DB_CONN_MAX_AGE", "60")),
            "OPTIONS": {"connect_timeout": int(env_str("DB_CONNECT_TIMEOUT", "5"))},
        }
    }
elif db_engine in ("sqlserver", "mssql"):
    db_host = env_str("DB_HOST")
    if not db_host:
        raise ImproperlyConfigured("DB_HOST is required when DB_ENGINE=sqlserver.")
    db_port = env_str("DB_PORT")
    host_str = f"{db_host},{db_port}" if db_port and "," not in db_host else db_host
    db_user = env_str("DB_USER")
    db_password = env_str("DB_PASSWORD")
    options = {
        "driver": env_str("DB_DRIVER", "ODBC Driver 17 for SQL Server"),
        "extra_params": env_str("DB_EXTRA_PARAMS", "TrustServerCertificate=yes"),
    }
    if not (db_user and db_password):
        options["Trusted_Connection"] = "yes"
    DATABASES = {
        "default": {
            "ENGINE": "mssql",
            "NAME": env_str("DB_NAME", "bot_platform"),
            "USER": db_user,
            "PASSWORD": db_password,
            "HOST": host_str,
            "PORT": db_port,
            "OPTIONS": options,
        }
    }
else:
    raise ImproperlyConfigured("Unsupported DB_ENGINE. Choose postgresql or sqlserver. SQLite is disabled.")

if not DEBUG and not database_url:
    for setting_name in ("DB_NAME", "DB_USER", "DB_PASSWORD", "DB_HOST"):
        if not env_str(setting_name) or "CHANGE_ME" in env_str(setting_name):
            raise ImproperlyConfigured(f"{setting_name} must be set to a real production value.")

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "ar"
TIME_ZONE = env_str("TIME_ZONE", "UTC")
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = Path(env_str("STATIC_ROOT", str(BASE_DIR / "staticfiles")))
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

cors_origins = [v.strip() for v in env_str("CORS_ALLOWED_ORIGINS").split(",") if v.strip()]
CORS_ALLOWED_ORIGINS = cors_origins
CORS_ALLOW_ALL_ORIGINS = DEBUG and not cors_origins
CSRF_TRUSTED_ORIGINS = [v.strip() for v in env_str("CSRF_TRUSTED_ORIGINS").split(",") if v.strip()]

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["bot_core.authentication.ExpiringTokenAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    # Apply a conservative IP-based limit to public login and registration endpoints.
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "anon": env_str("API_ANON_RATE_LIMIT", "30/hour"),
        "login": env_str("LOGIN_RATE_LIMIT", "10/hour"),
        "register": env_str("REGISTER_RATE_LIMIT", "5/hour"),
        "user": env_str("API_USER_RATE_LIMIT", "1000/day"),
    },
}

ENCRYPTION_KEY = env_str("ENCRYPTION_KEY")
if not ENCRYPTION_KEY or "CHANGE_ME" in ENCRYPTION_KEY:
    raise ImproperlyConfigured(
        "Set ENCRYPTION_KEY in the local or production .env file. "
        "Use the previous key to decrypt secrets already stored in the existing database."
    )

ADMIN_EMAIL = env_str("ADMIN_EMAIL", "admin@botplatform.local")
ADMIN_PASSWORD = env_str("ADMIN_PASSWORD", "Admin@123456")
if not DEBUG and (
    not env_str("ADMIN_PASSWORD")
    or ADMIN_PASSWORD == "Admin@123456"
    or "CHANGE_ME" in ADMIN_PASSWORD
):
    raise ImproperlyConfigured("Set a unique ADMIN_PASSWORD for production.")

PUBLIC_BASE_URL = env_str("PUBLIC_BASE_URL", "http://localhost:8000")
META_APP_SECRET = env_str("META_APP_SECRET")
API_TOKEN_MAX_AGE_DAYS = max(1, int(env_str("API_TOKEN_MAX_AGE_DAYS", "30")))
MAX_KNOWLEDGE_UPLOAD_BYTES = int(env_str("MAX_KNOWLEDGE_UPLOAD_BYTES", str(10 * 1024 * 1024)))
MAX_KNOWLEDGE_URL_BYTES = int(env_str("MAX_KNOWLEDGE_URL_BYTES", str(5 * 1024 * 1024)))
DATA_UPLOAD_MAX_MEMORY_SIZE = int(env_str("DATA_UPLOAD_MAX_MEMORY_SIZE", str(12 * 1024 * 1024)))
DATA_UPLOAD_MAX_NUMBER_FIELDS = 1000
UPLOAD_DIR = env_str("UPLOAD_DIR", str(BASE_DIR / "uploads"))

SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = env_bool("SECURE_SSL_REDIRECT", not DEBUG)
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
if not DEBUG:
    SECURE_HSTS_SECONDS = int(env_str("SECURE_HSTS_SECONDS", "31536000"))
    SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool("SECURE_HSTS_INCLUDE_SUBDOMAINS", True)
    SECURE_HSTS_PRELOAD = env_bool("SECURE_HSTS_PRELOAD", False)

# Celery / Redis background processing. Tasks are acknowledged only after completion.
CELERY_BROKER_URL = env_str("CELERY_BROKER_URL", "redis://redis:6379/0")
CELERY_RESULT_BACKEND = env_str("CELERY_RESULT_BACKEND", "redis://redis:6379/1")
CELERY_TASK_ACKS_LATE = True
CELERY_TASK_REJECT_ON_WORKER_LOST = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_TRACK_STARTED = True
CELERY_TASK_TIME_LIMIT = int(env_str("CELERY_TASK_TIME_LIMIT", "900"))
CELERY_TASK_SOFT_TIME_LIMIT = int(env_str("CELERY_TASK_SOFT_TIME_LIMIT", "840"))
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_RESULT_EXPIRES = 3600

