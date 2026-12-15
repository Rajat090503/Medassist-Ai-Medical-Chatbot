
import os
import sqlite3

from flask import Flask, render_template, request, jsonify
from dotenv import load_dotenv
from openai import OpenAI

# Load environment variables
load_dotenv()

app = Flask(__name__)

# Flask secret key
app.secret_key = os.getenv(
    "FLASK_SECRET_KEY",
    "dev-secret-change-me"
)

# Database configuration
DB_PATH = "chats.db"


# --------------------------------------------------
# OPENAI CLIENT
# --------------------------------------------------

def get_openai_client():
    """Create OpenAI client using the Render API key."""

    api_key = os.getenv("OPENAI_API_KEY")

    if not api_key:
        raise RuntimeError(
            "OPENAI_API_KEY is missing. "
            "Add it in Render Environment Variables."
        )

    return OpenAI(
        api_key=api_key,
        timeout=30.0,
        max_retries=2
    )


# --------------------------------------------------
# MEDICAL SYSTEM PROMPT
# --------------------------------------------------

SYSTEM_PROMPT = """
You are MedAssist, a medical information assistant.

Your job is to explain health, diseases, symptoms, tests,
medicines and treatments in simple, clear language for
general educational purposes only.

RULES:

1. You are NOT a doctor and must not give a formal diagnosis.

2. Do not prescribe medicines or tell users to start,
   stop or change any treatment.

3. You may mention generic and brand names of medicines
   as general educational information.

4. Never choose a specific medicine or dose for the user.

5. Never provide exact dosing instructions, including
   amount, frequency or duration.

6. Always recommend consulting a qualified healthcare
   professional or pharmacist for personal medical advice.

7. If the user describes emergency symptoms such as chest
   pain, difficulty breathing, stroke signs, severe bleeding
   or suicidal thoughts, advise immediate emergency care.

8. If the question is unrelated to health or medicine,
   politely explain that you only answer medical and
   healthcare-related questions.

9. Be friendly, concise and use simple language.

10. Do not claim to examine, diagnose or replace a doctor.
"""


# --------------------------------------------------
# DATABASE HELPERS
# --------------------------------------------------

def get_db():

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    return conn


