"""Session management API endpoints"""

from fastapi import APIRouter, HTTPException, Depends
from typing import Dict, Any, Optional, List
import structlog
from datetime import datetime

from models.schemas import Session, StartSessionRequest, EndSessionRequest
from models.database import get_database

logger = structlog.get_logger()
router = APIRouter()

async def get_session_manager_dep(campaign_id: str):
    """Dependency to get session manager"""
    from main import get_session_manager
    return await get_session_manager(campaign_id)

@router.post("/campaigns/{campaign_id}/sessions/start")
async def start_session(
    campaign_id: str,
    session_request: StartSessionRequest = None,
    db=Depends(get_database),
    session_manager=Depends(get_session_manager_dep)
) -> Dict[str, Any]:
    """Start a new game session"""

    try:
        # Check if campaign exists
        campaign = await db.get_campaign(campaign_id)
        if not campaign:
            raise HTTPException(status_code=404, detail="Campaign not found")

        # Create new session
        session_id = await db.create_session(campaign_id)

        # Generate session recap if session manager is available
        recap = None
        if session_manager:
            try:
                recap = await session_manager.generate_session_recap(campaign_id)
            except Exception as e:
                logger.warning("Failed to generate session recap", error=str(e))

        logger.info("Session started", campaign_id=campaign_id, session_id=session_id)

        response = {
            "session_id": session_id,
            "campaign_id": campaign_id,
            "started_at": datetime.now().isoformat(),
            "message": "Session started successfully"
        }

        if recap:
            response["recap"] = recap

        return response

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to start session", error=str(e), campaign_id=campaign_id)
        raise HTTPException(status_code=500, detail=f"Failed to start session: {str(e)}")

@router.post("/campaigns/{campaign_id}/sessions/{session_id}/end")
async def end_session(
    campaign_id: str,
    session_id: str,
    end_request: EndSessionRequest = None,
    db=Depends(get_database),
    session_manager=Depends(get_session_manager_dep)
) -> Dict[str, Any]:
    """End a game session"""

    try:
        # Use session manager if available for comprehensive ending
        if session_manager:
            summary_data = await session_manager.end_session_with_summary(
                campaign_id,
                session_id,
                end_request.recap if end_request else None
            )

            logger.info("Session ended with summary",
                       campaign_id=campaign_id,
                       session_id=session_id,
                       key_events=len(summary_data.get("key_events", [])))

            return {
                "session_id": session_id,
                "campaign_id": campaign_id,
                "ended_at": datetime.now().isoformat(),
                "message": "Session ended successfully",
                **summary_data
            }
        else:
            # Simple session ending
            await db.end_session(
                session_id,
                recap=end_request.recap if end_request else None,
                key_events=end_request.key_events if end_request else None,
                cliffhanger=end_request.cliffhanger if end_request else None
            )

            logger.info("Session ended", campaign_id=campaign_id, session_id=session_id)

            return {
                "session_id": session_id,
                "campaign_id": campaign_id,
                "ended_at": datetime.now().isoformat(),
                "message": "Session ended successfully"
            }

    except Exception as e:
        logger.error("Failed to end session", error=str(e), session_id=session_id)
        raise HTTPException(status_code=500, detail=f"Failed to end session: {str(e)}")

@router.get("/campaigns/{campaign_id}/sessions")
async def list_sessions(
    campaign_id: str,
    limit: int = 10,
    offset: int = 0,
    db=Depends(get_database)
) -> Dict[str, Any]:
    """List sessions for a campaign"""

    try:
        # This would be a proper database query in a real implementation
        sessions = []

        return {
            "sessions": sessions,
            "campaign_id": campaign_id,
            "total": len(sessions),
            "limit": limit,
            "offset": offset
        }

    except Exception as e:
        logger.error("Failed to list sessions", error=str(e), campaign_id=campaign_id)
        raise HTTPException(status_code=500, detail=f"Failed to list sessions: {str(e)}")

