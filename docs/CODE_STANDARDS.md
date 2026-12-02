# Code standards

1. Keep it simple, do not overcomplicate.
2. Comments in the way you would explain it to a beginner who is learning to become FDE
3. Be concise: a short README and no emojis.
4. IMPORTANT: avoid overly defensive code. Handle exceptions only when necessary.
5. Use uv: ALWAYS `uv run`, NEVER `python3`.
6. TypeScript: strict mode, never `any`.
7. Check and change a status in one step: an `UPDATE ... WHERE status = '<the status expected>'` whose row count you check, or a primary key, never a read followed by a separate write. Two requests at the same moment can both pass a read.
8. Before undoing or releasing work after an error, read where it stands now. The error may have come after the work was done.
9. A rule the product depends on lives in code, not only in the prompt: the prompt guides, the code enforces. That includes tools the model calls in the same turn, which LangChain runs at the same time.
10. A tool returns only what the model needs next, not a whole record it has already read. The model pays for every word it gets back, on every later call.
11. For anything asynchronous in the dashboard, such as polling or a button that posts, say in a comment what happens to an answer that arrives late, out of order, or after the user acts again.
12. A message shown to the user says only what the code knows: word it so it is true for every failure that can show it.
