from types import SimpleNamespace
import pytest
from src.agent.factory import _chat_tool_registry
from src.agent.tools.registry import ToolRegistry, ToolDefinition, ToolPolicy

def registry():
    r = ToolRegistry(category_timeout_map={'data': 10})
    for name in ['quote', 'history']:
        r.register(ToolDefinition(name, name, [], lambda: {'source': 'test'}, policy=ToolPolicy.declared(read_only=True)))
    return r

def test_empty_allowlist_preserves_registry():
    r = registry()
    assert _chat_tool_registry(r, SimpleNamespace(agent_chat_tool_allowlist=[])) is r

def test_subset_preserves_policy_and_timeout_without_mutation():
    r = registry()
    s = _chat_tool_registry(r, SimpleNamespace(agent_chat_tool_allowlist=['quote', 'quote']))
    assert s.list_names() == ['quote']
    assert r.list_names() == ['quote', 'history']
    assert s.get('quote') is r.get('quote')
    assert s.category_timeout_map == r.category_timeout_map

def test_unknown_tool_fails_explicitly():
    with pytest.raises(ValueError, match='unknown tools: missing'):
        _chat_tool_registry(registry(), SimpleNamespace(agent_chat_tool_allowlist=['missing']))
