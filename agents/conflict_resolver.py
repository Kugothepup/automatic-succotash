from typing import Dict, List, Tuple, Optional
from models.schemas import AgentResponse
import structlog

logger = structlog.get_logger()

class ConflictResolver:
    """Resolves conflicts between agent responses"""

    def __init__(self):
        # Resolution rules for different conflict types
        self.resolution_rules = {
            "combat_vs_narrative": "combat",  # Combat mechanics take precedence
            "rules_vs_story": "rules",        # Rules override story for consistency
            "character_vs_world": "character", # Character interactions override environment
            "player_model_vs_others": "others" # Player model provides metadata, doesn't override
        }

        # Agent priority hierarchy for general conflicts
        self.agent_priority = {
            "rules": 4,      # Highest priority - game mechanics
            "character": 3,   # High priority - NPC/dialogue
            "story_world": 2, # Medium priority - narrative/environment
            "player_model": 1 # Lowest priority - provides adaptations only
        }

    async def resolve(self, responses: Dict[str, AgentResponse], context: Dict) -> Dict[str, AgentResponse]:
        """Resolve conflicts between agent responses"""

        if len(responses) <= 1:
            return responses

        # Detect conflicts
        conflicts = self.detect_conflicts(responses)

        if not conflicts:
            return responses

        logger.info("Resolving agent conflicts",
                   conflicts=len(conflicts),
                   agents=list(responses.keys()),
                   campaign_id=context.get("campaign_id"))

        resolved = responses.copy()

        for conflict in conflicts:
            agent1, agent2, conflict_type = conflict

            # Determine winner based on rules and context
            winner = self.determine_winner(
                agent1, responses[agent1],
                agent2, responses[agent2],
                conflict_type, context
            )

            # Adjust confidence of losing response
            if winner == agent1:
                resolved[agent2] = self._reduce_confidence(resolved[agent2], 0.5)
                logger.debug("Conflict resolved", winner=agent1, loser=agent2, type=conflict_type)
            else:
                resolved[agent1] = self._reduce_confidence(resolved[agent1], 0.5)
                logger.debug("Conflict resolved", winner=agent2, loser=agent1, type=conflict_type)

        return resolved

    def detect_conflicts(self, responses: Dict[str, AgentResponse]) -> List[Tuple[str, str, str]]:
        """Detect logical conflicts between responses"""

        conflicts = []
        agent_pairs = self._get_agent_pairs(list(responses.keys()))

        for agent1, agent2 in agent_pairs:
            response1 = responses[agent1]
            response2 = responses[agent2]

            # Skip if either response has very low confidence (likely not relevant)
            if response1.confidence < 0.3 or response2.confidence < 0.3:
                continue

            # Detect specific conflict types
            conflict_type = self._identify_conflict_type(agent1, agent2, response1, response2)

            if conflict_type:
                conflicts.append((agent1, agent2, conflict_type))

        return conflicts

    def _get_agent_pairs(self, agents: List[str]) -> List[Tuple[str, str]]:
        """Get all pairs of agents for conflict checking"""
        pairs = []
        for i, agent1 in enumerate(agents):
            for agent2 in agents[i + 1:]:
                pairs.append((agent1, agent2))
        return pairs

    def _identify_conflict_type(self, agent1: str, agent2: str,
                               response1: AgentResponse, response2: AgentResponse) -> Optional[str]:
        """Identify the type of conflict between two responses"""

        # Rules vs Story conflicts
        if (agent1 == "rules" and agent2 == "story_world") or (agent1 == "story_world" and agent2 == "rules"):
            if self._has_impossibility_conflict(response1, response2):
                return "rules_vs_story"

        # Combat vs Narrative conflicts
        if self._is_combat_response(response1) and self._is_narrative_response(response2):
            return "combat_vs_narrative"

        # Character vs World conflicts
        if (agent1 == "character" and agent2 == "story_world") or (agent1 == "story_world" and agent2 == "character"):
            if self._has_agency_conflict(response1, response2):
                return "character_vs_world"

        # Factual conflicts
        if self._has_factual_conflict(response1, response2):
            return "factual_conflict"

        # Tone/mood conflicts
        if self._has_tone_conflict(response1, response2):
            return "tone_conflict"

        return None

    def _has_impossibility_conflict(self, response1: AgentResponse, response2: AgentResponse) -> bool:
        """Check for impossibility conflicts (rules say no, story says yes)"""

        content1 = response1.content.lower()
        content2 = response2.content.lower()

        # Rules agent says impossible/fails
        impossible_keywords = ["impossible", "fails", "cannot", "doesn't work", "blocked", "prevented"]
        success_keywords = ["succeeds", "works", "accomplishes", "achieves", "manages to"]

        rules_says_no = any(keyword in content1 for keyword in impossible_keywords)
        story_says_yes = any(keyword in content2 for keyword in success_keywords)

        rules_says_yes = any(keyword in content1 for keyword in success_keywords)
        story_says_no = any(keyword in content2 for keyword in impossible_keywords)

        return (rules_says_no and story_says_yes) or (rules_says_yes and story_says_no)

    def _is_combat_response(self, response: AgentResponse) -> bool:
        """Check if response is primarily about combat"""
        combat_indicators = response.metadata.get("combat", False) or \
                          "combat" in response.metadata.get("tags", []) or \
                          any(word in response.content.lower() for word in ["attack", "damage", "hit", "miss", "initiative"])
        return combat_indicators

    def _is_narrative_response(self, response: AgentResponse) -> bool:
        """Check if response is primarily narrative"""
        narrative_indicators = "narrative" in response.metadata.get("tags", []) or \
                             response.metadata.get("scene_elements") or \
                             len(response.content) > 100  # Longer responses tend to be narrative
        return narrative_indicators

    def _has_agency_conflict(self, response1: AgentResponse, response2: AgentResponse) -> bool:
        """Check for conflicts about who controls what happens"""

        # Look for competing descriptions of NPC/character actions
        content1 = response1.content.lower()
        content2 = response2.content.lower()

        npc_action_words = ["says", "does", "moves", "attacks", "casts", "responds"]

        response1_has_npc_actions = any(word in content1 for word in npc_action_words)
        response2_has_npc_actions = any(word in content2 for word in npc_action_words)

        # Both trying to control NPCs/characters
        return response1_has_npc_actions and response2_has_npc_actions

    def _has_factual_conflict(self, response1: AgentResponse, response2: AgentResponse) -> bool:
        """Check for direct factual contradictions"""

        # This is simplified - in practice would need more sophisticated NLP
        content1 = response1.content.lower()
        content2 = response2.content.lower()

        # Look for direct contradictions
        contradictory_pairs = [
            (["door is open", "door opens"], ["door is closed", "door is locked"]),
            (["npc agrees", "npc accepts"], ["npc refuses", "npc declines"]),
            (["light", "bright", "illuminated"], ["dark", "dim", "shadowy"]),
        ]

        for positive_terms, negative_terms in contradictory_pairs:
            has_positive_1 = any(term in content1 for term in positive_terms)
            has_negative_1 = any(term in content1 for term in negative_terms)
            has_positive_2 = any(term in content2 for term in positive_terms)
            has_negative_2 = any(term in content2 for term in negative_terms)

            if (has_positive_1 and has_negative_2) or (has_negative_1 and has_positive_2):
                return True

        return False

    def _has_tone_conflict(self, response1: AgentResponse, response2: AgentResponse) -> bool:
        """Check for conflicts in tone or atmosphere"""

        # Get atmosphere/mood from metadata
        atmosphere1 = response1.metadata.get("atmosphere", "neutral")
        atmosphere2 = response2.metadata.get("atmosphere", "neutral")

        conflicting_atmospheres = [
            ("cheerful", "ominous"),
            ("peaceful", "tense"),
            ("safe", "dangerous"),
            ("friendly", "hostile")
        ]

        for atm1, atm2 in conflicting_atmospheres:
            if (atmosphere1 == atm1 and atmosphere2 == atm2) or \
               (atmosphere1 == atm2 and atmosphere2 == atm1):
                return True

        return False

    def determine_winner(self, agent1: str, response1: AgentResponse,
                        agent2: str, response2: AgentResponse,
                        conflict_type: str, context: Dict) -> str:
        """Determine which agent response should take precedence"""

        # Check explicit resolution rules first
        rule_key = f"{agent1}_vs_{agent2}"
        if rule_key in self.resolution_rules:
            winner_agent = self.resolution_rules[rule_key]
            return agent1 if winner_agent == agent1 else agent2

        # Reverse check
        rule_key = f"{agent2}_vs_{agent1}"
        if rule_key in self.resolution_rules:
            winner_agent = self.resolution_rules[rule_key]
            return agent2 if winner_agent == agent2 else agent1

        # Context-specific rules
        if conflict_type == "rules_vs_story":
            return "rules"  # Rules always win for consistency

        if conflict_type == "combat_vs_narrative":
            if context.get("combat_active"):
                return agent1 if self._is_combat_response(response1) else agent2
            else:
                return agent1 if self._is_narrative_response(response1) else agent2

        if conflict_type == "character_vs_world":
            return "character"  # Characters win agency conflicts

        # Fall back to agent priority
        priority1 = self.agent_priority.get(agent1, 0)
        priority2 = self.agent_priority.get(agent2, 0)

        if priority1 > priority2:
            return agent1
        elif priority2 > priority1:
            return agent2

        # Final fallback to confidence
        if response1.confidence > response2.confidence:
            return agent1
        else:
            return agent2

    def _reduce_confidence(self, response: AgentResponse, factor: float) -> AgentResponse:
        """Reduce confidence of a response"""
        return AgentResponse(
            content=response.content,
            confidence=response.confidence * factor,
            processing_time=response.processing_time,
            metadata={**response.metadata, "confidence_reduced": True},
            suggestions=response.suggestions,
            agent_name=response.agent_name
        )

    def merge_compatible_responses(self, responses: Dict[str, AgentResponse]) -> Optional[str]:
        """Merge compatible responses into a single narrative"""

        if len(responses) <= 1:
            return None

        # Only merge if no conflicts
        conflicts = self.detect_conflicts(responses)
        if conflicts:
            return None

        # Sort by confidence and priority
        sorted_responses = sorted(
            responses.items(),
            key=lambda x: (self.agent_priority.get(x[0], 0), x[1].confidence),
            reverse=True
        )

        # Combine content from high-confidence responses
        combined_parts = []
        for agent_name, response in sorted_responses:
            if response.confidence > 0.5 and response.content.strip():
                combined_parts.append(response.content.strip())

        if len(combined_parts) <= 1:
            return None

        # Simple merge - in practice might use LLM to merge more naturally
        return " ".join(combined_parts)

    def get_conflict_summary(self, conflicts: List[Tuple[str, str, str]]) -> Dict[str, int]:
        """Get summary of conflict types for monitoring"""

        conflict_summary = {}
        for _, _, conflict_type in conflicts:
            conflict_summary[conflict_type] = conflict_summary.get(conflict_type, 0) + 1

        return conflict_summary