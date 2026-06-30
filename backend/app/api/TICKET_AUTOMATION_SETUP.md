# AI Ticket Automation Setup

## 1) Database Setup (Supabase PostgreSQL)

Run the SQL in `ticket_table.sql` in your Supabase SQL Editor.

## 2) n8n Workflow Import

1. Open n8n.
2. Import `n8n_ticket_workflow.json`.
3. Configure credentials:
   - Postgres credential: Supabase PostgreSQL connection
   - Gmail OAuth2 credential: your support mailbox
   - OpenAI credential configured for LiteLLM proxy (base URL = `https://litellm.amzur.com`)
4. Activate the workflow.

## 3) Gemini Classification Prompt

In the AI node, use the prompt text from `ticket_automation_prompt.txt`.
It enforces strict JSON output:
- category
- priority
- response

## 4) Backend to n8n Handshake

Backend sends:

Create payload:
```json
{
  "action": "create",
  "user_email": "user@company.com",
  "message": "Login page not working"
}
```

Close payload:
```json
{
  "action": "close",
  "ticket_id": 5
}
```

Header:
- `x-webhook-secret: <N8N_WEBHOOK_SECRET>`

## 5) Frontend Route

Open:
- `/ai-ticket-automation`

Tabs:
- Create Ticket
- My Tickets

Supports:
- natural language ticket creation
- status filter
- priority-sorted table
- close workflow trigger
- live refresh
- toast notifications
