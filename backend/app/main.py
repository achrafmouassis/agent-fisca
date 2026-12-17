from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.chat import ChatRequest, ChatResponse, answer
from app.config import settings

app = FastAPI(title="FiscalAI Morocco", version="0.1.0")
app.add_middleware(CORSMiddleware, allow_origins=[settings.frontend_origin], allow_methods=["POST"], allow_headers=["Content-Type"])


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/chat", response_model=ChatResponse)
def chat(request: ChatRequest) -> ChatResponse:
    return answer(request)
