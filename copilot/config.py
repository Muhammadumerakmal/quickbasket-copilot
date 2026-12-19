"""Environment-backed model configuration for the QuickBasket copilot."""

import os

from dotenv import load_dotenv
from langchain_core.rate_limiters import InMemoryRateLimiter
from langchain_google_genai import ChatGoogleGenerativeAI

from copilot.tracing import configure_tracing


load_dotenv()

MODEL_REQUEST_TIMEOUT_SECONDS = 30.0


def store_today() -> str:
    """Return the configured store date, defaulting to the client brief's date."""
    return os.getenv("STORE_TODAY", "2026-12-21").strip()


def get_model() -> ChatGoogleGenerativeAI:
    """Build the configured Gemini chat model with retries and request limiting."""
    configure_tracing()
    api_key = os.getenv("GOOGLE_API_KEY", "").strip()
    if not api_key:
        raise ValueError("GOOGLE_API_KEY is missing. Add it to your local .env file.")

    model_setting = os.getenv("MODEL", "").strip()
    provider, separator, model_name = model_setting.partition(":")
    if not separator or provider != "google_genai" or not model_name.strip():
        raise ValueError(
            "MODEL is missing or invalid. Use the format google_genai:MODEL-NAME."
        )

    requests_per_minute_text = os.getenv("REQUESTS_PER_MINUTE", "").strip()
    try:
        requests_per_minute = int(requests_per_minute_text)
    except ValueError as error:
        raise ValueError("REQUESTS_PER_MINUTE must be a positive integer.") from error
    if requests_per_minute <= 0:
        raise ValueError("REQUESTS_PER_MINUTE must be a positive integer.")

    rate_limiter = InMemoryRateLimiter(
        requests_per_second=requests_per_minute / 60,
        check_every_n_seconds=0.1,
        max_bucket_size=1,
    )
    return ChatGoogleGenerativeAI(
        model=model_name.strip(),
        google_api_key=api_key,
        max_retries=2,
        request_timeout=MODEL_REQUEST_TIMEOUT_SECONDS,
        rate_limiter=rate_limiter,
    )


def main() -> None:
    """Make one live model call when this module is run directly."""
    response = get_model().invoke("Reply with a short QuickBasket setup confirmation.")
    print(response.content)


if __name__ == "__main__":
    main()
