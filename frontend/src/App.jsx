
import { useCallback, useEffect, useState } from 'react'
import { runAgent, getLeads, getFollowupDrafts, updateLeadStatus} from './api'
import './App.css'


function formatMoney(value) {
  return new Intl.NumberFormat('en-IN', {
    style: 'currency',
    currency: 'INR',
    maximumFractionDigits: 2,
  }).format(Number(value || 0))
}


function StatusBadge({ status }) {
  const value = status || 'Unknown'

  const className = value
    .toLowerCase()
    .replace(/[_\s]+/g, '-')

  const label = value.replace(/[_-]+/g, ' ')

  return (
    <span className={`status-badge status-${className}`}>
      {label.replace(/\b\w/g, (char) => char.toUpperCase())}
    </span>
  )
}


function QuotationCard({ quotation }) {
  if (!quotation) return null

  return (
    <div className="quotation-card">
      <div className="section-heading">
        <div>
          <span className="eyebrow">Generated quotation</span>
          <h3>Quotation Details</h3>
        </div>
      </div>

      <p className="muted">
        Customer: {quotation.customer_name}
      </p>

      <div className="table-wrapper">
        <table>
          <thead>
            <tr>
              <th>Product</th>
              <th>Qty</th>
              <th>Unit price</th>
              <th>Total</th>
            </tr>
          </thead>

          <tbody>
            {(quotation.items || []).map((item, index) => (
              <tr key={`${item.sku}-${index}`}>
                <td>
                  <strong>{item.product_name}</strong>
                </td>
                <td>{item.quantity}</td>
                <td>{formatMoney(item.unit_price)}</td>
                <td>{formatMoney(item.line_total)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="quotation-totals">
        <div>
          <span>Subtotal</span>
          <strong>{formatMoney(quotation.subtotal)}</strong>
        </div>
        <div>
          <span>Discount</span>
          <strong>{formatMoney(quotation.discount_amount)}</strong>
        </div>
        <div>
          <span>Tax</span>
          <strong>{formatMoney(quotation.tax_amount)}</strong>
        </div>
        <div>
          <span>Delivery</span>
          <strong>{formatMoney(quotation.delivery_charge)}</strong>
        </div>
        <div className="grand-total">
          <span>Grand total</span>
          <strong>{formatMoney(quotation.grand_total)}</strong>
        </div>
      </div>

      <p className="muted quotation-note">
        Estimated delivery: {quotation.estimated_delivery_days} days
        {quotation.validity_date
          ? ` · Valid until ${quotation.validity_date}`
          : ''}
      </p>
    </div>
  )
}

function App() {
  const [form, setForm] = useState({
    customer_name: '',
    email: '',
    message: '',
  })

  const [clarificationReply, setClarificationReply] = useState('')
  const [approvalNotes, setApprovalNotes] = useState('')

  const [agentState, setAgentState] = useState(null)
  const [workflowBusy, setWorkflowBusy] = useState(false)
  const [workflowError, setWorkflowError] = useState('') //wheather agui is currntly running or not

  const [leads, setLeads] = useState([]) // total leads
  const [selectedLeadId, setSelectedLeadId] = useState('') // lead whose data is been shown
  const [drafts, setDrafts] = useState([]) //drafts for all the leads
  const [draftsLeadId, setDraftsLeadId] = useState('') //
  const [draftsRefreshKey, setDraftsRefreshKey] = useState(0)

  const [crmConnected, setCrmConnected] = useState(false)
  const [dashboardError, setDashboardError] = useState('')
  const [dashboardBusy, setDashboardBusy] = useState(false)


  // Retrieve CRM leads and maintain the selected lead.
  const refreshLeads = useCallback(async () => {
    try {
      const data = await getLeads()
      const leadList = Array.isArray(data) ? data : []

      setLeads(leadList)
      setCrmConnected(true)
      setDashboardError('')

      setSelectedLeadId((current) => {
        // Retain the current selection if it still exists.
        if (leadList.some((lead) => lead.lead_id === current)) {
          return current
        }

        // Otherwise, select the first available lead.
        return leadList[0]?.lead_id || ''
      })
    } catch (error) {
      setCrmConnected(false)
      setDashboardError(error.message)
    }
  }, [])


  // Load leads when the application first mounts.
  useEffect(() => {
    const timerId = window.setTimeout(refreshLeads, 0)

    return () => window.clearTimeout(timerId)
  }, [refreshLeads])


  // Load quotation and follow-up data for the selected lead.
  useEffect(() => {
  // Nothing to load when no lead is selected.
    if (!selectedLeadId) return

    let ignore = false

    async function loadDrafts() {
      try {
        const data = await getFollowupDrafts(selectedLeadId)

        if (!ignore) {
          setDrafts(Array.isArray(data) ? data : [])
          setDraftsLeadId(selectedLeadId)
        }
      } catch (error) {
        if (!ignore) {
          setDrafts([])
          setDraftsLeadId(selectedLeadId)
          setDashboardError(error.message)
        }
      }
    }

    loadDrafts()

    return () => {
      ignore = true
    }
  }, [selectedLeadId, draftsRefreshKey])


  // Execute a workflow operation and process its SSE events.
  async function executeWorkflow({
    threadId,
    message,
    forwardedProps,
    resume,
  }) {

    const messages = message
      ? [
          {
            id: crypto.randomUUID(),
            role: "user",
            content: message,
          },
        ]
      : []

    const runInput = {
      threadId,
      runId: crypto.randomUUID(),
      messages,
      tools: [],// currently empty
      context: [], //empty
    }

    if (forwardedProps) runInput.forwardedProps = forwardedProps
    if (resume) runInput.resume = resume

    setWorkflowBusy(true)
    setWorkflowError("")

    let failed = false
    let latestSnapshot = null

    try {
      await runAgent(runInput, (event) => {
        if (event.type === "STATE_SNAPSHOT") {
          latestSnapshot = event.snapshot
          setAgentState(latestSnapshot)

          if (latestSnapshot.lead?.lead_id) {
            setSelectedLeadId(latestSnapshot.lead.lead_id)
          }
        }

        if (
          event.type === "RUN_FINISHED" &&
          event.outcome?.type === "interrupt"
        ) {
          const interrupt = event.outcome.interrupts?.[0]

          if (interrupt) {
            setAgentState((current) => ({
              ...current,
              status: "awaiting_approval",
              approval_interrupt_id: interrupt.id,
            }))
          }
        }

        if (event.type === "RUN_ERROR") {
          failed = true
          setWorkflowError(event.message || "Workflow failed.")
        }
      })

      return !failed

    } catch (error) {
      setWorkflowError(error.message)
      return false

    } finally {
      setWorkflowBusy(false)
      await refreshLeads()
      setDraftsRefreshKey((current) => current + 1)
    }
  }


  // Start a new customer enquiry.
  async function submitEnquiry(event) {
    event.preventDefault()

    setAgentState(null)
    setClarificationReply('')
    setApprovalNotes('')

    const threadId = crypto.randomUUID()

    const success = await executeWorkflow({
      threadId,
      message: form.message.trim(),

      forwardedProps: {
        brightbench: {
          customerName: form.customer_name.trim(),
          customerEmail: form.email.trim(),
        },
      },
    })

    if (success) {
      setForm({
        customer_name: '',
        email: '',
        message: '',
      })
    }
  }


  // Continue an existing workflow with missing information.
  async function submitClarification(event) {
    event.preventDefault()

    const threadId = agentState?.thread_id

    if (!threadId || !clarificationReply.trim()) {
      return
    }

    const success = await executeWorkflow({
      threadId,
      message: clarificationReply.trim(),
    })

    if (success) {
      setClarificationReply('')
    }
  }


  // Resume a paused workflow with the sales representative's decision.
  async function submitApproval(approved) {
    const threadId = agentState?.thread_id
    const interruptId = agentState?.approval_interrupt_id

    if (!threadId || !interruptId) {
      setWorkflowError(
        'The approval request is missing its workflow reference.'
      )
      return
    }

    const success = await executeWorkflow({
      threadId,

      resume: [
        {
          interruptId,
          status: 'resolved',
          payload: {
            approved,
            notes: approvalNotes,
          },
        },
      ],
    })

    if (success) {
      setApprovalNotes('')
    }
  }

  // Update a lead's sales outcome in the CRM.
  async function changeLeadStatus(leadId, status) {
    setDashboardBusy(true)
    setDashboardError('')

    try {
      await updateLeadStatus(leadId, status)
      await refreshLeads()

    } catch (error) {
      setDashboardError(error.message)

    } finally {
      setDashboardBusy(false)
    }
  }


  const selectedLead = leads.find(
    (lead) => lead.lead_id === selectedLeadId
  )
  const visibleDrafts = draftsLeadId === selectedLeadId ? drafts : []

  const needsClarification =
    agentState?.status === 'needs_clarification'

  const awaitingApproval =
    agentState?.status === 'awaiting_approval'


  return (
    <div className="app-shell">

      <header className="topbar">
        <div className="brand">
          <div className="brand-mark">B</div>
          <div>
            <strong>BrightBench</strong>
            <span>Sales Workspace</span>
          </div>
        </div>

        <div className="topbar-actions">
          <span className={`connection ${crmConnected ? 'online' : ''}`}>
            <span />
            {crmConnected ? 'CRM connected' : 'CRM unavailable'}
          </span>
        </div>
      </header>


      <main className="page">

        <section className="page-heading">
          <div>
            <span className="eyebrow">BRIGHTBENCH OFFICE SOLUTIONS</span>
            <h1>Sales workspace</h1>
            <p>
              Manage customer enquiries, quotations and follow-ups
              in one place.
            </p>
          </div>

          <div className="lead-count">
            <strong>{leads.length}</strong>
            <span>CRM leads</span>
          </div>
        </section>


        <div className="primary-grid">

          {/* Customer enquiry form */}
          <section className="panel">
            <div className="panel-heading">
              <div>
                <span className="eyebrow">01 · INTAKE</span>
                <h2>New enquiry</h2>
              </div>
            </div>

            <form onSubmit={submitEnquiry} className="enquiry-form">

              <label>
                Customer name
                <input
                  type="text"
                  value={form.customer_name}
                  onChange={(event) =>
                    setForm({
                      ...form,
                      customer_name: event.target.value,
                    })
                  }
                  minLength={2}
                  maxLength={100}
                  required
                  placeholder="Customer name"
                />
              </label>

              <label>
                Email address
                <input
                  type="email"
                  value={form.email}
                  onChange={(event) =>
                    setForm({
                      ...form,
                      email: event.target.value,
                    })
                  }
                  required
                  placeholder="customer@company.com"
                />
              </label>

              <label>
                Enquiry message
                <textarea
                  value={form.message}
                  onChange={(event) =>
                    setForm({
                      ...form,
                      message: event.target.value,
                    })
                  }
                  minLength={10}
                  maxLength={2000}
                  rows={6}
                  required
                  placeholder="Describe the customer's requirements..."
                />
              </label>

              <button
                className="button button-primary"
                type="submit"
                disabled={workflowBusy || awaitingApproval} //prevents another workflow submission while a previous one is being handled.
              >
                {workflowBusy ? 'Processing...' : 'Submit enquiry'}
              </button>

            </form>
          </section>


          {/* Workflow output and approval interface */}
          <section className="panel workflow-panel">

            <div className="panel-heading">
              <div>
                <span className="eyebrow">02 · WORKFLOW</span>
                <h2>Agent response</h2>
              </div>

              {agentState?.status && (
                <StatusBadge status={agentState.status} />
              )}
            </div>


            {workflowBusy && (
              <div className="empty-state">
                <div className="loader" />
                <strong>Processing enquiry</strong>
                <p>The sales workflow is running.</p>
              </div>
            )}


            {workflowError && (
              <div className="error-message">
                {workflowError}
              </div>
            )}

            {dashboardError && (
              <div className="error-message">
                {dashboardError}
              </div>
            )}


            {!workflowBusy && !agentState && (
              <div className="empty-state">
                <span className="empty-icon">✦</span>
                <strong>Ready for an enquiry</strong>
                <p>
                  Submit a customer enquiry to see the agent's response
                  and quotation here.
                </p>
              </div>
            )}


            {agentState?.response && (
              <div className="agent-response">
                <span className="eyebrow">AGENT MESSAGE</span>
                <p>{agentState.response}</p>
              </div>
            )}


            {agentState?.missing_information?.length > 0 && (
              <div className="missing-information">
                <strong>Information needed</strong>

                <div className="tag-list">
                  {agentState.missing_information.map((item) => (
                    <span className="tag" key={item}>
                      {item}
                    </span>
                  ))}
                </div>
              </div>
            )}


            {needsClarification && (
              <form
                onSubmit={submitClarification}
                className="clarification-form"
              >
                <label>
                  Provide the missing information
                  <textarea
                    rows={3}
                    value={clarificationReply}
                    onChange={(event) =>
                      setClarificationReply(event.target.value)
                    }
                    required
                    placeholder="Enter the customer's response..."
                  />
                </label>

                <button
                  className="button button-primary"
                  type="submit"
                  disabled={workflowBusy}
                >
                  Continue enquiry
                </button>
              </form>
            )}

            {/* Showing the current quotation and asking for approval*/}
            {agentState?.quotation && (
              <QuotationCard quotation={agentState.quotation} />
            )}


            {awaitingApproval && (
              <div className="approval-box">

                <div>
                  <span className="eyebrow">
                    HUMAN APPROVAL REQUIRED
                  </span>
                  <h3>Review this quotation</h3>
                  <p>
                    The quotation will not proceed until a sales
                    representative makes a decision.
                  </p>
                </div>

                <label>
                  Approval notes
                  <textarea
                    rows={2}
                    value={approvalNotes}
                    onChange={(event) =>
                      setApprovalNotes(event.target.value)
                    }
                    maxLength={1000}
                    placeholder="Optional comments..."
                  />
                </label>

                <div className="approval-actions">
                  <button
                    type="button"
                    className="button button-primary"
                    onClick={() => submitApproval(true)}
                    disabled={workflowBusy}
                  >
                    Approve quotation
                  </button>

                  <button
                    type="button"
                    className="button button-danger"
                    onClick={() => submitApproval(false)}
                    disabled={workflowBusy}
                  >
                    Reject quotation
                  </button>
                </div>

              </div>
            )}


            {agentState?.saved_followup_draft && (
              <div className="success-message">
                Follow-up draft generated and saved successfully.
              </div>
            )}

          </section>
        </div>


        {/* CRM leads dashboard */}
        <section className="panel leads-panel">

          <div className="panel-heading">
            <div>
              <span className="eyebrow">03 · CRM</span>
              <h2>Sales leads</h2>
              <p>Review leads and update their sales outcomes.</p>
            </div>

            <button
              type="button"
              className="button button-secondary"
              onClick={refreshLeads}
              disabled={dashboardBusy}
            >
              Refresh
            </button>
          </div>


          <div className="table-wrapper">
            <table className="leads-table">

              <thead>
                <tr>
                  <th>Customer</th>
                  <th>Email</th>
                  <th>Score</th>
                  <th>Status</th>
                  <th>Drafts</th>
                </tr>
              </thead>


              <tbody>

                {leads.map((lead) => (
                  <tr
                    key={lead.lead_id}
                    className={
                      selectedLeadId === lead.lead_id
                        ? 'selected-row'
                        : ''
                    }
                  >

                    <td>
                      <strong>{lead.customer_name}</strong>
                      <small>
                        {lead.company || 'Individual customer'}
                      </small>
                    </td>

                    <td>{lead.email || '—'}</td>

                    <td>{lead.lead_score ?? '—'}</td>

                    <td>
                      <select
                        value={lead.status}
                        onChange={(event) => {
                          const status = event.target.value

                          if (['Won', 'Lost'].includes(status)) {
                            changeLeadStatus(lead.lead_id, status)
                          }
                        }}
                        disabled={
                          dashboardBusy || lead.status === 'Rejected'
                        }
                        aria-label={`Update status for ${lead.customer_name}`}
                      >
                        <option value="New" disabled>New</option>
                        <option value="Approved" disabled>Approved</option>
                        <option value="Rejected" disabled>Rejected</option>
                        <option value="Won">Won</option>
                        <option value="Lost">Lost</option>
                      </select>
                    </td>

                    <td>
                      <button
                        type="button"
                        className="text-button"
                        onClick={() => setSelectedLeadId(lead.lead_id)}
                      >
                        View Drafts
                      </button>
                    </td>

                  </tr>
                ))}


                {leads.length === 0 && (
                  <tr>
                    <td colSpan="5" className="empty-table">
                      No CRM leads available.
                    </td>
                  </tr>
                )}

              </tbody>

            </table>
          </div>

        </section>


        {/* Lead quotations and follow-up drafts */}
        <section className="panel drafts-panel">

          <div className="panel-heading">
            <div>
              <span className="eyebrow">04 · DOCUMENTS</span>
              <h2>Quotations & follow-up drafts</h2>

              <p>
                {selectedLead
                  ? `Showing documents for ${selectedLead.customer_name}`
                  : 'Select a lead to view its documents.'}
              </p>
            </div>
          </div>

          {!selectedLead?.quotation && visibleDrafts.length === 0 && (
            <div className="empty-state compact">
              <strong>No saved documents or drafts</strong>
              <p>
                Generated quotations and follow-up drafts will appear here.
              </p>
            </div>
          )}

          <div className="draft-list">

            {/* Existing quotation retrieved from the CRM lead */}
            {selectedLead?.quotation && (
              <QuotationCard quotation={selectedLead.quotation} />
            )}

            {/* Follow-up drafts retrieved from CRM */}
            {visibleDrafts.map((draft, index) => (
              <article
                className="draft-card"
                key={draft.draft_id || draft.id || index}
              >
                <div className="draft-header">
                  <strong>
                    {draft.subject || 'Follow-up email'}
                  </strong>

                  <StatusBadge status={draft.status || 'Saved'} />
                </div>

                <p>{draft.body}</p>

                <small className="muted">
                  {draft.channel || 'Email'}

                  {draft.created_at
                    ? ` · ${new Date(draft.created_at).toLocaleString()}`
                    : ''}
                </small>
              </article>
            ))}

          </div>

          <p className="muted draft-note">
            Follow-up messages are drafts only. No email is sent automatically.
          </p>

        </section>

      </main>
    </div>
  )
}


export default App
