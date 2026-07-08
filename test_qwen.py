import os
from langchain_core.messages import HumanMessage
from langchain_groq import ChatGroq
from dotenv import load_dotenv
from scripts.load_env import load_env

load_env()
api_key = os.getenv("GROQ_API_KEY_BOT_TELEGRAM") or os.getenv("GROQ_API_KEY")

for model in ["qwen-2.5-32b", "qwen/qwen3-32b", "qwen-2.5-32b-it"]:
    try:
        print(f"\nMenguji model: {model} ...")
        llm = ChatGroq(api_key=api_key, model=model, temperature=0, max_tokens=10)
        res = llm.invoke([HumanMessage(content="Halo")])
        print(f"✅ BERHASIL. Respons AI: {res.content.strip()}")
    except Exception as e:
        print(f"❌ GAGAL. Error: {e}")
