# =============================================================================
# TASK-055 (Fase 2): Memory Extract — Durable Facts dari Chat History
# =============================================================================
# Lokasi: services/ai-orchestrator/memory_extract.py
# Deskripsi: Modul helper untuk endpoint /api/v1/memory/extract.
#            - extract_facts_from_history: panggil LLM (Groq) untuk extract
#              fakta durable dari chat history. Return list of {content, confidence, category, source_turns}.
#            - generate_embedding_for_text: panggil Ollama untuk embed text jadi 384-dim vector.
#
# Dipanggil dari: main.py memory_extract_endpoint
# Referensi: services/whatsapp-bot-ai/MEMORY_DESIGN.md § Fase 2
# =============================================================================

import os
import json
import re
import hashlib
import asyncio
from typing import List, Dict, Any

import httpx
from langchain_groq import ChatGroq
from langchain_core.messages import HumanMessage, SystemMessage

# Konfigurasi
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "nomic-embed-text")
EMBEDDING_DIM = 384
GROQ_API_KEY = os.getenv("GROQ_API_KEY") or os.getenv("GROQ_API_KEY_BOT_WHATSAPP")

# System prompt untuk extract fakta durable
EXTRACT_PROMPT = """You are a memory extraction specialist for a personal AI assistant.

Given a chat history between a user and the assistant, identify DURABLE FACTS that would be useful to remember long-term (months/years), NOT transient conversational details.

Examples of DURABLE facts (YES, extract):
- "User's birthday is March 15, 1985"
- "User works at Bagian PUU, Kantor Wilayah Kementerian Agama"
- "User has a daughter named Aisyah (5 years old)"
- "User prefers responses in Bahasa Indonesia with formal tone"
- "User is allergic to seafood"
- "User has a meeting every Monday at 09:00 with the head of office"
- "User's favorite programming language is Python"
- "User's spouse is named Rina, works as a doctor"

Examples of TRANSIENT details (NO, do NOT extract):
- "User said 'thank you' just now"
- "User asked about weather today"
- "User greeted the bot this morning"
- "User is currently reading a book about X" (unless they explicitly want it remembered)

Output format (JSON array, NO other text):
[
  {
    "content": "<concise fact, 1-2 sentences, written in 3rd person about the user>",
    "confidence": <float 0.0-1.0, how confident you are this is a real durable fact>,
    "category": "<one of: personal_identity, family, work, preference, health, schedule, hobby, contact, other>",
    "source_turns": [<list of turn indices from history that support this fact, 0-indexed>]
  },
  ...
]

Rules:
- Be conservative: only extract if you are >=60% confident.
- Prefer concrete facts over vague statements.
- Combine related info from multiple turns into one fact.
- Use Bahasa Indonesia if the chat is in Bahasa Indonesia, else English.
- Maximum 10 facts per call.
- Return EMPTY ARRAY [] if no durable facts found.

Chat history (most recent last):
{history_text}
"""


async def extract_facts_from_history(
    history: List[Dict[str, str]],
    min_confidence: float = 0.6,
    max_facts: int = 10,
) -> List[Dict[str, Any]]:
    """
    Panggil LLM (Groq llama-3.3-70b-versatile) untuk extract durable facts
    dari chat history.

    Args:
        history: list of {role, content} dicts (max 20 turns recommended)
        min_confidence: filter out facts dengan confidence < threshold
        max_facts: max jumlah facts yang di-return

    Returns:
        list of {content, confidence, category, source_turns} dicts
    """
    if not history or not isinstance(history, list):
        return []

    # Format history jadi teks
    history_lines = []
    for i, turn in enumerate(history):
        role = (turn or {}).get("role", "user")
        content = (turn or {}).get("content", "")
        if not content:
            continue
        role_label = "User" if role == "user" else "Assistant"
        # Truncate per turn untuk avoid token blow-up
        snippet = content[:500] + ("..." if len(content) > 500 else "")
        history_lines.append(f"[{i}] {role_label}: {snippet}")
    history_text = "\n".join(history_lines)

    if not GROQ_API_KEY:
        print("[memory_extract] ⚠️ GROQ_API_KEY tidak di-set, return empty.")
        return []

    # Panggil LLM
    try:
        llm = ChatGroq(
            api_key=GROQ_API_KEY,
            model="llama-3.1-8b-instant",  # 8b lebih cepat + JSON-friendly, 70b rentan rate-limit
            temperature=0.0,  # deterministik untuk extraction
        )
        # Pakai replace() bukan .format() karena EXTRACT_PROMPT punya literal { } di JSON contoh
        prompt = EXTRACT_PROMPT.replace("{history_text}", history_text)
        response = await llm.ainvoke([
            SystemMessage(content="You are a precise memory extraction AI. Output only valid JSON array."),
            HumanMessage(content=prompt),
        ])
        raw = response.content.strip()
    except Exception as e:
        print(f"[memory_extract] ❌ LLM error: {e!r}")
        return []

    # Parse JSON — handle kemungkinan model wrap dalam ```json ... ```
    facts = _parse_llm_json(raw)

    # Filter by confidence + limit
    filtered = [f for f in facts if f.get("confidence", 0) >= min_confidence]
    filtered = filtered[:max_facts]
    print(f"[memory_extract] ✅ Extracted {len(facts)} facts, kept {len(filtered)} after filter (min_conf={min_confidence})")
    return filtered


