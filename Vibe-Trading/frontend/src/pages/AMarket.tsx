import { useEffect, useState, useCallback } from "react";
import { useTranslation } from "react-i18next";
import { RefreshCw, Database, Loader2, ChevronLeft, ChevronRight, TrendingUp, TrendingDown, Minus } from "lucide-react";
import { api, ApiError, type AStockStatus, type AStockQuotesResponse, type AStockQuote } from "@/lib/api";

const MARKETS = [
  { key: "cnt_sh_main" as const, marketCode: 1001, color: "bg-red-500",     labelKey: "home.marketShMain" },
  { key: "cnt_star" as const,    marketCode: 1002, color: "bg-purple-500",  labelKey: "home.marketStar" },
  { key: "cnt_sz_main" as const, marketCode: 1003, color: "bg-blue-500",    labelKey: "home.marketSzMain" },
  { key: "cnt_sme" as const,     marketCode: 1004, color: "bg-cyan-500",    labelKey: "home.marketSme" },
  { key: "cnt_gem" as const,     marketCode: 1005, color: "bg-green-500",   labelKey: "home.marketGem" },
  { key: "cnt_bj" as const,      marketCode: 1006, color: "bg-amber-500",   labelKey: "home.marketBj" },
];

const PAGE_SIZE = 100;

