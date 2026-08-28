import os
import requests
from fastapi import FastAPI
from dotenv import load_dotenv

load_dotenv()

app = FastAPI()

DISCORD_WEBHOOK_URL = os.getenv("DISCORD_WEBHOOK_URL")


@app.get("/")
def home():
    return {
        "status": "online"
    }


@app.post("/test-discord")
def test_discord():

    response = requests.post(
        DISCORD_WEBHOOK_URL,
        json={
            "username": "Site Analyzer",
            "content": "🤖 Webhook funcionando!"
        },
        timeout=10
    )

    response.raise_for_status()

    return {
        "status": "success",
        "message": "Mensagem enviada para o Discord."
    }
