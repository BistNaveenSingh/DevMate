# 🤖 DevMate

**AI-powered Discord coding assistant for developers and students.**

> **Current version: Level 1 — Discord Foundation**

---

## What is DevMate?

DevMate is a Discord bot built incrementally from a simple slash-command bot (Level 1) to a full-featured AI coding assistant with challenges, XP, leaderboards, and OpenAI integration (Level 6).

## Project structure

```
DevMate/
│
├── bot/
│   ├── __init__.py          # Package marker
│   ├── main.py              # Entry point — creates bot, loads cogs, connects
│   │
│   ├── commands/            # Slash commands (each file = one cog)
│   │   ├── ping.py          # /ping — latency check
│   │   ├── hello.py         # /hello — welcome greeting
│   │   └── help.py          # /help — list all commands
│   │
│   ├── events/              # Event listeners (Level 2+)
│   ├── services/            # Business logic services (Level 3+)
│   └── utils/               # Shared helpers
│
├── tests/
│   └── test_bot.py          # Offline tests for bot assembly
│
├── .env.example             # Template for environment variables
├── .gitignore
├── requirements.txt
├── pyproject.toml
├── pytest.ini
└── README.md
```

## Quick start

### 1. Prerequisites

- **Python 3.12+** — [Download](https://www.python.org/downloads/)
- **A Discord bot token** — see [Creating a bot](#creating-a-discord-bot) below

### 2. Clone & install

```bash
git clone https://github.com/YOUR_USERNAME/DevMate.git
cd DevMate

# Create a virtual environment
python -m venv venv

# Activate it
# Windows:
venv\Scripts\activate
# macOS/Linux:
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

### 3. Configure your token

```bash
# Copy the example env file
cp .env.example .env

# Edit .env and paste your bot token
DISCORD_TOKEN=your-token-here
```

> ⚠️ **Never commit `.env` to Git.** It's already in `.gitignore`.

### 4. Run the bot

```bash
python -m bot.main
```

You should see:

```
2026-08-19 00:00:00 │ INFO     │ devmate │ Logged in as DevMate#1234 (ID: ...)
2026-08-19 00:00:00 │ INFO     │ devmate │ Connected to 1 guild(s)
2026-08-19 00:00:00 │ INFO     │ devmate │ Synced 3 slash command(s)
```

### 5. Test the commands

In any channel where the bot is present:

| Command | Response / Function |
|---------|---------------------|
| `/ping` | 🏓 Pong! Latency: **X ms** |
| `/hello` | 👋 Welcome to **DevMate**, YourName! |
| `/help` | 📖 Embed listing all available commands and groups |
| `/template sample` | 📄 Download ready-to-use sample server JSON template |
| `/template export` | 📦 Export your current server structure as a JSON file |
| `/template apply` | ⚙️ Upload a `.json` template file to wipe & build the server |
| `/template wipe` | 🧹 Clean wipe channels and custom roles (`confirm: CONFIRM`) |

### 6. Run tests

```bash
pytest
```

---

## Creating a Discord bot

1. Go to the [Discord Developer Portal](https://discord.com/developers/applications)
2. Click **New Application** → name it **DevMate**
3. Go to **Bot** → click **Reset Token** → copy the token
4. Paste the token into your `.env` file

### Inviting the bot to your server

1. Go to **OAuth2 → URL Generator**
2. Under **Scopes**, check:
   - `bot`
   - `applications.commands`
3. Under **Bot Permissions**, check:
   - Send Messages
   - Use Slash Commands
   - Embed Links
4. Copy the generated URL → open it in your browser → select your server

---

## Roadmap

| Level | Features | Status |
|-------|----------|--------|
| 1 | Discord foundation, slash commands | ✅ Current |
| 2 | Welcome system, moderation, server utilities | ⬜ |
| 3 | PostgreSQL, XP, levels, streaks, badges, leaderboard | ⬜ |
| 4 | Coding challenges, DSA, GitHub integration | ⬜ |
| 5 | Production-ready: Docker, auth, testing, logging | ⬜ |
| 6 | AI assistant: /ask, /debug, /explain, /review, /quiz | ⬜ |

---

## Tech stack

| Layer | Technology |
|-------|-----------|
| UI | Discord |
| Bot | Python 3.12+, discord.py |
| Config | python-dotenv |
| Testing | pytest |
| *Future: DB* | PostgreSQL, SQLAlchemy |
| *Future: API* | FastAPI |
| *Future: AI* | OpenAI API |
| *Future: VCS* | GitHub API |

---

## License

MIT
