import uuid

from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import case, select
from starlette.concurrency import run_in_threadpool

from app.api.access import AdminDep, ContextDep, SessionDep, knowledge_scope
from app.models import Document, DocumentChunk, DocumentVersion, KnowledgeBase
from app.schemas.knowledge import KnowledgeAnswer, SearchKnowledge, SearchResult
from app.services import knowledge
from app.services.answers import ModelFailure, validate_answer
from app.services.embeddings import DIMENSIONS, MODEL_ID
from app.services.retrieval_fusion import CANDIDATES, hybrid_order, lexical_score
from app.services.tickets import require_role, transaction

router = APIRouter(prefix="/api/v1", tags=["knowledge"])


@router.get("/knowledge/answer-status")
async def answer_status(request: Request, context: ContextDep):
    return {"configured": request.app.state.answer_generator.configured}


@router.post("/knowledge/answer", response_model=KnowledgeAnswer)
async def answer(body: SearchKnowledge, request: Request, context: ContextDep, db: SessionDep):
    found = await search(body, request, context, db)
    hits = found["hits"]
    if not hits:
        return {
            "status": "insufficient",
            "message": "暂无足够的授权资料支持回答，请调整问题或提交工单。",
            "claims": [],
            "hits": [],
        }
    claims, error = [], None
    try:
        generated = await request.app.state.answer_generator.generate(body.query, hits)
        claims = validate_answer(generated, hits)
    except ModelFailure as exc:
        error = exc.code
    # No database locks held during model inference. Check authority and publication
    # again before releasing either generated prose or the retrieved source texts.
    async with transaction(db, context):
        if body.knowledge_base_id:
            await knowledge.get_base(db, context, body.knowledge_base_id)
        ids = [hit["chunk_id"] for hit in hits]
        valid = set(
            (
                await db.scalars(
                    select(DocumentChunk.id)
                    .join(DocumentVersion, DocumentVersion.id == DocumentChunk.document_version_id)
                    .join(Document, Document.current_version_id == DocumentVersion.id)
                    .join(KnowledgeBase, KnowledgeBase.id == Document.knowledge_base_id)
                    .where(
                        *knowledge_scope(context),
                        DocumentChunk.id.in_(ids),
                        DocumentChunk.organization_id == context.organization.id,
                        Document.is_removed.is_(False),
                        DocumentVersion.status == "ready",
                    )
                )
            ).all()
        )
        if valid != set(ids):
            raise HTTPException(409, "资料版本或访问权限已变化，请重新提问")
    if error:
        messages = {
            "model_not_configured": "尚未配置答案模型；可先查看下方原文片段。",
            "model_timeout": "答案生成超时，请稍后重试；可先查看原文片段。",
            "invalid_citation": "模型引用未通过校验，已停止展示答案；请查看原文或重新提问。",
            "invalid_model_response": "模型返回内容未通过校验；请查看原文或稍后重试。",
        }
        return {
            "status": "unavailable",
            "message": messages.get(error, "答案模型暂不可用，请查看原文或稍后重试。"),
            "error_code": error,
            "claims": [],
            "hits": hits,
        }
    return {
        "status": "answered" if claims else "insufficient",
        "message": "以下回答基于授权文档，请核对引用。"
        if claims
        else "现有片段不足以支持回答，请提交工单寻求帮助。",
        "claims": claims,
        "hits": hits,
    }


@router.post("/documents/{document_id}/versions/{version_id}/retry")
async def retry(document_id: uuid.UUID, version_id: uuid.UUID, context: AdminDep, db: SessionDep):
    async with transaction(db, context):
        require_role(context, "admin")
        doc = await knowledge.get_document(db, context, document_id, lock=True)
        version = await db.scalar(
            select(DocumentVersion)
            .where(
                DocumentVersion.organization_id == context.organization.id,
                DocumentVersion.document_id == doc.id,
                DocumentVersion.id == version_id,
            )
            .with_for_update()
        )
        if version is None:
            raise HTTPException(404, "资源不存在或无权访问")
        if version.status != "failed":
            raise HTTPException(409, "仅处理失败的版本可以重试，请刷新状态")
        version.status, version.error_code = "queued", None
        version.lease_token, version.lease_expires_at = None, None
        knowledge.audit(db, context, "document.retry", "document_version", version.id, {})
    return knowledge.version_view(version)


