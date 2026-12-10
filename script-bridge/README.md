# M2 script-bridge v2

Runs on the Savant host and listens on **127.0.0.1:25768** (local connections only).
When a profile sends `cmd:run_script&prg:ruby&file:<profile>.xml`, the bridge extracts
the Ruby code after `#splitScript` in that profile and runs it with `/usr/bin/ruby`,
connecting its STDIN/STDOUT to the profile's TCP socket.

| File | Use on |
|---|---|
| `m2_script-bridge v2.xml` | Savant Linux hosts and standard macOS hosts |
| `m2_script-bridge_v2_PROHOST_MACPORTS_RUBY33.xml` | Pro Host using MacPorts Ruby 3.3 |

One-line Rubi installer used on hosts that need it:

```bash
bash <(curl -Ls "https://github.com/benumc/rubi/raw/main/rubi.sh")
```

Based on [benumc/rubi](https://github.com/benumc/rubi) — MIT License, Copyright (c) 2022 benumc.
