from dataclasses import dataclass
from typing import Optional, Protocol


@dataclass(frozen=True)
class ProviderRequestDiagnostic:
    endpoint: str
    http_status: int | None
    duration_ms: float
    api_key_configured: bool
    failure_category: str
    exception_type: str | None = None
    exception_message: str | None = None


class FootballAPIClient(Protocol):
	async def get(self, path: str, params: Optional[dict] = None, timeout: float = 30.0) -> Optional[dict]:
		...
	async def get_with_metadata(
		self,
		path: str,
		params: Optional[dict] = None,
		timeout: float = 30.0,
		retries: int = 2,
	):
		...

	async def post(self, path: str, params: Optional[dict] = None, timeout: float = 30.0) -> Optional[dict]:
		...


__all__ = ["FootballAPIClient", "ProviderRequestDiagnostic"]
