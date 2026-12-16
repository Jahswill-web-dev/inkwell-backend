from fastapi import APIRouter

from app.modules.auth.routes import router as auth_router
from app.modules.authority.routes import router as authority_router
from app.modules.content.routes import router as content_router
from app.modules.geo.routes import router as geo_router
from app.modules.growth.routes import router as growth_router
from app.modules.seo.routes import router as seo_router
from app.modules.websites.routes import router as websites_router
from app.modules.workspaces.routes import router as workspaces_router

router = APIRouter()
router.include_router(auth_router)
router.include_router(workspaces_router)
router.include_router(websites_router)
router.include_router(seo_router)
router.include_router(growth_router)
router.include_router(content_router)
router.include_router(geo_router)
router.include_router(authority_router)
