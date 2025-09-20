-- D&D Multi-Agent DM Database Schema
-- Optimized for performance with focus on fast response times

-- Enable required extensions
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "vector";

-- Single source of truth for campaign state
CREATE TABLE campaigns (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(255) NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    settings JSONB DEFAULT '{}',

    -- Current state snapshot for fast access
    current_state JSONB DEFAULT '{}',
    state_version INTEGER DEFAULT 1,

    -- Player model data
    player_profiles JSONB DEFAULT '{}',

    -- Active story arcs and threads
    story_state JSONB DEFAULT '{
        "active_arcs": [],
        "unresolved_elements": [],
        "session_count": 0
    }',

    -- Performance tracking
    last_activity TIMESTAMPTZ DEFAULT NOW(),
    total_sessions INTEGER DEFAULT 0
);

-- Partitioned event store for scalability
CREATE TABLE game_events (
    id BIGSERIAL,
    campaign_id UUID NOT NULL,
    timestamp TIMESTAMPTZ DEFAULT NOW(),
    session_id UUID,

    -- Event categorization
    event_type VARCHAR(50) NOT NULL,
    agent_name VARCHAR(50),

    -- Flexible data storage
    data JSONB NOT NULL,

    -- For semantic search (smaller embeddings for speed)
    embedding vector(384),

    -- Full text search
    search_text tsvector GENERATED ALWAYS AS (
        to_tsvector('english',
            COALESCE(data->>'description', '') || ' ' ||
            COALESCE(data->>'content', '') || ' ' ||
            COALESCE(data->>'action', '')
        )
    ) STORED,

    PRIMARY KEY (campaign_id, timestamp, id)
) PARTITION BY RANGE (timestamp);

-- Create monthly partitions for current and next month
CREATE TABLE game_events_2024_12 PARTITION OF game_events
    FOR VALUES FROM ('2024-12-01') TO ('2025-01-01');

CREATE TABLE game_events_2025_01 PARTITION OF game_events
    FOR VALUES FROM ('2025-01-01') TO ('2025-02-01');

CREATE TABLE game_events_2025_02 PARTITION OF game_events
    FOR VALUES FROM ('2025-02-01') TO ('2025-03-01');

CREATE TABLE game_events_2025_03 PARTITION OF game_events
    FOR VALUES FROM ('2025-03-01') TO ('2025-04-01');

-- High-performance cache for predictions and responses
CREATE TABLE response_cache (
    cache_key VARCHAR(255) PRIMARY KEY,
    response JSONB NOT NULL,
    context_hash VARCHAR(64) NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    hit_count INTEGER DEFAULT 0,
    expires_at TIMESTAMPTZ NOT NULL
);

-- Simplified character tracking
CREATE TABLE characters (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    campaign_id UUID REFERENCES campaigns(id) ON DELETE CASCADE,
    character_data JSONB NOT NULL,
    last_active TIMESTAMPTZ DEFAULT NOW(),

    -- Denormalized for performance
    name VARCHAR(255) NOT NULL,
    character_type VARCHAR(50) NOT NULL, -- 'player', 'npc', 'enemy'
    location VARCHAR(255),
    status VARCHAR(50) DEFAULT 'active',

    -- NPC-specific data
    personality JSONB,
    relationships JSONB DEFAULT '{}',

    -- Combat stats cache
    combat_stats JSONB
);

-- Agent coordination and state
CREATE TABLE agent_state (
    campaign_id UUID NOT NULL,
    agent_name VARCHAR(50) NOT NULL,
    state JSONB NOT NULL,
    last_updated TIMESTAMPTZ DEFAULT NOW(),
    performance_stats JSONB DEFAULT '{}',
    PRIMARY KEY (campaign_id, agent_name)
);

-- Session management with continuity data
CREATE TABLE sessions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    campaign_id UUID REFERENCES campaigns(id) ON DELETE CASCADE,
    started_at TIMESTAMPTZ DEFAULT NOW(),
    ended_at TIMESTAMPTZ,

    -- For session continuity
    recap_text TEXT,
    key_events JSONB DEFAULT '[]',
    cliffhanger TEXT,
    player_state_snapshot JSONB,

    -- Session metrics
    total_actions INTEGER DEFAULT 0,
    avg_response_time_ms INTEGER DEFAULT 0,
    cache_hit_ratio FLOAT DEFAULT 0.0
);