def _parse_llm_json(raw: str) -> List[Dict[str, Any]]:
    """Parse JSON array dari LLM output. Tolerant terhadap:
    - ```json markdown wrapper
    - Newline antara [ dan { (LLM sering beautify)
    - Missing comma antar object (LLM kadang lupa)
    - Trailing comma
    - Extra text setelah JSON ditutup
    """
    if not raw:
        return []
    s = raw.strip()
    # Strip markdown wrapper
    s = re.sub(r"^```(?:json)?\s*", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\s*```\s*$", "", s)
    # Cari posisi [ pertama
    lb = s.find("[")
    if lb == -1:
        print(f"[memory_extract] ⚠️ Tidak ada JSON array di LLM output: {s[:200]}")
        return []
    # Pakai raw_decode untuk handle trailing text
    decoder = json.JSONDecoder()
    try:
        data, end = decoder.raw_decode(s, lb)
        return data if isinstance(data, list) else []
    except json.JSONDecodeError as e:
        # Strategi 1: tambah comma sebelum } atau ] jika perlu
        # Strategi 2: ambil substring sampai ] terakhir
        rb = s.rfind("]")
        if rb > lb:
            candidate = s[lb:rb+1]
            # Insert comma jika perlu (sebelum } atau ] jika pattern "abc"  { atau ])
            candidate = re.sub(r'("[^"]*")\s*\}\s*\}', r'\1}, \2', candidate)
            candidate = re.sub(r'("source_turns"\s*:\s*\[[^\]]*\])\s*\n\s*("confidence"|"content"|"category")', r'\1,\n    \2', candidate, flags=re.IGNORECASE)
            try:
                data = json.loads(candidate)
                print(f"[memory_extract] ⚠️ Repaired JSON (inserted missing comma)")
                return data if isinstance(data, list) else []
            except json.JSONDecodeError as e2:
                # Strategi 3: ambil hanya object pertama yang valid
                try:
                    # Cari } pertama + tambah ]
                    first_close = candidate.find("}")
                    if first_close > 0:
                        repaired = "[" + candidate[:first_close+1] + "]"
                        data = json.loads(repaired)
                        print(f"[memory_extract] ⚠️ Partial recovery: only first fact")
                        return data if isinstance(data, list) else []
                except Exception:
                    pass
                print(f"[memory_extract] ❌ JSON parse error: {e2} | raw: {s[:400]}")
                return []
        print(f"[memory_extract] ❌ JSON parse error: {e} | raw: {s[:400]}")
        return []


async def generate_embedding_for_text(text: str) -> List[float]:
    """
    Panggil Ollama (nomic-embed-text) untuk embed text jadi 384-dim vector.
    Falls back ke deterministic pseudo-embedding (hash-based) jika Ollama
    tidak tersedia (supaya pipeline tidak crash).

    Args:
        text: input text (akan di-truncate ke 2000 char untuk efficiency)

    Returns:
        list of 384 floats
    """
    if not text:
        return _fallback_embedding("")

    text = text[:2000]  # truncate

    try:
        async with httpx.AsyncClient() as client:
            resp = await client.post(
                f"{OLLAMA_URL}/api/embeddings",
                json={"model": EMBEDDING_MODEL, "prompt": text},
                timeout=10.0,
            )
            resp.raise_for_status()
            data = resp.json()
            emb = data.get("embedding", [])
            if len(emb) == EMBEDDING_DIM:
                return emb
            # Jika dimensi tidak sesuai, fallback
            print(f"[memory_extract] ⚠️ Embedding dim {len(emb)} != {EMBEDDING_DIM}, fallback")
            return _fallback_embedding(text)
    except Exception as e:
        print(f"[memory_extract] ⚠️ Ollama error: {e}, fallback ke hash embedding")
        return _fallback_embedding(text)


def _fallback_embedding(text: str) -> List[float]:
    """
    Deterministic pseudo-embedding berbasis SHA-256 hash.
    Bukan semantically meaningful, tapi cukup untuk:
    1. Pipeline tidak crash jika Ollama down.
    2. Identical text → identical embedding (sehingga findSimilarDurable
       bisa detect duplicates via exact match).
    3. Berbeda text → different embedding.
    """
    if not text:
        return [0.0] * EMBEDDING_DIM
    # Hash text → bytes
    h = hashlib.sha512(text.encode("utf-8")).digest()
    # Expand hash jadi 384 floats (cycle through hash bytes)
    raw = (h * ((EMBEDDING_DIM // len(h)) + 1))[:EMBEDDING_DIM]
    # Normalize ke range [-1, 1]
    floats = [(b - 127.5) / 127.5 for b in raw]
    return floats


# Quick CLI test
if __name__ == "__main__":
    sample = [
        {"role": "user", "content": "Halo bot, nama saya Budi Santoso, saya kerja di Bagian PUU Kantor Wilayah Kemenag."},
        {"role": "assistant", "content": "Halo Budi! Senang berkenalan. Ada yang bisa saya bantu?"},
        {"role": "user", "content": "Saya punya anak bernama Aisyah, umur 5 tahun. Saya alergi seafood."},
        {"role": "assistant", "content": "Baik, saya catat ya. Hati-hati dengan makanan ya."},
        {"role": "user", "content": "Terima kasih, sampai jumpa!"},
    ]
    result = asyncio.run(extract_facts_from_history(sample, min_confidence=0.6))
    print(json.dumps(result, indent=2, ensure_ascii=False))
