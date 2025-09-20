import redis.asyncio as redis
import json
import pickle
from typing import Any, Optional, Union, Dict
import structlog
from config import settings

logger = structlog.get_logger()

class CacheClient:
    """Redis-based cache client with fallback to in-memory cache"""

    def __init__(self):
        self.redis_client: Optional[redis.Redis] = None
        self.memory_cache: Dict[str, Any] = {}
        self.max_memory_cache_size = 1000
        self.use_redis = True

    async def connect(self):
        """Initialize Redis connection"""
        try:
            self.redis_client = redis.from_url(
                settings.redis_url,
                encoding="utf-8",
                decode_responses=False,  # We'll handle encoding ourselves
                max_connections=settings.redis_pool_size
            )

            # Test connection
            await self.redis_client.ping()
            logger.info("Redis cache connected", url=settings.redis_url)

        except Exception as e:
            logger.warning("Redis connection failed, using memory cache", error=str(e))
            self.use_redis = False
            self.redis_client = None

    async def disconnect(self):
        """Close Redis connection"""
        if self.redis_client:
            await self.redis_client.close()

    async def get(self, key: str) -> Optional[Any]:
        """Get value from cache"""
        try:
            if self.use_redis and self.redis_client:
                value = await self.redis_client.get(key)
                if value is not None:
                    return pickle.loads(value)
            else:
                return self.memory_cache.get(key)
        except Exception as e:
            logger.error("Cache get error", key=key, error=str(e))

        return None

    async def set(self, key: str, value: Any, ttl: int = 300) -> bool:
        """Set value in cache with TTL"""
        try:
            if self.use_redis and self.redis_client:
                serialized = pickle.dumps(value)
                await self.redis_client.setex(key, ttl, serialized)
                return True
            else:
                # Simple memory cache with size limit
                if len(self.memory_cache) >= self.max_memory_cache_size:
                    # Remove oldest entry (simple FIFO)
                    oldest_key = next(iter(self.memory_cache))
                    del self.memory_cache[oldest_key]

                self.memory_cache[key] = value
                return True

        except Exception as e:
            logger.error("Cache set error", key=key, error=str(e))
            return False

    async def delete(self, key: str) -> bool:
        """Delete key from cache"""
        try:
            if self.use_redis and self.redis_client:
                result = await self.redis_client.delete(key)
                return result > 0
            else:
                if key in self.memory_cache:
                    del self.memory_cache[key]
                    return True
                return False
        except Exception as e:
            logger.error("Cache delete error", key=key, error=str(e))
            return False

    async def exists(self, key: str) -> bool:
        """Check if key exists in cache"""
        try:
            if self.use_redis and self.redis_client:
                result = await self.redis_client.exists(key)
                return result > 0
            else:
                return key in self.memory_cache
        except Exception as e:
            logger.error("Cache exists error", key=key, error=str(e))
            return False

    async def increment(self, key: str, amount: int = 1, ttl: int = 3600) -> int:
        """Increment a counter with optional TTL"""
        try:
            if self.use_redis and self.redis_client:
                # Use Redis atomic increment
                current = await self.redis_client.incr(key, amount)
                if current == amount:  # First time setting, apply TTL
                    await self.redis_client.expire(key, ttl)
                return current
            else:
                # Memory cache increment
                current = self.memory_cache.get(key, 0)
                new_value = current + amount
                self.memory_cache[key] = new_value
                return new_value
        except Exception as e:
            logger.error("Cache increment error", key=key, error=str(e))
            return 0

    async def get_multi(self, keys: list) -> Dict[str, Any]:
        """Get multiple keys at once"""
        result = {}
        try:
            if self.use_redis and self.redis_client:
                values = await self.redis_client.mget(keys)
                for key, value in zip(keys, values):
                    if value is not None:
                        result[key] = pickle.loads(value)
            else:
                for key in keys:
                    if key in self.memory_cache:
                        result[key] = self.memory_cache[key]
        except Exception as e:
            logger.error("Cache get_multi error", keys=keys, error=str(e))

        return result

    async def set_multi(self, mapping: Dict[str, Any], ttl: int = 300) -> bool:
        """Set multiple key-value pairs"""
        try:
            if self.use_redis and self.redis_client:
                pipe = self.redis_client.pipeline()
                for key, value in mapping.items():
                    serialized = pickle.dumps(value)
                    pipe.setex(key, ttl, serialized)
                await pipe.execute()
                return True
            else:
                # Check memory limit
                total_new_items = len(mapping)
                available_space = self.max_memory_cache_size - len(self.memory_cache)

                if total_new_items > available_space:
                    # Remove oldest items to make space
                    items_to_remove = total_new_items - available_space
                    keys_to_remove = list(self.memory_cache.keys())[:items_to_remove]
                    for key in keys_to_remove:
                        del self.memory_cache[key]

                self.memory_cache.update(mapping)
                return True
        except Exception as e:
            logger.error("Cache set_multi error", error=str(e))
            return False

    async def clear(self) -> bool:
        """Clear all cache entries (use with caution)"""
        try:
            if self.use_redis and self.redis_client:
                await self.redis_client.flushdb()
            else:
                self.memory_cache.clear()
            return True
        except Exception as e:
            logger.error("Cache clear error", error=str(e))
            return False

    async def get_stats(self) -> Dict[str, Any]:
        """Get cache statistics"""
        stats = {
            "type": "redis" if self.use_redis else "memory",
            "connected": self.redis_client is not None if self.use_redis else True
        }

        try:
            if self.use_redis and self.redis_client:
                info = await self.redis_client.info()
                stats.update({
                    "memory_usage": info.get("used_memory_human", "unknown"),
                    "connected_clients": info.get("connected_clients", 0),
                    "total_commands_processed": info.get("total_commands_processed", 0),
                    "keyspace_hits": info.get("keyspace_hits", 0),
                    "keyspace_misses": info.get("keyspace_misses", 0)
                })

                # Calculate hit ratio
                hits = stats.get("keyspace_hits", 0)
                misses = stats.get("keyspace_misses", 0)
                total_requests = hits + misses
                if total_requests > 0:
                    stats["hit_ratio"] = hits / total_requests
                else:
                    stats["hit_ratio"] = 0.0
            else:
                stats.update({
                    "memory_entries": len(self.memory_cache),
                    "max_entries": self.max_memory_cache_size,
                    "hit_ratio": 0.0  # Would need tracking for memory cache
                })
        except Exception as e:
            logger.error("Error getting cache stats", error=str(e))
            stats["error"] = str(e)

        return stats

    # Utility methods for common cache patterns
    async def get_or_set(self, key: str, factory_func, ttl: int = 300) -> Any:
        """Get value or set it using factory function if not found"""
        value = await self.get(key)
        if value is not None:
            return value

        # Generate new value
        if asyncio.iscoroutinefunction(factory_func):
            value = await factory_func()
        else:
            value = factory_func()

        await self.set(key, value, ttl)
        return value

    async def invalidate_pattern(self, pattern: str) -> int:
        """Invalidate all keys matching a pattern (Redis only)"""
        if not self.use_redis or not self.redis_client:
            return 0

        try:
            keys = await self.redis_client.keys(pattern)
            if keys:
                return await self.redis_client.delete(*keys)
            return 0
        except Exception as e:
            logger.error("Pattern invalidation error", pattern=pattern, error=str(e))
            return 0

# Global cache instance
cache_client = CacheClient()

async def get_cache_client() -> CacheClient:
    """Get cache client instance"""
    return cache_client

async def init_cache():
    """Initialize cache connection"""
    await cache_client.connect()

async def close_cache():
    """Close cache connection"""
    await cache_client.disconnect()