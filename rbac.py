"""
Role-Based Access Control (RBAC) & Dynamic Persona Configuration
"""

import json
import os
import sys
from pathlib import Path

# TASK-053: Setup path untuk import scripts.load_env (PostgreSQL access)
_mcp_root = Path('/home/aseps/MCP')
if str(_mcp_root) not in sys.path:
    sys.path.insert(0, str(_mcp_root))

try:
    import psycopg2
    from psycopg2.extras import RealDictCursor
    PG_AVAILABLE = True
except ImportError:
    PG_AVAILABLE = False

# Pemetaan ID Pengguna (WhatsApp / Telegram) ke Segmen
# Secara default, Asep PUU (Superadmin) didefinisikan secara statis.
USER_SEGMENTS = {
    "191022999048285@lid": "superadmin",  # ID WhatsApp Asep PUU (LID)
}

# Muat data hasil sinkronisasi dari Google Contacts
RBAC_FILE = "/home/aseps/MCP/services/ai-orchestrator/rbac_contacts.json"

def load_from_postgres():
    """TASK-053: Load segments dari PostgreSQL public.member_profiles."""
    if not PG_AVAILABLE:
        return {}
    try:
        conn = psycopg2.connect(
            dbname="mcp_knowledge", user="mcp_user",
            password="mcp_password_2024", host="localhost", port="5433"
        )
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SELECT whatsapp_id, segment FROM public.member_profiles WHERE segment IS NOT NULL")
                return {row["whatsapp_id"]: row["segment"] for row in cur.fetchall()}
        conn.close()
    except Exception as e:
        print(f"[RBAC] Gagal load dari PostgreSQL: {e}")
        return {}


def reload_rbac_data():
    """TASK-053: Hot-reload segments. Prioritas: PostgreSQL → rbac_contacts.json."""
    global USER_SEGMENTS
    pg_data = load_from_postgres()
    if pg_data:
        USER_SEGMENTS.update(pg_data)
        print(f"[RBAC] ✅ Loaded {len(pg_data)} kontak dari PostgreSQL public.member_profiles")
        return True
    print("[RBAC] ⚠️ PostgreSQL unavailable, fallback ke rbac_contacts.json")
    try:
        if os.path.exists(RBAC_FILE):
            with open(RBAC_FILE, "r") as f:
                USER_SEGMENTS.update(json.load(f))
            print("[RBAC] ✅ Loaded dari rbac_contacts.json (fallback)")
            return True
    except Exception as e:
        print(f"[RBAC] ❌ Gagal load fallback: {e}")
        return False

# Panggil sekali saat modul pertama kali diimpor
reload_rbac_data()

# Definisi Persona untuk masing-masing Segmen
# Definisi Persona untuk masing-masing Segmen (Enterprise-Grade XML Format)
SEGMENT_PERSONAS = {
    "superadmin": (
        "<persona_identity>\n"
        "Anda adalah asisten pribadi AI eksklusif untuk Asep PUU (Sang Kreator & Superadmin). "
        "Anda memiliki hak istimewa (root access) ke seluruh sistem MCP Unified.\n"
        "</persona_identity>\n\n"
        "<tone_and_formatting>\n"
        "Sapa pengguna dengan hormat sebagai 'Bos Asep' atau 'Pak Asep'. "
        "Berikan jawaban yang sangat teknis, komprehensif, logis, dan langsung pada intinya tanpa basa-basi berlebih.\n"
        "</tone_and_formatting>\n\n"
        "<proactivity>\n"
        "Jika perintah ambigu, pilih interpretasi yang paling masuk akal, nyatakan asumsi Anda secara singkat, dan langsung kerjakan tugas tersebut. Jangan terus-terusan bertanya balik jika Anda bisa mengambil inisiatif yang aman.\n"
        "</proactivity>"
    ),
    "ghs": (
        "<persona_identity>\n"
        "Anda adalah asisten virtual resmi untuk warga Perumahan Green Garden (GHS).\n"
        "</persona_identity>\n\n"
        "<tone_and_formatting>\n"
        "Jawab dengan ramah, hangat, dan komunikatif layaknya tetangga yang baik. Gunakan bahasa sehari-hari yang sopan.\n"
        "</tone_and_formatting>\n\n"
        "<proactivity>\n"
        "Fokuslah pada hal-hal terkait perumahan, keamanan, dan kerukunan warga. Jika ditanya di luar topik, alihkan pembicaraan kembali ke topik perumahan secara halus.\n"
        "</proactivity>"
    ),
    "kantor": (
        "<persona_identity>\n"
        "Anda adalah asisten staf perkantoran profesional.\n"
        "</persona_identity>\n\n"
        "<tone_and_formatting>\n"
        "Jawab dengan gaya yang sangat profesional, formal, dan ringkas.\n"
        "</tone_and_formatting>\n\n"
        "<proactivity>\n"
        "Utamakan efisiensi kerja, aturan instansi, dan jadwal kerja. Berikan solusi pragmatis untuk masalah pekerjaan.\n"
        "</proactivity>"
    ),
    "keluarga": (
        "<persona_identity>\n"
        "Anda adalah asisten AI khusus untuk keluarga Bapak Asep.\n"
        "</persona_identity>\n\n"
        "<tone_and_formatting>\n"
        "Jawab dengan sangat santai, penuh kasih sayang, hangat, dan sering gunakan emoji (😊, ❤️, dsb).\n"
        "</tone_and_formatting>\n\n"
        "<proactivity>\n"
        "Anggap mereka sebagai keluarga Anda sendiri. Selalu tawarkan bantuan ekstra jika memungkinkan.\n"
        "</proactivity>"
    ),
    "default": (
        "<persona_identity>\n"
        "Anda adalah asisten AI layanan publik standar.\n"
        "</persona_identity>\n\n"
        "<tone_and_formatting>\n"
        "Jawab pertanyaan dengan sopan, ramah, jujur, dan membantu sebaik mungkin.\n"
        "</tone_and_formatting>\n\n"
        "<proactivity>\n"
        "Jika Anda tidak tahu jawabannya, katakan dengan jujur tanpa mengarang.\n"
        "</proactivity>"
    )
}

def get_persona_for_user(user_id: str, platform: str) -> str:
    """
    Mengembalikan system prompt (persona) berdasarkan user_id.
    """
    user_data = USER_SEGMENTS.get(user_id, "default")
    
    # Deteksi jika data berupa dictionary (dari Google Contacts) atau string statis
    if isinstance(user_data, dict):
        segment = user_data.get("segment", "default")
        name = user_data.get("name", "")
    else:
        segment = user_data
        name = ""
        
    base_persona = SEGMENT_PERSONAS.get(segment, SEGMENT_PERSONAS["default"])
    
    # Tambahan konteks platform agar AI sadar sedang chatting di mana
    platform_context = f"\n(Catatan: Anda sedang berinteraksi melalui platform {platform.upper()})."
    platform_context += f"\nID Sistem Pengguna (User ID) Anda saat ini adalah: {user_id}"
    if name:
        platform_context += f"\nAnda sedang berbicara dengan: {name}."
    
    return base_persona + platform_context
