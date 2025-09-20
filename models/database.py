import asyncpg
import asyncio
import json
from typing import Dict, List, Optional, Any, Union
from datetime import datetime, timedelta
import uuid
from contextlib import asynccontextmanager
import structlog
from config import settings

logger = structlog.get_logger()

class DatabaseClient:
    def __init__(self):
        self.pool: Optional[asyncpg.Pool] = None

    async def connect(self):
        """Initialize database connection pool"""
        self.pool = await asyncpg.create_pool(
            settings.database_url,
            min_size=5,
            max_size=settings.database_pool_size,
            max_inactive_connection_lifetime=300
        )
        logger.info("Database pool created", pool_size=settings.database_pool_size)

    async def disconnect(self):
        """Close database connection pool"""
        if self.pool:
            await self.pool.close()
            logger.info("Database pool closed")

    @asynccontextmanager
    async def get_connection(self):
        """Get database connection from pool"""
        async with self.pool.acquire() as connection:
            yield connection

    # Campaign operations
    async def get_campaign(self, campaign_id: str) -> Optional[Dict]:
        """Get campaign by ID"""
        async with self.get_connection() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM campaigns WHERE id = $1",
                uuid.UUID(campaign_id)
            )
            return dict(row) if row else None

    async def create_campaign(self, name: str, settings: Dict = None) -> str:
        """Create new campaign"""
        campaign_id = str(uuid.uuid4())
        async with self.get_connection() as conn:
            await conn.execute(
                """INSERT INTO campaigns (id, name, settings)
                   VALUES ($1, $2, $3)""",
                uuid.UUID(campaign_id), name, json.dumps(settings or {})
            )

            # Initialize agent states
            agent_states = [
                ("story_world", {"tension_level": 0.5, "scene_count": 0, "active_threads": []}),
                ("character", {"active_npcs": [], "npc_states": {}}),
                ("rules", {"combat_active": False, "initiative_order": []}),
                ("player_model", {"preferences": {}, "action_history": []})
            ]

            for agent_name, state in agent_states:
                await conn.execute(
                    """INSERT INTO agent_state (campaign_id, agent_name, state)
                       VALUES ($1, $2, $3)""",
                    uuid.UUID(campaign_id), agent_name, json.dumps(state)
                )

        logger.info("Campaign created", campaign_id=campaign_id, name=name)
        return campaign_id

    async def update_campaign_state(self, campaign_id: str, state_update: Dict):
        """Update campaign current state"""
        async with self.get_connection() as conn:
            await conn.execute(
                """UPDATE campaigns
                   SET current_state = current_state || $2,
                       state_version = state_version + 1,
                       last_activity = NOW()
                   WHERE id = $1""",
                uuid.UUID(campaign_id), json.dumps(state_update)
            )

    # Event operations
    async def log_event(self, campaign_id: str, event_type: str, data: Dict,
                       session_id: str = None, agent_name: str = None,
                       embedding: List[float] = None) -> str:
        """Log game event"""
        event_id = str(uuid.uuid4())
        async with self.get_connection() as conn:
            await conn.execute(
                """INSERT INTO game_events
                   (campaign_id, event_type, data, session_id, agent_name, embedding)
                   VALUES ($1, $2, $3, $4, $5, $6)""",
                uuid.UUID(campaign_id),
                event_type,
                json.dumps(data),
                uuid.UUID(session_id) if session_id else None,
                agent_name,
                embedding
            )
        return event_id

    async def get_recent_events(self, campaign_id: str, limit: int = 10,
                               event_types: List[str] = None) -> List[Dict]:
        """Get recent events for a campaign"""
        async with self.get_connection() as conn:
            if event_types:
                query = """
                    SELECT * FROM game_events
                    WHERE campaign_id = $1 AND event_type = ANY($2)
                    ORDER BY timestamp DESC
                    LIMIT $3
                """
                rows = await conn.fetch(query, uuid.UUID(campaign_id), event_types, limit)
            else:
                query = """
                    SELECT * FROM game_events
                    WHERE campaign_id = $1
                    ORDER BY timestamp DESC
                    LIMIT $2
                """
                rows = await conn.fetch(query, uuid.UUID(campaign_id), limit)

            return [dict(row) for row in rows]

    async def search_events(self, campaign_id: str, search_text: str,
                           limit: int = 10) -> List[Dict]:
        """Search events using full-text search"""
        async with self.get_connection() as conn:
            query = """
                SELECT *, ts_rank(search_text, plainto_tsquery('english', $2)) as rank
                FROM game_events
                WHERE campaign_id = $1
                  AND search_text @@ plainto_tsquery('english', $2)
                ORDER BY rank DESC, timestamp DESC
                LIMIT $3
            """
            rows = await conn.fetch(query, uuid.UUID(campaign_id), search_text, limit)
            return [dict(row) for row in rows]

    # Character operations
    async def get_character(self, character_id: str) -> Optional[Dict]:
        """Get character by ID"""
        async with self.get_connection() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM characters WHERE id = $1",
                uuid.UUID(character_id)
            )
            return dict(row) if row else None

    async def get_characters_in_location(self, campaign_id: str,
                                       location: str) -> List[Dict]:
        """Get all characters in a specific location"""
        async with self.get_connection() as conn:
            rows = await conn.fetch(
                """SELECT * FROM characters
                   WHERE campaign_id = $1 AND location = $2 AND status = 'active'""",
                uuid.UUID(campaign_id), location
            )
            return [dict(row) for row in rows]

    async def create_character(self, campaign_id: str, character_data: Dict) -> str:
        """Create new character"""
        character_id = str(uuid.uuid4())
        async with self.get_connection() as conn:
            await conn.execute(
                """INSERT INTO characters
                   (id, campaign_id, character_data, name, character_type, location)
                   VALUES ($1, $2, $3, $4, $5, $6)""",
                uuid.UUID(character_id),
                uuid.UUID(campaign_id),
                json.dumps(character_data),
                character_data.get("name", "Unknown"),
                character_data.get("type", "npc"),
                character_data.get("location", "unknown")
            )
        return character_id

    async def update_character(self, character_id: str, updates: Dict):
        """Update character data"""
        async with self.get_connection() as conn:
            # Build dynamic update query
            set_clauses = []
            values = []
            param_count = 1

            if "character_data" in updates:
                set_clauses.append(f"character_data = character_data || ${param_count}")
                values.append(json.dumps(updates["character_data"]))
                param_count += 1

            if "location" in updates:
                set_clauses.append(f"location = ${param_count}")
                values.append(updates["location"])
                param_count += 1

            if "status" in updates:
                set_clauses.append(f"status = ${param_count}")
                values.append(updates["status"])
                param_count += 1

            if set_clauses:
                set_clauses.append("last_active = NOW()")
                values.append(uuid.UUID(character_id))

                query = f"""UPDATE characters
                           SET {', '.join(set_clauses)}
                           WHERE id = ${param_count}"""

                await conn.execute(query, *values)

    # Agent state operations
    async def get_agent_state(self, campaign_id: str, agent_name: str) -> Optional[Dict]:
        """Get agent state"""
        async with self.get_connection() as conn:
            row = await conn.fetchrow(
                "SELECT state FROM agent_state WHERE campaign_id = $1 AND agent_name = $2",
                uuid.UUID(campaign_id), agent_name
            )
            return json.loads(row["state"]) if row else None

    async def update_agent_state(self, campaign_id: str, agent_name: str, state: Dict):
        """Update agent state"""
        async with self.get_connection() as conn:
            await conn.execute(
                """INSERT INTO agent_state (campaign_id, agent_name, state)
                   VALUES ($1, $2, $3)
                   ON CONFLICT (campaign_id, agent_name)
                   DO UPDATE SET state = $3, last_updated = NOW()""",
                uuid.UUID(campaign_id), agent_name, json.dumps(state)
            )

    # Session operations
    async def create_session(self, campaign_id: str) -> str:
        """Create new session"""
        session_id = str(uuid.uuid4())
        async with self.get_connection() as conn:
            await conn.execute(
                "INSERT INTO sessions (id, campaign_id) VALUES ($1, $2)",
                uuid.UUID(session_id), uuid.UUID(campaign_id)
            )
        return session_id

    async def end_session(self, session_id: str, recap: str = None,
                         key_events: List[Dict] = None, cliffhanger: str = None):
        """End session with summary data"""
        async with self.get_connection() as conn:
            await conn.execute(
                """UPDATE sessions
                   SET ended_at = NOW(),
                       recap_text = $2,
                       key_events = $3,
                       cliffhanger = $4
                   WHERE id = $1""",
                uuid.UUID(session_id),
                recap,
                json.dumps(key_events or []),
                cliffhanger
            )

    async def get_last_session(self, campaign_id: str) -> Optional[Dict]:
        """Get the most recent session"""
        async with self.get_connection() as conn:
            row = await conn.fetchrow(
                """SELECT * FROM sessions
                   WHERE campaign_id = $1
                   ORDER BY started_at DESC
                   LIMIT 1""",
                uuid.UUID(campaign_id)
            )
            return dict(row) if row else None

    # Cache operations
    async def get_cached_response(self, cache_key: str) -> Optional[Dict]:
        """Get cached response"""
        async with self.get_connection() as conn:
            row = await conn.fetchrow(
                """SELECT response FROM response_cache
                   WHERE cache_key = $1 AND expires_at > NOW()""",
                cache_key
            )
            if row:
                # Update hit count
                await conn.execute(
                    "UPDATE response_cache SET hit_count = hit_count + 1 WHERE cache_key = $1",
                    cache_key
                )
                return json.loads(row["response"])
            return None

    async def cache_response(self, cache_key: str, response: Dict,
                           context_hash: str, ttl: int = 300):
        """Cache response"""
        expires_at = datetime.now() + timedelta(seconds=ttl)
        async with self.get_connection() as conn:
            await conn.execute(
                """INSERT INTO response_cache
                   (cache_key, response, context_hash, expires_at)
                   VALUES ($1, $2, $3, $4)
                   ON CONFLICT (cache_key)
                   DO UPDATE SET response = $2, context_hash = $3, expires_at = $4""",
                cache_key, json.dumps(response), context_hash, expires_at
            )

    # Performance metrics
    async def insert_metrics(self, metrics: List[Dict]):
        """Insert performance metrics"""
        async with self.get_connection() as conn:
            await conn.executemany(
                """INSERT INTO performance_metrics
                   (campaign_id, response_time_ms, metrics, cache_hit, agent_name, action_type)
                   VALUES ($1, $2, $3, $4, $5, $6)""",
                [
                    (
                        uuid.UUID(m["campaign_id"]),
                        m.get("response_time_ms"),
                        json.dumps(m),
                        m.get("cache_hit", False),
                        m.get("agent_name"),
                        m.get("action_type")
                    )
                    for m in metrics
                ]
            )

    # Story elements
    async def add_story_element(self, campaign_id: str, element_type: str,
                               description: str, importance: float = 0.5) -> str:
        """Add story element to track"""
        element_id = str(uuid.uuid4())
        async with self.get_connection() as conn:
            await conn.execute(
                """INSERT INTO story_elements
                   (id, campaign_id, element_type, description, importance)
                   VALUES ($1, $2, $3, $4, $5)""",
                uuid.UUID(element_id), uuid.UUID(campaign_id),
                element_type, description, importance
            )
        return element_id

    async def resolve_story_element(self, element_id: str):
        """Mark story element as resolved"""
        async with self.get_connection() as conn:
            await conn.execute(
                "UPDATE story_elements SET resolved = true, resolved_at = NOW() WHERE id = $1",
                uuid.UUID(element_id)
            )

    async def get_unresolved_elements(self, campaign_id: str) -> List[Dict]:
        """Get unresolved story elements"""
        async with self.get_connection() as conn:
            rows = await conn.fetch(
                """SELECT * FROM story_elements
                   WHERE campaign_id = $1 AND resolved = false
                   ORDER BY importance DESC, introduced_at ASC""",
                uuid.UUID(campaign_id)
            )
            return [dict(row) for row in rows]

    # Cleanup operations
    async def cleanup_expired_cache(self):
        """Clean up expired cache entries"""
        async with self.get_connection() as conn:
            await conn.execute("DELETE FROM response_cache WHERE expires_at < NOW()")
            await conn.execute("DELETE FROM prediction_cache WHERE expires_at < NOW()")

    async def cleanup_old_events(self, days: int = 30):
        """Clean up old events"""
        async with self.get_connection() as conn:
            cutoff = datetime.now() - timedelta(days=days)
            await conn.execute(
                "DELETE FROM game_events WHERE timestamp < $1",
                cutoff
            )

# Global database instance
db_client = DatabaseClient()

async def get_database() -> DatabaseClient:
    """Get database client instance"""
    return db_client

async def init_database():
    """Initialize database connection"""
    await db_client.connect()

async def close_database():
    """Close database connection"""
    await db_client.disconnect()