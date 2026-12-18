"""Modular Multi-Agent AI package for MH Assistant."""

from .base import AgentMessage, AgentTaskRequest, AgentTaskResponse, BaseAgent
from .message_bus import AgentMessageBus
from .registry import AgentRegistry
from .screen_observer import ScreenObserverAgent
from .skill_registry import AgentSkillSpec, ModularSkillRegistry
from .specialists import (
    APIIntegrationAgent,
    BrowserResearchAgent,
    CodingAgent,
    ComputerOperatorAgent,
    DataExcelAgent,
    FilesDocumentsAgent,
    KnowledgeManagementAgent,
    MediaAgent,
    QAAgent,
    RecoveryAgent,
    SystemAgent,
)

__all__ = [
    "APIIntegrationAgent",
    "AgentMessage",
    "AgentMessageBus",
    "AgentRegistry",
    "AgentSkillSpec",
    "AgentTaskRequest",
    "AgentTaskResponse",
    "BaseAgent",
    "BrowserResearchAgent",
    "CodingAgent",
    "ComputerOperatorAgent",
    "DataExcelAgent",
    "FilesDocumentsAgent",
    "KnowledgeManagementAgent",
    "MediaAgent",
    "ModularSkillRegistry",
    "QAAgent",
    "RecoveryAgent",
    "ScreenObserverAgent",
    "SystemAgent",
]
