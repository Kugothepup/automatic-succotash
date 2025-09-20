import time
from contextlib import contextmanager
from typing import Dict, Any, List, Optional
import asyncio
import structlog
from datetime import datetime, timedelta

logger = structlog.get_logger()

class PerformanceMonitor:
    """Monitors performance and manages circuit breakers for agents"""

    def __init__(self, db_client):
        self.db = db_client
        self.metrics_buffer = []
        self.circuit_breakers = {}
        self.request_metrics = {}
        self.performance_thresholds = {
            "response_time_warning": 1.5,  # seconds
            "response_time_critical": 3.0,
            "failure_rate_warning": 0.1,   # 10%
            "failure_rate_critical": 0.3,  # 30%
        }

    @contextmanager
    def track_request(self, campaign_id: str, request_id: str = None):
        """Context manager for tracking request performance"""
        start_time = time.time()
        request_id = request_id or f"req_{int(time.time())}"

        self.request_metrics[request_id] = {
            "campaign_id": campaign_id,
            "start_time": start_time,
            "agents_used": [],
            "cache_hits": 0,
            "agent_timings": {}
        }

        try:
            yield request_id
        finally:
            total_time = time.time() - start_time
            metrics = self.request_metrics.get(request_id, {})

            # Buffer metrics for batch writing
            self.metrics_buffer.append({
                "campaign_id": campaign_id,
                "request_id": request_id,
                "response_time_ms": int(total_time * 1000),
                "timestamp": datetime.now(),
                "agents_used": metrics.get("agents_used", []),
                "cache_hits": metrics.get("cache_hits", 0),
                "agent_timings": metrics.get("agent_timings", {}),
                "total_agents": len(metrics.get("agents_used", []))
            })

            # Clean up
            if request_id in self.request_metrics:
                del self.request_metrics[request_id]

            # Async flush if buffer is full
            if len(self.metrics_buffer) >= 10:
                asyncio.create_task(self._flush_metrics())

    def track_agent_call(self, request_id: str, agent_name: str,
                        start_time: float, end_time: float,
                        success: bool, cache_hit: bool = False):
        """Track individual agent call performance"""

        if request_id not in self.request_metrics:
            return

        processing_time = end_time - start_time
        metrics = self.request_metrics[request_id]

        # Update request metrics
        metrics["agents_used"].append(agent_name)
        metrics["agent_timings"][agent_name] = processing_time

        if cache_hit:
            metrics["cache_hits"] += 1

        # Update circuit breaker state
        self._update_circuit_breaker(agent_name, success, processing_time)

    def _update_circuit_breaker(self, agent_name: str, success: bool, response_time: float):
        """Update circuit breaker state for an agent"""

        if agent_name not in self.circuit_breakers:
            self.circuit_breakers[agent_name] = {
                "state": "closed",
                "failures": 0,
                "total_requests": 0,
                "last_failure_time": None,
                "reset_time": None,
                "avg_response_time": 0.0,
                "failure_count_window": []
            }

        breaker = self.circuit_breakers[agent_name]
        breaker["total_requests"] += 1

        # Update response time (exponential moving average)
        alpha = 0.1
        breaker["avg_response_time"] = (
            alpha * response_time +
            (1 - alpha) * breaker["avg_response_time"]
        )

        # Track failures in sliding window
        current_time = time.time()
        if not success:
            breaker["failures"] += 1
            breaker["last_failure_time"] = current_time
            breaker["failure_count_window"].append(current_time)

        # Clean old failures from window (last 5 minutes)
        window_start = current_time - 300  # 5 minutes
        breaker["failure_count_window"] = [
            t for t in breaker["failure_count_window"] if t > window_start
        ]

        # Calculate recent failure rate
        recent_failures = len(breaker["failure_count_window"])
        recent_requests = min(breaker["total_requests"], 20)  # Last 20 requests
        failure_rate = recent_failures / recent_requests if recent_requests > 0 else 0

        # Update circuit breaker state
        if breaker["state"] == "closed":
            # Check if we should open the circuit
            if (failure_rate > self.performance_thresholds["failure_rate_critical"] and
                breaker["failures"] >= 3):
                breaker["state"] = "open"
                breaker["reset_time"] = current_time + 30  # 30 second cooldown
                logger.warning("Circuit breaker opened",
                             agent=agent_name,
                             failure_rate=failure_rate,
                             failures=breaker["failures"])

        elif breaker["state"] == "open":
            # Check if we should try half-open
            if current_time >= breaker["reset_time"]:
                breaker["state"] = "half_open"
                logger.info("Circuit breaker half-open", agent=agent_name)

        elif breaker["state"] == "half_open":
            # Check if we should close or re-open
            if success:
                breaker["state"] = "closed"
                breaker["failures"] = 0
                breaker["failure_count_window"] = []
                logger.info("Circuit breaker closed", agent=agent_name)
            else:
                breaker["state"] = "open"
                breaker["reset_time"] = current_time + 60  # Longer cooldown
                logger.warning("Circuit breaker re-opened", agent=agent_name)

    def is_agent_available(self, agent_name: str) -> bool:
        """Check if an agent is available (circuit breaker state)"""
        breaker = self.circuit_breakers.get(agent_name)
        if not breaker:
            return True

        state = breaker["state"]

        if state == "closed":
            return True
        elif state == "open":
            # Check if cooldown period has passed
            current_time = time.time()
            if current_time >= breaker.get("reset_time", 0):
                breaker["state"] = "half_open"
                return True
            return False
        elif state == "half_open":
            return True

        return True

    def get_agent_health(self, agent_name: str) -> Dict[str, Any]:
        """Get health status for an agent"""
        breaker = self.circuit_breakers.get(agent_name)
        if not breaker:
            return {
                "status": "healthy",
                "state": "closed",
                "avg_response_time": 0.0,
                "failure_rate": 0.0,
                "total_requests": 0
            }

        recent_failures = len(breaker["failure_count_window"])
        recent_requests = min(breaker["total_requests"], 20)
        failure_rate = recent_failures / recent_requests if recent_requests > 0 else 0

        # Determine overall health status
        status = "healthy"
        if breaker["state"] == "open":
            status = "offline"
        elif breaker["state"] == "half_open":
            status = "recovering"
        elif (failure_rate > self.performance_thresholds["failure_rate_warning"] or
              breaker["avg_response_time"] > self.performance_thresholds["response_time_warning"]):
            status = "degraded"

        return {
            "status": status,
            "state": breaker["state"],
            "avg_response_time": breaker["avg_response_time"],
            "failure_rate": failure_rate,
            "total_requests": breaker["total_requests"],
            "recent_failures": recent_failures,
            "last_failure": breaker.get("last_failure_time")
        }

    async def _flush_metrics(self):
        """Flush metrics buffer to database"""
        if not self.metrics_buffer:
            return

        metrics_to_flush = self.metrics_buffer.copy()
        self.metrics_buffer.clear()

        try:
            # Convert to database format
            db_metrics = []
            for metric in metrics_to_flush:
                db_metrics.append({
                    "campaign_id": metric["campaign_id"],
                    "response_time_ms": metric["response_time_ms"],
                    "cache_hit": metric.get("cache_hits", 0) > 0,
                    "metrics": {
                        "request_id": metric["request_id"],
                        "agents_used": metric["agents_used"],
                        "agent_timings": metric["agent_timings"],
                        "total_agents": metric["total_agents"],
                        "cache_hits": metric["cache_hits"]
                    },
                    "timestamp": metric["timestamp"]
                })

            await self.db.insert_metrics(db_metrics)
            logger.debug("Metrics flushed", count=len(db_metrics))

        except Exception as e:
            logger.error("Failed to flush metrics", error=str(e))
            # Re-add metrics to buffer for retry
            self.metrics_buffer.extend(metrics_to_flush)

    async def get_system_performance(self, campaign_id: str = None,
                                   time_window: int = 3600) -> Dict[str, Any]:
        """Get system performance overview"""

        # Get recent metrics from database
        cutoff_time = datetime.now() - timedelta(seconds=time_window)

        try:
            # This would query the database for metrics
            # For now, return circuit breaker states
            agent_health = {}
            for agent_name in ["story_world", "character", "rules", "player_model"]:
                agent_health[agent_name] = self.get_agent_health(agent_name)

            # Calculate overall system health
            unhealthy_agents = sum(1 for health in agent_health.values()
                                 if health["status"] in ["degraded", "offline"])

            if unhealthy_agents == 0:
                system_status = "healthy"
            elif unhealthy_agents <= 1:
                system_status = "degraded"
            else:
                system_status = "critical"

            return {
                "system_status": system_status,
                "agent_health": agent_health,
                "metrics_buffer_size": len(self.metrics_buffer),
                "time_window_seconds": time_window,
                "circuit_breakers_open": sum(1 for cb in self.circuit_breakers.values()
                                            if cb["state"] == "open")
            }

        except Exception as e:
            logger.error("Failed to get system performance", error=str(e))
            return {
                "system_status": "unknown",
                "error": str(e)
            }

    def reset_agent_circuit_breaker(self, agent_name: str):
        """Manually reset an agent's circuit breaker"""
        if agent_name in self.circuit_breakers:
            self.circuit_breakers[agent_name] = {
                "state": "closed",
                "failures": 0,
                "total_requests": 0,
                "last_failure_time": None,
                "reset_time": None,
                "avg_response_time": 0.0,
                "failure_count_window": []
            }
            logger.info("Circuit breaker reset", agent=agent_name)

    async def cleanup_old_metrics(self, days: int = 7):
        """Clean up old metrics from buffer and database"""
        try:
            await self.db.cleanup_old_events(days=days)
            logger.info("Old metrics cleaned up", days=days)
        except Exception as e:
            logger.error("Failed to cleanup old metrics", error=str(e))

    def get_performance_alerts(self) -> List[Dict[str, Any]]:
        """Get current performance alerts"""
        alerts = []

        for agent_name, breaker in self.circuit_breakers.items():
            health = self.get_agent_health(agent_name)

            if health["status"] == "offline":
                alerts.append({
                    "severity": "critical",
                    "agent": agent_name,
                    "message": f"Agent {agent_name} is offline (circuit breaker open)",
                    "failure_rate": health["failure_rate"],
                    "response_time": health["avg_response_time"]
                })
            elif health["status"] == "degraded":
                alerts.append({
                    "severity": "warning",
                    "agent": agent_name,
                    "message": f"Agent {agent_name} performance degraded",
                    "failure_rate": health["failure_rate"],
                    "response_time": health["avg_response_time"]
                })

        # System-wide alerts
        if len(self.metrics_buffer) > 50:
            alerts.append({
                "severity": "warning",
                "agent": "system",
                "message": f"Metrics buffer is large ({len(self.metrics_buffer)} items)",
                "buffer_size": len(self.metrics_buffer)
            })

        return alerts

    def record_cache_performance(self, hit: bool, response_time: float):
        """Record cache performance metrics"""
        # Could be used to track cache hit rates and response times
        pass

class RequestTracker:
    """Helper class for tracking individual requests"""

    def __init__(self, monitor: PerformanceMonitor, campaign_id: str, request_id: str):
        self.monitor = monitor
        self.campaign_id = campaign_id
        self.request_id = request_id

    def track_agent(self, agent_name: str, success: bool, processing_time: float, cache_hit: bool = False):
        """Track an agent call within this request"""
        end_time = time.time()
        start_time = end_time - processing_time

        self.monitor.track_agent_call(
            self.request_id, agent_name, start_time, end_time, success, cache_hit
        )