@router.get("/campaigns/{campaign_id}/sessions/{session_id}")
async def get_session(
    campaign_id: str,
    session_id: str,
    db=Depends(get_database)
) -> Dict[str, Any]:
    """Get session details"""

    try:
        # This would get session from database
        session = {"id": session_id, "campaign_id": campaign_id}

        if not session:
            raise HTTPException(status_code=404, detail="Session not found")

        return {
            "session": session
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to get session", error=str(e), session_id=session_id)
        raise HTTPException(status_code=500, detail=f"Failed to get session: {str(e)}")

@router.get("/campaigns/{campaign_id}/sessions/current")
async def get_current_session(
    campaign_id: str,
    db=Depends(get_database)
) -> Dict[str, Any]:
    """Get the current active session for a campaign"""

    try:
        # Get the most recent session that hasn't ended
        last_session = await db.get_last_session(campaign_id)

        if not last_session:
            return {
                "current_session": None,
                "campaign_id": campaign_id,
                "message": "No active session"
            }

        # Check if session is still active (not ended)
        if last_session.get("ended_at"):
            return {
                "current_session": None,
                "campaign_id": campaign_id,
                "message": "No active session",
                "last_session": last_session
            }

        return {
            "current_session": last_session,
            "campaign_id": campaign_id
        }

    except Exception as e:
        logger.error("Failed to get current session", error=str(e), campaign_id=campaign_id)
        raise HTTPException(status_code=500, detail=f"Failed to get current session: {str(e)}")

@router.get("/campaigns/{campaign_id}/sessions/{session_id}/events")
async def get_session_events(
    campaign_id: str,
    session_id: str,
    limit: int = 50,
    event_type: Optional[str] = None,
    db=Depends(get_database)
) -> Dict[str, Any]:
    """Get events from a specific session"""

    try:
        # Get events filtered by session ID
        if event_type:
            events = await db.get_recent_events(
                campaign_id,
                limit=limit,
                event_types=[event_type]
            )
        else:
            events = await db.get_recent_events(campaign_id, limit=limit)

        # Filter events by session ID
        session_events = [e for e in events if e.get("session_id") == session_id]

        return {
            "events": session_events,
            "session_id": session_id,
            "campaign_id": campaign_id,
            "count": len(session_events),
            "limit": limit
        }

    except Exception as e:
        logger.error("Failed to get session events", error=str(e), session_id=session_id)
        raise HTTPException(status_code=500, detail=f"Failed to get session events: {str(e)}")

@router.get("/campaigns/{campaign_id}/sessions/{session_id}/summary")
async def get_session_summary(
    campaign_id: str,
    session_id: str,
    db=Depends(get_database),
    session_manager=Depends(get_session_manager_dep)
) -> Dict[str, Any]:
    """Get session summary and statistics"""

    try:
        # Get session data
        session = {"id": session_id}  # Would be from database

        if not session:
            raise HTTPException(status_code=404, detail="Session not found")

        # Get session events for analysis
        events = await db.get_recent_events(campaign_id, limit=100)
        session_events = [e for e in events if e.get("session_id") == session_id]

        # Calculate basic statistics
        player_actions = [e for e in session_events if e.get("event_type") == "player_action"]

        summary = {
            "session_id": session_id,
            "campaign_id": campaign_id,
            "total_events": len(session_events),
            "player_actions": len(player_actions),
            "session_data": session
        }

        # Add detailed summary if session manager is available
        if session_manager:
            try:
                stats = await session_manager.get_session_stats(campaign_id)
                summary["session_stats"] = stats
            except Exception as e:
                logger.warning("Failed to get session stats", error=str(e))

        return summary

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to get session summary", error=str(e), session_id=session_id)
        raise HTTPException(status_code=500, detail=f"Failed to get session summary: {str(e)}")

@router.post("/campaigns/{campaign_id}/sessions/{session_id}/cliffhanger")
async def suggest_cliffhanger(
    campaign_id: str,
    session_id: str,
    session_manager=Depends(get_session_manager_dep)
) -> Dict[str, Any]:
    """Generate cliffhanger suggestion for session end"""

    if not session_manager:
        raise HTTPException(status_code=503, detail="Session continuity not available")

    try:
        cliffhanger = await session_manager.suggest_cliffhanger(campaign_id, session_id)

        return {
            "cliffhanger": cliffhanger,
            "session_id": session_id,
            "campaign_id": campaign_id
        }

    except Exception as e:
        logger.error("Failed to suggest cliffhanger", error=str(e), session_id=session_id)
        raise HTTPException(status_code=500, detail=f"Failed to suggest cliffhanger: {str(e)}")

@router.put("/campaigns/{campaign_id}/sessions/{session_id}/key-events")
async def update_key_events(
    campaign_id: str,
    session_id: str,
    key_events: List[Dict[str, Any]],
    db=Depends(get_database)
) -> Dict[str, str]:
    """Update key events for a session"""

    try:
        await db.end_session(session_id, key_events=key_events)

        logger.info("Key events updated",
                   session_id=session_id,
                   events_count=len(key_events))

        return {
            "message": "Key events updated successfully",
            "session_id": session_id,
            "events_count": len(key_events)
        }

    except Exception as e:
        logger.error("Failed to update key events", error=str(e), session_id=session_id)
        raise HTTPException(status_code=500, detail=f"Failed to update key events: {str(e)}")

@router.get("/campaigns/{campaign_id}/sessions/stats")
async def get_campaign_session_stats(
    campaign_id: str,
    db=Depends(get_database),
    session_manager=Depends(get_session_manager_dep)
) -> Dict[str, Any]:
    """Get session statistics for entire campaign"""

    try:
        stats = {
            "campaign_id": campaign_id,
            "total_sessions": 0,
            "avg_session_length": 0,
            "total_playtime": 0
        }

        # Add detailed stats if session manager is available
        if session_manager:
            try:
                detailed_stats = await session_manager.get_session_stats(campaign_id)
                stats.update(detailed_stats)
            except Exception as e:
                logger.warning("Failed to get detailed session stats", error=str(e))

        return stats

    except Exception as e:
        logger.error("Failed to get campaign session stats", error=str(e), campaign_id=campaign_id)
        raise HTTPException(status_code=500, detail=f"Failed to get session stats: {str(e)}")