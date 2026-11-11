#!/usr/bin/env python3
"""
Infisical Python Secret Manager Module (secret_manager.py)

역할:
  - Infisical Python SDK(또는 Fallback os.environ / 로컬 .env)를 통해
    Python 코드 레벨에서 안전하고 간결하게 시크릿을 조회
  - In-Memory 캐싱(TTL) 지원으로 빈번한 API 호출 부하 감소
  - Infisical 서버 장애 시 로컬 환경변수 및 .env 파일로 투명하게 Fallback
  - uv 기반 가상환경 및 표준 pip 완벽 호환
"""

import os
import sys
import time
import logging
from pathlib import Path
from typing import Dict, Optional, Any

# 로깅 설정
logger = logging.getLogger("SecretManager")
if not logger.handlers:
    handler = logging.StreamHandler()
    formatter = logging.Formatter("[%(levelname)s] [SecretManager] %(message)s")
    handler.setFormatter(formatter)
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)


class SecretManager:
    """Infisical 기반 중앙 시크릿 조회 헬퍼 클래스 (싱글톤 지원)."""

    _instance: Optional["SecretManager"] = None

    def __init__(
        self,
        api_url: Optional[str] = None,
        client_id: Optional[str] = None,
        client_secret: Optional[str] = None,
        project_id: Optional[str] = None,
        environment: Optional[str] = None,
        cache_ttl: int = 300,
        auto_load_dotenv: bool = True,
    ):
        """
        :param api_url: Infisical 서버 주소 (기본값: INFISICAL_API_URL 또는 http://localhost:8080)
        :param client_id: Machine Identity Client ID
        :param client_secret: Machine Identity Client Secret
        :param project_id: Infisical Project ID (Workspace ID)
        :param environment: 타겟 환경 (예: prod, dev, staging)
        :param cache_ttl: 인메모리 캐시 유지 시간(초)
        :param auto_load_dotenv: 로컬 .env 자동 탐색 여부
        """
        self.api_url = (api_url or os.getenv("INFISICAL_API_URL") or "http://localhost:8080").rstrip("/")
        self.client_id = client_id or os.getenv("INFISICAL_CLIENT_ID") or ""
        self.client_secret = client_secret or os.getenv("INFISICAL_CLIENT_SECRET") or ""
        self.project_id = project_id or os.getenv("INFISICAL_PROJECT_ID") or ""
        self.environment = environment or os.getenv("INFISICAL_ENV") or "prod"

        self.cache_ttl = cache_ttl
        self._cache: Dict[str, str] = {}
        self._cache_timestamp: float = 0.0

        self.client = None
        self._sdk_available = False

        if auto_load_dotenv:
            self._load_fallback_dotenv()

        self._init_sdk()

    @classmethod
    def get_instance(cls, **kwargs) -> "SecretManager":
        """싱글톤 인스턴스 반환."""
        if cls._instance is None:
            cls._instance = cls(**kwargs)
        return cls._instance

    def _load_fallback_dotenv(self) -> None:
        """로컬 .env 파일 탐색 및 로드 (python-dotenv 지원 또는 기본 파서)."""
        candidate_paths = [
            Path.cwd() / ".env",
            Path(__file__).resolve().parent / ".env",
            Path.home() / ".env.secrets",
        ]

        # 1. python-dotenv 사용 시도
        try:
            from dotenv import load_dotenv  # type: ignore

            for p in candidate_paths:
                if p.is_file():
                    load_dotenv(p, override=False)
                    return
        except ImportError:
            pass

        # 2. 내장 수동 파서 (의존성 없는 환경 호환)
        for p in candidate_paths:
            if p.is_file():
                try:
                    with open(p, "r", encoding="utf-8") as f:
                        for line in f:
                            line = line.strip()
                            if not line or line.startswith("#") or "=" not in line:
                                continue
                            k, v = line.split("=", 1)
                            k = k.strip()
                            v = v.strip().strip("'\"")
                            if k not in os.environ:
                                os.environ[k] = v
                    return
                except Exception as e:
                    logger.debug(f".env 파일 로드 실패 ({p}): {e}")

    def _init_sdk(self) -> None:
        """Infisical Python SDK 초기화."""
        if not self.client_id or not self.client_secret:
            logger.debug("INFISICAL_CLIENT_ID 또는 CLIENT_SECRET 미지정 -> 로컬 환경변수 Fallback 모드")
            return

        try:
            # infisical-python 공식 SDK import 시도
            from infisical_client import InfisicalClient, ClientSettings, AuthenticationOptions, UniversalAuthMethod  # type: ignore

            settings = ClientSettings(
                auth=AuthenticationOptions(
                    universal_auth=UniversalAuthMethod(
                        client_id=self.client_id,
                        client_secret=self.client_secret,
                    )
                ),
                site_url=self.api_url,
            )
            self.client = InfisicalClient(settings=settings)
            self._sdk_available = True
            logger.debug(f"Infisical SDK 연결 초기화 완료 ({self.api_url})")
        except ImportError:
            # 구버전 infisical SDK import 시도 (하위 호환)
            try:
                from infisical import InfisicalClient  # type: ignore

                self.client = InfisicalClient(
                    site_url=self.api_url,
                    token=None,
                )
                self._sdk_available = True
            except ImportError:
                logger.debug("infisical SDK 미설치 -> Fallback 모드 작동")
                self._sdk_available = False
        except Exception as e:
            logger.warning(f"Infisical SDK 초기화 오류: {e} -> Fallback 모드 전환")
            self._sdk_available = False

    def get_secret(self, key: str, default: Optional[str] = None, secret_path: str = "/") -> Optional[str]:
        """
        시크릿 키 조회.
        Infisical 서버 -> 캐시 -> os.environ 순으로 조회하며 실패 시 default 반환.
        """
        now = time.time()

        # 1. 캐시 유효성 확인
        if (now - self._cache_timestamp) < self.cache_ttl and key in self._cache:
            return self._cache[key]

        # 2. Infisical SDK를 통한 원격 조회 시도
        if self._sdk_available and self.client:
            try:
                # infisical_client 최신 SDK 방식
                if hasattr(self.client, "getSecret"):
                    secret_obj = self.client.getSecret(
                        secret_name=key,
                        project_id=self.project_id,
                        environment=self.environment,
                        path=secret_path,
                    )
                    val = getattr(secret_obj, "secretValue", None) or getattr(secret_obj, "secret_value", None)
                    if val is not None:
                        self._cache[key] = str(val)
                        self._cache_timestamp = now
                        return str(val)

                # 구버전 infisical SDK 방식
                elif hasattr(self.client, "get_secret"):
                    val = self.client.get_secret(key, environment=self.environment, path=secret_path)
                    if val is not None:
                        self._cache[key] = str(val)
                        self._cache_timestamp = now
                        return str(val)
            except Exception as e:
                logger.warning(f"Infisical 서버 시크릿 조회 실패 ({key}): {e} -> 로컬 Fallback 사용")

        # 3. 로컬 os.environ Fallback
        if key in os.environ:
            val = os.environ[key]
            self._cache[key] = val
            return val

        return default

    def get_all_secrets(self, secret_path: str = "/") -> Dict[str, str]:
        """지정된 경로의 모든 시크릿을 딕셔너리로 조회."""
        results: Dict[str, str] = {}

        if self._sdk_available and self.client and hasattr(self.client, "listSecrets"):
            try:
                secret_list = self.client.listSecrets(
                    project_id=self.project_id,
                    environment=self.environment,
                    path=secret_path,
                )
                for s in secret_list:
                    name = getattr(s, "secretKey", None) or getattr(s, "secret_name", None)
                    val = getattr(s, "secretValue", None) or getattr(s, "secret_value", None)
                    if name:
                        results[name] = str(val or "")
                return results
            except Exception as e:
                logger.warning(f"Infisical 전체 시크릿 조회 실패: {e}")

        # Fallback: 현재 프로세스의 모든 환경변수 반환
        return dict(os.environ)

    def inject_to_environ(self, secret_path: str = "/") -> None:
        """Infisical의 모든 시크릿을 os.environ에 일괄 주입."""
        secrets = self.get_all_secrets(secret_path=secret_path)
        for k, v in secrets.items():
            if k not in os.environ:
                os.environ[k] = v


# 모듈 레벨 헬퍼 함수
def get_secret(key: str, default: Optional[str] = None) -> Optional[str]:
    """간편 호출용 래퍼 함수."""
    return SecretManager.get_instance().get_secret(key, default)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("사용법: python secret_manager.py <SECRET_KEY>")
        print("예시:   python secret_manager.py GERRIT_PASSWORD")
        sys.exit(1)

    target_key = sys.argv[1]
    manager = SecretManager.get_instance()
    val = manager.get_secret(target_key)

    if val is not None:
        # 안전한 마스킹 출력 (앞뒤 2글자만 노출)
        masked = f"{val[:2]}****{val[-2:]}" if len(val) >= 4 else "****"
        print(f"[OK] {target_key} 조회 성공 (값 길이: {len(val)}자, 마스킹: {masked})")
    else:
        print(f"[NOT FOUND] {target_key} 값을 찾지 못했습니다.", file=sys.stderr)
        sys.exit(1)

