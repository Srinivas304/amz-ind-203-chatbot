from typing import Literal

from pydantic import BaseModel, Field


class TicTacToeCreateRequest(BaseModel):
    """Start a new tic tac toe game."""
    pass


class TicTacToeMoveRequest(BaseModel):
    """Make a move at the specified position (0-8, row-major)."""
    position: int = Field(ge=0, le=8)


class TicTacToeState(BaseModel):
    """Current game state."""
    game_id: str
    user_id: str
    board: list[str]  # List of 9 cells: "", "X", or "O"
    current_player: Literal["human", "ai"]
    game_status: Literal["active", "human_won", "ai_won", "draw", "human_quit"]
    last_ai_move: int | None = None
    ai_reasoning: str | None = None
    human_move_count: int
    ai_move_count: int
    created_at: str
    updated_at: str

    class Config:
        from_attributes = True


class TicTacToeMoveResponse(BaseModel):
    """Response after a human move (includes AI response if applicable)."""
    game: TicTacToeState
    human_move_accepted: bool
    ai_move_position: int | None = None
    ai_reasoning: str | None = None
    message: str
