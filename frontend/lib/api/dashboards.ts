import { client } from "./client";
import type {
  DashboardPayload,
  EventLeadAssignmentFilter,
  EventLeadPage,
  UserActivityRow,
} from "./types";

interface EventLeadParams {
  assignment: EventLeadAssignmentFilter;
  owner?: number;
  search: string;
  limit: number;
  offset: number;
}

/** All endpoints here are admin-only on the backend. */
export const dashboards = {
  async overview(month?: string) {
    const params = month ? { month } : {};
    const { data } = await client.get<DashboardPayload>("/api/admin/dashboard/", { params });
    return data;
  },

  async userActivity(month?: string) {
    const params = month ? { month } : {};
    const { data } = await client.get<UserActivityRow[]>(
      "/api/admin/user-activity/",
      { params },
    );
    return data;
  },

  async eventLeads(eventId: number, params: EventLeadParams, signal: AbortSignal) {
    const { data } = await client.get<EventLeadPage>(`/api/admin/events/${eventId}/leads/`, {
      params,
      signal,
    });
    return data;
  },

  async assignEventLead(
    eventId: number,
    leadId: string,
    assignedTo: number | null,
    expectedOwner: number | null,
  ) {
    await client.patch(`/api/admin/events/${eventId}/leads/${leadId}/assignment/`, {
      assigned_to: assignedTo,
      expected_owner: expectedOwner,
    });
  },
};
