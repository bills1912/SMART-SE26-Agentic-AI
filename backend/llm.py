"""
Lapisan model bahasa (LLM) yang bisa berganti penyedia tanpa mengubah kode lain.

Semua bagian aplikasi (DS-STAR, analis kebijakan, insight agent) memanggil model lewat
`buat_model(...)`, yang mengembalikan objek dengan antarmuka sama seperti
`google.generativeai.GenerativeModel`:
    model.generate_content(prompt)          -> objek dengan .text
    await model.generate_content_async(...) -> objek dengan .text

Penyedia dipilih dari variabel lingkungan:
    LLM_PROVIDER = "anthropic" | "gemini"
      (bila kosong: anthropic jika ANTHROPIC_API_KEY ada, selain itu gemini)

  Anthropic (Claude):
    ANTHROPIC_API_KEY  wajib
    ANTHROPIC_MODEL    opsional, bawaan "claude-sonnet-5-5"
    ANTHROPIC_MAX_TOKENS opsional, bawaan 8192

  Gemini:
    GEMINI_API_KEY / GOOGLE_API_KEY, LLM_MODEL (seperti sebelumnya)
"""
import json
import logging
import os
import re
from typing import Any, Optional

logger = logging.getLogger("llm")

MODEL_CLAUDE_BAWAAN = "claude-sonnet-5-5"
INSTRUKSI_JSON = (
    "Balas HANYA dengan satu objek JSON yang valid, tanpa teks pembuka/penutup "
    "dan tanpa blok kode markdown."
)


def penyedia() -> str:
    p = (os.environ.get("LLM_PROVIDER") or "").strip().lower()
    if p in ("anthropic", "claude"):
        return "anthropic"
    if p in ("gemini", "google"):
        return "gemini"
    return "anthropic" if os.environ.get("ANTHROPIC_API_KEY") else "gemini"


def nama_model() -> str:
    if penyedia() == "anthropic":
        return os.environ.get("ANTHROPIC_MODEL") or MODEL_CLAUDE_BAWAAN
    return os.environ.get("LLM_MODEL", "gemini-2.0-flash-exp")


def siap() -> bool:
    if penyedia() == "anthropic":
        return bool(os.environ.get("ANTHROPIC_API_KEY"))
    return bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"))


class _Jawaban:
    """Meniru objek respons Gemini: cukup atribut .text."""

    def __init__(self, text: str):
        self.text = text


def _rapikan_json(teks: str) -> str:
    """Ambil JSON dari jawaban (buang ``` dan teks di luar objek/array) agar json.loads() aman."""
    t = teks.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", t, re.DOTALL)
    if m:
        t = m.group(1).strip()
    try:
        json.loads(t)
        return t
    except Exception:
        pass
    awal = [i for i in (t.find("{"), t.find("[")) if i >= 0]
    if awal:
        i = min(awal)
        j = max(t.rfind("}"), t.rfind("]"))
        if j > i:
            return t[i:j + 1]
    return t


def _ke_teks(prompt: Any) -> str:
    if isinstance(prompt, str):
        return prompt
    if isinstance(prompt, (list, tuple)):
        return "\n\n".join(_ke_teks(p) for p in prompt)
    return str(prompt)


class _ModelClaude:
    def __init__(self, system_instruction: Optional[str] = None, json_output: bool = False, max_tokens: Optional[int] = None):
        import anthropic  # diimpor di sini agar mode Gemini tidak butuh paket ini

        kunci = os.environ.get("ANTHROPIC_API_KEY")
        if not kunci:
            raise ValueError("ANTHROPIC_API_KEY belum diatur")
        self._sync = anthropic.Anthropic(api_key=kunci, max_retries=3)
        self._async = anthropic.AsyncAnthropic(api_key=kunci, max_retries=3)
        self.model = nama_model()
        self.json_output = json_output
        bagian = [s for s in (system_instruction, INSTRUKSI_JSON if json_output else None) if s]
        self.system = "\n\n".join(bagian) or None
        self.max_tokens = max_tokens or int(os.environ.get("ANTHROPIC_MAX_TOKENS", "8192"))

    def _argumen(self, prompt: Any) -> dict:
        a = {"model": self.model, "max_tokens": self.max_tokens,
             "messages": [{"role": "user", "content": _ke_teks(prompt)}]}
        if self.system:
            a["system"] = self.system
        return a

    def _olah(self, resp) -> _Jawaban:
        teks = "".join(getattr(b, "text", "") for b in resp.content if getattr(b, "type", "") == "text")
        if getattr(resp, "stop_reason", None) == "max_tokens":
            logger.warning(f"[LLM] Jawaban {self.model} terpotong (max_tokens={self.max_tokens})")
        return _Jawaban(_rapikan_json(teks) if self.json_output else teks)

    def generate_content(self, prompt: Any) -> _Jawaban:
        return self._olah(self._sync.messages.create(**self._argumen(prompt)))

    async def generate_content_async(self, prompt: Any) -> _Jawaban:
        return self._olah(await self._async.messages.create(**self._argumen(prompt)))


def buat_model(system_instruction: Optional[str] = None, json_output: bool = False, model_name: Optional[str] = None,
               max_tokens: Optional[int] = None):
    """Kembalikan model siap pakai sesuai LLM_PROVIDER (antarmuka seperti GenerativeModel)."""
    if penyedia() == "anthropic":
        return _ModelClaude(system_instruction=system_instruction, json_output=json_output, max_tokens=max_tokens)

    import google.generativeai as genai

    kunci = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not kunci:
        raise ValueError("No GEMINI_API_KEY or GOOGLE_API_KEY found in environment")
    genai.configure(api_key=kunci)
    argumen: dict = {"model_name": model_name or nama_model()}
    if system_instruction:
        argumen["system_instruction"] = system_instruction
    konfigurasi: dict = {}
    if json_output:
        konfigurasi["response_mime_type"] = "application/json"
    if max_tokens:
        konfigurasi["max_output_tokens"] = max_tokens
    if konfigurasi:
        argumen["generation_config"] = konfigurasi
    return genai.GenerativeModel(**argumen)
