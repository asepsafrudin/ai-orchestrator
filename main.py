import os
import asyncio
import sys
from pathlib import Path
from fastapi import FastAPI, Request, BackgroundTasks, HTTPException, Header
from pydantic import BaseModel
from dotenv import load_dotenv
import httpx

# Load env (TASK-047 + TASK-051 fix)
# Tambahkan parent dir ke sys.path agar 'scripts.load_env' bisa di-import
_mcp_root = Path('/home/aseps/MCP')
if str(_mcp_root) not in sys.path:
    sys.path.insert(0, str(_mcp_root))
from scripts.load_env import load_env
load_env()


def _webhook_secret():
    """TASK-051: WEBHOOK_SECRET bisa didefine sebagai MCP_WEBHOOK_SECRET (konvensi baru)
    atau WEBHOOK_SECRET (legacy). Kode ini handle keduanya."""
    return os.getenv("MCP_WEBHOOK_SECRET") or _webhook_secret()

app = FastAPI(title="Unified AI Backend (MCP)")

from typing import Optional

class ChatRequest(BaseModel):
    platform: str # "telegram" or "whatsapp"
    user_id: str
    message: str
    webhook_url: str
    sender_id: Optional[str] = None
    sender_name: Optional[str] = None
    group_name: Optional[str] = None
    # TASK-047 Fase 1a: history dari Recent Conversation Memory (whatsapp-bot-ai)
    # Format: [{role: 'user'|'assistant'|'system', content: str}, ...]
    # Optional: jika None, fallback ke behavior stateless (hanya mengandalkan checkpoint).
    history: Optional[list] = None
    # TASK-050 Fase 1d: request_id (UUID) untuk idempotency round-trip ke webhook response.
    # Bot generate saat terima pesan user, echo ini di response webhook agar bot bisa
    # gunakan sebagai externalMessageId untuk saveAssistantResponse (dedup jika retry).
    request_id: Optional[str] = None

from graph import run_orchestrator, generate_briefing

# TASK-055 Fase 2: helper untuk /memory/extract
from memory_extract import extract_facts_from_history, generate_embedding_for_text


class ExtractRequest(BaseModel):
    """TASK-055 (Fase 2): Payload untuk /api/v1/memory/extract.
    Bot (whatsapp-bot-ai) panggil endpoint ini dengan chat history user.
    Orchestrator extract durable facts via LLM, embed via Ollama, simpan ke
    whatsapp_bot.memories (memory_type='durable')."""
    scope_type: str  # 'personal' | 'group'
    scope_id: str    # JID
    history: list    # [{role, content}, ...]  (max 20 turns)
    min_confidence: float = 0.6
    dry_run: bool = False


async def process_ai_task(req: ChatRequest):
    """
    Background task: LangGraph Orchestrator
    This acts as the main kitchen/brain for processing requests asynchronously.
    """
    print(f"[{req.platform.upper()}] Processing message from {req.user_id}: {req.message}")
    history_len = len(req.history) if req.history else 0
    print(f"[{req.platform.upper()}] TASK-047: history length = {history_len} turns")

    # 2. Execute LangGraph
    response_text = await run_orchestrator(
        req.user_id,
        req.platform,
        req.message,
        sender_id=req.sender_id,
        sender_name=req.sender_name,
        group_name=req.group_name,
        history=req.history,  # TASK-047: pass history dari whatsapp-bot-ai memory
    )
    print(f"[DEBUG RESPONSE] Isi balasan AI: {response_text[:200]}...")

    # 3. Send back to Client
    try:
        async with httpx.AsyncClient() as client:
            if req.platform == "telegram":
                # req.webhook_url contains the message_id to edit
                TELEGRAM_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
                tg_url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/editMessageText"
                tg_payload = {
                    "chat_id": req.user_id,
                    "message_id": int(req.webhook_url),
                    "text": response_text,
                    "parse_mode": "HTML"
                }
                res = await client.post(tg_url, json=tg_payload, timeout=10.0)
                print(f"[TELEGRAM] Response sent, status: {res.status_code}")

            elif req.platform == "whatsapp":
                # Normal webhook — TASK-050: echo request_id untuk idempotency
                webhook_payload = {
                    "user_id": req.user_id,
                    "response": response_text,
                    "status": "success",
                }
                if req.request_id:
                    webhook_payload["request_id"] = req.request_id
                res = await client.post(req.webhook_url, json=webhook_payload, headers={"X-Webhook-Secret": _webhook_secret()}, timeout=10.0)
                print(f"[WHATSAPP] Webhook sent, status: {res.status_code} (request_id={req.request_id})")
    except Exception as e:
        print(f"[{req.platform.upper()}] Failed to send response: {e}")

@app.post("/api/v1/chat")
async def chat_endpoint(req: ChatRequest, background_tasks: BackgroundTasks, x_webhook_secret: str = Header(None)):
    """
    Entrypoint for all platforms (Telegram/WhatsApp)
    Returns instantly, processing happens in background.
    """
    if x_webhook_secret != _webhook_secret():
        raise HTTPException(status_code=403, detail="Akses Ditolak: Webhook Secret Tidak Valid")

    background_tasks.add_task(process_ai_task, req)
    return {"status": "queued", "message": "Pesan diterima, sedang diproses di dapur AI."}

