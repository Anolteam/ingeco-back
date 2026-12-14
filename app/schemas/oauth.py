from enum import StrEnum

from pydantic import BaseModel, Field


class OAuthProviderId(StrEnum):
    GOOGLE = "google"
    INDEED = "indeed"
    FRANCE_IDENTITE = "france_identite"
    LINKEDIN = "linkedin"


class OAuthProviderInfo(BaseModel):
    id: OAuthProviderId
    label: str
    configured: bool
    required_env_vars: list[str]
    availability_note: str | None = None


class OAuthAuthorizeResponse(BaseModel):
    provider: OAuthProviderId
    authorization_url: str


class OAuthExchangeRequest(BaseModel):
    code: str = Field(..., min_length=10, max_length=2048)
