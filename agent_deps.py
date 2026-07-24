"""Dependency object threaded through every tool call via RunContext[AgentDeps].

Split into its own module (rather than living in agent.py) so tools/*.py can
import the type without importing agent.py itself and creating a cycle,
since agent.py needs to import every tools module to register them.
"""
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy.orm import Session


@dataclass
class AgentDeps:
    session: Session
    chat_id: str
    # Tools that generate a file (invoice PDF, sales deck) append the path
    # here instead of trying to smuggle a file through the text response;
    # app.py sends everything in this list back to the chat after the run.
    pending_files: list[Path] = field(default_factory=list)
