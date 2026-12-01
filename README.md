# Clawdito ✻

Two widgets for Hyprland (GTK3 + gtk-layer-shell). Dependencies come from `nix-shell`, so there is nothing to install:

- **Clawdito** (`pet.py`): an ASCII desktop pet (Clawd meets a Pokémon) on the *overlay* layer. It is a chat backed by
  `claude -p --model haiku`. It only has web search and page fetching (`WebSearch`, `WebFetch`), with no shell or file access.
  It runs with `--safe-mode`, so it loads no CLAUDE.md, memory, skills, plugins, hooks or MCP servers.
- **Usage** (`usage.py`): a card on the desktop layer (below your windows) showing the 5-hour and 7-day usage of each account.

## Usage

```
./clawdito            # both widgets
./clawdito pet | usage
./clawdito toggle     # open or close the chat (for a keybind)
./clawdito stop
./clawdito login "Account 3"  # log the CLI into that account (/login, then /exit)
```

Clawdito: **drag** to move · **click** to open the chat · **double-click** for mini mode · **right-click** for the menu
(new conversation, pick account, quit). It falls asleep after 5 minutes of inactivity.

## Accounts

Accounts live in `~/.config/clawdito/config.json`. Each account can have:

- `config_dir`: its own `CLAUDE_CONFIG_DIR`. After `clawdito login <name>` you get **live** data
  (percentage and reset time from `/api/oauth/usage`), and the account can also be used for the chat.
- `desktop_profile`: without a login, the widget uses the latest sample saved by Claude Desktop
  (`plan-usage-history.json`). That sample has no reset time and only updates while the app is open.

`chat_account` sets the account the chat uses. With `"auto"`, it picks the logged-in account with the most headroom in the 5-hour window.

## Hyprland (optional, in hyprland.lua / home-manager)

- Autostart: `<path>/clawdito`
- Keybind: `<path>/clawdito toggle`
- Layer namespaces: `clawdito` and `clawdito-usage` (handy for blur layerrules).
