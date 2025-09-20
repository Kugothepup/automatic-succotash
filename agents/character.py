from .base import BaseAgent, AgentResponse
import json
from typing import Dict, Any, List, Optional
import structlog

logger = structlog.get_logger()

class CharacterAgent(BaseAgent):
    """Unified Character agent handling NPCs, dialogue, and combat interactions"""

    def __init__(self, campaign_id: str, db_client, llm_client, cache_client):
        super().__init__("character", campaign_id, db_client, llm_client, cache_client)

        # Initialize default state
        self.state = {
            "active_npcs": {},
            "npc_states": {},
            "combat_participants": [],
            "initiative_order": [],
            "current_conversation": None,
            "relationship_changes": {}
        }

        # NPC personality templates
        self.personality_templates = self._load_personality_templates()

    def _load_personality_templates(self) -> Dict[str, Any]:
        """Load NPC personality templates"""
        return {
            "friendly": {
                "traits": ["helpful", "optimistic", "trusting"],
                "response_style": "warm and welcoming",
                "default_mood": "cheerful"
            },
            "suspicious": {
                "traits": ["cautious", "paranoid", "defensive"],
                "response_style": "guarded and questioning",
                "default_mood": "wary"
            },
            "aggressive": {
                "traits": ["hostile", "confrontational", "quick-tempered"],
                "response_style": "challenging and direct",
                "default_mood": "irritated"
            },
            "mysterious": {
                "traits": ["secretive", "enigmatic", "knowledgeable"],
                "response_style": "cryptic and intriguing",
                "default_mood": "neutral"
            },
            "scholarly": {
                "traits": ["intelligent", "curious", "methodical"],
                "response_style": "thoughtful and precise",
                "default_mood": "contemplative"
            }
        }

    def _get_relevant_context(self, context: Dict) -> Dict:
        """Extract relevant context for caching"""
        return {
            "location": context.get("location"),
            "combat_active": context.get("combat_active", False),
            "active_npcs": list(self.state.get("active_npcs", {}).keys()),
            "conversation_active": self.state.get("current_conversation") is not None
        }

    async def _process_internal(self, action: Dict, context: Dict) -> AgentResponse:
        """Handle character interactions and combat"""

        action_type = self._classify_action_type(action["action"])

        # Route to appropriate handler
        if context.get("combat_active"):
            return await self._handle_combat(action, context)
        elif self._is_social_action(action_type):
            return await self._handle_social(action, context)
        elif self._is_character_relevant(action, context):
            return await self._handle_character_reaction(action, context)
        else:
            # Low confidence - not character-relevant
            return AgentResponse(
                content="",
                confidence=0.1,
                metadata={"reason": "not_character_relevant"}
            )

    async def _fallback_processing(self, action: Dict, context: Dict) -> AgentResponse:
        """Quick fallback for character interactions"""
        action_type = self._classify_action_type(action["action"])

        if context.get("combat_active"):
            return AgentResponse(
                content="The battle continues around you with allies and enemies reacting to the action.",
                confidence=0.6,
                metadata={"fallback": "combat"}
            )
        elif self._is_social_action(action_type):
            return AgentResponse(
                content="The NPCs around you react to your words, their expressions changing.",
                confidence=0.6,
                metadata={"fallback": "social"}
            )
        else:
            return AgentResponse(
                content="",
                confidence=0.3,
                metadata={"fallback": "minimal"}
            )

    async def _handle_social(self, action: Dict, context: Dict) -> AgentResponse:
        """Handle NPC dialogue and social interactions"""

        # Identify target NPC
        target_npc = await self._identify_target_npc(action["action"], context)

        if not target_npc:
            # No specific NPC found, create general social response
            return await self._handle_general_social(action, context)

        # Get or create NPC data
        npc_data = await self._get_or_create_npc(target_npc, context)
        npc_state = self.state["npc_states"].get(target_npc["id"], {})

        # Build dialogue prompt
        prompt = self._build_dialogue_prompt(action, npc_data, npc_state, context)

        # Generate response
        response_text = await self.llm.generate(
            prompt,
            temperature=0.9,
            max_tokens=250
        )

        # Parse response
        response_data = self._parse_json_response(response_text)

        # Update NPC state
        await self._update_npc_state(target_npc["id"], action, response_data, context)

        # Track conversation
        self.state["current_conversation"] = {
            "npc_id": target_npc["id"],
            "started_scene": context.get("scene_count", 0),
            "turns": self.state.get("current_conversation", {}).get("turns", 0) + 1
        }

        return AgentResponse(
            content=response_data.get("dialogue", response_text),
            confidence=0.95,
            metadata={
                "npc_id": target_npc["id"],
                "npc_name": npc_data.get("name", "Unknown"),
                "mood_change": response_data.get("mood_change"),
                "relationship_change": response_data.get("relationship_change", 0),
                "dialogue": True
            },
            suggestions=response_data.get("conversation_options", [])
        )

    async def _handle_combat(self, action: Dict, context: Dict) -> AgentResponse:
        """Handle combat reactions from NPCs and enemies"""

        action_type = self._classify_action_type(action["action"])
        participants = self.state.get("combat_participants", [])

        if not participants:
            return AgentResponse(content="", confidence=0.1)

        # Build combat prompt
        prompt = self._build_combat_prompt(action, participants, context)

        # Generate combat response
        response_text = await self.llm.generate(
            prompt,
            temperature=0.7,
            max_tokens=200
        )

        response_data = self._parse_json_response(response_text)

        # Update combat state
        await self._update_combat_state(action, response_data, context)

        return AgentResponse(
            content=response_data.get("reaction", response_text),
            confidence=0.9,
            metadata={
                "combat": True,
                "participants_affected": response_data.get("participants_affected", []),
                "tactical_situation": response_data.get("tactical_situation")
            },
            suggestions=response_data.get("tactical_options", [])
        )

    async def _handle_character_reaction(self, action: Dict, context: Dict) -> AgentResponse:
        """Handle general character reactions to non-social actions"""

        active_npcs = list(self.state.get("active_npcs", {}).keys())
        if not active_npcs:
            return AgentResponse(content="", confidence=0.2)

        # Build reaction prompt for general actions
        prompt = f"""As the Character agent, describe how NPCs react to this player action:

Action: {action["action"]}
Location: {context.get("location", "unknown")}
Active NPCs: {active_npcs}

Provide brief reactions from 1-2 most relevant NPCs. Focus on:
- How they perceive the action
- Any immediate responses or comments
- Changes in their behavior/attitude

Keep responses natural and in-character. Format as JSON:
{{
    "reaction": "Brief description of NPC reactions",
    "npc_comments": ["Optional direct quotes from NPCs"],
    "mood_shifts": {{"npc_id": "new_mood"}}
}}
"""

        response_text = await self.llm.generate(prompt, temperature=0.8)
        response_data = self._parse_json_response(response_text)

        return AgentResponse(
            content=response_data.get("reaction", ""),
            confidence=0.7,
            metadata={
                "npc_reactions": True,
                "mood_shifts": response_data.get("mood_shifts", {})
            }
        )

    def _build_dialogue_prompt(self, action: Dict, npc_data: Dict,
                              npc_state: Dict, context: Dict) -> str:
        """Build dialogue prompt for NPC interaction"""

        personality = npc_data.get("personality", {})
        current_mood = npc_state.get("mood", personality.get("default_mood", "neutral"))
        relationship = npc_state.get("relationship_level", 0)

        # Get conversation history
        conversation_history = npc_state.get("conversation_history", [])
        recent_history = conversation_history[-3:] if conversation_history else []

        return f"""Generate an in-character dialogue response for this NPC:

NPC: {npc_data.get("name", "Unknown")}
Personality Type: {npc_data.get("personality_type", "neutral")}
Traits: {personality.get("traits", [])}
Current Mood: {current_mood}
Relationship with Player: {relationship} (-5 hostile to +5 friendly)

Player Action/Speech: {action["action"]}
Location: {context.get("location", "unknown")}

Recent Conversation:
{json.dumps(recent_history, indent=2) if recent_history else "No recent conversation"}

NPC Background:
{npc_data.get("background", "Standard NPC")}

Generate a response that:
1. Reflects the NPC's personality and current mood
2. Considers their relationship with the player
3. Responds appropriately to the player's action/words
4. Advances the conversation naturally

Format as JSON:
{{
    "dialogue": "Direct speech and brief action description",
    "mood_change": "new_mood (if changed)",
    "relationship_change": -1 to 1 (relationship impact),
    "conversation_options": ["suggested player response 1", "suggested player response 2"],
    "reveals_information": "any new information revealed",
    "requests_action": "any action the NPC wants from player"
}}
"""

    def _build_combat_prompt(self, action: Dict, participants: List,
                            context: Dict) -> str:
        """Build combat reaction prompt"""

        return f"""As the Character agent in combat, describe how NPCs/enemies react to this action:

Player Action: {action["action"]}
Combat Participants: {participants}
Location: {context.get("location", "battlefield")}

Describe:
1. How enemies/allies react tactically
2. Any immediate counteractions or responses
3. Changes in the battlefield situation
4. NPC dialogue (if appropriate for combat)

Keep it dynamic and tactical. Format as JSON:
{{
    "reaction": "Description of NPC/enemy reactions",
    "participants_affected": ["list of affected characters"],
    "tactical_situation": "how the battlefield changed",
    "npc_actions": ["specific actions taken by NPCs"],
    "tactical_options": ["suggested tactical responses for player"]
}}
"""

    async def _identify_target_npc(self, action: str, context: Dict) -> Optional[Dict]:
        """Identify which NPC the player is targeting"""

        # Get NPCs in current location
        location = context.get("location")
        if location:
            npcs = await self.db.get_characters_in_location(self.campaign_id, location)
            npc_list = [npc for npc in npcs if npc["character_type"] == "npc"]

            # Simple name matching
            action_lower = action.lower()
            for npc in npc_list:
                npc_name = npc["name"].lower()
                if npc_name in action_lower or any(word in action_lower for word in npc_name.split()):
                    return npc

            # Return first NPC if no specific match but action is social
            if npc_list and self._is_social_action(self._classify_action_type(action)):
                return npc_list[0]

        return None

    async def _get_or_create_npc(self, npc_info: Dict, context: Dict) -> Dict:
        """Get existing NPC data or create new NPC"""

        if "id" in npc_info:
            existing = await self.db.get_character(npc_info["id"])
            if existing:
                return existing["character_data"]

        # Create new NPC data
        return {
            "name": npc_info.get("name", "Unnamed NPC"),
            "personality_type": "friendly",  # Default
            "background": "A local resident",
            "location": context.get("location", "unknown")
        }

    async def _update_npc_state(self, npc_id: str, action: Dict,
                               response_data: Dict, context: Dict):
        """Update NPC state based on interaction"""

        if npc_id not in self.state["npc_states"]:
            self.state["npc_states"][npc_id] = {
                "mood": "neutral",
                "relationship_level": 0,
                "conversation_history": [],
                "last_interaction": None
            }

        npc_state = self.state["npc_states"][npc_id]

        # Update mood
        if "mood_change" in response_data and response_data["mood_change"]:
            npc_state["mood"] = response_data["mood_change"]

        # Update relationship
        relationship_change = response_data.get("relationship_change", 0)
        npc_state["relationship_level"] = max(-5, min(5,
            npc_state["relationship_level"] + relationship_change))

        # Add to conversation history
        npc_state["conversation_history"].append({
            "player_action": action["action"],
            "npc_response": response_data.get("dialogue", ""),
            "scene": context.get("scene_count", 0)
        })

        # Keep only recent history
        if len(npc_state["conversation_history"]) > 10:
            npc_state["conversation_history"] = npc_state["conversation_history"][-10:]

        npc_state["last_interaction"] = context.get("timestamp")

    async def _update_combat_state(self, action: Dict, response_data: Dict, context: Dict):
        """Update combat state"""

        participants_affected = response_data.get("participants_affected", [])
        for participant in participants_affected:
            if participant not in self.state.get("combat_participants", []):
                if "combat_participants" not in self.state:
                    self.state["combat_participants"] = []
                self.state["combat_participants"].append(participant)

        # Log combat event
        await self.db.log_event(
            self.campaign_id,
            "combat_action",
            {
                "player_action": action["action"],
                "npc_reactions": response_data,
                "participants": self.state["combat_participants"]
            },
            agent_name=self.name
        )

    def _is_social_action(self, action_type: str) -> bool:
        """Check if action is social/dialogue-based"""
        return action_type in ["dialogue", "social"]

    def _is_character_relevant(self, action: Dict, context: Dict) -> bool:
        """Check if action is relevant to characters"""
        action_type = self._classify_action_type(action["action"])

        # Character agent is relevant for most actions if NPCs are present
        if self.state.get("active_npcs") or context.get("combat_active"):
            return True

        # Skip pure exploration/rules actions
        if action_type in ["exploration", "rules"]:
            return False

        return True

    async def _handle_general_social(self, action: Dict, context: Dict) -> AgentResponse:
        """Handle social actions without specific NPC target"""

        location = context.get("location", "area")

        return AgentResponse(
            content=f"Your words echo through the {location}, but no one specific responds.",
            confidence=0.4,
            metadata={"general_social": True}
        )

    async def add_npc(self, npc_data: Dict, location: str = None) -> str:
        """Add new NPC to the campaign"""

        character_id = await self.db.create_character(
            self.campaign_id,
            {
                **npc_data,
                "type": "npc",
                "location": location
            }
        )

        # Add to active NPCs
        self.state["active_npcs"][character_id] = {
            "name": npc_data.get("name", "Unknown"),
            "location": location,
            "added_scene": self.state.get("scene_count", 0)
        }

        await self.save_state()
        return character_id

    async def remove_npc(self, npc_id: str):
        """Remove NPC from active list"""

        if npc_id in self.state.get("active_npcs", {}):
            del self.state["active_npcs"][npc_id]

        if npc_id in self.state.get("npc_states", {}):
            del self.state["npc_states"][npc_id]

        await self.save_state()

    def get_npc_summary(self, npc_id: str) -> Dict[str, Any]:
        """Get summary of NPC state"""

        npc_state = self.state.get("npc_states", {}).get(npc_id, {})
        active_npc = self.state.get("active_npcs", {}).get(npc_id, {})

        return {
            "name": active_npc.get("name", "Unknown"),
            "mood": npc_state.get("mood", "neutral"),
            "relationship_level": npc_state.get("relationship_level", 0),
            "location": active_npc.get("location"),
            "conversation_turns": len(npc_state.get("conversation_history", [])),
            "last_interaction": npc_state.get("last_interaction")
        }

    async def start_combat(self, participants: List[str]):
        """Initialize combat with participants"""

        self.state["combat_participants"] = participants
        self.state["initiative_order"] = participants  # Simple order for now

        await self.save_state()
        logger.info("Combat started", participants=participants, campaign_id=self.campaign_id)

    async def end_combat(self):
        """End combat and clean up"""

        self.state["combat_participants"] = []
        self.state["initiative_order"] = []

        await self.save_state()
        logger.info("Combat ended", campaign_id=self.campaign_id)