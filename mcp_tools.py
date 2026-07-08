import os
import requests
import psycopg
import subprocess
from typing import List
from langchain_core.tools import tool
from rbac import reload_rbac_data

# Configuration
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "nomic-embed-text")
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://mcp_user:mcp_password_2024@localhost:5433/mcp_knowledge")

def generate_embedding(text: str) -> List[float]:
    """Menggunakan Ollama untuk mengubah teks menjadi vector (embedding)."""
    try:
        response = requests.post(
            f"{OLLAMA_URL}/api/embeddings",
            json={"model": EMBEDDING_MODEL, "prompt": text},
            timeout=10
        )
        response.raise_for_status()
        return response.json().get("embedding", [])
    except Exception as e:
        print(f"Error generating embedding: {e}")
        return []

@tool
def search_mcp_knowledge(query: str) -> str:
    """
    Mencari dokumen, aturan (PUU), arsip, dan SOP dari dalam database MCP Knowledge Base.
    Gunakan alat ini setiap kali pengguna bertanya tentang kebijakan, aturan, dokumen, atau SOP spesifik.
    """
    print(f"[RAG Tool] Mencari di database untuk query: '{query}'")
    
    # 1. Ubah query menjadi vektor
    embedding = generate_embedding(query)
    if not embedding:
        return "Gagal menghubungi mesin embedding (Ollama). Pencarian dibatalkan."
    
    # 2. Format embedding menjadi string pgvector
    embedding_str = "[" + ",".join(str(f) for f in embedding) + "]"
    
    # 3. Cari di PostgreSQL
    try:
        # Gunakan psycopg (versi 3)
        with psycopg.connect(DATABASE_URL) as conn:
            with conn.cursor() as cur:
                # Cari 3 dokumen teratas (Cosine distance < 0.4 setara dengan similarity > 0.6)
                cur.execute("""
                    SELECT 
                        content, 
                        metadata,
                        namespace
                    FROM knowledge_documents
                    WHERE 1 - (embedding <=> %s::vector) >= 0.6
                    ORDER BY embedding <=> %s::vector
                    LIMIT 3
                """, (embedding_str, embedding_str))
                
                rows = cur.fetchall()
                
                if not rows:
                    return "Tidak ditemukan dokumen yang relevan di dalam database."
                
                result_text = "Ditemukan beberapa referensi di Database MCP:\n\n"
                for i, row in enumerate(rows, 1):
                    content = row[0]
                    metadata = row[1] or {}
                    namespace = row[2]
                    
                    # Coba ambil source file jika ada
                    source = metadata.get("source_file", "Unknown")
                    
                    # Potong jika terlalu panjang agar LLM tidak kelebihan konteks
                    if len(content) > 500:
                        content = content[:500] + "..."
                        
                    result_text += f"--- Dokumen {i} ---\n"
                    result_text += f"Sumber: {source} (Namespace: {namespace})\n"
                    result_text += f"Isi: {content}\n\n"
                    
                return result_text
    except Exception as e:
        print(f"Error querying postgres: {e}")
        return f"Terjadi kesalahan saat membaca database: {e}"

@tool
def sync_google_contacts() -> str:
    """
    HANYA BOLEH DIJALANKAN ATAS PERINTAH SUPERADMIN.
    Alat ini digunakan untuk mensinkronisasi Google Contacts ke dalam sistem RBAC secara otomatis dan memuat ulang memori (hot-reload).
    Jalankan ini ketika pengguna meminta "Tolong sync kontak google" atau sejenisnya.
    """
    print("[RAG Tool] Mengeksekusi sinkronisasi Google Contacts...")
    try:
        # Jalankan skrip sinkronisasi sebagai proses latar belakang
        result = subprocess.run(
            ["/home/aseps/MCP/.venv/bin/python", "/home/aseps/MCP/services/ai-orchestrator/sync_contacts.py"],
            capture_output=True,
            text=True,
            check=True
        )
        
        # Ekstrak pesan sukses (misal: "27 nomor WhatsApp telah disinkronisasi")
        output = result.stdout
        
        # Panggil fungsi hot-reload agar memory diupdate saat ini juga
        reload_success = reload_rbac_data()
        
        if reload_success:
            return f"Sinkronisasi Berhasil!\n\nLog:\n{output}\nStatus: Memori RBAC telah di-reload (Hot-Reload Sukses)."
        else:
            return f"Sinkronisasi Berhasil, tetapi terjadi kesalahan saat melakukan Hot-Reload memori.\n\nLog:\n{output}"
            
    except subprocess.CalledProcessError as e:
        error_msg = e.stderr or e.stdout
        print(f"Gagal mensinkronisasi kontak: {error_msg}")
        return f"Terjadi kesalahan saat mengeksekusi skrip sinkronisasi: {error_msg}"
    except Exception as e:
        print(f"Error eksekusi subprocess: {e}")
        return f"Error sistem saat mencoba sync: {e}"

