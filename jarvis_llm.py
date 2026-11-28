"""Provider-agnostic LLM client abstraction for JARVIS.

This module defines the LLMClient protocol and a Groq implementation.
Provider-specific formats are normalized inside the client, not in the brain.
"""

from __future__ import annotations

import os
import base64
import io
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Iterator, Protocol, runtime_checkable

try:
    from PIL import Image
except ImportError:
    Image = None

from openai import OpenAI


@dataclass
class ToolCall:
    name: str
    arguments: str  # JSON string


@dataclass
class Message:
    content: str | None
    tool_calls: list[ToolCall] | None = None


@runtime_checkable
class LLMClient(Protocol):
    """Provider-agnostic interface for LLM interactions."""

    def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str = "auto",
        max_tokens: int = 350,
        temperature: float = 0.6,
    ) -> Message: ...

    def vision(
        self,
        image_bytes: bytes,
        question: str,
        target: str = "screen",
        max_tokens: int = 300,
    ) -> str: ...

    def stream(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str = "auto",
        max_tokens: int = 350,
        temperature: float = 0.6,
    ) -> Iterator[str]: ...

    def stt(self, audio_bytes: bytes, model: str = "whisper-large-v3") -> str: ...

    def tts(self, text: str, model: str = "orpheus", voice: str = "default") -> bytes: ...


def _get_groq_key() -> str | None:
    api_key = os.environ.get("GROQ_API_KEY", "").strip()
    if api_key:
        return api_key
    keyfile = os.path.expanduser("~/.openjarvis/free.key")
    if os.path.exists(keyfile):
        with open(keyfile, encoding="utf-8") as f:
            return f.read().strip() or None
    return None


def _get_groq_vision_model() -> str:
    return os.environ.get("JARVIS_VISION_MODEL", "qwen/qwen3.8-27b")


def _encode_image_to_data_uri(image_bytes: bytes) -> str:
    b64 = base64.b64encode(image_bytes).decode("ascii")
    return f"data:image/jpeg;base64,{b64}"


class GroqClient:
    """Groq (OpenAI-compatible) implementation of LLMClient."""

    def __init__(self, api_key: str | None = None, base_url: str = "https://api.groq.com/openai/v1"):
        self.api_key = api_key or _get_groq_key()
        if not self.api_key:
            raise ValueError("Groq API key is required")
        self._client = OpenAI(api_key=self.api_key, base_url=base_url)
        self._vision_model = _get_groq_vision_model()

    def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str = "auto",
        max_tokens: int = 350,
        temperature: float = 0.6,
    ) -> Message:
        try:
            response = self._client.chat.completions.create(
                model="openai/gpt-oss-20b",
                messages=messages,
                tools=tools,
                tool_choice=tool_choice,
                max_tokens=max_tokens,
                temperature=temperature,
            )
            msg = response.choices[0].message
            tool_calls = None
            if getattr(msg, "tool_calls", None):
                tool_calls = [
                    ToolCall(name=tc.function.name, arguments=tc.function.arguments)
                    for tc in msg.tool_calls
                ]
            return Message(content=msg.content or "", tool_calls=tool_calls)
        except Exception:
            # Re-raise for the brain's fallback logic
            raise

    def vision(
        self,
        image_bytes: bytes,
        question: str,
        target: str = "screen",
        max_tokens: int = 300,
    ) -> str:
        data_uri = _encode_image_to_data_uri(image_bytes)
        response = self._client.chat.completions.create(
            model=self._vision_model,
            messages=[
                {
                    "role": "system",
                    "content": "You are the eyes of a desktop assistant. Answer the question about the screenshot factually and concisely, based only on what is visible. If you cannot tell from the image, say you cannot tell. Do not guess.",
                },
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": question.strip()},
                        {"type": "image_url", "image_url": {"url": data_uri}},
                    ],
                },
            ],
            max_completion_tokens=max_tokens,
        )
        return (response.choices[0].message.content or "").strip()

    def stream(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str = "auto",
        max_tokens: int = 350,
        temperature: float = 0.6,
    ) -> Iterator[str]:
        stream = self._client.chat.completions.create(
            model="openai/gpt-oss-20b",
            messages=messages,
            tools=tools,
            tool_choice=tool_choice,
            max_tokens=max_tokens,
            temperature=temperature,
            stream=True,
        )
        for chunk in stream:
            if chunk.choices and chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content

    def stt(self, audio_bytes: bytes, model: str = "whisper-large-v3") -> str:
        # Groq Whisper via files API - audio_bytes is already the file content
        file_obj = io.BytesIO(audio_bytes)
        file_obj.name = "audio.wav"
        response = self._client.audio.transcriptions.create(
            model=model,
            file=file_obj,
            response_format="text",
        )
        return str(response).strip()

    def tts(self, text: str, model: str = "orpheus", voice: str = "default") -> bytes:
        # Orpheus TTS via Groq
        response = self._client.audio.speech.create(
            model=model,
            voice=voice,
            input=text,
            response_format="wav",
        )
        return response.content


def get_client(provider: str | None = None) -> LLMClient:
    """Get an LLM client for the configured provider."""
    provider = (provider or os.environ.get("JARVIS_PROVIDER", "groq")).lower()
    if provider == "groq":
        return GroqClient()
    # Anthropic and other providers will be added here
    raise ValueError(f"Unknown provider: {provider}")