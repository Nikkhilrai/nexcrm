"use client";

import { useEffect, useState } from "react";
import axios from "axios";

import { Spinner } from "@/components/ui";
import {
  api,
  type DashboardPayload,
  type UserActivityRow,
} from "@/lib/api";

import { KpiGrid } from "./components/KpiGrid";
import { Charts } from "./components/Charts";
import { EventLeadOverview } from "./components/EventLeadOverview";
import { RecentLeads } from "./components/RecentLeads";
import { UserActivityTable } from "./components/UserActivityTable";

function currentYearMonth(): string {
  const n = new Date();
  return `${n.getFullYear()}-${String(n.getMonth() + 1).padStart(2, "0")}`;
}

export default function AdminPage() {
  const [selectedMonth, setSelectedMonth] = useState(currentYearMonth);
  const [result, setResult] = useState<(
    | { overview: DashboardPayload; activity: UserActivityRow[] }
    | { error: string }
  ) & { month: string } | null>(null);
  const month = result?.month === selectedMonth ? result : null;

  useEffect(() => {
    let cancelled = false;
    Promise.all([
      api.dashboards.overview(selectedMonth),
      api.dashboards.userActivity(selectedMonth),
    ])
      .then(([overview, activity]) => {
        if (!cancelled) setResult({ month: selectedMonth, overview, activity });
      })
      .catch((e: unknown) => {
        if (cancelled) return;
        let error = "Couldn't load dashboard data.";
        if (axios.isAxiosError(e) && !e.response) {
          error = "Can't reach the server. Is the backend running?";
        } else if (axios.isAxiosError(e) && e.response?.status === 403) {
          error = "An admin account is required to view this dashboard.";
        }
        setResult({ month: selectedMonth, error });
      });
    return () => {
      cancelled = true;
    };
  }, [selectedMonth]);

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-6">
      <h1 className="text-3xl text-ink-900">Admin dashboard</h1>
      <EventLeadOverview />
      <section aria-labelledby="monthly-overview-title" className="space-y-6">
        <div className="flex items-start justify-between gap-4 flex-wrap">
          <h2 id="monthly-overview-title" className="font-heading text-xl text-ink-900">Monthly overview</h2>
          <div className="flex items-center gap-2">
            <label htmlFor="month-picker" className="text-sm text-slate-600 whitespace-nowrap">
              Viewing month
            </label>
            <input
              id="month-picker"
              type="month"
              value={selectedMonth}
              onChange={(e) => setSelectedMonth(e.target.value)}
              className="text-sm border border-slate-200 rounded-lg px-3 py-1.5 text-ink-900 focus:outline-none focus:ring-2 focus:ring-brand-500 focus:border-transparent"
            />
          </div>
        </div>

        {!month ? (
          <div className="bg-white border border-slate-200 rounded-xl p-12 flex items-center justify-center">
            <Spinner size="lg" label="Loading dashboard…" />
          </div>
        ) : "error" in month ? (
          <div role="alert" className="bg-rose-50 border border-rose-200 text-rose-800 rounded-xl p-6 text-sm">
            {month.error}
          </div>
        ) : (
          <>
            <KpiGrid kpis={month.overview.kpis} />
            <Charts data={month.overview} />
            <RecentLeads leads={month.overview.recent_leads} monthLabel={month.overview.kpis.month_label} />
            <UserActivityTable
              rows={month.activity}
              monthLabel={month.overview.kpis.month_label}
              isCurrentMonth={selectedMonth === currentYearMonth()}
            />
          </>
        )}
      </section>
    </div>
  );
}
