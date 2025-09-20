# D&D Multi-Agent LLM Dungeon Master

A high-performance, adaptive AI Dungeon Master system using streamlined multi-agent architecture with focus on responsiveness, player adaptation, and graceful degradation.

## Features

- **Multi-Agent Architecture**: Specialized agents for story/world, characters, rules, and player modeling
- **Sub-2 Second Response**: Optimized for fast response times with caching and predictive processing
- **Environment-Configurable APIs**: Support for OpenAI, Anthropic Claude, Together AI, and local Ollama
- **Graceful Degradation**: System remains playable even with component failures
- **Player-Adaptive**: Learns and adjusts to individual player preferences
- **Session Continuity**: Seamless experience across multiple sessions with recaps and context awareness
- **Performance Monitoring**: Circuit breakers and real-time monitoring
- **Predictive Processing**: Pre-computes likely scenarios during idle time

## Quick Start

### Prerequisites

- Docker and Docker Compose
- API key for your chosen LLM provider (OpenAI, Anthropic, etc.)

### Environment Setup

1. Copy the environment template:
```bash
cp .env.example .env
```

2. Edit `.env` and configure your LLM provider:

For OpenAI:
```env
LLM_PROVIDER=openai
OPENAI_API_KEY=your_openai_api_key_here
OPENAI_MODEL=gpt-4-turbo-preview
```

For Anthropic Claude:
```env
LLM_PROVIDER=anthropic
ANTHROPIC_API_KEY=your_anthropic_api_key_here
ANTHROPIC_MODEL=claude-3-sonnet-20240229
```

For local Ollama:
```env
LLM_PROVIDER=ollama
OLLAMA_MODEL=llama2:13b
```

### Running the System

1. Start the core services:
```bash
docker-compose up -d
```

2. For local LLM with Ollama:
```bash
docker-compose --profile ollama up -d
```

3. With admin interfaces:
```bash
docker-compose --profile admin up -d
```

4. With full monitoring:
```bash
docker-compose --profile monitoring up -d
```

### API Usage

Create a campaign:
```bash
curl -X POST "http://localhost:8000/api/v1/campaigns" \
  -H "Content-Type: application/json" \
  -d '{"name": "The Lost Mines of Phandelver"}'
```

Start a session:
```bash
curl -X POST "http://localhost:8000/api/v1/campaigns/{campaign_id}/sessions/start"
```

Process player action:
```bash
curl -X POST "http://localhost:8000/api/v1/campaigns/{campaign_id}/action" \
  -H "Content-Type: application/json" \
  -d '{"action": "I examine the door carefully", "session_id": "{session_id}"}'
```

## Architecture

### Core Components

- **Agent Coordinator**: Routes actions to appropriate agents and resolves conflicts
- **Story World Agent**: Handles narrative progression and environmental responses
- **Character Agent**: Manages NPCs, dialogue, and character interactions
- **Rules Agent**: Enforces D&D 5e mechanics and adjudicates rules
- **Player Model Agent**: Learns player preferences and adapts gameplay

### Supporting Systems

- **Conflict Resolver**: Resolves conflicts between agent responses
- **Performance Monitor**: Tracks performance and manages circuit breakers
- **Predictive Engine**: Pre-computes likely responses during idle time
- **Session Continuity**: Manages session recaps and context awareness

### Database Schema

- **Campaigns**: Campaign state and configuration
- **Game Events**: Partitioned event store for all game interactions
- **Characters**: NPC and character data
- **Sessions**: Session management and continuity data
- **Performance Metrics**: System performance tracking

## Configuration

### LLM Providers

The system supports multiple LLM providers through environment configuration:

- **OpenAI GPT-4**: High quality, reliable, requires API key
- **Anthropic Claude**: Excellent for creative writing, requires API key
- **Together AI**: Various open-source models, requires API key
- **Ollama**: Self-hosted, no API key required, requires more resources

### Performance Tuning

Key configuration options in `.env`:

