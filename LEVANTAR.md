# Comandos rápidos — URZA

## Backend (API + Bot de Telegram)

```powershell
cd backend
..\.venv\Scripts\python.exe manage.py runserver 8000
```

- API salud: http://localhost:8000/salud
- Swagger / Docs: http://localhost:8000/docs

---

## Backend Admin (Django Admin)

Corre en el mismo servidor del backend (`runserver 8000`).

- Panel Django Admin: http://localhost:8000/admin/

*(Solo la primera vez, si todavía no creaste las tablas o el usuario admin:)*

```powershell
cd backend
..\.venv\Scripts\python.exe manage.py migrate
..\.venv\Scripts\python.exe manage.py createsuperuser
```

---

## Frontend (Tienda + Panel del Vendedor)

**Modo desarrollo (puerto `5173`):**

```powershell
cd frontend
npm run dev
```

- Tienda: http://localhost:5173/
- Panel del vendedor (Mesa Central): http://localhost:5173/vendedor.html

**Modo preview / producción (puerto `4173`, el que usa Tailscale Funnel):**

```powershell
cd frontend
npm run build
npm run preview
```

- Tienda: http://localhost:4173/
- Panel del vendedor (Mesa Central): http://localhost:4173/vendedor.html
