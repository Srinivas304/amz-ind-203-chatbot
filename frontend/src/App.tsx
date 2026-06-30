import ChatPage from './pages/ChatPage'
import { CsvSheetsAgentPage } from './pages/CsvSheetsAgentPage'
import { McpResearchPage } from './pages/McpResearchPage'
import { ResearchDigestPage } from './pages/ResearchDigestPage'
import { TicketAutomationPage } from './pages/TicketAutomationPage'
import { TicTacToePage } from './pages/TicTacToePage'

const SHEET_AGENT_ROUTE = '/csv-google-sheets-query-agent'
const RESEARCH_DIGEST_ROUTE = '/research-digest-agent'
const MCP_RESEARCH_ROUTE = '/mcp-research-agent'
const TIC_TAC_TOE_ROUTE = '/tic-tac-toe-agent'
const TICKET_AUTOMATION_ROUTE = '/ai-ticket-automation'

function App() {
  const pathname = window.location.pathname.replace(/\/$/, '') || '/'

  if (pathname === SHEET_AGENT_ROUTE) {
    return <CsvSheetsAgentPage />
  }

  if (pathname === RESEARCH_DIGEST_ROUTE) {
    return <ResearchDigestPage />
  }

  if (pathname === MCP_RESEARCH_ROUTE) {
    return <McpResearchPage />
  }

  if (pathname === TIC_TAC_TOE_ROUTE) {
    return <TicTacToePage />
  }

  if (pathname === TICKET_AUTOMATION_ROUTE) {
    return <TicketAutomationPage />
  }

  return <ChatPage />
}

export default App