@app.get("/health")
def health_check():
    return {"status": "ok", "service": "Unified AI Orchestrator"}


@app.post("/api/v1/briefing")
async def briefing_endpoint(req: ChatRequest, background_tasks: BackgroundTasks, x_webhook_secret: str = Header(None)):
    """
    Endpoint khusus untuk generate & mengirim briefing pagi.
    Menerima payload dengan webhook_url, lalu mengirim hasil ke Node.js webhook.
    """
    if x_webhook_secret != _webhook_secret():
        raise HTTPException(status_code=403, detail="Akses Ditolak: Webhook Secret Tidak Valid")

    background_tasks.add_task(process_briefing_task, req)
    return {"status": "queued", "message": "Briefing pagi sedang diproses di dapur AI."}


async def process_briefing_task(req: ChatRequest):
    """
    Background task: generate konten briefing via LangGraph Orchestrator,
    lalu kirim kembali ke Node.js webhook.
    """
    print(f"[BRIEFING] Processing briefing for group: {req.user_id}")

    try:
        # Generate konten briefing dari ai-orchestrator
        response_text = await generate_briefing()
        print(f"[BRIEFING] Konten generated: {response_text[:200]}...")

        # Kirim balasan ke WhatsApp via webhook Node.js
        async with httpx.AsyncClient() as client:
            webhook_payload = {
                "user_id": req.user_id,
                "response": response_text,
                "status": "success"
            }
            res = await client.post(
                req.webhook_url,
                json=webhook_payload,
                headers={"X-Webhook-Secret": _webhook_secret()},
                timeout=10.0
            )
            print(f"[BRIEFING] Webhook sent, status: {res.status_code}")

    except Exception as e:
        print(f"[BRIEFING] Failed to process briefing: {e}")




@app.post("/api/v1/memory/extract")
async def memory_extract_endpoint(req: ExtractRequest, x_webhook_secret: str = Header(None)):
    """TASK-055 (Fase 2): Ekstrak durable facts dari chat history.

    Dipanggil oleh whatsapp-bot-ai via cron / on-demand setelah chat selesai.
    LLM (Groq) extract fakta → embed via Ollama → simpan ke whatsapp_bot.memories
    dengan memory_type='durable'.

    Returns:
        {status, extracted_count, saved_count, facts: [...]}
    """
    if x_webhook_secret != _webhook_secret():
        raise HTTPException(status_code=403, detail="Akses Ditolak: Webhook Secret Tidak Valid")
    if not req.history:
        return {"status": "noop", "extracted_count": 0, "saved_count": 0, "facts": []}

    try:
        # 1) Extract fakta via LLM
        facts = await extract_facts_from_history(
            history=req.history,
            min_confidence=req.min_confidence,
        )
        extracted_count = len(facts)
        saved_count = 0

        if req.dry_run:
            return {
                "status": "dry_run",
                "extracted_count": extracted_count,
                "saved_count": 0,
                "facts": facts,
            }

        # 2) Untuk setiap fakta: embed + simpan ke whatsapp_bot.memories via HTTP ke bot
        # (supaya consistency: ID & schema tetap di sisi bot; orchestrator tidak langsung
        #  akses DB schema whatsapp_bot.memories — sudah ada HTTP boundary)
        WHATSAPP_BOT_URL = os.getenv("WHATSAPP_BOT_URL", "http://localhost:3001")
        for fact in facts:
            try:
                # Generate embedding via Ollama (atau fallback ke simple hash)
                embedding = await generate_embedding_for_text(fact["content"])
                # POST ke bot endpoint /memory/save_durable
                resp = httpx.post(
                    f"{WHATSAPP_BOT_URL}/memory/save_durable",
                    json={
                        "scope_type": req.scope_type,
                        "scope_id": req.scope_id,
                        "content": fact["content"],
                        "embedding": embedding,
                        "source_memory_ids": fact.get("source_turns", []),
                        "metadata": {
                            "extraction_method": "llm_groq",
                            "extraction_confidence": fact.get("confidence", 0.0),
                            "category": fact.get("category", "general"),
                        },
                    },
                    headers={"X-Webhook-Secret": _webhook_secret()},
                    timeout=10.0,
                )
                if resp.status_code == 200:
                    saved_count += 1
                else:
                    print(f"[memory/extract] save_durable HTTP {resp.status_code}: {resp.text[:200]}")
            except Exception as e:
                print(f"[memory/extract] ❌ save_durable error: {e}")

        return {
            "status": "ok",
            "extracted_count": extracted_count,
            "saved_count": saved_count,
            "facts": facts,
        }
    except Exception as e:
        print(f"[memory/extract] ❌ error: {e}")
        raise HTTPException(status_code=500, detail=f"memory/extract failed: {e}")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8001)
