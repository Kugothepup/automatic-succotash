"""Campaign management API endpoints"""

from fastapi import APIRouter, HTTPException, Depends
from typing import List, Dict, Any, Optional
import structlog
from datetime import datetime

from models.schemas import Campaign, CreateCampaignRequest, UpdateCampaignRequest
from models.database import get_database

logger = structlog.get_logger()
router = APIRouter()

@router.post("/campaigns", response_model=Dict[str, str])
async def create_campaign(
    campaign_request: CreateCampaignRequest,
    db=Depends(get_database)
) -> Dict[str, str]:
    """Create a new campaign"""

    try:
        campaign_id = await db.create_campaign(
            campaign_request.name,
            campaign_request.settings or {}
        )

        logger.info("Campaign created", campaign_id=campaign_id, name=campaign_request.name)

        return {
            "campaign_id": campaign_id,
            "message": "Campaign created successfully"
        }

    except Exception as e:
        logger.error("Failed to create campaign", error=str(e))
        raise HTTPException(status_code=500, detail=f"Failed to create campaign: {str(e)}")

@router.get("/campaigns")
async def list_campaigns(
    limit: int = 10,
    offset: int = 0,
    db=Depends(get_database)
) -> Dict[str, Any]:
    """List all campaigns"""

    try:
        # This would be a proper database query in a real implementation
        # For now, returning a simple response
        campaigns = []

        return {
            "campaigns": campaigns,
            "total": len(campaigns),
            "limit": limit,
            "offset": offset
        }

    except Exception as e:
        logger.error("Failed to list campaigns", error=str(e))
        raise HTTPException(status_code=500, detail=f"Failed to list campaigns: {str(e)}")

