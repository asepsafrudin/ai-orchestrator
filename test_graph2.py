import os
import asyncio
from dotenv import load_dotenv
load_env()

from graph import run_orchestrator
from scripts.load_env import load_env

async def main():
    print("API KEY:", os.getenv("GROQ_API_KEY_BOT_WHATSAPP"))
    res = await run_orchestrator("123456", "whatsapp", "halo apa kabar")
    print("Result:", res)

if __name__ == "__main__":
    asyncio.run(main())
