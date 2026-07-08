#!/usr/bin/env python3
# =============================================================================
# TASK-052: Contacts Sync v2 — Google + WhatsApp → public.member_profiles
# =============================================================================
# Lokasi: services/ai-orchestrator/contacts_sync_v2.py
# Tanggal: 2026-07-08
# Deskripsi: Port dari sync_contacts.py + enhancement:
#            1. Output ke PostgreSQL `public.member_profiles` (bukan JSON saja)
#            2. Merge dengan existing rbac_contacts.json (preserve manual edits)
#            3. Tambah kolom: segment, source, phone, email, last_synced_at
#            4. Logging summary: total, new, updated, errors
#            5. Dry-run mode untuk testing
#
# Usage:
#   python3 contacts_sync_v2.py                  # Run sync (default mode)
#   python3 contacts_sync_v2.py --dry-run        # Dry run, no DB writes
#   python3 contacts_sync_v2.py --json-only      # Save to JSON only (legacy mode)
#   python3 contacts_sync_v2.py --no-wa          # Skip WhatsApp contact fetch
# =============================================================================

import os
import sys
import json
import re
import argparse
import logging
from datetime import datetime, timezone
from pathlib import Path

import psycopg2
from psycopg2.extras import RealDictCursor
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

# --- Konfigurasi ---
TOKEN_FILE = "/home/aseps/MCP/config/credentials/google/token_contacts.json"
RBAC_JSON_FILE = "/home/aseps/MCP/services/ai-orchestrator/rbac_contacts.json"
DB_DSN = {
    "dbname": "mcp_knowledge",
    "user": "mcp_user",
    "password": "mcp_password_2024",
    "host": "localhost",
    "port": "5433",
}
SCOPES = ["https://www.googleapis.com/auth/contacts.readonly"]
SEGMENT_LABELS = {
    "ghs": "perumahan",
    "kantor bangda": "kantor",
    "family": "keluarga",
}
SYSTEM_INJECTION = {
    "6285217973038@s.whatsapp.net": {
        "segment": "SYSTEM",
        "name": "Groq LLaMA 3 (Saya)",
    },
}

# --- Logging setup ---
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("contacts_sync_v2")


# --- Helper functions ---
def normalize_phone(phone: str) -> str:
    """Ubah format nomor telepon ke format mutlak WhatsApp (62xxx)."""
    cleaned = re.sub(r"\D", "", phone or "")
    if cleaned.startswith("0"):
        cleaned = "62" + cleaned[1:]
    return cleaned


def get_group_segment_map(service) -> dict:
    """Ambil mapping Google Contact Group ID → segment RBAC."""
    log.info("⏳ Membaca Contact Groups (Label)...")
    try:
        results = service.contactGroups().list().execute()
        groups = results.get("contactGroups", [])
    except HttpError as e:
        log.error(f"❌ Gagal membaca grup: {e}")
        return {}

    group_map = {}
    for g in groups:
        name = (g.get("name", "") or "").lower()
        for keyword, segment in SEGMENT_LABELS.items():
            if keyword in name:
                group_map[g["resourceName"]] = segment
                break

    log.info(f"✅ Grup label terdeteksi: {list(set(group_map.values()))}")
    return group_map


