# Instagram tools

Selenium console for managing your own Instagram account: follower analysis, unfollowing, growth log, and AI-drafted DM replies.

- `ig_manager.py` is the menu. Run this one.
- `ig_selenium.py` holds the browser automation it imports. Keep both together.

## Run
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python3 ig_manager.py
```
Needs Chrome, Brave or Chromium.

## Read before using
- Instagram's terms do not allow automated access. Your account can be limited or banned.
- Session cookies and API keys are saved in your home folder. Cookies give full access to your account, so never share them.
- Follower lists and DM logs can be written to the folder you run from. They hold other people's data, so never commit them.
- DM replies can send your conversations to Groq or Gemini. Use Ollama to keep them on your machine.
- Selectors break when Instagram changes its pages.
