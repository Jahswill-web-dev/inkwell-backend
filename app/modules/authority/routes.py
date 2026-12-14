"""Authority endpoints will be added with the first workflow."""

from fastapi import APIRouter

router = APIRouter(prefix="/authority", tags=["authority"])
