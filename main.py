# Site Analyzer — Render

## `main.py`

```python
import os
import re
import json
from typing import List, Optional
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field


app = FastAPI(title="Site Analyzer", version="1.0.0")

YDC_API_KEY = os.getenv("YDC_API_KEY")
DISCORD_WEBHOOK_URL = os.getenv("DISCORD_WEBHOOK_URL")

# Ajuste este endpoint caso sua conta/documentação da YDC use outro endpoint.
YDC_API_URL = "https://api.you.com/v1/research"

HTTP_TIMEOUT = 15
MAX_CONTENT_LENGTH = 12000


class WebhookPayload(BaseModel):
    url: str = Field(..., min_length=8, max_length=2048)
    user_id: Optional[str] = "unknown"


class AnalysisResponse(BaseModel):
    status: str
    url: str
    meanings: List[str]
    art_prompt: str
    discord_sent: bool


def validate_url(url: str) -> str:
    parsed = urlparse(url)

    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise HTTPException(
            status_code=400,
            detail="URL inválida. Use http:// ou https://."
        )

    return url


def extract_site_content(url: str) -> str:
    try:
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 Chrome/131 Safari/537.36"
            )
        }

        response = requests.get(
            url,
            headers=headers,
            timeout=HTTP_TIMEOUT,
            allow_redirects=True,
        )
        response.raise_for_status()

    except requests.RequestException as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Não foi possível acessar o site: {exc}",
        )

    soup = BeautifulSoup(response.text, "html.parser")

    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()

    title = soup.title.get_text(" ", strip=True) if soup.title else ""

    description_tag = soup.find(
        "meta",
        attrs={"name": re.compile("^description$", re.I)}
    )

    description = (
        description_tag.get("content", "").strip()
        if description_tag
        else ""
    )

    headings = [
        heading.get_text(" ", strip=True)
        for heading in soup.find_all(["h1", "h2", "h3"])
    ]

    visible_text = soup.get_text(" ", strip=True)
    visible_text = re.sub(r"\s+", " ", visible_text)

    content = (
        f"TÍTULO: {title}\n"
        f"DESCRIÇÃO: {description}\n"
        f"HEADINGS: {' | '.join(headings[:30])}\n"
        f"TEXTO: {visible_text}"
    )

    return content[:MAX_CONTENT_LENGTH]


def analyze_with_ydc(site_content: str) -> dict:
    if not YDC_API_KEY:
        raise HTTPException(
            status_code=500,
            detail="YDC_API_KEY não está configurada no Render.",
        )

    prompt = f"""
Analise semanticamente o conteúdo do site abaixo.

Retorne EXATAMENTE este JSON:

{{
  "meanings": [
    "primeiro conceito principal",
    "segundo conceito principal",
    "terceiro conceito principal"
  ],
  "art_prompt": "um prompt visual detalhado para representar a essência do site"
}}

Regras:
- meanings deve conter exatamente 3 conceitos.
- art_prompt deve ser somente texto.
- NÃO gere imagem.
- NÃO use uma API de geração de imagem.
- NÃO inclua explicações fora do JSON.
- Responda em português do Brasil.

CONTEÚDO DO SITE:
{site_content}
""".strip()

    headers = {
        "Authorization": f"Bearer {YDC_API_KEY}",
        "Content-Type": "application/json",
    }

    payload = {
        "input": prompt
    }

    try:
        response = requests.post(
            YDC_API_URL,
            headers=headers,
            json=payload,
            timeout=HTTP_TIMEOUT,
        )
    except requests.RequestException as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Erro de conexão com a YDC: {exc}",
        )

    if not response.ok:
        raise HTTPException(
            status_code=502,
            detail=(
                f"YDC retornou HTTP {response.status_code}: "
                f"{response.text[:500]}"
            ),
        )

    try:
        data = response.json()
    except ValueError:
        raise HTTPException(
            status_code=502,
            detail="A YDC retornou uma resposta que não é JSON.",
        )

    text = None

    if isinstance(data.get("output"), str):
        text = data["output"]
    elif isinstance(data.get("answer"), str):
        text = data["answer"]
    elif isinstance(data.get("text"), str):
        text = data["text"]
    elif isinstance(data.get("content"), str):
        text = data["content"]

    if text is None and isinstance(data.get("choices"), list):
        try:
            text = data["choices"][0]["message"].get("content")
        except (IndexError, KeyError, TypeError):
            pass

    if not text:
        raise HTTPException(
            status_code=502,
            detail="Não foi possível encontrar a análise na resposta da YDC.",
        )

    text = re.sub(r"^```(?:json)?\s*", "", text.strip(), flags=re.I)
    text = re.sub(r"\s*```$", "", text.strip())

    try:
        result = json.loads(text)
    except json.JSONDecodeError:
        raise HTTPException(
            status_code=502,
            detail="A YDC não retornou o JSON esperado.",
        )

    meanings = result.get("meanings")
    art_prompt = result.get("art_prompt")

    if not isinstance(meanings, list) or len(meanings) != 3:
        raise HTTPException(
            status_code=502,
            detail="A análise não possui exatamente 3 significados.",
        )

    if not isinstance(art_prompt, str) or not art_prompt.strip():
        raise HTTPException(
            status_code=502,
            detail="O art_prompt retornado pela YDC é inválido.",
        )

    return {
        "meanings": [str(item) for item in meanings],
        "art_prompt": art_prompt.strip(),
    }