@router.get("/campaigns/{campaign_id}")
async def get_campaign(
    campaign_id: str,
    db=Depends(get_database)
) -> Dict[str, Any]:
    """Get campaign details"""

    try:
        campaign = await db.get_campaign(campaign_id)

        if not campaign:
            raise HTTPException(status_code=404, detail="Campaign not found")

        return {
            "campaign": campaign
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to get campaign", error=str(e), campaign_id=campaign_id)
        raise HTTPException(status_code=500, detail=f"Failed to get campaign: {str(e)}")

@router.put("/campaigns/{campaign_id}")
async def update_campaign(
    campaign_id: str,
    update_request: UpdateCampaignRequest,
    db=Depends(get_database)
) -> Dict[str, str]:
    """Update campaign details"""

    try:
        # Check if campaign exists
        campaign = await db.get_campaign(campaign_id)
        if not campaign:
            raise HTTPException(status_code=404, detail="Campaign not found")

        # Build update data
        update_data = {}
        if update_request.name:
            update_data["name"] = update_request.name
        if update_request.settings:
            update_data["settings"] = update_request.settings

        if update_data:
            await db.update_campaign_state(campaign_id, update_data)

        logger.info("Campaign updated", campaign_id=campaign_id, updates=list(update_data.keys()))

        return {
            "message": "Campaign updated successfully",
            "campaign_id": campaign_id
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to update campaign", error=str(e), campaign_id=campaign_id)
        raise HTTPException(status_code=500, detail=f"Failed to update campaign: {str(e)}")

@router.delete("/campaigns/{campaign_id}")
async def delete_campaign(
    campaign_id: str,
    db=Depends(get_database)
) -> Dict[str, str]:
    """Delete a campaign"""

    try:
        # Check if campaign exists
        campaign = await db.get_campaign(campaign_id)
        if not campaign:
            raise HTTPException(status_code=404, detail="Campaign not found")

        # In a real implementation, this would cascade delete all related data
        # For now, just return success
        logger.info("Campaign deleted", campaign_id=campaign_id)

        return {
            "message": "Campaign deleted successfully",
            "campaign_id": campaign_id
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to delete campaign", error=str(e), campaign_id=campaign_id)
        raise HTTPException(status_code=500, detail=f"Failed to delete campaign: {str(e)}")

@router.get("/campaigns/{campaign_id}/events")
async def get_campaign_events(
    campaign_id: str,
    limit: int = 20,
    event_type: Optional[str] = None,
    db=Depends(get_database)
) -> Dict[str, Any]:
    """Get campaign events/history"""

    try:
        # Get recent events
        if event_type:
            events = await db.get_recent_events(campaign_id, limit=limit, event_types=[event_type])
        else:
            events = await db.get_recent_events(campaign_id, limit=limit)

        return {
            "events": events,
            "campaign_id": campaign_id,
            "count": len(events),
            "limit": limit
        }

    except Exception as e:
        logger.error("Failed to get campaign events", error=str(e), campaign_id=campaign_id)
        raise HTTPException(status_code=500, detail=f"Failed to get events: {str(e)}")

@router.get("/campaigns/{campaign_id}/characters")
async def get_campaign_characters(
    campaign_id: str,
    character_type: Optional[str] = None,
    location: Optional[str] = None,
    db=Depends(get_database)
) -> Dict[str, Any]:
    """Get characters in campaign"""

    try:
        if location:
            characters = await db.get_characters_in_location(campaign_id, location)
        else:
            # This would be a more complex query in a real implementation
            characters = []

        # Filter by character type if specified
        if character_type:
            characters = [c for c in characters if c.get("character_type") == character_type]

        return {
            "characters": characters,
            "campaign_id": campaign_id,
            "count": len(characters),
            "filters": {
                "character_type": character_type,
                "location": location
            }
        }

    except Exception as e:
        logger.error("Failed to get campaign characters", error=str(e), campaign_id=campaign_id)
        raise HTTPException(status_code=500, detail=f"Failed to get characters: {str(e)}")

@router.post("/campaigns/{campaign_id}/characters")
async def create_character(
    campaign_id: str,
    character_data: Dict[str, Any],
    db=Depends(get_database)
) -> Dict[str, str]:
    """Create a new character in the campaign"""

    try:
        # Validate campaign exists
        campaign = await db.get_campaign(campaign_id)
        if not campaign:
            raise HTTPException(status_code=404, detail="Campaign not found")

        character_id = await db.create_character(campaign_id, character_data)

        logger.info("Character created",
                   campaign_id=campaign_id,
                   character_id=character_id,
                   name=character_data.get("name", "Unknown"))

        return {
            "character_id": character_id,
            "message": "Character created successfully"
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to create character", error=str(e), campaign_id=campaign_id)
        raise HTTPException(status_code=500, detail=f"Failed to create character: {str(e)}")

@router.get("/campaigns/{campaign_id}/story-elements")
async def get_story_elements(
    campaign_id: str,
    resolved: Optional[bool] = None,
    db=Depends(get_database)
) -> Dict[str, Any]:
    """Get story elements for campaign"""

    try:
        if resolved is False:
            elements = await db.get_unresolved_elements(campaign_id)
        else:
            # This would get all elements with filtering in a real implementation
            elements = await db.get_unresolved_elements(campaign_id)

        return {
            "story_elements": elements,
            "campaign_id": campaign_id,
            "count": len(elements)
        }

    except Exception as e:
        logger.error("Failed to get story elements", error=str(e), campaign_id=campaign_id)
        raise HTTPException(status_code=500, detail=f"Failed to get story elements: {str(e)}")

@router.post("/campaigns/{campaign_id}/story-elements")
async def add_story_element(
    campaign_id: str,
    element_data: Dict[str, Any],
    db=Depends(get_database)
) -> Dict[str, str]:
    """Add a new story element to track"""

    try:
        element_id = await db.add_story_element(
            campaign_id,
            element_data.get("type", "mystery"),
            element_data.get("description", ""),
            element_data.get("importance", 0.5)
        )

        logger.info("Story element added",
                   campaign_id=campaign_id,
                   element_id=element_id,
                   type=element_data.get("type"))

        return {
            "element_id": element_id,
            "message": "Story element added successfully"
        }

    except Exception as e:
        logger.error("Failed to add story element", error=str(e), campaign_id=campaign_id)
        raise HTTPException(status_code=500, detail=f"Failed to add story element: {str(e)}")

@router.put("/campaigns/{campaign_id}/story-elements/{element_id}/resolve")
async def resolve_story_element(
    campaign_id: str,
    element_id: str,
    db=Depends(get_database)
) -> Dict[str, str]:
    """Mark a story element as resolved"""

    try:
        await db.resolve_story_element(element_id)

        logger.info("Story element resolved",
                   campaign_id=campaign_id,
                   element_id=element_id)

        return {
            "message": "Story element marked as resolved",
            "element_id": element_id
        }

    except Exception as e:
        logger.error("Failed to resolve story element", error=str(e), element_id=element_id)
        raise HTTPException(status_code=500, detail=f"Failed to resolve story element: {str(e)}")

@router.get("/campaigns/{campaign_id}/search")
async def search_campaign(
    campaign_id: str,
    query: str,
    limit: int = 10,
    db=Depends(get_database)
) -> Dict[str, Any]:
    """Search campaign events and content"""

    try:
        results = await db.search_events(campaign_id, query, limit)

        return {
            "results": results,
            "query": query,
            "campaign_id": campaign_id,
            "count": len(results)
        }

    except Exception as e:
        logger.error("Failed to search campaign", error=str(e), campaign_id=campaign_id)
        raise HTTPException(status_code=500, detail=f"Failed to search: {str(e)}")