from datetime import datetime
from uuid import uuid4

from sqlalchemy import String, ForeignKey, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from .user import Base


class TicTacToeGame(Base):
    __tablename__ = "tic_tac_toe_games"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=lambda: str(uuid4()))
    user_id: Mapped[str] = mapped_column(UUID(as_uuid=False), ForeignKey("users.id"), nullable=False)
    board: Mapped[str] = mapped_column(Text, nullable=False)  # JSON array of 9 cells
    current_player: Mapped[str] = mapped_column(String(20), nullable=False)  # "human" or "ai"
    game_status: Mapped[str] = mapped_column(String(50), nullable=False)  # "active", "human_won", "ai_won", "draw", "human_quit"
    last_ai_move: Mapped[int | None] = mapped_column(nullable=True)
    ai_reasoning: Mapped[str | None] = mapped_column(Text, nullable=True)
    human_move_count: Mapped[int] = mapped_column(default=0, nullable=False)
    ai_move_count: Mapped[int] = mapped_column(default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    def __repr__(self) -> str:
        return f"<TicTacToeGame(id={self.id}, user_id={self.user_id}, status={self.game_status})>"
