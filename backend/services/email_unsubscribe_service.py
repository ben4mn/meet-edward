"""
Email unsubscribe service for Edward.

Handles EMLX parsing for List-Unsubscribe headers, one-click unsubscribe
execution, and recommendation queue management.
"""

import asyncio
import re
import subprocess
import uuid
from typing import Optional

import httpx
from sqlalchemy import select, update, func

from services.database import (
    async_session,
    EmailActionModel,
    EmailUnsubQueueModel,
)


async def execute_one_click_unsubscribe(url: str) -> dict:
    """Execute RFC 8058 one-click unsubscribe (POST)."""
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                url,
                data="List-Unsubscribe=One-Click-Unsubscribe",
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            return {
                "success": response.status_code in (200, 202, 204),
                "status_code": response.status_code,
                "method": "one_click",
            }
    except Exception as e:
        return {"success": False, "error": str(e), "method": "one_click"}


async def execute_http_unsubscribe(url: str) -> dict:
    """Execute HTTP GET unsubscribe."""
    try:
        async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
            response = await client.get(url)
            return {
                "success": response.status_code in (200, 202, 204),
                "status_code": response.status_code,
                "method": "http_get",
            }
    except Exception as e:
        return {"success": False, "error": str(e), "method": "http_get"}


async def execute_mailto_unsubscribe(mailto: str) -> dict:
    """Execute mailto unsubscribe via AppleScript."""
    # Parse mailto for address and optional subject
    addr = mailto.split("?")[0]
    subject = "Unsubscribe"
    if "subject=" in mailto:
        match = re.search(r"subject=([^&]+)", mailto)
        if match:
            subject = match.group(1)

    script = f'''
    tell application "Mail"
        set newMessage to make new outgoing message with properties {{subject:"{subject}", content:"Unsubscribe", visible:false}}
        tell newMessage
            make new to recipient at end of to recipients with properties {{address:"{addr}"}}
        end tell
        send newMessage
    end tell
    '''
    try:
        result = await asyncio.to_thread(
            subprocess.run,
            ["osascript", "-e", script],
            capture_output=True, text=True, timeout=15,
        )
        if result.returncode != 0:
            return {"success": False, "error": result.stderr.strip(), "method": "mailto"}
        return {"success": True, "method": "mailto"}
    except Exception as e:
        return {"success": False, "error": str(e), "method": "mailto"}


async def execute_unsubscribe(queue_id: str) -> dict:
    """Execute an approved unsubscribe from the queue."""
    async with async_session() as session:
        result = await session.execute(
            select(EmailUnsubQueueModel).where(EmailUnsubQueueModel.id == queue_id)
        )
        item = result.scalar_one_or_none()
        if not item:
            return {"success": False, "error": "Queue item not found"}

        if item.status not in ("approved", "recommended"):
            return {"success": False, "error": f"Item status is '{item.status}', expected 'approved'"}

        # Mark as executing
        item.status = "executing"
        await session.commit()

    # Route to method
    exec_result = {"success": False, "error": "No unsubscribe method available"}

    if item.unsubscribe_method == "one_click" and item.unsubscribe_url:
        exec_result = await execute_one_click_unsubscribe(item.unsubscribe_url)
    elif item.unsubscribe_method == "http_get" and item.unsubscribe_url:
        exec_result = await execute_http_unsubscribe(item.unsubscribe_url)
    elif item.unsubscribe_method == "mailto" and item.unsubscribe_mailto:
        exec_result = await execute_mailto_unsubscribe(item.unsubscribe_mailto)

    # Update queue status
    async with async_session() as session:
        new_status = "completed" if exec_result.get("success") else "failed"
        await session.execute(
            update(EmailUnsubQueueModel)
            .where(EmailUnsubQueueModel.id == queue_id)
            .values(
                status=new_status,
                error=exec_result.get("error"),
                updated_at=func.now(),
            )
        )

        # Log to email_actions audit trail
        action = EmailActionModel(
            id=str(uuid.uuid4()),
            sender=item.sender_address,
            sender_domain=item.sender_domain,
            subject=item.subject_sample,
            action="unsubscribe",
            action_source="auto",
            status=new_status,
            error=exec_result.get("error"),
            conversation_id=item.approval_conversation_id,
        )
        session.add(action)
        await session.commit()

    exec_result["queue_id"] = queue_id
    exec_result["sender_domain"] = item.sender_domain
    return exec_result


async def get_recommendations(status: Optional[str] = None) -> list[dict]:
    """Get unsubscribe recommendations from the queue."""
    async with async_session() as session:
        query = select(EmailUnsubQueueModel).order_by(
            EmailUnsubQueueModel.email_count.desc()
        )
        if status:
            query = query.where(EmailUnsubQueueModel.status == status)
        result = await session.execute(query)
        rows = result.scalars().all()
        return [
            {
                "id": r.id,
                "sender_domain": r.sender_domain,
                "sender_address": r.sender_address,
                "subject_sample": r.subject_sample,
                "email_count": r.email_count,
                "unsubscribe_method": r.unsubscribe_method,
                "status": r.status,
                "error": r.error,
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "updated_at": r.updated_at.isoformat() if r.updated_at else None,
            }
            for r in rows
        ]


async def approve_unsubscribe(queue_id: str, conversation_id: Optional[str] = None) -> dict:
    """Approve and execute an unsubscribe recommendation."""
    async with async_session() as session:
        result = await session.execute(
            select(EmailUnsubQueueModel).where(EmailUnsubQueueModel.id == queue_id)
        )
        item = result.scalar_one_or_none()
        if not item:
            return {"success": False, "error": "Queue item not found"}
        if item.status not in ("recommended",):
            return {"success": False, "error": f"Cannot approve item with status '{item.status}'"}

        item.status = "approved"
        item.approval_conversation_id = conversation_id
        await session.commit()

    # Execute the unsubscribe
    return await execute_unsubscribe(queue_id)


async def skip_unsubscribe(queue_id: str) -> dict:
    """Skip/dismiss an unsubscribe recommendation."""
    async with async_session() as session:
        result = await session.execute(
            select(EmailUnsubQueueModel).where(EmailUnsubQueueModel.id == queue_id)
        )
        item = result.scalar_one_or_none()
        if not item:
            return {"success": False, "error": "Queue item not found"}

        item.status = "skipped"
        await session.commit()
        return {"success": True, "sender_domain": item.sender_domain}
