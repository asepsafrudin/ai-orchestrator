import os
import json
from typing import TypedDict, Annotated, Sequence
import operator

from langchain_core.messages import BaseMessage, HumanMessage, AIMessage, SystemMessage
from langchain_groq import ChatGroq
from langgraph.graph import StateGraph, END
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.prebuilt import create_react_agent
from langchain_core.tools import tool
import datetime
import sqlite3
from rbac import get_persona_for_user, USER_SEGMENTS
from mcp_tools import (
    search_mcp_knowledge,
    sync_google_contacts,
    list_synced_contacts,
    save_ltm_memory,
    search_ltm_memory,
    search_whatsapp_memory,
    get_group_members,
    sync_whatsapp_contacts,
    find_contact_by_name,
    search_web,
    summarize_url,
    get_recent_messages,
    set_reminder,
    sync_all_contacts,
    sync_contacts,
    get_backend_status,
    extract_durable_memory,   # TASK-055 Fase 2
    list_durable_memory,      # TASK-055 Fase 2
)

# --- Tools ---
@tool
def get_current_time() -> str:
    """Mendapatkan informasi jam, tanggal, dan waktu saat ini secara real-time."""
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

# --- State Definition ---
class AgentState(TypedDict):
    messages: Annotated[Sequence[BaseMessage], operator.add]
    intent: str
    final_response: str
    user_id: str
    platform: str
    sender_id: str
    sender_name: str
    group_name: str

# --- LLM Initialization (Dynamic per Role & Platform) ---
def get_llm(role: str, platform: str):
    """Mendapatkan LLM berdasarkan peran node dan platform (untuk API Key khusus)."""
    # Ambil API key sesuai platform (fallback ke general)
    api_key = os.getenv("GROQ_API_KEY")
    if platform == "telegram" and os.getenv("GROQ_API_KEY_BOT_TELEGRAM"):
        api_key = os.getenv("GROQ_API_KEY_BOT_TELEGRAM")
    elif platform == "whatsapp" and os.getenv("GROQ_API_KEY_BOT_WHATSAPP"):
        api_key = os.getenv("GROQ_API_KEY_BOT_WHATSAPP")
        
    if not api_key:
        return None

    # Tentukan Model berdasarkan Role
    if role == "router":
        # Cepat, ringan, murah untuk klasifikasi (<=300ms)
        return ChatGroq(api_key=api_key, model="llama-3.1-8b-instant", temperature=0)
    elif role == "complex":
        # Logika berat, tool-calling rumit
        return ChatGroq(api_key=api_key, model="llama-3.3-70b-versatile", temperature=0)
    else: # "chat"
        # Empati tinggi, obrolan natural, serbaguna
        return ChatGroq(api_key=api_key, model="llama-3.3-70b-versatile", temperature=0.7)

# --- Nodes ---
def intent_router_node(state: AgentState) -> AgentState:
    """
    Analyzes the user's message and decides which specialty agent should handle it.
    Currently supports: GENERAL_CHAT and COMPLEX_TASK.
    """
    print(f"[Router] Menganalisis pesan dari {state['user_id']} ({state['platform']})")
    last_message = state['messages'][-1].content
    
    # Very basic heuristic/LLM router
    prompt = f"""
You are an intent router for a unified AI bot.
Your job is to read the User message and classify it into EXACTLY ONE of these two intents:

1. COMPLEX_TASK
Select this if the user:
- Asks for the current time, date, day, or year (e.g., "jam berapa", "hari apa", "tanggal berapa", "sekarang").
- Asks to search the web or get real-time information.
- Asks to search for documents, rules, legislation (PUU), archives, policies, or SOPs (e.g., "carikan aturan", "apa undang-undangnya", "cek arsip").
- Asks to sync, update, or list contacts (e.g., "sync kontak", "update google contacts", "tampilkan data kontak", "lihat kontak").
- Asks to find a contact, check group members, check recent group messages, or search WhatsApp memory (e.g., "siapa nama kontak ini", "apa riwayat pesan tadi", "siapa saja anggota grup").
- Asks to modify files, write long code, read external systems, or do step-by-step actions.

2. GENERAL_CHAT
Select this for everything else, such as:
- Simple questions, casual chat, greetings, or fact-checking (EXCEPT questions about time/date).
- Jokes, empathy, or general knowledge.

User message: {last_message}

Return ONLY the exact string: GENERAL_CHAT or COMPLEX_TASK.
"""
    intent = "GENERAL_CHAT"
    llm = get_llm(role="router", platform=state['platform'])
    if llm:
        try:
            res = llm.invoke([HumanMessage(content=prompt)])
            intent_response = res.content.strip().upper()
            if "COMPLEX" in intent_response:
                intent = "COMPLEX_TASK"
        except Exception as e:
            print(f"[Router] Gagal memanggil LLM: {e}, fallback ke GENERAL_CHAT")
            
    print(f"[Router] Terdeteksi intent: {intent}")
    return {"intent": intent}


