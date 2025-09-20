import asyncio
import httpx
import json
from typing import Dict, Any, Optional, List
from abc import ABC, abstractmethod
import structlog
from tenacity import retry, stop_after_attempt, wait_exponential
from config import settings

logger = structlog.get_logger()

class BaseLLMClient(ABC):
    """Base class for LLM clients"""

    def __init__(self, config: Dict[str, Any]):
        self.config = config
        self.model = config["model"]
        self.max_tokens = config["max_tokens"]
        self.temperature = config["temperature"]

    @abstractmethod
    async def generate(self, prompt: str, **kwargs) -> str:
        """Generate text from prompt"""
        pass

    @abstractmethod
    async def generate_with_metadata(self, prompt: str, **kwargs) -> Dict[str, Any]:
        """Generate text with metadata (tokens, timing, etc.)"""
        pass

class OpenAIClient(BaseLLMClient):
    """OpenAI API client"""

    def __init__(self, config: Dict[str, Any]):
        super().__init__(config)
        self.api_key = config["api_key"]
        self.base_url = config["base_url"]
        self.client = httpx.AsyncClient(
            timeout=30.0,
            headers={"Authorization": f"Bearer {self.api_key}"}
        )

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=4, max=10))
    async def generate(self, prompt: str, **kwargs) -> str:
        """Generate text using OpenAI API"""
        response = await self.generate_with_metadata(prompt, **kwargs)
        return response["content"]

    async def generate_with_metadata(self, prompt: str, **kwargs) -> Dict[str, Any]:
        """Generate with full metadata"""
        messages = [{"role": "user", "content": prompt}]

        payload = {
            "model": self.model,
            "messages": messages,
            "max_tokens": kwargs.get("max_tokens", self.max_tokens),
            "temperature": kwargs.get("temperature", self.temperature),
            "stream": False
        }

        try:
            response = await self.client.post(
                f"{self.base_url}/chat/completions",
                json=payload
            )
            response.raise_for_status()
            data = response.json()

            return {
                "content": data["choices"][0]["message"]["content"],
                "usage": data.get("usage", {}),
                "model": data.get("model"),
                "finish_reason": data["choices"][0].get("finish_reason")
            }
        except Exception as e:
            logger.error("OpenAI API error", error=str(e))
            raise

class AnthropicClient(BaseLLMClient):
    """Anthropic Claude API client"""

    def __init__(self, config: Dict[str, Any]):
        super().__init__(config)
        self.api_key = config["api_key"]
        self.client = httpx.AsyncClient(
            timeout=30.0,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "anthropic-version": "2023-06-01"
            }
        )

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=4, max=10))
    async def generate(self, prompt: str, **kwargs) -> str:
        """Generate text using Anthropic API"""
        response = await self.generate_with_metadata(prompt, **kwargs)
        return response["content"]

    async def generate_with_metadata(self, prompt: str, **kwargs) -> Dict[str, Any]:
        """Generate with full metadata"""
        payload = {
            "model": self.model,
            "max_tokens": kwargs.get("max_tokens", self.max_tokens),
            "temperature": kwargs.get("temperature", self.temperature),
            "messages": [{"role": "user", "content": prompt}]
        }

        try:
            response = await self.client.post(
                "https://api.anthropic.com/v1/messages",
                json=payload
            )
            response.raise_for_status()
            data = response.json()

            return {
                "content": data["content"][0]["text"],
                "usage": data.get("usage", {}),
                "model": data.get("model"),
                "stop_reason": data.get("stop_reason")
            }
        except Exception as e:
            logger.error("Anthropic API error", error=str(e))
            raise

