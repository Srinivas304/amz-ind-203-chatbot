import logging

from fastapi import APIRouter, Depends, HTTPException

from .deps import get_current_user
from ..db.session import get_db
from ..schemas.chat import CurrentUser
from ..schemas.tic_tac_toe import (
    TicTacToeCreateRequest,
    TicTacToeMoveRequest,
    TicTacToeState,
    TicTacToeMoveResponse,
)
from ..services.tic_tac_toe_service import (
    create_game,
    get_game,
    list_games,
    make_human_move,
    quit_game,
)
from sqlalchemy.ext.asyncio import AsyncSession


router = APIRouter(prefix="/tic-tac-toe", tags=["tic-tac-toe"])
logger = logging.getLogger(__name__)


@router.post("/games", response_model=TicTacToeState, status_code=201)
async def create_new_game(
    request: TicTacToeCreateRequest,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TicTacToeState:
    """Create a new tic tac toe game."""
    try:
        if not current_user.id:
            raise HTTPException(
                status_code=401,
                detail={"error": "unauthorized", "message": "User ID not found"},
            )
        return await create_game(current_user.id, db)
    except Exception as exc:
        logger.exception("create_game_failed")
        raise HTTPException(
            status_code=500,
            detail={"error": "unexpected", "message": str(exc)},
        ) from exc


@router.get("/games", response_model=list[TicTacToeState])
async def list_user_games(
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[TicTacToeState]:
    """List all games for the current user."""
    try:
        if not current_user.id:
            raise HTTPException(
                status_code=401,
                detail={"error": "unauthorized", "message": "User ID not found"},
            )
        return await list_games(current_user.id, db)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("list_games_failed")
        raise HTTPException(
            status_code=500,
            detail={"error": "unexpected", "message": str(exc)},
        ) from exc


@router.get("/games/{game_id}", response_model=TicTacToeState)
async def get_game_state(
    game_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TicTacToeState:
    """Get a game by ID."""
    try:
        if not current_user.id:
            raise HTTPException(
                status_code=401,
                detail={"error": "unauthorized", "message": "User ID not found"},
            )
        game = await get_game(game_id, current_user.id, db)
        if not game:
            raise HTTPException(
                status_code=404,
                detail={"error": "not_found", "message": "Game not found"},
            )
        return game
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("get_game_failed")
        raise HTTPException(
            status_code=500,
            detail={"error": "unexpected", "message": str(exc)},
        ) from exc


@router.post("/games/{game_id}/move", response_model=TicTacToeMoveResponse)
async def make_move(
    game_id: str,
    request: TicTacToeMoveRequest,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TicTacToeMoveResponse:
    """Make a human move."""
    try:
        if not current_user.id:
            raise HTTPException(
                status_code=401,
                detail={"error": "unauthorized", "message": "User ID not found"},
            )

        game, accepted, ai_move, reasoning = await make_human_move(
            game_id, current_user.id, request.position, current_user.email, db
        )

        message = ""
        if ai_move is not None:
            message = f"AI played position {ai_move}: {reasoning}"
        
        if game.game_status != "active":
            if game.game_status == "human_won":
                message += " You won!"
            elif game.game_status == "ai_won":
                message += " AI won!"
            elif game.game_status == "draw":
                message += " It's a draw!"

        return TicTacToeMoveResponse(
            game=game,
            human_move_accepted=accepted,
            ai_move_position=ai_move,
            ai_reasoning=reasoning,
            message=message,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"error": "invalid_move", "message": str(exc)},
        ) from exc
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("make_move_failed")
        raise HTTPException(
            status_code=500,
            detail={"error": "unexpected", "message": str(exc)},
        ) from exc


@router.post("/games/{game_id}/quit", response_model=TicTacToeState)
async def quit_game_endpoint(
    game_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TicTacToeState:
    """Quit an active game."""
    try:
        if not current_user.id:
            raise HTTPException(
                status_code=401,
                detail={"error": "unauthorized", "message": "User ID not found"},
            )
        return await quit_game(game_id, current_user.id, db)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"error": "invalid_operation", "message": str(exc)},
        ) from exc
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("quit_game_failed")
        raise HTTPException(
            status_code=500,
            detail={"error": "unexpected", "message": str(exc)},
        ) from exc
