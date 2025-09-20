from abc import ABC, abstractmethod
from typing import Dict, Any, Optional, List
import asyncio
import time
import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import structlog
from models.schemas import AgentResponse
from config import settings

logger = structlog.get_logger()

class BaseAgent(ABC):
    """Base class for all agents with performance monitoring and caching"""

    def __init__(self, name: str, campaign_id: str, db_client, llm_client, cache_client):
        self.name = name
        self.campaign_id = campaign_id
        self.db = db_client
        self.llm = llm_client
        self.cache = cache_client
        self.state = {}
        self.performance_stats = {
            "avg_response_time": 0.0,
            "total_requests": 0,
            "cache_hits": 0,
            "failures": 0,
            "success_rate": 1.0
        }

        # Load state from database
        asyncio.create_task(self._load_state())

    async def _load_state(self):
        """Load agent state from database"""
        try:
            saved_state = await self.db.get_agent_state(self.campaign_id, self.name)
            if saved_state:
                self.state = saved_state
                logger.debug("Agent state loaded", agent=self.name, campaign_id=self.campaign_id)
        except Exception as e:
            logger.warning("Failed to load agent state", agent=self.name, error=str(e))

    async def save_state(self):
        """Save agent state to database"""
        try:
            await self.db.update_agent_state(self.campaign_id, self.name, self.state)
        except Exception as e:
            logger.error("Failed to save agent state", agent=self.name, error=str(e))

    async def process(self, action: Dict, context: Dict, timeout: float = None) -> AgentResponse:
        """Process action with timeout and fallback"""
        start_time = time.time()
        timeout = timeout or settings.response_timeout

        # Try cache first
        cache_key = self._generate_cache_key(action, context)
        cached_response = await self.cache.get(cache_key)

        if cached_response:
            self.performance_stats["cache_hits"] += 1
            logger.debug("Cache hit", agent=self.name, cache_key=cache_key[:16] + "...")

            return AgentResponse(
                content=cached_response["content"],
                confidence=cached_response.get("confidence", 0.9),
                processing_time=time.time() - start_time,
                metadata={**cached_response.get("metadata", {}), "from_cache": True},
                suggestions=cached_response.get("suggestions", []),
                agent_name=self.name
            )

        try:
            # Attempt full processing with timeout
            response = await asyncio.wait_for(
                self._process_internal(action, context),
                timeout=timeout
            )

            # Cache successful response
            cache_data = {
                "content": response.content,
                "confidence": response.confidence,
                "metadata": response.metadata,
                "suggestions": response.suggestions
            }
            await self.cache.set(cache_key, cache_data, ttl=settings.cache_ttl)

            self._record_success()

        except asyncio.TimeoutError:
            logger.warning("Agent timeout, using fallback", agent=self.name, timeout=timeout)
            # Fallback to simple processing
            response = await self._fallback_processing(action, context)
            response.metadata["fallback"] = True
            response.metadata["timeout"] = True
            self._record_failure()

        except Exception as e:
            logger.error("Agent processing error", agent=self.name, error=str(e))
            # Emergency fallback
            response = await self._emergency_fallback(action, context)
            response.metadata["emergency_fallback"] = True
            response.metadata["error"] = str(e)
            self._record_failure()

        # Update performance stats
        processing_time = time.time() - start_time
        self._update_performance_stats(processing_time)
        response.processing_time = processing_time
        response.agent_name = self.name

        # Async save state (don't wait)
        asyncio.create_task(self.save_state())

        return response

    @abstractmethod
    async def _process_internal(self, action: Dict, context: Dict) -> AgentResponse:
        """Main processing logic to be implemented by subclasses"""
        pass

    @abstractmethod
    async def _fallback_processing(self, action: Dict, context: Dict) -> AgentResponse:
        """Fallback logic for timeout scenarios"""
        pass

    async def _emergency_fallback(self, action: Dict, context: Dict) -> AgentResponse:
        """Emergency fallback for when everything fails"""
        return AgentResponse(
            content="",
            confidence=0.1,
            processing_time=0.0,
            metadata={"emergency": True},
            agent_name=self.name
        )

    def _generate_cache_key(self, action: Dict, context: Dict) -> str:
        """Generate cache key from action and relevant context"""
        # Only include relevant context to improve cache hits
        relevant_context = self._get_relevant_context(context)

        cache_data = {
            "agent": self.name,
            "action": action,
            "context": relevant_context,
            "state_version": self.state.get("version", 0)
        }

        cache_string = json.dumps(cache_data, sort_keys=True)
        return f"{self.name}:{hashlib.sha256(cache_string.encode()).hexdigest()[:16]}"

    def _get_relevant_context(self, context: Dict) -> Dict:
        """Extract only relevant context for caching - override in subclasses"""
        return {
            "location": context.get("location"),
            "combat_active": context.get("combat_active", False),
            "timestamp": context.get("timestamp")
        }

    def _update_performance_stats(self, response_time: float):
        """Update rolling performance statistics"""
        self.performance_stats["total_requests"] += 1

        # Exponential moving average for response time
        alpha = 0.1
        self.performance_stats["avg_response_time"] = (
            alpha * response_time +
            (1 - alpha) * self.performance_stats["avg_response_time"]
        )

        # Update success rate
        total = self.performance_stats["total_requests"]
        failures = self.performance_stats["failures"]
        self.performance_stats["success_rate"] = (total - failures) / total if total > 0 else 1.0

    def _record_success(self):
        """Record successful processing"""
        pass  # Success is default, failures are recorded explicitly

    def _record_failure(self):
        """Record failed processing"""
        self.performance_stats["failures"] += 1

    def get_performance_stats(self) -> Dict[str, Any]:
        """Get current performance statistics"""
        return self.performance_stats.copy()

    async def reset_state(self):
        """Reset agent state"""
        self.state = {}
        await self.save_state()

    # Template methods for common patterns
    def _build_system_prompt(self, role_description: str, context: Dict) -> str:
        """Build system prompt with common context"""
        return f"""You are {role_description} for a D&D campaign.

Campaign Context:
- Location: {context.get('location', 'unknown')}
- Combat Active: {context.get('combat_active', False)}
- Session Count: {context.get('session_count', 0)}
- Time of Day: {context.get('time_of_day', 'unknown')}

Guidelines:
- Keep responses concise but engaging
- Maintain consistency with previous events
- Focus on player agency and meaningful choices
- Respond in character as a skilled Dungeon Master

Current Agent State:
{json.dumps(self.state, indent=2) if self.state else 'No specific state'}
"""

    def _parse_json_response(self, response_text: str) -> Dict[str, Any]:
        """Parse JSON response with error handling"""
        try:
            # Try to extract JSON from markdown code blocks
            if "```json" in response_text:
                start = response_text.find("```json") + 7
                end = response_text.find("```", start)
                json_text = response_text[start:end].strip()
            elif "{" in response_text and "}" in response_text:
                start = response_text.find("{")
                end = response_text.rfind("}") + 1
                json_text = response_text[start:end]
            else:
                json_text = response_text

            return json.loads(json_text)
        except json.JSONDecodeError as e:
            logger.warning("Failed to parse JSON response", error=str(e), text=response_text[:200])
            return {"description": response_text, "metadata": {}}

    def _extract_content(self, parsed_response: Dict, fallback_text: str = "") -> str:
        """Extract content from parsed response"""
        return (
            parsed_response.get("description") or
            parsed_response.get("content") or
            parsed_response.get("response") or
            fallback_text
        )

    async def _get_recent_context(self, limit: int = 5) -> List[Dict]:
        """Get recent events for context"""
        try:
            return await self.db.get_recent_events(
                self.campaign_id,
                limit=limit,
                event_types=["player_action", "agent_response"]
            )
        except Exception as e:
            logger.error("Failed to get recent context", error=str(e))
            return []

    def _classify_action_type(self, action: str) -> str:
        """Classify action type for routing"""
        action_lower = action.lower()

        if any(word in action_lower for word in ["attack", "hit", "strike", "fight"]):
            return "combat"
        elif any(word in action_lower for word in ["say", "tell", "ask", "talk", "speak"]):
            return "dialogue"
        elif any(word in action_lower for word in ["cast", "spell", "magic"]):
            return "magic"
        elif any(word in action_lower for word in ["move", "go", "walk", "run", "travel"]):
            return "movement"
        elif any(word in action_lower for word in ["examine", "look", "search", "inspect"]):
            return "exploration"
        elif any(word in action_lower for word in ["use", "activate", "pull", "push", "open"]):
            return "interaction"
        else:
            return "general"

    def _should_process_action(self, action: Dict, context: Dict) -> bool:
        """Determine if this agent should process the action - override in subclasses"""
        return True

    async def get_agent_suggestions(self, context: Dict) -> List[str]:
        """Get suggestions for player actions - override in subclasses"""
        return []

class AgentMetrics:
    """Helper class for tracking agent metrics"""

    def __init__(self, agent_name: str):
        self.agent_name = agent_name
        self.start_time = time.time()
        self.metrics = {}

    def record_metric(self, key: str, value: Any):
        """Record a metric"""
        self.metrics[key] = value

    def get_processing_time(self) -> float:
        """Get total processing time"""
        return time.time() - self.start_time

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary"""
        return {
            "agent_name": self.agent_name,
            "processing_time": self.get_processing_time(),
            **self.metrics
        }