@router.post("/knowledge/search", response_model=SearchResult)
async def search(body: SearchKnowledge, request: Request, context: ContextDep, db: SessionDep):
    if body.knowledge_base_id:
        await knowledge.get_base(db, context, body.knowledge_base_id)
    # Release authentication reads while CPU inference runs. Fresh authority is checked below.
    await db.commit()
    try:
        vector = (
            await run_in_threadpool(request.app.state.embedder.encode, [body.query], query=True)
        )[0]
    except Exception as exc:
        raise HTTPException(503, "本地向量模型暂不可用，请联系管理员检查模型准备状态") from exc
    async with transaction(db, context):
        if body.knowledge_base_id:
            await knowledge.get_base(db, context, body.knowledge_base_id)
        # Filter first. Vector and character-pair lists are fused afterwards.
        # CASE keeps mixed embedding dimensions out of the distance operator.
        compatible = (DocumentChunk.embedding_model == MODEL_ID) & (
            DocumentChunk.embedding_dimensions == DIMENSIONS
        )
        shared = (
            *knowledge_scope(context),
            Document.organization_id == context.organization.id,
            DocumentVersion.organization_id == context.organization.id,
            DocumentChunk.organization_id == context.organization.id,
            Document.is_removed.is_(False),
            DocumentVersion.status == "ready",
            compatible,
            DocumentChunk.embedding.is_not(None),
        )
        if body.knowledge_base_id:
            shared = (*shared, KnowledgeBase.id == body.knowledge_base_id)
        distance = case((compatible, DocumentChunk.embedding), else_=None).cosine_distance(vector)
        joined = (
            select(DocumentChunk, Document, DocumentVersion, distance.label("distance"))
            .join(DocumentVersion, DocumentVersion.id == DocumentChunk.document_version_id)
            .join(Document, Document.current_version_id == DocumentVersion.id)
            .join(KnowledgeBase, KnowledgeBase.id == Document.knowledge_base_id)
            .where(*shared, distance <= 1 - body.min_score)
        )
        vector_rows = (
            await db.execute(joined.order_by(distance, DocumentChunk.id).limit(CANDIDATES))
        ).all()
        lexical_rows = (
            await db.execute(
                select(DocumentChunk, Document, DocumentVersion)
                .join(DocumentVersion, DocumentVersion.id == DocumentChunk.document_version_id)
                .join(Document, Document.current_version_id == DocumentVersion.id)
                .join(KnowledgeBase, KnowledgeBase.id == Document.knowledge_base_id)
                .where(*shared)
            )
        ).all()
        meta = {}
        vector_scores = {}
        for chunk, document, version, dist in vector_rows:
            similarity = max(-1.0, min(1.0, 1 - float(dist)))
            vector_scores[chunk.id] = similarity
            meta[chunk.id] = (chunk, document, version, similarity)
        lexical_scores = {}
        for chunk, document, version in lexical_rows:
            overlap = lexical_score(body.query, chunk.content)
            lexical_scores[chunk.id] = overlap
            meta.setdefault(chunk.id, (chunk, document, version, None))
        chosen = hybrid_order(
            vector_scores,
            lexical_scores,
            top_k=body.top_k,
            min_vector=body.min_score,
        )
        hits = []
        for chunk_id in chosen:
            chunk, document, version, similarity = meta[chunk_id]
            shown = similarity if similarity is not None else lexical_scores.get(chunk_id, 0.0)
            hits.append(
                {
                    "chunk_id": chunk.id,
                    "document_id": document.id,
                    "document_title": document.title,
                    "filename": version.filename,
                    "version_id": version.id,
                    "version_number": version.version_number,
                    "content": chunk.content,
                    "page_number": chunk.page_number,
                    "section_title": chunk.section_title,
                    "score": round(shown, 4),
                }
            )
        return {"model": MODEL_ID, "hits": hits}
