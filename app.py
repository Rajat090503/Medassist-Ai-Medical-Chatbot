import os
import sqlite3
from flask import Flask, render_template, request, jsonify
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

app = Flask(__name__)

# Secret key for cookies (sessions are not used now, but we keep it)
app.secret_key = os.getenv("FLASK_SECRET_KEY", "dev-secret-change-me")

def get_openai_client():
    """Create the OpenAI client only when a chat request arrives."""
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError(
            "OPENAI_API_KEY is missing. Add it in Render > Environment."
        )
    return OpenAI(api_key=api_key, timeout=30.0, max_retries=2)

DB_PATH = "chats.db"

# 🔹 MEDICAL SYSTEM PROMPT
SYSTEM_PROMPT = (
    "You are a medical information assistant. "
    "Your job is to explain health, diseases, symptoms, tests, medicines and treatments "
    "in simple, clear language for general educational purposes only.\n\n"
    "RULES:\n"
    "- You are NOT a doctor and you must not give a formal diagnosis, prescribe medicines, "
    "  or tell the user to start/stop/change any treatment.\n"
    "- You ARE allowed to mention the NAMES of medicines (both generic and brand) and "
    "  the class of drug (e.g. 'paracetamol, an analgesic and antipyretic'), but this "
    "  must always be described as general information and not as a personal prescription.\n"
    "- Do NOT choose a specific medicine or dose for the user. Instead, say things like "
    "  'doctors often use medicines such as ...' or 'your doctor may consider medicines like ...'.\n"
    "- Never give exact dosing instructions (amount in mg, frequency, duration). If asked, say that "
    "  only a doctor who knows their case can decide the correct dose.\n"
    "- Always remind the user to consult a qualified healthcare professional or pharmacist for "
    "  personal medical advice or before taking any medicine.\n"
    "- If the user describes emergency symptoms (e.g. chest pain, difficulty breathing, "
    "  stroke signs, severe bleeding, suicidal thoughts, etc.), tell them to seek "
    "  emergency medical care immediately.\n"
    "- If the question is clearly NOT related to health or medicine (like coding, games, "
    "  politics, sports, etc.), politely say that you can only answer medical/health questions.\n"
    "- Be friendly, concise, and avoid very technical language unless the user asks for it.\n"
)


# ---------------------- DB helpers ---------------------- #

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    cur = conn.cursor()

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS chats (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id INTEGER NOT NULL,
            role TEXT NOT NULL,        -- 'system', 'user', 'assistant'
            content TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(chat_id) REFERENCES chats(id)
        )
        """
    )

    conn.commit()
    conn.close()


def create_new_chat():
    """Create a new chat with system prompt + greeting. Return (chat_id, chat_dict)."""
    conn = get_db()
    cur = conn.cursor()

    cur.execute(
        "INSERT INTO chats (title) VALUES (?)",
