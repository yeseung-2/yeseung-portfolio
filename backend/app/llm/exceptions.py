class LLMError(Exception):
    """Base class for LLM provider errors."""


class AuthenticationError(LLMError):
    """API key or credentials rejected."""


class ModelNotFoundError(LLMError):
    """Requested model is not available to this account."""


class RateLimitError(LLMError):
    """Provider rate limit exceeded."""


class InsufficientQuotaError(LLMError):
    """Billing or quota prevents further calls."""


class ConnectionError(LLMError):
    """Network or service connectivity failure."""


class TimeoutError(LLMError):
    """Request timed out."""


class InvalidResponseError(LLMError):
    """Provider returned an unusable response."""


class UnsupportedConfigurationError(LLMError):
    """Environment or request configuration is invalid."""


class UnsupportedProviderError(LLMError):
    """LLM_PROVIDER is not supported."""