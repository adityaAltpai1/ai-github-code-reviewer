"""Small OpenRouter client built on the OpenAI Python SDK."""

from openai import (
    APIConnectionError,
    APIStatusError,
    AuthenticationError,
    OpenAI,
    OpenAIError,
    RateLimitError,
)

from config import Config


OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"


class AIClientError(RuntimeError):
    """Raised when an OpenRouter request cannot be completed."""


class AIClient:
    """Send text instructions to the configured OpenRouter model."""

    def __init__(self, config: Config):
        self.model = config.openrouter_model
        self.client = OpenAI(
            api_key=config.openrouter_api_key,
            base_url=OPENROUTER_BASE_URL,
        )

    def send_instruction(self, instruction: str) -> str:
        """Send one text instruction and return the model's text response."""
        if not instruction.strip():
            raise AIClientError("The instruction cannot be empty.")

        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=[{"role": "user", "content": instruction}],
            )
        except AuthenticationError as error:
            raise AIClientError(
                "OpenRouter rejected the API key. Check OPENROUTER_API_KEY in ai-agent/.env."
            ) from error
        except RateLimitError as error:
            raise AIClientError(
                "OpenRouter rate limit exceeded. Wait and try again, or check your model limits."
            ) from error
        except APIConnectionError as error:
            raise AIClientError(
                f"Could not connect to OpenRouter. Check your network connection. Details: {error}"
            ) from error
        except APIStatusError as error:
            raise AIClientError(
                f"OpenRouter returned an API error (HTTP {error.status_code}): {error.message}"
            ) from error
        except OpenAIError as error:
            raise AIClientError(f"OpenRouter request failed: {error}") from error

        if not response.choices:
            raise AIClientError("The model returned an empty response.")

        content = response.choices[0].message.content
        if not isinstance(content, str) or not content.strip():
            raise AIClientError("The model returned an empty response.")

        return content.strip()