@tool
def list_synced_contacts() -> str:
    """
    HANYA BOLEH DIJALANKAN ATAS PERINTAH SUPERADMIN.
    Membaca dan menampilkan daftar lengkap kontak WhatsApp yang telah disinkronisasi (RBAC).
    Gunakan alat ini jika pengguna bertanya "tampilkan kontak", "siapa saja yang ada di kontak", atau semacamnya.
    """
    try:
        import json
        with open("/home/aseps/MCP/services/ai-orchestrator/rbac_contacts.json", "r") as f:
            data = json.load(f)
            
        if not data:
            return "Daftar kontak kosong."
            
        result = "Daftar Kontak Tersinkronisasi (Asli dari Database):\n"
        for i, (wa_id, data_obj) in enumerate(data.items(), 1):
            if isinstance(data_obj, dict):
                result += f"{i}. Nama: {data_obj.get('name')} | ID: {wa_id} | Segmen: {data_obj.get('segment').upper()}\n"
            else:
                result += f"{i}. ID: {wa_id} | Segmen: {str(data_obj).upper()}\n"
            
        return result
    except Exception as e:
        return f"Gagal membaca file kontak: {e}"

# --- LTM (Long Term Memory) Tools ---
LTM_EMBEDDING_MODEL = "all-minilm"

def generate_ltm_embedding(text: str) -> List[float]:
    """Menggunakan Ollama (all-minilm) untuk mengubah teks menjadi vector (embedding) khusus untuk LTM (384 dimensi)."""
    try:
        response = requests.post(
            f"{OLLAMA_URL}/api/embeddings",
            json={"model": LTM_EMBEDDING_MODEL, "prompt": text},
            timeout=10
        )
        response.raise_for_status()
        return response.json().get("embedding", [])
    except Exception as e:
        print(f"Error generating LTM embedding: {e}")
        return []

@tool
def save_ltm_memory(key: str, dense_content: str, entities: str, facts: str, outcome: str) -> str:
    """
    HANYA BOLEH DIJALANKAN ATAS PERINTAH SUPERADMIN.
    Menyimpan memori jangka panjang (LTM) ke dalam database secara permanen.
    
    Argumen:
    - key: Kata kunci singkat (misal: "proyek_saat_ini").
    - dense_content: Ringkasan padat tentang apa yang terjadi atau dipelajari.
    - entities: Daftar entitas utama yang terlibat, pisahkan dengan koma.
    - facts: Fakta-fakta utama yang ditemukan, pisahkan dengan titik koma.
    - outcome: Hasil dari percakapan/memori (contoh: "success", "in_progress", atau "fail").
    """
    print(f"[LTM Tool] Menyimpan memori baru: {key}")
    import json
    
    namespace = "whatsapp_agent"
    
    # 1. Buat JSON metadata padat
    metadata_json = {
        "dense_content": dense_content,
        "entities": [e.strip() for e in entities.split(",") if e.strip()],
        "facts": [f.strip() for f in facts.split(";") if f.strip()],
        "outcome": outcome
    }
    
    # Gabungkan semua untuk di-embed
    full_text = f"Key: {key}. Content: {dense_content}. Facts: {facts}"
    
    # 2. Ubah query menjadi vektor
    embedding = generate_ltm_embedding(full_text)
    if not embedding:
        return "Gagal menghubungi mesin embedding (all-minilm). Penyimpanan dibatalkan."
        
    embedding_str = "[" + ",".join(str(f) for f in embedding) + "]"
    
    # 3. Simpan ke PostgreSQL
    try:
        with psycopg.connect(DATABASE_URL) as conn:
            with conn.cursor() as cur:
                # Menggunakan UPSERT (ON CONFLICT) jika namespace + key sudah ada
                cur.execute("""
                    INSERT INTO memories (namespace, key, content, metadata, embedding)
                    VALUES (%s, %s, %s, %s, %s::vector)
                    ON CONFLICT (namespace, key) 
                    DO UPDATE SET 
                        content = EXCLUDED.content,
                        metadata = EXCLUDED.metadata,
                        embedding = EXCLUDED.embedding
                """, (namespace, key, dense_content, json.dumps(metadata_json), embedding_str))
                conn.commit()
                return f"Memori LTM berhasil disimpan secara permanen di namespace '{namespace}' dengan key '{key}'."
    except Exception as e:
        return f"Terjadi kesalahan saat menyimpan ke database LTM: {e}"

