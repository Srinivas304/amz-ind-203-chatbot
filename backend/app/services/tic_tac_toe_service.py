import json
import logging
import re
from datetime import datetime
from typing import Literal
from uuid import uuid4

from langchain_core.messages import HumanMessage, SystemMessage
from openai import OpenAIError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..ai.llm import llm
from ..models.tic_tac_toe import TicTacToeGame
from ..schemas.tic_tac_toe import TicTacToeState


logger = logging.getLogger(__name__)


def _board_to_display(board: list[str]) -> str:
    """Convert board list to a visual 3x3 grid."""
    lines = []
    for row in range(3):
        cells = []
        for col in range(3):
            idx = row * 3 + col
            cell = board[idx]
            if cell == "X":
                cells.append("X")
            elif cell == "O":
                cells.append("O")
            else:
                cells.append(str(idx))
        lines.append(" | ".join(cells))
    return "\n-----------\n".join(lines)


def _check_winner(board: list[str]) -> str | None:
    """Check if there's a winner. Return 'X', 'O', or None."""
    # Winning combinations (row, col indices)
    winning_combos = [
        [0, 1, 2],  # top row
        [3, 4, 5],  # middle row
        [6, 7, 8],  # bottom row
        [0, 3, 6],  # left col
        [1, 4, 7],  # middle col
        [2, 5, 8],  # right col
        [0, 4, 8],  # diagonal
        [2, 4, 6],  # anti-diagonal
    ]

    for combo in winning_combos:
        if (
            board[combo[0]] == board[combo[1]] == board[combo[2]]
            and board[combo[0]] != ""
        ):
            return board[combo[0]]

    return None


def _is_board_full(board: list[str]) -> bool:
    """Check if the board has no empty cells."""
    return all(cell != "" for cell in board)


def _get_available_moves(board: list[str]) -> list[int]:
    """Return list of available positions."""
    return [i for i, cell in enumerate(board) if cell == ""]


async def _get_ai_move(board: list[str], user_email: str) -> tuple[int, str]:
    """Use LLM to decide the best AI move (O). Returns (position, reasoning)."""
    board_display = _board_to_display(board)
    available_moves = _get_available_moves(board)

    prompt = (
        "You are a tic-tac-toe AI playing as 'O'. The human plays as 'X'.\n"
        "Current board state (positions 0-8):\n"
        f"{board_display}\n\n"
        f"Available moves (empty cells): {available_moves}\n\n"
        "Respond with ONLY a JSON object like this:\n"
        '{"position": <number 0-8>, "reasoning": "<brief reason>"}\n\n'
        "Strategy: Win if possible, block human's win if they threaten, otherwise take center or corners."
    )

    try:
        response_text = ""
        async for token in llm.astream(
            [
                SystemMessage(
                    content="You are a helpful tic-tac-toe AI. Respond with only valid JSON."
                ),
                HumanMessage(content=prompt),
            ],
            config={"metadata": {"user_email": user_email}},
        ):
            if hasattr(token, "content"):
                response_text += token.content
            else:
                response_text += str(token)

        # Parse JSON response
        json_match = re.search(r"\{.*\}", response_text, re.DOTALL)
        if json_match:
            result = json.loads(json_match.group())
            position = int(result.get("position", -1))
            reasoning = str(result.get("reasoning", "Strategic move"))
            if 0 <= position <= 8 and board[position] == "":
                return position, reasoning

    except (OpenAIError, ValueError, json.JSONDecodeError) as exc:
        logger.warning(f"AI move generation failed: {exc}")

    # Fallback: take center if available, otherwise first available
    if 4 in available_moves:
        return 4, "Fallback: center position"
    if available_moves:
        return available_moves[0], "Fallback: first available"

    raise ValueError("No available moves")


def _game_to_schema(game: TicTacToeGame) -> TicTacToeState:
    """Convert ORM model to schema."""
    return TicTacToeState(
        game_id=game.id,
        user_id=game.user_id,
        board=json.loads(game.board),
        current_player=game.current_player,
        game_status=game.game_status,
        last_ai_move=game.last_ai_move,
        ai_reasoning=game.ai_reasoning,
        human_move_count=game.human_move_count,
        ai_move_count=game.ai_move_count,
        created_at=game.created_at.isoformat() + "Z",
        updated_at=game.updated_at.isoformat() + "Z",
    )


