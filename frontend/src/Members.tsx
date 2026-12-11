import { useState, type FormEvent } from "react";
import { api, session } from "./api";
import type { Context, Role, User } from "./types";
import { roleNames } from "./types";
import {
  ErrorBox,
  Icon,
  Loading,
  Modal,
  Empty,
  useLoad,
  date,
  errorOf,
} from "./ui";

interface Member {
  id: string;
  email: string;
  display_name: string;
  roles: Role[];
  is_active: boolean;
  membership_active: boolean;
  user_is_active: boolean;
  version: number;
}
interface Invitation {
  id: string;
  email: string;
  roles: Role[];
  expires_at: string;
  status: "pending" | "accepted" | "expired" | "revoked";
}
const invitationStates = {
  pending: "待接受",
  accepted: "已加入",
  expired: "已过期",
  revoked: "已撤销",
};
const roleDescriptions = {
  employee: "提交报修并跟进本人工单",
  handler: "处理被指派的工单",
  admin: "管理本组织成员、知识库和工单",
};

function RolePicker({
  roles,
  setRoles,
  disabled,
}: {
  roles: Role[];
  setRoles: (roles: Role[]) => void;
  disabled: boolean;
}) {
  return (
    <fieldset className="role-picker" disabled={disabled}>
      <legend>组织角色（至少选择一项）</legend>
      {(Object.keys(roleNames) as Role[]).map((role) => (
        <label key={role}>
          <input
            type="checkbox"
            checked={roles.includes(role)}
            onChange={(e) =>
              setRoles(
                e.target.checked
                  ? ([...roles, role].sort() as Role[])
                  : roles.filter((value) => value !== role),
              )
            }
          />
          <span>
            <strong>{roleNames[role]}</strong>
            <small>{roleDescriptions[role]}</small>
          </span>
        </label>
      ))}
    </fieldset>
  );
}

