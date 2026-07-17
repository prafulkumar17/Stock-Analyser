import axios from 'axios';

const API_BASE = import.meta.env.VITE_API_BASE || 'http://127.0.0.1:8000';

const apiClient = axios.create({
  baseURL: API_BASE,
  timeout: 180000,
  headers: { 'Content-Type': 'application/json' },
});

export const api = {
  fullAnalysis: (ticker) =>
    apiClient.post(`/stock/analyze/${encodeURIComponent(ticker)}`).then((r) => r.data),

  scanMarket: (tickers) =>
    apiClient.post('/stock/scan', tickers && tickers.length ? tickers : null).then((r) => r.data),

  stockResearch: (ticker) =>
    apiClient.post(`/stock/research/${encodeURIComponent(ticker)}`).then((r) => r.data),

  commodityResearch: (commodity) =>
    apiClient.post(`/stock/research/commodity/${encodeURIComponent(commodity)}`).then((r) => r.data),

  technical: (ticker, period = '5y') =>
    apiClient.get(`/analysis/technical/${encodeURIComponent(ticker)}`, { params: { period } }).then((r) => r.data),

  fundamental: (ticker) =>
    apiClient.get(`/analysis/fundamental/${encodeURIComponent(ticker)}`).then((r) => r.data),

  trend: (ticker, period = '5y') =>
    apiClient.get(`/analysis/trend/${encodeURIComponent(ticker)}`, { params: { period } }).then((r) => r.data),

  news: (ticker, daysBack = 30) =>
    apiClient.get(`/analysis/news/${encodeURIComponent(ticker)}`, { params: { days_back: daysBack } }).then((r) => r.data),

  moneycontrolNews: (query) =>
    apiClient.get(`/analysis/moneycontrol/${encodeURIComponent(query)}`).then((r) => r.data),

  portfolioHoldings: () =>
    apiClient.get('/portfolio/holdings').then((r) => r.data),

  portfolioTrades: () =>
    apiClient.get('/portfolio/trades').then((r) => r.data),

  portfolioEquityCurve: (days = 14) =>
    apiClient.get('/portfolio/equity-curve', { params: { days } }).then((r) => r.data),

  proposals: () => apiClient.get('/proposals').then((r) => r.data),

  proposalSlots: () => apiClient.get('/proposals/slots').then((r) => r.data),

  approveProposal: (id) =>
    apiClient.post(`/proposals/${encodeURIComponent(id)}/approve`).then((r) => r.data),

  rejectProposal: (id) =>
    apiClient.post(`/proposals/${encodeURIComponent(id)}/reject`).then((r) => r.data),
};

export const apiErrorMessage = (err) =>
  err?.response?.data?.detail || err?.message || 'Request failed. Ensure backend is running.';

export { API_BASE };
export default apiClient;