class TogetherClient(BaseLLMClient):
    """Together AI API client"""

    def __init__(self, config: Dict[str, Any]):
        super().__init__(config)
        self.api_key = config["api_key"]
        self.base_url = config["base_url"]
        self.client = httpx.AsyncClient(
            timeout=30.0,
            headers={"Authorization": f"Bearer {self.api_key}"}
        )

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=4, max=10))
    async def generate(self, prompt: str, **kwargs) -> str:
        """Generate text using Together AI API"""
        response = await self.generate_with_metadata(prompt, **kwargs)
        return response["content"]

    async def generate_with_metadata(self, prompt: str, **kwargs) -> Dict[str, Any]:
        """Generate with full metadata"""
        payload = {
            "model": self.model,
            "prompt": prompt,
            "max_tokens": kwargs.get("max_tokens", self.max_tokens),
            "temperature": kwargs.get("temperature", self.temperature),
            "stop": kwargs.get("stop", [])
        }

        try:
            response = await self.client.post(
                f"{self.base_url}/completions",
                json=payload
            )
            response.raise_for_status()
            data = response.json()

            return {
                "content": data["choices"][0]["text"],
                "usage": data.get("usage", {}),
                "model": data.get("model"),
                "finish_reason": data["choices"][0].get("finish_reason")
            }
        except Exception as e:
            logger.error("Together AI API error", error=str(e))
            raise

class OllamaClient(BaseLLMClient):
    """Ollama local API client"""

    def __init__(self, config: Dict[str, Any]):
        super().__init__(config)
        self.base_url = config["base_url"]
        self.client = httpx.AsyncClient(timeout=60.0)  # Longer timeout for local

    @retry(stop=stop_after_attempt(2), wait=wait_exponential(multiplier=1, min=2, max=5))
    async def generate(self, prompt: str, **kwargs) -> str:
        """Generate text using Ollama API"""
        response = await self.generate_with_metadata(prompt, **kwargs)
        return response["content"]

    async def generate_with_metadata(self, prompt: str, **kwargs) -> Dict[str, Any]:
        """Generate with full metadata"""
        payload = {
            "model": self.model,
            "prompt": prompt,
            "stream": False,
            "options": {
                "num_predict": kwargs.get("max_tokens", self.max_tokens),
                "temperature": kwargs.get("temperature", self.temperature)
            }
        }

        try:
            response = await self.client.post(
                f"{self.base_url}/api/generate",
                json=payload
            )
            response.raise_for_status()
            data = response.json()

            return {
                "content": data["response"],
                "model": data.get("model"),
                "done": data.get("done"),
                "context": data.get("context", [])
            }
        except Exception as e:
            logger.error("Ollama API error", error=str(e))
            raise

class LLMClient:
    """Main LLM client that routes to appropriate provider"""

    def __init__(self):
        self.config = settings.get_llm_config()
        self.provider = self._create_provider()

    def _create_provider(self) -> BaseLLMClient:
        """Create appropriate provider client"""
        provider_name = self.config["provider"]

        if provider_name == "openai":
            return OpenAIClient(self.config)
        elif provider_name == "anthropic":
            return AnthropicClient(self.config)
        elif provider_name == "together":
            return TogetherClient(self.config)
        elif provider_name == "ollama":
            return OllamaClient(self.config)
        else:
            raise ValueError(f"Unsupported LLM provider: {provider_name}")

    async def generate(self, prompt: str, **kwargs) -> str:
        """Generate text using configured provider"""
        return await self.provider.generate(prompt, **kwargs)

    async def generate_with_metadata(self, prompt: str, **kwargs) -> Dict[str, Any]:
        """Generate with metadata using configured provider"""
        return await self.provider.generate_with_metadata(prompt, **kwargs)

    async def test_connection(self) -> bool:
        """Test if the LLM provider is accessible"""
        try:
            test_prompt = "Hello! Please respond with 'OK' to confirm the connection is working."
            response = await self.generate(test_prompt, max_tokens=10)
            return "ok" in response.lower()
        except Exception as e:
            logger.error("LLM connection test failed", error=str(e))
            return False

    async def close(self):
        """Close HTTP client connections"""
        if hasattr(self.provider, 'client'):
            await self.provider.client.aclose()

# Global LLM client instance
llm_client = LLMClient()

async def get_llm_client() -> LLMClient:
    """Get LLM client instance"""
    return llm_client

async def close_llm_client():
    """Close LLM client"""
    await llm_client.close()