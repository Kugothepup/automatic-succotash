# Claude Code Development Notes

This file contains important information for Claude Code about this D&D Multi-Agent DM project.

## Project Overview

This is a high-performance, adaptive AI Dungeon Master system using a streamlined multi-agent architecture. It's designed for sub-2 second response times with graceful degradation and player adaptation.

## Key Architecture Components

### Agents
- **StoryWorldAgent** (`agents/story_world.py`) - Handles narrative and environmental responses
- **CharacterAgent** (`agents/character.py`) - Manages NPCs, dialogue, and character interactions
- **RulesAgent** (`agents/rules.py`) - Enforces D&D 5e mechanics and rules adjudication
- **PlayerModelAgent** (`agents/player_model.py`) - Learns player preferences and adapts gameplay

### Core Systems
- **AgentCoordinator** (`agents/coordinator.py`) - Routes actions and resolves conflicts
- **ConflictResolver** (`agents/conflict_resolver.py`) - Handles conflicts between agent responses
- **PerformanceMonitor** (`agents/performance_monitor.py`) - Circuit breakers and monitoring
- **PredictiveEngine** (`agents/predictive_engine.py`) - Pre-computes responses during idle time
- **SessionContinuityManager** (`agents/session_continuity.py`) - Session recaps and context

## Environment Configuration

The system supports multiple LLM providers through `.env` configuration:

- **OpenAI**: Set `LLM_PROVIDER=openai` and `OPENAI_API_KEY`
- **Anthropic**: Set `LLM_PROVIDER=anthropic` and `ANTHROPIC_API_KEY`
- **Together AI**: Set `LLM_PROVIDER=together` and `TOGETHER_API_KEY`
- **Ollama (local)**: Set `LLM_PROVIDER=ollama` and `OLLAMA_BASE_URL`

## Development Commands

### Running the System
```bash
# Quick start with default settings
./run.sh

# With local Ollama LLM
./run.sh --ollama

# With admin interfaces
./run.sh --admin

# With monitoring stack
./run.sh --monitoring

# Everything
./run.sh --all
```

### Development Mode
```bash
# Start just the database and cache
docker-compose up postgres redis -d

# Run the application locally
python main.py
```

### Testing
```bash
# Install test dependencies
pip install pytest pytest-asyncio httpx

# Run tests
pytest tests/

# Load testing
pip install locust
locust -f tests/load_test.py --host=http://localhost:8000
```

## Database Schema

Key tables:
- `campaigns` - Campaign state and configuration
- `game_events` - Partitioned event store (monthly partitions)
- `characters` - NPC and character data
- `sessions` - Session management and continuity
- `agent_state` - Agent-specific state storage
- `performance_metrics` - System performance tracking

## API Endpoints

### Core Game API
- `POST /api/v1/campaigns/{id}/action` - Process player action (main endpoint)
- `GET /api/v1/campaigns/{id}/status` - Get campaign status
- `POST /api/v1/campaigns/{id}/sessions/start` - Start new session
- `GET /api/v1/campaigns/{id}/recap` - Get session recap

### Admin API
- `GET /api/v1/admin/system/health` - System health check
- `GET /api/v1/admin/system/metrics` - Performance metrics
- `POST /api/v1/admin/cache/clear` - Clear cache
- `GET /api/v1/admin/alerts` - System alerts

## Performance Features

1. **Response Time < 2 seconds**: Tight timeouts and caching
2. **Graceful Degradation**: Circuit breakers and fallback responses
3. **Predictive Processing**: Pre-computes likely responses during idle time
4. **Intelligent Caching**: Context-aware caching with TTL
5. **Parallel Processing**: Agents run concurrently with conflict resolution

## Troubleshooting

### Common Issues
1. **Slow responses**: Check LLM provider latency and cache hit rates
2. **Agent failures**: Check circuit breaker status in admin panel
3. **Memory usage**: Monitor agent state size and cache usage
4. **Database performance**: Check connection pool and query performance

### Monitoring
- Health check: `curl http://localhost:8000/health`
- Metrics: `curl http://localhost:8000/metrics`
- Admin dashboard: `http://localhost:5050` (when running with --admin)
- Grafana: `http://localhost:3000` (when running with --monitoring)

## Code Style

- Uses structured logging with `structlog`
- Async/await throughout for performance
- Type hints for better code quality
- Comprehensive error handling with fallbacks
- Environment-based configuration with Pydantic

## Testing Strategy

- Unit tests for individual agents
- Integration tests for coordinator and conflict resolution
- Load tests for performance validation
- Health check endpoints for monitoring

This system is designed to be production-ready with proper monitoring, logging, and deployment configurations.