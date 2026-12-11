from fastapi import APIRouter

from app.api.routes.agent import router as agent_router
from app.api.routes.auth import router as auth_router
from app.api.routes.files import router as files_router
from app.api.routes.health import router as health_router
from app.api.routes.knowledge import router as knowledge_router
from app.api.routes.members import router as members_router
from app.api.routes.resources import router as resources_router
from app.api.routes.retrieval import router as retrieval_router
from app.api.routes.tickets import router as tickets_router

router = APIRouter()
router.include_router(health_router)
router.include_router(auth_router)
router.include_router(agent_router)
router.include_router(tickets_router)
router.include_router(resources_router)

router.include_router(files_router)
router.include_router(members_router)

router.include_router(knowledge_router)
router.include_router(retrieval_router)
