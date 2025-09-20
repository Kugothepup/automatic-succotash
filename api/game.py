"""Main game interaction API endpoints"""

from fastapi import APIRouter, HTTPException, Depends, BackgroundTasks
from typing import Dict, Any, Optional, List
import structlog
from datetime import datetime

from models.schemas import PlayerAction, GameResponse, AgentResponse
from models.database import get_database
from agents.coordinator import AgentCoordinator
from agents.predictive_engine import PredictiveEngine
from agents.session_continuity import SessionContinuityManager

logger = structlog.get_logger()
router = APIRouter()

# These would be dependency injected in a real application
async def get_coordinator_dep(campaign_id: str):
    """Dependency to get coordinator - simplified for this example"""
    from main import get_coordinator
    return await get_coordinator(campaign_id)

async def get_predictive_engine_dep(campaign_id: str):
    """Dependency to get predictive engine"""
    from main import get_predictive_engine
    return await get_predictive_engine(campaign_id)

async def get_session_manager_dep(campaign_id: str):
    """Dependency to get session manager"""
    from main import get_session_manager
    return await get_session_manager(campaign_id)

@router.post("/campaigns/{campaign_id}/action")
async def process_player_action(
    campaign_id: str,
    action: PlayerAction,
    background_tasks: BackgroundTasks,
    coordinator: AgentCoordinator = Depends(get_coordinator_dep),
    predictive_engine: PredictiveEngine = Depends(get_predictive_engine_dep),
    session_manager: SessionContinuityManager = Depends(get_session_manager_dep)
) -> GameResponse:
    """Process a player action and return game master response"""

    try:
        logger.info("Processing player action",
                   campaign_id=campaign_id,
                   action=action.action[:50] + "..." if len(action.action) > 50 else action.action)

        # Check for confusion and provide context if needed
        if session_manager:
            is_confused = await session_manager.detect_confusion(
                action.action, action.context, campaign_id
            )

            if is_confused:
                context_reminder = await session_manager.provide_context_reminder(campaign_id)
                return GameResponse(
                    response=context_reminder,
                    session_id=action.session_id or "default",
                    processing_time=0.1,
                    metadata={"context_reminder": True}
                )

        # Check for precomputed response
        precomputed = None
        if predictive_engine:
            precomputed = await predictive_engine.get_precomputed_response(
                action.action, action.context, campaign_id
            )

        if precomputed:
            # Use precomputed response but still track the action
            response_text = await coordinator._synthesize_response(
                precomputed, action.action, action.context, {"action_type": "general"}
            )

            background_tasks.add_task(
                _track_action_async,
                campaign_id, action.action, response_text, action.context, action.session_id
            )

            return GameResponse(
                response=response_text,
                session_id=action.session_id or "default",
                processing_time=0.05,  # Very fast with precomputed
                metadata={"precomputed": True}
            )

        # Process action through coordinator
        response_text = await coordinator.process_player_action(
            action.action,
            action.context,
            action.session_id
        )

        # Start predictive processing in background
        if predictive_engine:
            background_tasks.add_task(
                predictive_engine.precompute_next,
                action.action,
                action.context,
                campaign_id
            )

        # Track session key events
        if session_manager and action.session_id:
            background_tasks.add_task(
                session_manager.track_session_key_events,
                campaign_id,
                action.session_id,
                action.action,
                response_text,
                action.context
            )

        return GameResponse(
            response=response_text,
            session_id=action.session_id or "default",
            processing_time=1.5,  # Actual processing time would be measured
            metadata={"agents_used": list(coordinator.agents.keys())}
        )

    except Exception as e:
        logger.error("Failed to process action", error=str(e), campaign_id=campaign_id)
        raise HTTPException(status_code=500, detail=f"Failed to process action: {str(e)}")

async def _track_action_async(campaign_id: str, action: str, response: str,
                             context: Dict, session_id: Optional[str]):
    """Background task to track action"""
    try:
        db = await get_database()
        await db.log_event(
            campaign_id,
            "player_action",
            {
                "action": action,
                "response": response,
                "context": context
            },
            session_id=session_id
        )
    except Exception as e:
        logger.error("Failed to track action", error=str(e))

@router.get("/campaigns/{campaign_id}/suggestions")
async def get_action_suggestions(
    campaign_id: str,
    location: Optional[str] = None,
    combat_active: bool = False,
    coordinator: AgentCoordinator = Depends(get_coordinator_dep)
) -> Dict[str, List[str]]:
    """Get suggested actions for the player"""

    try:
        context = {
            "location": location,
            "combat_active": combat_active
        }

        suggestions = await coordinator.get_suggestions(context)

        return {
            "suggestions": suggestions,
            "context": context
        }

    except Exception as e:
        logger.error("Failed to get suggestions", error=str(e))
        raise HTTPException(status_code=500, detail=f"Failed to get suggestions: {str(e)}")

@router.get("/campaigns/{campaign_id}/status")
async def get_campaign_status(
    campaign_id: str,
    coordinator: AgentCoordinator = Depends(get_coordinator_dep)
) -> Dict[str, Any]:
    """Get campaign and system status"""

    try:
        # Get system status
        system_status = await coordinator.get_system_status()

        # Get campaign data
        db = await get_database()
        campaign = await db.get_campaign(campaign_id)

        if not campaign:
            raise HTTPException(status_code=404, detail="Campaign not found")

        return {
            "campaign": {
                "id": campaign_id,
                "name": campaign.get("name"),
                "current_state": campaign.get("current_state", {}),
                "story_state": campaign.get("story_state", {}),
                "last_activity": campaign.get("last_activity")
            },
            "system_status": system_status
        }

    except Exception as e:
        logger.error("Failed to get campaign status", error=str(e))
        raise HTTPException(status_code=500, detail=f"Failed to get status: {str(e)}")