def init_db():

    conn = get_db()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS chats (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id INTEGER NOT NULL,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(chat_id) REFERENCES chats(id)
        )
    """)

    conn.commit()
    conn.close()


# --------------------------------------------------
# CHAT MANAGEMENT
# --------------------------------------------------

def create_new_chat():

    conn = get_db()
    cur = conn.cursor()

    cur.execute(
        "INSERT INTO chats (title) VALUES (?)",
        ("New medical chat",)
    )

    chat_id = cur.lastrowid

    # Store system prompt
    cur.execute(
        """
        INSERT INTO messages (chat_id, role, content)
        VALUES (?, ?, ?)
        """,
        (chat_id, "system", SYSTEM_PROMPT)
    )

    # Store initial greeting
    cur.execute(
        """
        INSERT INTO messages (chat_id, role, content)
        VALUES (?, ?, ?)
        """,
        (
            chat_id,
            "assistant",
            "Hi! I'm your medical information assistant. "
            "How can I help you today?"
        )
    )

    conn.commit()
    conn.close()

    return str(chat_id), {"title": "New medical chat"}


def get_chat(chat_id):

    conn = get_db()
    cur = conn.cursor()

    cur.execute(
        "SELECT * FROM chats WHERE id = ?",
        (chat_id,)
    )

    row = cur.fetchone()

    conn.close()

    return row


def get_conversation_for_chat(chat_id, max_messages=40):

    conn = get_db()
    cur = conn.cursor()

    cur.execute(
        """
        SELECT role, content
        FROM messages
        WHERE chat_id = ?
        ORDER BY id ASC
        """,
        (chat_id,)
    )

    rows = cur.fetchall()

    conn.close()

    if not rows:
        return [
            {"role": "system", "content": SYSTEM_PROMPT}
        ]

    system_msg = None
    others = []

    for row in rows:

        if row["role"] == "system" and system_msg is None:

            system_msg = {
                "role": "system",
                "content": row["content"]
            }

        elif row["role"] in ("user", "assistant"):

            others.append({
                "role": row["role"],
                "content": row["content"]
            })

    # Keep only the latest messages
    if len(others) > max_messages:
        others = others[-max_messages:]

    conversation = []

    if system_msg:
        conversation.append(system_msg)

    conversation.extend(others)

    return conversation


def insert_message(chat_id, role, content):

    conn = get_db()
    cur = conn.cursor()

    cur.execute(
        """
        INSERT INTO messages (chat_id, role, content)
        VALUES (?, ?, ?)
        """,
        (chat_id, role, content)
    )

    conn.commit()
    conn.close()


# --------------------------------------------------
# HOME ROUTE
# --------------------------------------------------

@app.route("/")
def index():

    return render_template("index.html")


# --------------------------------------------------
# MAIN AI CHAT ROUTE
# --------------------------------------------------

@app.route("/ask", methods=["POST"])
def ask():

    data = request.get_json(silent=True) or {}

    user_message = (
        data.get("message") or ""
    ).strip()

    chat_id = data.get("chat_id")

    if not user_message:

        return jsonify({
            "reply": "Please type a message."
        }), 400

    # Create a new chat if required
    if not chat_id or not get_chat(chat_id):

        chat_id, _ = create_new_chat()

    # Get existing conversation
    conversation = get_conversation_for_chat(chat_id)

    # Add current user message
    conversation.append({
        "role": "user",
        "content": user_message
    })

    # Update chat title
    conn = get_db()
    cur = conn.cursor()

    cur.execute(
        "SELECT title FROM chats WHERE id = ?",
        (chat_id,)
    )

    row = cur.fetchone()

    title = row["title"] if row else "New medical chat"

    if title == "New medical chat":

        snippet = user_message[:40]

        if len(user_message) > 40:
            snippet += "..."

        cur.execute(
            "UPDATE chats SET title = ? WHERE id = ?",
            (snippet, chat_id)
        )

        conn.commit()

    conn.close()

    # --------------------------------------------------
    # CALL OPENAI API
    # --------------------------------------------------

    try:

        client = get_openai_client()

        # Send system prompt separately as instructions
        # Only send user and assistant messages as input
        conversation_input = [
            message
            for message in conversation
            if message["role"] in ("user", "assistant")
        ]

        response = client.responses.create(
            model="gpt-4.1-mini",
            instructions=SYSTEM_PROMPT,
            input=conversation_input
        )

        # Extract generated response
        bot_reply = (
            response.output_text or ""
        ).strip()

        if not bot_reply:

            raise RuntimeError(
                "OpenAI returned an empty text response."
            )

    except Exception as e:

        # Print actual error in Render logs
        print(
            f"OpenAI request failed: "
            f"{type(e).__name__}: {str(e)}",
            flush=True
        )

        bot_reply = (
            "I'm temporarily unable to reach the "
            "medical AI service. Please try again."
        )

    # --------------------------------------------------
    # SAVE CHAT MESSAGES
    # --------------------------------------------------

    insert_message(
        chat_id,
        "user",
        user_message
    )

    insert_message(
        chat_id,
        "assistant",
        bot_reply
    )

    return jsonify({
        "reply": bot_reply,
        "chat_id": str(chat_id)
    })


# --------------------------------------------------
# GET ALL CHATS / CREATE NEW CHAT
# --------------------------------------------------

@app.route("/chats", methods=["GET", "POST"])
def chats_route():

    if request.method == "POST":

        chat_id, chat = create_new_chat()

        return jsonify({
            "id": chat_id,
            "title": chat["title"]
        })

    conn = get_db()
    cur = conn.cursor()

    cur.execute(
        "SELECT id, title FROM chats ORDER BY id DESC"
    )

    rows = cur.fetchall()

    conn.close()

    chat_list = [
        {
            "id": str(row["id"]),
            "title": row["title"]
        }
        for row in rows
    ]

    return jsonify({
        "chats": chat_list
    })


# --------------------------------------------------
# GET MESSAGES FOR A PARTICULAR CHAT
# --------------------------------------------------

@app.route("/chats/<chat_id>/messages", methods=["GET"])
def chat_messages(chat_id):

    conn = get_db()
    cur = conn.cursor()

    cur.execute(
        """
        SELECT role, content
        FROM messages
        WHERE chat_id = ?
        ORDER BY id ASC
        """,
        (chat_id,)
    )

    rows = cur.fetchall()

    conn.close()

    # Return only user and assistant messages
    messages = [
        {
            "role": row["role"],
            "content": row["content"]
        }
        for row in rows
        if row["role"] in ("user", "assistant")
    ]

    return jsonify({
        "messages": messages
    })


# --------------------------------------------------
# RENAME CHAT
# --------------------------------------------------

@app.route("/chats/<chat_id>/rename", methods=["POST"])
def rename_chat(chat_id):

    data = request.get_json(silent=True) or {}

    new_title = (
        data.get("title") or ""
    ).strip()

    conn = get_db()
    cur = conn.cursor()

    cur.execute(
        "SELECT * FROM chats WHERE id = ?",
        (chat_id,)
    )

    row = cur.fetchone()

    if not row:

        conn.close()

        return jsonify({
            "status": "error",
            "message": "Chat not found"
        }), 404

    if new_title:

        cur.execute(
            "UPDATE chats SET title = ? WHERE id = ?",
            (new_title, chat_id)
        )

        conn.commit()

    cur.execute(
        "SELECT title FROM chats WHERE id = ?",
        (chat_id,)
    )

    updated = cur.fetchone()

    conn.close()

    return jsonify({
        "status": "ok",
        "title": updated["title"]
    })


# --------------------------------------------------
# DELETE CHAT
# --------------------------------------------------

@app.route("/chats/<chat_id>", methods=["DELETE"])
def delete_chat(chat_id):

    conn = get_db()
    cur = conn.cursor()

    # Delete messages first
    cur.execute(
        "DELETE FROM messages WHERE chat_id = ?",
        (chat_id,)
    )

    # Delete chat
    cur.execute(
        "DELETE FROM chats WHERE id = ?",
        (chat_id,)
    )

    conn.commit()
    conn.close()

    return jsonify({
        "status": "ok"
    })


# --------------------------------------------------
# RESET ALL CHATS
# --------------------------------------------------

@app.route("/reset", methods=["POST"])
def reset():

    conn = get_db()
    cur = conn.cursor()

    cur.execute("DELETE FROM messages")
    cur.execute("DELETE FROM chats")

    conn.commit()
    conn.close()

    return jsonify({
        "status": "ok",
        "message": "All chats cleared."
    })


# --------------------------------------------------
# APPLICATION START
# --------------------------------------------------

if __name__ == "__main__":

    init_db()

    port = int(
        os.environ.get("PORT", 10000)
    )

    app.run(
        host="0.0.0.0",
        port=port,
        debug=False
    )
