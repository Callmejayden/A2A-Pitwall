"""Bounded sequential stages with conditional execution and parallel joins."""
import asyncio
from pydantic import BaseModel, Field


class Stage(BaseModel):
    agents: list[str] = Field(min_length=1, max_length=3)
    instruction: str = Field(default="", max_length=1500)
    contains: str = Field(default="", max_length=160)


class Recipe(BaseModel):
    task: str = Field(min_length=1, max_length=8000)
    stages: list[Stage] = Field(min_length=1, max_length=8)

    async def execute(self, run):
        result = self.task
        for number, stage in enumerate(self.stages, 1):
            if stage.contains.casefold() not in result.casefold():
                run.emit("skip", text=f"Step {number}: condition did not match")
                continue
            prompt = "\n\n".join(filter(None, (stage.instruction, result)))
            async with asyncio.TaskGroup() as group:
                calls = [group.create_task(run.send(f"Step {number}", agent, prompt)) for agent in stage.agents]
            result = "\n\n".join(call.result() for call in calls)
            if len(result) > 64000:
                raise ValueError("Combined output exceeded the workflow limit")
        return result