@router.post("/campaigns/{campaign_id}/context-reminder")
async def get_context_reminder(
    campaign_id: str,
    query: Optional[str] = None,
    session_manager: SessionContinuityManager = Depends(get_session_manager_dep)
) -> Dict[str, str]:
    """Get context reminder for confused players"""

    if not session_manager:
        raise HTTPException(status_code=503, detail="Session continuity not available")

    try:
        reminder = await session_manager.provide_context_reminder(campaign_id, query)

        return {
            "reminder": reminder,
            "query": query
        }

    except Exception as e:
        logger.error("Failed to provide context reminder", error=str(e))
        raise HTTPException(status_code=500, detail=f"Failed to provide reminder: {str(e)}")

@router.get("/campaigns/{campaign_id}/recap")
async def get_session_recap(
    campaign_id: str,
    session_id: Optional[str] = None,
    session_manager: SessionContinuityManager = Depends(get_session_manager_dep)
) -> Dict[str, str]:
    """Get session recap"""

    if not session_manager:
        raise HTTPException(status_code=503, detail="Session continuity not available")

    try:
        recap = await session_manager.generate_session_recap(campaign_id, session_id)

        return {
            "recap": recap,
            "campaign_id": campaign_id,
            "session_id": session_id
        }

    except Exception as e:
        logger.error("Failed to generate recap", error=str(e))
        raise HTTPException(status_code=500, detail=f"Failed to generate recap: {str(e)}")

@router.post("/campaigns/{campaign_id}/agents/{agent_name}/reset")
async def reset_agent(
    campaign_id: str,
    agent_name: str,
    coordinator: AgentCoordinator = Depends(get_coordinator_dep)
) -> Dict[str, str]:
    """Reset a specific agent"""

    try:
        await coordinator.reset_agent(agent_name)

        return {
            "message": f"Agent {agent_name} reset successfully",
            "agent": agent_name,
            "campaign_id": campaign_id
        }

    except Exception as e:
        logger.error("Failed to reset agent", error=str(e), agent=agent_name)
        raise HTTPException(status_code=500, detail=f"Failed to reset agent: {str(e)}")

@router.get("/campaigns/{campaign_id}/agents/health")
async def get_agents_health(
    campaign_id: str,
    coordinator: AgentCoordinator = Depends(get_coordinator_dep)
) -> Dict[str, Any]:
    """Get health status of all agents"""

    try:
        system_status = await coordinator.get_system_status()

        return {
            "agent_health": system_status.get("agent_health", {}),
            "overall_status": system_status.get("performance", {}).get("system_status", "unknown"),
            "campaign_id": campaign_id
        }

    except Exception as e:
        logger.error("Failed to get agent health", error=str(e))
        raise HTTPException(status_code=500, detail=f"Failed to get agent health: {str(e)}")

@router.post("/campaigns/{campaign_id}/combat/start")
async def start_combat(
    campaign_id: str,
    participants: List[str],
    coordinator: AgentCoordinator = Depends(get_coordinator_dep)
) -> Dict[str, Any]:
    """Start combat encounter"""

    try:
        # Start combat in rules agent
        rules_agent = coordinator.agents.get("rules")
        if rules_agent:
            await rules_agent.start_combat(participants)

        # Start combat in character agent
        character_agent = coordinator.agents.get("character")
        if character_agent:
            await character_agent.start_combat(participants)

        return {
            "message": "Combat started",
            "participants": participants,
            "campaign_id": campaign_id
        }

    except Exception as e:
        logger.error("Failed to start combat", error=str(e))
        raise HTTPException(status_code=500, detail=f"Failed to start combat: {str(e)}")

@router.post("/campaigns/{campaign_id}/combat/end")
async def end_combat(
    campaign_id: str,
    coordinator: AgentCoordinator = Depends(get_coordinator_dep)
) -> Dict[str, str]:
    """End combat encounter"""

    try:
        # End combat in rules agent
        rules_agent = coordinator.agents.get("rules")
        if rules_agent:
            await rules_agent.end_combat()

        # End combat in character agent
        character_agent = coordinator.agents.get("character")
        if character_agent:
            await character_agent.end_combat()

        return {
            "message": "Combat ended",
            "campaign_id": campaign_id
        }

    except Exception as e:
        logger.error("Failed to end combat", error=str(e))
        raise HTTPException(status_code=500, detail=f"Failed to end combat: {str(e)}")

@router.get("/campaigns/{campaign_id}/combat/status")
async def get_combat_status(
    campaign_id: str,
    coordinator: AgentCoordinator = Depends(get_coordinator_dep)
) -> Dict[str, Any]:
    """Get current combat status"""

    try:
        rules_agent = coordinator.agents.get("rules")
        if not rules_agent:
            return {"combat_active": False}

        status = rules_agent.get_combat_status()

        return {
            "combat_status": status,
            "campaign_id": campaign_id
        }

    except Exception as e:
        logger.error("Failed to get combat status", error=str(e))
        raise HTTPException(status_code=500, detail=f"Failed to get combat status: {str(e)}")