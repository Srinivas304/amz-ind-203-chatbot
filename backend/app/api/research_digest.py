from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse

from .deps import get_current_user
from ..schemas.chat import CurrentUser
from ..schemas.research_digest import ResearchDigestRequest
from ..services.research_digest_service import stream_research_digest


router = APIRouter(prefix="/research-digest", tags=["research-digest"])


@router.post("/stream")
async def stream_digest(
    request: ResearchDigestRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> StreamingResponse:
    topic = request.topic.strip()
    if not topic:
        raise HTTPException(
            status_code=400,
            detail={"error": "invalid_research_digest", "message": "Topic is required"},
        )

    generator = stream_research_digest(request=request, user_email=current_user.email)
    return StreamingResponse(generator, media_type="text/event-stream")