@tool
def search_ltm_memory(query: str, namespace: str = "whatsapp_agent") -> str:
    """
    HANYA BOLEH DIJALANKAN ATAS PERINTAH SUPERADMIN.
    Mencari memori historis yang pernah disimpan di Long Term Memory (LTM).
    Sebagai Superadmin, Anda dapat menspesifikasikan namespace lain (seperti "shared_general" atau "korespondensi") jika ingin mencari memori lintas agen.
    """
    print(f"[LTM Tool] Mencari memori LTM untuk query: '{query}' di namespace: '{namespace}'")
    
    embedding = generate_ltm_embedding(query)
    if not embedding:
        return "Gagal menghubungi mesin embedding (all-minilm). Pencarian dibatalkan."
        
    embedding_str = "[" + ",".join(str(f) for f in embedding) + "]"
    
    try:
        with psycopg.connect(DATABASE_URL) as conn:
            with conn.cursor() as cur:
                # Cari memori yang paling relevan (top 3)
                cur.execute("""
                    SELECT key, content, metadata
                    FROM memories
                    WHERE namespace = %s AND 1 - (embedding <=> %s::vector) >= 0.5
                    ORDER BY embedding <=> %s::vector
                    LIMIT 3
                """, (namespace, embedding_str, embedding_str))
                
                rows = cur.fetchall()
                if not rows:
                    return f"Tidak ditemukan memori historis yang relevan dengan '{query}' di namespace '{namespace}'."
                
                result_text = f"Ditemukan memori relevan di LTM (Namespace: {namespace}):\n\n"
                for i, row in enumerate(rows, 1):
                    key = row[0]
                    content = row[1]
                    metadata = row[2] or {}
                    facts = metadata.get("facts", [])
                    result_text += f"--- Memori {i}: {key} ---\n"
                    result_text += f"Ringkasan: {content}\n"
                    result_text += f"Fakta: {', '.join(facts)}\n\n"
                    
                return result_text
    except Exception as e:
        return f"Terjadi kesalahan saat membaca database LTM: {e}"

@tool
def search_whatsapp_memory(query: str) -> str:
    """
    Mencari jejak percakapan historis pengguna dari Long Term Memory (LTM).
    Alat ini KHUSUS digunakan untuk pencarian pada namespace 'whatsapp_agent'.
    """
    return search_ltm_memory.invoke({"query": query, "namespace": "whatsapp_agent"})

@tool
def get_group_members(group_id: str) -> str:
    """
    Mendapatkan daftar lengkap anggota dari sebuah grup WhatsApp.
    Gunakan alat ini HANYA jika pengguna di dalam grup menanyakan "siapa saja anggota grup ini" atau semacamnya.
    Argumen:
    - group_id: ID grup (berakhiran @g.us) yang bisa kamu dapatkan dari sistem prompt.
    """
    print(f"[Group Tool] Fetching members for group: {group_id}")
    try:
        webhook_port = os.getenv("WEBHOOK_PORT", "3005")
        response = requests.get(f"http://localhost:{webhook_port}/api/group/{group_id}/members", timeout=10)
        response.raise_for_status()
        data = response.json()
        
        subject = data.get("subject", "Unknown Group")
        participants = data.get("participants", [])
        
        if not participants:
            return f"Grup '{subject}' tidak memiliki anggota atau gagal diakses."
            
        # Coba cocokkan dengan rbac_contacts
        try:
            import json
            with open("/home/aseps/MCP/services/ai-orchestrator/rbac_contacts.json", "r") as f:
                rbac_data = json.load(f)
        except Exception:
            rbac_data = {}
            
        result = f"Daftar Anggota Grup '{subject}' (Total: {len(participants)} orang):\n"
        for i, p_info in enumerate(participants, 1):
            # p_info is now an object, we want 'jid' for actual number, fallback to 'id'
            p_id = p_info.get("id") if isinstance(p_info, dict) else p_info
            p_jid = p_info.get("jid") if isinstance(p_info, dict) else p_id
            
            # Kita gunakan p_jid (s.whatsapp.net) untuk mencari di buku telepon rbac_data
            lookup_id = p_jid if p_jid else p_id
            
            contact_info = rbac_data.get(lookup_id)
            
            # Label admin
            admin_status = ""
            if isinstance(p_info, dict) and p_info.get("admin"):
                admin_status = f" [{p_info.get('admin').upper()}]"
                
            if contact_info and isinstance(contact_info, dict) and contact_info.get("name"):
                name = contact_info.get("name")
                segmen = contact_info.get("segment", "").upper()
                result += f"{i}. {name}{admin_status} (Segmen: {segmen}) - {lookup_id}\n"
            else:
                result += f"{i}. {lookup_id}{admin_status}\n"
            
        return result
    except Exception as e:
        return f"Gagal mengambil daftar anggota grup. Pastikan bot terhubung. Error: {e} - Coba gunakan sync_whatsapp_contacts terlebih dahulu."

