"""Django-style URL resolution for the FastAPI app.

Django picks the FIRST urlpattern whose path matches and then asks that view
for the method (405 if it doesn't implement it). Starlette instead keeps
scanning after a path-only match and dispatches to any later route that
accepts the method — so ``DELETE /api/integrations/azure/`` would reach
``DELETE /api/integrations/{account_id}/`` instead of returning 405.

FastAPI registers one route object per (path, method), so "the first matching
path" means: the first route whose path matches, plus any routes registered
with the identical path template (the other methods of the same view).
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.routing import APIRouter
from starlette.routing import Match
from starlette.types import Receive, Scope, Send


class DjangoMatchingRouter(APIRouter):
    async def app(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await super().app(scope, receive, send)
            return
        if "router" not in scope:
            scope["router"] = self
        routes = self.routes
        for index, route in enumerate(routes):
            match, child_scope = route.matches(scope)
            if match == Match.NONE:
                continue
            if match == Match.PARTIAL:
                template = getattr(route, "path", None)
                for other in routes[index + 1:]:
                    if getattr(other, "path", None) != template:
                        continue
                    other_match, other_scope = other.matches(scope)
                    if other_match == Match.FULL:
                        route, child_scope = other, other_scope
                        break
            scope.update(child_scope)
            await route.handle(scope, receive, send)
            return
        await self.default(scope, receive, send)


def use_django_route_matching(app: FastAPI) -> None:
    app.router.__class__ = DjangoMatchingRouter
    # Starlette's Router binds `self.app` into `middleware_stack` at __init__.
    app.router.middleware_stack = app.router.app
