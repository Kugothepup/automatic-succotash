#!/usr/bin/env python3
"""
DnD Multi-Agent LLM Dungeon Master - Main Application
High-performance, adaptive AI Dungeon Master system using streamlined multi-agent architecture
"""

import asyncio
import uvicorn
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Depends, BackgroundTasks, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
import structlog
from typing import Dict, List, Optional
import time

# Import our modules
from config import settings
from models import init_database, close_database, get_database
from utils import init_cache, close_cache, get_cache_client, get_llm_client, close_llm_client, setup_logging
from agents import AgentCoordinator
from agents.predictive_engine import PredictiveEngine
from agents.session_continuity import SessionContinuityManager

# Import API routers
from api.campaigns import router as campaigns_router
from api.sessions import router as sessions_router
from api.game import router as game_router
from api.admin import router as admin_router

# Setup logging
setup_logging()
logger = structlog.get_logger()

# Global coordinator instances
coordinators: Dict[str, AgentCoordinator] = {}
predictive_engines: Dict[str, PredictiveEngine] = {}
session_managers: Dict[str, SessionContinuityManager] = {}

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan management"""
    logger.info("Starting DnD Multi-Agent DM",
                version=settings.app_version,
                llm_provider=settings.llm_provider)

    # Initialize core services
    try:
        await init_database()
        await init_cache()

        # Test LLM connection
        llm_client = await get_llm_client()
        if not await llm_client.test_connection():
            logger.warning("LLM connection test failed")

        logger.info("Core services initialized successfully")

    except Exception as e:
        logger.error("Failed to initialize core services", error=str(e))
        raise

    yield

    # Cleanup on shutdown
    logger.info("Shutting down DnD Multi-Agent DM")

    # Stop predictive engines
    for engine in predictive_engines.values():
        await engine.stop_background_processing()

    # Close connections
    await close_llm_client()
    await close_cache()
    await close_database()

    logger.info("Shutdown complete")

# Create FastAPI app
app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="High-performance, adaptive AI Dungeon Master system",
    lifespan=lifespan
)

# Add middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Configure appropriately for production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_middleware(GZipMiddleware, minimum_size=1000)

# Request timing middleware
@app.middleware("http")
async def add_process_time_header(request: Request, call_next):
    start_time = time.time()
    response = await call_next(request)
    process_time = time.time() - start_time
    response.headers["X-Process-Time"] = str(process_time)
    return response

# Include API routers
app.include_router(campaigns_router, prefix="/api/v1", tags=["campaigns"])
app.include_router(sessions_router, prefix="/api/v1", tags=["sessions"])
app.include_router(game_router, prefix="/api/v1", tags=["game"])
app.include_router(admin_router, prefix="/api/v1", tags=["admin"])

# Dependency functions
async def get_coordinator(campaign_id: str) -> AgentCoordinator:
    """Get or create coordinator for campaign"""
    if campaign_id not in coordinators:
        db_client = await get_database()
        llm_client = await get_llm_client()
        cache_client = await get_cache_client()

        coordinator = AgentCoordinator(campaign_id, db_client, llm_client, cache_client)
        coordinators[campaign_id] = coordinator

        # Also create predictive engine and session manager
        if settings.enable_predictive_processing:
            engine = PredictiveEngine(coordinator.agents, cache_client, llm_client)
            await engine.start_background_processing()
            predictive_engines[campaign_id] = engine

        if settings.enable_session_continuity:
            session_manager = SessionContinuityManager(db_client, llm_client)
            session_managers[campaign_id] = session_manager

        logger.info("Coordinator created", campaign_id=campaign_id)

    return coordinators[campaign_id]

async def get_predictive_engine(campaign_id: str) -> Optional[PredictiveEngine]:
    """Get predictive engine for campaign"""
    return predictive_engines.get(campaign_id)

async def get_session_manager(campaign_id: str) -> Optional[SessionContinuityManager]:
    """Get session manager for campaign"""
    return session_managers.get(campaign_id)

# Root endpoints
@app.get("/")
async def root():
    """Root endpoint with basic info"""
    return {
        "name": settings.app_name,
        "version": settings.app_version,
        "status": "running",
        "llm_provider": settings.llm_provider
    }

@app.get("/health")
async def health_check():
    """Health check endpoint"""
    try:
        # Test database connection
        db_client = await get_database()
        db_connected = True

        # Test cache connection
        cache_client = await get_cache_client()
        cache_stats = await cache_client.get_stats()
        cache_connected = cache_stats.get("connected", False)

        # Test LLM connection
        llm_client = await get_llm_client()
        llm_available = await llm_client.test_connection()

        status = "healthy"
        if not db_connected or not cache_connected or not llm_available:
            status = "degraded"

        return {
            "status": status,
            "timestamp": time.time(),
            "version": settings.app_version,
            "database_connected": db_connected,
            "cache_connected": cache_connected,
            "llm_available": llm_available,
            "active_campaigns": len(coordinators),
            "cache_stats": cache_stats
        }

    except Exception as e:
        logger.error("Health check failed", error=str(e))
        return JSONResponse(
            status_code=503,
            content={
                "status": "unhealthy",
                "error": str(e),
                "timestamp": time.time()
            }
        )

@app.get("/metrics")
async def get_metrics():
    """Get system metrics"""
    try:
        metrics = {
            "active_campaigns": len(coordinators),
            "active_predictive_engines": len(predictive_engines),
            "predictive_engine_stats": {}
        }

        # Get predictive engine stats
        for campaign_id, engine in predictive_engines.items():
            metrics["predictive_engine_stats"][campaign_id] = engine.get_prediction_stats()

        # Get cache stats
        cache_client = await get_cache_client()
        metrics["cache_stats"] = await cache_client.get_stats()

        return metrics

    except Exception as e:
        logger.error("Failed to get metrics", error=str(e))
        return JSONResponse(
            status_code=500,
            content={"error": str(e)}
        )

# Error handlers
@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    """Handle HTTP exceptions"""
    logger.warning("HTTP exception",
                  path=request.url.path,
                  method=request.method,
                  status_code=exc.status_code,
                  detail=exc.detail)

    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": exc.detail,
            "status_code": exc.status_code,
            "path": request.url.path
        }
    )

@app.exception_handler(Exception)
async def general_exception_handler(request: Request, exc: Exception):
    """Handle general exceptions"""
    logger.error("Unhandled exception",
                path=request.url.path,
                method=request.method,
                error=str(exc))

    return JSONResponse(
        status_code=500,
        content={
            "error": "Internal server error",
            "message": str(exc) if settings.debug else "An unexpected error occurred"
        }
    )

# Cleanup function for coordinators
async def cleanup_inactive_coordinators():
    """Clean up coordinators for inactive campaigns"""
    # This could be called periodically to free up memory
    # Implementation would check last activity and remove old coordinators
    pass

if __name__ == "__main__":
    # Run the application
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8000,
        log_level=settings.log_level.lower(),
        reload=settings.debug,
        workers=1 if settings.debug else 4
    )