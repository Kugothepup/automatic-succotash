import json
from typing import Dict, List, Optional, Any
from datetime import datetime, timedelta
import structlog

logger = structlog.get_logger()

class SessionContinuityManager:
    """Manages session continuity, recaps, and context awareness across sessions"""

    def __init__(self, db_client, llm_client):
        self.db = db_client
        self.llm = llm_client

    async def generate_session_recap(self, campaign_id: str, session_id: str = None) -> str:
        """Generate 'Previously on...' recap for session start"""

        try:
            # Get the most recent session
            if session_id:
                last_session = await self._get_session_by_id(session_id)
            else:
                last_session = await self.db.get_last_session(campaign_id)

            if not last_session:
                return "Your adventure begins..."

            # Get key events from the session
            key_events = last_session.get("key_events", [])
            cliffhanger = last_session.get("cliffhanger")

            if not key_events and not cliffhanger:
                return "Your adventure continues..."

            # Generate dramatic recap
            recap_prompt = self._build_recap_prompt(key_events, cliffhanger)
            recap = await self.llm.generate(recap_prompt, temperature=0.8, max_tokens=200)

            return recap.strip()

        except Exception as e:
            logger.error("Failed to generate session recap", error=str(e), campaign_id=campaign_id)
            return "Your adventure continues where you left off..."

    async def detect_confusion(self, action: str, context: Dict, campaign_id: str) -> bool:
        """Detect if player might be confused or needs context reminder"""

        action_lower = action.lower()

        # Explicit confusion indicators
        confusion_indicators = [
            "what was", "remind me", "where are we", "what's happening",
            "i forgot", "wait", "confused", "recap", "summary",
            "what happened", "catch me up", "refresh my memory"
        ]

        if any(indicator in action_lower for indicator in confusion_indicators):
            return True

        # Check session gap
        session_gap = await self._get_session_gap(campaign_id)
        if session_gap and session_gap > 604800:  # More than a week
            return True

        # Check for action that doesn't match context
        context_mismatches = await self._detect_context_mismatch(action, context, campaign_id)
        if context_mismatches:
            return True

        return False

    async def provide_context_reminder(self, campaign_id: str, specific_query: str = None) -> str:
        """Provide gentle context reminder without breaking immersion"""

        try:
            # Get current campaign state
            campaign = await self.db.get_campaign(campaign_id)
            if not campaign:
                return "You find yourself in an unfamiliar situation..."

            current_state = campaign.get("current_state", {})

            # Get recent events for context
            recent_events = await self.db.get_recent_events(campaign_id, limit=3)

            if specific_query:
                reminder = await self._answer_specific_query(specific_query, current_state, recent_events)
            else:
                reminder = await self._generate_general_reminder(current_state, recent_events)

            return reminder

        except Exception as e:
            logger.error("Failed to provide context reminder", error=str(e), campaign_id=campaign_id)
            return "You take a moment to gather your thoughts and assess your current situation."

    async def track_session_key_events(self, campaign_id: str, session_id: str,
                                      action: str, response: str, context: Dict):
        """Track potentially important events during a session"""

        # Determine if this is a key event
        if await self._is_key_event(action, response, context):
            key_event = {
                "action": action,
                "response": response[:200] + "..." if len(response) > 200 else response,
                "location": context.get("location"),
                "timestamp": datetime.now().isoformat(),
                "importance": self._calculate_event_importance(action, response, context)
            }

            # Store key event (this would update the session record)
            try:
                # Get current session
                session = await self._get_session_by_id(session_id)
                if session:
                    current_events = session.get("key_events", [])
                    current_events.append(key_event)

                    # Keep only the most important events (limit to 10)
                    if len(current_events) > 10:
                        current_events = sorted(current_events,
                                              key=lambda x: x.get("importance", 0),
                                              reverse=True)[:10]

                    # Update session
                    await self.db.end_session(
                        session_id,
                        key_events=current_events
                    )

            except Exception as e:
                logger.error("Failed to track key event", error=str(e), session_id=session_id)

    async def suggest_cliffhanger(self, campaign_id: str, session_id: str) -> Optional[str]:
        """Suggest a cliffhanger for session end based on current state"""

        try:
            # Get recent events and current state
            recent_events = await self.db.get_recent_events(campaign_id, limit=5)
            campaign = await self.db.get_campaign(campaign_id)

            if not recent_events or not campaign:
                return None

            current_state = campaign.get("current_state", {})
            story_state = campaign.get("story_state", {})

            # Generate cliffhanger suggestion
            cliffhanger_prompt = self._build_cliffhanger_prompt(recent_events, current_state, story_state)
            cliffhanger = await self.llm.generate(cliffhanger_prompt, temperature=0.9, max_tokens=150)

            return cliffhanger.strip()

        except Exception as e:
            logger.error("Failed to suggest cliffhanger", error=str(e), session_id=session_id)
            return None

    async def end_session_with_summary(self, campaign_id: str, session_id: str,
                                      manual_summary: str = None) -> Dict[str, Any]:
        """End session and generate comprehensive summary"""

        try:
            # Get session events
            session_events = await self.db.get_recent_events(
                campaign_id,
                limit=50,  # More events for summary
                event_types=["player_action", "story_update"]
            )

            # Generate automatic summary if not provided
            if not manual_summary and session_events:
                summary = await self._generate_session_summary(session_events)
            else:
                summary = manual_summary or "Session completed."

            # Suggest cliffhanger
            cliffhanger = await self.suggest_cliffhanger(campaign_id, session_id)

            # Extract key events from this session
            key_events = await self._extract_session_key_events(session_events)

            # End the session with summary data
            await self.db.end_session(
                session_id,
                recap=summary,
                key_events=key_events,
                cliffhanger=cliffhanger
            )

            return {
                "summary": summary,
                "key_events": key_events,
                "cliffhanger": cliffhanger,
                "session_id": session_id
            }

        except Exception as e:
            logger.error("Failed to end session with summary", error=str(e), session_id=session_id)
            return {"error": str(e)}

    def _build_recap_prompt(self, key_events: List[Dict], cliffhanger: str = None) -> str:
        """Build prompt for generating session recap"""

        events_text = ""
        if key_events:
            events_list = []
            for event in key_events[-5:]:  # Last 5 key events
                if isinstance(event, dict):
                    action = event.get("action", "")
                    response = event.get("response", "")
                    events_list.append(f"- {action}: {response}")
                else:
                    events_list.append(f"- {event}")

            events_text = "\n".join(events_list)

        return f"""Generate an exciting "Previously on..." recap for a D&D campaign session.

Key events from last session:
{events_text}

{f"Session ended with: {cliffhanger}" if cliffhanger else ""}

Create a brief, dramatic recap that:
- Captures the most important moments
- Builds excitement for the current session
- Uses present tense for immediacy
- Ends with anticipation
- Is 2-3 sentences maximum

Style: Dramatic, engaging, like a TV show recap.

Recap:"""

    async def _answer_specific_query(self, query: str, current_state: Dict, recent_events: List) -> str:
        """Answer specific player question about game state"""

        prompt = f"""The player is confused and asking: "{query}"

Current game state:
{json.dumps(current_state, indent=2)}

Recent events:
{json.dumps([event.get("data", {}) for event in recent_events], indent=2)}

Provide a helpful, in-character response that answers their question without breaking immersion. Keep it brief and focused on what they asked.

Response:"""

        response = await self.llm.generate(prompt, temperature=0.5, max_tokens=150)
        return response.strip()

    async def _generate_general_reminder(self, current_state: Dict, recent_events: List) -> str:
        """Generate general situation reminder"""

        prompt = f"""The player seems confused about the current situation. Provide a brief, immersive reminder.

Current situation:
- Location: {current_state.get("location", "unknown")}
- Current objective: {current_state.get("objective", "exploring")}

Recent context:
{json.dumps([event.get("data", {}) for event in recent_events[-2:]], indent=2)}

Provide a natural, in-character reminder that helps orient the player without being too explicit. Make it feel like the character is taking a moment to assess their situation.

Reminder:"""

        response = await self.llm.generate(prompt, temperature=0.6, max_tokens=120)
        return response.strip()

    async def _is_key_event(self, action: str, response: str, context: Dict) -> bool:
        """Determine if an event should be tracked as important"""

        # Check for important keywords
        important_keywords = [
            "discover", "find", "defeat", "complete", "solve", "unlock",
            "meet", "learn", "gain", "lose", "die", "revive",
            "important", "significant", "major", "quest", "mission"
        ]

        combined_text = (action + " " + response).lower()
        keyword_score = sum(1 for keyword in important_keywords if keyword in combined_text)

        # Check for significant context changes
        context_changes = 0
        if context.get("location_change"):
            context_changes += 1
        if context.get("combat_started") or context.get("combat_ended"):
            context_changes += 1
        if context.get("npc_introduced"):
            context_changes += 1

        # Event is key if it has keywords or significant context changes
        return keyword_score >= 1 or context_changes >= 1

    def _calculate_event_importance(self, action: str, response: str, context: Dict) -> float:
        """Calculate importance score for an event (0.0 to 1.0)"""

        importance = 0.5  # Base importance

        # Text-based indicators
        combined_text = (action + " " + response).lower()

        # High importance keywords
        high_importance = ["quest", "mission", "boss", "defeat", "discover", "treasure"]
        for keyword in high_importance:
            if keyword in combined_text:
                importance += 0.2

        # Medium importance keywords
        medium_importance = ["find", "meet", "learn", "solve", "unlock"]
        for keyword in medium_importance:
            if keyword in combined_text:
                importance += 0.1

        # Context factors
        if context.get("combat_active"):
            importance += 0.1
        if context.get("location_change"):
            importance += 0.15
        if context.get("new_character_introduced"):
            importance += 0.2

        # Length factor (longer responses often more important)
        if len(response) > 200:
            importance += 0.1

        return min(1.0, importance)

    def _build_cliffhanger_prompt(self, recent_events: List, current_state: Dict, story_state: Dict) -> str:
        """Build prompt for generating cliffhanger"""

        return f"""Based on this D&D session, suggest a dramatic cliffhanger to end on:

Recent events:
{json.dumps([event.get("data", {}) for event in recent_events[-3:]], indent=2)}

Current state:
{json.dumps(current_state, indent=2)}

Story threads:
{json.dumps(story_state.get("active_arcs", []), indent=2)}

Create a brief, dramatic cliffhanger that:
- Builds on recent events
- Creates suspense for next session
- Ends with a question or dramatic moment
- Is 1-2 sentences maximum

Cliffhanger:"""

    async def _generate_session_summary(self, session_events: List) -> str:
        """Generate automatic session summary"""

        if not session_events:
            return "The session was completed."

        # Extract important events
        important_events = []
        for event in session_events:
            data = event.get("data", {})
            if data.get("action") and data.get("response"):
                important_events.append({
                    "action": data["action"],
                    "response": data["response"][:100] + "..." if len(data["response"]) > 100 else data["response"]
                })

        if not important_events:
            return "The session involved various activities and interactions."

        summary_prompt = f"""Summarize this D&D session in 2-3 sentences:

Session events:
{json.dumps(important_events[-8:], indent=2)}  # Last 8 events

Create a concise summary that captures:
- Main activities and accomplishments
- Important discoveries or developments
- Overall progression

Summary:"""

        summary = await self.llm.generate(summary_prompt, temperature=0.6, max_tokens=150)
        return summary.strip()

    async def _extract_session_key_events(self, session_events: List) -> List[Dict]:
        """Extract key events from session for storage"""

        key_events = []

        for event in session_events:
            data = event.get("data", {})
            action = data.get("action", "")
            response = data.get("response", "")

            if action and response:
                importance = self._calculate_event_importance(action, response, data.get("context", {}))

                if importance > 0.7:  # Only store high-importance events
                    key_events.append({
                        "action": action,
                        "response": response[:150] + "..." if len(response) > 150 else response,
                        "importance": importance,
                        "timestamp": event.get("timestamp", datetime.now()).isoformat() if hasattr(event.get("timestamp"), "isoformat") else str(event.get("timestamp"))
                    })

        # Sort by importance and keep top 5
        key_events = sorted(key_events, key=lambda x: x["importance"], reverse=True)[:5]

        return key_events

    async def _get_session_gap(self, campaign_id: str) -> Optional[float]:
        """Get time gap since last session in seconds"""

        try:
            last_session = await self.db.get_last_session(campaign_id)
            if not last_session:
                return None

            last_activity = last_session.get("ended_at") or last_session.get("started_at")
            if not last_activity:
                return None

            if isinstance(last_activity, str):
                last_activity = datetime.fromisoformat(last_activity.replace('Z', '+00:00'))

            gap = datetime.now() - last_activity
            return gap.total_seconds()

        except Exception as e:
            logger.error("Failed to get session gap", error=str(e))
            return None

    async def _detect_context_mismatch(self, action: str, context: Dict, campaign_id: str) -> bool:
        """Detect if action doesn't match current context"""

        # Simple heuristics for context mismatches
        action_lower = action.lower()

        # Combat context mismatch
        if context.get("combat_active") and not any(word in action_lower for word in
                                                  ["attack", "defend", "cast", "move", "flee", "help"]):
            # Player might not realize they're in combat
            return True

        # Location context mismatch would require more sophisticated checking
        # This is a simplified version

        return False

    async def _get_session_by_id(self, session_id: str) -> Optional[Dict]:
        """Get session by ID"""
        try:
            # This would be a database query - simplified for this example
            return await self.db.get_session(session_id)
        except Exception:
            return None

    async def get_session_stats(self, campaign_id: str) -> Dict[str, Any]:
        """Get statistics about session continuity"""

        try:
            # Get recent sessions
            recent_sessions = await self.db.get_recent_sessions(campaign_id, limit=5)

            stats = {
                "total_sessions": len(recent_sessions) if recent_sessions else 0,
                "avg_session_length": 0,
                "last_session_date": None,
                "session_gap_days": 0
            }

            if recent_sessions:
                # Calculate average session length
                session_lengths = []
                for session in recent_sessions:
                    if session.get("started_at") and session.get("ended_at"):
                        start = session["started_at"]
                        end = session["ended_at"]
                        if isinstance(start, str):
                            start = datetime.fromisoformat(start.replace('Z', '+00:00'))
                        if isinstance(end, str):
                            end = datetime.fromisoformat(end.replace('Z', '+00:00'))

                        length = (end - start).total_seconds() / 3600  # hours
                        session_lengths.append(length)

                if session_lengths:
                    stats["avg_session_length"] = sum(session_lengths) / len(session_lengths)

                # Last session info
                last_session = recent_sessions[0]
                stats["last_session_date"] = last_session.get("started_at")

                # Session gap
                gap_seconds = await self._get_session_gap(campaign_id)
                if gap_seconds:
                    stats["session_gap_days"] = gap_seconds / 86400  # days

            return stats

        except Exception as e:
            logger.error("Failed to get session stats", error=str(e))
            return {"error": str(e)}