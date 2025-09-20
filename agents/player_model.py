from .base import BaseAgent, AgentResponse
import json
from typing import Dict, Any, List, Optional
from datetime import datetime, timedelta
import structlog

logger = structlog.get_logger()

class PlayerModelAgent(BaseAgent):
    """Player model agent for tracking preferences and adaptive behavior"""

    def __init__(self, campaign_id: str, db_client, llm_client, cache_client):
        super().__init__("player_model", campaign_id, db_client, llm_client, cache_client)

        # Initialize default state
        self.state = {
            "preferences": {
                "combat_enthusiasm": 0.5,
                "roleplay_depth": 0.5,
                "puzzle_interest": 0.5,
                "exploration_desire": 0.5,
                "risk_tolerance": 0.5,
                "pacing_preference": "medium",
                "session_length_preference": 180,  # minutes
                "description_detail_preference": "medium"
            },
            "action_history": [],
            "session_metrics": {
                "engagement_scores": [],
                "response_times": [],
                "action_variety": []
            },
            "play_patterns": {
                "preferred_action_types": {},
                "time_patterns": {},
                "decision_speed": "medium"
            },
            "adaptation_history": []
        }

        # Learning parameters
        self.learning_rate = 0.1
        self.min_actions_for_adaptation = 10

    def _get_relevant_context(self, context: Dict) -> Dict:
        """Extract relevant context for caching"""
        return {
            "session_length": context.get("session_length", 0),
            "action_count": len(self.state.get("action_history", [])),
            "recent_engagement": self._calculate_recent_engagement()
        }

    async def _process_internal(self, action: Dict, context: Dict) -> AgentResponse:
        """Analyze player action to update model and provide adaptations"""

        # Analyze and update model
        await self.analyze_action(action["action"], context)

        # Get current adaptations
        adaptations = await self.get_adaptations()

        # Calculate engagement prediction
        engagement_prediction = self._predict_engagement(action, context)

        return AgentResponse(
            content="",  # Player model doesn't provide direct content
            confidence=0.8,
            metadata={
                "adaptations": adaptations,
                "player_preferences": self.state["preferences"].copy(),
                "engagement_prediction": engagement_prediction,
                "action_analysis": self._analyze_action_type(action["action"])
            },
            suggestions=await self._generate_personalized_suggestions(context)
        )

    async def _fallback_processing(self, action: Dict, context: Dict) -> AgentResponse:
        """Player model fallback - return basic adaptations"""

        basic_adaptations = {
            "narrative_style": "balanced",
            "description_length": "medium",
            "combat_complexity": "standard",
            "npc_depth": "medium"
        }

        return AgentResponse(
            content="",
            confidence=0.5,
            metadata={
                "adaptations": basic_adaptations,
                "fallback": True
            }
        )

    async def analyze_action(self, action: str, context: Dict):
        """Analyze player action to update preferences model"""

        action_analysis = self._analyze_action_type(action)
        action_record = {
            "action": action,
            "type": action_analysis["type"],
            "complexity": action_analysis["complexity"],
            "risk_level": action_analysis["risk_level"],
            "creativity": action_analysis["creativity"],
            "context": {
                "location": context.get("location"),
                "combat_active": context.get("combat_active", False),
                "scene_count": context.get("scene_count", 0)
            },
            "timestamp": datetime.now().isoformat()
        }

        # Add to action history
        self.state["action_history"].append(action_record)

        # Keep only recent history
        max_history = 100
        if len(self.state["action_history"]) > max_history:
            self.state["action_history"] = self.state["action_history"][-max_history:]

        # Update preferences if enough data
        if len(self.state["action_history"]) >= self.min_actions_for_adaptation:
            await self._update_preferences()

        # Track play patterns
        await self._update_play_patterns(action_analysis)

        # Calculate engagement for this action
        engagement = self._calculate_action_engagement(action_analysis, context)
        self.state["session_metrics"]["engagement_scores"].append(engagement)

    def _analyze_action_type(self, action: str) -> Dict[str, Any]:
        """Analyze action for type, complexity, and other metrics"""

        action_lower = action.lower()

        # Determine action type
        action_type = "general"
        if any(word in action_lower for word in ["attack", "hit", "fight", "strike"]):
            action_type = "combat"
        elif any(word in action_lower for word in ["say", "tell", "ask", "talk", "speak"]):
            action_type = "dialogue"
        elif any(word in action_lower for word in ["examine", "look", "search", "investigate"]):
            action_type = "exploration"
        elif any(word in action_lower for word in ["cast", "spell", "magic"]):
            action_type = "magic"
        elif any(word in action_lower for word in ["sneak", "hide", "stealth"]):
            action_type = "stealth"
        elif any(word in action_lower for word in ["puzzle", "solve", "figure out"]):
            action_type = "puzzle"

        # Assess complexity
        complexity = "simple"
        if len(action.split()) > 8:
            complexity = "complex"
        elif len(action.split()) > 4:
            complexity = "moderate"

        # Assess risk level
        risk_level = "low"
        if any(word in action_lower for word in ["dangerous", "risky", "attack", "fight"]):
            risk_level = "high"
        elif any(word in action_lower for word in ["careful", "cautious", "safe"]):
            risk_level = "low"
        else:
            risk_level = "medium"

        # Assess creativity
        creativity = "standard"
        creative_indicators = ["creative", "unusual", "unique", "innovative", "trick"]
        if any(word in action_lower for word in creative_indicators) or "..." in action:
            creativity = "high"

        return {
            "type": action_type,
            "complexity": complexity,
            "risk_level": risk_level,
            "creativity": creativity,
            "word_count": len(action.split())
        }

    async def _update_preferences(self):
        """Update player preferences based on action history"""

        recent_actions = self.state["action_history"][-20:]  # Last 20 actions

        if not recent_actions:
            return

        # Count action types
        action_counts = {}
        total_actions = len(recent_actions)

        for action in recent_actions:
            action_type = action["type"]
            action_counts[action_type] = action_counts.get(action_type, 0) + 1

        # Update preferences with exponential moving average
        alpha = self.learning_rate

        # Combat enthusiasm
        combat_ratio = action_counts.get("combat", 0) / total_actions
        self.state["preferences"]["combat_enthusiasm"] = (
            alpha * combat_ratio +
            (1 - alpha) * self.state["preferences"]["combat_enthusiasm"]
        )

        # Roleplay depth (based on dialogue frequency and complexity)
        dialogue_ratio = action_counts.get("dialogue", 0) / total_actions
        dialogue_complexity = sum(1 for a in recent_actions if a["type"] == "dialogue" and a["complexity"] != "simple")
        roleplay_score = dialogue_ratio + (dialogue_complexity / total_actions * 0.5)

        self.state["preferences"]["roleplay_depth"] = (
            alpha * min(1.0, roleplay_score) +
            (1 - alpha) * self.state["preferences"]["roleplay_depth"]
        )

        # Exploration desire
        exploration_ratio = action_counts.get("exploration", 0) / total_actions
        self.state["preferences"]["exploration_desire"] = (
            alpha * exploration_ratio +
            (1 - alpha) * self.state["preferences"]["exploration_desire"]
        )

        # Risk tolerance
        high_risk_actions = sum(1 for a in recent_actions if a["risk_level"] == "high")
        risk_ratio = high_risk_actions / total_actions
        self.state["preferences"]["risk_tolerance"] = (
            alpha * risk_ratio +
            (1 - alpha) * self.state["preferences"]["risk_tolerance"]
        )

        # Puzzle interest
        puzzle_ratio = action_counts.get("puzzle", 0) / total_actions
        self.state["preferences"]["puzzle_interest"] = (
            alpha * puzzle_ratio +
            (1 - alpha) * self.state["preferences"]["puzzle_interest"]
        )

        # Pacing preference (based on action complexity and frequency)
        complex_actions = sum(1 for a in recent_actions if a["complexity"] == "complex")
        if complex_actions / total_actions > 0.6:
            self.state["preferences"]["pacing_preference"] = "slow"
        elif complex_actions / total_actions < 0.2:
            self.state["preferences"]["pacing_preference"] = "fast"
        else:
            self.state["preferences"]["pacing_preference"] = "medium"

        logger.debug("Player preferences updated",
                    campaign_id=self.campaign_id,
                    preferences=self.state["preferences"])

    async def _update_play_patterns(self, action_analysis: Dict):
        """Update patterns in player behavior"""

        action_type = action_analysis["type"]

        # Update preferred action types
        if "preferred_action_types" not in self.state["play_patterns"]:
            self.state["play_patterns"]["preferred_action_types"] = {}

        current_count = self.state["play_patterns"]["preferred_action_types"].get(action_type, 0)
        self.state["play_patterns"]["preferred_action_types"][action_type] = current_count + 1

        # Update decision speed based on action complexity
        complexity = action_analysis["complexity"]
        if complexity == "complex":
            self.state["play_patterns"]["decision_speed"] = "deliberate"
        elif complexity == "simple":
            # Check if this is a pattern of quick actions
            recent_simple = sum(1 for a in self.state["action_history"][-5:] if a.get("complexity") == "simple")
            if recent_simple >= 3:
                self.state["play_patterns"]["decision_speed"] = "quick"

    def _calculate_action_engagement(self, action_analysis: Dict, context: Dict) -> float:
        """Calculate engagement score for an action"""

        base_engagement = 0.5

        # Higher engagement for creative actions
        if action_analysis["creativity"] == "high":
            base_engagement += 0.3

        # Engagement based on complexity
        complexity_bonus = {
            "simple": 0.0,
            "moderate": 0.1,
            "complex": 0.2
        }
        base_engagement += complexity_bonus.get(action_analysis["complexity"], 0)

        # Risk factor
        risk_bonus = {
            "low": -0.1,
            "medium": 0.0,
            "high": 0.2
        }
        base_engagement += risk_bonus.get(action_analysis["risk_level"], 0)

        # Context factors
        if context.get("combat_active"):
            base_engagement += 0.1  # Combat tends to be engaging

        return max(0.0, min(1.0, base_engagement))

    def _calculate_recent_engagement(self) -> float:
        """Calculate average engagement over recent actions"""

        engagement_scores = self.state["session_metrics"].get("engagement_scores", [])
        if not engagement_scores:
            return 0.5

        recent_scores = engagement_scores[-10:]  # Last 10 actions
        return sum(recent_scores) / len(recent_scores)

    async def get_adaptations(self) -> Dict[str, Any]:
        """Get recommended adaptations for other agents"""

        prefs = self.state["preferences"]

        adaptations = {
            "narrative_style": self._determine_narrative_style(),
            "description_length": self._determine_description_length(),
            "combat_complexity": self._determine_combat_complexity(),
            "npc_depth": self._determine_npc_depth(),
            "puzzle_frequency": self._determine_puzzle_frequency(),
            "pacing": self._determine_pacing(),
            "risk_level": self._determine_preferred_risk()
        }

        return adaptations

    def _determine_narrative_style(self) -> str:
        """Determine preferred narrative style"""
        prefs = self.state["preferences"]

        if prefs["combat_enthusiasm"] > 0.7:
            return "action_focused"
        elif prefs["roleplay_depth"] > 0.7:
            return "character_focused"
        elif prefs["exploration_desire"] > 0.7:
            return "exploration_focused"
        else:
            return "balanced"

    def _determine_description_length(self) -> str:
        """Determine preferred description length"""
        pacing = self.state["preferences"]["pacing_preference"]

        if pacing == "fast":
            return "brief"
        elif pacing == "slow":
            return "detailed"
        else:
            return "medium"

    def _determine_combat_complexity(self) -> str:
        """Determine preferred combat complexity"""
        combat_enthusiasm = self.state["preferences"]["combat_enthusiasm"]

        if combat_enthusiasm > 0.7:
            return "full"
        elif combat_enthusiasm < 0.3:
            return "simplified"
        else:
            return "standard"

    def _determine_npc_depth(self) -> str:
        """Determine preferred NPC interaction depth"""
        roleplay_depth = self.state["preferences"]["roleplay_depth"]

        if roleplay_depth > 0.7:
            return "deep"
        elif roleplay_depth < 0.3:
            return "surface"
        else:
            return "medium"

    def _determine_puzzle_frequency(self) -> str:
        """Determine preferred puzzle frequency"""
        puzzle_interest = self.state["preferences"]["puzzle_interest"]

        if puzzle_interest > 0.7:
            return "high"
        elif puzzle_interest < 0.3:
            return "low"
        else:
            return "medium"

    def _determine_pacing(self) -> str:
        """Determine preferred overall pacing"""
        return self.state["preferences"]["pacing_preference"]

    def _determine_preferred_risk(self) -> str:
        """Determine preferred risk level"""
        risk_tolerance = self.state["preferences"]["risk_tolerance"]

        if risk_tolerance > 0.7:
            return "high"
        elif risk_tolerance < 0.3:
            return "low"
        else:
            return "medium"

    async def _generate_personalized_suggestions(self, context: Dict) -> List[str]:
        """Generate personalized suggestions based on player model"""

        suggestions = []
        prefs = self.state["preferences"]

        # Base suggestions on preferences
        if prefs["combat_enthusiasm"] > 0.6:
            suggestions.append("Look for combat opportunities")

        if prefs["exploration_desire"] > 0.6:
            suggestions.append("Explore your surroundings thoroughly")

        if prefs["roleplay_depth"] > 0.6:
            suggestions.append("Engage in deeper conversation")

        if prefs["puzzle_interest"] > 0.6:
            suggestions.append("Look for puzzles or mysteries to solve")

        # Add variety based on recent patterns
        recent_types = [a["type"] for a in self.state["action_history"][-5:]]
        if len(set(recent_types)) <= 2:  # Low variety
            unused_types = set(["combat", "dialogue", "exploration", "magic"]) - set(recent_types)
            if unused_types:
                suggestions.append(f"Try a different approach ({list(unused_types)[0]} action)")

        return suggestions[:3]  # Return top 3

    def _predict_engagement(self, action: Dict, context: Dict) -> Dict[str, Any]:
        """Predict player engagement for the session"""

        current_engagement = self._calculate_recent_engagement()
        action_analysis = self._analyze_action_type(action["action"])

        # Predict engagement trend
        recent_engagement = self.state["session_metrics"]["engagement_scores"][-5:]
        if len(recent_engagement) >= 3:
            trend = "increasing" if recent_engagement[-1] > recent_engagement[0] else "decreasing"
        else:
            trend = "stable"

        return {
            "current_level": current_engagement,
            "trend": trend,
            "predicted_next": min(1.0, current_engagement + 0.1 if action_analysis["creativity"] == "high" else current_engagement),
            "recommendations": self._get_engagement_recommendations(current_engagement)
        }

    def _get_engagement_recommendations(self, current_engagement: float) -> List[str]:
        """Get recommendations to improve engagement"""

        recommendations = []

        if current_engagement < 0.4:
            recommendations.extend([
                "Introduce more variety in challenges",
                "Increase stakes or tension",
                "Offer more meaningful choices"
            ])
        elif current_engagement > 0.8:
            recommendations.extend([
                "Maintain current approach",
                "Consider building toward climax"
            ])

        return recommendations

    async def reset_session_metrics(self):
        """Reset session-specific metrics"""
        self.state["session_metrics"] = {
            "engagement_scores": [],
            "response_times": [],
            "action_variety": []
        }
        await self.save_state()

    def get_player_summary(self) -> Dict[str, Any]:
        """Get comprehensive player model summary"""

        recent_actions = self.state["action_history"][-10:]
        action_types = [a["type"] for a in recent_actions]
        type_distribution = {t: action_types.count(t) for t in set(action_types)}

        return {
            "preferences": self.state["preferences"],
            "total_actions": len(self.state["action_history"]),
            "recent_action_distribution": type_distribution,
            "current_engagement": self._calculate_recent_engagement(),
            "play_patterns": self.state["play_patterns"],
            "session_metrics": {
                "actions_this_session": len(self.state["session_metrics"]["engagement_scores"]),
                "avg_engagement": self._calculate_recent_engagement()
            }
        }

    def _should_process_action(self, action: Dict, context: Dict) -> bool:
        """Player model processes all actions for learning"""
        return True