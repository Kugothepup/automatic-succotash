#!/bin/bash

# D&D Multi-Agent DM - Quick Start Script

set -e

echo "🎲 D&D Multi-Agent LLM Dungeon Master"
echo "======================================"

# Check if Docker is installed
if ! command -v docker &> /dev/null; then
    echo "❌ Docker is required but not installed."
    echo "Please install Docker: https://docs.docker.com/get-docker/"
    exit 1
fi

# Check if Docker Compose is available
if ! command -v docker-compose &> /dev/null && ! docker compose version &> /dev/null; then
    echo "❌ Docker Compose is required but not installed."
    echo "Please install Docker Compose: https://docs.docker.com/compose/install/"
    exit 1
fi

# Use docker compose or docker-compose depending on what's available
if docker compose version &> /dev/null; then
    DOCKER_COMPOSE="docker compose"
else
    DOCKER_COMPOSE="docker-compose"
fi

# Check if .env file exists
if [ ! -f .env ]; then
    echo "📝 Creating .env file from template..."
    cp .env.example .env
    echo "⚠️  Please edit .env file and add your LLM API key before continuing."
    echo "   For OpenAI: Set OPENAI_API_KEY"
    echo "   For Anthropic: Set ANTHROPIC_API_KEY and LLM_PROVIDER=anthropic"
    echo "   For local Ollama: Set LLM_PROVIDER=ollama"
    echo ""
    read -p "Press Enter after configuring your .env file..."
fi

# Parse command line arguments
PROFILE=""
DETACHED=false

while [[ $# -gt 0 ]]; do
    case $1 in
        --ollama)
            PROFILE="--profile ollama"
            echo "🤖 Using local Ollama for LLM"
            ;;
        --admin)
            PROFILE="--profile admin"
            echo "🔧 Including admin interfaces"
            ;;
        --monitoring)
            PROFILE="--profile monitoring"
            echo "📊 Including monitoring stack"
            ;;
        --all)
            PROFILE="--profile ollama --profile admin --profile monitoring"
            echo "🚀 Starting with all services"
            ;;
        -d|--detach)
            DETACHED=true
            ;;
        -h|--help)
            echo "Usage: $0 [OPTIONS]"
            echo ""
            echo "Options:"
            echo "  --ollama      Include local Ollama LLM service"
            echo "  --admin       Include admin interfaces (PGAdmin, Redis Commander)"
            echo "  --monitoring  Include monitoring stack (Prometheus, Grafana)"
            echo "  --all         Include all optional services"
            echo "  -d, --detach  Run in detached mode"
            echo "  -h, --help    Show this help message"
            echo ""
            echo "Examples:"
            echo "  $0                    # Start core services only"
            echo "  $0 --ollama          # Start with local LLM"
            echo "  $0 --admin -d        # Start with admin tools in background"
            echo "  $0 --all             # Start everything"
            exit 0
            ;;
        *)
            echo "Unknown option: $1"
            echo "Use --help for usage information"
            exit 1
            ;;
    esac
    shift
done

# Build and start services
echo "🔨 Building and starting services..."

if [ "$DETACHED" = true ]; then
    DETACH_FLAG="-d"
else
    DETACH_FLAG=""
fi

$DOCKER_COMPOSE $PROFILE up --build $DETACH_FLAG

if [ "$DETACHED" = true ]; then
    echo ""
    echo "✅ Services started in background!"
    echo ""
    echo "🌐 Application: http://localhost:8000"
    echo "❤️  Health Check: http://localhost:8000/health"
    echo "📊 Metrics: http://localhost:8000/metrics"
    echo ""

    if [[ $PROFILE == *"admin"* ]]; then
        echo "🔧 Admin Interfaces:"
        echo "   PGAdmin: http://localhost:5050 (admin@dnd-dm.local / admin)"
        echo "   Redis Commander: http://localhost:8081"
        echo ""
    fi

    if [[ $PROFILE == *"monitoring"* ]]; then
        echo "📈 Monitoring:"
        echo "   Prometheus: http://localhost:9090"
        echo "   Grafana: http://localhost:3000 (admin / admin)"
        echo ""
    fi

    if [[ $PROFILE == *"ollama"* ]]; then
        echo "🤖 Ollama: http://localhost:11434"
        echo "   Note: First time setup may take a while to download models"
        echo ""
    fi

    echo "📋 Useful commands:"
    echo "   $DOCKER_COMPOSE logs -f                    # View logs"
    echo "   $DOCKER_COMPOSE $PROFILE down             # Stop services"
    echo "   curl http://localhost:8000/health          # Check health"
    echo ""
    echo "📖 See README.md for API usage examples"

else
    echo ""
    echo "🎯 Services are running! Press Ctrl+C to stop."
fi