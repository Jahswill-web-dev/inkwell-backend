"""Database cleanup shared by retained legacy feature tests."""

from sqlalchemy import delete

from app.core.config import Settings
from app.db.models.interview_invitation import InterviewInvitation
from app.db.models.login_rate_limit import LoginRateLimit
from app.db.models.user import User
from app.db.models.workspace import Workspace
from app.db.session import create_engine, create_session_factory


async def clear_database(settings: Settings) -> None:
    engine = create_engine(settings)
    try:
        async with create_session_factory(engine).begin() as session:
            await session.execute(delete(InterviewInvitation))
            await session.execute(delete(LoginRateLimit))
            await session.execute(delete(Workspace))
            await session.execute(delete(User))
    finally:
        await engine.dispose()
