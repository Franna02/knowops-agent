export type Status = "pending" | "in_progress" | "resolved" | "closed";
export type Scope = "mine" | "assigned" | "visible";
export type Role = "employee" | "handler" | "admin";
export interface User {
  id: string;
  email: string;
  display_name: string;
  selected_organization_id: string | null;
}
export interface Org {
  id: string;
  name: string;
  slug: string;
  membership_id: string;
}
export interface Context {
  organization_id: string;
  membership_id: string;
  roles: Role[];
}
export interface Ticket {
  id: string;
  number: string;
  title: string;
  description: string;
  category: string;
  impact: string;
  priority: string;
  status: Status;
  source: string;
  submitted_by_membership_id: string;
  assigned_to_membership_id: string | null;
  version: number;
  resolution: string | null;
  reopen_reason: string | null;
  created_at: string;
  resolved_at: string | null;
  closed_at: string | null;
}
export interface Reply {
  id: string;
  author_membership_id: string;
  content: string;
  created_at: string;
}
export interface Event {
  id: string;
  actor_membership_id: string | null;
  event_type: string;
  details: Record<string, unknown>;
  created_at: string;
}
export interface Person {
  membership_id: string;
  display_name: string;
}
export interface Attachment {
  id: string;
  filename: string;
  media_type: string;
  size_bytes: number;
}
export interface FormBody {
  attachment_ids?: string[];
  submission_key: string;
  title: string;
  description: string;
  category: string;
  impact: string;
  priority: string;
}
export type Counts = Record<Status | "total", number>;
export const statuses: Record<Status, string> = {
  pending: "待受理",
  in_progress: "处理中",
  resolved: "已解决",
  closed: "已关闭",
};
export const categories: Record<string, string> = {
  vpn: "VPN",
  network: "网络",
  account: "账号",
  software: "软件",
  hardware: "硬件",
  other: "其他",
};
export const priorities: Record<string, string> = {
  low: "低",
  medium: "中",
  high: "高",
};
export const impacts: Record<string, string> = {
  individual: "个人",
  team: "团队",
  organization: "全组织",
};
export const roleNames: Record<Role, string> = {
  employee: "员工",
  handler: "处理人员",
  admin: "管理员",
};