-- Performance metrics for monitoring
CREATE TABLE performance_metrics (
    id BIGSERIAL PRIMARY KEY,
    campaign_id UUID NOT NULL,
    timestamp TIMESTAMPTZ DEFAULT NOW(),
    metrics JSONB NOT NULL,

    -- Denormalized key metrics for fast queries
    response_time_ms INTEGER,
    cache_hit BOOLEAN DEFAULT FALSE,
    agent_name VARCHAR(50),
    action_type VARCHAR(50)
);

-- Story elements for narrative tracking
CREATE TABLE story_elements (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    campaign_id UUID REFERENCES campaigns(id) ON DELETE CASCADE,
    element_type VARCHAR(50) NOT NULL, -- 'item', 'npc', 'location', 'mystery', 'threat'
    introduced_at TIMESTAMPTZ DEFAULT NOW(),
    description TEXT NOT NULL,
    resolved BOOLEAN DEFAULT FALSE,
    resolved_at TIMESTAMPTZ,
    importance FLOAT DEFAULT 0.5, -- 0-1 scale
    metadata JSONB DEFAULT '{}'
);

-- Predictions cache for precomputed responses
CREATE TABLE prediction_cache (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    campaign_id UUID NOT NULL,
    context_hash VARCHAR(64) NOT NULL,
    predicted_action TEXT NOT NULL,
    probability FLOAT NOT NULL,
    cached_response JSONB NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    expires_at TIMESTAMPTZ NOT NULL,
    used BOOLEAN DEFAULT FALSE
);

-- User management (for multi-user support)
CREATE TABLE users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    username VARCHAR(100) UNIQUE NOT NULL,
    email VARCHAR(255) UNIQUE NOT NULL,
    hashed_password VARCHAR(255) NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    is_active BOOLEAN DEFAULT TRUE
);

-- Campaign user permissions
CREATE TABLE campaign_users (
    campaign_id UUID REFERENCES campaigns(id) ON DELETE CASCADE,
    user_id UUID REFERENCES users(id) ON DELETE CASCADE,
    role VARCHAR(50) DEFAULT 'player', -- 'dm', 'player'
    joined_at TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (campaign_id, user_id)
);

-- Indexes for performance
CREATE INDEX idx_events_campaign_time ON game_events(campaign_id, timestamp DESC);
CREATE INDEX idx_events_search ON game_events USING GIN(search_text);
CREATE INDEX idx_events_embedding ON game_events USING ivfflat(embedding vector_cosine_ops);
CREATE INDEX idx_events_type ON game_events(event_type, campaign_id);

CREATE INDEX idx_cache_expires ON response_cache(expires_at);
CREATE INDEX idx_cache_context ON response_cache(context_hash);

CREATE INDEX idx_metrics_campaign_time ON performance_metrics(campaign_id, timestamp DESC);
CREATE INDEX idx_metrics_agent ON performance_metrics(agent_name, timestamp DESC);

CREATE INDEX idx_characters_campaign ON characters(campaign_id, character_type);
CREATE INDEX idx_characters_location ON characters(location, status);

CREATE INDEX idx_story_elements_campaign ON story_elements(campaign_id, resolved);
CREATE INDEX idx_story_elements_type ON story_elements(element_type, importance DESC);

CREATE INDEX idx_prediction_campaign_context ON prediction_cache(campaign_id, context_hash);
CREATE INDEX idx_prediction_expires ON prediction_cache(expires_at);

CREATE INDEX idx_sessions_campaign ON sessions(campaign_id, started_at DESC);

-- Materialized views for complex queries
CREATE MATERIALIZED VIEW recent_player_actions AS
SELECT
    campaign_id,
    jsonb_agg(
        data ORDER BY timestamp DESC
    ) FILTER (WHERE event_type = 'player_action') as actions,
    COUNT(*) FILTER (WHERE event_type = 'player_action') as action_count,
    MAX(timestamp) as last_action_time
FROM game_events
WHERE timestamp > NOW() - INTERVAL '1 hour'
  AND event_type = 'player_action'
