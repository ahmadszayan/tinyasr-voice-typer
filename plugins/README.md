# TinyASR Custom Plugins (`plugins/`)

Drop any `.py` file into this folder to extend TinyASR Voice Typer offline without modifying core code.
Each plugin runs in an isolated try/except wrapper so errors never crash the app.

## Example Plugin (`plugins/my_filter.py`)

```python
def transform_text(text: str, lang_code: str) -> str:
    \"\"\"Optional hook: modify dictated text before typing.\"\"\"
    return text.replace("my company", "Acme Studio")

def on_commit(text: str, lang_code: str) -> None:
    \"\"\"Optional hook: react after text is committed.\"\"\"
    pass
```
