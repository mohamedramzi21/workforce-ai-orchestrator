# WAO Frontend

React + TypeScript + Vite. Appelle le backend FastAPI via un proxy (`/api` → `http://localhost:8000`).

```bash
npm install
npm run dev      # http://localhost:5173 (backend : uvicorn app.main:app --reload)
npm run build    # production dans dist/
```
Variable : `WAO_API_URL` pour changer l'URL du backend en développement.
