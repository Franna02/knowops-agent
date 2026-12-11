import type { Context, Ticket } from "./types.ts";
export function actions(ticket: Ticket, context: Context) {
  const admin = context.roles.includes("admin");
  const processor =
    admin ||
    (context.roles.includes("handler") &&
      ticket.assigned_to_membership_id === context.membership_id);
  const owner = ticket.submitted_by_membership_id === context.membership_id;
  const closed = ticket.status === "closed";
  return {
    reply: !closed,
    assign: admin && ["pending", "in_progress"].includes(ticket.status),
    start:
      processor &&
      ticket.status === "pending" &&
      !!ticket.assigned_to_membership_id,
    resolve: processor && ticket.status === "in_progress",
    close: owner && ticket.status === "resolved",
    reopen: owner && ticket.status === "resolved",
    classify:
      !closed && (admin || (processor && ticket.status === "in_progress")),
  };
}
export const length = (text: string) => Array.from(text.trim()).length;
export function uploadWasDefinitelyRejected(status: number, message: string) {
  // Busy responses can arrive while an earlier timed-out attempt is still committing.
  return (
    [413, 422].includes(status) ||
    (status === 409 && message.includes("文档已更新"))
  );
}
export function validLength(text: string, min: number, max: number) {
  const n = length(text);
  return n >= min && n <= max;
}
