from fastapi import APIRouter

from app.api.v1 import (
    article_briefs,
    articles,
    auth,
    clients,
    consultant,
    consultant_performance,
    drafts,
    jobs,
    outlines,
    reviews,
    workspaces,
)

router = APIRouter()
router.include_router(auth.router)
router.include_router(workspaces.router)
router.include_router(clients.router)
router.include_router(articles.router)
router.include_router(article_briefs.router)
router.include_router(outlines.router)
router.include_router(drafts.router)
router.include_router(reviews.router)
router.include_router(jobs.router)

router.include_router(consultant.router)
router.include_router(consultant_performance.router)
