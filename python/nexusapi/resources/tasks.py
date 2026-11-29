"""`client.tasks`: статус задачи GET /tasks/{task_id}."""
from __future__ import annotations

from .._tasks import AsyncTask, Task, _task_kwargs, _task_path
from ._base import _AsyncResource, _Resource


class Tasks(_Resource):
    def get(self, task_id: str) -> Task:
        data = self._client._request("GET", _task_path(task_id))
        return Task(**_task_kwargs(data), _client=self._client)


class AsyncTasks(_AsyncResource):
    async def get(self, task_id: str) -> AsyncTask:
        data = await self._client._request("GET", _task_path(task_id))
        return AsyncTask(**_task_kwargs(data), _client=self._client)