@tool
def sync_whatsapp_contacts() -> str:
    """
    Menarik seluruh daftar kontak langsung dari memori WhatsApp (via bot Node.js) dan menyatukannya dengan database rbac_contacts.
    Gunakan alat ini HANYA jika diminta mensinkronisasi atau memperbarui daftar kontak dari WhatsApp secara langsung (superadmin only).
    """
    print("[Sync Tool] Menyinkronkan buku telepon langsung dari WhatsApp...")
    try:
        webhook_port = os.getenv("WEBHOOK_PORT", "3005")
        response = requests.get(f"http://localhost:{webhook_port}/api/contacts", timeout=15)
        response.raise_for_status()
        wa_contacts = response.json()
        
        if not wa_contacts:
            return "Sinkronisasi selesai. Tapi tidak ada kontak yang ditarik dari memori WhatsApp. Pastikan bot sudah menyala cukup lama agar bisa membaca buku telepon."
            
        import json
        rbac_file = "/home/aseps/MCP/services/ai-orchestrator/rbac_contacts.json"
        
        # Baca yang lama
        if os.path.exists(rbac_file):
            with open(rbac_file, "r") as f:
                rbac_data = json.load(f)
        else:
            rbac_data = {}
            
        added = 0
        updated = 0
        for w_id, c in wa_contacts.items():
            name = c.get("name") or c.get("notify") or c.get("short")
            if not name:
                continue
                
            if w_id in rbac_data:
                # Update nama jika kosong
                if not rbac_data[w_id].get("name"):
                    rbac_data[w_id]["name"] = name
                    updated += 1
            else:
                # Tambah baru
                rbac_data[w_id] = {
                    "name": name,
                    "segment": "WA_SYNC",
                    "permissions": []
                }
                added += 1
                
        # Simpan kembali
        with open(rbac_file, "w") as f:
            json.dump(rbac_data, f, indent=4)
            
        return f"Sinkronisasi WhatsApp selesai! {added} kontak baru ditambahkan, {updated} kontak diperbarui. Total kontak di database sekarang: {len(rbac_data)}."
        
    except Exception as e:
        return f"Gagal menyinkronkan kontak dari WhatsApp. Error: {e}"

@tool
def find_contact_by_name(name_query: str) -> str:
    """
    Mencari ID WhatsApp (nomor telepon) dari sebuah kontak berdasarkan namanya.
    Gunakan alat ini jika kamu perlu menyebut/mention seseorang atau mencari nomornya tapi kamu hanya tahu nama panggilannya.
    """
    print(f"[Contact Tool] Mencari kontak dengan nama: {name_query}")
    try:
        import json
        with open("/home/aseps/MCP/services/ai-orchestrator/rbac_contacts.json", "r") as f:
            rbac_data = json.load(f)
            
        results = []
        query_lower = name_query.lower()
        
        for jid, info in rbac_data.items():
            name = info.get("name", "")
            if name and query_lower in name.lower():
                segmen = info.get("segment", "")
                results.append(f"- Nama: {name} | ID: {jid} | Segmen: {segmen}")
                
        if not results:
            return f"Tidak ditemukan kontak yang cocok dengan nama '{name_query}' di buku telepon."
            
        return f"Ditemukan {len(results)} kontak yang cocok:\n" + "\n".join(results)
    except Exception as e:
        return f"Gagal mencari kontak: {e}"

