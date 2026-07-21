import { useState } from 'react';
import { BrainCircuit, BarChart3, ListChecks, Coins, BookOpen, Activity, Newspaper, Wallet, ClipboardCheck } from 'lucide-react';
import FullAnalysis from './components/FullAnalysis';
import WatchlistScanner from './components/WatchlistScanner';
import CommodityResearch from './components/CommodityResearch';
import StockResearch from './components/StockResearch';
import IndividualAnalysis from './components/IndividualAnalysis';
import NewsSearch from './components/NewsSearch';
import Portfolio from './components/Portfolio/Portfolio';
import ProposalsPanel from './components/ProposalsPanel';
import './App.css';

const VIEWS = [
  { key: 'portfolio', label: 'Portfolio', icon: Wallet, component: Portfolio },
  { key: 'proposals', label: 'Proposals', icon: ClipboardCheck, component: ProposalsPanel },
  { key: 'full', label: 'Full Analysis', icon: BarChart3, component: FullAnalysis },
  { key: 'scan', label: 'Watchlist Scan', icon: ListChecks, component: WatchlistScanner },
  { key: 'individual', label: 'Individual Tabs', icon: Activity, component: IndividualAnalysis },
  { key: 'research', label: 'Stock Research', icon: BookOpen, component: StockResearch },
  { key: 'commodity', label: 'Commodities', icon: Coins, component: CommodityResearch },
  { key: 'news', label: 'News Search', icon: Newspaper, component: NewsSearch },
];

function App() {
  const [view, setView] = useState('portfolio');
  const Active = VIEWS.find((v) => v.key === view)?.component ?? Portfolio;

  const isWide = view === 'portfolio';

  return (
    <div className={`app-container ${isWide ? 'wide' : ''}`}>
      <header className="app-header animate-fade-in">
        <div className="logo-container">
          <BrainCircuit size={32} color="var(--accent-primary)" />
          <h1>Stock Research AI</h1>
        </div>
        <p>Premium AI-Powered Market Intelligence</p>

        <nav className="main-nav">
          {VIEWS.map(({ key, label, icon: Icon }) => (
            <button
              key={key}
              type="button"
              onClick={() => setView(key)}
              className={`nav-tab ${view === key ? 'active' : ''}`}
            >
              <Icon size={16} />
              <span>{label}</span>
            </button>
          ))}
        </nav>
      </header>

      <Active />
    </div>
  );
}

export default App;
