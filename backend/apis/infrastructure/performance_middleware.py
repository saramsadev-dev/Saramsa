"""
Performance monitoring middleware for detailed request tracking.
"""

import time
import logging
from typing import Dict, Any

from apis.config import settings
from apis.db import query_count, reset_query_count
from .cache_service import get_cache_service
from .storage_service import storage_service

logger = logging.getLogger(__name__)


class PerformanceTrackingMiddleware:
    """Per-request timing: logs slow/error responses, keeps the last 100
    requests and aggregate stats in the cache (served by /api/performance/),
    and in DEBUG adds X-Response-Time. Pure ASGI."""

    def __init__(self, app):
        self.app = app
        self.slow_request_threshold = settings.SLOW_REQUEST_THRESHOLD
        self.very_slow_request_threshold = settings.VERY_SLOW_REQUEST_THRESHOLD

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        start = time.time()
        headers = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope.get("headers", [])}
        perf_data = {
            'method': scope.get("method"),
            'path': scope.get("path"),
            'user_agent': headers.get('user-agent', '')[:100],
            'remote_addr': self._get_client_ip(scope, headers),
            'content_length': headers.get('content-length', 0),
        }
        state = {"status": 500, "size": 0}

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                state["status"] = message["status"]
                if settings.DEBUG:
                    duration_ms = round((time.time() - start) * 1000, 2)
                    message["headers"] = list(message.get("headers", [])) + [
                        (b"x-response-time", f"{duration_ms}ms".encode()),
                    ]
            elif message["type"] == "http.response.body":
                state["size"] += len(message.get("body", b""))
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            duration = time.time() - start
            perf_data.update({
                'duration_ms': round(duration * 1000, 2),
                'status_code': state["status"],
                'response_size': state["size"],
                'timestamp': time.time(),
            })
            self._log(perf_data, duration)
            self._store_performance_data(perf_data)

    def _log(self, perf_data, duration):
        if duration >= self.very_slow_request_threshold:
            logger.warning("Very slow request", extra={"perf": perf_data})
        elif duration >= self.slow_request_threshold:
            logger.info("Slow request", extra={"perf": perf_data})
        elif perf_data['status_code'] >= 400:
            logger.info("Error response", extra={"perf": perf_data})
        else:
            logger.debug(
                "Request completed",
                extra={"method": perf_data['method'], "path": perf_data['path'], "duration_ms": perf_data['duration_ms']},
            )

    @staticmethod
    def _get_client_ip(scope, headers):
        forwarded = headers.get('x-forwarded-for')
        if forwarded:
            return forwarded.split(',')[0].strip()
        client = scope.get("client")
        return client[0] if client else 'unknown'

    def _store_performance_data(self, perf_data: Dict[str, Any]):
        """Store performance data for monitoring."""
        try:
            cache_service = get_cache_service()
            cache_key = "performance:recent_requests"
            recent_requests = cache_service.get(cache_key, [])
            if len(recent_requests) >= 100:
                recent_requests = recent_requests[-99:]
            recent_requests.append(perf_data)
            cache_service.set(cache_key, recent_requests, ttl=3600)
            self._update_aggregate_stats(cache_service, perf_data)
        except Exception:
            logger.exception("Failed to store performance data")

    def _update_aggregate_stats(self, cache_service, perf_data: Dict[str, Any]):
        """Update aggregate performance statistics."""
        try:
            stats_key = "performance:aggregate_stats"
            stats = cache_service.get(stats_key, {
                'total_requests': 0,
                'total_duration_ms': 0,
                'slow_requests': 0,
                'very_slow_requests': 0,
                'error_requests': 0,
                'status_codes': {},
                'endpoints': {},
                'last_updated': time.time()
            })
            stats['total_requests'] += 1
            stats['total_duration_ms'] += perf_data['duration_ms']
            if perf_data['duration_ms'] >= self.very_slow_request_threshold * 1000:
                stats['very_slow_requests'] += 1
            elif perf_data['duration_ms'] >= self.slow_request_threshold * 1000:
                stats['slow_requests'] += 1
            if perf_data['status_code'] >= 400:
                stats['error_requests'] += 1
            status_code = str(perf_data['status_code'])
            stats['status_codes'][status_code] = stats['status_codes'].get(status_code, 0) + 1
            endpoint = f"{perf_data['method']} {perf_data['path']}"
            endpoint_stats = stats['endpoints'].setdefault(endpoint, {'count': 0, 'total_duration_ms': 0, 'avg_duration_ms': 0})
            endpoint_stats['count'] += 1
            endpoint_stats['total_duration_ms'] += perf_data['duration_ms']
            endpoint_stats['avg_duration_ms'] = endpoint_stats['total_duration_ms'] / endpoint_stats['count']
            stats['last_updated'] = time.time()
            cache_service.set(stats_key, stats, ttl=86400)
        except Exception:
            logger.exception("Failed to update aggregate stats")


class DatabaseQueryCountMiddleware:
    """Warn when a request runs more than 10 database queries."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        reset_query_count()
        try:
            await self.app(scope, receive, send)
        finally:
            count = query_count()
            if count > 10:
                logger.warning(
                    "High PostgreSQL query count",
                    extra={"query_count": count, "method": scope.get("method"), "path": scope.get("path")},
                )


def get_performance_summary() -> Dict[str, Any]:
    """
    Get performance summary from cache.
    
    Returns:
        Dictionary with performance metrics
    """
    cache_service = get_cache_service()
    
    # Get aggregate stats
    aggregate_stats = cache_service.get("performance:aggregate_stats", {})
    
    # Get recent requests
    recent_requests = cache_service.get("performance:recent_requests", [])
    
    # Calculate additional metrics
    if aggregate_stats and aggregate_stats.get('total_requests', 0) > 0:
        avg_response_time = aggregate_stats['total_duration_ms'] / aggregate_stats['total_requests']
        error_rate = (aggregate_stats.get('error_requests', 0) / aggregate_stats['total_requests']) * 100
        slow_request_rate = (aggregate_stats.get('slow_requests', 0) / aggregate_stats['total_requests']) * 100
    else:
        avg_response_time = 0
        error_rate = 0
        slow_request_rate = 0
    
    return {
        'summary': {
            'total_requests': aggregate_stats.get('total_requests', 0),
            'avg_response_time_ms': round(avg_response_time, 2),
            'error_rate_percent': round(error_rate, 2),
            'slow_request_rate_percent': round(slow_request_rate, 2),
            'last_updated': aggregate_stats.get('last_updated')
        },
        'status_codes': aggregate_stats.get('status_codes', {}),
        'top_endpoints': sorted(
            aggregate_stats.get('endpoints', {}).items(),
            key=lambda x: x[1]['count'],
            reverse=True
        )[:10],
        'recent_requests_count': len(recent_requests),
        'cache_stats': cache_service.get_stats(),
        'db_stats': storage_service.get_performance_stats() if storage_service.is_enabled else {}
    }