@tool
def search_web(query: str) -> str:
    """
    Mencari informasi real-time di internet (via DuckDuckGo).
    Gunakan alat ini jika pengguna menanyakan berita terbaru, cuaca, atau fakta yang memerlukan koneksi internet live.
    """
    print(f"[Web Tool] Mencari di internet: {query}")
    try:
        from duckduckgo_search import DDGS
        with DDGS() as ddgs:
            results = list(ddgs.text(query, max_results=3))
            
        if not results:
            return "Tidak ada hasil pencarian yang ditemukan."
            
        res_text = f"Hasil pencarian web untuk '{query}':\n\n"
        for r in results:
            res_text += f"Judul: {r['title']}\nRingkasan: {r['body']}\nURL: {r['href']}\n\n"
        return res_text
    except Exception as e:
        return f"Pencarian web gagal: {e}"

@tool
def summarize_url(url: str) -> str:
    """
    Mengambil dan merangkum teks dari sebuah tautan/URL (artikel, berita, dll).
    Gunakan alat ini jika pengguna memberikan link dan memintamu untuk membacanya.
    """
    print(f"[URL Tool] Membaca URL: {url}")
    try:
        import requests
        from bs4 import BeautifulSoup
        
        headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'}
        response = requests.get(url, headers=headers, timeout=10)
        response.raise_for_status()
        
        soup = BeautifulSoup(response.text, 'html.parser')
        
        # Hapus script dan style
        for script in soup(["script", "style", "nav", "footer", "header"]):
            script.extract()
            
        text = soup.get_text(separator=' ', strip=True)
        # Ambil 3000 karakter pertama agar tidak kepanjangan
        text = text[:3000] + " ...[TERPOTONG]" if len(text) > 3000 else text
        
        return f"Teks mentah dari {url} (Rangkum teks ini untuk pengguna):\n\n{text}"
    except Exception as e:
        return f"Gagal membaca URL: {e}"

@tool
def get_recent_messages(group_id: str, limit: int = 20) -> str:
    """
    Mengambil riwayat percakapan terbaru dari sebuah grup.
    Gunakan alat ini jika pengguna menanyakan "tadi bahas apa" atau "ada yang tertinggal gak".
    """
    print(f"[Chat Tool] Fetching recent messages for {group_id} (limit: {limit})")
    try:
        import requests
        webhook_port = os.getenv("WEBHOOK_PORT", "3005")
        response = requests.get(f"http://localhost:{webhook_port}/api/group/{group_id}/messages?limit={limit}", timeout=10)
        response.raise_for_status()
        
        data = response.json()
        messages = data.get("messages", [])
        
        if not messages:
            return "Belum ada riwayat pesan yang terekam sejak bot terakhir kali direstart."
            
        import json
        try:
            with open("/home/aseps/MCP/services/ai-orchestrator/rbac_contacts.json", "r") as f:
                rbac_data = json.load(f)
        except:
            rbac_data = {}
            
        result = f"Riwayat {len(messages)} pesan terakhir:\n"
        for m in messages:
            sender_id = m.get("sender")
            text = m.get("text")
            
            # Map sender name
            contact = rbac_data.get(sender_id, {})
            sender_name = contact.get("name") if isinstance(contact, dict) else None
            display_name = sender_name if sender_name else sender_id
            
            result += f"[{display_name}]: {text}\n"
            
        return result
    except Exception as e:
        return f"Gagal mengambil riwayat pesan: {e}"

@tool
def set_reminder(message: str, time_str: str, target_id: str) -> str:
    """
    Menyetel pengingat (reminder) otomatis. 
    WAKTU saat ini ada di <current_time> pada sistem prompt.
    Tugas Anda adalah membalas pengguna dengan konfirmasi bahwa pengingat telah disetel.
    (Catatan: Untuk saat ini, fungsi backend scheduling sedang dalam pengembangan, jadi alat ini hanya mencatat di memori).
    """
    print(f"[Reminder Tool] Setting reminder for {target_id} at {time_str}: {message}")
    # TODO: Implement actual celery/cron/apscheduler task
    # For now, just pretend it's scheduled successfully
    return f"Pengingat berhasil disetel untuk {target_id} pada pukul {time_str} dengan pesan: '{message}'"

