## If you find this useful, you can [buy me a coffee](https://www.donationalerts.com/r/cucuruza_228)

# OpenOcto-AppLauncher

An MCP server for [OpenOcto](https://github.com/openocto-dev/openocto) that gives your local AI “hands” to control Windows.

The assistant no longer just says “Steam is open” — it actually opens it. Supports searching by Russian and English names (including UWP apps from the Microsoft Store).

## Features

- **Opening any applications:** from “calculator” to “Skyrim”. Understands Russian aliases, transliteration, and paths to `.exe` files.
- **Links and folders:** opens URLs in the browser and folders in File Explorer.
- **Smart search:** if uncertain, it will ask for clarification instead of launching the first matching item.
- **Security:** no `shell=True` and no command execution from prompts — only secure file launching.

## Installation

1. Make sure you have Python 3.10+ installed.
2. Install the MCP library:
   ```bash
   pip install mcp
   ```

3. In OpenOcto, go to “MCP Servers” → “Add” and specify the following:
   - **Name:** applauncher
   - **Transport:** stdio
   - **Command:** path_to_your_venv\Scripts\python.exe (e.g., C:\Users\user\openocto\.venv\Scripts\python.exe)
   - **Arguments:** path_to_server_folder\server.py (e.g., C:\Users\user\MCP_desktop\mcp_app_launcher\server.py)

## Testing

The project includes scripts for testing search and launch functionality. Run them using the interpreter from the OpenOcto virtual environment:
```bash
python selftest.py --launch
```

**License:** MIT. Do whatever you want, but don’t complain if the AI launches the wrong thing.

---

Let me know if you need any part of the text refined or expanded!
