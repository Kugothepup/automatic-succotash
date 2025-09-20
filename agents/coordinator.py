from typing import Dict, List, Tuple, Optional, Any
import asyncio
import time
import uuid
import structlog
from models.schemas import AgentResponse
from .story_world import StoryWorldAgent
from .character import CharacterAgent
from .rules import RulesAgent
from .player_model import PlayerModelAgent
from .conflict_resolver import ConflictResolver
from .performance_monitor import PerformanceMonitor
from config import settings

logger = structlog.get_logger()

class AgentCoordinator:
    """Coordinates multiple agents to process player actions with conflict resolution"""

    def __init__(self, campaign_id: str, db_client, llm_client, cache_client):
        self.campaign_id = campaign_id
        self.db = db_client
        self.llm = llm_client
        self.cache = cache_client

        # Initialize agents
        self.agents = {
            "story_world": StoryWorldAgent(campaign_id, db_client, llm_client, cache_client),
            "character": CharacterAgent(campaign_id, db_client, llm_client, cache_client),
            "rules": RulesAgent(campaign_id, db_client, llm_client, cache_client),
            "player_model": PlayerModelAgent(campaign_id, db_client, llm_client, cache_client)
        }

        # Initialize support systems
        self.conflict_resolver = ConflictResolver()
        self.performance_monitor = PerformanceMonitor(db_client)

        # Configuration
        self.max_concurrent_agents = settings.max_concurrent_agents
        self.response_timeout = settings.response_timeout

    async def process_player_action(self, action: str, context: Dict, session_id: str = None) -> str:
        """Main entry point for processing player actions"""

        request_id = str(uuid.uuid4())

        # Start performance tracking
        with self.performance_monitor.track_request(self.campaign_id, request_id) as tracked_request:

            try:
                # 1. Quick analysis to determine agent involvement
                analysis = await self._quick_analyze(action, context)
                logger.info("Action analyzed",
                           action=action[:50] + "..." if len(action) > 50 else action,
                           required_agents=analysis["required_agents"],
                           action_type=analysis["action_type"],
                           campaign_id=self.campaign_id)

                # 2. Check agent availability (circuit breakers)
                available_agents = self._filter_available_agents(analysis["required_agents"])

                if not available_agents:
                    logger.warning("No agents available", required=analysis["required_agents"])
                    return await self._emergency_fallback(action, context)

                # 3. Parallel processing with appropriate agents
                agent_responses = await self._process_with_agents(
                    available_agents, action, context, analysis, request_id
                )

                # 4. Resolve conflicts and synthesize
                final_response = await self._synthesize_response(
                    agent_responses, action, context, analysis
                )

                # 5. Post-processing (async - don't wait)
                asyncio.create_task(self._post_processing(
                    action, final_response, context, session_id, agent_responses
                ))

                return final_response

            except Exception as e:
                logger.error("Coordinator error", error=str(e), action=action)
                return await self._emergency_fallback(action, context)

    async def _quick_analyze(self, action: str, context: Dict) -> Dict:
        """Fast action analysis using patterns and cache"""

        cache_key = f"analysis:{hash(action + str(context.get('location', '')) + str(context.get('combat_active', False)))}"
        cached_analysis = await self.cache.get(cache_key)

        if cached_analysis:
            return cached_analysis

        # Pattern-based classification
        action_lower = action.lower()
        analysis = {
            "required_agents": [],
            "action_type": "general",
            "complexity": "medium",
            "urgency": "normal"
        }

        # Determine action type and required agents
        if any(word in action_lower for word in ["attack", "hit", "strike", "fight", "combat"]):
            analysis["action_type"] = "combat"
            analysis["required_agents"] = ["rules", "character", "story_world"]
            analysis["urgency"] = "high"

        elif any(word in action_lower for word in ["say", "tell", "ask", "talk", "speak", "whisper"]):
            analysis["action_type"] = "dialogue"
            analysis["required_agents"] = ["character", "story_world"]

        elif any(word in action_lower for word in ["cast", "spell", "magic", "enchant"]):
            analysis["action_type"] = "magic"
            analysis["required_agents"] = ["rules", "story_world"]

        elif any(word in action_lower for word in ["move", "go", "walk", "run", "travel", "enter"]):
            analysis["action_type"] = "movement"
            analysis["required_agents"] = ["story_world", "rules"]

        elif any(word in action_lower for word in ["examine", "look", "search", "investigate", "inspect"]):
            analysis["action_type"] = "exploration"
            analysis["required_agents"] = ["story_world"]

        elif any(word in action_lower for word in ["roll", "check", "attempt", "try"]):
            analysis["action_type"] = "skill_check"
            analysis["required_agents"] = ["rules", "story_world"]

        else:
            # Default: involve story_world and check if others are relevant
            analysis["required_agents"] = ["story_world"]

            # Add rules if it seems rules-relevant
            if any(word in action_lower for word in ["use", "activate", "attempt", "try"]):
                analysis["required_agents"].append("rules")

            # Add character if NPCs might be involved
            if context.get("npcs_present") or any(word in action_lower for word in ["npc", "guard", "merchant"]):
                analysis["required_agents"].append("character")

        # Always include player model for learning (low priority)
        if "player_model" not in analysis["required_agents"]:
            analysis["required_agents"].append("player_model")

        # Determine complexity
        word_count = len(action.split())
        if word_count > 15:
            analysis["complexity"] = "high"
        elif word_count < 5:
            analysis["complexity"] = "low"

        # Cache the analysis
        await self.cache.set(cache_key, analysis, ttl=300)

        return analysis

    def _filter_available_agents(self, required_agents: List[str]) -> List[str]:
        """Filter out agents that are unavailable due to circuit breakers"""

        available = []
        for agent_name in required_agents:
            if self.performance_monitor.is_agent_available(agent_name):
                available.append(agent_name)
            else:
                logger.warning("Agent unavailable due to circuit breaker",
                             agent=agent_name, campaign_id=self.campaign_id)

        return available

    async def _process_with_agents(self, agent_names: List[str], action: str,
                                  context: Dict, analysis: Dict, request_id: str) -> Dict[str, AgentResponse]:
        """Process action with specified agents in parallel"""

        # Prepare action for agents
        action_data = {
            "action": action,
            "type": analysis["action_type"],
            "complexity": analysis["complexity"]
        }

        # Create tasks for parallel execution
        agent_tasks = []
        for agent_name in agent_names:
            agent = self.agents[agent_name]

            # Set timeout based on agent priority
            timeout = self._get_agent_timeout(agent_name, analysis["urgency"])

            task = asyncio.create_task(
                self._process_with_single_agent(agent, action_data, context, timeout, request_id)
            )
            agent_tasks.append((agent_name, task))

        # Wait for all agents with global timeout
        try:
            results = await asyncio.wait_for(
                asyncio.gather(*[task for _, task in agent_tasks], return_exceptions=True),
                timeout=self.response_timeout
            )

            # Collect successful responses
            agent_responses = {}
            for (agent_name, _), result in zip(agent_tasks, results):
                if isinstance(result, AgentResponse):
                    agent_responses[agent_name] = result
                elif isinstance(result, Exception):
                    logger.warning("Agent failed", agent=agent_name, error=str(result))
                    # Track failure for circuit breaker
                    self.performance_monitor.track_agent_call(
                        request_id, agent_name, time.time() - 1, time.time(), False
                    )

            return agent_responses

        except asyncio.TimeoutError:
            logger.warning("Agent processing timeout", timeout=self.response_timeout)

            # Cancel remaining tasks
            for _, task in agent_tasks:
                if not task.done():
                    task.cancel()

            # Return any completed responses
            agent_responses = {}
            for agent_name, task in agent_tasks:
                if task.done() and not task.cancelled():
                    try:
                        result = task.result()
                        if isinstance(result, AgentResponse):
                            agent_responses[agent_name] = result
                    except Exception:
                        pass

            return agent_responses

    async def _process_with_single_agent(self, agent, action_data: Dict, context: Dict,
                                        timeout: float, request_id: str) -> AgentResponse:
        """Process action with a single agent and track performance"""

        start_time = time.time()
        success = False
        cache_hit = False

        try:
            response = await agent.process(action_data, context, timeout)
            success = True
            cache_hit = response.metadata.get("from_cache", False)

            # Track successful call
            self.performance_monitor.track_agent_call(
                request_id, agent.name, start_time, time.time(), success, cache_hit
            )

            return response

        except Exception as e:
            # Track failed call
            self.performance_monitor.track_agent_call(
                request_id, agent.name, start_time, time.time(), False, cache_hit
            )
            raise e

    def _get_agent_timeout(self, agent_name: str, urgency: str) -> float:
        """Get timeout for specific agent based on urgency"""

        base_timeout = self.response_timeout * 0.7  # Leave some buffer

        # Agent-specific timeouts
        timeouts = {
            "rules": base_timeout * 0.6,      # Fastest - simple rule lookups
            "player_model": base_timeout * 0.4, # Fastest - just updates model
            "character": base_timeout * 0.8,   # Medium - dialogue generation
            "story_world": base_timeout * 1.0  # Longest - narrative generation
        }

        timeout = timeouts.get(agent_name, base_timeout)

        # Adjust for urgency
        if urgency == "high":
            timeout *= 0.8
        elif urgency == "low":
            timeout *= 1.2

        return timeout

    async def _synthesize_response(self, responses: Dict[str, AgentResponse],
                                  action: str, context: Dict, analysis: Dict) -> str:
        """Synthesize multiple agent responses into coherent output"""

        if not responses:
            return "I need a moment to process that action."

        # Check for conflicts and resolve them
        if len(responses) > 1:
            resolved_responses = await self.conflict_resolver.resolve(responses, context)
        else:
            resolved_responses = responses

        # Filter out low-confidence responses
        significant_responses = {
            name: response for name, response in resolved_responses.items()
            if response.confidence > 0.3 and response.content.strip()
        }

        if not significant_responses:
            # Fallback to any response with content
            for name, response in resolved_responses.items():
                if response.content.strip():
                    return response.content

            return "The action has an effect, but the outcome is unclear."

        # Single response case
        if len(significant_responses) == 1:
            response = list(significant_responses.values())[0]
            return response.content

        # Multiple responses - synthesize
        return await self._merge_responses(significant_responses, action, analysis)

    async def _merge_responses(self, responses: Dict[str, AgentResponse],
                              action: str, analysis: Dict) -> str:
        """Merge multiple responses using LLM"""

        # Priority-based merging
        priority_order = ["rules", "character", "story_world", "player_model"]

        # Sort responses by priority and confidence
        sorted_responses = []
        for agent_name in priority_order:
            if agent_name in responses:
                response = responses[agent_name]
                sorted_responses.append((agent_name, response))

        # Add any remaining responses
        for agent_name, response in responses.items():
            if agent_name not in priority_order:
                sorted_responses.append((agent_name, response))

        # Build synthesis prompt
        response_parts = []
        for agent_name, response in sorted_responses:
            if response.content.strip():
                response_parts.append(f"{agent_name}: {response.content.strip()}")

        if len(response_parts) == 1:
            return response_parts[0].split(": ", 1)[1]

        synthesis_prompt = f"""
Merge these D&D game master responses into a single, natural response:

Player Action: {action}

Agent Responses:
{chr(10).join(response_parts)}

Create a unified response that:
1. Flows naturally as a single DM response
2. Maintains all important information
3. Avoids repetition
4. Keeps immersion and tone consistent
5. Is concise but complete

Merged Response:"""

        try:
            merged = await self.llm.generate(
                synthesis_prompt,
                temperature=0.7,
                max_tokens=300
            )
            return merged.strip()

        except Exception as e:
            logger.error("Response synthesis failed", error=str(e))
            # Fallback to simple concatenation
            return " ".join(response.content.strip() for _, response in sorted_responses
                          if response.content.strip())

    async def _emergency_fallback(self, action: str, context: Dict) -> str:
        """Emergency fallback when all agents fail"""

        fallback_responses = {
            "combat": "Your action in combat has an immediate effect. Roll initiative if needed.",
            "dialogue": "Your words have an impact on the conversation.",
            "exploration": f"You investigate the {context.get('location', 'area')} and discover something interesting.",
            "movement": f"You move through the {context.get('location', 'area')}.",
            "magic": "Your magical action creates a notable effect.",
            "general": "Your action has consequences that ripple through the world."
        }

        action_type = "general"
        action_lower = action.lower()

        for key in fallback_responses:
            if key in action_lower:
                action_type = key
                break

        logger.warning("Using emergency fallback", action_type=action_type, campaign_id=self.campaign_id)

        return fallback_responses[action_type]

    async def _post_processing(self, action: str, response: str, context: Dict,
                              session_id: str, agent_responses: Dict[str, AgentResponse]):
        """Async post-processing tasks"""

        tasks = []

        # Log the complete interaction
        tasks.append(
            self.db.log_event(
                self.campaign_id,
                "player_action",
                {
                    "action": action,
                    "response": response,
                    "context": context,
                    "agents_used": list(agent_responses.keys()),
                    "agent_confidences": {name: resp.confidence for name, resp in agent_responses.items()}
                },
                session_id=session_id
            )
        )

        # Update campaign state if needed
        state_updates = {}
        for name, agent_response in agent_responses.items():
            metadata = agent_response.metadata
            if metadata.get("location_change"):
                state_updates["location"] = metadata.get("new_location")
            if metadata.get("combat_started"):
                state_updates["combat_active"] = True
            if metadata.get("combat_ended"):
                state_updates["combat_active"] = False

        if state_updates:
            tasks.append(self.db.update_campaign_state(self.campaign_id, state_updates))

        # Execute all post-processing tasks
        try:
            await asyncio.gather(*tasks, return_exceptions=True)
        except Exception as e:
            logger.error("Post-processing error", error=str(e))

    async def get_system_status(self) -> Dict[str, Any]:
        """Get overall system status"""

        # Get agent health
        agent_health = {}
        for agent_name in self.agents.keys():
            agent_health[agent_name] = self.performance_monitor.get_agent_health(agent_name)

        # Get performance metrics
        performance = await self.performance_monitor.get_system_performance(self.campaign_id)

        # Get conflict resolution stats
        conflicts = self.conflict_resolver.get_conflict_summary([])  # Would track conflicts over time

        return {
            "campaign_id": self.campaign_id,
            "agent_health": agent_health,
            "performance": performance,
            "conflicts": conflicts,
            "agents_available": sum(1 for health in agent_health.values()
                                  if health["status"] in ["healthy", "degraded"]),
            "total_agents": len(self.agents)
        }

    async def reset_agent(self, agent_name: str):
        """Reset a specific agent"""
        if agent_name in self.agents:
            await self.agents[agent_name].reset_state()
            self.performance_monitor.reset_agent_circuit_breaker(agent_name)
            logger.info("Agent reset", agent=agent_name, campaign_id=self.campaign_id)

    async def get_suggestions(self, context: Dict) -> List[str]:
        """Get action suggestions from all agents"""

        suggestions = []

        # Get suggestions from each agent
        for agent_name, agent in self.agents.items():
            if self.performance_monitor.is_agent_available(agent_name):
                try:
                    agent_suggestions = await agent.get_agent_suggestions(context)
                    suggestions.extend(agent_suggestions)
                except Exception as e:
                    logger.warning("Failed to get suggestions", agent=agent_name, error=str(e))

        # Remove duplicates while preserving order
        unique_suggestions = []
        seen = set()
        for suggestion in suggestions:
            if suggestion not in seen:
                unique_suggestions.append(suggestion)
                seen.add(suggestion)

        return unique_suggestions[:5]  # Return top 5 suggestions