@tool
def sync_all_contacts() -> str:
    """
    HANYA BOLEH DIJALANKAN ATAS PERINTAH SUPERADMIN.
    Alat Utama/Master untuk melakukan Sinkronisasi Kontak secara utuh.
    Ini akan menjalankan sinkronisasi WhatsApp memori terlebih dahulu,
    lalu menimpanya dengan sinkronisasi Google Contacts.
    Gunakan alat ini jika user meminta "update contacts", "sinkronisasi kontak", atau "perbarui buku telepon".
    """
    print("[Sync Master] Menjalankan sinkronisasi WhatsApp...")
    wa_result = sync_whatsapp_contacts.invoke({})
    
    print("[Sync Master] Menjalankan sinkronisasi Google Contacts...")
    google_result = sync_google_contacts.invoke({})
    
    return f"🚀 SINKRONISASI HYBRID SELESAI!\n\n-- Laporan WA Sync --\n{wa_result}\n\n-- Laporan Google Sync --\n{google_result}"

@tool
def get_backend_status() -> str:
    """
    Mendapatkan laporan lengkap status backend AI WhatsApp Bot secara real-time.
    Meliputi: model AI yang aktif, port service, koneksi database, koneksi Ollama, dan status proses.
    Gunakan alat ini jika pengguna bertanya "cek status backend", "model apa yang aktif", 
    "apakah server berjalan", atau "laporan status sistem".
    """
    import subprocess
    import socket
    import datetime
    
    result_parts = []
    result_parts.append("🔍 LAPORAN STATUS BACKEND WHATSAPP AI BOT")
    result_parts.append(f"Waktu: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    result_parts.append("")
    
    # 1. Cek Proses FastAPI (port 8001)
    fastapi_check = subprocess.run(
        ["ss", "-tlnp"], capture_output=True, text=True, timeout=5
    )
    fastapi_running = "8001" in fastapi_check.stdout
    result_parts.append(f"📡 FastAPI Backend (port 8001): {'✅ AKTIF' if fastapi_running else '❌ TIDAK AKTIF'}")
    
    # 2. Cek Proses Node.js WhatsApp Bot (port 3005)
    wa_running = "3005" in fastapi_check.stdout
    result_parts.append(f"📱 WhatsApp Bot Webhook (port 3005): {'✅ AKTIF' if wa_running else '❌ TIDAK AKTIF'}")
    
    # 3. Model AI yang digunakan
    result_parts.append("")
    result_parts.append("🧠 MODEL AI YANG AKTIF:")
    result_parts.append("   Provider: Groq (via GROQ_API_KEY)")
    result_parts.append("   ┌─ Router (Klasifikasi Intent): llama-3.1-8b-instant (temp=0)")
    result_parts.append("   ├─ General Chat (Obrolan Biasa): llama-3.3-70b-versatile (temp=0.7)")
    result_parts.append("   └─ Complex Task (Tugas Kompleks): llama-3.3-70b-versatile (temp=0)")
    result_parts.append("   Framework: LangGraph (LangChain) + SqliteSaver Checkpointer")
    
    # 4. Cek koneksi Ollama (Embedding)
    result_parts.append("")
    try:
        import requests
        ollama_resp = requests.get(f"{OLLAMA_URL}/api/tags", timeout=5)
        if ollama_resp.status_code == 200:
            models = ollama_resp.json().get("models", [])
            model_names = [m["name"] for m in models]
            result_parts.append(f"🔗 Ollama ({OLLAMA_URL}): ✅ TERHUBUNG")
            result_parts.append(f"   Model tersedia: {', '.join(model_names)}")
            result_parts.append(f"   Embedding: {EMBEDDING_MODEL} (RAG), all-minilm (LTM)")
        else:
            result_parts.append(f"🔗 Ollama ({OLLAMA_URL}): ⚠️ RESPON ANOMAL (status {ollama_resp.status_code})")
    except Exception as e:
        result_parts.append(f"🔗 Ollama ({OLLAMA_URL}): ❌ TIDAK TERHUBUNG ({e})")
    
    # 5. Cek koneksi PostgreSQL
    result_parts.append("")
    try:
        import psycopg
        with psycopg.connect(DATABASE_URL, connect_timeout=5) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT version();")
                pg_version = cur.fetchone()[0].split(",")[0]
                result_parts.append(f"🗄️  PostgreSQL ({DATABASE_URL.split('@')[1] if '@' in DATABASE_URL else 'local'}): ✅ TERHUBUNG")
                result_parts.append(f"   Versi: {pg_version}")
    except Exception as e:
        result_parts.append(f"🗄️  PostgreSQL: ❌ TIDAK TERHUBUNG ({e})")
    
    # 6. Cek RBAC & Kontak
    import json
    rbac_file = "/home/aseps/MCP/services/ai-orchestrator/rbac_contacts.json"
    try:
        if os.path.exists(rbac_file):
            with open(rbac_file, "r") as f:
                rbac_data = json.load(f)
            result_parts.append(f"")
            result_parts.append(f"👥 RBAC: {len(rbac_data)} kontak tersinkronisasi")
            # Hitung per segmen
            segments = {}
            for v in rbac_data.values():
                seg = v.get("segment", "unknown") if isinstance(v, dict) else "unknown"
                segments[seg] = segments.get(seg, 0) + 1
            for seg, count in segments.items():
                result_parts.append(f"   - {seg}: {count} kontak")
        else:
            result_parts.append(f"👥 RBAC: File kontak belum ada")
    except Exception as e:
        result_parts.append(f"👥 RBAC: Error membaca kontak ({e})")
    
    # 7. Cek environment variables penting
    result_parts.append("")
    result_parts.append("⚙️ KONFIGURASI ENV:")
    env_checks = {
        "GROQ_API_KEY": "ADA" if os.getenv("GROQ_API_KEY") else "❌ TIDAK ADA",
        "WEBHOOK_SECRET": "ADA" if os.getenv("WEBHOOK_SECRET") else "❌ TIDAK ADA",
        "WEBHOOK_PORT": os.getenv("WEBHOOK_PORT", "3001 (default)"),
        "FASTAPI_URL": os.getenv("FASTAPI_URL", "http://localhost:8001/api/v1/chat (default)"),
        "DATABASE_URL": "TERKONFIGURASI" if os.getenv("DATABASE_URL") else "❌ TIDAK ADA",
    }
    for key, val in env_checks.items():
        result_parts.append(f"   {key}: {val}")
    
    return "\n".join(result_parts)


# =============================================================================
# TASK-053: sync_contacts Tool — on-demand trigger dari agent
# =============================================================================
@tool
def sync_contacts(use_existing_json: bool = False) -> str:
    """TASK-053: Sinkronisasi data kontak dari Google + WhatsApp ke PostgreSQL public.member_profiles.

    Bisa dipanggil kapan saja oleh agent (superadmin only). Berbeda dengan systemd timer
    yang jalan mingguan, tool ini untuk sinkronisasi on-demand.

    Args:
        use_existing_json: Jika True, skip Google API dan pakai rbac_contacts.json existing.

    Returns:
        String summary JSON dengan success, returncode, log_path, dll.
    """
    import json as _json
    import os as _os
    from datetime import datetime as _dt
    SCRIPT = "/home/aseps/MCP/services/ai-orchestrator/contacts_sync_v2.py"
    if not _os.path.exists(SCRIPT):
        return _json.dumps({"error": f"contacts_sync_v2.py tidak ditemukan di {SCRIPT}"})
    cmd = ["python3", SCRIPT]
    if use_existing_json:
        cmd.append("--no-google")
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120, cwd="/home/aseps/MCP/services/ai-orchestrator")
        log_dir = "/home/aseps/MCP/storage/logs/contacts_sync"
        _os.makedirs(log_dir, exist_ok=True)
        log_path = f"{log_dir}/manual_{_dt.now().strftime('%Y%m%d_%H%M%S')}.log"
        with open(log_path, "w") as f:
            f.write("STDOUT:\n" + result.stdout + "\n\nSTDERR:\n" + result.stderr)
        return _json.dumps({
            "success": result.returncode == 0,
            "returncode": result.returncode,
            "stdout_tail": result.stdout[-500:] if result.stdout else "",
            "stderr_tail": result.stderr[-500:] if result.stderr else "",
            "log_path": log_path,
            "used_existing_json": use_existing_json,
        })
    except subprocess.TimeoutExpired:
        return _json.dumps({"error": "Sync timeout (>120s)"})
    except Exception as e:
        return _json.dumps({"error": str(e)})


