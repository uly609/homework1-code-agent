"""Review one selected browser buffer against other explicitly chosen buffers."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.code_agent.agent import CodeReviewAgent
from app.code_agent.memory import ConversationMemory
from app.code_agent.schemas import CodeAgentRequest
from app.code_agent.symbols import SymbolIndex
from app.code_agent.tools import build_registry


class ProjectReview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    active: str
    context: dict[str, str] = Field(min_length=1, max_length=7)
    request: CodeAgentRequest

    @model_validator(mode="after")
    def check_buffers(self):
        if self.active in self.context:
            raise ValueError("Duplicate filename")
        for name in [self.active, *self.context]:
            if (
                not name.endswith(".py")
                or len(name) > 180
                or not name.isprintable()
                or "/" in name
                or "\\" in name
            ):
                raise ValueError("Invalid filename")
        if len(self.request.code) + sum(map(len, self.context.values())) > 200000:
            raise ValueError("Source limit exceeded")
        return self


async def review_buffers(project: ProjectReview) -> dict:
    index = SymbolIndex({project.active: project.request.code, **project.context})
    registry = build_registry()
    registry.register("find_symbol", index.tool)
    response = await CodeReviewAgent(
        registry=registry, memory=ConversationMemory()
    ).run(project.request, source_path=project.active)
    # Show independently verified name matches even when the model skips lookup.
    links = []
    for name, hits in index.entries.items():
        calls = [h for h in hits if h["file"] == project.active and h["kind"] == "call"]
        definitions = [
            h for h in hits if h["file"] != project.active and h["kind"] == "definition"
        ]
        if calls and definitions:
            for target in definitions:
                links.append(
                    {
                        "symbol": name,
                        "caller_line": calls[0]["line"],
                        "count": len(calls),
                        "file": target["file"],
                        "line": target["line"],
                        "snippet": index.definitions[target["file"], target["line"]],
                    }
                )
                if len(links) >= 30:
                    break
        if len(links) >= 30:
            break
    return {
        **response.model_dump(mode="json"),
        "links": links,
        "unparsed": index.unparsed,
    }
