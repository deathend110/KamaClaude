from __future__ import annotations

from collections.abc import Awaitable, Callable

from pydantic import BaseModel

type EventHandler = Callable[[BaseModel], Awaitable[None]]


class EventBus:
    '''
    广播中心 任何代码调用 bus.publish(某个事件)，所有订阅了这个 bus 的处理函数就会按注册顺序依次收到它。
    '''
    def __init__(self) -> None:
        self._subscribers: list[EventHandler] = []

    # 注册一个事件处理函数
    def subscribe(self, handler: EventHandler) -> None:
        '''注册一个事件处理函数'''
        self._subscribers.append(handler)

    # 按注册顺序依次调用所有订阅者
    async def publish(self, event: BaseModel) -> None:
        '''按注册顺序依次调用所有订阅者'''
        for handler in self._subscribers:
            await handler(event)
