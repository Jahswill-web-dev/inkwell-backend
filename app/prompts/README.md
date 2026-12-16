# Prompt library

Look up prompts by registry ID, never by a user-supplied path. The registry points to the
active instruction file, shared policies and check catalogue. v1.md preserves the former
fix-only contract for reference. It is not compatible with the v2 validator.

For a new version, copy the active file, update the registry version and path, test both empty
and populated outputs, then restart workers. Bump the version for shared policy or catalogue
changes too. Git tracks these files together. Roll back matching prompt and schema changes together.
Checks require an enabled flag, all named capabilities, and a matching candidate builder in
app/modules/seo/ai_review.py. Do not enable new checks without collecting and testing their evidence.
Only the supported subset is sent to the model. Execution history is saved with each audit run.
