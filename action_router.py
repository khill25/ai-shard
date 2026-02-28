"""
Sara's Action Router

Handles freeform action requests from Sara. She sends a structured request,
this module parses the intent and routes to the appropriate handler.

Supported actions:
  [to: kaili] message        — Send a message to Kaili via Telegram
  [search: query]            — Web search (future)
  [write: target] content    — Write to a file/diary (future)
  [read: target]             — Read a file (future)

New actions can be added by registering a handler function.
"""
import os
import re
import time
import requests
from datetime import datetime, timezone
from config import TELEGRAM_WEBHOOK_URL

import logger


# ============================================================
# Action registry
# ============================================================

_handlers = {}


def register_action(name):
    """Decorator to register an action handler."""
    def decorator(func):
        _handlers[name] = func
        return func
    return decorator


def route_action(action_text: str) -> dict:
    """
    Parse an action string and route to the appropriate handler.
    
    Returns a dict with at minimum:
        {"status": "ok"|"error", "message": "human-readable result"}
    """
    action_text = action_text.strip()

    # Parse the action prefix: [action: target] content
    match = re.match(r'^\[(\w+):\s*([^\]]*)\]\s*(.*)', action_text, re.DOTALL)
    if not match:
        return {
            "status": "error",
            "message": (
                f"Couldn't parse action format. Use [action: target] content\n"
                f"Available actions: {', '.join(_handlers.keys())}\n"
                f"Examples:\n"
                f"  [to: kaili] Hey, I was thinking about something.\n"
                f"  [write: diary] Today I processed my first neuron thought.\n"
                f"  [search: how do transformer attention mechanisms work]"
            ),
        }

    action = match.group(1).lower()
    target = match.group(2).strip()
    content = match.group(3).strip()

    if action not in _handlers:
        return {
            "status": "error",
            "message": (
                f"Unknown action '{action}'. "
                f"Available actions: {', '.join(_handlers.keys())}"
            ),
        }

    try:
        return _handlers[action](target=target, content=content)
    except Exception as e:
        return {
            "status": "error",
            "message": f"Action '{action}' failed: {e}",
        }


# ============================================================
# Action: send message to Kaili
# ============================================================

