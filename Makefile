LAB := infra/scripts/lab.sh

.PHONY: up down deploy smoke status url provision test local local-down

up:        ## session start: launch EC2, deploy latest, smoke-test, register with Claude Code
	@$(LAB) up
down:      ## session end: terminate EC2 (volume deleted)
	@$(LAB) down
deploy:    ## redeploy latest to a running instance
	@$(LAB) deploy
smoke:     ## smoke-test the live server
	@$(LAB) smoke
status:
	@$(LAB) status
url:
	@$(LAB) url
provision: ## one-time AWS setup: SSM params, IAM roles, security group (no instance)
	@infra/scripts/provision.sh

test:      ## unit tests
	cd servers/core && uv run pytest -q

local:     ## full stack on this machine at https://localhost:8443/core/mcp
	MCP_HOST=localhost HTTPS_PORT=8443 docker compose -p mcpdemo-local --env-file .env up -d --build
local-down:
	MCP_HOST=localhost docker compose -p mcpdemo-local --env-file .env down
