"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import axios from "axios";
import { Search } from "lucide-react";

import { Button, Card, Input, Select, Spinner, StatusChip } from "@/components/ui";
import {
  api,
  type Event,
  type EventLeadAssignmentFilter,
  type EventLeadMember,
  type EventLeadPage,
  type EventLeadRow,
} from "@/lib/api";
import { cn } from "@/lib/cn";
import { useDebouncedValue } from "@/lib/hooks/useDebouncedValue";

const PAGE_SIZE = 25;
const LEAD_DATE = new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeZone: "Asia/Kolkata" });
const FOLLOWUP_DATE = new Intl.DateTimeFormat("en-IN", {
  dateStyle: "medium",
  timeStyle: "short",
  timeZone: "Asia/Kolkata",
});

const COUNTS = [
  { key: "total", filter: "all", label: "Total leads" },
  { key: "assigned", filter: "assigned", label: "Assigned" },
  { key: "unassigned", filter: "unassigned", label: "Unassigned" },
] as const;

function memberLabel({ name, username }: EventLeadMember) {
  return name === username ? name : `${name} (@${username})`;
}

function defaultEvent(events: Event[]) {
  const singapore = events.filter((event) => event.city.trim().toLowerCase() === "singapore");
  return singapore.find((event) => event.is_active) ?? singapore[0]
    ?? events.find((event) => event.is_active) ?? events[0];
}

export function EventLeadOverview() {
  const [options, setOptions] = useState<Event[] | null>(null);
  const [eventId, setEventId] = useState<number | null>(null);
  const [failed, setFailed] = useState(false);
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    let cancelled = false;
    api.events.list()
      .then((events) => {
        if (cancelled) return;
        const newestFirst = [...events].sort((a, b) => b.start_date.localeCompare(a.start_date));
        setOptions(newestFirst);
        setEventId(defaultEvent(newestFirst)?.id ?? null);
      })
      .catch(() => {
        if (!cancelled) setFailed(true);
      });
    return () => { cancelled = true; };
  }, [retry]);

  return (
    <section id="event-leads" aria-labelledby="event-leads-title" className="scroll-mt-20">
      <Card>
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h2 id="event-leads-title" className="font-heading text-xl text-ink-900">Event leads</h2>
            <p className="mt-1 text-sm text-slate-600">All-time lead counts and current owners.</p>
          </div>
          {eventId !== null && options && (
            <div className="w-full sm:max-w-xs">
              <Select
                name="dashboard-event"
                label="Event"
                options={options.map((event) => ({ value: String(event.id), label: event.name }))}
                value={eventId}
                onChange={(e) => setEventId(Number(e.target.value))}
              />
            </div>
          )}
        </div>
        {failed ? (
          <div className="mt-5 flex flex-wrap items-center gap-3">
            <p role="alert" className="text-sm text-rose-700">Couldn’t load events.</p>
            <Button size="sm" variant="secondary" onClick={() => {
              setFailed(false);
              setRetry((value) => value + 1);
            }}>Retry</Button>
          </div>
        ) : options === null ? (
          <div className="mt-5"><Spinner label="Loading events…" /></div>
        ) : eventId === null ? (
          <p className="mt-5 text-sm text-slate-500">No events are available.</p>
        ) : (
          <EventLeadTable key={eventId} eventId={eventId} />
        )}
      </Card>
    </section>
  );
}

