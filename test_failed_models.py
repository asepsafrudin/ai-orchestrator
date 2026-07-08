import os
from langchain_core.messages import HumanMessage
from langchain_groq import ChatGroq
from dotenv import load_dotenv
from scripts.load_env import load_env

load_env()
api_key = os.getenv("GROQ_API_KEY_BOT_TELEGRAM") or os.getenv("GROQ_API_KEY")

models_to_test = [
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
    "openai/gpt-oss-safeguard-20b",
    "qwen/qwen3-32b",
    "qwen/qwen3.6-27b"
]

print("=== MENGUJI ULANG MODEL QWEN & OPENAI (PROJECT LEVEL) ===")
if not api_key:
    print("❌ ERROR: API Key tidak ditemukan!")
    exit(1)

for model in models_to_test:
    try:
        print(f"\n⏳ Menguji model: {model} ...")
        llm = ChatGroq(api_key=api_key, model=model, temperature=0, max_tokens=10)
        res = llm.invoke([HumanMessage(content="Halo! Balas dengan kata 'OK' saja.")])
        print(f"✅ BERHASIL. Respons AI: {res.content.strip()}")
    except Exception as e:
        print(f"❌ GAGAL. Error: {e}")
        
print("\n=== PENGUJIAN SELESAI ===")
