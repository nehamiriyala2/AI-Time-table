"""Runtime settings, read from environment variables.  No secrets or credentials live in code.

ENVIRONMENT selects strictness:
  production   (default)  JWT_SECRET (>=32 chars) and a PostgreSQL+asyncpg DATABASE_URL are mandatory;
                          the app refuses to start otherwise.  There is NO fallback to SQLite.
  development / test      checks are relaxed so local runs and unit tests are possible.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import List

MIN_SECRET_LEN = 32


class ConfigError(RuntimeError):
    """The environment is not safe/complete enough to start."""


def _int(name: str, default: int) -> int:
    return int(os.environ.get(name, default))


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


@dataclass(frozen=True)
class Settings:
    environment: str = field(default_factory=lambda: _env("ENVIRONMENT", "production").lower())
    database_url: str = field(default_factory=lambda: _env("DATABASE_URL"))  # no default: must be explicit
    db_pool_size: int = field(default_factory=lambda: _int("DB_POOL_SIZE", 10))
    db_max_overflow: int = field(default_factory=lambda: _int("DB_MAX_OVERFLOW", 10))
    db_pool_timeout: int = field(default_factory=lambda: _int("DB_POOL_TIMEOUT_SECONDS", 30))

    jwt_secret: str = field(default_factory=lambda: _env("JWT_SECRET"))
    #: comma-separated browser origins allowed to call the API cross-site (e.g. the Vercel URL). Empty = no CORS.
    cors_origins: str = field(default_factory=lambda: _env("CORS_ORIGINS"))
    jwt_algorithm: str = "HS256"
    jwt_issuer: str = field(default_factory=lambda: _env("JWT_ISSUER", "timetable-api"))
    access_token_ttl_seconds: int = field(default_factory=lambda: _int("ACCESS_TOKEN_TTL_SECONDS", 3600))

    login_max_failures: int = field(default_factory=lambda: _int("LOGIN_MAX_FAILURES", 5))
    login_lockout_seconds: int = field(default_factory=lambda: _int("LOGIN_LOCKOUT_SECONDS", 900))

    solver_default_time_limit: int = field(default_factory=lambda: _int("SOLVER_TIME_LIMIT_SECONDS", 30))
    solver_default_workers: int = field(default_factory=lambda: _int("SOLVER_NUM_WORKERS", 8))
    solver_default_seed: int = field(default_factory=lambda: _int("SOLVER_RANDOM_SEED", 42))
    #: a GENERATING row older than this is considered dead (process crash) and may be replaced
    generation_stale_after_seconds: int = field(default_factory=lambda: _int("GENERATION_STALE_SECONDS", 3600))

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    def problems(self) -> List[str]:
        """Everything wrong with this configuration for the *current* environment."""
        errs: List[str] = []
        if len(self.jwt_secret) < MIN_SECRET_LEN:
            msg = f"JWT_SECRET must be set to a random value of at least {MIN_SECRET_LEN} characters"
            if self.is_production:
                errs.append(msg)
        if self.is_production:
            if not self.database_url:
                errs.append("DATABASE_URL is required")
            elif not self.database_url.startswith("postgresql+asyncpg://"):
                errs.append("DATABASE_URL must use the postgresql+asyncpg:// scheme in production "
                            "(SQLite and other databases are not supported)")
        if self.environment not in ("production", "development", "test"):
            errs.append("ENVIRONMENT must be production, development or test")
        if self.access_token_ttl_seconds <= 0:
            errs.append("ACCESS_TOKEN_TTL_SECONDS must be positive")
        return errs

    def require_valid(self) -> "Settings":
        errs = self.problems()
        if errs:
            raise ConfigError("Invalid configuration: " + "; ".join(errs))
        return self