```env
RESPONSE_TIMEOUT=2.0              # Maximum response time
CACHE_TTL=300                     # Cache time-to-live
MAX_CONCURRENT_AGENTS=4           # Parallel agent limit
ENABLE_PREDICTIVE_PROCESSING=true # Background prediction
ENABLE_PERFORMANCE_MONITORING=true # Circuit breakers
```

### Agent Configuration

Each agent can be tuned through environment variables:

```env
AGENT_FAILURE_THRESHOLD=3         # Circuit breaker threshold
AGENT_RECOVERY_TIMEOUT=30         # Circuit breaker recovery time
PRECOMPUTE_TOP_N_PREDICTIONS=3    # Number of predictions to cache
```

## API Reference

### Core Endpoints

- `POST /api/v1/campaigns` - Create campaign
- `POST /api/v1/campaigns/{id}/action` - Process player action
- `GET /api/v1/campaigns/{id}/status` - Get campaign status
- `POST /api/v1/campaigns/{id}/sessions/start` - Start session
- `GET /api/v1/campaigns/{id}/recap` - Get session recap

### Admin Endpoints

- `GET /api/v1/admin/system/health` - System health
- `GET /api/v1/admin/system/metrics` - Performance metrics
- `POST /api/v1/admin/cache/clear` - Clear cache
- `GET /api/v1/admin/alerts` - System alerts

## Monitoring

### Health Checks

- Application: `http://localhost:8000/health`
- Metrics: `http://localhost:8000/metrics`
- Database: Built-in health checks
- Cache: Redis ping

### Admin Interfaces

When running with `--profile admin`:

- PGAdmin: `http://localhost:5050` (admin@dnd-dm.local / admin)
- Redis Commander: `http://localhost:8081`

### Monitoring Stack

When running with `--profile monitoring`:

- Prometheus: `http://localhost:9090`
- Grafana: `http://localhost:3000` (admin / admin)

## Development

### Local Development

1. Install dependencies:
```bash
pip install -r requirements.txt
```

2. Set up environment:
```bash
cp .env.example .env
# Edit .env with your configuration
```

3. Start services:
```bash
docker-compose up postgres redis -d
```

4. Run application:
```bash
python main.py
```

### Database Migrations

The database schema is automatically created on first run. For manual setup:

```bash
psql -h localhost -U dnduser -d dnd_dm -f database/schema.sql
```

### Testing

Run the test suite:
```bash
pytest tests/
```

Load testing:
```bash
# Install dependencies
pip install locust

# Run load tests
locust -f tests/load_test.py --host=http://localhost:8000
```

## Deployment

### Production Deployment

1. Use environment-specific configurations
2. Enable SSL/TLS termination
3. Configure proper secrets management
4. Set up log aggregation
5. Configure backup strategies

### Docker Swarm

Deploy to Docker Swarm:
```bash
docker stack deploy -c docker-compose.yml dnd-dm
```

### Kubernetes

Kubernetes manifests are available in the `k8s/` directory.

## Troubleshooting

### Common Issues

1. **Slow Response Times**
   - Check LLM provider latency
   - Verify cache configuration
   - Monitor agent health

2. **Memory Usage**
   - Tune cache sizes
   - Check for memory leaks in agents
   - Monitor container resources

3. **Database Performance**
   - Check connection pool settings
   - Verify index usage
   - Monitor query performance

### Logs

Application logs are available in:
- Container: `/app/logs/`
- Host: `./logs/`

Database logs:
```bash
docker-compose logs postgres
```

### Performance Monitoring

Check system health:
```bash
curl http://localhost:8000/health
```

Get detailed metrics:
```bash
curl http://localhost:8000/api/v1/admin/system/metrics
```

## Contributing

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Add tests
5. Submit a pull request

## License

This project is licensed under the MIT License - see the LICENSE file for details.

## Support

For issues and questions:
- GitHub Issues: Report bugs and feature requests
- Documentation: Check this README and code comments
- Performance Issues: Check monitoring endpoints and logs