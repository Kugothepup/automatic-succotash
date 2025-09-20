"""Administrative API endpoints"""

from fastapi import APIRouter, HTTPException, Depends
from typing import Dict, Any, List, Optional
import structlog

from models.database import get_database
from utils.cache_client import get_cache_client

logger = structlog.get_logger()
router = APIRouter()

async def get_coordinator_for_campaign(campaign_id: str):
    """Get coordinator for admin operations"""
    from main import coordinators
    return coordinators.get(campaign_id)

@router.get("/admin/system/health")
async def get_system_health() -> Dict[str, Any]:
    """Get detailed system health information"""

    try:
        from main import coordinators, predictive_engines

        # Database health
        db = await get_database()
        db_health = True  # Would test actual connection

        # Cache health
        cache = await get_cache_client()
        cache_stats = await cache.get_stats()
        cache_health = cache_stats.get("connected", False)

        # Agent health across all campaigns
        agent_health = {}
        for campaign_id, coordinator in coordinators.items():
            try:
                system_status = await coordinator.get_system_status()
                agent_health[campaign_id] = system_status.get("agent_health", {})
            except Exception as e:
                agent_health[campaign_id] = {"error": str(e)}

        # Predictive engine health
        engine_health = {}
        for campaign_id, engine in predictive_engines.items():
            engine_health[campaign_id] = engine.get_prediction_stats()

        overall_status = "healthy"
        if not db_health or not cache_health:
            overall_status = "degraded"

        return {
            "overall_status": overall_status,
            "components": {
                "database": {"status": "healthy" if db_health else "unhealthy"},
                "cache": {"status": "healthy" if cache_health else "unhealthy", **cache_stats},
                "agents": agent_health,
                "predictive_engines": engine_health
            },
            "active_campaigns": len(coordinators),
            "total_engines": len(predictive_engines)
        }

    except Exception as e:
        logger.error("Failed to get system health", error=str(e))
        raise HTTPException(status_code=500, detail=f"Health check failed: {str(e)}")

@router.get("/admin/system/metrics")
async def get_system_metrics() -> Dict[str, Any]:
    """Get comprehensive system metrics"""

    try:
        from main import coordinators, predictive_engines

        metrics = {
            "system": {
                "active_campaigns": len(coordinators),
                "active_engines": len(predictive_engines)
            },
            "campaigns": {},
            "cache": {},
            "performance": {}
        }

        # Campaign-specific metrics
        for campaign_id, coordinator in coordinators.items():
            try:
                status = await coordinator.get_system_status()
                metrics["campaigns"][campaign_id] = {
                    "agent_health": status.get("agent_health", {}),
                    "performance": status.get("performance", {})
                }
            except Exception as e:
                metrics["campaigns"][campaign_id] = {"error": str(e)}

        # Cache metrics
        cache = await get_cache_client()
        metrics["cache"] = await cache.get_stats()

        return metrics

    except Exception as e:
        logger.error("Failed to get system metrics", error=str(e))
        raise HTTPException(status_code=500, detail=f"Failed to get metrics: {str(e)}")

