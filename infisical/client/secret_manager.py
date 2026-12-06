"""
Infisical Python 시크릿 헬퍼 모듈 (secret_manager.py)

특징:
  1. 최신 공식 Infisical Python SDK (`infisicalsdk`) 우선 지원 + 기존 `infisical_client` 호환
  2. 스레드 안전한 경로별 TTL 인메모리 캐싱 (`(secret_path, key)` 단위)
  3. 초기화 시 로컬 `.env`를 먼저 로드하여 `client/.env` 내 Machine Identity 설정도 자동 인식
  4. 서버 장애/네트워크 단절 시 로컬 `.env` 및 `os.environ`으로 안전 Fallback
  5. `uv` 패키지 매니저 호환 (`uv sync` / `uv pip install -r requirements.txt`)

사용 예시:
    from secret_manager import SecretManager

    sm = SecretManager.get_instance()
    gerrit_pw = sm.get_secret("GERRIT_PASSWORD")
    github_pat = sm.get_secret("GITHUB_TOKEN", default="")
    sm.inject_to_environ()
"""

from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


@dataclass
class _CacheEntry:
    value: str
    expires_at: float


def parse_dotenv_file(env_path: Path) -> Dict[str, str]:
    """Safely parse a .env file without executing shell syntax."""
    parsed: Dict[str, str] = {}
    if not env_path.exists() or not env_path.is_file():
        return parsed

    with open(env_path, "r", encoding="utf-8") as f:
        for raw_line in f:
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[len("export ") :].lstrip()
            if "=" not in line:
                continue
            k, v = line.split("=", 1)
            key = k.strip()
            if not key:
                continue
            val = v.strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
                val = val[1:-1]
            elif " #" in val:
                val = val.split(" #", 1)[0].rstrip()
            parsed[key] = val
    return parsed


_parse_dotenv_file = parse_dotenv_file


def mask_secret_for_display(value: Optional[str]) -> str:
    """Safely mask a secret value for CLI display without exposing short secrets."""
    if value is None:
        return "(not found)"
    if len(value) >= 8:
        return f"{value[:2]}****{value[-2:]}"
    return "****"


