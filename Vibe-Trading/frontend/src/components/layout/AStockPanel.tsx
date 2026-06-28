import { useEffect, useState } from "react";
import { RefreshCw, Database, Loader2 } from "lucide-react";
import { useTranslation } from "react-i18next";
import { api, type AStockStatus } from "@/lib/api";

interface Props {
  collapsed: boolean;
}

const MARKETS = [
  { key: "cnt_sh_main" as const, color: "bg-red-500",      labelKey: "home.marketShMain" },
  { key: "cnt_star" as const,    color: "bg-purple-500",   labelKey: "home.marketStar" },
  { key: "cnt_sz_main" as const, color: "bg-blue-500",     labelKey: "home.marketSzMain" },
  { key: "cnt_sme" as const,     color: "bg-cyan-500",     labelKey: "home.marketSme" },
  { key: "cnt_gem" as const,     color: "bg-green-500",    labelKey: "home.marketGem" },
  { key: "cnt_bj" as const,      color: "bg-amber-500",    labelKey: "home.marketBj" },
];

export function AStockPanel({ collapsed }: Props) {
  const { t } = useTranslation();
  const [status, setStatus] = useState<AStockStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);

  const load = () => {
    api.getAStockStatus()
      .then(setStatus)
      .catch(() => {})
      .finally(() => setLoading(false));
  };

  useEffect(() => { load(); }, []);

  const handleRefresh = () => {
    setRefreshing(true);
    api.refreshAStock()
      .then(setStatus)
      .catch(() => {})
      .finally(() => setRefreshing(false));
  };

  // ── Collapsed: icon-only indicator ──────────────────────────────────
  if (collapsed) {
    return (
      <div className="flex justify-center py-2 border-t">
        <button
          onClick={handleRefresh}
          disabled={refreshing}
          className="p-1.5 text-muted-foreground hover:text-foreground rounded transition-colors"
          title={status?.available
            ? `${status.total_count.toLocaleString()} stocks`
            : t("home.aStockDataUnavailable")}
        >
          {refreshing ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
          ) : (
            <Database className="h-3.5 w-3.5" />
          )}
        </button>
      </div>
    );
  }

  // ── Expanded: full panel ────────────────────────────────────────────
  return (
    <div className="border-t py-2 px-3 space-y-2">
      {/* Header */}
      <div className="flex items-center justify-between">
        <span className="text-[11px] font-medium text-muted-foreground flex items-center gap-1.5">
          <Database className="h-3 w-3" />
          {t("home.aStockDataStatus")}
        </span>
        <button
          onClick={handleRefresh}
          disabled={refreshing}
          className="p-0.5 text-muted-foreground hover:text-foreground rounded transition-colors"
          title={t("home.updateAStockData")}
        >
          {refreshing ? (
            <Loader2 className="h-3 w-3 animate-spin" />
          ) : (
            <RefreshCw className="h-3 w-3" />
          )}
        </button>
      </div>

      {loading ? (
        <div className="flex items-center justify-center py-2 text-[10px] text-muted-foreground">
          <Loader2 className="mr-1 h-3 w-3 animate-spin" />
          Loading…
        </div>
      ) : status?.available ? (
        <>
          {/* Market count grid — 3 cols × 2 rows */}
          <div className="grid grid-cols-3 gap-1">
            {MARKETS.map(({ key, color, labelKey }) => (
              <div key={key} className="text-center py-0.5">
                <div className="text-[11px] font-semibold tabular-nums leading-tight">
                  {(status[key] ?? 0).toLocaleString()}
                </div>
                <div className="flex items-center justify-center gap-1">
                  <span className={`inline-block w-1.5 h-1.5 rounded-full ${color}`} />
                  <span className="text-[9px] text-muted-foreground/70 leading-tight">
                    {t(labelKey)}
                  </span>
                </div>
              </div>
            ))}
          </div>

          {/* Total */}
          <div className="text-[10px] text-center text-muted-foreground/60">
            {t("home.aStockTotal", { total: status.total_count.toLocaleString() })}
          </div>
        </>
      ) : (
        <button
          onClick={handleRefresh}
          disabled={refreshing}
          className="w-full text-[10px] text-muted-foreground hover:text-foreground transition-colors py-1"
        >
          {refreshing ? t("home.updatingAStock") : t("home.updateAStockData")}
        </button>
      )}
    </div>
  );
}