def general_chat_node(state: AgentState) -> AgentState:
    """Handles general conversational queries quickly."""
    print("[Agent] Masuk ke jalur General Chat")
    
    llm = get_llm(role="chat", platform=state['platform'])
    if llm:
        try:
            # Dynamic persona from RBAC
            # Jika di dalam grup, gunakan sender_id untuk menentukan persona
            effective_user_id = state.get('sender_id') if state.get('group_name') and state.get('sender_id') else state['user_id']
            persona = get_persona_for_user(effective_user_id, state['platform'])
                
            sys_msg = SystemMessage(content=persona)
            res = llm.invoke([sys_msg] + state['messages'])
            response = res.content
        except Exception as e:
            response = f"Maaf, saya sedang mengalami gangguan koneksi. (Error: {e})"
    else:
        response = f"Echo (Mode Offline): {state['messages'][-1].content}"
        
    return {"messages": [AIMessage(content=response)], "final_response": response}


def complex_task_node(state: AgentState) -> AgentState:
    """Delegates complex tasks to LangGraph ReAct Agent with real-time tool data injection."""
    print("[Agent] Masuk ke jalur Tugas Kompleks (OpenHands Delegation)")
    last_message = state['messages'][-1].content.lower()
    
    llm = get_llm(role="complex", platform=state['platform'])
    
    if llm:
        try:
            # --- PRE-FETCH REAL-TIME DATA UNTUK QUERY SPESIFIK ---
            pre_fetched_context = ""
            is_status_query = False
            is_time_query = False
            
            # Deteksi pertanyaan tentang status/model backend
            status_keywords = ["status", "backend", "model ai", "model apa", "system info", 
                               "service health", "laporan status", "cek server", "aktif", 
                               "berjalan", "service", "laporan sistem", "cek backend"]
            if any(kw in last_message for kw in status_keywords):
                print("[Agent] Pre-fetching backend status...")
                is_status_query = True
                status_data = get_backend_status.invoke({})
                pre_fetched_context += f"\n[REAL_TIME_BACKEND_STATUS]\n{status_data}\n[/REAL_TIME_BACKEND_STATUS]\n"
            
            # Deteksi pertanyaan tentang waktu
            time_keywords = ["jam berapa", "hari apa", "tanggal berapa", "sekarang", "waktu", "date", "time"]
            if any(kw in last_message for kw in time_keywords):
                print("[Agent] Pre-fetching current time...")
                is_time_query = True
                import datetime as dt
                now = dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                pre_fetched_context += f"\n[CURRENT_TIME]\n{now}\n[/CURRENT_TIME]\n"
            
            # Jika query status backend, langsung gunakan data real-time tanpa create_react_agent
            if is_status_query:
                persona = get_persona_for_user(
                    state.get('sender_id') if state.get('group_name') and state.get('sender_id') else state['user_id'],
                    state['platform']
                )
                prompt = f"""{persona}

Pertanyaan pengguna: {state['messages'][-1].content}

Berikut adalah data REAL-TIME dari sistem backend yang harus kamu sampaikan kepada pengguna. 
JANGAN mengarang data. Gunakan data di bawah ini untuk menjawab:

{pre_fetched_context}

Sampaikan data ini dalam format yang rapi dan mudah dibaca oleh pengguna. 
Jika ada komponen yang error atau tidak terhubung, sampaikan dengan jujur.
"""
                res = llm.invoke([HumanMessage(content=prompt)])
                response = res.content
                return {"messages": [AIMessage(content=response)], "final_response": response}
            
            # Jika query waktu, langsung gunakan data real-time
            if is_time_query:
                persona = get_persona_for_user(
                    state.get('sender_id') if state.get('group_name') and state.get('sender_id') else state['user_id'],
                    state['platform']
                )
                prompt = f"""{persona}

Pertanyaan pengguna: {state['messages'][-1].content}

Waktu saat ini: {pre_fetched_context}

Jawab dengan informasi waktu yang akurat ini.
"""
                res = llm.invoke([HumanMessage(content=prompt)])
                response = res.content
                return {"messages": [AIMessage(content=response)], "final_response": response}
            
            # Untuk query lain, gunakan create_react_agent dengan tool
            tools = [get_current_time, search_mcp_knowledge, search_whatsapp_memory, get_group_members, find_contact_by_name, search_web, summarize_url, get_recent_messages, set_reminder, get_backend_status]
            
            # --- ROLE-BASED TOOLS (SUPERADMIN ONLY) ---
            user_segment = USER_SEGMENTS.get(state['user_id'], "default")
            if user_segment == "superadmin":
                tools.extend([sync_google_contacts, list_synced_contacts, save_ltm_memory, search_ltm_memory, sync_whatsapp_contacts, sync_all_contacts, sync_contacts, extract_durable_memory, list_durable_memory])
                 
            agent = create_react_agent(llm, tools=tools)
            
            # Jika di dalam grup, gunakan sender_id untuk menentukan persona (agar Superadmin tetap dikenali)
            effective_user_id = state.get('sender_id') if state.get('group_name') and state.get('sender_id') else state['user_id']
            persona = get_persona_for_user(effective_user_id, state['platform'])
            
            group_context = ""
            if state.get('group_name'):
                group_id_str = state['user_id']
                group_context = f"\n<group_info>\nSaat ini kamu sedang merespons di dalam Grup WhatsApp bernama: '{state['group_name']}' (ID Grup: {group_id_str}).\nPesan ini dikirim oleh: {state.get('sender_name') or 'Seseorang'} (ID Pengirim: {state.get('sender_id')}).\n</group_info>\n"
            
            tool_instructions = """
<tool_usage_constraints>
If you need to use ANY tool, you MUST use the following EXACT format for native Llama-3 tool calling.
Do NOT forget the closing angle bracket `>` after the function name! This applies to ALL tools!

Correct Format:
<function=tool_name>{"arg_name": "value"}</function>

Examples:
<function=get_group_members>{"group_id": "120363426109888899@g.us"}</function>
<function=search_whatsapp_memory>{"query": "keyword"}</function>
<function=sync_whatsapp_contacts>{}</function>
<function=sync_contacts>{"use_existing_json": false}</function>
<function=find_contact_by_name>{"name_query": "ria"}</function>
<function=search_web>{"query": "berita hari ini"}</function>
<function=get_recent_messages>{"group_id": "123@g.us", "limit": 20}</function>
<function=get_backend_status>{}</function>
<function=get_current_time>{}</function>

- If the user asks about groups, contacts, or memories, USE THE API TOOLS FIRST using the format above.
- Do not explain that you are using a tool, just output the exact XML tag.
- Do NOT make up fake data. Use the tools to get real information.
</tool_usage_constraints>
"""
            sys_msg = SystemMessage(content=f"{persona}\n{group_context}\n{tool_instructions}")
            
            result = agent.invoke({"messages": [sys_msg] + state['messages']})
            response = result["messages"][-1].content
        except Exception as e:
            response = f"(Error pada model Agentic: {e})"
    else:
        response = "(Mode Offline)"
    
    return {"messages": [AIMessage(content=response)], "final_response": response}


