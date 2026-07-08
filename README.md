# 🤖 AI Orchestrator

> Unified AI backend (LangGraph + Groq) yang menjembatani **Telegram Bot** dan **WhatsApp Bot** dengan kemampuan **RAG**, **agentic tool-use**, **RBAC per persona**, dan **durable memory extraction**.

[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.110-009688.svg)](https://fastapi.tiangolo.com/)
[![LangGraph](https://img.shields.io/badge/LangGraph-0.2+-orange.svg)](https://langchain-ai.github.io/langgraph/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

---

## ✨ Fitur Utama

| Fitur | Deskripsi |
|-------|-----------|
| 🧠 **LangGraph Router** | Intent router (`GENERAL_CHAT` vs `COMPLEX_TASK`) menggunakan `llama-3.1-8b-instant` (<300ms). |
| 💬 **Dynamic Persona (RBAC)** | Persona AI berubah otomatis per-segment (superadmin / kantor / ghs / keluarga / default). |
| 🛠️ **Agentic Tool-Use (ReAct)** | 15+ tool: web search, URL summary, RAG knowledge, LTM memory, kontak, group, reminder, backend status, durable memory. |
| 🗄️ **RAG (PostgreSQL + pgvector)** | Semantic search dokumen/PUU/arsip/SOP via `nomic-embed-text` (Ollama) + cosine distance. |
| 🧬 **Durable Memory Extraction** | Auto-ekstrak fakta jangka panjang dari chat history (Groq LLM + Ollama embedding). |
| 📨 **Multi-Platform Webhook** | Terima request dari Telegram (`editMessageText`) & WhatsApp (`webhook POST balik`). |
| 🔐 **Webhook Secret Guard** | Semua endpoint `/api/v1/*` dilindungi `X-Webhook-Secret` (MCP_WEBHOOK_SECRET / WEBHOOK_SECRET). |
| ☀️ **Daily Briefing Generator** | Endpoint khusus untuk generate briefing pagi (motivasi + jokes + fun fact) via Groq. |
| 💾 **SQLite Checkpointer** | LangGraph stateful checkpoint per `user_id` (conversation memory). |

---

## 🏗️ Arsitektur

```
┌──────────────────┐         ┌──────────────────────┐         ┌──────────────────┐
│  Telegram Bot    │         │   AI Orchestrator    │         │  WhatsApp Bot    │
│  (Node.js)       │────POST──▶  /api/v1/chat       │◀──POST───│  (Node.js + WAHA)│
└──────────────────┘  X-Key  │  (FastAPI :8001)    │  X-Key  └──────────────────┘
                              │                      │
                              │  ┌────────────────┐  │
                              │  │  LangGraph     │  │         ┌──────────────────┐
                              │  │  ┌─Router────┐ │  │         │  Ollama          │
                              │  │  │ 8b-instant│ │  │────────▶│  nomic-embed-text│
                              │  │  └────┬──────┘ │  │         │  all-minilm      │
                              │  │       ▼         │  │         └──────────────────┘
                              │  │  ┌─General────┐│  │
                              │  │  │ Chat 70B   ││  │         ┌──────────────────┐
                              │  │  ├─Complex────┤│  │────────▶│  PostgreSQL      │
                              │  │  │ ReAct 70B ││  │         │  pgvector        │
                              │  │  │ + 15 tools││  │         │  :5433           │
                              │  │  └────────────┘│  │         └──────────────────┘
                              │  └────────────────┘  │
                              │  + RBAC Persona      │         ┌──────────────────┐
                              │  + Sqlite Checkpoint │────────▶│  Groq API        │
                              │  + Briefing Gen      │         │  (8b/70b)        │
                              └──────────────────────┘         └──────────────────┘
```

### Alur Singkat

1. **Bot** (Telegram/WhatsApp) menerima pesan user → kirim ke `POST /api/v1/chat` dengan `X-Webhook-Secret`.
2. **FastAPI** validasi secret → masukkan ke `BackgroundTasks` → return `202 queued` instan.
3. **Background worker** panggil `run_orchestrator()`:
   - Build `initial_messages` (history + pesan baru).
   - **Router node** klasifikasi intent (GENERAL_CHAT / COMPLEX_TASK).
   - **General Chat** → langsung invoke LLM 70B dengan persona RBAC.
   - **Complex Task** → invoke ReAct agent + tools (RBAC-gated untuk superadmin).
4. **Response** di-`POST` balik ke webhook bot (Telegram `editMessageText` / WhatsApp custom webhook dengan `request_id` untuk idempotency).

---

## 📂 Struktur Direktori

```
ai-orchestrator/
├── main.py                   # FastAPI app: /api/v1/chat, /briefing, /memory/extract, /health
├── graph.py                  # LangGraph StateGraph: router → general_chat | complex_task
├── mcp_tools.py              # 15+ LangChain tools (RAG, web, kontak, memory, durable, dll)
├── rbac.py                   # Segment → Persona mapping (PostgreSQL-backed, hot-reload)
├── memory_extract.py         # Durable fact extraction (Groq LLM → Ollama embed)
├── auth_contacts.py          # Google Contacts OAuth helper (superadmin sync)
├── sync_contacts.py          # Google Contacts → rbac_contacts.json sync
├── contacts_sync_v2.py       # Master sync (Google + WhatsApp → PostgreSQL member_profiles)
├── scheduler_contacts_sync.py# Cron-style scheduler (systemd timer companion)
├── rbac_contacts.json        # Static fallback kontak mapping (auto-generated)
├── requirements.txt          # Python deps
├── .gitignore                # Exclude .env, *.sqlite, brain/, __pycache__
└── README.md                 # ← you are here
```

---

## 🚀 Quick Start

### 1. Prasyarat

- Python ≥ 3.10
- PostgreSQL ≥ 14 dengan ekstensi `pgvector` (database: `mcp_knowledge`, port `5433`)
- [Ollama](https://ollama.ai) running di `localhost:11434` dengan model:
  - `nomic-embed-text` (RAG)
  - `all-minilm` (LTM embedding, 384-dim)
- Akun [Groq](https://console.groq.com) untuk API key

### 2. Install

```bash
git clone https://github.com/asepsafrudin/ai-orchestrator.git
cd ai-orchestrator
python3 -m venv ../.venv  # gunakan venv terpusat MCP (lihat .clinerules)
source ../.venv/bin/activate
pip install -r requirements.txt
pip install psycopg[binary] psycopg2-binary beautifulsoup4 duckduckgo-search
```

### 3. Konfigurasi `.env`

Buat file `.env` di root direktori (atau `/home/aseps/MCP/.env` jika dipanggil dari monorepo MCP):

```dotenv
# === LLM (Groq) ===
GROQ_API_KEY=gsk_xxx...
GROQ_API_KEY_BOT_TELEGRAM=gsk_xxx...   # opsional: dedicated key untuk Telegram
GROQ_API_KEY_BOT_WHATSAPP=gsk_xxx...   # opsional: dedicated key untuk WhatsApp

# === Webhook Security ===
MCP_WEBHOOK_SECRET=rahasia-bersama-dengan-bot

# === Database ===
DATABASE_URL=postgresql://mcp_user:mcp_password_2024@localhost:5433/mcp_knowledge

# === Ollama ===
OLLAMA_URL=http://localhost:11434
EMBEDDING_MODEL=nomic-embed-text

# === Downstream Services ===
WEBHOOK_PORT=3005                       # port Node.js WhatsApp bot
WHATSAPP_BOT_URL=http://localhost:3001  # untuk durable memory callback
ORCHESTRATOR_URL=http://localhost:8001  # self-call (memory extract)
FASTAPI_URL=http://localhost:8001/api/v1/chat
```

### 4. Jalankan

```bash
# Development (auto-reload)
uvicorn main:app --host 0.0.0.0 --port 8001 --reload

# Production (systemd)
sudo systemctl enable --now ai-orchestrator.service
```

Verifikasi:
```bash
curl http://localhost:8001/health
# → {"status": "ok", "service": "Unified AI Orchestrator"}
```

Dokumentasi interaktif: buka `http://localhost:8001/docs` (Swagger UI).

---

## 🔌 API Reference

Semua endpoint di bawah prefix `/api/v1` **wajib** mengirim header `X-Webhook-Secret: $MCP_WEBHOOK_SECRET` (kecuali `/health`).

### `POST /api/v1/chat` — Chat endpoint (Telegram / WhatsApp)

**Request body** (`application/json`):
```json
{
  "platform": "whatsapp",            // "telegram" | "whatsapp"
  "user_id": "628123456789@s.whatsapp.net",
  "message": "Jam berapa sekarang?",
  "webhook_url": "http://bot:3001/webhook",
  "sender_id": "628987654321@s.whatsapp.net",
  "sender_name": "Budi",
  "group_name": "Tim PUU",           // opsional
  "history": [                        // opsional (TASK-047)
    {"role": "user", "content": "halo"},
    {"role": "assistant", "content": "halo juga!"}
  ],
  "request_id": "uuid-xxx"           // opsional (TASK-050, untuk idempotency)
}
```

**Response**: `202 Accepted`
```json
{ "status": "queued", "message": "Pesan diterima, sedang diproses di dapur AI." }
```

Background task akan:
1. Untuk **Telegram**: panggil `editMessageText` di `https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/editMessageText` dengan `chat_id=user_id`, `message_id=int(webhook_url)`.
2. Untuk **WhatsApp**: POST ke `webhook_url` dengan body `{user_id, response, status, request_id}`.

### `POST /api/v1/briefing` — Daily briefing generator

Meminta Groq generate briefing pagi (120-250 kata, format WhatsApp-friendly) lalu kirim ke `webhook_url`.

```json
{
  "platform": "whatsapp",
  "user_id": "120363xxx@g.us",
  "message": "briefing",
  "webhook_url": "http://bot:3001/webhook"
}
```

### `POST /api/v1/memory/extract` — Durable memory extraction (TASK-055)

Bot (whatsapp-bot-ai) memanggil endpoint ini via cron atau on-demand untuk mengekstrak fakta jangka panjang dari chat history.

```json
{
  "scope_type": "personal",          // "personal" | "group"
  "scope_id": "628xxx@s.whatsapp.net",
  "history": [/* max 20 turns */],
  "min_confidence": 0.6,
  "dry_run": false
}
```

**Response**:
```json
{
  "status": "ok",
  "extracted_count": 5,
  "saved_count": 4,
  "facts": [
    {"content": "User tinggal di Jakarta", "confidence": 0.92, "category": "personal_info", "source_turns": [3, 5]}
  ]
}
```

### `GET /health` — Health check (no auth)
```json
{ "status": "ok", "service": "Unified AI Orchestrator" }
```

---

## 🧰 Daftar Tools (`mcp_tools.py`)

| Tool | Akses | Fungsi |
|------|:-----:|--------|
| `get_current_time` | 🌐 publik | Tanggal & jam realtime |
| `search_mcp_knowledge` | 🌐 publik | RAG search ke PostgreSQL pgvector |
| `search_whatsapp_memory` | 🌐 publik | Cari LTM namespace `whatsapp_agent` |
| `get_group_members` | 🌐 publik | List anggota grup WA (dari bot webhook) |
| `find_contact_by_name` | 🌐 publik | Lookup nomor WA dari nama |
| `search_web` | 🌐 publik | DuckDuckGo search |
| `summarize_url` | 🌐 publik | Scrape + summarize URL |
| `get_recent_messages` | 🌐 publik | History pesan grup terakhir |
| `set_reminder` | 🌐 publik | (stub) Catat reminder |
| `get_backend_status` | 🌐 publik | Real-time system status (model, port, DB, Ollama) |
| `sync_google_contacts` | 🔒 superadmin | Sync Google Contacts → RBAC |
| `list_synced_contacts` | 🔒 superadmin | List semua kontak RBAC |
| `save_ltm_memory` | 🔒 superadmin | Simpan memori permanen ke `memories` table |
| `search_ltm_memory` | 🔒 superadmin | Cari memori di namespace tertentu |
| `sync_whatsapp_contacts` | 🔒 superadmin | Sync kontak dari memori WA bot |
| `sync_all_contacts` | 🔒 superadmin | Hybrid sync (WA + Google) |
| `sync_contacts` | 🔒 superadmin | On-demand sync ke `public.member_profiles` |
| `extract_durable_memory` | 🔒 superadmin | Trigger durable fact extraction |
| `list_durable_memory` | 🔒 superadmin | List durable memory per user |

> 🔒 = Hanya tersedia untuk user dengan `segment = "superadmin"` di `USER_SEGMENTS`. Tools ini di-inject ke agent hanya jika `user_segment == "superadmin"` (lihat `graph.py:225`).

---

## 👥 RBAC Segments

| Segment | Persona | Contoh User |
|---------|---------|-------------|
| `superadmin` | Teknis, root access, inisiatif | Asep PUU (LID `191022999048285@lid`) |
| `kantor` | Formal, profesional, ringkas | Staf perkantoran |
| `ghs` | Ramah, hangat, topik perumahan | Warga Green Garden |
| `keluarga` | Santai, penuh kasih, emoji | Keluarga Bapak Asep |
| `default` | Standar, sopan, jujur | User umum |

Segment priority: **PostgreSQL `public.member_profiles`** → fallback ke `rbac_contacts.json` (lihat `rbac.py:reload_rbac_data`).

---

## 🗄️ Skema Database yang Dipakai

| Tabel / View | Schema | Dipakai Oleh |
|--------------|--------|--------------|
| `knowledge_documents` | `public` | RAG search (`search_mcp_knowledge`) |
| `memories` | `public` | Long Term Memory (`save_ltm_memory`, `search_ltm_memory`) |
| `whatsapp_bot.memories` | `whatsapp_bot` | Durable memory (`extract_durable_memory`, `list_durable_memory`) |
| `public.member_profiles` | `public` | RBAC segment sync (`sync_contacts`) |

Pastikan extension **pgvector** aktif:
```sql
CREATE EXTENSION IF NOT EXISTS vector;
```

---

## 🧪 Testing Lokal

```bash
# Health check
curl http://localhost:8001/health

# Test chat endpoint
curl -X POST http://localhost:8001/api/v1/chat \
  -H "Content-Type: application/json" \
  -H "X-Webhook-Secret: $MCP_WEBHOOK_SECRET" \
  -d '{
    "platform": "whatsapp",
    "user_id": "628123456789@s.whatsapp.net",
    "message": "siapa nama kontak ria?",
    "webhook_url": "http://localhost:9999/dummy"
  }'

# Test model connectivity
python3 test_all_models.py
python3 test_graph.py
```

---

## 🐛 Troubleshooting

| Gejala | Solusi |
|--------|--------|
| `Gagal menghubungi mesin embedding` | Pastikan Ollama running & model `nomic-embed-text` sudah di-pull. |
| `Terjadi kesalahan saat membaca database` | Cek `DATABASE_URL`, port `5433` aktif, pgvector extension terinstall. |
| `Akses Ditolak: Webhook Secret Tidak Valid` | Bandingkan `MCP_WEBHOOK_SECRET` antara orchestrator & bot client. |
| Tools superadmin tidak muncul | Pastikan `user_segment == "superadmin"` di `rbac.py:USER_SEGMENTS` atau `public.member_profiles`. |
| `memory.sqlite` membengkak | Aman dihapus saat service mati (akan auto-recreate). Checkpoint per-user. |
| Response lambat (>10s) | Cek Groq API quota, atau tune ke `llama-3.1-8b-instant` untuk semua role. |

---

## 🛣️ Roadmap

- [ ] Migrate checkpoint dari SQLite ke PostgreSQL (shared dengan bot)
- [ ] Add streaming response (SSE) untuk chat real-time
- [ ] Implement actual `set_reminder` via Celery/APS scheduler
- [ ] Add OpenTelemetry tracing end-to-end (bot → orchestrator → LLM)
- [ ] Multi-tenant namespace isolation di durable memory

---

## 📄 Lisensi

MIT License