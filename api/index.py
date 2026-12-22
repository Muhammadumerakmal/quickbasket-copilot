"""Vercel serverless entrypoint for the FastAPI app."""
from copilot.api import app  # noqa: F401  (exposed for Vercel Python runtime)

handler = app
