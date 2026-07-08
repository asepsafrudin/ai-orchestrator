import os
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

# Izin untuk membaca kontak
SCOPES = ['https://www.googleapis.com/auth/contacts.readonly']

# Gunakan credential yang sudah ada di mesin Anda
CLIENT_SECRET_FILE = "/home/aseps/MCP/config/credentials/google/client_secret_501243520118-u0oressl06tm82ai5m9ukpbtsosr4s0v.apps.googleusercontent.com.json"
TOKEN_FILE = "/home/aseps/MCP/config/credentials/google/token_contacts.json"

def main():
    creds = None
    
    # Cek jika token sudah ada
    if os.path.exists(TOKEN_FILE):
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)
        
    # Jika tidak valid / belum ada, kita minta ke Google
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            print("⏳ Memulai alur otentikasi. Silakan cek jendela browser yang terbuka...")
            # Ini akan membuka browser lokal
            flow = InstalledAppFlow.from_client_secrets_file(CLIENT_SECRET_FILE, SCOPES)
            creds = flow.run_local_server(port=0)
            
        # Simpan token baru
        with open(TOKEN_FILE, 'w') as token:
            token.write(creds.to_json())
            
    print(f"✅ Sukses! Token khusus kontak berhasil disimpan di:\n{TOKEN_FILE}")

if __name__ == '__main__':
    main()
