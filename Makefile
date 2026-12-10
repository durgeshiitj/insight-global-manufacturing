.PHONY: setup dev-api dev-web test
setup:
	cd backend && python -m venv .venv && .venv/Scripts/pip install -r requirements.txt
	cd frontend && npm install
dev-api:
	cd backend && .venv/Scripts/uvicorn app.main:app --reload --port 8000
dev-web:
	cd frontend && npm run dev
test:
	cd backend && .venv/Scripts/pytest -q
