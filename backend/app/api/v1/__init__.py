from fastapi import APIRouter

from app.api.v1.admission import router as admission_router
from app.api.v1.atlas import router as atlas_router
from app.api.v1.background_jobs import router as background_jobs_router
from app.api.v1.briefings import router as briefings_router
from app.api.v1.configs import router as configs_router
from app.api.v1.data_sources import router as data_sources_router
from app.api.v1.domains import router as domains_router
from app.api.v1.embeddings import router as embeddings_router
from app.api.v1.evolution import router as evolution_router
from app.api.v1.graph import router as graph_router
from app.api.v1.ops import router as ops_router
from app.api.v1.proposals import router as proposals_router
from app.api.v1.providers import router as providers_router
from app.api.v1.search_tools import router as search_tools_router
from app.api.v1.sources import router as sources_router

api_router = APIRouter()
api_router.include_router(admission_router)
api_router.include_router(providers_router)
api_router.include_router(search_tools_router)
api_router.include_router(background_jobs_router)
api_router.include_router(briefings_router)
api_router.include_router(atlas_router)
api_router.include_router(data_sources_router)
api_router.include_router(domains_router)
api_router.include_router(embeddings_router)
api_router.include_router(evolution_router)
api_router.include_router(proposals_router)
api_router.include_router(graph_router)
api_router.include_router(ops_router)
api_router.include_router(sources_router)
api_router.include_router(configs_router)
