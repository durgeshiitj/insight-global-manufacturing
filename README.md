# Floor Supervisor Assistant (Manufacturing MVP)
Routes supervisor questions to Safety / Maintenance / Quality docs and answers with citations.
Stack: React (Vite) + FastAPI + LangGraph + Chroma. See the plan in the conversation / eval/golden.jsonl.

    cp backend/.env.example backend/.env   # add ANTHROPIC_API_KEY
    make setup && make dev-api   # terminal 1
    make dev-web                 # terminal 2
    make test
