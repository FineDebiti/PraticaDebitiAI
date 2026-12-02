from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker, DeclarativeBase
from app.config import settings

LOCAL_DB_HOSTS = frozenset({
    "localhost",
    "127.0.0.1",
    "::1",
    "db",
    "db_dev",
    "db_golden",
    "db_op_staging",
    "db_operativo",
    "postgres",
    "",
})

FORBIDDEN_REMOTE_TOKENS = (
    "supabase",
    "pooler.supabase",
    "rds.amazonaws",
    "aws-",
    "neon.tech",
    "render.com",
    "elephantsql",
    "heroku",
)


def validate_database_url_policy(
    db_url: str,
    *,
    local_db_only: bool = False,
    env_name: str = "",
) -> str:
    """Impedisce connessioni verso DB cloud/Supabase negli ambienti locali o isolati."""
    url = make_url(db_url)
    driver = (url.drivername or "").lower()
    if driver.startswith("sqlite"):
        return db_url

    normalized_env = (env_name or "").strip().lower()
    enforce = bool(local_db_only or normalized_env.startswith(("dev", "operativo", "local", "golden")))
    if not enforce:
        return db_url

    host = (url.host or "").strip().strip("[]").lower()
    username = (url.username or "").strip().lower()
    for token in FORBIDDEN_REMOTE_TOKENS:
        if token in host or token in username:
            raise RuntimeError(
                f"Blocco sicurezza Local-First: target database remoto/cloud vietato "
                f"in ambiente '{env_name or 'local'}' (host={host!r})."
            )
    if host not in LOCAL_DB_HOSTS:
        raise RuntimeError(
            f"Blocco sicurezza Local-First: host DB non locale '{host}' rifiutato "
            f"in ambiente '{env_name or 'local'}'."
        )
    return db_url


_validated_db_url = validate_database_url_policy(
    settings.database_url,
    local_db_only=settings.dossierlex_local_db_only,
    env_name=settings.dossierlex_env,
)

engine = create_engine(
    _validated_db_url,
    pool_pre_ping=True,
    pool_size=5,
    max_overflow=5,
    connect_args={"prepare_threshold": None},
)
SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
