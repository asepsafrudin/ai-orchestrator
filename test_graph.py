import asyncio
from graph import run_orchestrator

async def main():
    print("Testing Graph...")
    res = await run_orchestrator("123456", "whatsapp", "halo apa kabar")
    print("Result:", res)

if __name__ == "__main__":
    asyncio.run(main())
