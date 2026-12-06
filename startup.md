# Session startup

Claude Code: run this at the start of every session in this repo, before other work.

1. Bring the lab up:
   ```bash
   make up
   ```
   - If an instance is already running, it is reused and redeployed; otherwise a fresh t4g.micro is
     launched (about 6 minutes). Run it in the background and carry on with other work meanwhile.
   - It deploys `latest`, runs `clients/smoke.py` against the live URL and registers `atlas-core`
     with Claude Code.
2. Report to the user, in one or two lines: the URL from `make url`, and whether the smoke test passed.
   The `atlas-core` tools appear in the next Claude Code session, not the current one.
3. If `make up` fails, show the failing step's output and stop there. Don't retry in a loop, and don't
   change AWS resources to work around it. Usual causes: expired AWS credentials (`aws sts get-caller-identity`),
   `make provision` not run, or GitHub/Let's Encrypt being slow (re-run `make up` once).