# --- Edges (Routing Logic) ---
def route_intent(state: AgentState) -> str:
    if state["intent"] == "COMPLEX_TASK":
        return "complex_task_agent"
    return "general_chat_agent"


# --- Briefing Generator (Standalone) ---
async def generate_briefing() -> str:
    """
    Menghasilkan konten briefing pagi yang memotivasi & menghibur.
    Dijalankan sebagai fungsi standalone (tidak melalui graph percakapan).
    """
    print("[Briefing] Meminta konten briefing ke LLM...")
    
    prompt = (
        "Buatkan pesan briefing pagi hari kerja yang seru, hangat, dan memotivasi untuk tim software engineering & data di unit 'Bagian PUU'. "
        "Pesan ini ditujukan untuk dikirim via WhatsApp Group, jadi buat formatnya rapi dengan emoji, poin-poin (bullet), dan cetak tebal (bold/bintang) khas WhatsApp.\n\n"
        "Struktur pesan WAJIB mengandung elemen berikut:\n"
        "1. Sapaan pagi yang ceria dan menyemangati (misal: 'Selamat pagi tim Bagian PUU! 🌹').\n"
        "2. Satu jokes garing/ringan penyemangat pagi (bertema pemrograman, bug, AI, database, atau dinamika kehidupan kantor). Buat sesantai dan se-lucu mungkin agar tim tersenyum.\n"
        "3. Satu ide brainstorming ringan atau 'fun tech thought of the day' (misalnya konsep AI absurd, ide fitur konyol tapi berguna, atau pertanyaan diskusi seru/unik untuk memicu kreativitas pagi).\n"
        "4. Kalimat motivasi singkat yang asyik agar tim berenergi memulai hari.\n\n"
        "Gunakan gaya bahasa santai/casual (menggunakan panggilan 'teman-teman' atau 'tim'), jangan terlalu formal, tetapi tetap sopan. Hindari placeholder seperti [Nama] atau [Tanggal]. "
        "Panjang total pesan antara 120-250 kata agar nyaman dibaca di layar HP."
    )
    
    # Gunakan API key & model WhatsApp Bot khusus untuk briefing
    api_key = os.getenv("GROQ_API_KEY_BOT_WHATSAPP") or os.getenv("GROQ_API_KEY")
    if not api_key:
        raise ValueError("LLM tidak tersedia. Pastikan GROQ_API_KEY_BOT_WHATSAPP atau GROQ_API_KEY di .env.")
    
    llm = ChatGroq(api_key=api_key, model="llama-3.1-8b-instant", temperature=0.7)
    
    try:
        res = llm.invoke([HumanMessage(content=prompt)])
        return res.content.strip()
    except Exception as e:
        print(f"[Briefing] Gagal generate konten: {e}")
        raise