export function AMarket() {
  const { t } = useTranslation();

  // Status
  const [status, setStatus] = useState<AStockStatus | null>(null);
  const [refreshing, setRefreshing] = useState(false);

  // Quotes
  const [activeTab, setActiveTab] = useState<number | null>(null);
  const [quotes, setQuotes] = useState<AStockQuotesResponse | null>(null);
  const [quotesLoading, setQuotesLoading] = useState(false);
  const [page, setPage] = useState(1);
  const [sortBy, setSortBy] = useState("popularity");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("asc");
  const [search, setSearch] = useState("");
  const [searchInput, setSearchInput] = useState("");  // debounced

  const loadStatus = () => {
    api.getAStockStatus().then(setStatus).catch(() => {});
  };
  useEffect(() => { loadStatus(); }, []);

  // Debounce search input → search state
  useEffect(() => {
    const timer = setTimeout(() => setSearch(searchInput.trim()), 300);
    return () => clearTimeout(timer);
  }, [searchInput]);

  const loadQuotes = useCallback((market: number | null, p: number, sort: string, dir: string, q: string) => {
    setQuotesLoading(true);
    api.getAStockQuotes({
      market: market ?? undefined,
      page: p,
      page_size: PAGE_SIZE,
      sort_by: sort,
      sort_dir: dir,
      search: q || undefined,
    })
      .then(setQuotes)
      .catch(() => {})
      .finally(() => setQuotesLoading(false));
  }, []);

  // Reload when tab/page/sort/dir/search changes
  useEffect(() => {
    loadQuotes(activeTab, page, sortBy, sortDir, search);
  }, [activeTab, page, sortBy, sortDir, search, loadQuotes]);

  const handleSort = (field: string) => {
    if (sortBy === field) {
      setSortDir(sortDir === "asc" ? "desc" : "asc");
    } else {
      setSortBy(field);
      setSortDir(field === "popularity" ? "asc" : "desc");
    }
    setPage(1);
  };

  const handleRefresh = () => {
    setRefreshing(true);
    api.refreshAStock()
      .then(setStatus)
      .catch((err) => {
        if (err instanceof ApiError && err.status === 429) {
          alert(err.message);
        }
      })
      .finally(() => setRefreshing(false));
  };

  const switchTab = (market: number | null) => {
    setActiveTab(market);
    setPage(1);
  };

  const formatTime = (iso: string | null) => (iso ? iso.slice(0, 16).replace("T", " ") : "");

  return (
    <div className="flex flex-col h-[calc(100vh-4rem)] max-w-7xl mx-auto w-full">
      {/* ── Sticky header ─────────────────────────────────────────── */}
      <div className="sticky top-0 z-10 bg-background px-6 pt-6 pb-0 space-y-3">
        {/* Title row */}
        <div className="space-y-1">
          <h1 className="text-2xl font-semibold tracking-tight">{t("aMarket.title")}</h1>
          <p className="text-sm text-muted-foreground">{t("aMarket.subtitle")}</p>
        </div>

        {/* Tabs row + search on the right */}
        <div className="flex items-end gap-3 border-b pb-3">
          <div className="flex flex-wrap gap-1.5 flex-1 min-w-0">
            <button onClick={() => switchTab(null)}
              className={`px-3 py-1.5 rounded-md text-sm font-medium transition whitespace-nowrap ${activeTab === null ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-muted hover:text-foreground"}`}>
              {t("aMarket.all")} <span className="tabular-nums text-xs opacity-70">({status ? status.total_count.toLocaleString() : "-"})</span>
            </button>
            {MARKETS.map(({ key, marketCode, color, labelKey }) => (
              <button key={marketCode} onClick={() => switchTab(marketCode)}
                className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-sm font-medium transition whitespace-nowrap ${activeTab === marketCode ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-muted hover:text-foreground"}`}>
                <span className={`w-2 h-2 rounded-full ${color}`} />
                {t(labelKey)} <span className="tabular-nums text-xs opacity-70">({status ? (status[key] ?? 0).toLocaleString() : "-"})</span>
              </button>
            ))}
          </div>
          {/* Search — right side of tab row */}
          <div className="flex items-center gap-1.5 shrink-0">
            <input
              type="text"
              value={searchInput}
              onChange={(e) => { setSearchInput(e.target.value); setPage(1); }}
              placeholder={t("aMarket.searchPlaceholder")}
              className="w-52 rounded-md border bg-background px-2.5 py-1.5 text-sm outline-none transition focus:border-primary focus:ring-2 focus:ring-primary/20"
            />
            {search && (
              <button onClick={() => { setSearchInput(""); setSearch(""); setPage(1); }}
                className="text-xs text-muted-foreground hover:text-foreground transition shrink-0">
                ✕
              </button>
            )}
          </div>
        </div>

        {/* Status bar */}
        <div className="flex items-center justify-between rounded-lg border bg-card px-3 py-2">
          <div className="flex items-center gap-3 text-sm">
            <Database className="h-4 w-4 text-primary" />
            {status?.available ? (
              <>
                <span className="font-medium">{t("home.aStockTotal", { total: status.total_count.toLocaleString() })}</span>
                {status.last_updated && <span className="text-xs text-muted-foreground">{t("home.aStockLastUpdate", { time: formatTime(status.last_updated) })}</span>}
              </>
            ) : (
              <span className="text-muted-foreground">{t("home.aStockDataUnavailable")}</span>
            )}
          </div>
          <button onClick={handleRefresh} disabled={refreshing}
            className="inline-flex items-center gap-1.5 rounded-md border px-3 py-1.5 text-xs font-medium text-muted-foreground hover:bg-muted hover:text-foreground transition disabled:opacity-60">
            {refreshing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
            {refreshing ? t("home.updatingAStock") : t("home.updateAStockData")}
          </button>
        </div>
      </div>

      {/* ── Scrollable table area ─────────────────────────────────── */}
      <div className="flex-1 overflow-auto px-6 pb-6">
      {/* Stock table */}
      <div className="rounded-lg border bg-card overflow-hidden">
        {quotesLoading ? (
          <div className="flex items-center justify-center py-20 text-sm text-muted-foreground">
            <Loader2 className="mr-2 h-4 w-4 animate-spin" />
            Loading…
          </div>
        ) : !quotes || quotes.stocks.length === 0 ? (
          <div className="flex flex-col items-center justify-center py-20 text-muted-foreground">
            <Database className="h-8 w-8 mb-2 opacity-30" />
            <p className="text-sm">{status?.available ? t("home.aStockDataUnavailable") : t("home.aStockDataUnavailable")}</p>
          </div>
        ) : (
          <>
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="border-b bg-muted/40 text-xs text-muted-foreground">
                  <tr>
                    <th className="text-left px-4 py-2.5 w-16">#</th>
                    <SortHeader label={t("aMarket.colCode")} field="code" sortBy={sortBy} sortDir={sortDir} onSort={handleSort} />
                    <SortHeader label={t("aMarket.colName")} field="name" sortBy={sortBy} sortDir={sortDir} onSort={handleSort} />
                    <SortHeader label={t("aMarket.colPrice")} field="price" sortBy={sortBy} sortDir={sortDir} onSort={handleSort} right />
                    <SortHeader label={t("aMarket.colChange")} field="change_pct" sortBy={sortBy} sortDir={sortDir} onSort={handleSort} right />
                    <SortHeader label={t("aMarket.colOpen")} field="open" sortBy={sortBy} sortDir={sortDir} onSort={handleSort} right className="hidden md:table-cell" />
                    <SortHeader label={t("aMarket.colHigh")} field="high" sortBy={sortBy} sortDir={sortDir} onSort={handleSort} right className="hidden md:table-cell" />
                    <SortHeader label={t("aMarket.colLow")} field="low" sortBy={sortBy} sortDir={sortDir} onSort={handleSort} right className="hidden md:table-cell" />
                    <SortHeader label={t("aMarket.colVolume")} field="volume" sortBy={sortBy} sortDir={sortDir} onSort={handleSort} right className="hidden lg:table-cell" />
                    <SortHeader label={t("aMarket.colTurnover")} field="turnover" sortBy={sortBy} sortDir={sortDir} onSort={handleSort} right className="hidden lg:table-cell" />
                    <SortHeader label={t("aMarket.colPopularity")} field="popularity" sortBy={sortBy} sortDir={sortDir} onSort={handleSort} right />
                  </tr>
                </thead>
                <tbody>
                  {quotes.stocks.map((s, i) => (
                    <StockRow key={s.code} stock={s} rank={(page - 1) * PAGE_SIZE + i + 1} />
                  ))}
                </tbody>
              </table>
            </div>

            {/* Pagination */}
            <div className="flex items-center justify-between border-t px-4 py-3">
              <span className="text-xs text-muted-foreground">
                {t("aMarket.showing", {
                  from: (page - 1) * PAGE_SIZE + 1,
                  to: Math.min(page * PAGE_SIZE, quotes.total),
                  total: quotes.total,
                })}
              </span>
              <div className="flex items-center gap-1">
                <button onClick={() => setPage(Math.max(1, page - 1))} disabled={page <= 1}
                  className="p-1.5 rounded-md hover:bg-muted disabled:opacity-30 disabled:cursor-not-allowed transition">
                  <ChevronLeft className="h-4 w-4" />
                </button>
                {Array.from({ length: Math.min(quotes.total_pages, 7) }, (_, i) => {
                  let pn: number;
                  if (quotes.total_pages <= 7) {
                    pn = i + 1;
                  } else if (page <= 4) {
                    pn = i + 1;
                  } else if (page >= quotes.total_pages - 3) {
                    pn = quotes.total_pages - 6 + i;
                  } else {
                    pn = page - 3 + i;
                  }
                  return (
                    <button key={pn} onClick={() => setPage(pn)}
                      className={`w-8 h-8 rounded-md text-xs font-medium transition ${pn === page ? "bg-primary text-primary-foreground" : "hover:bg-muted text-muted-foreground"}`}>
                      {pn}
                    </button>
                  );
                })}
                <button onClick={() => setPage(Math.min(quotes.total_pages, page + 1))} disabled={page >= quotes.total_pages}
                  className="p-1.5 rounded-md hover:bg-muted disabled:opacity-30 disabled:cursor-not-allowed transition">
                  <ChevronRight className="h-4 w-4" />
                </button>
              </div>
            </div>
          </>
        )}
      </div>
      </div>{/* end scrollable area */}
    </div>
  );
}

/* ── Single stock row ─────────────────────────────────────────────────────── */

function StockRow({ stock: s, rank }: { stock: AStockQuote; rank: number }) {
  const changeColor = s.change_pct > 0 ? "text-green-600" : s.change_pct < 0 ? "text-red-600" : "text-muted-foreground";
  const ChangeIcon = s.change_pct > 0 ? TrendingUp : s.change_pct < 0 ? TrendingDown : Minus;

  return (
    <tr className="border-b last:border-0 hover:bg-muted/30 transition-colors">
      <td className="px-4 py-2 text-xs text-muted-foreground tabular-nums">{rank}</td>
      <td className="px-2 py-2 font-mono text-xs">{s.code}</td>
      <td className="px-2 py-2 font-medium truncate max-w-[120px]">{s.name}</td>
      <td className="px-2 py-2 text-right tabular-nums font-medium">{s.price ? s.price.toFixed(2) : "-"}</td>
      <td className={`px-2 py-2 text-right tabular-nums text-xs ${changeColor}`}>
        <span className="inline-flex items-center gap-0.5">
          <ChangeIcon className="h-3 w-3" />
          {s.change_pct !== 0 ? `${s.change_pct > 0 ? "+" : ""}${s.change_pct.toFixed(2)}%` : "-"}
        </span>
      </td>
      <td className="px-2 py-2 text-right tabular-nums text-xs hidden md:table-cell">{s.open ? s.open.toFixed(2) : "-"}</td>
      <td className="px-2 py-2 text-right tabular-nums text-xs hidden md:table-cell text-green-600">{s.high ? s.high.toFixed(2) : "-"}</td>
      <td className="px-2 py-2 text-right tabular-nums text-xs hidden md:table-cell text-red-600">{s.low ? s.low.toFixed(2) : "-"}</td>
      <td className="px-2 py-2 text-right tabular-nums text-xs hidden lg:table-cell">{s.volume ? (s.volume / 1e4).toFixed(0) + "万" : "-"}</td>
      <td className="px-2 py-2 text-right tabular-nums text-xs hidden lg:table-cell">{s.turnover ? s.turnover.toFixed(2) + "%" : "-"}</td>
      <td className="px-4 py-2 text-right tabular-nums text-xs font-semibold">{s.popularity > 0 ? s.popularity : "NA"}</td>
    </tr>
  );
}

/* ── Sortable table header ────────────────────────────────────────────────── */

function SortHeader({
  label, field, sortBy, sortDir, onSort, right, className,
}: {
  label: string; field: string; sortBy: string; sortDir: string;
  onSort: (field: string) => void; right?: boolean; className?: string;
}) {
  const active = sortBy === field;
  return (
    <th
      className={`${right ? "text-right" : "text-left"} px-2 py-2.5 cursor-pointer select-none hover:bg-muted/50 transition ${className ?? ""}`}
      onDoubleClick={() => onSort(field)}
      title={`Double-click to sort by ${label}`}
    >
      <span className="inline-flex items-center gap-1">
        {label}
        {active && (
          <span className="text-primary">{sortDir === "asc" ? "▲" : "▼"}</span>
        )}
      </span>
    </th>
  );
}
