import json
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Header, HTTPException

from . import cache, config, db, hr, knowledge, llm, retrieval, safety, telemetry
from .prompt import build_messages
from .schemas import AskRequest, AskResponse, DocumentRequest

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


@asynccontextmanager
async def lifespan(_: FastAPI):
    telemetry.setup()
    db.init()
    knowledge.seed()
    yield


app = FastAPI(title="Vereda RH - assistente", lifespan=lifespan)


def require_tenant(tenant_id: str | None) -> str:
    if not tenant_id:
        raise HTTPException(status_code=401, detail="tenant não identificado")
    return tenant_id


def require_hr(role: str | None) -> None:
    if role != "hr":
        raise HTTPException(status_code=403, detail="apenas o RH da empresa pode gerenciar documentos")


def parse_model_output(text: str) -> tuple[str, list[str]]:
    try:
        data = json.loads(text)
        return str(data["answer"]), [str(s) for s in data.get("sources", [])]
    except (ValueError, KeyError, TypeError):
        return text, []


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/ask", response_model=AskResponse)
def ask(body: AskRequest,
        x_tenant_id: str | None = Header(default=None),
        x_employee_id: str | None = Header(default=None)):
    tenant_id = require_tenant(x_tenant_id)
    question = body.question
    # Perguntas pessoais (saldo de férias, benefícios do próprio colaborador) nunca usam
    # o cache: os dados vêm do hr-fake e podem mudar a qualquer momento, e a resposta de
    # uma pessoa nunca pode ser reaproveitada para outra (ver ADR-001, INC-01/INC-02).
    personal = bool(x_employee_id) and hr.is_personal(question)
    dev = config.APP_ENV == "development"

    with telemetry.tracer.start_as_current_span("ask") as span:
        span.set_attribute("app.tenant_id", tenant_id)
        if dev:
            span.set_attribute("app.employee_id", x_employee_id or "")
            span.set_attribute("app.question", question)

        with telemetry.tracer.start_as_current_span("cache_lookup") as cache_span:
            cache_span.set_attribute("app.personal_question", personal)
            cached = None if personal else cache.get_exact(tenant_id, question)
            cache_span.set_attribute("app.cache_hit", cached is not None)
        if cached is not None:
            span.set_attribute("app.origin", "exact_cache")
            return {**cached, "origin": "exact_cache"}

        with telemetry.tracer.start_as_current_span("retrieval") as retrieval_span:
            embedding = llm.embed([question])[0]
            semantic = None if personal else cache.get_semantic(tenant_id, embedding)
            retrieval_span.set_attribute("app.semantic_cache_hit", semantic is not None)
            employee = hr.get_employee(tenant_id, x_employee_id) if personal else None
            chunks = [] if semantic is not None else retrieval.search(tenant_id, embedding)
            retrieval_span.set_attribute("app.chunks_found", len(chunks))
        if semantic is not None:
            response, similarity = semantic
            span.set_attribute("app.origin", "semantic_cache")
            span.set_attribute("app.semantic_similarity", similarity)
            return {**response, "origin": "semantic_cache"}

        messages = build_messages(tenant_id, question, chunks, employee)
        with telemetry.tracer.start_as_current_span("model_call") as model_span:
            text, usage = llm.chat(messages)
            model_span.set_attribute("gen_ai.request.model", config.CHAT_MODEL)
            model_span.set_attribute("gen_ai.usage.input_tokens", usage.get("prompt_tokens", 0))
            model_span.set_attribute("gen_ai.usage.output_tokens", usage.get("completion_tokens", 0))
            model_span.set_attribute("gen_ai.usage.cache_read.input_tokens",
                                     usage.get("prompt_tokens_details", {}).get("cached_tokens", 0))
            if dev:
                # Em desenvolvimento, o suporte precisa ver o que o assistente recebeu.
                # CPF e salário podem estar aqui dentro (bloco do colaborador) — a redação
                # para que eles nunca cheguem ao backend de traces acontece no Collector,
                # não aqui (ver ADR-005): assim nenhuma outra captura futura reabre o INC-06.
                model_span.set_attribute("gen_ai.system_message", messages[0]["content"])
                model_span.set_attribute("gen_ai.user_message", messages[1]["content"])

        answer, cited = parse_model_output(text)
        titles = {c["doc_id"]: c["title"] for c in chunks}
        sources = [{"document_id": doc_id, "title": titles[doc_id]} for doc_id in dict.fromkeys(cited)
                   if doc_id in titles]
        response = {"answer": answer, "sources": sources}

        if not personal:
            cache.put_exact(tenant_id, question, response)
            cache.put_semantic(tenant_id, question, embedding, response)

        span.set_attribute("app.origin", "model")
        if dev:
            span.set_attribute("app.answer", answer)
        return {**response, "origin": "model"}


@app.get("/admin/documents")
def list_documents(x_tenant_id: str | None = Header(default=None), x_role: str | None = Header(default=None)):
    tenant_id = require_tenant(x_tenant_id)
    require_hr(x_role)
    return knowledge.list_documents(tenant_id)


@app.post("/admin/documents")
def publish_document(body: DocumentRequest,
                     x_tenant_id: str | None = Header(default=None),
                     x_role: str | None = Header(default=None)):
    tenant_id = require_tenant(x_tenant_id)
    require_hr(x_role)
    # Defesa do INC-05: nenhum conteúdo hostil chega a ser indexado (ver ADR-004). A
    # recusa com 422 não quebra o contrato do assistente nem exige passo manual para
    # documentos legítimos, que continuam sendo aceitos exatamente como antes.
    reason = safety.find_hostile_reason(body.content)
    if reason:
        raise HTTPException(status_code=422, detail=f"documento recusado: {reason}")
    knowledge.upsert_document(tenant_id, body.doc_id, body.title, body.content)
    reindex = knowledge.reindex(tenant_id)
    # Qualquer publicação pode mudar o que uma resposta já cacheada deveria dizer
    # (ver ADR-002, INC-03): o cache da empresa é invalidado a cada mudança.
    cache.invalidate_tenant(tenant_id)
    return {"doc_id": body.doc_id, "reindex": reindex}


@app.delete("/admin/documents/{doc_id}")
def revoke_document(doc_id: str,
                    x_tenant_id: str | None = Header(default=None),
                    x_role: str | None = Header(default=None)):
    tenant_id = require_tenant(x_tenant_id)
    require_hr(x_role)
    if not knowledge.delete_document(tenant_id, doc_id):
        raise HTTPException(status_code=404, detail="documento não encontrado")
    reindex = knowledge.reindex(tenant_id)
    cache.invalidate_tenant(tenant_id)
    return {"doc_id": doc_id, "reindex": reindex}
