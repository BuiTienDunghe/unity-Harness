"""Tool schemas the model sees for the Unity Editor.

A fixed, trimmed subset of MCP for Unity (the full server lists 48 tools whose
schemas take about 120k characters, more than a small model's context). The
harness maps each of these onto one or two server calls; names outside this
list are never forwarded, which keeps `execute_code`, `execute_menu_item` and
`batch_execute` out of the agent's reach.
"""

from __future__ import annotations


def _tool(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required,
            },
        },
    }


UNITY_TOOLS = [
    _tool(
        "run_tests",
        "Compile the project in the Unity Editor and run its tests. Returns the "
        "compile errors if it does not compile, otherwise pass/fail counts and "
        "the message of each failing test.",
        {
            "mode": {
                "type": "string",
                "enum": ["EditMode", "PlayMode"],
                "description": "Which tests to run. Default EditMode.",
            },
            "test_names": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Optional full test names to run instead of all.",
            },
        },
        [],
    ),
    _tool(
        "read_console",
        "Read recent messages from the Unity Editor console.",
        {
            "types": {
                "type": "array",
                "items": {"type": "string", "enum": ["error", "warning", "log"]},
                "description": "Message types. Default error and warning.",
            },
            "count": {
                "type": "integer",
                "description": "How many recent messages. Default 10.",
            },
            "filter_text": {
                "type": "string",
                "description": "Only messages containing this text.",
            },
        },
        [],
    ),
    _tool(
        "find_gameobjects",
        "Find GameObjects in the open scene. Returns each match with its "
        "components and their serialized field values.",
        {
            "search_term": {
                "type": "string",
                "description": "Name, component type, path or tag to look for.",
            },
            "search_method": {
                "type": "string",
                "enum": ["by_name", "by_component", "by_path", "by_tag"],
                "description": "How to search. Default by_name.",
            },
        },
        ["search_term"],
    ),
    _tool(
        "manage_prefabs",
        "Inspect or edit a prefab asset through the Unity Editor. get_info and "
        "get_hierarchy list its objects and component types; get_info with a "
        "target gives that object's components with their serialized field "
        "values and the line where each starts in the file. modify_contents "
        "adds or removes components or sets serialized fields, then saves the "
        "prefab.",
        {
            "action": {
                "type": "string",
                "enum": ["get_info", "get_hierarchy", "modify_contents"],
            },
            "prefab_path": {
                "type": "string",
                "description": "Asset path, e.g. Assets/Prefabs/Player.prefab.",
            },
            "target": {
                "type": "string",
                "description": (
                    "Child object to inspect (get_info) or edit "
                    "(modify_contents), by name or path. Default: the prefab root."
                ),
            },
            "components_to_add": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Component type names to add.",
            },
            "components_to_remove": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Component type names to remove.",
            },
            "component_properties": {
                "type": "object",
                "description": (
                    "Serialized fields to set, as {component: {field: value}}, "
                    'e.g. {"Health": {"maxHp": 100}}.'
                ),
            },
        },
        ["action", "prefab_path"],
    ),
    _tool(
        "manage_components",
        "Add or remove a component, or set serialized fields, on a GameObject "
        "in the open scene. The scene is saved after a change. For a field "
        "that references an asset, pass its path, e.g. Assets/Prefabs/Coin.prefab.",
        {
            "action": {
                "type": "string",
                "enum": ["add", "remove", "set_property"],
            },
            "target": {
                "type": "string",
                "description": "Name or hierarchy path of the GameObject.",
            },
            "component_type": {
                "type": "string",
                "description": "Component type name, e.g. GameManager.",
            },
            "property": {
                "type": "string",
                "description": "Field to set (set_property).",
            },
            "value": {"description": "Value for that field (set_property)."},
            "properties": {
                "type": "object",
                "description": "Several fields at once, as {field: value}.",
            },
        },
        ["action", "target", "component_type"],
    ),
    _tool(
        "unity_reflect",
        "Look up C# types in the running Editor: the project's own classes and "
        "the Unity API. get_type lists a class's members, get_member gives one "
        "member's signature, search finds type names.",
        {
            "action": {
                "type": "string",
                "enum": ["get_type", "get_member", "search"],
            },
            "class_name": {
                "type": "string",
                "description": "Class name, e.g. CoinArena.Health or Rigidbody2D.",
            },
            "member_name": {
                "type": "string",
                "description": "Member to inspect (get_member).",
            },
            "query": {
                "type": "string",
                "description": "Text to search type names for (search).",
            },
        },
        ["action"],
    ),
    _tool(
        "validate_script",
        "Check one C# script for errors without running the tests.",
        {
            "path": {
                "type": "string",
                "description": "Script path, e.g. Assets/Scripts/Health.cs.",
            },
        },
        ["path"],
    ),
]

UNITY_TOOL_NAMES = frozenset(tool["function"]["name"] for tool in UNITY_TOOLS)
