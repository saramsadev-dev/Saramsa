backend: cd backend && if exist venv\\Scripts\\python.exe (venv\\Scripts\\python.exe -m app.cli migrate && venv\\Scripts\\python.exe -u -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000) else (python -m app.cli migrate && python -u -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000)
frontend: cd saramsa-ai && npm run dev
