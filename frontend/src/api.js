import { HttpAgent } from "@ag-ui/client"
// handles http comm and agui event stream.

export function runAgent(input, onEvent) {
  const agent = new HttpAgent({
    url: "/agui/run",
  })

  return new Promise((resolve, reject) => {
    let terminalEventReceived = false

    //listens to the response event stream and forwards each event to the callback in App.jsx
    agent.run(input).subscribe({
      next(event) {
        if (
          event.type === "RUN_FINISHED" ||
          event.type === "RUN_ERROR"
        ) {
          terminalEventReceived = true
        }

        onEvent(event)
      },

      error(error) {
        reject(error)
      },

      complete() {
        if (!terminalEventReceived) {
          reject(
            new Error("AG-UI stream ended without a terminal event.")
          )
        } else {
          resolve()
        }
      },
    })
  })
}

async function fetchJson(url, options = {}) {
  const response = await fetch(url, options)

  const data = await response.json().catch(() => ({}))

  if (!response.ok) {
    throw new Error(
      data.detail || 'The request could not be completed.'
    )
  }

  return data
}

export function getLeads() {
  return fetchJson('/console/leads')
}

export function getFollowupDrafts(leadId) {
  const query = leadId
    ? `?lead_id=${encodeURIComponent(leadId)}`
    : ''

  return fetchJson(`/console/followup-drafts${query}`)
}

export function updateLeadStatus(leadId, status) {
  return fetchJson(`/console/leads/${encodeURIComponent(leadId)}/status`, {
    method: 'PATCH',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ status }),
  })
}