# FieldPulse KPI Dashboard

> Automated technician performance tracking powered by the FieldPulse API and a Streamlit dashboard.

## Overview

Tracking technician KPIs by hand was eating up too much time. This tool automates that process by syncing work orders, invoices, and schedules from the FieldPulse field service management API into a local SQLite database, then surfacing conversion rates, revenue, and per-technician performance in an interactive Streamlit dashboard. What used to be a manual weekly task now runs on-demand with a single script.

## Tech Stack

- **Python 3.12**
- **Streamlit** — interactive dashboard UI
- **Pandas / NumPy** — data transformation and metric calculation
- **Altair** — charts and visualizations
- **SQLite** — local database for synced data
- **Requests** — FieldPulse API client with retry logic
- **python-dotenv** — environment-based credential management
- **FieldPulse REST API** — source of work orders, invoices, and customer data

## Getting Started

### Prerequisites

- Python 3.10+
- A FieldPulse account with API access
- `pip` or a virtual environment manager

### Installation

```bash
git clone https://github.com/dylanlee3024/FieldPulse-KPI.git
cd FieldPulse-KPI

python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate

pip install -r requirements.txt
```

### Required Configuration

Copy `.env.example` to `.env` and fill in your credentials:

```bash
cp .env.example .env
```

| Variable | Description |
|---|---|
| `FIELDPULSE_API_KEY` | Your FieldPulse API key (from account settings) |
| `FIELDPULSE_BASE_URL` | API base URL (pre-filled in `.env.example`) |

Then initialize and sync the database:

```bash
python sync_invoices.py      # Sync invoice + customer data
python sync_work_orders.py   # Sync work order assignments
```

Run the dashboard:

```bash
streamlit run dashboard.py
```

> ⚠️ Note: The `.env` file containing your API key and the local `.db` database have been excluded from this repository for security. You will need to supply your own FieldPulse API key and run the sync scripts to populate the database before the dashboard will show data.

## Engineering Notes

### Challenges

The FieldPulse API lacks straightforward relational links between its entities — no foreign keys, no direct invoice-to-technician endpoint. Attributing an invoice to the technician who did the work required a multi-hop traversal: customer → invoices → work order → assignments → back to invoice. This meant pulling far more data than should be necessary, including full customer records, just to resolve who completed a given job.

Validating results was also harder than expected. With no ground truth to compare against, we had to manually cross-check the dashboard numbers against known invoices to build confidence in the sync logic and make sure nothing was being double-counted or dropped.

### Breakthroughs

The biggest unlock was agreeing on a clear KPI model — specifically, defining what counts as a conversion. A dispatch fee (the initial visit charge) is an *opportunity*, not a conversion. An accepted estimate or paid invoice that follows is the *conversion*. The tricky case was the attribution window: if a dispatch happens in January and the follow-up job closes in March, does the dispatcher get credit? We built a configurable attribution window (adjustable in the dashboard sidebar) so the team could decide that for themselves rather than baking in an assumption that might be wrong.

## Screenshots

<!-- screenshots -->

## License

MIT