class SecretManager:
    """Thread-safe Infisical secret manager with per-key TTL cache and local .env fallback."""

    _instance: Optional[SecretManager] = None
    _instance_lock = threading.RLock()

    def __init__(
        self,
        site_url: Optional[str] = None,
        client_id: Optional[str] = None,
        client_secret: Optional[str] = None,
        project_id: Optional[str] = None,
        environment: Optional[str] = None,
        cache_ttl: int = 300,
        fallback_dotenv_paths: Optional[List[Path]] = None,
        dotenv_paths: Optional[List[Path]] = None,
        auto_load_dotenv: bool = True,
    ):
        self._lock = threading.RLock()
        self._cache: Dict[Tuple[str, str], _CacheEntry] = {}
        self._fallback_secrets: Dict[str, str] = {}
        self.cache_ttl = max(0, int(cache_ttl))

        # 1. 먼저 로컬 .env 파일을 로드하여 client/.env 내 INFISICAL_* 설정도 SDK 초기화에 반영
        paths = dotenv_paths if dotenv_paths is not None else fallback_dotenv_paths
        self._fallback_dotenv_paths = list(paths) if paths is not None else [
            Path.cwd() / ".env",
            Path(__file__).resolve().parent / ".env",
            Path.home() / ".env.secrets",
            Path("/etc/secrets/.env"),
        ]
        if auto_load_dotenv:
            self._load_fallback_dotenv()

        # 2. 명시 인자 > 환경변수 > 로컬 .env 순으로 연결 정보 확정
        self.site_url = (site_url or os.getenv("INFISICAL_API_URL") or "http://localhost:8080").rstrip("/")
        self.client_id = client_id if client_id is not None else os.getenv("INFISICAL_CLIENT_ID", "")
        self.client_secret = (
            client_secret if client_secret is not None else os.getenv("INFISICAL_CLIENT_SECRET", "")
        )
        self.project_id = project_id if project_id is not None else os.getenv("INFISICAL_PROJECT_ID", "")
        self.environment = environment or os.getenv("INFISICAL_ENV", "prod")

        self.client = None
        self._sdk_flavor: Optional[str] = None  # "infisical_sdk" | "infisical_client" | None
        self.sdk_available = False
        self._init_sdk()

    @classmethod
    def get_instance(cls, **kwargs) -> SecretManager:
        """Return process-wide singleton instance (thread-safe)."""
        with cls._instance_lock:
            if cls._instance is None:
                cls._instance = cls(**kwargs)
            return cls._instance

    @classmethod
    def reset_instance(cls) -> None:
        """Reset singleton instance (useful for tests or credential rotation)."""
        with cls._instance_lock:
            cls._instance = None

    def clear_cache(self) -> None:
        """Invalidate all cached secrets."""
        with self._lock:
            self._cache.clear()

    def _load_fallback_dotenv(self) -> None:
        """Load fallback .env files without overwriting pre-existing environment variables."""
        for env_path in self._fallback_dotenv_paths:
            if not env_path.exists():
                continue
            try:
                parsed = _parse_dotenv_file(env_path)
                for key, val in parsed.items():
                    self._fallback_secrets.setdefault(key, val)
                    os.environ.setdefault(key, val)
                if parsed:
                    logger.debug("Loaded %d entries from fallback file: %s", len(parsed), env_path)
            except Exception as e:
                logger.warning("Failed to parse fallback dotenv %s: %s", env_path, e)

    def _init_sdk(self) -> None:
        """Initialize official `infisicalsdk` (preferred) or legacy `infisical_client`."""
        if not (self.client_id and self.client_secret):
            logger.info("INFISICAL_CLIENT_ID/SECRET 미설정: 로컬 Fallback 모드로 동작합니다.")
            return

        # 1) 최신 공식 SDK: infisicalsdk (from infisical_sdk import InfisicalSDKClient)
        try:
            from infisical_sdk import InfisicalSDKClient  # type: ignore[import-not-found]

            client = InfisicalSDKClient(host=self.site_url)
            client.auth.universal_auth.login(
                client_id=self.client_id,
                client_secret=self.client_secret,
            )
            self.client = client
            self._sdk_flavor = "infisical_sdk"
            self.sdk_available = True
            logger.info("Infisical SDK(infisicalsdk) 연결 성공: %s", self.site_url)
            return
        except ImportError:
            pass
        except Exception as e:
            logger.warning("infisicalsdk 초기화 실패 (Fallback 전환): %s", e)
            return

        # 2) 기존 SDK 호환: infisical-python (infisical_client)
        try:
            from infisical_client import (  # type: ignore[import-not-found]
                AuthenticationOptions,
                ClientSettings,
                InfisicalClient,
                UniversalAuthMethod,
            )

            settings = ClientSettings(
                site_url=self.site_url,
                auth=AuthenticationOptions(
                    universal_auth=UniversalAuthMethod(
                        client_id=self.client_id,
                        client_secret=self.client_secret,
                    )
                ),
            )
            self.client = InfisicalClient(settings=settings)
            self._sdk_flavor = "infisical_client"
            self.sdk_available = True
            logger.info("Infisical SDK(infisical_client) 연결 성공: %s", self.site_url)
        except ImportError:
            logger.info("Infisical Python SDK 미설치 (`uv add infisicalsdk`). 로컬 Fallback 모드로 동작합니다.")
        except Exception as e:
            logger.warning("Infisical SDK 초기화 실패 (Fallback 전환): %s", e)

    def _fetch_remote_secret(self, key: str, secret_path: str) -> Optional[str]:
        if not (self.sdk_available and self.client and self.project_id):
            return None

        if self._sdk_flavor == "infisical_sdk":
            secret = self.client.secrets.get_secret_by_name(
                secret_name=key,
                project_id=self.project_id,
                environment_slug=self.environment,
                secret_path=secret_path,
            )
            if secret is not None and getattr(secret, "secretValue", None) is not None:
                return secret.secretValue
            if secret is not None and getattr(secret, "secret_value", None) is not None:
                return secret.secret_value
            return None

        if self._sdk_flavor == "infisical_client":
            from infisical_client import GetSecretOptions  # type: ignore[import-not-found]

            secret = self.client.getSecret(
                options=GetSecretOptions(
                    environment=self.environment,
                    project_id=self.project_id,
                    secret_name=key,
                    path=secret_path,
                )
            )
            if secret is not None and getattr(secret, "secret_value", None) is not None:
                return secret.secret_value
        return None

    def get_secret(
        self,
        key: str,
        default: Optional[str] = None,
        secret_path: str = "/",
    ) -> Optional[str]:
        """Retrieve a single secret in order: Cache -> Infisical SDK -> os.environ -> default."""
        cache_key = (secret_path, key)
        now = time.monotonic()

        with self._lock:
            entry = self._cache.get(cache_key)
            if entry is not None and now < entry.expires_at:
                return entry.value

        # 1. Infisical 원격 조회 시도
        if self.sdk_available and self.client:
            try:
                remote_val = self._fetch_remote_secret(key, secret_path)
                if remote_val is not None:
                    with self._lock:
                        self._cache[cache_key] = _CacheEntry(
                            value=remote_val,
                            expires_at=time.monotonic() + self.cache_ttl,
                        )
                    return remote_val
            except Exception as e:
                logger.warning("Infisical 원격 조회 실패 (%s): %s -> 로컬 Fallback", key, e)

        # 2. Fallback: os.environ (로컬 .env 포함)
        env_val = os.getenv(key)
        if env_val is not None:
            with self._lock:
                self._cache[cache_key] = _CacheEntry(
                    value=env_val,
                    expires_at=time.monotonic() + self.cache_ttl,
                )
            return env_val

        return default

    def get_all_secrets(self, secret_path: str = "/", include_os_env: bool = False) -> Dict[str, str]:
        """Fetch all secrets at `secret_path` (falls back to loaded .env secrets, not full os.environ)."""
        secrets_map: Dict[str, str] = {}

        if self.sdk_available and self.client and self.project_id:
            try:
                if self._sdk_flavor == "infisical_sdk":
                    resp = self.client.secrets.list_secrets(
                        project_id=self.project_id,
                        environment_slug=self.environment,
                        secret_path=secret_path,
                    )
                    items = getattr(resp, "secrets", resp) or []
                    for s in items:
                        k = getattr(s, "secretKey", None) or getattr(s, "secret_key", None)
                        v = getattr(s, "secretValue", None)
                        if v is None:
                            v = getattr(s, "secret_value", None)
                        if k is not None and v is not None:
                            secrets_map[k] = v
                elif self._sdk_flavor == "infisical_client":
                    from infisical_client import ListSecretsOptions  # type: ignore[import-not-found]

                    items = self.client.listSecrets(
                        options=ListSecretsOptions(
                            environment=self.environment,
                            project_id=self.project_id,
                            path=secret_path,
                        )
                    )
                    for s in items or []:
                        k = getattr(s, "secret_key", None)
                        v = getattr(s, "secret_value", None)
                        if k is not None and v is not None:
                            secrets_map[k] = v

                if secrets_map:
                    expires_at = time.monotonic() + self.cache_ttl
                    with self._lock:
                        for k, v in secrets_map.items():
                            self._cache[(secret_path, k)] = _CacheEntry(value=v, expires_at=expires_at)
                    return secrets_map
            except Exception as e:
                logger.warning("Infisical 전체 시크릿 조회 실패 (%s): 로컬 Fallback 전환", e)

        if include_os_env:
            return dict(os.environ)

        # Fallback: INFISICAL_* 접속 메타데이터를 제외한 로컬 .env 시크릿 반환
        return {
            k: v
            for k, v in self._fallback_secrets.items()
            if not k.startswith("INFISICAL_")
        }

    def inject_to_environ(self, secret_path: str = "/", overwrite: bool = False) -> int:
        """Inject retrieved secrets into os.environ for legacy code compatibility."""
        secrets_map = self.get_all_secrets(secret_path=secret_path)
        count = 0
        for k, v in secrets_map.items():
            if overwrite or k not in os.environ:
                os.environ[k] = v
                count += 1
        return count


if __name__ == "__main__":
    import sys

    logging.basicConfig(level=logging.INFO, format="[%(levelname)s] %(message)s")
    sm = SecretManager.get_instance()
    mode = f"Infisical SDK ({sm._sdk_flavor})" if sm.sdk_available else "Local Fallback (.env / env)"
    print(f"=== SecretManager 상태: {mode} ===")

    if len(sys.argv) > 1:
        target_key = sys.argv[1]
        val = sm.get_secret(target_key)
        if val is not None:
            print(f"{target_key} = {mask_secret_for_display(val)} (length={len(val)})")
        else:
            print(f"{target_key} = (not found)")
            sys.exit(1)
    else:
        print("사용법: python3 secret_manager.py <SECRET_KEY_NAME>")