GROUP BY campaign_id
WITH DATA;

CREATE INDEX idx_recent_actions ON recent_player_actions(campaign_id);

-- View for campaign performance overview
CREATE MATERIALIZED VIEW campaign_performance AS
SELECT
    c.id as campaign_id,
    c.name,
    COUNT(DISTINCT s.id) as session_count,
    AVG(pm.response_time_ms) as avg_response_time,
    COUNT(pm.id) FILTER (WHERE pm.cache_hit = true) * 100.0 / NULLIF(COUNT(pm.id), 0) as cache_hit_percentage,
    MAX(s.started_at) as last_session,
    c.total_sessions
FROM campaigns c
LEFT JOIN sessions s ON c.id = s.campaign_id
LEFT JOIN performance_metrics pm ON c.id = pm.campaign_id
WHERE pm.timestamp > NOW() - INTERVAL '7 days'
GROUP BY c.id, c.name, c.total_sessions
WITH DATA;

-- Refresh materialized views function
CREATE OR REPLACE FUNCTION refresh_campaign_views()
RETURNS void AS $$
BEGIN
    REFRESH MATERIALIZED VIEW CONCURRENTLY recent_player_actions;
    REFRESH MATERIALIZED VIEW CONCURRENTLY campaign_performance;
END;
$$ LANGUAGE plpgsql;

-- Auto-refresh materialized views every 5 minutes
-- (This would typically be done via a cron job or background task)

-- Function to clean old cache entries
CREATE OR REPLACE FUNCTION clean_expired_cache()
RETURNS void AS $$
BEGIN
    DELETE FROM response_cache WHERE expires_at < NOW();
    DELETE FROM prediction_cache WHERE expires_at < NOW();

    -- Clean old events (keep last 30 days)
    DELETE FROM game_events
    WHERE timestamp < NOW() - INTERVAL '30 days';

    -- Clean old performance metrics (keep last 7 days)
    DELETE FROM performance_metrics
    WHERE timestamp < NOW() - INTERVAL '7 days';
END;
$$ LANGUAGE plpgsql;

-- Function to create new monthly partition
CREATE OR REPLACE FUNCTION create_monthly_partition(target_date DATE)
RETURNS void AS $$
DECLARE
    partition_name TEXT;
    start_date DATE;
    end_date DATE;
BEGIN
    start_date := DATE_TRUNC('month', target_date);
    end_date := start_date + INTERVAL '1 month';
    partition_name := 'game_events_' || TO_CHAR(start_date, 'YYYY_MM');

    EXECUTE format('CREATE TABLE IF NOT EXISTS %I PARTITION OF game_events
                    FOR VALUES FROM (%L) TO (%L)',
                   partition_name, start_date, end_date);
END;
$$ LANGUAGE plpgsql;

-- Triggers for automatic state updates
CREATE OR REPLACE FUNCTION update_campaign_activity()
RETURNS TRIGGER AS $$
BEGIN
    UPDATE campaigns
    SET last_activity = NOW(),
        state_version = state_version + 1
    WHERE id = NEW.campaign_id;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trigger_update_campaign_activity
    AFTER INSERT ON game_events
    FOR EACH ROW
    EXECUTE FUNCTION update_campaign_activity();

-- Sample data for development
INSERT INTO campaigns (name, settings) VALUES
('The Lost Mines of Phandelver', '{"difficulty": "normal", "theme": "classic"}'),
('Curse of Strahd', '{"difficulty": "hard", "theme": "gothic"}');

-- Initial agent states
INSERT INTO agent_state (campaign_id, agent_name, state)
SELECT id, 'story_world', '{"tension_level": 0.5, "scene_count": 0}'
FROM campaigns;

INSERT INTO agent_state (campaign_id, agent_name, state)
SELECT id, 'character', '{"active_npcs": []}'
FROM campaigns;

INSERT INTO agent_state (campaign_id, agent_name, state)
SELECT id, 'rules', '{"combat_active": false}'
FROM campaigns;

INSERT INTO agent_state (campaign_id, agent_name, state)
SELECT id, 'player_model', '{"preferences": {}}'
FROM campaigns;