from .base import BaseAgent, AgentResponse
import json
from typing import Dict, Any, List
import structlog

logger = structlog.get_logger()

class StoryWorldAgent(BaseAgent):
    """Merged Narrative and World agent for story progression and environment"""

    def __init__(self, campaign_id: str, db_client, llm_client, cache_client):
        super().__init__("story_world", campaign_id, db_client, llm_client, cache_client)

        # Initialize default state
        self.state = {
            "current_scene": None,
            "tension_level": 0.5,
            "active_threads": [],
            "unresolved_elements": [],
            "scene_count": 0,
            "location_history": [],
            "weather": "clear",
            "time_of_day": "day",
            "atmosphere": "neutral"
        }

        # Story arc management
        self.story_templates = self._load_story_templates()

    def _load_story_templates(self) -> Dict[str, Any]:
        """Load story templates for different scenarios"""
        return {
            "exploration": {
                "tension_range": (0.3, 0.7),
                "keywords": ["discover", "find", "explore", "search", "look"],
                "response_style": "descriptive"
            },
            "combat": {
                "tension_range": (0.7, 1.0),
                "keywords": ["attack", "fight", "defend", "strike"],
                "response_style": "action"
            },
            "dialogue": {
                "tension_range": (0.2, 0.6),
                "keywords": ["talk", "say", "ask", "tell"],
                "response_style": "conversational"
            },
            "mystery": {
                "tension_range": (0.4, 0.8),
                "keywords": ["investigate", "clue", "mystery", "secret"],
                "response_style": "mysterious"
            }
        }

    def _get_relevant_context(self, context: Dict) -> Dict:
        """Extract relevant context for caching"""
        return {
            "location": context.get("location"),
            "combat_active": context.get("combat_active", False),
            "tension_level": self.state.get("tension_level", 0.5),
            "scene_count": self.state.get("scene_count", 0),
            "time_of_day": context.get("time_of_day", self.state.get("time_of_day"))
        }

    async def _process_internal(self, action: Dict, context: Dict) -> AgentResponse:
        """Process action from narrative and world perspective"""

        # Get recent events for continuity
        recent_events = await self._get_recent_context(limit=5)

        # Determine action type and appropriate response style
        action_type = self._classify_action_type(action["action"])
        response_style = self._get_response_style(action_type)

        # Check for unresolved narrative elements
        narrative_needs = self._get_narrative_needs()

        # Build comprehensive prompt
        prompt = self._build_story_prompt(action, context, recent_events, narrative_needs, response_style)

        # Generate response
        response_text = await self.llm.generate(
            prompt,
            temperature=0.8,
            max_tokens=300
        )

        # Parse structured output
        response_data = self._parse_json_response(response_text)

        # Update state based on response
        await self._update_story_state(action, response_data, context)

        return AgentResponse(
            content=response_data.get("description", response_text),
            confidence=0.9,
            metadata={
                "scene_elements": response_data.get("scene_elements", []),
                "tension_delta": response_data.get("tension_delta", 0),
                "introduced_elements": response_data.get("introduced_elements", []),
                "atmosphere": response_data.get("atmosphere", self.state.get("atmosphere")),
                "location_change": response_data.get("location_change", False)
            },
            suggestions=response_data.get("future_hooks", [])
        )

    async def _fallback_processing(self, action: Dict, context: Dict) -> AgentResponse:
        """Quick template-based response"""

        action_type = self._classify_action_type(action["action"])
        location = context.get("location", "area")

        # Use simple templates based on action type and current state
        templates = {
            "exploration": f"You explore the {location}. The environment reveals new details as you investigate.",
            "combat": f"The {location} becomes a battlefield as action erupts around you.",
            "dialogue": f"The conversation unfolds in the {location}, drawing attention from the surroundings.",
            "movement": f"You move through the {location}, the environment shifting around you.",
            "general": f"Your action in the {location} has consequences that ripple through the world."
        }

        content = templates.get(action_type, templates["general"])

        return AgentResponse(
            content=content,
            confidence=0.6,
            metadata={"template_used": action_type, "fallback": True}
        )

    def _build_story_prompt(self, action: Dict, context: Dict,
                           recent_events: List, narrative_needs: Dict,
                           response_style: str) -> str:
        """Build comprehensive story prompt"""

        return f"""As the Story and World agent for a D&D campaign, respond to this player action with rich environmental storytelling.

Action: {action["action"]}
Current Location: {context.get("location", "unknown area")}
Time of Day: {self.state.get("time_of_day", "day")}
Weather: {self.state.get("weather", "clear")}
Current Atmosphere: {self.state.get("atmosphere", "neutral")}

Story State:
- Tension Level: {self.state["tension_level"]} (0.0 = calm, 1.0 = maximum tension)
- Scene Count: {self.state["scene_count"]}
- Active Story Threads: {self.state["active_threads"]}
- Unresolved Elements: {self.state["unresolved_elements"]}

Recent Events Context:
{json.dumps([event.get("data", {}) for event in recent_events], indent=2)}

Narrative Needs:
- Pacing: {narrative_needs.get("pacing", "normal")}
- Tension Adjustment: {narrative_needs.get("tension_adjustment", 0)}
- Elements to Address: {narrative_needs.get("elements_to_resolve", [])}

Response Style: {response_style}

Provide a response that:
1. Describes how the world/environment reacts to the action (2-3 sentences)
2. Advances the narrative appropriately
3. Maintains immersion and consistency
4. Suggests future possibilities or hooks

Format as JSON:
{{
    "description": "Full environmental and narrative response",
    "scene_elements": ["new_element1", "new_element2"],
    "tension_delta": -0.2 to 0.2,
    "introduced_elements": ["element_that_needs_future_payoff"],
    "atmosphere": "neutral/tense/mysterious/exciting/ominous",
    "location_change": true/false,
    "future_hooks": ["possible_development1", "possible_development2"]
}}

Focus on:
- Vivid, immersive descriptions
- Environmental consequences of actions
- Opportunities for player agency
- Building on existing story elements
"""

    def _get_response_style(self, action_type: str) -> str:
        """Get appropriate response style for action type"""
        template = self.story_templates.get(action_type)
        if template:
            return template["response_style"]
        return "balanced"

    def _get_narrative_needs(self) -> Dict[str, Any]:
        """Determine current narrative needs"""
        needs = {
            "pacing": "normal",
            "tension_adjustment": 0,
            "elements_to_resolve": [],
            "suggested_developments": []
        }

        scene_count = self.state.get("scene_count", 0)
        tension = self.state.get("tension_level", 0.5)

        # Pacing based on scene count
        if scene_count < 3:
            needs["pacing"] = "building"
            needs["tension_adjustment"] = 0.1
        elif scene_count > 12:
            needs["pacing"] = "climactic"
            needs["tension_adjustment"] = 0.2
        elif tension < 0.3:
            needs["pacing"] = "escalating"
            needs["tension_adjustment"] = 0.15

        # Check for overdue story elements
        unresolved = self.state.get("unresolved_elements", [])
        if len(unresolved) > 3:
            needs["elements_to_resolve"] = unresolved[:2]  # Address top 2

        return needs

    async def _update_story_state(self, action: Dict, response_data: Dict, context: Dict):
        """Update story state based on response"""

        # Update tension level
        tension_delta = response_data.get("tension_delta", 0)
        new_tension = max(0.0, min(1.0, self.state["tension_level"] + tension_delta))
        self.state["tension_level"] = new_tension

        # Increment scene count
        self.state["scene_count"] = self.state.get("scene_count", 0) + 1

        # Update atmosphere
        if "atmosphere" in response_data:
            self.state["atmosphere"] = response_data["atmosphere"]

        # Track location changes
        current_location = context.get("location")
        if current_location and current_location not in self.state.get("location_history", []):
            if "location_history" not in self.state:
                self.state["location_history"] = []
            self.state["location_history"].append(current_location)

        # Add new story elements that need tracking
        introduced = response_data.get("introduced_elements", [])
        for element in introduced:
            if "unresolved_elements" not in self.state:
                self.state["unresolved_elements"] = []
            self.state["unresolved_elements"].append({
                "element": element,
                "introduced_scene": self.state["scene_count"],
                "importance": 0.5
            })

        # Add scene elements to active threads
        scene_elements = response_data.get("scene_elements", [])
        for element in scene_elements:
            if element not in self.state.get("active_threads", []):
                if "active_threads" not in self.state:
                    self.state["active_threads"] = []
                self.state["active_threads"].append(element)

        # Cleanup old threads (keep last 5)
        if len(self.state.get("active_threads", [])) > 5:
            self.state["active_threads"] = self.state["active_threads"][-5:]

        # Log story event
        await self.db.log_event(
            self.campaign_id,
            "story_update",
            {
                "action": action["action"],
                "response": response_data,
                "tension_level": new_tension,
                "scene_count": self.state["scene_count"],
                "atmosphere": self.state.get("atmosphere")
            },
            agent_name=self.name
        )

    def _should_process_action(self, action: Dict, context: Dict) -> bool:
        """Story world agent processes most actions"""
        action_type = self._classify_action_type(action["action"])

        # Skip if it's purely mechanical/rules-based
        if action_type in ["rules_check", "dice_roll"]:
            return False

        return True

    async def get_agent_suggestions(self, context: Dict) -> List[str]:
        """Get story-based suggestions for player actions"""
        suggestions = []

        # Base suggestions on current story state
        tension = self.state.get("tension_level", 0.5)
        location = context.get("location", "area")
        active_threads = self.state.get("active_threads", [])

        if tension < 0.4:
            suggestions.extend([
                f"Explore the {location} more thoroughly",
                "Look for clues or hidden details",
                "Interact with interesting features"
            ])
        elif tension > 0.7:
            suggestions.extend([
                "Take defensive action",
                "Look for escape routes",
                "Prepare for confrontation"
            ])
        else:
            suggestions.extend([
                f"Investigate the {location}",
                "Advance the current situation",
                "Make a decisive choice"
            ])

        # Add suggestions based on active threads
        for thread in active_threads[:2]:  # Top 2 threads
            suggestions.append(f"Follow up on {thread}")

        return suggestions[:3]  # Return top 3 suggestions

    async def set_scene(self, location: str, atmosphere: str = "neutral",
                       time_of_day: str = None, weather: str = None):
        """Set the current scene context"""
        self.state["current_scene"] = {
            "location": location,
            "atmosphere": atmosphere,
            "set_at_scene": self.state.get("scene_count", 0)
        }

        if time_of_day:
            self.state["time_of_day"] = time_of_day
        if weather:
            self.state["weather"] = weather

        await self.save_state()

    async def resolve_story_element(self, element: str):
        """Mark a story element as resolved"""
        unresolved = self.state.get("unresolved_elements", [])
        self.state["unresolved_elements"] = [
            e for e in unresolved
            if e.get("element") != element
        ]

        await self.save_state()
        logger.info("Story element resolved", element=element, campaign_id=self.campaign_id)

    def get_current_tension(self) -> float:
        """Get current tension level"""
        return self.state.get("tension_level", 0.5)

    def get_scene_summary(self) -> Dict[str, Any]:
        """Get summary of current scene state"""
        return {
            "scene_count": self.state.get("scene_count", 0),
            "tension_level": self.state.get("tension_level", 0.5),
            "atmosphere": self.state.get("atmosphere", "neutral"),
            "active_threads": self.state.get("active_threads", []),
            "unresolved_elements": len(self.state.get("unresolved_elements", [])),
            "current_scene": self.state.get("current_scene")
        }