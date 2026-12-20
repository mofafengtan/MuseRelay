"""Transport-neutral hook for a future MCP host. No server or SDK required."""
from api import COMMANDS,call,schema

def list_tools():
    return [schema(name) for name in COMMANDS]

def call_tool(name,arguments):
    return call(name,arguments)
