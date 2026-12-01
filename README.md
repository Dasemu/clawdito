# Clawdito ✻

Dos widgets para Hyprland (GTK3 + gtk-layer-shell; las dependencias llegan vía `nix-shell`, no hace falta instalar nada):

- **Clawdito** (`pet.py`): mascota ASCII (Clawd + pokémon) en la capa *overlay*. Es un chat con
  `claude -p --model haiku` por debajo. Solo tiene búsqueda web y lectura de páginas (`WebSearch`, `WebFetch`): ni shell ni archivos. Arranca con `--safe-mode`, así que no carga CLAUDE.md, memoria, skills, plugins, hooks ni MCP.
- **Uso** (`usage.py`): tarjeta en la capa de escritorio (debajo de las ventanas) con el uso de 5h y 7d de cada cuenta.

## Uso

```
./clawdito            # los dos widgets
./clawdito pet | usage
./clawdito toggle     # abre o cierra el chat (para un atajo de teclado)
./clawdito stop
./clawdito login "Cuenta 3"   # inicia sesión del CLI con esa cuenta (/login y luego /exit)
```

Clawdito: **arrastrar** lo mueve · **clic** abre el chat · **doble clic** activa el modo mini · **clic derecho** abre el menú
(nueva conversación, elegir cuenta, salir). Con 5 min sin actividad se duerme.

## Cuentas

Se configuran en `~/.config/clawdito/config.json`. Cada cuenta puede tener:

- `config_dir`: un `CLAUDE_CONFIG_DIR` propio. Tras `clawdito login <nombre>` hay datos **en vivo**
  (porcentaje y hora de reinicio vía `/api/oauth/usage`), y esa cuenta también puede usarse para el chat.
- `desktop_profile`: si no hay login, se usa la última muestra que guarda Claude Desktop
  (`plan-usage-history.json`). Esa muestra no trae la hora de reinicio y solo se actualiza con la app abierta.

`chat_account: "auto"` elige la cuenta con sesión iniciada que tenga más margen en la ventana de 5h.

## Hyprland (opcional, en hyprland.lua / home-manager)

- Autoarranque: `<ruta>/clawdito`
- Atajo: `<ruta>/clawdito toggle`
- Namespaces de capa: `clawdito` y `clawdito-usage` (por si quieres añadir blur con layerrules).
