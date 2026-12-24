from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path

from kama_claude.core.bus.events import RunFinishedEvent, RunStartedEvent
from kama_claude.core.config import KamaConfig
from kama_claude.core.context import ExecutionContext
from kama_claude.core.events.bus import EventBus, EventHandler
from kama_claude.core.events.writer import EventWriter
from kama_claude.core.llm.base import LLMProvider
from kama_claude.core.llm.provider import AnthropicProvider
from kama_claude.core.loop import AgentLoop
from kama_claude.core.runs import RUNS_DIR, new_run_id
from kama_claude.core.tools.builtin.read_file import ReadFileTool
from kama_claude.core.tools.registry import ToolRegistry


def _now() -> str:
    return datetime.now(UTC).isoformat()


class AgentRunner:
    '''
    组装所有运行时依赖，准备执行一次完整的 agent run
    '''
    def __init__(
        self,
        config: KamaConfig,
        *,
        provider: LLMProvider | None = None,
        extra_handlers: list[EventHandler] | None = None,
        runs_dir: Path | None = None,
    ) -> None:
        self._config = config
        self._provider = provider
        self._extra_handlers: list[EventHandler] = extra_handlers or []
        self._runs_dir = runs_dir or RUNS_DIR

    
    async def run(self, goal: str) -> None:
        '''
        执行一次完整的 agent run 生成 run_id、接线事件总线、驱动 AgentLoop
        '''
         # 1. 为这次运行生成唯一 ID，创建对应目录
        run_id = new_run_id()
        run_path = self._runs_dir / run_id
        run_path.mkdir(parents=True, exist_ok=True)

        # 2. 建立事件总线，订阅所有监听者
        bus = EventBus()
        for h in self._extra_handlers:   # StdoutPrinter 从这里进来
            bus.subscribe(h)

        # 3. 准备 LLM、工具注册表、循环控制器
        provider = self._provider or AnthropicProvider(self._config.llm.default_model)
        registry = ToolRegistry()
        registry.register(ReadFileTool())
        loop = AgentLoop(provider, registry, bus)

        # 4. 创建"工作记忆"，goal 在这里成为第一条消息
        context = ExecutionContext(
            run_id=run_id,
            goal=goal,
            max_steps=self._config.agent.max_steps,
        )

        # 5. 打开事件文件，然后正式开始
        # 用 async with 打开。这保证无论后面发生什么
        # ——正常完成、报错、被 Ctrl+C 中断—— 事件文件都会被正确关闭
        async with EventWriter(run_path / "events.jsonl") as writer:    
            writer.subscribe(bus)
            await bus.publish(RunStartedEvent(run_id=run_id, goal=goal, ts=_now()))

            cancelled = False
            try:
                await loop.run(context)
            except asyncio.CancelledError:
                cancelled = True
                if not context.is_done():
                    context.mark_failed("cancelled")

            # RunFinishedEvent 在所有情况下都会发布：
            # 正常完成、超步数失败、Ctrl+C 取消。保证 events.jsonl 里永远有头有尾
            # 不会出现"有 run.started 但找不到 run.finished"的幽灵 run。
            await bus.publish(
                RunFinishedEvent(
                    run_id=run_id,
                    status=context.status,
                    reason=context.reason,
                    steps=context.step,
                    ts=_now(),
                )
            )

        # 放在 async with EventWriter 块的外面，
        # 等文件关闭之后再抛出，防止文件处于打开状态时进程被终止。
        if cancelled:
            raise asyncio.CancelledError()