def send_to_discord(
    url: str,
    meanings: List[str],
    art_prompt: str,
    user_id: str,
) -> None:
    if not DISCORD_WEBHOOK_URL:
        raise HTTPException(
            status_code=500,
            detail="DISCORD_WEBHOOK_URL não está configurada no Render.",
        )

    embed = {
        "title": "🔎 Análise de Site",
        "description": f"**URL:** {url}",
        "fields": [
            {
                "name": "🧠 Significados principais",
                "value": (
                    f"**1.** {meanings[0]}\n"
                    f"**2.** {meanings[1]}\n"
                    f"**3.** {meanings[2]}"
                )[:1024],
                "inline": False,
            },
            {
                "name": "🎨 Prompt visual",
                "value": art_prompt[:1024],
                "inline": False,
            },
            {
                "name": "👤 Usuário",
                "value": user_id[:1024],
                "inline": True,
            },
        ],
        "footer": {"text": "Site Analyzer"},
    }

    payload = {
        "username": "Site Analyzer",
        "embeds": [embed],
    }

    try:
        response = requests.post(
            DISCORD_WEBHOOK_URL,
            json=payload,
            timeout=HTTP_TIMEOUT,
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Erro ao enviar para o Discord: {exc}",
        )


@app.get("/")
def health_check():
    return {"status": "online"}


@app.post("/webhook/analyze-site", response_model=AnalysisResponse)
def handle_webhook(payload: WebhookPayload):
    url = validate_url(payload.url)

    site_content = extract_site_content(url)
    analysis = analyze_with_ydc(site_content)

    send_to_discord(
        url=url,
        meanings=analysis["meanings"],
        art_prompt=analysis["art_prompt"],
        user_id=payload.user_id or "unknown",
    )

    return {
        "status": "success",
        "url": url,
        "meanings": analysis["meanings"],
        "art_prompt": analysis["art_prompt"],
        "discord_sent": True,
    }
```

## `requirements.txt`

```txt
fastapi
uvicorn[standard]
requests
beautifulsoup4
pydantic
```

## Render

**Build Command**
```bash
pip install -r requirements.txt
```

**Start Command**
```bash
uvicorn main:app --host 0.0.0.0 --port $PORT
```

## Environment Variables

No Render, em **Environment**, mantenha:

```text
YDC_API_KEY = sua_chave_YDC
DISCORD_WEBHOOK_URL = sua_URL_do_webhook
```

Não coloque as chaves no GitHub.

## Importante

O código acima **não gera imagens**. Ele somente:

```text
URL do site
    ↓
Scraping
    ↓
YDC
    ↓
3 significados + prompt visual em texto
    ↓
Discord Webhook
```
