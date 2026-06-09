# Antigravity POS (Point of Sale) Proof of Concept (PoC)

This is a workable, multi-file Proof of Concept (PoC) for an F&B Point of Sale (POS) system. It features an **Angular Progressive Web App (PWA)** for the frontend and a **FastAPI + SQLite** backend configured for high-frequency concurrent operations.

---

## Architecture Overview

```mermaid
graph TD
    A[Angular PWA Client] <-->|REST APIs & WebSockets| B[FastAPI Backend]
    B <-->|WAL Mode / 30s Timeout| C[SQLite Database]
    B -->|Thermal Receipt Logs| D[Virtual Printer File]
```

### Key Implementations

1. **SQLite WAL Mode**:
   SQLite is configured in **Write-Ahead Logging (WAL)** mode in [database.py](file:///C:/Users/BoonTeong/pos-poc/backend/app/database.py). It operates with `PRAGMA synchronous = NORMAL` and includes a strict **30-second busy timeout** to support concurrent read/write test loads.
2. **WebSockets for Real-Time State**:
   A native WebSocket endpoint at `/ws/table-updates` is established in [main.py](file:///C:/Users/BoonTeong/pos-poc/backend/app/main.py). It synchronizes table states, print jobs, and 86'ed items instantly across all connected browsers.
3. **Optimized PWA Config**:
   The service worker template in [ngsw-config.json](file:///C:/Users/BoonTeong/pos-poc/frontend/ngsw-config.json) caches static assets (app scripts, stylesheets, and icons) using a `prefetch` strategy, but strictly enforces a **Network-First (`freshness`)** strategy with a 2-second timeout for the menu and table state endpoints.
4. **Simulated Print Hub**:
   Since browser environments cannot trigger physical silent printing, the `POST /api/print` endpoint simulates print jobs by producing styled ESC/POS thermal text grids in uvicorn console logs and appending them to a local [print_jobs.log](file:///C:/Users/BoonTeong/pos-poc/backend/print_jobs.log) queue.
5. **Polymorphic Modifiers**:
   Orders support complex polymorphic item modifications (such as side upgrades, exclusions, and custom instructions) mapped dynamically using SQLAlchemy JSON column storage in [models.py](file:///C:/Users/BoonTeong/pos-poc/backend/app/models.py).
6. **Real-time "86" Countdowns**:
   An atomic decrement endpoint `POST /api/order/item` decrements menu item stock counts by 1. When the count hits 0, it pushes a global WebSocket message disabling the item across all active screens.

---

## File Structure

```text
/pos-poc
├── /backend
│   ├── /app
│   │   ├── __init__.py      # Package initialization
│   │   ├── database.py      # SQLite connection & WAL/Timeout configuration
│   │   ├── models.py        # SQLAlchemy database schemas
│   │   ├── schemas.py       # Pydantic schemas and modifier definitions
│   │   └── main.py          # FastAPI application, REST, WS endpoints & print hub
│   ├── requirements.txt     # Python dependencies
│   └── print_jobs.log       # Virtual print log (created during printing)
│
└── /frontend
    ├── /public
    │   ├── favicon.ico
    │   └── manifest.webmanifest # PWA app configuration manifest
    ├── /src
    │   ├── /app
    │   │   ├── app.ts       # Main dashboard component logic
    │   │   ├── app.html     # Dashboard layout view template
    │   │   ├── app.css      # Core component styles (adjusted budgets)
    │   │   └── app.config.ts# Angular HttpClient and PWA registration config
    │   ├── main.ts          # Application bootstrap
    │   └── styles.css       # Global reset styles
    ├── angular.json         # Build pipeline rules & asset declarations
    ├── ngsw-config.json     # PWA cache settings (network-first for APIs)
    └── package.json         # Node dependencies
```

---

## Setup & Running Instructions

### 1. Start the FastAPI Backend

1. Navigate to the `/backend` directory:
   ```powershell
   cd backend
   ```
2. Activate the virtual environment:
   ```powershell
   .venv\Scripts\activate
   ```
3. Start the FastAPI application via Uvicorn:
   ```powershell
   uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
   ```
4. Access the API documentation at: `http://127.0.0.1:8000/docs`

---

### 2. Start the Angular PWA Frontend

1. Navigate to the `/frontend` directory:
   ```powershell
   cd frontend
   ```
2. Launch the Angular development server:
   ```powershell
   npm run start
   ```
3. Open your browser and navigate to: `http://localhost:4200`

---

## POC Features to Test

* **Real-time Synchronization**: Open `http://localhost:4200` in multiple browser windows. Change a table status or place an order. Notice all screens update immediately via WebSocket streaming.
* **86'ed Countdown Warning**:
  Go to the **Quick Tap Speed** tab, select Table 1, and click on **Double Chocolate Cookie** (starts with stock count 2). Tapping it twice reduces stock count to 0, which immediately triggers a red `86 ALERT` banner across all screens and disables the button globally.
* **Simulated Printer logs**:
  In the **Table Layout** tab, select an occupied table (e.g. Table 1), select a payment method, and click **Print & Present Bill**.
  * Check the uvicorn console output: you will see a printed thermal paper format log.
  * Check the **Simulated Print Hub** tab in the UI: the receipt will appear as a styled ticket.
  * Look at [print_jobs.log](file:///C:/Users/BoonTeong/pos-poc/backend/print_jobs.log) in the workspace to view the appended receipt ticket history.