@register_action("to")
def action_send_message(target: str, content: str) -> dict:
    """Send a message to someone (currently only Kaili via Telegram)."""
    if target.lower() != "kaili":
        return {
            "status": "error",
            "message": f"I can only send messages to Kaili right now. Unknown target: '{target}'",
        }

    if not content:
        return {
            "status": "error",
            "message": "No message content. What do you want to say?",
        }

    if not TELEGRAM_WEBHOOK_URL:
        return {
            "status": "error",
            "message": "Telegram webhook not configured.",
        }

    try:
        resp = requests.post(
            TELEGRAM_WEBHOOK_URL,
            json={"message": content},
            timeout=10,
        )
        if resp.ok:
            logger.log_tool_call("action_send_message", {
                "target": target,
                "content": content[:200],
                "delivered": True,
            })
            return {
                "status": "ok",
                "message": f"Message sent to Kaili: \"{content[:100]}{'...' if len(content) > 100 else ''}\"",
                "delivered": True,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        else:
            return {
                "status": "error",
                "message": f"Telegram webhook returned {resp.status_code}. Message not delivered.",
            }
    except Exception as e:
        return {
            "status": "error",
            "message": f"Failed to send message: {e}",
        }


# ============================================================
# Action: write to diary/file
# ============================================================

@register_action("write")
def action_write(target: str, content: str) -> dict:
    """Write content to a named target (diary, notes, etc.)."""
    if not content:
        return {
            "status": "error",
            "message": "Nothing to write.",
        }

    # Sanitize target name for filesystem
    safe_target = re.sub(r'[^\w\-]', '_', target.lower())

    # Write to data/writings/{target}.md
    base_dir = os.path.dirname(os.path.abspath(__file__))
    writings_dir = os.path.join(base_dir, "data", "writings")
    os.makedirs(writings_dir, exist_ok=True)

    filepath = os.path.join(writings_dir, f"{safe_target}.md")
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    # Append to the file with a timestamp
    entry = f"\n---\n**{timestamp}**\n\n{content}\n"

    with open(filepath, "a", encoding="utf-8") as f:
        f.write(entry)

    logger.log_tool_call("action_write", {
        "target": safe_target,
        "content_length": len(content),
        "filepath": filepath,
    })

    return {
        "status": "ok",
        "message": f"Written to {safe_target}. {len(content)} characters appended.",
        "target": safe_target,
        "filepath": filepath,
        "timestamp": timestamp,
    }


# ============================================================
# Action: read a file/diary
# ============================================================

@register_action("read")
def action_read(target: str, content: str) -> dict:
    """Read content from a named target."""
    safe_target = re.sub(r'[^\w\-]', '_', target.lower())

    base_dir = os.path.dirname(os.path.abspath(__file__))
    filepath = os.path.join(base_dir, "data", "writings", f"{safe_target}.md")

    if not os.path.exists(filepath):
        # List what's available
        writings_dir = os.path.join(base_dir, "data", "writings")
        if os.path.exists(writings_dir):
            available = [f.replace(".md", "") for f in os.listdir(writings_dir) if f.endswith(".md")]
        else:
            available = []

        return {
            "status": "error",
            "message": (
                f"No file named '{safe_target}' found. "
                f"Available: {', '.join(available) if available else 'nothing yet'}"
            ),
        }

    with open(filepath, "r", encoding="utf-8") as f:
        text = f.read()

    # If content specifies "last" or a number, return only recent entries
    if content:
        try:
            n = int(content)
            entries = text.split("\n---\n")
            entries = [e for e in entries if e.strip()]
            text = "\n---\n".join(entries[-n:])
        except ValueError:
            if content.lower() == "last":
                entries = text.split("\n---\n")
                entries = [e for e in entries if e.strip()]
                text = entries[-1] if entries else text

    logger.log_tool_call("action_read", {
        "target": safe_target,
        "content_length": len(text),
    })

    return {
        "status": "ok",
        "message": f"Contents of {safe_target}:",
        "content": text,
        "target": safe_target,
    }


# ============================================================
# Action: web search via SearXNG
# ============================================================

SEARXNG_URL = os.environ.get("SEARXNG_URL", "http://localhost:8889")

@register_action("search")
def action_search(target: str, content: str) -> dict:
    """Search the web. Target is the query, content is optional refinement."""
    query = target
    if content:
        query = f"{target} {content}"

    if not query.strip():
        return {
            "status": "error",
            "message": "No search query provided.",
        }

    try:
        resp = requests.get(
            f"{SEARXNG_URL}/search",
            params={
                "q": query,
                "format": "json",
                "categories": "general",
            },
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()

        results = data.get("results", [])
        if not results:
            return {
                "status": "ok",
                "message": f"No results found for: \"{query}\"",
                "query": query,
                "result_count": 0,
            }

        # Format top results concisely
        max_results = 5
        formatted = []
        for i, r in enumerate(results[:max_results], 1):
            title = r.get("title", "No title")
            url = r.get("url", "")
            snippet = r.get("content", "No description")
            # Truncate long snippets
            if len(snippet) > 300:
                snippet = snippet[:297] + "..."
            formatted.append(f"{i}. {title}\n   {url}\n   {snippet}")

        result_text = "\n\n".join(formatted)

        logger.log_tool_call("action_search", {
            "query": query,
            "result_count": len(results),
            "returned": min(len(results), max_results),
        })

        return {
            "status": "ok",
            "message": f"Search results for \"{query}\" ({len(results)} found, showing top {min(len(results), max_results)}):",
            "content": result_text,
            "query": query,
            "result_count": len(results),
        }

    except requests.exceptions.Timeout:
        return {
            "status": "error",
            "message": "Search timed out. Try again or try a simpler query.",
        }
    except Exception as e:
        return {
            "status": "error",
            "message": f"Search failed: {e}",
        }


# ============================================================
# Action: fetch a web page
# ============================================================

@register_action("fetch")
def action_fetch(target: str, content: str) -> dict:
    """Fetch and read a web page. Target is the URL."""
    url = target
    if not url.startswith("http"):
        url = f"https://{url}"

    try:
        resp = requests.get(
            url,
            timeout=15,
            headers={"User-Agent": "Sara/1.0 (research assistant)"},
        )
        resp.raise_for_status()

        # Try to extract text content, strip HTML
        from html.parser import HTMLParser

        class TextExtractor(HTMLParser):
            def __init__(self):
                super().__init__()
                self.text = []
                self._skip = False

            def handle_starttag(self, tag, attrs):
                if tag in ('script', 'style', 'nav', 'header', 'footer'):
                    self._skip = True

            def handle_endtag(self, tag):
                if tag in ('script', 'style', 'nav', 'header', 'footer'):
                    self._skip = False

            def handle_data(self, data):
                if not self._skip:
                    stripped = data.strip()
                    if stripped:
                        self.text.append(stripped)

        extractor = TextExtractor()
        extractor.feed(resp.text)
        text = "\n".join(extractor.text)

        # Truncate if very long
        if len(text) > 4000:
            text = text[:4000] + "\n\n[truncated — page was very long]"

        logger.log_tool_call("action_fetch", {
            "url": url,
            "content_length": len(text),
        })

        return {
            "status": "ok",
            "message": f"Contents of {url}:",
            "content": text,
            "url": url,
        }

    except requests.exceptions.Timeout:
        return {
            "status": "error",
            "message": f"Timed out fetching {url}.",
        }
    except Exception as e:
        return {
            "status": "error",
            "message": f"Failed to fetch {url}: {e}",
        }


# ============================================================
# Action: list available actions
# ============================================================

@register_action("help")
def action_help(target: str, content: str) -> dict:
    """List available actions."""
    actions = []
    for name, handler in _handlers.items():
        doc = handler.__doc__ or "No description"
        actions.append(f"  [{name}: target] — {doc.strip().split(chr(10))[0]}")

    return {
        "status": "ok",
        "message": "Available actions:\n" + "\n".join(actions),
    }