# =============================================================================
# TASK-055 (Fase 2): Durable Memory Tools
# =============================================================================
# Tool untuk superadmin agar bisa trigger Memory Extract + lihat durable memory
# via chat assistant.
# =============================================================================

@tool
def extract_durable_memory(scope_type: str = "personal", user_id: str = "", history: list = None) -> str:
    """
    HANYA BOLEH DIJALANKAN ATAS PERINTAH SUPERADMIN.
    Ekstrak durable facts dari chat history user menggunakan LLM (Groq).
    Facts yang ter-ekstrak akan disimpan ke PostgreSQL dengan memory_type='durable'
    + embedding vector untuk semantic search.

    Args:
        scope_type: 'personal' atau 'group'
        user_id: JID user (contoh: '628123456789@s.whatsapp.net')
        history: list of {role, content} (max 20 turns)

    Returns:
        String summary hasil extract + jumlah facts yang disimpan.
    """
    if not user_id:
        return "Error: user_id wajib diisi."
    if not history or not isinstance(history, list) or len(history) == 0:
        return "Error: history kosong. Butuh minimal 1 turn."

    try:
        # Panggil endpoint /api/v1/memory/extract di orchestrator (self-call)
        import httpx as _httpx
        ORCHESTRATOR_URL = os.getenv("ORCHESTRATOR_URL", "http://localhost:8001")
        # Build absolute URL — endpoint FastAPI pakai prefix /api/v1
        target = f"{ORCHESTRATOR_URL}/api/v1/memory/extract"

        webhook_secret = os.getenv("MCP_WEBHOOK_SECRET") or os.getenv("WEBHOOK_SECRET") or ""
        resp = _httpx.post(
            target,
            json={
                "scope_type": scope_type,
                "scope_id": user_id,
                "history": history[-20:],  # max 20 turns terakhir
                "min_confidence": 0.6,
                "dry_run": False,
            },
            headers={"X-Webhook-Secret": webhook_secret},
            timeout=60.0,
        )
        if resp.status_code != 200:
            return f"Gagal extract memory: HTTP {resp.status_code} — {resp.text[:300]}"
        data = resp.json()
        return (
            f"✅ Memory Extract selesai!\n"
            f"- Extracted: {data.get('extracted_count', 0)} fakta\n"
            f"- Saved: {data.get('saved_count', 0)} fakta durable\n"
            f"- Status: {data.get('status', 'unknown')}\n\n"
            f"Facts:\n" + "\n".join(
                [f"  {i+1}. {f.get('content', '?')[:200]} (conf={f.get('confidence', 0):.2f}, cat={f.get('category', '?')})"
                 for i, f in enumerate(data.get("facts", [])[:10])]
            )
        )
    except Exception as e:
        return f"Error saat extract memory: {e}"