async def create_game(
    user_id: str,
    db: AsyncSession,
) -> TicTacToeState:
    """Create a new tic tac toe game. Human is X, AI is O."""
    game = TicTacToeGame(
        id=str(uuid4()),
        user_id=user_id,
        board=json.dumps([""] * 9),
        current_player="human",
        game_status="active",
        human_move_count=0,
        ai_move_count=0,
    )
    db.add(game)
    await db.flush()
    await db.commit()
    return _game_to_schema(game)


async def get_game(
    game_id: str,
    user_id: str,
    db: AsyncSession,
) -> TicTacToeState | None:
    """Get a game by ID (verify ownership)."""
    stmt = select(TicTacToeGame).where(
        TicTacToeGame.id == game_id,
        TicTacToeGame.user_id == user_id,
    )
    result = await db.execute(stmt)
    game = result.scalar_one_or_none()
    return _game_to_schema(game) if game else None


async def list_games(
    user_id: str,
    db: AsyncSession,
    limit: int = 20,
) -> list[TicTacToeState]:
    """List recent games for a user."""
    stmt = (
        select(TicTacToeGame)
        .where(TicTacToeGame.user_id == user_id)
        .order_by(TicTacToeGame.updated_at.desc())
        .limit(limit)
    )
    result = await db.execute(stmt)
    games = result.scalars().all()
    return [_game_to_schema(game) for game in games]


async def make_human_move(
    game_id: str,
    user_id: str,
    position: int,
    user_email: str,
    db: AsyncSession,
) -> tuple[TicTacToeState, bool, int | None, str]:
    """
    Human makes a move.
    Returns: (updated_game_state, move_accepted, ai_move_position, ai_reasoning)
    """
    stmt = select(TicTacToeGame).where(
        TicTacToeGame.id == game_id,
        TicTacToeGame.user_id == user_id,
    )
    result = await db.execute(stmt)
    game = result.scalar_one_or_none()

    if not game:
        raise ValueError("Game not found")

    board = json.loads(game.board)

    # Validate position
    if not (0 <= position <= 8):
        raise ValueError("Invalid position: must be 0-8")

    if board[position] != "":
        raise ValueError(f"Position {position} is already occupied")

    if game.game_status != "active":
        raise ValueError(f"Game is not active: {game.game_status}")

    if game.current_player != "human":
        raise ValueError("It is not the human's turn")

    # Apply human move
    board[position] = "X"
    game.human_move_count += 1

    # Check if human won
    winner = _check_winner(board)
    if winner == "X":
        game.game_status = "human_won"
        game.current_player = "ai"  # Game over, but set for clarity
        game.board = json.dumps(board)
        game.updated_at = datetime.utcnow()
        db.add(game)
        await db.flush()
        await db.commit()
        return (
            _game_to_schema(game),
            True,
            None,
            "Human won!",
        )

    # Check if board is full
    if _is_board_full(board):
        game.game_status = "draw"
        game.current_player = "human"
        game.board = json.dumps(board)
        game.updated_at = datetime.utcnow()
        db.add(game)
        await db.flush()
        await db.commit()
        return (
            _game_to_schema(game),
            True,
            None,
            "Draw!",
        )

    # AI's turn
    ai_position, ai_reasoning = await _get_ai_move(board, user_email)
    board[ai_position] = "O"
    game.ai_move_count += 1
    game.last_ai_move = ai_position
    game.ai_reasoning = ai_reasoning

    # Check if AI won
    winner = _check_winner(board)
    if winner == "O":
        game.game_status = "ai_won"
        game.current_player = "human"  # Game over
    else:
        # Check if board is full
        if _is_board_full(board):
            game.game_status = "draw"
            game.current_player = "human"
        else:
            # Continue with human's turn
            game.current_player = "human"

    game.board = json.dumps(board)
    game.updated_at = datetime.utcnow()
    db.add(game)
    await db.flush()
    await db.commit()

    return (
        _game_to_schema(game),
        True,
        ai_position,
        ai_reasoning,
    )


async def quit_game(
    game_id: str,
    user_id: str,
    db: AsyncSession,
) -> TicTacToeState:
    """Mark a game as quit by the human."""
    stmt = select(TicTacToeGame).where(
        TicTacToeGame.id == game_id,
        TicTacToeGame.user_id == user_id,
    )
    result = await db.execute(stmt)
    game = result.scalar_one_or_none()

    if not game:
        raise ValueError("Game not found")

    if game.game_status != "active":
        raise ValueError("Game is not active")

    game.game_status = "human_quit"
    game.updated_at = datetime.utcnow()
    db.add(game)
    await db.flush()
    await db.commit()
    return _game_to_schema(game)