# --- Build Graph ---
workflow = StateGraph(AgentState)

# Add Nodes
workflow.add_node("router", intent_router_node)
workflow.add_node("general_chat_agent", general_chat_node)
workflow.add_node("complex_task_agent", complex_task_node)

# Add Edges
workflow.set_entry_point("router")
workflow.add_conditional_edges(
    "router",
    route_intent,
    {
        "complex_task_agent": "complex_task_agent",
        "general_chat_agent": "general_chat_agent"
    }
)
workflow.add_edge("general_chat_agent", END)
workflow.add_edge("complex_task_agent", END)

# Compile
os.makedirs("brain", exist_ok=True)

# --- Entry Point ---
async def run_orchestrator(
    user_id: str,
    platform: str,
    message: str,
    sender_id: str = None,
    sender_name: str = None,
    group_name: str = None,
    history: list = None,  # TASK-047: list of {role, content} dari Recent Conversation Memory
) -> str:
    """Fungsi utama untuk memproses pesan melalui LangGraph.

    Args:
        history (list, optional): Daftar turn percakapan sebelumnya untuk konteks LLM.
            Format: [{role: 'user'|'assistant'|'system', content: str}, ...]
            Diurutkan dari lama ke baru. Jika None/empty, LLM berjalan stateless.
    """
    # Bangun initial messages: history (urutan kronologis) + pesan baru di akhir
    initial_messages = []
    if history and isinstance(history, list):
        for turn in history:
            role = (turn or {}).get("role", "user")
            text_content = (turn or {}).get("content", "")
            if not text_content:
                continue
            if role == "assistant":
                initial_messages.append(AIMessage(content=text_content))
            elif role == "system":
                initial_messages.append(SystemMessage(content=text_content))
            else:
                initial_messages.append(HumanMessage(content=text_content))
    # Pesan user saat ini selalu di akhir
    initial_messages.append(HumanMessage(content=message))

    initial_state = {
        "messages": initial_messages,
        "user_id": user_id,
        "platform": platform,
        "sender_id": sender_id,
        "sender_name": sender_name,
        "group_name": group_name,
        "intent": "",
        "final_response": ""
    }

    # Gunakan in-memory SQLite untuk memory checkpointing
    db_path = "/home/aseps/MCP/services/ai-orchestrator/memory.sqlite"

    config = {"configurable": {"thread_id": user_id}}

    with sqlite3.connect(db_path, check_same_thread=False) as conn:
        memory = SqliteSaver(conn)
        app = workflow.compile(checkpointer=memory)

        # Eksekusi graph
        result = app.invoke(initial_state, config=config)
        return result["final_response"]
