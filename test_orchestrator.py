import asyncio
from dotenv import load_dotenv
load_env()
from graph import run_orchestrator
from scripts.load_env import load_env

async def main():
    res = await run_orchestrator("191022999048285@lid", "whatsapp", "List 5 kontak ghs")
    print("\nHASIL AKHIR:")
    print(res)

asyncio.run(main())
