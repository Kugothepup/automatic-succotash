from .base import BaseAgent, AgentResponse
import json
import re
from typing import Dict, Any, List, Optional, Tuple
import structlog

logger = structlog.get_logger()

class RulesAgent(BaseAgent):
    """Rules agent for D&D mechanics, combat, and adjudication"""

    def __init__(self, campaign_id: str, db_client, llm_client, cache_client):
        super().__init__("rules", campaign_id, db_client, llm_client, cache_client)

        # Initialize default state
        self.state = {
            "combat_active": False,
            "initiative_order": [],
            "current_turn": None,
            "round_number": 0,
            "active_effects": [],
            "difficulty_class_base": 15,
            "house_rules": {},
            "recent_rolls": []
        }

        # Load D&D 5e rules knowledge
        self.rules_knowledge = self._load_rules_knowledge()
        self.dice_patterns = self._compile_dice_patterns()

    def _load_rules_knowledge(self) -> Dict[str, Any]:
        """Load core D&D 5e rules knowledge"""
        return {
            "ability_scores": {
                "STR": "Strength - Physical power",
                "DEX": "Dexterity - Agility and reflexes",
                "CON": "Constitution - Health and stamina",
                "INT": "Intelligence - Reasoning and memory",
                "WIS": "Wisdom - Perception and insight",
                "CHA": "Charisma - Force of personality"
            },
            "skills": {
                "Acrobatics": "DEX", "Animal Handling": "WIS", "Arcana": "INT",
                "Athletics": "STR", "Deception": "CHA", "History": "INT",
                "Insight": "WIS", "Intimidation": "CHA", "Investigation": "INT",
                "Medicine": "WIS", "Nature": "INT", "Perception": "WIS",
                "Performance": "CHA", "Persuasion": "CHA", "Religion": "INT",
                "Sleight of Hand": "DEX", "Stealth": "DEX", "Survival": "WIS"
            },
            "conditions": {
                "blinded": "Cannot see, attacks have disadvantage",
                "charmed": "Cannot attack charmer, charmer has advantage on social checks",
                "deafened": "Cannot hear, automatically fails hearing-based checks",
                "frightened": "Disadvantage on attacks while source is visible",
                "grappled": "Speed becomes 0",
                "incapacitated": "Cannot take actions or reactions",
                "paralyzed": "Incapacitated, fails STR and DEX saves",
                "poisoned": "Disadvantage on attack rolls and ability checks",
                "prone": "Disadvantage on attacks, attacks against have advantage",
                "restrained": "Speed 0, disadvantage on attacks and DEX saves",
                "stunned": "Incapacitated, fails STR and DEX saves",
                "unconscious": "Incapacitated, prone, fails STR and DEX saves"
            },
            "action_types": {
                "action": "Main action in combat",
                "bonus_action": "Quick additional action",
                "reaction": "Response to trigger",
                "movement": "Moving up to speed",
                "free_action": "Minor actions like speaking"
            },
            "difficulty_classes": {
                "trivial": 5,
                "easy": 10,
                "medium": 15,
                "hard": 20,
                "very_hard": 25,
                "nearly_impossible": 30
            }
        }

    def _compile_dice_patterns(self) -> List[re.Pattern]:
        """Compile regex patterns for dice notation"""
        return [
            re.compile(r'(\d*)d(\d+)([+-]\d+)?', re.IGNORECASE),  # XdY+Z format
            re.compile(r'advantage|disadvantage', re.IGNORECASE),
            re.compile(r'dc\s*(\d+)', re.IGNORECASE),  # Difficulty Class
            re.compile(r'(\w+)\s*check', re.IGNORECASE),  # Ability checks
            re.compile(r'(\w+)\s*save', re.IGNORECASE),  # Saving throws
        ]

    def _get_relevant_context(self, context: Dict) -> Dict:
        """Extract relevant context for caching"""
        return {
            "combat_active": context.get("combat_active", self.state.get("combat_active", False)),
            "character_level": context.get("character_level", 1),
            "difficulty_base": self.state.get("difficulty_class_base", 15),
            "house_rules": bool(self.state.get("house_rules"))
        }

    async def _process_internal(self, action: Dict, context: Dict) -> AgentResponse:
        """Process rules and mechanics"""

        action_text = action["action"]
        action_type = self._classify_action_type(action_text)

        # Check if this is a rules-relevant action
        if not self._is_rules_relevant(action_text, context):
            return AgentResponse(
                content="",
                confidence=0.1,
                metadata={"reason": "not_rules_relevant"}
            )

        # Route to appropriate handler
        if self._needs_dice_roll(action_text):
            return await self._handle_dice_action(action, context)
        elif context.get("combat_active") or self.state.get("combat_active"):
            return await self._handle_combat_rules(action, context)
        elif self._is_skill_check(action_text):
            return await self._handle_skill_check(action, context)
        elif self._is_spell_action(action_text):
            return await self._handle_spell_rules(action, context)
        else:
            return await self._handle_general_rules(action, context)

    async def _fallback_processing(self, action: Dict, context: Dict) -> AgentResponse:
        """Quick rules fallback"""

        action_text = action["action"]

        # Simple rule adjudication
        if "attack" in action_text.lower():
            return AgentResponse(
                content="Roll 1d20 + your attack bonus. On a hit, roll damage.",
                confidence=0.7,
                metadata={"fallback": "attack_rules"}
            )
        elif any(word in action_text.lower() for word in ["check", "roll", "test"]):
            return AgentResponse(
                content=f"Roll 1d20 and add the appropriate modifier against DC {self.state.get('difficulty_class_base', 15)}.",
                confidence=0.6,
                metadata={"fallback": "general_check"}
            )
        else:
            return AgentResponse(
                content="",
                confidence=0.3,
                metadata={"fallback": "minimal"}
            )

    async def _handle_dice_action(self, action: Dict, context: Dict) -> AgentResponse:
        """Handle actions that require dice rolls"""

        action_text = action["action"]
        dice_info = self._parse_dice_notation(action_text)

        if not dice_info:
            # Suggest appropriate roll
            dice_info = self._suggest_dice_roll(action_text, context)

        # Build dice prompt
        prompt = self._build_dice_prompt(action, dice_info, context)

        response_text = await self.llm.generate(prompt, temperature=0.3, max_tokens=200)
        response_data = self._parse_json_response(response_text)

        # Simulate dice roll (or use actual dice service)
        roll_result = self._simulate_dice_roll(dice_info)

        # Update state with roll
        await self._record_dice_roll(action_text, dice_info, roll_result)

        return AgentResponse(
            content=response_data.get("result_description", response_text),
            confidence=0.95,
            metadata={
                "dice_roll": True,
                "dice_notation": dice_info.get("notation"),
                "roll_result": roll_result,
                "success": roll_result.get("success"),
                "difficulty_class": dice_info.get("dc")
            },
            suggestions=response_data.get("follow_up_actions", [])
        )

    async def _handle_combat_rules(self, action: Dict, context: Dict) -> AgentResponse:
        """Handle combat mechanics and rules"""

        action_text = action["action"]
        action_type = self._classify_combat_action(action_text)

        prompt = f"""As the Rules agent for D&D 5e combat, adjudicate this action:

Action: {action_text}
Action Type: {action_type}
Combat State:
- Round: {self.state.get('round_number', 1)}
- Initiative Order: {self.state.get('initiative_order', [])}
- Current Turn: {self.state.get('current_turn', 'Unknown')}
- Active Effects: {self.state.get('active_effects', [])}

Provide ruling on:
1. What type of action this requires (action/bonus action/reaction/movement)
2. Any dice rolls needed
3. Rules interactions and mechanics
4. Turn order implications

Format as JSON:
{{
    "action_type_required": "action/bonus_action/reaction/movement/free",
    "dice_rolls_needed": ["1d20+modifier for attack", "damage dice"],
    "rules_explanation": "Brief explanation of applicable rules",
    "success_conditions": "What constitutes success",
    "failure_consequences": "What happens on failure",
    "turn_progression": "how this affects initiative/turn order"
}}
"""

        response_text = await self.llm.generate(prompt, temperature=0.2)
        response_data = self._parse_json_response(response_text)

        # Update combat state if needed
        await self._update_combat_state(action, response_data, context)

        return AgentResponse(
            content=response_data.get("rules_explanation", response_text),
            confidence=0.9,
            metadata={
                "combat_rules": True,
                "action_type": response_data.get("action_type_required"),
                "dice_needed": response_data.get("dice_rolls_needed", []),
                "turn_impact": response_data.get("turn_progression")
            }
        )

    async def _handle_skill_check(self, action: Dict, context: Dict) -> AgentResponse:
        """Handle skill checks and ability checks"""

        action_text = action["action"]
        skill_info = self._identify_skill_check(action_text)

        difficulty = self._determine_difficulty(action_text, context)

        prompt = f"""Adjudicate this skill check for D&D 5e:

Action: {action_text}
Identified Skill: {skill_info.get('skill', 'Unknown')}
Relevant Ability: {skill_info.get('ability', 'Unknown')}
Suggested DC: {difficulty}

Context:
- Location: {context.get('location', 'unknown')}
- Circumstances: {context.get('circumstances', 'normal')}

Provide:
1. Appropriate skill and DC
2. Modifiers for circumstances
3. Success/failure outcomes

Format as JSON:
{{
    "skill_required": "skill name",
    "ability_modifier": "STR/DEX/CON/INT/WIS/CHA",
    "difficulty_class": 15,
    "modifiers": {{"advantage": false, "disadvantage": false, "bonus": 0}},
    "success_outcome": "what happens on success",
    "failure_outcome": "what happens on failure",
    "degrees_of_success": ["critical success", "partial success", "failure", "critical failure"]
}}
"""

        response_text = await self.llm.generate(prompt, temperature=0.4)
        response_data = self._parse_json_response(response_text)

        return AgentResponse(
            content=f"Make a {response_data.get('skill_required', 'ability')} check (DC {response_data.get('difficulty_class', difficulty)})",
            confidence=0.9,
            metadata={
                "skill_check": True,
                "skill": response_data.get("skill_required"),
                "ability": response_data.get("ability_modifier"),
                "dc": response_data.get("difficulty_class"),
                "modifiers": response_data.get("modifiers", {}),
                "outcomes": {
                    "success": response_data.get("success_outcome"),
                    "failure": response_data.get("failure_outcome")
                }
            }
        )

    async def _handle_spell_rules(self, action: Dict, context: Dict) -> AgentResponse:
        """Handle spell casting rules and mechanics"""

        action_text = action["action"]
        spell_info = self._identify_spell(action_text)

        prompt = f"""Adjudicate spell casting for D&D 5e:

Action: {action_text}
Potential Spell: {spell_info.get('spell_name', 'Unknown')}

Determine:
1. Spell mechanics and requirements
2. Action type needed
3. Saving throws or attack rolls
4. Area of effect and targeting rules

Format as JSON:
{{
    "spell_name": "identified spell",
    "action_type": "action/bonus_action/reaction",
    "casting_time": "time required",
    "spell_attack": true/false,
    "saving_throw": "ability type or null",
    "spell_level": 1,
    "components": ["V", "S", "M"],
    "range": "spell range",
    "duration": "spell duration",
    "mechanics_summary": "how the spell works"
}}
"""

        response_text = await self.llm.generate(prompt, temperature=0.3)
        response_data = self._parse_json_response(response_text)

        return AgentResponse(
            content=response_data.get("mechanics_summary", f"Casting {spell_info.get('spell_name', 'spell')}"),
            confidence=0.85,
            metadata={
                "spell_casting": True,
                "spell_info": response_data
            }
        )

    async def _handle_general_rules(self, action: Dict, context: Dict) -> AgentResponse:
        """Handle general rules adjudication"""

        action_text = action["action"]

        prompt = f"""Provide rules adjudication for this D&D 5e action:

Action: {action_text}
Context: {context.get('location', 'unknown location')}

Determine:
1. What rules apply
2. Any checks or rolls needed
3. Possible outcomes
4. Relevant modifiers

Format as JSON:
{{
    "applicable_rules": "relevant D&D 5e rules",
    "checks_needed": ["type of check required"],
    "difficulty_assessment": "easy/medium/hard",
    "possible_outcomes": ["success result", "failure result"],
    "special_considerations": "any special circumstances"
}}
"""

        response_text = await self.llm.generate(prompt, temperature=0.4)
        response_data = self._parse_json_response(response_text)

        return AgentResponse(
            content=response_data.get("applicable_rules", "Standard rules apply"),
            confidence=0.8,
            metadata={
                "general_rules": True,
                "checks_needed": response_data.get("checks_needed", []),
                "difficulty": response_data.get("difficulty_assessment")
            }
        )

    def _is_rules_relevant(self, action_text: str, context: Dict) -> bool:
        """Determine if action needs rules adjudication"""

        action_lower = action_text.lower()

        # Combat actions
        if any(word in action_lower for word in ["attack", "cast", "spell", "hit", "damage"]):
            return True

        # Skill checks
        if any(word in action_lower for word in ["check", "roll", "attempt", "try"]):
            return True

        # Specific skills
        if any(skill.lower() in action_lower for skill in self.rules_knowledge["skills"]):
            return True

        # Dice notation
        if any(pattern.search(action_text) for pattern in self.dice_patterns):
            return True

        # Combat context
        if context.get("combat_active") or self.state.get("combat_active"):
            return True

        return False

    def _needs_dice_roll(self, action_text: str) -> bool:
        """Check if action explicitly needs dice roll"""
        return any(pattern.search(action_text) for pattern in self.dice_patterns[:1])  # Just dice pattern

    def _is_skill_check(self, action_text: str) -> bool:
        """Check if action is a skill check"""
        action_lower = action_text.lower()
        return (
            "check" in action_lower or
            any(skill.lower() in action_lower for skill in self.rules_knowledge["skills"])
        )

    def _is_spell_action(self, action_text: str) -> bool:
        """Check if action involves spell casting"""
        action_lower = action_text.lower()
        return "cast" in action_lower or "spell" in action_lower

    def _parse_dice_notation(self, text: str) -> Optional[Dict]:
        """Parse dice notation from text"""
        dice_match = self.dice_patterns[0].search(text)
        if dice_match:
            num_dice = int(dice_match.group(1)) if dice_match.group(1) else 1
            die_size = int(dice_match.group(2))
            modifier = int(dice_match.group(3)) if dice_match.group(3) else 0

            return {
                "notation": dice_match.group(0),
                "num_dice": num_dice,
                "die_size": die_size,
                "modifier": modifier
            }
        return None

    def _suggest_dice_roll(self, action_text: str, context: Dict) -> Dict:
        """Suggest appropriate dice roll for action"""

        action_type = self._classify_action_type(action_text)

        if action_type == "combat":
            return {"notation": "1d20", "num_dice": 1, "die_size": 20, "modifier": 0, "dc": 15}
        elif "check" in action_text.lower():
            return {"notation": "1d20", "num_dice": 1, "die_size": 20, "modifier": 0, "dc": self.state.get("difficulty_class_base", 15)}
        else:
            return {"notation": "1d20", "num_dice": 1, "die_size": 20, "modifier": 0}

    def _simulate_dice_roll(self, dice_info: Dict) -> Dict:
        """Simulate dice roll (replace with actual dice service if available)"""
        import random

        num_dice = dice_info.get("num_dice", 1)
        die_size = dice_info.get("die_size", 20)
        modifier = dice_info.get("modifier", 0)

        rolls = [random.randint(1, die_size) for _ in range(num_dice)]
        total = sum(rolls) + modifier

        result = {
            "rolls": rolls,
            "modifier": modifier,
            "total": total,
            "notation": dice_info.get("notation", f"{num_dice}d{die_size}")
        }

        # Check success if DC provided
        if "dc" in dice_info:
            result["success"] = total >= dice_info["dc"]
            result["dc"] = dice_info["dc"]

        return result

    async def _record_dice_roll(self, action: str, dice_info: Dict, result: Dict):
        """Record dice roll in state and database"""

        roll_record = {
            "action": action,
            "dice_info": dice_info,
            "result": result,
            "scene": self.state.get("scene_count", 0)
        }

        # Add to recent rolls
        if "recent_rolls" not in self.state:
            self.state["recent_rolls"] = []

        self.state["recent_rolls"].append(roll_record)

        # Keep only last 10 rolls
        if len(self.state["recent_rolls"]) > 10:
            self.state["recent_rolls"] = self.state["recent_rolls"][-10:]

        # Log to database
        await self.db.log_event(
            self.campaign_id,
            "dice_roll",
            roll_record,
            agent_name=self.name
        )

    def _classify_combat_action(self, action_text: str) -> str:
        """Classify type of combat action"""
        action_lower = action_text.lower()

        if any(word in action_lower for word in ["attack", "hit", "strike", "shoot"]):
            return "attack"
        elif any(word in action_lower for word in ["cast", "spell"]):
            return "spell"
        elif any(word in action_lower for word in ["move", "run", "dash"]):
            return "movement"
        elif any(word in action_lower for word in ["dodge", "defend", "guard"]):
            return "defense"
        elif any(word in action_lower for word in ["help", "aid", "assist"]):
            return "support"
        else:
            return "other"

    def _identify_skill_check(self, action_text: str) -> Dict:
        """Identify relevant skill for check"""

        action_lower = action_text.lower()

        for skill, ability in self.rules_knowledge["skills"].items():
            if skill.lower() in action_lower:
                return {"skill": skill, "ability": ability}

        # Fallback to common patterns
        if any(word in action_lower for word in ["climb", "jump", "lift"]):
            return {"skill": "Athletics", "ability": "STR"}
        elif any(word in action_lower for word in ["sneak", "hide"]):
            return {"skill": "Stealth", "ability": "DEX"}
        elif any(word in action_lower for word in ["notice", "see", "hear"]):
            return {"skill": "Perception", "ability": "WIS"}

        return {"skill": "Unknown", "ability": "Unknown"}

    def _identify_spell(self, action_text: str) -> Dict:
        """Identify spell being cast (basic implementation)"""

        action_lower = action_text.lower()

        # Common spell patterns
        spell_keywords = {
            "fireball": {"level": 3, "damage": "8d6"},
            "magic missile": {"level": 1, "damage": "1d4+1"},
            "cure wounds": {"level": 1, "healing": "1d8+mod"},
            "lightning bolt": {"level": 3, "damage": "8d6"},
            "healing word": {"level": 1, "healing": "1d4+mod"}
        }

        for spell_name, info in spell_keywords.items():
            if spell_name in action_lower:
                return {"spell_name": spell_name, **info}

        return {"spell_name": "Unknown Spell"}

    def _determine_difficulty(self, action_text: str, context: Dict) -> int:
        """Determine appropriate difficulty class"""

        # Check for explicit DC
        dc_match = self.dice_patterns[2].search(action_text)
        if dc_match:
            return int(dc_match.group(1))

        # Use context clues
        action_lower = action_text.lower()

        if any(word in action_lower for word in ["easy", "simple", "routine"]):
            return self.rules_knowledge["difficulty_classes"]["easy"]
        elif any(word in action_lower for word in ["hard", "difficult", "challenging"]):
            return self.rules_knowledge["difficulty_classes"]["hard"]
        elif any(word in action_lower for word in ["impossible", "nearly impossible"]):
            return self.rules_knowledge["difficulty_classes"]["nearly_impossible"]

        return self.state.get("difficulty_class_base", 15)

    async def _update_combat_state(self, action: Dict, response_data: Dict, context: Dict):
        """Update combat state based on action"""

        if not self.state.get("combat_active"):
            return

        # Update round/turn if needed
        turn_progression = response_data.get("turn_progression")
        if turn_progression and "next turn" in turn_progression.lower():
            current_order = self.state.get("initiative_order", [])
            current_turn = self.state.get("current_turn")

            if current_turn in current_order:
                current_index = current_order.index(current_turn)
                next_index = (current_index + 1) % len(current_order)

                if next_index == 0:  # New round
                    self.state["round_number"] = self.state.get("round_number", 0) + 1

                self.state["current_turn"] = current_order[next_index]

    def _build_dice_prompt(self, action: Dict, dice_info: Dict, context: Dict) -> str:
        """Build prompt for dice roll adjudication"""

        return f"""Adjudicate this dice roll for D&D 5e:

Action: {action["action"]}
Dice: {dice_info.get("notation", "1d20")}
Context: {context.get("location", "unknown")}

Determine:
1. What the roll represents
2. Difficulty class if applicable
3. Success/failure interpretation
4. Follow-up actions

Format as JSON:
{{
    "roll_purpose": "what this roll determines",
    "difficulty_class": {dice_info.get("dc", 15)},
    "success_description": "what happens on success",
    "failure_description": "what happens on failure",
    "result_description": "narrative description of roll outcome",
    "follow_up_actions": ["possible next actions"]
}}
"""

    async def set_difficulty_base(self, dc: int):
        """Set base difficulty class for the campaign"""
        self.state["difficulty_class_base"] = max(5, min(30, dc))
        await self.save_state()

    async def start_combat(self, participants: List[str], initiative_order: List[str] = None):
        """Start combat encounter"""
        self.state["combat_active"] = True
        self.state["initiative_order"] = initiative_order or participants
        self.state["current_turn"] = self.state["initiative_order"][0] if self.state["initiative_order"] else None
        self.state["round_number"] = 1
        self.state["active_effects"] = []

        await self.save_state()
        logger.info("Combat started", participants=participants, campaign_id=self.campaign_id)

    async def end_combat(self):
        """End combat encounter"""
        self.state["combat_active"] = False
        self.state["initiative_order"] = []
        self.state["current_turn"] = None
        self.state["round_number"] = 0
        self.state["active_effects"] = []

        await self.save_state()
        logger.info("Combat ended", campaign_id=self.campaign_id)

    def get_combat_status(self) -> Dict[str, Any]:
        """Get current combat status"""
        return {
            "active": self.state.get("combat_active", False),
            "round": self.state.get("round_number", 0),
            "current_turn": self.state.get("current_turn"),
            "initiative_order": self.state.get("initiative_order", []),
            "active_effects": self.state.get("active_effects", [])
        }