function EventLeadTable({ eventId }: { eventId: number }) {
  const [assignment, setAssignment] = useState<EventLeadAssignmentFilter>("all");
  const [owner, setOwner] = useState("");
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const [revision, setRevision] = useState(0);
  const [savingId, setSavingId] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ error: boolean; text: string } | null>(null);
  const [payload, setPayload] = useState<EventLeadPage | null>(null);
  const debouncedSearch = useDebouncedValue(search.trim());
  const query = useMemo(() => ({
    revision,
    params: { assignment, owner: owner ? Number(owner) : undefined, search: debouncedSearch, offset, limit: PAGE_SIZE },
  }), [assignment, owner, debouncedSearch, offset, revision]);
  const [result, setResult] = useState<{ query: typeof query; failed: boolean } | null>(null);
  const loading = result?.query !== query;
  const failed = !loading && result.failed;

  useEffect(() => {
    const controller = new AbortController();
    api.dashboards.eventLeads(eventId, query.params, controller.signal)
      .then((page) => {
        if (controller.signal.aborted) return;
        if (query.params.owner && !page.workload.some((member) => member.id === query.params.owner)) {
          setOwner("");
          setOffset(0);
          return;
        }
        if (query.params.offset > 0 && page.results.length === 0) {
          setOffset(Math.max(0, Math.ceil(page.count / PAGE_SIZE) - 1) * PAGE_SIZE);
          return;
        }
        setPayload(page);
        setResult({ query, failed: false });
      })
      .catch(() => {
        if (!controller.signal.aborted) setResult({ query, failed: true });
      });
    return () => controller.abort();
  }, [eventId, query]);

  async function assign(lead: EventLeadRow, assignedTo: number | null) {
    setSavingId(lead.id);
    setNotice(null);
    try {
      await api.dashboards.assignEventLead(eventId, lead.id, assignedTo, lead.assigned_to);
      setNotice({ error: false, text: `Assignment saved for ${lead.full_name}.` });
      setRevision((value) => value + 1);
    } catch (error) {
      if (axios.isAxiosError(error) && error.response?.status === 409) {
        setNotice({ error: true, text: "The assignment changed. The lead list has been refreshed." });
        setRevision((value) => value + 1);
      } else if (axios.isAxiosError(error) && error.response?.status === 400) {
        setNotice({ error: true, text: "That team member is unavailable for this event. Choose another owner." });
        setRevision((value) => value + 1);
      } else {
        setNotice({ error: true, text: "Couldn’t save the assignment. Try again." });
      }
    } finally {
      setSavingId(null);
    }
  }

  return (
    <div className="mt-5 space-y-4">
      <div className="grid grid-cols-3 gap-2 sm:gap-3" aria-label="Assignment counts" role="group">
        {COUNTS.map(({ key, filter, label }) => {
          const selected = assignment === filter && !owner;
          return (
            <button
              key={key}
              type="button"
              aria-pressed={selected}
              className={cn(
                "flex min-h-20 flex-col items-start justify-center rounded-lg border p-2.5 text-left focus-visible:outline-2 focus-visible:outline-brand-500 sm:px-4",
                selected ? "border-brand-400 bg-brand-50" : "border-slate-200 bg-slate-50 hover:border-slate-300",
              )}
              onClick={() => {
                setAssignment(filter);
                setOwner("");
                setOffset(0);
              }}
            >
              <span className="text-xs font-medium text-slate-700">{label}</span>
              <span className="mt-0.5 text-xl font-semibold tabular-nums text-ink-900">
                {payload?.[key].toLocaleString("en-IN") ?? "—"}
              </span>
            </button>
          );
        })}
      </div>

      <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_minmax(12rem,16rem)]">
        <Input
          name="dashboard-lead-search"
          label="Search leads"
          type="search"
          maxLength={250}
          placeholder="Name, email, phone or company"
          leftIcon={<Search className="h-4 w-4" aria-hidden />}
          value={search}
          onChange={(e) => { setSearch(e.target.value); setOffset(0); }}
        />
        <Select
          name="dashboard-lead-owner"
          label="Owner"
          value={owner}
          options={[
            { value: "", label: "All owners" },
            ...(payload?.workload ?? []).map((member) => ({
              value: String(member.id), label: `${memberLabel(member)} · ${member.count}`,
            })),
          ]}
          onChange={(e) => { setOwner(e.target.value); setAssignment("all"); setOffset(0); }}
        />
      </div>

      {notice && (
        <p role={notice.error ? "alert" : "status"} className={cn("text-sm", notice.error ? "text-rose-700" : "text-emerald-700")}>
          {notice.text}
        </p>
      )}

      {loading ? (
        <div className="rounded-lg border border-slate-200 p-5"><Spinner label="Loading event leads…" /></div>
      ) : failed || !payload ? (
        <div className="flex flex-wrap items-center gap-3 rounded-lg border border-rose-200 p-4">
          <p role="alert" className="text-sm text-rose-700">Couldn’t load event leads.</p>
          <Button variant="secondary" size="sm" onClick={() => setRevision((value) => value + 1)}>Retry</Button>
        </div>
      ) : payload.results.length === 0 ? (
        <p className="rounded-lg border border-slate-200 p-5 text-sm text-slate-600">
          {payload.total === 0 ? "No leads for this event yet." : "No leads match these filters."}
        </p>
      ) : (
        <>
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600">
            <p>{offset + 1}–{offset + payload.results.length} of {payload.count.toLocaleString("en-IN")} leads</p>
            {payload.count > PAGE_SIZE && (
              <div className="flex gap-2">
                <Button size="sm" variant="secondary" disabled={offset === 0 || !!savingId} onClick={() => setOffset(offset - PAGE_SIZE)}>
                  Previous
                </Button>
                <Button size="sm" variant="secondary" disabled={offset + PAGE_SIZE >= payload.count || !!savingId} onClick={() => setOffset(offset + PAGE_SIZE)}>
                  Next
                </Button>
              </div>
            )}
          </div>
          <div className="overflow-x-auto rounded-lg border border-slate-200">
            <table aria-label="Event leads" className="block w-full text-left text-sm md:table md:min-w-[46rem]">
              <thead className="hidden bg-slate-50 text-xs text-slate-600 md:table-header-group">
                <tr>
                  <th scope="col" className="px-4 py-3 font-semibold">Lead</th>
                  <th scope="col" className="px-4 py-3 font-semibold">Contact</th>
                  <th scope="col" className="px-4 py-3 font-semibold">Pipeline</th>
                  <th scope="col" className="px-4 py-3 font-semibold">Owner</th>
                </tr>
              </thead>
              <tbody className="block divide-y divide-slate-100 md:table-row-group">
                {payload.results.map((lead) => (
                  <LeadRow
                    key={`${lead.id}-${lead.assigned_to}`}
                    lead={lead}
                    assignees={payload.assignees}
                    ownerName={payload.workload.find((member) => member.id === lead.assigned_to)?.name}
                    savingId={savingId}
                    onAssign={assign}
                  />
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}

function LeadRow({
  lead,
  assignees,
  ownerName,
  savingId,
  onAssign,
}: {
  lead: EventLeadRow;
  assignees: EventLeadMember[];
  ownerName?: string;
  savingId: string | null;
  onAssign: (lead: EventLeadRow, owner: number | null) => Promise<void>;
}) {
  const current = lead.assigned_to?.toString() ?? "";
  const [selected, setSelected] = useState(current);
  const options = [
    { value: "", label: "Unassigned" },
    ...assignees.map((member) => ({
      value: String(member.id), label: memberLabel(member),
    })),
  ];
  if (current && !options.some((option) => option.value === current)) {
    options.push({ value: current, label: `${ownerName ?? lead.assigned_to_username} (unavailable)` });
  }

  return (
    <tr className="block space-y-2 px-4 py-3 align-top md:table-row md:space-y-0 md:p-0">
      <td className="block md:table-cell md:max-w-52 md:px-4 md:py-3">
        <Link href={`/leads/${lead.id}`} className="break-words font-semibold text-brand-700 hover:underline">
          {lead.full_name}
        </Link>
        {(lead.designation || lead.company) && (
          <p className="mt-0.5 break-words text-xs text-slate-600">
            {[lead.designation, lead.company].filter(Boolean).join(" · ")}
          </p>
        )}
        <p className="mt-0.5 text-xs text-slate-500">
          <span className="capitalize">{lead.source.toLowerCase().replaceAll("_", " ")}</span>
          {" · "}{LEAD_DATE.format(new Date(lead.created_at))}
        </p>
      </td>
      <td className="block text-slate-700 md:table-cell md:max-w-56 md:px-4 md:py-3">
        {lead.email && <a className="block break-words hover:underline" href={`mailto:${lead.email}`}>{lead.email}</a>}
        {lead.phone && <a className="block break-words text-xs hover:underline" href={`tel:${lead.phone}`}>{lead.phone}</a>}
        {!lead.email && !lead.phone && <span className="text-slate-400">—</span>}
      </td>
      <td className="block md:table-cell md:px-4 md:py-3">
        <StatusChip status={lead.status} />
        <p className="mt-1 text-xs text-slate-600">
          {[lead.sub_pipeline_name, lead.package_tier_name].filter(Boolean).join(" · ")}
        </p>
        {lead.next_followup_at && (
          <p className="mt-0.5 text-xs text-slate-600">Follow-up {FOLLOWUP_DATE.format(new Date(lead.next_followup_at))}</p>
        )}
      </td>
      <td className="block md:table-cell md:min-w-56 md:px-4 md:py-3">
        <label htmlFor={`lead-owner-${lead.id}`} className="mb-1 block text-xs font-medium text-slate-700 md:hidden">
          Owner
        </label>
        <form className="flex items-center gap-2" onSubmit={(e) => {
          e.preventDefault();
          if (selected !== current && !savingId) void onAssign(lead, selected ? Number(selected) : null);
        }}>
          <Select
            name={`lead-owner-${lead.id}`}
            aria-label={`Owner for ${lead.full_name}`}
            value={selected}
            disabled={!!savingId}
            options={options}
            className="py-1.5 text-xs"
            onChange={(e) => setSelected(e.target.value)}
          />
          <Button
            type="submit"
            size="sm"
            variant="secondary"
            aria-label={`Save owner for ${lead.full_name}`}
            disabled={selected === current || !!savingId}
            loading={savingId === lead.id}
          >
            Save
          </Button>
        </form>
      </td>
    </tr>
  );
}
