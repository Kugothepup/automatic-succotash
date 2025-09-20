from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Any, Union
from datetime import datetime
from enum import Enum
import uuid

class CharacterType(str, Enum):
    PLAYER = "player"
    NPC = "npc"
    ENEMY = "enemy"

class EventType(str, Enum):
    PLAYER_ACTION = "player_action"
    AGENT_RESPONSE = "agent_response"
    SYSTEM_EVENT = "system_event"
    COMBAT_ACTION = "combat_action"
    DIALOGUE = "dialogue"
    STORY_UPDATE = "story_update"

class AgentName(str, Enum):
    STORY_WORLD = "story_world"
    CHARACTER = "character"
    RULES = "rules"
    PLAYER_MODEL = "player_model"
    COORDINATOR = "coordinator"

# Request/Response Models
class PlayerAction(BaseModel):
    action: str = Field(..., description="The player's action description")
    session_id: Optional[str] = None
    context: Dict[str, Any] = Field(default_factory=dict)
    timestamp: Optional[datetime] = None

class AgentResponse(BaseModel):
    content: str = Field(..., description="The response content")
    confidence: float = Field(0.0, ge=0.0, le=1.0)
    processing_time: float = Field(0.0, ge=0.0)
    metadata: Dict[str, Any] = Field(default_factory=dict)
    suggestions: List[str] = Field(default_factory=list)
    agent_name: Optional[str] = None

class GameResponse(BaseModel):
    response: str = Field(..., description="The final game master response")
    session_id: str
    processing_time: float
    metadata: Dict[str, Any] = Field(default_factory=dict)
    suggestions: List[str] = Field(default_factory=list)
    context_updated: bool = False

# Database Models
class Campaign(BaseModel):
    id: str
    name: str
    created_at: datetime
    settings: Dict[str, Any] = Field(default_factory=dict)
    current_state: Dict[str, Any] = Field(default_factory=dict)
    state_version: int = 1
    player_profiles: Dict[str, Any] = Field(default_factory=dict)
    story_state: Dict[str, Any] = Field(default_factory=dict)
    last_activity: Optional[datetime] = None
    total_sessions: int = 0

class GameEvent(BaseModel):
    id: Optional[str] = None
    campaign_id: str
    timestamp: datetime
    session_id: Optional[str] = None
    event_type: EventType
    agent_name: Optional[AgentName] = None
    data: Dict[str, Any]
    embedding: Optional[List[float]] = None

class Character(BaseModel):
    id: str
    campaign_id: str
    character_data: Dict[str, Any]
    last_active: datetime
    name: str
    character_type: CharacterType
    location: Optional[str] = None
    status: str = "active"
    personality: Optional[Dict[str, Any]] = None
    relationships: Dict[str, Any] = Field(default_factory=dict)
    combat_stats: Optional[Dict[str, Any]] = None

class Session(BaseModel):
    id: str
    campaign_id: str
    started_at: datetime
    ended_at: Optional[datetime] = None
    recap_text: Optional[str] = None
    key_events: List[Dict[str, Any]] = Field(default_factory=list)
    cliffhanger: Optional[str] = None
    player_state_snapshot: Optional[Dict[str, Any]] = None
    total_actions: int = 0
    avg_response_time_ms: int = 0
    cache_hit_ratio: float = 0.0

class StoryElement(BaseModel):
    id: str
    campaign_id: str
    element_type: str  # 'item', 'npc', 'location', 'mystery', 'threat'
    introduced_at: datetime
    description: str
    resolved: bool = False
    resolved_at: Optional[datetime] = None
    importance: float = Field(0.5, ge=0.0, le=1.0)
    metadata: Dict[str, Any] = Field(default_factory=dict)

class AgentState(BaseModel):
    campaign_id: str
    agent_name: AgentName
    state: Dict[str, Any]
    last_updated: datetime
    performance_stats: Dict[str, Any] = Field(default_factory=dict)

class PerformanceMetric(BaseModel):
    id: Optional[str] = None
    campaign_id: str
    timestamp: datetime
    metrics: Dict[str, Any]
    response_time_ms: Optional[int] = None
    cache_hit: bool = False
    agent_name: Optional[str] = None
    action_type: Optional[str] = None

# API Request Models
class CreateCampaignRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    settings: Optional[Dict[str, Any]] = None

class UpdateCampaignRequest(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=255)
    settings: Optional[Dict[str, Any]] = None

class CreateCharacterRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    character_type: CharacterType
    character_data: Dict[str, Any]
    location: Optional[str] = None

class StartSessionRequest(BaseModel):
    campaign_id: str

class EndSessionRequest(BaseModel):
    session_id: str
    recap: Optional[str] = None
    key_events: Optional[List[Dict[str, Any]]] = None
    cliffhanger: Optional[str] = None

# Agent-specific models
class NarrativeContext(BaseModel):
    location: Optional[str] = None
    tension_level: float = 0.5
    active_threads: List[str] = Field(default_factory=list)
    scene_count: int = 0
    time_of_day: Optional[str] = None
    weather: Optional[str] = None

class CombatContext(BaseModel):
    combat_active: bool = False
    initiative_order: List[str] = Field(default_factory=list)
    current_turn: Optional[str] = None
    round_number: int = 0
    participants: List[Dict[str, Any]] = Field(default_factory=list)

class DialogueContext(BaseModel):
    active_npc: Optional[str] = None
    conversation_history: List[Dict[str, str]] = Field(default_factory=list)
    npc_mood: Optional[str] = None
    relationship_level: float = 0.0

class PlayerPreferences(BaseModel):
    combat_enthusiasm: float = 0.5
    roleplay_depth: float = 0.5
    puzzle_interest: float = 0.5
    exploration_desire: float = 0.5
    risk_tolerance: float = 0.5
    pacing_preference: str = "medium"
    preferred_session_length: int = 180  # minutes

class ConflictResolution(BaseModel):
    conflict_type: str
    agents_involved: List[str]
    resolution_method: str
    winner: str
    confidence_adjustment: float

# Configuration models
class LLMConfig(BaseModel):
    provider: str
    api_key: Optional[str] = None
    model: str
    base_url: Optional[str] = None
    max_tokens: int = 2048
    temperature: float = 0.8

class CacheConfig(BaseModel):
    ttl: int = 300
    prediction_ttl: int = 120
    max_size: int = 1000

class PerformanceConfig(BaseModel):
    response_timeout: float = 2.0
    max_concurrent_agents: int = 4
    enable_predictive_processing: bool = True
    enable_performance_monitoring: bool = True
    circuit_breaker_threshold: int = 3
    circuit_breaker_timeout: int = 30

# Health check and status models
class HealthStatus(BaseModel):
    status: str
    timestamp: datetime
    version: str
    database_connected: bool
    cache_connected: bool
    llm_available: bool
    active_campaigns: int

class AgentStatus(BaseModel):
    agent_name: str
    status: str  # 'healthy', 'degraded', 'offline'
    avg_response_time: float
    success_rate: float
    last_error: Optional[str] = None
    circuit_breaker_open: bool = False

class SystemStatus(BaseModel):
    overall_health: HealthStatus
    agent_statuses: List[AgentStatus]
    cache_hit_ratio: float
    avg_response_time: float
    requests_per_minute: int

# Error models
class ErrorResponse(BaseModel):
    error: str
    error_code: str
    message: str
    timestamp: datetime
    request_id: Optional[str] = None

# Validation models
class ActionValidation(BaseModel):
    is_valid: bool
    validation_errors: List[str] = Field(default_factory=list)
    suggested_corrections: List[str] = Field(default_factory=list)
    confidence: float = 1.0