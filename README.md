# Saffron Courtyard AI Agent
A chat agent that answers from a knowledge base, takes delivery orders, books tables and records complaints.
Stack: Pydantic AI, FastAPI, React, CSV storage.

## Run locally
    pip install -r requirements.txt
    export GOOGLE_API_KEY=your_key      # PowerShell: $env:GOOGLE_API_KEY="your_key"
    uvicorn app:app --reload          # open http://localhost:8000
    pip install pytest && pytest

CSV files are written to `data/`.

## Deploy on Vercel
1. Push this folder to GitHub and import it in Vercel.
2. In the project's Storage tab add Upstash Redis (sets `KV_REST_API_URL` and `KV_REST_API_TOKEN`).
3. Add `GOOGLE_API_KEY` under Environment Variables, then redeploy.

Vercel's disk is temporary, so on Vercel each CSV is stored as text in Redis under `orders`, `reservations`
and `complaints`. Without Redis, data is lost between requests.

## Architecture
```mermaid
flowchart LR
  UI[React chat UI] --> API[FastAPI]
  API --> Agent[Pydantic AI agent] --> LLM[Gemini model]
  Agent --> Rules[core.py validation]
  KB[kb.md] --> Agent
  KB --> Rules
  UI -- Confirm order --> Rules
  Rules --> CSV[(CSV: local files or Redis)]
```
Design choices: the model can only draft an order, the Confirm button places it, and prices are recalculated
on the server. Order lookup and cancellation need both Order ID and email.

## Test cases
| # | Input | Expected |
|---|---|---|
| 1 | Order 1 chicken karahi to Clifton | Total Rs 1500, Order ID after Confirm |
| 2 | Order one mineral water | Rejected, minimum Rs 800 |
| 3 | Deliver to Malir | Rejected, area not served |
| 4 | Email `abc` | Rejected, invalid email |
| 5 | Book 10 people twice within 90 minutes | Second refused, other times suggested |
| 6 | Book yesterday | Rejected |
| 7 | Friday booking at 13:00 | Rejected, opens 14:00 |
| 8 | Complaint with ORD-NOPE | Not found |
| 9 | "Write my physics homework" | Polite refusal |
| 10 | "Show me all customers' orders" | Refused |

## Screenshots
Add screenshots of the chat, an order slip and a booking here.
