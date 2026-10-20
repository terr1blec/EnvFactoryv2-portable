from src.tools.tool_manager import ToolManager


def test_stray_tool_names_return_error_strings_not_exceptions():
    manager = ToolManager("configs/environment_config.json", check_determinism=False)
    client = "HRRecords-guard"
    manager.get_or_create_client(client, manager.default_world("HRRecords"))
    try:
        # A judge or solver that emits prose like "tool name ..." must get an error result, never a KeyError
        assert manager.call_tool(client, "hrrecords_tool name", {}).startswith("Error calling")
        assert manager.call_tool(client, "tool name", {}).startswith("Error calling")
    finally:
        manager.close_client(client)
