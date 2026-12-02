"""Profile discovery: picks an authorized provider that supports profiles."""
from __future__ import annotations

from services.providers.base_provider import BaseProvider
from services.providers.ytdlp_provider import YtDlpProvider

# Providers able to list a profile's publicly available videos, in order of preference.
_PROFILE_PROVIDERS: list[BaseProvider] = [YtDlpProvider()]


def register_provider(provider: BaseProvider) -> None:
    _PROFILE_PROVIDERS.append(provider)


def available_profile_provider() -> tuple[BaseProvider | None, str]:
    """Return (provider, message). Provider is None when discovery is unavailable."""
    reasons = []
    for provider in _PROFILE_PROVIDERS:
        ok, reason = provider.is_available()
        if ok and provider.supports_profiles:
            return provider, f"Using {provider.name}"
        reasons.append(f"{provider.name}: {reason}")
    if not reasons:
        return None, ("No authorized profile source is configured. "
                      "You can still import video URLs manually.")
    return None, "Profile discovery is unavailable. " + "; ".join(reasons)
