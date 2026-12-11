import { useState, useRef, useEffect, useCallback } from 'react';
import './App.css';

const envApiUrl = (import.meta.env.API_URL || import.meta.env.VITE_API_URL || '').trim().replace(/\/+$/, '');
const isLocalHostBrowser = typeof window !== 'undefined' && ['localhost', '127.0.0.1'].includes(window.location.hostname);
const fallbackApiUrl = isLocalHostBrowser ? 'http://localhost:8000' : 'https://supportai-backend-gqbg.onrender.com';
const rawApiUrl = envApiUrl || fallbackApiUrl;
const API_BASE_URL = /^https?:\/\//i.test(rawApiUrl) ? rawApiUrl : `https://${rawApiUrl}`;

const formatMessageTime = (msg) => {
  if (msg.timestamp) return msg.timestamp;
  if (msg.created_at) {
    const dt = new Date(msg.created_at.endsWith('Z') ? msg.created_at : `${msg.created_at}Z`);
    if (!Number.isNaN(dt.getTime())) {
      return dt.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    }
  }
  return 'Just now';
};

const EXAMPLE_QUESTIONS = [
  { text: "What is your refund policy?", category: "Refund", icon: "💳" },
  { text: "How long does delivery take?", category: "Delivery", icon: "📦" },
  { text: "Can I cancel my order?", category: "Cancellation", icon: "⏱️" },
  { text: "What payment methods do you support?", category: "Payment", icon: "🔒" }
];

const renderFormattedMessage = (text) => {
  if (!text) return null;
  const lines = text.split('\n');

  return lines.map((line, idx) => {
    const trimmed = line.trim();
    if (!trimmed) {
      return <div key={idx} className="bubble-spacer" />;
    }

    const isBullet = trimmed.startsWith('•') || trimmed.startsWith('-') || trimmed.startsWith('*');
    const rawContent = isBullet ? trimmed.replace(/^[•\-*]\s*/, '') : trimmed;

    const parts = rawContent.split(/(\*\*.*?\*\*)/g).map((part, i) => {
      if (part.startsWith('**') && part.endsWith('**')) {
        return <strong key={i} className="bubble-highlight">{part.slice(2, -2)}</strong>;
      }
      return part;
    });

    if (isBullet) {
      return (
        <div key={idx} className="bubble-bullet-item">
          <span className="bullet-dot">✦</span>
          <div className="bullet-content">{parts}</div>
        </div>
      );
    }

    return (
      <p key={idx} className="bubble-paragraph">
        {parts}
      </p>
    );
  });
};

