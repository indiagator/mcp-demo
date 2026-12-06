"""Basket state behind an explicit handle, stored in Redis.

This is the "handle pattern": there is no protocol session. `create_basket`
returns a `basket_id`; the model passes it back on later calls; any replica can
serve those calls because the state lives in Redis, not in process memory.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from redis.asyncio import Redis

BASKET_TTL_SECONDS = 24 * 3600


class BasketNotFound(LookupError):
    pass


class BasketStore:
    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    @staticmethod
    def _key(basket_id: str) -> str:
        return f"atlas:basket:{basket_id}"

    async def create(self, employee_id: str) -> str:
        basket_id = f"bsk_{uuid.uuid4().hex[:12]}"
        await self._save(basket_id, {"employee_id": employee_id, "items": {}, "status": "open"})
        return basket_id

    async def get(self, basket_id: str) -> dict[str, Any]:
        raw = await self._redis.get(self._key(basket_id))
        if raw is None:
            raise BasketNotFound(f"Unknown or expired basket_id {basket_id!r}")
        return json.loads(raw)

    async def add_item(self, basket_id: str, sku: str, quantity: int) -> dict[str, Any]:
        basket = await self.get(basket_id)
        if basket["status"] != "open":
            raise ValueError(f"Basket {basket_id} is {basket['status']}")
        basket["items"][sku] = basket["items"].get(sku, 0) + quantity
        await self._save(basket_id, basket)
        return basket

    async def submit(self, basket_id: str) -> dict[str, Any]:
        """Open a procurement ticket for the basket and close the basket."""
        basket = await self.get(basket_id)
        if basket["status"] != "open":
            raise ValueError(f"Basket {basket_id} is already {basket['status']}")
        if not basket["items"]:
            raise ValueError(f"Basket {basket_id} is empty")
        ticket_id = int(await self._redis.incr("atlas:ticket:seq"))
        ticket = {"id": ticket_id, "employee_id": basket["employee_id"], "basket_id": basket_id,
                  "items": basket["items"], "status": "open"}
        await self._redis.set(f"atlas:ticket:{ticket_id}", json.dumps(ticket, sort_keys=True))
        basket.update(status="submitted", ticket_id=ticket_id)
        await self._save(basket_id, basket)
        return ticket

    async def _save(self, basket_id: str, basket: dict[str, Any]) -> None:
        await self._redis.set(self._key(basket_id), json.dumps(basket, sort_keys=True), ex=BASKET_TTL_SECONDS)
