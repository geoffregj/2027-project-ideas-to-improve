# Ollama skills pack

Install:   cd into this folder, then  ./install.sh
           (if it can't find your skills folder:  ./install.sh /path/to/skills)

Test each helper by hand first:
  python3 ~/ollama-tools/calc.py "2300*15/100"
  python3 ~/ollama-tools/peek.py ~/pc_inventory
  python3 ~/ollama-tools/morning.py

Skills (14, check them with: python3 ~/ollama-tools/check_skills.py): web-search, calculator, open-file, read-pdf, pdf-tools, make-docx, make-xlsx,
make-pptx, write-doc, web-page-design, my-setup, notes-memory, morning-brief, new-skill.

Small models: raise the context so skills fit  (ollama: /set parameter num_ctx 8192).
Never run a skill's command without reading it first if the model has bash access.