export function Members({
  context,
  busy,
  setBusy,
  onSelfChanged,
}: {
  context: Context;
  busy: boolean;
  setBusy: (value: boolean) => void;
  onSelfChanged: () => Promise<void>;
}) {
  const [tab, setTab] = useState<"members" | "invites">("members"),
    [offset, setOffset] = useState(0),
    [search, setSearch] = useState(""),
    [q, setQ] = useState("");
  const data = useLoad(
    () =>
      Promise.all([
        api<Member[]>(
          `/members?limit=21&offset=${tab === "members" ? offset : 0}&q=${encodeURIComponent(q)}`,
        ),
        api<Invitation[]>(
          `/member-invitations?limit=21&offset=${tab === "invites" ? offset : 0}`,
        ),
      ]),
    [tab, offset, q],
  );
  const [editing, setEditing] = useState<Member | null>(null),
    [invite, setInvite] = useState(false),
    [link, setLink] = useState(""),
    [revoke, setRevoke] = useState<Invitation | null>(null),
    [error, setError] = useState<unknown>(null),
    [success, setSuccess] = useState("");
  async function save(member: Member, roles: Role[], active: boolean) {
    setBusy(true);
    setError(null);
    setSuccess("");
    try {
      await api(`/members/${member.id}`, "PATCH", {
        expected_version: member.version,
        roles: roles.slice().sort(),
        is_active: active,
      });
      setEditing(null);
      setSuccess("成员设置已保存。");
      data.reload();
      if (member.id === context.membership_id) await onSelfChanged();
    } catch (error) {
      setError(error);
      if (errorOf(error).status === 409) {
        try {
          const rows = await api<Member[]>(
            `/members?q=${encodeURIComponent(member.email)}`,
          );
          const latest = rows.find((row) => row.id === member.id);
          if (latest) setEditing(latest);
        } catch {}
        data.reload();
      }
    } finally {
      setBusy(false);
    }
  }
  async function create(email: string, roles: Role[]) {
    setBusy(true);
    setError(null);
    try {
      const result = await api<{ token: string }>(
        "/member-invitations",
        "POST",
        { email, roles },
      );
      setInvite(false);
      setLink(location.origin + "/#/join/" + result.token);
      data.reload();
    } catch (error) {
      setError(error);
    } finally {
      setBusy(false);
    }
  }
  async function revokeLink() {
    if (!revoke) return;
    setBusy(true);
    setError(null);
    try {
      await api(`/member-invitations/${revoke.id}/revoke`, "POST");
      setRevoke(null);
      setSuccess("邀请已撤销，原链接立即失效。");
      data.reload();
    } catch (error) {
      setError(error);
    } finally {
      setBusy(false);
    }
  }
  const rows = tab === "members" ? data.data?.[0] : data.data?.[1];
  return (
    <>
      <div className="page-heading">
        <div>
          <span className="eyebrow">WORKSPACE / 组织管理</span>
          <h1>成员管理</h1>
          <p>管理组织成员和角色，让协作各司其职。</p>
        </div>
        <button
          className="primary"
          disabled={busy}
          onClick={() => {
            setError(null);
            setInvite(true);
          }}
        >
          <Icon name="plus" />
          邀请成员
        </button>
      </div>
      <ErrorBox error={editing || invite || revoke ? null : error} />
      {success && (
        <div className="success" role="status">
          {success}
        </div>
      )}
      <section className="panel">
        <div className="filters">
          <div className="tabs">
            <button
              className={tab === "members" ? "active" : ""}
              onClick={() => {
                setTab("members");
                setOffset(0);
              }}
            >
              组织成员
            </button>
            <button
              className={tab === "invites" ? "active" : ""}
              onClick={() => {
                setTab("invites");
                setOffset(0);
              }}
            >
              邀请记录
            </button>
          </div>
          {tab === "members" && (
            <form
              className="filter-inputs search"
              onSubmit={(e) => {
                e.preventDefault();
                setQ(search.trim());
                setOffset(0);
              }}
            >
              <Icon name="search" size={17} />
              <input
                aria-label="搜索成员姓名或邮箱"
                placeholder="搜索姓名或邮箱"
                value={search}
                maxLength={80}
                onChange={(e) => setSearch(e.target.value)}
              />
              <button type="submit" aria-label="搜索成员">
                <Icon name="chevron" size={17} />
              </button>
            </form>
          )}
        </div>
        <ErrorBox error={data.error} retry={data.reload} />
        {data.loading ? (
          <Loading />
        ) : !rows?.length ? (
          <Empty title={tab === "members" ? "没有匹配成员" : "暂无邀请记录"}>
            <p className="muted">
              {tab === "members"
                ? "调整搜索条件后再试试。"
                : "创建邀请链接，让同事加入组织。"}
            </p>
          </Empty>
        ) : (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>{tab === "members" ? "成员" : "受邀邮箱"}</th>
                  <th>角色</th>
                  <th>状态</th>
                  <th>{tab === "members" ? "操作" : "到期时间"}</th>
                  {tab === "invites" && <th>操作</th>}
                </tr>
              </thead>
              <tbody>
                {tab === "members"
                  ? (rows as Member[]).slice(0, 20).map((member) => (
                      <tr key={member.id}>
                        <td>
                          <strong>
                            {member.display_name}
                            {member.id === context.membership_id
                              ? "（我）"
                              : ""}
                          </strong>
                          <div className="muted">{member.email}</div>
                        </td>
                        <td>
                          {member.roles
                            .map((role) => roleNames[role])
                            .join("、")}
                        </td>
                        <td>
                          <span
                            className={
                              "badge " +
                              (member.is_active ? "resolved" : "closed")
                            }
                          >
                            {member.is_active
                              ? "正常"
                              : member.user_is_active
                                ? "已停用"
                                : "账号已停用"}
                          </span>
                        </td>
                        <td>
                          <button
                            className="text-button"
                            disabled={busy}
                            onClick={() => {
                              setError(null);
                              setEditing(member);
                            }}
                          >
                            编辑
                          </button>
                        </td>
                      </tr>
                    ))
                  : (rows as Invitation[]).slice(0, 20).map((row) => (
                      <tr key={row.id}>
                        <td>{row.email}</td>
                        <td>
                          {row.roles.map((role) => roleNames[role]).join("、")}
                        </td>
                        <td>{invitationStates[row.status]}</td>
                        <td className="nowrap muted">{date(row.expires_at)}</td>
                        <td>
                          {row.status === "pending" && (
                            <button
                              className="text-button"
                              disabled={busy}
                              onClick={() => {
                                setError(null);
                                setRevoke(row);
                              }}
                            >
                              撤销邀请
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
              </tbody>
            </table>
          </div>
        )}
        <div className="pagination">
          <span>每页 20 条</span>
          <div>
            <button
              className="secondary small"
              disabled={!offset || data.loading}
              onClick={() => setOffset(offset - 20)}
            >
              上一页
            </button>
            <span>第 {offset / 20 + 1} 页</span>
            <button
              className="secondary small"
              disabled={data.loading || (rows?.length || 0) <= 20}
              onClick={() => setOffset(offset + 20)}
            >
              下一页
            </button>
          </div>
        </div>
      </section>
      <p className="page-tip">
        不能停用最后一名有效管理员；处理人员停用或移除处理角色前，须先转交或关闭所有未关闭工单。
      </p>
      {editing && (
        <EditMember
          key={editing.id}
          member={editing}
          busy={busy}
          error={error}
          onClose={() => {
            setEditing(null);
            setError(null);
          }}
          onSave={(roles, active) => void save(editing, roles, active)}
        />
      )}
      {invite && (
        <InviteMember
          busy={busy}
          error={error}
          onClose={() => {
            setInvite(false);
            setError(null);
          }}
          onSave={(email, roles) => void create(email, roles)}
        />
      )}
      {link && <InvitationLink link={link} onClose={() => setLink("")} />}
      {revoke && (
        <Modal title="撤销邀请" busy={busy} onClose={() => setRevoke(null)}>
          <div className="modal-body">
            <ErrorBox error={error} />
            <p>
              撤销后，发给 {revoke.email}{" "}
              的邀请链接将立即失效。若需要，可重新邀请。
            </p>
          </div>
          <div className="modal-actions">
            <button
              className="secondary"
              disabled={busy}
              onClick={() => setRevoke(null)}
            >
              取消
            </button>
            <button
              className="primary"
              disabled={busy}
              onClick={() => void revokeLink()}
            >
              确认撤销
            </button>
          </div>
        </Modal>
      )}
    </>
  );
}
function EditMember({
  member,
  busy,
  error,
  onClose,
  onSave,
}: {
  member: Member;
  busy: boolean;
  error: unknown;
  onClose: () => void;
  onSave: (roles: Role[], active: boolean) => void;
}) {
  const [roles, setRoles] = useState(member.roles),
    [active, setActive] = useState(member.membership_active);
  return (
    <Modal
      title={"编辑成员 · " + member.display_name}
      busy={busy}
      onClose={onClose}
    >
      <form
        onSubmit={(e) => {
          e.preventDefault();
          onSave(roles, active);
        }}
      >
        <div className="modal-body">
          <ErrorBox error={error} />
          <p className="muted">{member.email}</p>
          <RolePicker roles={roles} setRoles={setRoles} disabled={busy} />
          <label className="check-line">
            <input
              type="checkbox"
              checked={active}
              disabled={busy || (!member.user_is_active && !active)}
              onChange={(e) => setActive(e.target.checked)}
            />
            允许该成员访问当前组织
          </label>
          {!active && (
            <div className="info">
              停用仅影响当前组织，相关登录会话将失效；重新启用后需要重新登录。
            </div>
          )}
          {!member.user_is_active && (
            <div className="info">
              该全局账号已停用，组织管理员不能通过这里恢复账号。
            </div>
          )}
        </div>
        <div className="modal-actions">
          <button
            className="secondary"
            type="button"
            disabled={busy}
            onClick={onClose}
          >
            取消
          </button>
          <button className="primary" disabled={busy || !roles.length}>
            {busy ? "正在保存…" : "保存设置"}
          </button>
        </div>
      </form>
    </Modal>
  );
}
function InviteMember({
  busy,
  error,
  onClose,
  onSave,
}: {
  busy: boolean;
  error: unknown;
  onClose: () => void;
  onSave: (email: string, roles: Role[]) => void;
}) {
  const [email, setEmail] = useState(""),
    [roles, setRoles] = useState<Role[]>(["employee"]);
  return (
    <Modal title="邀请成员加入组织" busy={busy} onClose={onClose}>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          onSave(email.trim(), roles);
        }}
      >
        <div className="modal-body">
          <ErrorBox error={error} />
          <label>
            成员邮箱
            <input
              type="email"
              autoComplete="off"
              required
              maxLength={254}
              value={email}
              disabled={busy}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="colleague@company.com"
            />
          </label>
          <RolePicker roles={roles} setRoles={setRoles} disabled={busy} />
          <div className="info">
            将生成一个 48
            小时有效的一次性邀请链接，请自行发送给对应同事。系统不会自动发送邮件。
          </div>
        </div>
        <div className="modal-actions">
          <button
            type="button"
            className="secondary"
            disabled={busy}
            onClick={onClose}
          >
            取消
          </button>
          <button className="primary" disabled={busy || !roles.length}>
            {busy ? "正在创建…" : "生成邀请链接"}
          </button>
        </div>
      </form>
    </Modal>
  );
}
function InvitationLink({
  link,
  onClose,
}: {
  link: string;
  onClose: () => void;
}) {
  const [copied, setCopied] = useState(false),
    [error, setError] = useState<unknown>(null);
  return (
    <Modal title="邀请链接已生成" onClose={onClose}>
      <div className="modal-body">
        <p>
          请将链接发送给受邀同事。链接只在此显示一次，关闭后无法重新查看；可撤销后重新生成。
        </p>
        <label>
          邀请链接
          <input readOnly value={link} onFocus={(e) => e.target.select()} />
        </label>
        <ErrorBox error={error} />
        <button
          className="primary full"
          onClick={() =>
            void navigator.clipboard
              .writeText(link)
              .then(() => setCopied(true))
              .catch(() =>
                setError(new Error("未能访问剪贴板，请选中上方链接手动复制。")),
              )
          }
        >
          {copied ? "已复制" : "复制邀请链接"}
        </button>
      </div>
      <div className="modal-actions">
        <button className="secondary" onClick={onClose}>
          完成
        </button>
      </div>
    </Modal>
  );
}

interface InvitationInfo {
  email: string;
  organization_name: string;
  roles: Role[];
  existing_account: boolean;
  expires_at: string;
}
export function JoinOrganization({
  token,
  user,
  onAccepted,
  onLogout,
}: {
  token: string;
  user: User | null;
  onAccepted: () => Promise<void>;
  onLogout: () => Promise<void>;
}) {
  const data = useLoad(
    () => api<InvitationInfo>("/invitations/inspect", "POST", { token }),
    [token],
  );
  const [name, setName] = useState(""),
    [password, setPassword] = useState(""),
    [confirmation, setConfirmation] = useState(""),
    [busy, setBusy] = useState(false),
    [error, setError] = useState<unknown>(null);
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!data.data) return;
    setBusy(true);
    setError(null);
    try {
      if (data.data.existing_account && !user) {
        const login = await api<{ access_token: string }>(
          "/auth/login",
          "POST",
          { email: data.data.email, password },
        );
        session.set(login.access_token);
      } else if (!data.data.existing_account && password !== confirmation) {
        throw new Error("两次输入的密码不一致。");
      }
      const result = await api<{ access_token: string }>(
        "/invitations/accept",
        "POST",
        {
          token,
          ...(!data.data.existing_account
            ? { display_name: name.trim(), password }
            : {}),
        },
      );
      session.set(result.access_token);
      setPassword("");
      setConfirmation("");
      location.hash = "#/tickets";
      await onAccepted();
    } catch (error) {
      setError(error);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="org-screen">
      <div className="brand">KnowOps · 加入组织</div>
      <div className="org-card">
        {data.loading ? (
          <Loading />
        ) : data.error ? (
          <>
            <ErrorBox error={data.error} />
            <a href="#/tickets">返回工作空间</a>
          </>
        ) : (
          data.data && (
            <form onSubmit={submit}>
              <span className="eyebrow">团队邀请</span>
              <h1>{data.data.organization_name}</h1>
              <p>受邀邮箱：{data.data.email}</p>
              <p>
                加入角色：
                {data.data.roles.map((role) => roleNames[role]).join("、")}
              </p>
              <ErrorBox error={error} />
              {user && user.email !== data.data.email ? (
                <>
                  <div className="info">
                    当前登录的是 {user.email}。请先退出，并使用受邀邮箱登录。
                  </div>
                  <button
                    type="button"
                    className="secondary full"
                    disabled={busy}
                    onClick={() => void onLogout()}
                  >
                    退出当前账号
                  </button>
                </>
              ) : (
                <>
                  {!data.data.existing_account && (
                    <label>
                      你的姓名
                      <input
                        required
                        maxLength={80}
                        value={name}
                        onChange={(e) => setName(e.target.value)}
                        disabled={busy}
                      />
                    </label>
                  )}
                  {(!data.data.existing_account || !user) && (
                    <label>
                      {data.data.existing_account
                        ? "登录密码"
                        : "设置登录密码（至少 10 位）"}
                      <input
                        type="password"
                        required
                        autoComplete={
                          data.data.existing_account
                            ? "current-password"
                            : "new-password"
                        }
                        minLength={data.data.existing_account ? 1 : 10}
                        maxLength={128}
                        value={password}
                        onChange={(e) => setPassword(e.target.value)}
                        disabled={busy}
                      />
                    </label>
                  )}
                  {!data.data.existing_account && (
                    <label>
                      再次输入密码
                      <input
                        type="password"
                        required
                        autoComplete="new-password"
                        minLength={10}
                        maxLength={128}
                        value={confirmation}
                        onChange={(e) => setConfirmation(e.target.value)}
                        disabled={busy}
                      />
                    </label>
                  )}
                  <button className="primary full" disabled={busy}>
                    {busy ? "正在加入…" : "接受邀请并加入"}
                  </button>
                </>
              )}
              <p className="muted">
                邀请有效至 {date(data.data.expires_at)}，仅可使用一次。
              </p>
            </form>
          )
        )}
      </div>
    </div>
  );
}