function App() {
  // Authentication State
  const [authToken, setAuthToken] = useState(() => localStorage.getItem('supportai_token') || '');
  const [currentUser, setCurrentUser] = useState(() => {
    try {
      const saved = localStorage.getItem('supportai_user');
      return saved ? JSON.parse(saved) : null;
    } catch {
      return null;
    }
  });
  const [authMode, setAuthMode] = useState('login'); // 'login' | 'register'
  const [loginEmail, setLoginEmail] = useState('');
  const [loginPassword, setLoginPassword] = useState('');
  const [registerName, setRegisterName] = useState('');
  const [authError, setAuthError] = useState('');
  const [authLoading, setAuthLoading] = useState(false);
  const [backendStatus, setBackendStatus] = useState({ state: 'checking', detail: '' });

  // Navigation: 'chat' | 'agent' | 'analytics' | 'evals' | 'knowledge'
  const [activeTab, setActiveTab] = useState('chat');

  // Customer Chat State
  const [sessionId, setSessionId] = useState(() => `sess_${Math.random().toString(36).substring(2, 9)}`);
  const [messages, setMessages] = useState([]);
  const [inputMessage, setInputMessage] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [errorMessage, setErrorMessage] = useState('');
  const [activeTicketId, setActiveTicketId] = useState(null);
  const [feedbackGiven, setFeedbackGiven] = useState({});
  const [copiedId, setCopiedId] = useState(null);

  // Agent Desk State
  const [agentTickets, setAgentTickets] = useState([]);
  const [selectedTicket, setSelectedTicket] = useState(null);
  const [ticketConversation, setTicketConversation] = useState([]);
  const [agentReplyText, setAgentReplyText] = useState('');
  const [agentFilter, setAgentFilter] = useState('all');

  // Analytics & Evals State
  const [analytics, setAnalytics] = useState(null);
  const [evalReport, setEvalReport] = useState(null);

  // Knowledge Manager State
  const [knowledgeDocs, setKnowledgeDocs] = useState([]);
  const [newDocTitle, setNewDocTitle] = useState('');
  const [newDocContent, setNewDocContent] = useState('');
  const [uploadStatus, setUploadStatus] = useState('');

  const messagesEndRef = useRef(null);
  const inputRef = useRef(null);

  const isStaff = Boolean(currentUser && (currentUser.role === 'agent' || currentUser.role === 'admin'));

  const handleLogout = useCallback(() => {
    localStorage.removeItem('supportai_token');
    localStorage.removeItem('supportai_user');
    setAuthToken('');
    setCurrentUser(null);
    setAuthMode('login');
    setAuthError('');
    setMessages([]);
    setActiveTicketId(null);
    setSelectedTicket(null);
    setAgentTickets([]);
    setTicketConversation([]);
    setAgentReplyText('');
    setAnalytics(null);
    setEvalReport(null);
    setKnowledgeDocs([]);
    setUploadStatus('');
    setActiveTab('chat');
  }, []);

  const authFetch = useCallback(async (url, options = {}) => {
    const headers = {
      ...(options.headers || {}),
      ...(authToken ? { Authorization: `Bearer ${authToken}` } : {}),
    };
    const res = await fetch(url, { ...options, headers });
    if (res.status === 401) {
      handleLogout();
      throw new Error('Session expired. Please sign in again.');
    }
    return res;
  }, [authToken, handleLogout]);

  const extractErrorDetail = useCallback(async (res, fallback) => {
    try {
      const rawText = await res.text();
      if (!rawText) return `${fallback} (HTTP ${res.status})`;
      const data = JSON.parse(rawText);
      if (Array.isArray(data.detail)) {
        return data.detail
          .map((item) => {
            const field = Array.isArray(item.loc) ? item.loc[item.loc.length - 1] : '';
            return field ? `${field}: ${item.msg}` : item.msg;
          })
          .join(' | ');
      }
      if (typeof data.detail === 'string') return data.detail;
      return fallback;
    } catch {
      return `Backend returned HTTP ${res.status}. If hosted on Render, wait ~30s for cold-start or check API_URL & CORS_ORIGINS.`;
    }
  }, []);

  const loadTicketDetails = useCallback(async (tId) => {
    try {
      const res = await authFetch(`${API_BASE_URL}/api/agent/tickets/${tId}`);
      if (res.ok) {
        const data = await res.json();
        setSelectedTicket(data.ticket);
        setTicketConversation(data.conversation || []);
        setAgentReplyText(data.ticket.ai_draft_response || '');
      }
    } catch {
      // ignore transient error
    }
  }, [authFetch]);

  const fetchAgentTickets = useCallback(async () => {
    try {
      const res = await authFetch(`${API_BASE_URL}/api/agent/tickets?status=${agentFilter}`);
      if (res.ok) {
        const data = await res.json();
        setAgentTickets(data.tickets || []);
        if (data.tickets && data.tickets.length > 0 && !selectedTicket) {
          loadTicketDetails(data.tickets[0].id);
        }
      }
    } catch {
      // ignore transient error
    }
  }, [agentFilter, authFetch, loadTicketDetails, selectedTicket]);

  const fetchAnalytics = useCallback(async () => {
    try {
      const res = await authFetch(`${API_BASE_URL}/api/admin/analytics`);
      if (res.ok) {
        setAnalytics(await res.json());
      }
    } catch {
      // ignore transient error
    }
  }, [authFetch]);

  const fetchEvalReport = useCallback(async () => {
    try {
      const res = await authFetch(`${API_BASE_URL}/api/admin/evals`);
      if (res.ok) {
        setEvalReport(await res.json());
      }
    } catch {
      // ignore transient error
    }
  }, [authFetch]);

  const fetchKnowledgeDocs = useCallback(async () => {
    try {
      const res = await authFetch(`${API_BASE_URL}/api/admin/knowledge`);
      if (res.ok) {
        const data = await res.json();
        setKnowledgeDocs(data.documents || []);
      }
    } catch {
      // ignore transient error
    }
  }, [authFetch]);

  // Ping backend /health on the login screen so connection/CORS/cold-start issues are immediately visible
  useEffect(() => {
    if (authToken && currentUser) return;
    let cancelled = false;
    const isHostedOnWeb = typeof window !== 'undefined' &&
      !['localhost', '127.0.0.1'].includes(window.location.hostname);
    if (isHostedOnWeb && /^http:\/\/(localhost|127\.0\.0\.1)/i.test(API_BASE_URL)) {
      setBackendStatus({
        state: 'misconfigured',
        detail: `Frontend was built with ${API_BASE_URL}. Set API_URL in Vercel Environment Variables and Redeploy.`
      });
      return;
    }
    setBackendStatus({ state: 'checking', detail: `Connecting to ${API_BASE_URL}...` });
    fetch(`${API_BASE_URL}/health`)
      .then((res) => {
        if (cancelled) return;
        if (res.ok) {
          setBackendStatus({ state: 'ok', detail: `Connected to ${API_BASE_URL}` });
        } else {
          setBackendStatus({ state: 'error', detail: `Backend returned HTTP ${res.status} at ${API_BASE_URL}` });
        }
      })
      .catch(() => {
        if (!cancelled) {
          setBackendStatus({
            state: 'error',
            detail: `Unreachable: ${API_BASE_URL} (Render may be waking up, or CORS_ORIGINS is blocking this origin).`
          });
        }
      });
    return () => { cancelled = true; };
  }, [authToken, currentUser]);

  // Validate stored token when authToken is present (only log out on explicit 401)
  useEffect(() => {
    if (!authToken) return;
    fetch(`${API_BASE_URL}/api/auth/me`, {
      headers: { Authorization: `Bearer ${authToken}` },
    })
      .then((res) => {
        if (res.status === 401) {
          handleLogout();
          return null;
        }
        return res.ok ? res.json() : null;
      })
      .then((data) => {
        if (data && data.user) {
          setCurrentUser(data.user);
          localStorage.setItem('supportai_user', JSON.stringify(data.user));
        }
      })
      .catch(() => {
        // Keep token on transient network/cold-start errors
      });
  }, [authToken, handleLogout]);

  useEffect(() => {
    if (activeTab === 'chat') {
      messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
    }
  }, [messages, isLoading, activeTab]);

  useEffect(() => {
    if (!authToken || !isStaff) return;
    if (activeTab === 'agent') {
      fetchAgentTickets();
    } else if (activeTab === 'analytics') {
      fetchAnalytics();
    } else if (activeTab === 'evals') {
      fetchEvalReport();
    } else if (activeTab === 'knowledge') {
      fetchKnowledgeDocs();
    }
  }, [activeTab, authToken, isStaff, fetchAgentTickets, fetchAnalytics, fetchEvalReport, fetchKnowledgeDocs]);

  useEffect(() => {
    if (!activeTicketId || activeTab !== 'chat' || !authToken) return;
    const interval = setInterval(async () => {
      try {
        const res = await authFetch(`${API_BASE_URL}/api/chat/messages/${sessionId}`);
        if (res.ok) {
          const data = await res.json();
          if (data.messages && data.messages.length > messages.length) {
            setMessages(data.messages);
          }
        }
      } catch {
        // silent poll failure
      }
    }, 4000);
    return () => clearInterval(interval);
  }, [activeTicketId, sessionId, messages.length, activeTab, authToken, authFetch]);

  // ------------------------------------------------------------------------
  // Auth Handlers
  // ------------------------------------------------------------------------
  const handleAuthSubmit = async (e) => {
    e.preventDefault();
    setAuthError('');
    setAuthLoading(true);
    try {
      const endpoint = authMode === 'login' ? '/api/auth/login' : '/api/auth/register';
      const payload =
        authMode === 'login'
          ? { email: loginEmail, password: loginPassword }
          : { email: loginEmail, name: registerName, password: loginPassword };

      const res = await fetch(`${API_BASE_URL}${endpoint}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (!res.ok) {
        const msg = await extractErrorDetail(res, 'Authentication failed');
        throw new Error(msg);
      }
      const data = await res.json();
      setAuthToken(data.access_token);
      setCurrentUser(data.user);
      localStorage.setItem('supportai_token', data.access_token);
      localStorage.setItem('supportai_user', JSON.stringify(data.user));
      setActiveTab(data.user.role === 'customer' ? 'chat' : 'agent');
    } catch (err) {
      const isNetworkErr = err instanceof TypeError || /failed to fetch|load failed|networkerror/i.test(err.message || '');
      const msg = isNetworkErr
        ? `Cannot reach backend at ${API_BASE_URL}. Check Render status, Vercel API_URL, and Render CORS_ORIGINS.`
        : (err.message || 'Unable to sign in');
      setAuthError(msg);
    } finally {
      setAuthLoading(false);
    }
  };

  const fillDemoCredentials = (type) => {
    setAuthMode('login');
    setAuthError('');
    if (type === 'customer') {
      setLoginEmail('customer@novamart.demo');
      setLoginPassword('Customer@123');
    } else {
      setLoginEmail('agent@novamart.demo');
      setLoginPassword('Specialist@123');
    }
  };

  // Customer Chat Functions
  // ------------------------------------------------------------------------
  const handleSendMessage = async (textToSend) => {
    const text = (typeof textToSend === 'string' ? textToSend : inputMessage).trim();
    if (!text || isLoading) return;

    setErrorMessage('');
    const userMsg = {
      id: `msg_${Date.now()}`,
      sender: 'user',
      text,
      timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
    };

    setMessages((prev) => [...prev, userMsg]);
    setInputMessage('');
    setIsLoading(true);

    try {
      const response = await authFetch(`${API_BASE_URL}/api/chat`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          message: text,
          session_id: sessionId,
          customer_name: currentUser?.name || 'Customer'
        }),
      });

      if (!response.ok) {
        const errData = await response.json().catch(() => ({}));
        throw new Error(errData.detail || `Server responded with status ${response.status}`);
      }

      const data = await response.json();
      const assistantMsg = {
        id: data.message_id || `msg_${Date.now() + 1}`,
        sender: 'assistant',
        text: data.answer,
        intent: data.intent,
        confidence: data.confidence,
        sentiment: data.sentiment,
        needs_escalation: data.needs_escalation,
        ticket_id: data.ticket_id,
        sources: data.sources || [],
        source: data.source,
        generation_mode: data.generation_mode,
        timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
      };

      setMessages((prev) => [...prev, assistantMsg]);
      if (data.ticket_id) {
        setActiveTicketId(data.ticket_id);
      }
    } catch (err) {
      setErrorMessage(err.message || 'Unable to connect to SupportAI backend.');
    } finally {
      setIsLoading(false);
      inputRef.current?.focus();
    }
  };

  const handleEscalateToHuman = async () => {
    setIsLoading(true);
    try {
      const res = await authFetch(`${API_BASE_URL}/api/chat/escalate`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ session_id: sessionId }),
      });
      if (!res.ok) {
        throw new Error(await extractErrorDetail(res, 'Failed to escalate chat'));
      }
      const data = await res.json();
      if (data.ticket_id) {
        setActiveTicketId(data.ticket_id);
        const sysMsg = {
          id: `sys_${Date.now()}`,
          sender: 'system',
          text: `Ticket #${data.ticket_id} created. A live support specialist has been assigned to your session.`,
          timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
        };
        setMessages((prev) => [...prev, sysMsg]);
      }
    } catch (err) {
      setErrorMessage(err.message || 'Failed to trigger human escalation.');
    } finally {
      setIsLoading(false);
    }
  };

  const handleFeedback = async (msgId, rating, escalate = false) => {
    setFeedbackGiven((prev) => ({ ...prev, [msgId]: rating }));
    try {
      const res = await authFetch(`${API_BASE_URL}/api/feedback`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          message_id: msgId,
          session_id: sessionId,
          rating,
          escalate_to_human: escalate
        }),
      });
      if (res.ok) {
        const data = await res.json();
        if (escalate && data.ticket_id) {
          setActiveTicketId(data.ticket_id);
          setMessages((prev) => [
            ...prev,
            {
              id: `sys_${Date.now()}`,
              sender: 'system',
              text: `Ticket #${data.ticket_id} created from feedback. A human support specialist will review your session.`,
              timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
            }
          ]);
        }
      }
    } catch {
      // ignore
    }
  };

  const handleCopy = (id, text) => {
    navigator.clipboard.writeText(text);
    setCopiedId(id);
    setTimeout(() => setCopiedId(null), 2000);
  };

  const handleNewChat = () => {
    setSessionId(`sess_${Math.random().toString(36).substring(2, 9)}`);
    setMessages([]);
    setInputMessage('');
    setErrorMessage('');
    setActiveTicketId(null);
    setFeedbackGiven({});
    inputRef.current?.focus();
  };

  const handleAgentSendReply = async (useDraft = false) => {
    if (!selectedTicket) return;
    const textToSend = useDraft ? (selectedTicket.ai_draft_response || '') : agentReplyText;
    if (!textToSend.trim()) return;

    try {
      const res = await authFetch(`${API_BASE_URL}/api/agent/tickets/${selectedTicket.id}/reply`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          ticket_id: selectedTicket.id,
          agent_name: currentUser?.name || 'Support Specialist',
          reply_text: textToSend,
          resolve: true
        }),
      });
      if (res.ok) {
        setAgentReplyText('');
        await fetchAgentTickets();
        await loadTicketDetails(selectedTicket.id);
      } else {
        setErrorMessage(await extractErrorDetail(res, 'Failed to send specialist reply'));
      }
    } catch (err) {
      setErrorMessage(err.message || 'Failed to send specialist reply');
    }
  };

  const handleUploadDoc = async (e) => {
    e.preventDefault();
    if (!newDocTitle.trim() || !newDocContent.trim()) return;
    setUploadStatus('Indexing document into ChromaDB...');
    try {
      const res = await authFetch(`${API_BASE_URL}/api/admin/knowledge/upload`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ title: newDocTitle, content: newDocContent }),
      });
      if (res.ok) {
        const data = await res.json();
        setUploadStatus(`Indexed ${data.chunks_added} chunks into '${data.title}'.`);
        setNewDocTitle('');
        setNewDocContent('');
        fetchKnowledgeDocs();
      } else {
        setUploadStatus(`Upload failed: ${await extractErrorDetail(res, 'Invalid document')}`);
      }
    } catch (err) {
      setUploadStatus(err.message || 'Error connecting to server.');
    }
  };

  // ========================================================================
  // Authentication Gate (Login / Sign Up Required)
  // ========================================================================
  if (!authToken || !currentUser) {
    return (
      <div className="login-page">
        <div className="login-card">
          <div className="login-brand">
            <div className="brand-logo">
              <span className="logo-icon">⚡</span>
            </div>
            <div>
              <h1>SupportAI</h1>
              <p>Hosted RAG + Human-in-the-Loop Customer Support</p>
            </div>
          </div>

          <div className="auth-mode-tabs">
            <button
              type="button"
              className={`auth-tab ${authMode === 'login' ? 'active' : ''}`}
              onClick={() => { setAuthMode('login'); setAuthError(''); }}
            >
              Sign In
            </button>
            <button
              type="button"
              className={`auth-tab ${authMode === 'register' ? 'active' : ''}`}
              onClick={() => { setAuthMode('register'); setAuthError(''); }}
            >
              Create Customer Account
            </button>
          </div>

          <form onSubmit={handleAuthSubmit} className="login-form">
            {authMode === 'register' && (
              <div className="form-group">
                <label>Full Name</label>
                <input
                  type="text"
                  placeholder="Enter your name"
                  value={registerName}
                  onChange={(e) => setRegisterName(e.target.value)}
                  required
                />
              </div>
            )}

            <div className="form-group">
              <label>Email Address</label>
              <input
                type="email"
                placeholder="you@novamart.demo"
                value={loginEmail}
                onChange={(e) => setLoginEmail(e.target.value)}
                required
              />
            </div>

            <div className="form-group">
              <label>Password</label>
              <input
                type="password"
                placeholder="Enter password"
                value={loginPassword}
                onChange={(e) => setLoginPassword(e.target.value)}
                required
              />
            </div>

            {authError && <div className="auth-error-alert">⚠️ {authError}</div>}

            <button type="submit" className="btn-primary btn-full" disabled={authLoading}>
              {authLoading ? 'Authenticating...' : authMode === 'login' ? 'Sign In to SupportAI' : 'Create Account & Continue'}
            </button>
          </form>

          <div className="demo-accounts-box">
            <span className="demo-label">Demo Access (Click to Autofill):</span>
            <div className="demo-btn-row">
              <button type="button" className="btn-demo-role" onClick={() => fillDemoCredentials('customer')}>
                👤 Customer Role
              </button>
              <button type="button" className="btn-demo-role staff" onClick={() => fillDemoCredentials('agent')}>
                🛡️ Specialist / Admin
              </button>
            </div>
          </div>

          <div className={`backend-health-pill health-${backendStatus.state}`}>
            <span className="health-dot"></span>
            <span>{backendStatus.detail || `API: ${API_BASE_URL}`}</span>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="support-ai-platform">
      {/* Platform Navigation Header */}
      <header className="platform-nav">
        <div className="nav-brand">
          <div className="brand-logo">
            <span className="logo-icon">⚡</span>
            <div className="live-ring"></div>
          </div>
          <div className="brand-meta">
            <div className="brand-title-wrap">
              <span className="brand-name">SupportAI</span>
              <span className="tier-badge">{currentUser.role}</span>
            </div>
            <span className="brand-tagline">RAG + HITL Customer Support Platform</span>
          </div>
        </div>

        {/* Role-Based Workspace Switcher Tabs */}
        <div className="workspace-tabs">
          <button
            className={`tab-btn ${activeTab === 'chat' ? 'active' : ''}`}
            onClick={() => setActiveTab('chat')}
          >
            <span className="tab-icon">💬</span>
            Customer Chat
          </button>

          {isStaff && (
            <>
              <button
                className={`tab-btn ${activeTab === 'agent' ? 'active' : ''}`}
                onClick={() => setActiveTab('agent')}
              >
                <span className="tab-icon">🙋‍♂️</span>
                Live Agent Desk
                {agentTickets.filter(t => t.status === 'waiting_for_agent').length > 0 && (
                  <span className="badge-count">
                    {agentTickets.filter(t => t.status === 'waiting_for_agent').length}
                  </span>
                )}
              </button>
              <button
                className={`tab-btn ${activeTab === 'analytics' ? 'active' : ''}`}
                onClick={() => setActiveTab('analytics')}
              >
                <span className="tab-icon">📊</span>
                Analytics
              </button>
              <button
                className={`tab-btn ${activeTab === 'evals' ? 'active' : ''}`}
                onClick={() => setActiveTab('evals')}
              >
                <span className="tab-icon">🧪</span>
                Honest Evals
              </button>
              <button
                className={`tab-btn ${activeTab === 'knowledge' ? 'active' : ''}`}
                onClick={() => setActiveTab('knowledge')}
              >
                <span className="tab-icon">📚</span>
                Knowledge
              </button>
            </>
          )}
        </div>

        <div className="nav-actions">
          {activeTab === 'chat' && (
            <button className="btn-secondary" onClick={handleNewChat} title="Reset customer session">
              ↺ New Chat
            </button>
          )}
          <span className="user-chip" title={currentUser.email}>
            {currentUser.name}
          </span>
          <button className="btn-logout" onClick={handleLogout}>
            Sign Out
          </button>
        </div>
      </header>

      {/* Main Content Surfaces */}
      <main className="platform-body">
        {/* ================================================================= */}
        {/* Surface 1: Customer Chat Experience                               */}
        {/* ================================================================= */}
        {activeTab === 'chat' && (
          <div className="customer-chat-surface">
            {activeTicketId && (
              <div className="escalation-alert-banner">
                <span className="alert-icon">🔔</span>
                <div className="alert-text">
                  <strong>Ticket #{activeTicketId} Opened:</strong> This inquiry has been routed to our Human Support Specialist Desk.
                </div>
                {isStaff && (
                  <button className="btn-view-desk" onClick={() => setActiveTab('agent')}>
                    View in Agent Desk →
                  </button>
                )}
              </div>
            )}

            {errorMessage && (
              <div className="error-banner">
                <span>⚠️ {errorMessage}</span>
                <button className="error-close" onClick={() => setErrorMessage('')}>✕</button>
              </div>
            )}

            <div className="chat-viewport">
              {messages.length === 0 ? (
                <div className="welcome-hero">
                  <div className="hero-avatar">🤖</div>
                  <h2>Welcome, {currentUser.name}</h2>
                  <p>
                    Ask about NovaMart shipping, returns, cancellations, billing, or account support. Complex or urgent queries route automatically to a human specialist.
                  </p>

                  <div className="example-grid">
                    {EXAMPLE_QUESTIONS.map((ex, idx) => (
                      <button
                        key={idx}
                        className="example-tile"
                        onClick={() => handleSendMessage(ex.text)}
                        disabled={isLoading}
                      >
                        <span className="tile-icon">{ex.icon}</span>
                        <div className="tile-content">
                          <span className="tile-category">{ex.category}</span>
                          <span className="tile-title">{ex.text}</span>
                        </div>
                        <span className="tile-arrow">→</span>
                      </button>
                    ))}
                  </div>
                </div>
              ) : (
                <div className="messages-stream">
                  {messages.map((msg) => (
                    <div
                      key={msg.id}
                      className={`message-row ${
                        msg.sender === 'user'
                          ? 'row-user'
                          : msg.sender === 'agent'
                          ? 'row-agent'
                          : msg.sender === 'system'
                          ? 'row-system'
                          : 'row-assistant'
                      }`}
                    >
                      <div className="sender-indicator">
                        {msg.sender === 'user' ? currentUser.name : msg.sender === 'agent' ? '🛡️ Live Specialist' : msg.sender === 'system' ? 'System Notice' : 'SupportAI'}
                      </div>

                      <div className="bubble-card">
                        <div className="bubble-body">
                          {msg.sender === 'assistant' || msg.sender === 'agent'
                            ? renderFormattedMessage(msg.text)
                            : msg.text}
                        </div>

                        {msg.sender === 'assistant' && (
                          <div className="bubble-meta-footer">
                            <div className="meta-pills-wrap">
                              {msg.intent && (
                                <span className="meta-pill intent-badge" title="Routed Intent">
                                  Intent: {msg.intent}
                                </span>
                              )}

                              {typeof msg.confidence === 'number' && (
                                <span className={`meta-pill confidence-badge ${msg.confidence >= 0.7 ? 'conf-high' : 'conf-mid'}`} title="Composite Confidence Score">
                                  {Math.round(msg.confidence * 100)}% conf
                                </span>
                              )}

                              {Array.from(
                                new Set(
                                  (msg.sources && msg.sources.length > 0
                                    ? msg.sources.map((s) => s.document || s)
                                    : msg.source ? [msg.source] : []
                                  ).filter(Boolean)
                                )
                              ).map((docName, idx) => (
                                <span key={idx} className="meta-pill source-badge" title="Verified Policy Citation">
                                  📄 {docName}
                                </span>
                              ))}
                            </div>

                            <div className="meta-actions-wrap">
                              <button
                                className={`btn-action-icon ${copiedId === msg.id ? 'active' : ''}`}
                                onClick={() => handleCopy(msg.id, msg.text)}
                                title="Copy answer"
                              >
                                {copiedId === msg.id ? '✓ Copied' : '📋 Copy'}
                              </button>

                              <button
                                className={`btn-action-icon ${feedbackGiven[msg.id] === 1 ? 'liked' : ''}`}
                                onClick={() => handleFeedback(msg.id, 1)}
                                title="Helpful answer"
                              >
                                👍
                              </button>

                              <button
                                className={`btn-action-icon ${feedbackGiven[msg.id] === -1 ? 'disliked' : ''}`}
                                onClick={() => handleFeedback(msg.id, -1, true)}
                                title="Inaccurate - Escalate to agent"
                              >
                                👎
                              </button>
                            </div>
                          </div>
                        )}

                        {msg.needs_escalation && !activeTicketId && (
                          <div className="escalate-callout">
                            <div className="escalate-text">
                              <span>⚠️</span> Needs human verification or custom account review.
                            </div>
                            <button className="btn-escalate-now" onClick={handleEscalateToHuman}>
                              Connect with Live Specialist 🙋
                            </button>
                          </div>
                        )}
                      </div>

                      <div className="msg-timestamp">{formatMessageTime(msg)}</div>
                    </div>
                  ))}

                  {isLoading && (
                    <div className="message-row row-assistant">
                      <div className="sender-indicator">SupportAI</div>
                      <div className="bubble-card loading-card">
                        <span className="dot-bounce"></span>
                        <span className="dot-bounce"></span>
                        <span className="dot-bounce"></span>
                        <span className="loading-caption">Consulting ChromaDB knowledge base...</span>
                      </div>
                    </div>
                  )}
                  <div ref={messagesEndRef} />
                </div>
              )}
            </div>

            {messages.length > 0 && (
              <div className="suggestions-bar">
                <span className="suggestions-label">Suggested:</span>
                {EXAMPLE_QUESTIONS.map((ex, idx) => (
                  <button
                    key={idx}
                    className="suggestion-chip"
                    onClick={() => handleSendMessage(ex.text)}
                    disabled={isLoading}
                  >
                    {ex.text}
                  </button>
                ))}
              </div>
            )}

            <footer className="chat-footer">
              <form
                className="input-container"
                onSubmit={(e) => {
                  e.preventDefault();
                  handleSendMessage();
                }}
              >
                <input
                  ref={inputRef}
                  type="text"
                  className="chat-input"
                  placeholder="Ask a question about refund, delivery, cancellation, payment, or account..."
                  value={inputMessage}
                  onChange={(e) => setInputMessage(e.target.value)}
                  disabled={isLoading}
                />
                <button
                  type="submit"
                  className="btn-send"
                  disabled={!inputMessage.trim() || isLoading}
                >
                  {isLoading ? '...' : 'Send'}
                </button>
              </form>
              <div className="input-helper">
                <span>Signed in as {currentUser.email}</span>
                {!activeTicketId && (
                  <button type="button" className="link-escalate" onClick={handleEscalateToHuman}>
                    Talk to a Human Specialist →
                  </button>
                )}
              </div>
            </footer>
          </div>
        )}

        {/* ================================================================= */}
        {/* Surface 2: Live Agent Workspace (Staff Only)                      */}
        {/* ================================================================= */}
        {activeTab === 'agent' && isStaff && (
          <div className="agent-desk-surface">
            <div className="ticket-queue-panel">
              <div className="queue-header">
                <h3>Live Escalation Queue</h3>
                <div className="queue-filters">
                  <button
                    className={`filter-btn ${agentFilter === 'all' ? 'active' : ''}`}
                    onClick={() => setAgentFilter('all')}
                  >
                    All ({agentTickets.length})
                  </button>
                  <button
                    className={`filter-btn ${agentFilter === 'waiting_for_agent' ? 'active' : ''}`}
                    onClick={() => setAgentFilter('waiting_for_agent')}
                  >
                    Waiting
                  </button>
                  <button
                    className={`filter-btn ${agentFilter === 'resolved' ? 'active' : ''}`}
                    onClick={() => setAgentFilter('resolved')}
                  >
                    Resolved
                  </button>
                </div>
              </div>

              <div className="ticket-list">
                {agentTickets.length === 0 ? (
                  <div className="empty-queue">
                    <span>🎉</span>
                    <p>No active escalation tickets in queue.</p>
                  </div>
                ) : (
                  agentTickets.map((t) => (
                    <div
                      key={t.id}
                      className={`ticket-item-card ${selectedTicket?.id === t.id ? 'selected' : ''}`}
                      onClick={() => loadTicketDetails(t.id)}
                    >
                      <div className="ticket-card-header">
                        <span className="ticket-id">{t.id}</span>
                        <span className={`priority-badge priority-${t.priority || 'medium'}`}>
                          {t.priority || 'medium'}
                        </span>
                      </div>
                      <div className="ticket-query-preview">
                        "{t.customer_query}"
                      </div>
                      <div className="ticket-card-footer">
                        <span className="ticket-intent-pill">{t.intent}</span>
                        <span className={`ticket-status-pill status-${t.status}`}>
                          {t.status === 'waiting_for_agent' ? '⚠️ Needs Review' : '✓ Resolved'}
                        </span>
                      </div>
                    </div>
                  ))
                )}
              </div>
            </div>

            <div className="ticket-workspace-panel">
              {selectedTicket ? (
                <div className="ticket-workspace-content">
                  <div className="workspace-header">
                    <div className="workspace-title-wrap">
                      <h2>Ticket {selectedTicket.id}</h2>
                      <span className={`status-pill status-${selectedTicket.status}`}>
                        {selectedTicket.status}
                      </span>
                    </div>
                    <div className="ticket-stats">
                      <span>Sentiment: <strong>{selectedTicket.sentiment_flag}</strong></span>
                      <span>Confidence: <strong>{Math.round(selectedTicket.confidence_score * 100)}%</strong></span>
                    </div>
                  </div>

                  <div className="ticket-transcript-box">
                    <h4>Customer Conversation Context</h4>
                    <div className="transcript-messages">
                      {ticketConversation.map((m) => (
                        <div key={m.id} className={`transcript-row transcript-${m.sender}`}>
                          <div className="t-sender">{m.sender === 'user' ? 'Customer' : m.sender === 'agent' ? 'Specialist' : 'Bot'}</div>
                          <div className="t-text">{m.text}</div>
                        </div>
                      ))}
                    </div>
                  </div>

                  {selectedTicket.ai_draft_response && (
                    <div className="ai-copilot-card">
                      <div className="copilot-header">
                        <span className="copilot-badge">🤖 AI Suggested Draft</span>
                        <button
                          className="btn-approve-draft"
                          onClick={() => handleAgentSendReply(true)}
                        >
                          ✅ 1-Click Approve & Send
                        </button>
                      </div>
                      <div className="copilot-draft-body">
                        {selectedTicket.ai_draft_response}
                      </div>
                    </div>
                  )}

                  <div className="agent-reply-box">
                    <h4>Reply as {currentUser.name}</h4>
                    <textarea
                      className="agent-textarea"
                      rows={4}
                      placeholder="Type official specialist resolution to send directly to customer..."
                      value={agentReplyText}
                      onChange={(e) => setAgentReplyText(e.target.value)}
                    />
                    <div className="agent-action-bar">
                      <button
                        className="btn-primary"
                        onClick={() => handleAgentSendReply(false)}
                        disabled={!agentReplyText.trim()}
                      >
                        Send Specialist Response & Resolve Ticket
                      </button>
                    </div>
                  </div>
                </div>
              ) : (
                <div className="empty-workspace">
                  <span>👈</span>
                  <h3>Select a ticket from the queue</h3>
                  <p>Inspect customer inquiries, review AI suggested drafts, or intervene directly.</p>
                </div>
              )}
            </div>
          </div>
        )}

        {/* ================================================================= */}
        {/* Surface 3: Live Telemetry & Analytics (Staff Only)                */}
        {/* ================================================================= */}
        {activeTab === 'analytics' && isStaff && (
          <div className="analytics-surface">
            <div className="analytics-header">
              <h2>Live Support Telemetry & Deflection</h2>
              <p>Real metrics directly queried from SQLite (`support_ai.db`) — zero fabricated placeholders.</p>
            </div>

            <div className="kpi-grid">
              <div className="kpi-card highlight-card">
                <span className="kpi-icon">🛡️</span>
                <span className="kpi-value">{analytics ? `${analytics.deflection_rate}%` : '—'}</span>
                <span className="kpi-label">Measured Deflection Rate</span>
                <span className="kpi-subtext">Sessions handled without escalation</span>
              </div>

              <div className="kpi-card">
                <span className="kpi-icon">⭐</span>
                <span className="kpi-value">
                  {analytics && analytics.total_feedback > 0 ? `${analytics.csat_score}%` : 'No votes yet'}
                </span>
                <span className="kpi-label">Measured CSAT</span>
                <span className="kpi-subtext">
                  {analytics ? `${analytics.positive_feedback} 👍 / ${analytics.negative_feedback} 👎` : 'Waiting for feedback'}
                </span>
              </div>

              <div className="kpi-card">
                <span className="kpi-icon">💬</span>
                <span className="kpi-value">{analytics ? analytics.total_conversations : 0}</span>
                <span className="kpi-label">Total Conversations</span>
                <span className="kpi-subtext">Recorded sessions in DB</span>
              </div>

              <div className="kpi-card">
                <span className="kpi-icon">🙋</span>
                <span className="kpi-value">{analytics ? analytics.waiting_tickets : 0}</span>
                <span className="kpi-label">Pending Escalations</span>
                <span className="kpi-subtext">
                  {analytics ? `${analytics.resolved_tickets} resolved total` : 'Awaiting human review'}
                </span>
              </div>
            </div>

            <div className="analytics-details-grid">
              <div className="chart-panel">
                <h3>Live Query Intent Distribution</h3>
                <div className="intent-bars">
                  {analytics?.intent_breakdown && Object.entries(analytics.intent_breakdown).length > 0 ? (
                    Object.entries(analytics.intent_breakdown).map(([intent, count]) => (
                      <div key={intent} className="intent-bar-row">
                        <span className="intent-name">{intent}</span>
                        <div className="bar-track">
                          <div
                            className="bar-fill"
                            style={{ width: `${Math.min(100, count * 20)}%` }}
                          ></div>
                        </div>
                        <span className="intent-count">{count}</span>
                      </div>
                    ))
                  ) : (
                    <p className="no-data">Send customer messages to populate real-time intent analytics.</p>
                  )}
                </div>
              </div>

              <div className="roi-calculator-card">
                <h3>Cost Model Benchmark (Assumed Unit Economics)</h3>
                <div className="roi-stat-row">
                  <span>Industry Human Ticket Benchmark:</span>
                  <strong>$6.00 – $12.50 / ticket</strong>
                </div>
                <div className="roi-stat-row">
                  <span>SupportAI Token + Hosting Estimate:</span>
                  <strong className="text-emerald">~$0.02 – $0.05 / query</strong>
                </div>
                <div className="roi-callout">
                  Estimated savings depend on actual measured deflection ({analytics ? `${analytics.deflection_rate}%` : '0%'} in current DB) and ticket volume.
                </div>
              </div>
            </div>
          </div>
        )}

        {/* ================================================================= */}
        {/* Surface 4: Honest Evaluations Dashboard (Staff Only)              */}
        {/* ================================================================= */}
        {activeTab === 'evals' && isStaff && (
          <div className="analytics-surface">
            <div className="analytics-header">
              <h2>Honest System Evaluation Metrics (24-Case Suite)</h2>
              <p>
                Mode: <strong>{evalReport?.execution_mode || 'Not Run'}</strong> | Embeddings: <strong>{evalReport?.embedding_provider || 'N/A'}</strong>
              </p>
            </div>

            {evalReport?.available ? (
              <>
                <div className="kpi-grid">
                  <div className="kpi-card highlight-card">
                    <span className="kpi-icon">🎯</span>
                    <span className="kpi-value">{evalReport.overall_pass_rate}%</span>
                    <span className="kpi-label">Overall End-to-End Pass</span>
                    <span className="kpi-subtext">{evalReport.overall_passed}/{evalReport.total_cases} cases passed</span>
                  </div>
                  <div className="kpi-card">
                    <span className="kpi-icon">🧭</span>
                    <span className="kpi-value">{evalReport.metrics.intent_accuracy_pct}%</span>
                    <span className="kpi-label">Intent Accuracy</span>
                    <span className="kpi-subtext">Regex router drops on paraphrases</span>
                  </div>
                  <div className="kpi-card">
                    <span className="kpi-icon">🔍</span>
                    <span className="kpi-value">{evalReport.metrics.rag_mrr_unfiltered}</span>
                    <span className="kpi-label">Unfiltered RAG MRR</span>
                    <span className="kpi-subtext">Top-1: {evalReport.metrics.rag_top1_recall_unfiltered_pct}%</span>
                  </div>
                  <div className="kpi-card">
                    <span className="kpi-icon">⚡</span>
                    <span className="kpi-value">{evalReport.metrics.avg_latency_ms} ms</span>
                    <span className="kpi-label">Avg Pipeline Latency</span>
                    <span className="kpi-subtext">HITL accuracy: {evalReport.metrics.hitl_escalation_accuracy_pct}%</span>
                  </div>
                </div>

                <div className="eval-slices-panel">
                  <h3>Breakdown by Difficulty Slice</h3>
                  <div className="slice-grid">
                    {Object.entries(evalReport.slice_breakdown || {}).map(([sliceName, val]) => (
                      <div key={sliceName} className="slice-card">
                        <span className="slice-name">{sliceName}</span>
                        <strong className={val.pass_rate_pct < 80 ? 'text-warn' : 'text-emerald'}>
                          {val.passed}/{val.total} ({val.pass_rate_pct}%)
                        </strong>
                      </div>
                    ))}
                  </div>
                </div>
              </>
            ) : (
              <div className="chart-panel">
                <p>No evaluation report found yet. Run <code>python -m evaluation.run</code> in <code>backend/</code>.</p>
              </div>
            )}
          </div>
        )}

        {/* ================================================================= */}
        {/* Surface 5: Dynamic Knowledge Base Manager (Staff Only)            */}
        {/* ================================================================= */}
        {activeTab === 'knowledge' && isStaff && (
          <div className="knowledge-surface">
            <div className="knowledge-header">
              <h2>Self-Service Knowledge Management</h2>
              <p>Upload new policy documents, FAQs, and shipping terms directly into ChromaDB vector store.</p>
            </div>

            <div className="knowledge-layout">
              <div className="docs-list-panel">
                <h3>Indexed Policy Documents ({knowledgeDocs.length})</h3>
                <div className="docs-grid">
                  {knowledgeDocs.map((doc, idx) => (
                    <div key={idx} className="doc-item-card">
                      <div className="doc-icon">📄</div>
                      <div className="doc-info">
                        <strong>{doc.filename}</strong>
                        <span>Size: {(doc.size_bytes / 1024).toFixed(1)} KB</span>
                      </div>
                      <span className="doc-indexed-badge">Indexed</span>
                    </div>
                  ))}
                </div>
              </div>

              <div className="doc-upload-panel">
                <h3>Add New Policy Document</h3>
                <form onSubmit={handleUploadDoc} className="upload-form">
                  <div className="form-group">
                    <label>Document Filename / Title</label>
                    <input
                      type="text"
                      placeholder="e.g. warranty_policy.txt"
                      value={newDocTitle}
                      onChange={(e) => setNewDocTitle(e.target.value)}
                      required
                    />
                  </div>

                  <div className="form-group">
                    <label>Policy Content (Markdown supported)</label>
                    <textarea
                      rows={8}
                      placeholder="Paste official company policy, warranty guidelines, or FAQs here..."
                      value={newDocContent}
                      onChange={(e) => setNewDocContent(e.target.value)}
                      required
                    />
                  </div>

                  <button type="submit" className="btn-primary">
                    ⚡ Chunk & Index into ChromaDB
                  </button>

                  {uploadStatus && (
                    <div className="upload-status-alert">
                      {uploadStatus}
                    </div>
                  )}
                </form>
              </div>
            </div>
          </div>
        )}
      </main>
    </div>
  );
}

export default App;
