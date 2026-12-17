from datetime import date, datetime

from sqlalchemy import BigInteger, Date, DateTime, ForeignKey, Identity, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship
from pgvector.sqlalchemy import VECTOR

from app.db import Base


class SourceDocument(Base):
    __tablename__ = "source_documents"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    title: Mapped[str] = mapped_column(Text)
    official_url: Mapped[str] = mapped_column(Text)
    authority: Mapped[str | None] = mapped_column(Text)
    domain: Mapped[str] = mapped_column(String(32), default="fiscal", server_default="fiscal")
    text_type: Mapped[str | None] = mapped_column(String(32))
    language: Mapped[str] = mapped_column(String(8), default="fr", server_default="fr")
    version: Mapped[str | None] = mapped_column(Text)
    effective_from: Mapped[date | None] = mapped_column(Date)
    effective_until: Mapped[date | None] = mapped_column(Date)
    content_sha256: Mapped[str] = mapped_column(String(64))
    edition_year: Mapped[int | None] = mapped_column(Integer)
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    excerpts: Mapped[list["SourceExcerpt"]] = relationship(back_populates="document", cascade="all, delete-orphan")


class SourceExcerpt(Base):
    __tablename__ = "source_excerpts"
    __table_args__ = (UniqueConstraint("document_id", "section_order"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    document_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("source_documents.id", ondelete="CASCADE"), index=True)
    article: Mapped[str | None] = mapped_column(Text)
    section: Mapped[str | None] = mapped_column(Text)
    page: Mapped[int | None] = mapped_column(Integer)
    section_order: Mapped[int] = mapped_column(Integer)
    body: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float] | None] = mapped_column(VECTOR(384))
    document: Mapped[SourceDocument] = relationship(back_populates="excerpts")
