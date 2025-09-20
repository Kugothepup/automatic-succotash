import asyncio
import time
from typing import Dict, List, Any, Optional, Tuple
import json
import structlog
from datetime import datetime, timedelta
from models.schemas import AgentResponse

logger = structlog.get_logger()

class PredictiveEngine:
    """Pre-computes likely responses during idle time to improve response speed"""

    def __init__(self, agents: Dict, cache_client, llm_client):
        self.agents = agents
        self.cache = cache_client
        self.llm = llm_client
        self.prediction_patterns = self._load_prediction_patterns()
        self.precompute_queue = asyncio.Queue()
        self.running = False
        self.background_task = None

    def _load_prediction_patterns(self) -> Dict[str, List[Dict]]:
        """Load patterns for predicting likely next actions"""
        return {
            "combat": [
                {"pattern": "attack", "follow_ups": [
                    {"action": "attack again", "probability": 0.4},
                    {"action": "defend or dodge", "probability": 0.3},
                    {"action": "use special ability", "probability": 0.2},
                    {"action": "retreat or reposition", "probability": 0.1}
                ]},
                {"pattern": "cast spell", "follow_ups": [
                    {"action": "continue casting", "probability": 0.3},
                    {"action": "attack with weapon", "probability": 0.3},
                    {"action": "move to safety", "probability": 0.4}
                ]},
                {"pattern": "defend", "follow_ups": [
                    {"action": "counterattack", "probability": 0.5},
                    {"action": "continue defending", "probability": 0.3},
                    {"action": "retreat", "probability": 0.2}
                ]}
            ],
            "dialogue": [
                {"pattern": "ask question", "follow_ups": [
                    {"action": "ask follow-up question", "probability": 0.4},
                    {"action": "end conversation", "probability": 0.3},
                    {"action": "make request", "probability": 0.3}
                ]},
                {"pattern": "make request", "follow_ups": [
                    {"action": "negotiate terms", "probability": 0.4},
                    {"action": "accept response", "probability": 0.3},
                    {"action": "try different approach", "probability": 0.3}
                ]},
                {"pattern": "greet npc", "follow_ups": [
                    {"action": "ask about quest", "probability": 0.4},
                    {"action": "ask for information", "probability": 0.3},
                    {"action": "make small talk", "probability": 0.3}
                ]}
            ],
            "exploration": [
                {"pattern": "examine object", "follow_ups": [
                    {"action": "interact with object", "probability": 0.4},
                    {"action": "examine something else", "probability": 0.3},
                    {"action": "move to next area", "probability": 0.3}
                ]},
                {"pattern": "search area", "follow_ups": [
                    {"action": "investigate findings", "probability": 0.5},
                    {"action": "search more thoroughly", "probability": 0.3},
                    {"action": "move on", "probability": 0.2}
                ]},
                {"pattern": "enter new area", "follow_ups": [
                    {"action": "look around", "probability": 0.5},
                    {"action": "move carefully", "probability": 0.3},
                    {"action": "call out", "probability": 0.2}
                ]}
            ],
            "social": [
                {"pattern": "persuade", "follow_ups": [
                    {"action": "press advantage", "probability": 0.4},
                    {"action": "try different approach", "probability": 0.3},
                    {"action": "accept outcome", "probability": 0.3}
                ]},
                {"pattern": "intimidate", "follow_ups": [
                    {"action": "follow through on threat", "probability": 0.3},
                    {"action": "back down", "probability": 0.3},
                    {"action": "try diplomacy", "probability": 0.4}
                ]}
            ]
        }

    async def start_background_processing(self):
        """Start background precomputation"""
        if not self.running:
            self.running = True
            self.background_task = asyncio.create_task(self._background_processor())
            logger.info("Predictive engine started")

    async def stop_background_processing(self):
        """Stop background precomputation"""
        self.running = False
        if self.background_task:
            self.background_task.cancel()
            try:
                await self.background_task
            except asyncio.CancelledError:
                pass
        logger.info("Predictive engine stopped")

    async def precompute_next(self, action: str, context: Dict, campaign_id: str):
        """Queue precomputation for likely next actions"""
        if not self.running:
            return

        # Don't queue if queue is too full
        if self.precompute_queue.qsize() > 20:
            return

        precompute_request = {
            "action": action,
            "context": context.copy(),
            "campaign_id": campaign_id,
            "timestamp": time.time()
        }

        try:
            self.precompute_queue.put_nowait(precompute_request)
        except asyncio.QueueFull:
            logger.debug("Precompute queue full, skipping")

    async def _background_processor(self):
        """Background task for processing precomputation queue"""
        while self.running:
            try:
                # Wait for precompute request with timeout
                request = await asyncio.wait_for(
                    self.precompute_queue.get(),
                    timeout=5.0
                )

                # Check if request is still relevant (not too old)
                if time.time() - request["timestamp"] > 30:  # 30 seconds max age
                    continue

                # Predict and precompute responses
                await self._process_predictions(
                    request["action"],
                    request["context"],
                    request["campaign_id"]
                )

            except asyncio.TimeoutError:
                # No requests to process, continue waiting
                continue
            except Exception as e:
                logger.error("Predictive processing error", error=str(e))
                await asyncio.sleep(1)  # Brief pause on error

    async def _process_predictions(self, action: str, context: Dict, campaign_id: str):
        """Process predictions for a given action"""

        # Predict likely next actions
        predictions = self._predict_next_actions(action, context)

        # Precompute responses for top predictions
        tasks = []
        for prediction in predictions[:3]:  # Top 3 predictions only
            if prediction["probability"] >= 0.3:  # Only high-probability predictions
                task = asyncio.create_task(
                    self._precompute_response(prediction, context, campaign_id)
                )
                tasks.append(task)

        if tasks:
            # Run precomputation tasks with timeout
            try:
                await asyncio.wait_for(
                    asyncio.gather(*tasks, return_exceptions=True),
                    timeout=10.0  # Max 10 seconds for all precomputation
                )
            except asyncio.TimeoutError:
                logger.debug("Precomputation timeout")
                # Cancel any remaining tasks
                for task in tasks:
                    if not task.done():
                        task.cancel()

    def _predict_next_actions(self, action: str, context: Dict) -> List[Dict]:
        """Predict likely next player actions"""

        action_lower = action.lower()
        predictions = []

        # Determine action category
        action_category = self._categorize_action(action_lower)

        # Get base predictions for this category
        if action_category in self.prediction_patterns:
            patterns = self.prediction_patterns[action_category]

            for pattern_data in patterns:
                if self._matches_pattern(action_lower, pattern_data["pattern"]):
                    for follow_up in pattern_data["follow_ups"]:
                        predictions.append({
                            "action": follow_up["action"],
                            "probability": follow_up["probability"],
                            "category": action_category,
                            "pattern": pattern_data["pattern"]
                        })
                    break

        # Context-based predictions
        context_predictions = self._get_context_predictions(context)
        predictions.extend(context_predictions)

        # Sequence-based predictions (based on common action sequences)
        sequence_predictions = self._get_sequence_predictions(action, context)
        predictions.extend(sequence_predictions)

        # Sort by probability and remove duplicates
        seen_actions = set()
        unique_predictions = []

        for prediction in sorted(predictions, key=lambda x: x["probability"], reverse=True):
            action_key = prediction["action"].lower()
            if action_key not in seen_actions:
                unique_predictions.append(prediction)
                seen_actions.add(action_key)

        return unique_predictions[:5]  # Top 5 predictions

    def _categorize_action(self, action_lower: str) -> str:
        """Categorize action for prediction patterns"""

        if any(word in action_lower for word in ["attack", "hit", "strike", "fight", "cast", "spell"]):
            return "combat"
        elif any(word in action_lower for word in ["say", "tell", "ask", "talk", "speak"]):
            return "dialogue"
        elif any(word in action_lower for word in ["examine", "look", "search", "investigate"]):
            return "exploration"
        elif any(word in action_lower for word in ["persuade", "intimidate", "deceive", "convince"]):
            return "social"
        else:
            return "general"

    def _matches_pattern(self, action: str, pattern: str) -> bool:
        """Check if action matches a prediction pattern"""
        pattern_words = pattern.lower().split()
        return any(word in action for word in pattern_words)

    def _get_context_predictions(self, context: Dict) -> List[Dict]:
        """Get predictions based on current context"""

        predictions = []

        # Combat context
        if context.get("combat_active"):
            predictions.extend([
                {"action": "continue attacking", "probability": 0.4, "category": "combat", "pattern": "context"},
                {"action": "defend", "probability": 0.3, "category": "combat", "pattern": "context"},
                {"action": "use item", "probability": 0.2, "category": "combat", "pattern": "context"}
            ])

        # Location-based predictions
        location = context.get("location", "").lower()
        if "shop" in location or "merchant" in location:
            predictions.extend([
                {"action": "buy item", "probability": 0.4, "category": "social", "pattern": "location"},
                {"action": "sell item", "probability": 0.3, "category": "social", "pattern": "location"},
                {"action": "browse goods", "probability": 0.3, "category": "exploration", "pattern": "location"}
            ])
        elif "tavern" in location or "inn" in location:
            predictions.extend([
                {"action": "order drink", "probability": 0.3, "category": "social", "pattern": "location"},
                {"action": "listen for rumors", "probability": 0.4, "category": "social", "pattern": "location"},
                {"action": "rent room", "probability": 0.2, "category": "social", "pattern": "location"}
            ])

        # NPC presence
        if context.get("npcs_present"):
            predictions.extend([
                {"action": "talk to npc", "probability": 0.4, "category": "dialogue", "pattern": "npc"},
                {"action": "ask for information", "probability": 0.3, "category": "dialogue", "pattern": "npc"}
            ])

        return predictions

    def _get_sequence_predictions(self, action: str, context: Dict) -> List[Dict]:
        """Get predictions based on common action sequences"""

        action_lower = action.lower()
        predictions = []

        # Common sequences
        if "enter" in action_lower:
            predictions.append({"action": "look around", "probability": 0.5, "category": "exploration", "pattern": "sequence"})

        if "find" in action_lower or "discover" in action_lower:
            predictions.append({"action": "examine discovery", "probability": 0.4, "category": "exploration", "pattern": "sequence"})

        if "unlock" in action_lower or "open" in action_lower:
            predictions.append({"action": "go through", "probability": 0.4, "category": "movement", "pattern": "sequence"})

        if "successful" in context.get("last_outcome", "").lower():
            predictions.append({"action": "continue approach", "probability": 0.3, "category": "general", "pattern": "sequence"})

        return predictions

    async def _precompute_response(self, prediction: Dict, context: Dict, campaign_id: str):
        """Precompute response for a predicted action"""

        predicted_action = prediction["action"]
        cache_key = self._generate_prediction_cache_key(predicted_action, context, campaign_id)

        # Check if already cached
        if await self.cache.exists(cache_key):
            return

        try:
            # Create action data for agents
            action_data = {
                "action": predicted_action,
                "type": prediction.get("category", "general"),
                "predicted": True
            }

            # Determine which agents to use for this prediction
            relevant_agents = self._get_relevant_agents_for_prediction(prediction)

            # Generate responses from relevant agents
            agent_responses = {}

            for agent_name in relevant_agents:
                if agent_name in self.agents:
                    try:
                        agent = self.agents[agent_name]
                        # Use longer timeout for background processing
                        response = await agent.process(action_data, context, timeout=8.0)

                        if response.confidence > 0.5:  # Only cache high-confidence responses
                            agent_responses[agent_name] = {
                                "content": response.content,
                                "confidence": response.confidence,
                                "metadata": response.metadata,
                                "suggestions": response.suggestions
                            }

                    except Exception as e:
                        logger.debug("Precompute agent failed", agent=agent_name, error=str(e))
                        continue

            # Cache the precomputed responses
            if agent_responses:
                cache_data = {
                    "agent_responses": agent_responses,
                    "prediction_info": prediction,
                    "precomputed_at": time.time()
                }

                # Use shorter TTL for predictions
                await self.cache.set(cache_key, cache_data, ttl=120)

                logger.debug("Precomputed response cached",
                           action=predicted_action[:30],
                           agents=list(agent_responses.keys()),
                           probability=prediction["probability"])

        except Exception as e:
            logger.debug("Precomputation failed", action=predicted_action, error=str(e))

    def _get_relevant_agents_for_prediction(self, prediction: Dict) -> List[str]:
        """Determine which agents are relevant for a prediction"""

        category = prediction.get("category", "general")

        # Agent relevance by category
        relevance_map = {
            "combat": ["rules", "character", "story_world"],
            "dialogue": ["character", "story_world"],
            "exploration": ["story_world"],
            "social": ["character", "story_world"],
            "general": ["story_world"]
        }

        return relevance_map.get(category, ["story_world"])

    def _generate_prediction_cache_key(self, action: str, context: Dict, campaign_id: str) -> str:
        """Generate cache key for predicted response"""

        # Create simplified context for caching
        cache_context = {
            "location": context.get("location"),
            "combat_active": context.get("combat_active", False),
            "npcs_present": context.get("npcs_present", False)
        }

        cache_data = {
            "action": action.lower().strip(),
            "context": cache_context,
            "campaign_id": campaign_id
        }

        cache_string = json.dumps(cache_data, sort_keys=True)
        import hashlib
        cache_hash = hashlib.sha256(cache_string.encode()).hexdigest()[:16]

        return f"prediction:{campaign_id}:{cache_hash}"

    async def get_precomputed_response(self, action: str, context: Dict, campaign_id: str) -> Optional[Dict]:
        """Get precomputed response if available"""

        cache_key = self._generate_prediction_cache_key(action, context, campaign_id)
        cached_data = await self.cache.get(cache_key)

        if cached_data:
            # Check if precomputed response is still fresh
            precomputed_at = cached_data.get("precomputed_at", 0)
            if time.time() - precomputed_at < 300:  # 5 minutes max age
                logger.debug("Using precomputed response", action=action[:30])
                return cached_data.get("agent_responses")

        return None

    async def invalidate_predictions(self, campaign_id: str, context_change: Dict):
        """Invalidate cached predictions when context changes significantly"""

        # Invalidate predictions for this campaign
        pattern = f"prediction:{campaign_id}:*"

        try:
            await self.cache.invalidate_pattern(pattern)
            logger.debug("Predictions invalidated", campaign_id=campaign_id, change=context_change)
        except Exception as e:
            logger.error("Failed to invalidate predictions", error=str(e))

    def get_prediction_stats(self) -> Dict[str, Any]:
        """Get statistics about prediction performance"""

        return {
            "running": self.running,
            "queue_size": self.precompute_queue.qsize(),
            "patterns_loaded": len(self.prediction_patterns),
            "background_task_running": self.background_task is not None and not self.background_task.done()
        }