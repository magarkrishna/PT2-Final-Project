# PT2 Final Project

## Group Members

| Name | Student ID | Role |
|------|------------|------|
| Magar Krishna | 20243120001 | TBD |
| Hosen Sakhawat | 20243120015 | TBD |
| Ngoyi Ilunga Herve Emmanuel | 20243120090 | TBD |
| Islam MD Jiarul | 20243120027 | TBD |

## Architecture Overview

This project is structured as a containerized multi-service application orchestrated with Docker Compose.

- **frontend/** — Client-facing web application (UI). Communicates with the backend API.
- **backend/** — API/server layer. Handles business logic, data access, and communication with the ML service and database.
- **ml/** — Machine learning service. Exposes model inference/prediction functionality to the backend.
- **database/** — Database-related assets (e.g., initialization scripts, migrations) for the PostgreSQL instance.
- **db (service)** — PostgreSQL 16 (Alpine) container providing persistent relational storage via a named Docker volume.

Services communicate over a shared Docker bridge network (`app-network`). The backend waits for the database to be healthy before starting, and depends on the ML service being available.

## Prerequisites

- [Docker](https://docs.docker.com/get-docker/) (Engine 20+ recommended)
- [Docker Compose](https://docs.docker.com/compose/install/) (v2+, included with Docker Desktop)
- (Optional) A `.env` file in the project root, based on `.env.example`, to override default configuration.

## How to Run

1. **Clone/copy the project** and navigate to the project root:
   ```bash
   cd PT2-Final-Project
   ```

2. **(Optional) Configure environment variables:**
   ```bash
   cp .env.example .env
   # Edit .env as needed
   ```

3. **Build and start all services:**
   ```bash
   docker compose up --build
   ```

4. **Access the services (default ports):**
   - Frontend: `http://localhost:3000`
   - Backend API: `http://localhost:8000`
   - ML Service: `http://localhost:5000`
   - PostgreSQL: `localhost:5432`

5. **Stop the stack:**
   ```bash
   docker compose down
   ```

   To also remove the Postgres data volume:
   ```bash
   docker compose down -v
   ```