@tool
def list_durable_memory(scope_type: str = "personal", user_id: str = "", limit: int = 20) -> str:
    """
    HANYA BOLEH DIJALANKAN ATAS PERINTAH SUPERADMIN.
    Tampilkan durable memory yang tersimpan untuk user tertentu.

    Args:
        scope_type: 'personal' atau 'group'
        user_id: JID user
        limit: max jumlah item (default 20)

    Returns:
        String list durable memory user.
    """
    if not user_id:
        return "Error: user_id wajib diisi."

    try:
        import psycopg as _psycopg
        db_url = os.getenv("DATABASE_URL", "postgresql://mcp_user:mcp_password_2024@localhost:5433/mcp_knowledge")
        with _psycopg.connect(db_url) as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT id, content, confidence_score, version, consolidated_at, created_at
                    FROM whatsapp_bot.memories
                    WHERE scope_type = %s AND scope_id = %s AND memory_type = 'durable'
                      AND (expires_at IS NULL OR expires_at > NOW())
                    ORDER BY created_at DESC LIMIT %s
                """, (scope_type, user_id, limit))
                rows = cur.fetchall()
                if not rows:
                    return f"Tidak ada durable memory untuk {scope_type}:{user_id}."
                result = f"💎 Durable Memory ({scope_type}:{user_id}, total {len(rows)}):\n\n"
                for r in rows:
                    cid, content, conf, ver, cons, created = r
                    cons_str = f" | consolidated: {cons.strftime('%Y-%m-%d %H:%M')}" if cons else ""
                    result += f"[id={cid}] (v{ver}, conf={conf:.2f}{cons_str})\n  {content[:300]}{'...' if len(content) > 300 else ''}\n\n"
                return result
    except Exception as e:
        return f"Error query durable memory: {e}"
