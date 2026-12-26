"""LLM backends. Each speaks to a different provider API."""
from .anthropic import AnthropicBackend
from .base import BackendError, LLMBackend
from .bedrock import BedrockBackend
from .google import GoogleBackend
from .ollama import OllamaBackend
from .openai import OpenAIBackend

BACKENDS = {
    "ollama": OllamaBackend,
    "openai": OpenAIBackend,
    "anthropic": AnthropicBackend,
    "bedrock": BedrockBackend,
    "google": GoogleBackend,
}

__all__ = [
    "BACKENDS",
    "AnthropicBackend",
    "BackendError",
    "BedrockBackend",
    "GoogleBackend",
    "LLMBackend",
    "OllamaBackend",
    "OpenAIBackend",
]