def get_google_contacts(service, group_map: dict) -> dict:
    """Ambil semua kontak dari Google People API, return {wa_jid: {name, segment, ...}}."""
    log.info("⏳ Membaca daftar kontak dari Google...")
    connections = []
    try:
        request = service.people().connections().list(
            resourceName="people/me",
            personFields="names,phoneNumbers,memberships,emailAddresses",
            pageSize=1000,
        )
        while request is not None:
            result = request.execute()
            connections.extend(result.get("connections", []))
            request = service.people().connections().list_next(request, result)
    except HttpError as e:
        log.error(f"❌ Gagal membaca kontak: {e}")
        return {}

    log.info(f"📥 Berhasil ambil {len(connections)} kontak dari Google")

    rbac_data = {}
    for person in connections:
        phones = person.get("phoneNumbers", [])
        emails = person.get("emailAddresses", [])
        memberships = person.get("memberships", [])
        names = person.get("names", [])

        person_segment = None
        person_name = "Unknown"
        person_email = None

        if names:
            person_name = names[0].get("displayName", "Unknown")
        if emails:
            person_email = emails[0].get("value", None)

        # 1. Cek dari nama (kebiasaan Indonesia: nama = asal tempat)
        name_lower = person_name.lower()
        for keyword, segment in SEGMENT_LABELS.items():
            if keyword in name_lower:
                person_segment = segment
                break

        # 2. Fallback: cek dari label Google
        if not person_segment and memberships:
            for membership in memberships:
                group_id = membership.get("contactGroupMembership", {}).get("contactGroupId")
                resource_name = f"contactGroups/{group_id}"
                if resource_name in group_map:
                    person_segment = group_map[resource_name]
                    break

        # Simpan hanya jika punya segment + nomor HP
        if person_segment and phones:
            for p in phones:
                raw_num = p.get("value", "")
                norm_num = normalize_phone(raw_num)
                if norm_num:
                    wa_id = f"{norm_num}@s.whatsapp.net"
                    rbac_data[wa_id] = {
                        "segment": person_segment,
                        "name": person_name,
                        "phone": norm_num,
                        "email": person_email,
                        "source": "google",
                    }
                    log.debug(f"   [+] {person_name} ({wa_id}) → '{person_segment}'")

    log.info(f"📊 Hasil: {len(rbac_data)} kontak dengan segment teridentifikasi dari Google")
    return rbac_data


def load_existing_rbac_json() -> dict:
    """Load existing rbac_contacts.json (preserve manual edits)."""
    if not os.path.exists(RBAC_JSON_FILE):
        return {}
    try:
        with open(RBAC_JSON_FILE, "r") as f:
            return json.load(f)
    except Exception as e:
        log.warning(f"⚠️ Gagal load {RBAC_JSON_FILE}: {e}")
        return {}


def merge_with_existing(google_data: dict, existing_json: dict) -> dict:
    """Merge Google data dengan existing rbac_contacts.json.

    Aturan merge:
    - Jika JID ada di kedua sumber: Google menang (lebih baru), tapi preserve `source='manual'` jika JSON ada 'manual'
    - Jika JID hanya di JSON: keep (jangan hilang) — tapi tandai source='manual'
    - Jika JID hanya di Google: tambahkan (source='google')
    """
    merged = dict(google_data)  # copy Google data
    new_count = 0
    updated_count = 0
    preserved_count = 0

    for jid, info in existing_json.items():
        if jid in merged:
            # Sudah ada di Google. Cek source.
            if info.get("source") == "manual":
                # Manual entry lebih penting — preserve
                merged[jid] = {**merged[jid], **info, "source": "manual"}
                preserved_count += 1
            else:
                # Update dari Google (lebih baru)
                updated_count += 1
        else:
            # Hanya di JSON (WhatsApp-only atau manual). Preserve.
            merged[jid] = {**info, "source": info.get("source", "manual")}
            preserved_count += 1

    log.info(
        f"🔀 Merge: {new_count} new + {updated_count} updated + {preserved_count} preserved = {len(merged)} total"
    )
    return merged


def upsert_to_db(contacts: dict, dry_run: bool = False) -> dict:
    """Upsert semua kontak ke public.member_profiles.

    Returns: dict dengan summary {new, updated, errors}
    """
    if dry_run:
        log.info(f"🔍 [DRY-RUN] Would upsert {len(contacts)} kontak ke public.member_profiles")
        return {"new": 0, "updated": 0, "errors": 0, "dry_run": True}

    summary = {"new": 0, "updated": 0, "errors": 0}
    try:
        conn = psycopg2.connect(**DB_DSN)
        with conn:
            with conn.cursor() as cur:
                for jid, info in contacts.items():
                    try:
                        cur.execute(
                            """
                            INSERT INTO public.member_profiles
                              (whatsapp_id, name, role, segment, source, phone, email, metadata, last_synced_at, updated_at)
                            VALUES
                              (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, NOW(), NOW())
                            ON CONFLICT (whatsapp_id) DO UPDATE SET
                              name           = EXCLUDED.name,
                              segment        = EXCLUDED.segment,
                              source         = EXCLUDED.source,
                              phone          = COALESCE(EXCLUDED.phone, public.member_profiles.phone),
                              email          = COALESCE(EXCLUDED.email, public.member_profiles.email),
                              metadata       = EXCLUDED.metadata,
                              last_synced_at = NOW(),
                              updated_at     = NOW()
                            RETURNING (xmax = 0) AS is_insert
                            """,
                            (
                                jid,
                                info.get("name", "Unknown"),
                                info.get("segment", "default"),  # role = segment untuk backward compat
                                info.get("segment", "default"),
                                info.get("source", "manual"),
                                info.get("phone"),
                                info.get("email"),
                                json.dumps(info),
                            ),
                        )
                        is_insert = cur.fetchone()[0]
                        if is_insert:
                            summary["new"] += 1
                        else:
                            summary["updated"] += 1
                    except Exception as e:
                        log.error(f"❌ Gagal upsert {jid}: {e}")
                        summary["errors"] += 1
        conn.close()
    except Exception as e:
        log.error(f"❌ Gagal koneksi DB: {e}")
        summary["errors"] += 1
        return summary

    log.info(
        f"✅ DB upsert: {summary['new']} new + {summary['updated']} updated + {summary['errors']} errors"
    )
    return summary