@router.post("/admin/campaigns/{campaign_id}/agents/{agent_name}/reset")
async def admin_reset_agent(
    campaign_id: str,
    agent_name: str
) -> Dict[str, str]:
    """Administrative agent reset"""

    try:
        coordinator = await get_coordinator_for_campaign(campaign_id)
        if not coordinator:
            raise HTTPException(status_code=404, detail="Campaign coordinator not found")

        await coordinator.reset_agent(agent_name)

        logger.info("Admin reset agent",
                   campaign_id=campaign_id,
                   agent=agent_name)

        return {
            "message": f"Agent {agent_name} reset successfully",
            "campaign_id": campaign_id,
            "agent": agent_name
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to reset agent", error=str(e))
        raise HTTPException(status_code=500, detail=f"Failed to reset agent: {str(e)}")

@router.post("/admin/cache/clear")
async def clear_cache(
    campaign_id: Optional[str] = None
) -> Dict[str, str]:
    """Clear cache (optionally for specific campaign)"""

    try:
        cache = await get_cache_client()

        if campaign_id:
            # Clear cache for specific campaign
            pattern = f"*:{campaign_id}:*"
            cleared = await cache.invalidate_pattern(pattern)
            message = f"Cleared cache for campaign {campaign_id}"
        else:
            # Clear all cache
            await cache.clear()
            cleared = "all"
            message = "Cleared all cache"

        logger.info("Cache cleared", campaign_id=campaign_id, cleared=cleared)

        return {
            "message": message,
            "cleared": str(cleared)
        }

    except Exception as e:
        logger.error("Failed to clear cache", error=str(e))
        raise HTTPException(status_code=500, detail=f"Failed to clear cache: {str(e)}")

@router.get("/admin/campaigns/{campaign_id}/performance")
async def get_campaign_performance(
    campaign_id: str
) -> Dict[str, Any]:
    """Get detailed performance metrics for a campaign"""

    try:
        coordinator = await get_coordinator_for_campaign(campaign_id)
        if not coordinator:
            raise HTTPException(status_code=404, detail="Campaign coordinator not found")

        # Get comprehensive performance data
        system_status = await coordinator.get_system_status()

        # Get database metrics
        db = await get_database()
        # This would query performance_metrics table in a real implementation

        return {
            "campaign_id": campaign_id,
            "system_status": system_status,
            "agent_performance": system_status.get("agent_health", {}),
            "circuit_breakers": system_status.get("performance", {})
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to get campaign performance", error=str(e))
        raise HTTPException(status_code=500, detail=f"Failed to get performance data: {str(e)}")

@router.post("/admin/predictive-engine/{campaign_id}/start")
async def start_predictive_engine(
    campaign_id: str
) -> Dict[str, str]:
    """Start predictive engine for a campaign"""

    try:
        from main import predictive_engines, coordinators

        if campaign_id in predictive_engines:
            return {
                "message": "Predictive engine already running",
                "campaign_id": campaign_id
            }

        coordinator = coordinators.get(campaign_id)
        if not coordinator:
            raise HTTPException(status_code=404, detail="Campaign coordinator not found")

        # Create and start predictive engine
        from agents.predictive_engine import PredictiveEngine
        from utils import get_cache_client, get_llm_client

        cache_client = await get_cache_client()
        llm_client = await get_llm_client()

        engine = PredictiveEngine(coordinator.agents, cache_client, llm_client)
        await engine.start_background_processing()
        predictive_engines[campaign_id] = engine

        logger.info("Predictive engine started", campaign_id=campaign_id)

        return {
            "message": "Predictive engine started",
            "campaign_id": campaign_id
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to start predictive engine", error=str(e))
        raise HTTPException(status_code=500, detail=f"Failed to start engine: {str(e)}")

@router.post("/admin/predictive-engine/{campaign_id}/stop")
async def stop_predictive_engine(
    campaign_id: str
) -> Dict[str, str]:
    """Stop predictive engine for a campaign"""

    try:
        from main import predictive_engines

        engine = predictive_engines.get(campaign_id)
        if not engine:
            return {
                "message": "Predictive engine not running",
                "campaign_id": campaign_id
            }

        await engine.stop_background_processing()
        del predictive_engines[campaign_id]

        logger.info("Predictive engine stopped", campaign_id=campaign_id)

        return {
            "message": "Predictive engine stopped",
            "campaign_id": campaign_id
        }

    except Exception as e:
        logger.error("Failed to stop predictive engine", error=str(e))
        raise HTTPException(status_code=500, detail=f"Failed to stop engine: {str(e)}")

@router.get("/admin/database/cleanup")
async def cleanup_database(
    days: int = 30
) -> Dict[str, str]:
    """Clean up old database records"""

    try:
        db = await get_database()

        await db.cleanup_old_events(days=days)
        await db.cleanup_expired_cache()

        logger.info("Database cleanup completed", days=days)

        return {
            "message": f"Database cleanup completed for records older than {days} days",
            "days": days
        }

    except Exception as e:
        logger.error("Failed to cleanup database", error=str(e))
        raise HTTPException(status_code=500, detail=f"Database cleanup failed: {str(e)}")

@router.get("/admin/campaigns/{campaign_id}/logs")
async def get_campaign_logs(
    campaign_id: str,
    limit: int = 100,
    level: Optional[str] = None
) -> Dict[str, Any]:
    """Get logs for a specific campaign"""

    try:
        # In a real implementation, this would query structured logs
        # For now, return a placeholder response

        logs = [
            {
                "timestamp": "2024-01-01T00:00:00Z",
                "level": "INFO",
                "message": "Example log entry",
                "campaign_id": campaign_id
            }
        ]

        return {
            "logs": logs,
            "campaign_id": campaign_id,
            "count": len(logs),
            "limit": limit
        }

    except Exception as e:
        logger.error("Failed to get campaign logs", error=str(e))
        raise HTTPException(status_code=500, detail=f"Failed to get logs: {str(e)}")

@router.post("/admin/campaigns/{campaign_id}/invalidate-predictions")
async def invalidate_campaign_predictions(
    campaign_id: str
) -> Dict[str, str]:
    """Invalidate all cached predictions for a campaign"""

    try:
        from main import predictive_engines

        engine = predictive_engines.get(campaign_id)
        if engine:
            await engine.invalidate_predictions(campaign_id, {"manual_invalidation": True})

        # Also clear cache
        cache = await get_cache_client()
        pattern = f"prediction:{campaign_id}:*"
        cleared = await cache.invalidate_pattern(pattern)

        logger.info("Predictions invalidated", campaign_id=campaign_id, cleared=cleared)

        return {
            "message": "Predictions invalidated successfully",
            "campaign_id": campaign_id,
            "cleared_cache_entries": str(cleared)
        }

    except Exception as e:
        logger.error("Failed to invalidate predictions", error=str(e))
        raise HTTPException(status_code=500, detail=f"Failed to invalidate predictions: {str(e)}")

@router.get("/admin/alerts")
async def get_system_alerts() -> Dict[str, Any]:
    """Get current system alerts and warnings"""

    try:
        from main import coordinators

        all_alerts = []

        # Collect alerts from all coordinators
        for campaign_id, coordinator in coordinators.items():
            try:
                alerts = coordinator.performance_monitor.get_performance_alerts()
                for alert in alerts:
                    alert["campaign_id"] = campaign_id

                all_alerts.extend(alerts)
            except Exception as e:
                all_alerts.append({
                    "severity": "error",
                    "campaign_id": campaign_id,
                    "message": f"Failed to get alerts: {str(e)}"
                })

        # Sort by severity
        severity_order = {"critical": 0, "warning": 1, "error": 2, "info": 3}
        all_alerts.sort(key=lambda x: severity_order.get(x.get("severity", "info"), 3))

        return {
            "alerts": all_alerts,
            "total_alerts": len(all_alerts),
            "critical_count": len([a for a in all_alerts if a.get("severity") == "critical"]),
            "warning_count": len([a for a in all_alerts if a.get("severity") == "warning"])
        }

    except Exception as e:
        logger.error("Failed to get system alerts", error=str(e))
        raise HTTPException(status_code=500, detail=f"Failed to get alerts: {str(e)}")