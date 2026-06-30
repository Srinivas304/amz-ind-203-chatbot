"""add pdf_documents table

Revision ID: add_pdf_documents
Revises: 0439ef6b2c65
Create Date: 2026-05-09 00:00:00.000000

"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = "add_pdf_documents"
down_revision = "0439ef6b2c65"
branch_labels = None
depends_on = None


def upgrade():
    # Create pdf_documents table
    op.create_table(
        "pdf_documents",
        sa.Column("id", postgresql.UUID(as_uuid=False), nullable=False, primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("attachment_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("original_filename", sa.String(255), nullable=False),
        sa.Column("file_path", sa.Text, nullable=False),
        sa.Column("indexed", sa.Boolean, default=False, nullable=False),
        sa.Column("metadata", postgresql.JSON, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    
    # Create foreign key constraints
    op.create_foreign_key(
        "fk_pdf_documents_user_id",
        "pdf_documents",
        "users",
        ["user_id"],
        ["id"],
    )
    op.create_foreign_key(
        "fk_pdf_documents_attachment_id",
        "pdf_documents",
        "attachments",
        ["attachment_id"],
        ["id"],
    )
    
    # Create indexes for performance
    op.create_index("ix_pdf_documents_user_id", "pdf_documents", ["user_id"])
    op.create_index("ix_pdf_documents_attachment_id", "pdf_documents", ["attachment_id"])
    op.create_index("ix_pdf_documents_indexed", "pdf_documents", ["indexed"])


def downgrade():
    # Drop indexes
    op.drop_index("ix_pdf_documents_indexed", table_name="pdf_documents")
    op.drop_index("ix_pdf_documents_attachment_id", table_name="pdf_documents")
    op.drop_index("ix_pdf_documents_user_id", table_name="pdf_documents")
    
    # Drop foreign keys
    op.drop_constraint("fk_pdf_documents_attachment_id", "pdf_documents", type_="foreignkey")
    op.drop_constraint("fk_pdf_documents_user_id", "pdf_documents", type_="foreignkey")
    
    # Drop table
    op.drop_table("pdf_documents")
