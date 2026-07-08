import os
from langchain_core.messages import HumanMessage
from langchain_groq import ChatGroq
from dotenv import load_dotenv
from scripts.load_env import load_env

load_env()

# Coba ambil API key dari .env
tg_api_key = os.getenv("GROQ_API_KEY_BOT_TELEGRAM")
wa_api_key = os.getenv("GROQ_API_KEY_BOT_WHATSAPP")
default_api_key = os.getenv("GROQ_API_KEY")

print("--- DIAGNOSTIK GROQ API KEYS ---")
print(f"TELEGRAM KEY : {'[TERDETEKSI]' if tg_api_key else '[KOSONG]'}")
print(f"WHATSAPP KEY : {'[TERDETEKSI]' if wa_api_key else '[KOSONG]'}")
print(f"DEFAULT KEY  : {'[TERDETEKSI]' if default_api_key else '[KOSONG]'}")
print("--------------------------------\n")

models_to_test = [
    "llama-3.3-70b-versatile",
    "llama-3.1-8b-instant"
]

def test_model(model_name: str, api_key: str):
    if not api_key:
        print(f"⚠️ Melewati tes {model_name} karena API Key kosong.")
        return
        
    print(f"Menguji model: {model_name} ...")
    try:
        llm = ChatGroq(api_key=api_key, model=model_name, temperature=0, max_tokens=20)
        res = llm.invoke([HumanMessage(content="Katakan 'Sukses' jika kamu menerima pesan ini.")])
        print(f"✅ BERHASIL. Respons AI: {res.content.strip()}")
    except Exception as e:
        print(f"❌ GAGAL. Error: {e}")
    print("-" * 30)

# Uji menggunakan Telegram API Key (atau default jika tidak ada)
test_key = tg_api_key or default_api_key

if test_key:
    for model in models_to_test:
        test_model(model, test_key)
else:
    print("❌ ERROR: Tidak ada Groq API Key yang ditemukan di file .env!")
