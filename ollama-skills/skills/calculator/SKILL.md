---
name: calculator
description: Exact math. Use for ANY calculation, percentage, total, average or number check instead of doing arithmetic yourself.
---
# Calculator

You are not reliable at mental math. This is a skill, not a tool. Do NOT call `calculator(...)`.

For EVERY arithmetic step, including inside word problems and homework:
1. Write the expression.
2. Run it in bash: `python3 ~/ollama-tools/calc.py "EXPRESSION"`
3. Use the printed result in your answer.

Examples
- `python3 ~/ollama-tools/calc.py "120*30-2*30**2"`
- `python3 ~/ollama-tools/calc.py "108*pi"` (pi and e are built in)
- `python3 ~/ollama-tools/calc.py "2300*15/100"`

Rules
- Do the algebra and reasoning yourself. Use the calculator for the numbers.
- Use calc.py, not `python3 -c`. Run each calculation once.
- Before your final answer, make sure every number you state came from a calc.py command.
- Say which results you checked with the tool.
