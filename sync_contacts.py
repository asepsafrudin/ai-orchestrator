import os
import json
import psycopg2
import re
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

TOKEN_FILE = "/home/aseps/MCP/config/credentials/google/token_contacts.json"
OUTPUT_FILE = "/home/aseps/MCP/services/ai-orchestrator/rbac_contacts.json"

def normalize_phone(phone):
    """
    Mengubah format nomor telepon ke format mutlak WhatsApp.
    Contoh: +62 812-345-678 -> 62812345678
            0812345678 -> 62812345678
    """
    # Hapus semua karakter non-digit (spasi, strip, plus, dll)
    cleaned = re.sub(r'\D', '', phone)
    
    # Jika berawal dengan 0, ubah ke 62
    if cleaned.startswith('0'):
        cleaned = '62' + cleaned[1:]
        
    return cleaned

def main():
    print("⏳ Menghubungkan ke Google People API...")
    try:
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, ['https://www.googleapis.com/auth/contacts.readonly'])
        service = build('people', 'v1', credentials=creds)
    except Exception as e:
        print(f"❌ Gagal memuat kredensial: {e}")
        return

    print("⏳ Membaca Contact Groups (Label)...")
    try:
        results = service.contactGroups().list().execute()
        groups = results.get('contactGroups', [])
    except Exception as e:
        print(f"❌ Gagal membaca grup: {e}")
        return
    
    # Memetakan Resource Name (ID Group) ke nama Segmen
    group_map = {}
    for g in groups:
        name = g.get('name', '').lower()
        
        # Cek kecocokan nama label Google dengan segmen RBAC
        # (Sesuai dengan format nama di Google Contacts pengguna)
        if 'ghs' in name:
            group_map[g['resourceName']] = 'perumahan'
        elif 'kantor bangda' in name:
            group_map[g['resourceName']] = 'kantor'
        elif 'family' in name:
            group_map[g['resourceName']] = 'keluarga'
            
    print(f"✅ Grup label yang terdeteksi valid: {list(set(group_map.values()))}")
    
    print("⏳ Membaca seluruh daftar kontak...")
    connections = []
    try:
        request = service.people().connections().list(
            resourceName='people/me',
            personFields='names,phoneNumbers,memberships',
            pageSize=1000
        )
        while request is not None:
            result = request.execute()
            connections.extend(result.get('connections', []))
            request = service.people().connections().list_next(request, result)
    except Exception as e:
        print(f"❌ Gagal membaca kontak: {e}")
        return
    
    # Load existing RBAC data to preserve WhatsApp-only contacts
    rbac_data = {}
    if os.path.exists(OUTPUT_FILE):
        try:
            with open(OUTPUT_FILE, 'r') as f:
                rbac_data = json.load(f)
        except Exception:
            pass
    
    for person in connections:
        phones = person.get('phoneNumbers', [])
        memberships = person.get('memberships', [])
        names = person.get('names', [])
        
        person_segment = None
        person_name = "Unknown"
        
        if names:
            person_name = names[0].get('displayName', 'Unknown')
            
        # 1. Cek dari nama kontaknya langsung (Kebiasaan orang Indonesia menyimpan nama dengan asal tempat)
        name_lower = person_name.lower()
        if 'ghs' in name_lower:
            person_segment = 'perumahan'
        elif 'kantor bangda' in name_lower:
            person_segment = 'kantor'
        elif 'family' in name_lower:
            person_segment = 'keluarga'
        
        # 2. Jika tidak ada di nama kontak, cek dari Label (Contact Groups)
        if not person_segment and memberships:
            for membership in memberships:
                group_id = membership.get('contactGroupMembership', {}).get('contactGroupId')
                resource_name = f"contactGroups/{group_id}"
                
                if resource_name in group_map:
                    person_segment = group_map[resource_name]
                    break
            
        # Jika masuk segmen dan punya nomor HP
        if person_segment and phones:
            for p in phones:
                raw_num = p.get('value', '')
                norm_num = normalize_phone(raw_num)
                if norm_num:
                    wa_id = f"{norm_num}@s.whatsapp.net"
                    if wa_id not in rbac_data:
                        rbac_data[wa_id] = {}
                    
                    # Merge data Google (Menang/Override)
                    rbac_data[wa_id].update({
                        "segment": person_segment,
                        "name": person_name
                    })
                    print(f"   [+] Menambahkan/Update {person_name} ({wa_id}) ke segmen '{person_segment}'")

    # Injeksi Identitas Sistem (Bot & Superadmin Defaults)
    rbac_data["6285217973038@s.whatsapp.net"] = {
        "segment": "SYSTEM",
        "name": "Groq LLaMA 3 (Saya)"
    }
    

    # Simpan ke file JSON
    with open(OUTPUT_FILE, 'w') as f:
        json.dump(rbac_data, f, indent=4)
        
    # --- POSTGRESQL UPSERT LOGIC ---
    print("⏳ Menyimpan ke database PostgreSQL (member_profiles)...")
    try:
        conn = psycopg2.connect(
            dbname="mcp_knowledge",
            user="mcp_user",
            password="mcp_password_2024",
            host="localhost",
            port="5433"
        )
        cur = conn.cursor()
        
        inserted = 0
        for wa_id, info in rbac_data.items():
            name = info.get("name", "Unknown")
            role = info.get("segment", "WA_SYNC")
            
            # Upsert query
            query = """
                INSERT INTO member_profiles (whatsapp_id, name, role, metadata)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (whatsapp_id) 
                DO UPDATE SET name = EXCLUDED.name, role = EXCLUDED.role, metadata = EXCLUDED.metadata, updated_at = CURRENT_TIMESTAMP;
            """
            cur.execute(query, (wa_id, name, role, json.dumps(info)))
            inserted += 1
            
        conn.commit()
        cur.close()
        conn.close()
        print(f"✅ Berhasil menyimpan {inserted} profil ke PostgreSQL!")
    except Exception as e:
        print(f"❌ Gagal menyimpan ke PostgreSQL: {e}")
    # --- END POSTGRESQL UPSERT ---

        
    print(f"\n🎉 Berhasil! {len(rbac_data)} nomor WhatsApp telah disinkronisasi dan disimpan ke {OUTPUT_FILE}")

if __name__ == '__main__':
    main()
