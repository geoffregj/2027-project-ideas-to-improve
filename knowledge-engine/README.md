# Offline Knowledge Engine

Searches your own notes and PDFs by subject. No internet and no AI model.

```bash
python3 termux_knowledge.py --list
python3 termux_knowledge.py -d ~/notes
python3 termux_knowledge.py -p law -q "your question"
```
Inside the program: `:add law ~/KB/law`, `:use law`, `:quiz`, `help`, `exit`.

Optional PDF support: `pkg install poppler` (Termux), `sudo apt install poppler-utils` (Mint), or `pip install pypdf`.