def save_json_audit(contacts: dict, path: str = None) -> str:
    """Save snapshot ke JSON sebagai audit log (timestamped)."""
    if path is None:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        audit_dir = Path("/home/aseps/MCP/storage/reports/contacts_sync")
        audit_dir.mkdir(parents=True, exist_ok=True)
        path = audit_dir / f"sync_{ts}.json"

    with open(path, "w") as f:
        json.dump(contacts, f, indent=2)
    log.info(f"📝 Audit log saved: {path}")
    return str(path)


# --- Main ---
def main():
    parser = argparse.ArgumentParser(description="TASK-052 Contacts Sync v2")
    parser.add_argument("--dry-run", action="store_true", help="Dry run, no DB writes")
    parser.add_argument("--json-only", action="store_true", help="Save to JSON only, skip DB")
    parser.add_argument("--no-wa", action="store_true", help="Skip WhatsApp contact fetch (TODO)")
    parser.add_argument("--no-google", action="store_true", help="Skip Google fetch (use existing rbac JSON only)")
    args = parser.parse_args()

    log.info("=" * 60)
    log.info("TASK-052 Contacts Sync v2 — started")
    log.info(f"  Mode: {'DRY-RUN' if args.dry_run else 'LIVE'}")
    log.info(f"  Output: {'JSON only' if args.json_only else 'DB + JSON'}")
    log.info("=" * 60)

    # 1. Konek ke Google (kecuali --no-google)
    google_data = {}
    if not args.no_google:
        log.info("⏳ Menghubungkan ke Google People API...")
        try:
            creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)
            service = build("people", "v1", credentials=creds)
        except Exception as e:
            log.error(f"❌ Gagal memuat kredensial Google: {e}")
            if not args.no_google:
                sys.exit(1)
        else:
            group_map = get_group_segment_map(service)
            google_data = get_google_contacts(service, group_map)

    # 2. Load existing rbac_contacts.json
    log.info(f"⏳ Membaca {RBAC_JSON_FILE}...")
    existing_json = load_existing_rbac_json()
    log.info(f"📂 Existing JSON: {len(existing_json)} kontak")

    # 3. Merge
    merged = merge_with_existing(google_data, existing_json)

    # 4. Tambah SYSTEM injection
    merged.update(SYSTEM_INJECTION)

    # 5. Save JSON (legacy compat + audit log)
    if not args.json_only and not args.dry_run:
        with open(RBAC_JSON_FILE, "w") as f:
            json.dump(merged, f, indent=4)
        log.info(f"💾 Updated {RBAC_JSON_FILE}")

    save_json_audit(merged)

    # 6. Upsert to DB (kecuali --json-only atau --dry-run)
    if not args.json_only:
        summary = upsert_to_db(merged, dry_run=args.dry_run)
        log.info(f"📊 Summary: {summary}")
    else:
        log.info("⏭️ Skipped DB upsert (--json-only)")

    log.info("=" * 60)
    log.info("🎉 Contacts Sync v2 — selesai")
    log.info("=" * 60)


if __name__ == "__main__":
    main()
