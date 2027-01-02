"""
Persistent Database Service for Edward.

Provides named persistent PostgreSQL databases (schemas) that survive across
conversations. Each "database" is a PostgreSQL schema within the Edward database.

Key features:
- Schema-based isolation (edward_db_<name>)
- Security restrictions (no dangerous operations)
- Row and result limits
- Automatic schema management
"""

from typing import List, Optional, Dict, Any

from sqlalchemy import select, text

from services.database import (
    async_session,
    PersistentDatabaseModel,
    engine,
)


MAX_ROWS = 500
# --- Write guard (2026-07-05 incident) -------------------------------------
# User SQL from the LLM tool used to run on the app's full-privilege engine
# with `public` on the search_path, which let it write any public table (it
# mass-disabled all rows in `skills`). User SQL now runs as the low-privilege
# `edward_llm` role, which has grants only inside edward_db_* schemas. If the
# role is unavailable, we degrade to read-only rather than fall back to full
# privileges.

async def delete_database(name: str) -> bool:
    """
    Delete a persistent database (PostgreSQL schema) and all its data.

    Args:
        name: Database name to delete

    Returns:
        True if deleted, False if not found
    """
    name_lower = name.lower()

    async with async_session() as session:
        # Find the database record
        result = await session.execute(
            select(PersistentDatabaseModel).where(
                PersistentDatabaseModel.name == name_lower
            )
        )
        db_record = result.scalar_one_or_none()

        if not db_record:
            return False

        schema_name = db_record.schema_name

        # Drop the PostgreSQL schema and all its contents
        async with engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))

        # Delete metadata record
        await session.delete(db_record)
        await session.commit()

        return True


async def list_databases(user_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """
    List all persistent databases.

    Args:
        user_id: Optional user ID to filter by

    Returns:
        List of database info dicts
    """
    async with async_session() as session:
        query = select(PersistentDatabaseModel).order_by(
            PersistentDatabaseModel.created_at.desc()
        )

        if user_id:
            query = query.where(PersistentDatabaseModel.user_id == user_id)

        result = await session.execute(query)
        databases = result.scalars().all()

        return [
            {
                "id": db.id,
                "name": db.name,
                "schema_name": db.schema_name,
                "description": db.description,
                "created_at": db.created_at.isoformat() if db.created_at else None,
                "updated_at": db.updated_at.isoformat() if db.updated_at else None,
                "last_accessed": db.last_accessed.isoformat() if db.last_accessed else None,
            }
            for db in databases
        ]


async def get_database(name: str) -> Optional[Dict[str, Any]]:
    """
    Get a single database by name.

    Args:
        name: Database name

    Returns:
        Database info dict or None if not found
    """
    name_lower = name.lower()

    async with async_session() as session:
        result = await session.execute(
            select(PersistentDatabaseModel).where(
                PersistentDatabaseModel.name == name_lower
            )
        )
        db = result.scalar_one_or_none()

        if not db:
            return None

        return {
            "id": db.id,
            "name": db.name,
            "schema_name": db.schema_name,
            "description": db.description,
            "created_at": db.created_at.isoformat() if db.created_at else None,
            "updated_at": db.updated_at.isoformat() if db.updated_at else None,
            "last_accessed": db.last_accessed.isoformat() if db.last_accessed else None,
        }


async def get_columns(db_name: str, table_name: str) -> List[Dict[str, Any]]:
    """
    Get column details for a table in a persistent database.

    Args:
        db_name: Name of the persistent database
        table_name: Name of the table

    Returns:
        List of column info dicts with name, data_type, is_nullable, column_default, ordinal_position
    """
    name_lower = db_name.lower()

    async with async_session() as session:
        result = await session.execute(
            select(PersistentDatabaseModel).where(
                PersistentDatabaseModel.name == name_lower
            )
        )
        db_record = result.scalar_one_or_none()

        if not db_record:
            return []

        schema_name = db_record.schema_name

    async with engine.begin() as conn:
        result = await conn.execute(text("""
            SELECT column_name, data_type, is_nullable, column_default, ordinal_position
            FROM information_schema.columns
            WHERE table_schema = :schema AND table_name = :table
            ORDER BY ordinal_position
        """), {"schema": schema_name, "table": table_name})

        columns = result.fetchall()

        return [
            {
                "name": row[0],
                "data_type": row[1],
                "is_nullable": row[2],
                "column_default": row[3],
                "ordinal_position": row[4],
            }
            for row in columns
        ]


async def get_tables(db_name: str) -> List[Dict[str, Any]]:
    """
    Get list of tables in a persistent database.

    Args:
        db_name: Name of the persistent database

    Returns:
        List of table info dicts
    """
    name_lower = db_name.lower()

    async with async_session() as session:
        result = await session.execute(
            select(PersistentDatabaseModel).where(
                PersistentDatabaseModel.name == name_lower
            )
        )
        db_record = result.scalar_one_or_none()

        if not db_record:
            return []

        schema_name = db_record.schema_name

    async with engine.begin() as conn:
        result = await conn.execute(text("""
            SELECT table_name,
                   (SELECT count(*) FROM information_schema.columns
                    WHERE table_schema = :schema AND table_name = t.table_name) as column_count
            FROM information_schema.tables t
            WHERE table_schema = :schema
            ORDER BY table_name
        """), {"schema": schema_name})

        tables = result.fetchall()

        return [
            {"name": row[0], "column_count": row[1]}
            for row in tables
        ]
