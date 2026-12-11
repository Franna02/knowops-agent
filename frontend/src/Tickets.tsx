import { useEffect, useRef, useState, type FormEvent } from "react";
import { api, ApiError } from "./api";
import { UploadAttachments, TicketAttachments } from "./Attachments";
import type {
  Context,
  Counts,
  Event,
  FormBody,
  Person,
  Reply,
  Scope,
  Status,
  Ticket,
  User,
} from "./types";
import { categories, impacts, priorities, statuses } from "./types";
import { actions, length, validLength } from "./policy";
import {
  Badge,
  Empty,
  ErrorBox,
  Icon,
  Loading,
  Modal,
  date,
  errorOf,
  useLoad,
} from "./ui";

export function TicketList({
  context,
  work,
  onCreate,
}: {
  context: Context;
  work: boolean;
  onCreate: () => void;
}) {
  const scope: Scope = work
    ? context.roles.includes("admin")
      ? "visible"
      : "assigned"
    : "mine";
  const [status, setStatus] = useState(""),
    [category, setCategory] = useState(""),
    [query, setQuery] = useState(""),
    [q, setQ] = useState(""),
    [offset, setOffset] = useState(0);
  useEffect(() => {
    setOffset(0);
    setStatus("");
    setCategory("");
    setQuery("");
    setQ("");
  }, [work]);
  const data = useLoad(async () => {
    const params = new URLSearchParams({
      scope,
      offset: String(offset),
      limit: "21",
      ...(status ? { status } : {}),
      ...(category ? { category } : {}),
      ...(q ? { q } : {}),
    });
    return Promise.all([
      api<Ticket[]>("/tickets?" + params),
      api<Counts>("/tickets/summary?scope=" + scope),
    ]);
  }, [scope, status, category, q, offset]);
  const rows = data.data?.[0].slice(0, 20) || [];
  const counts = data.data?.[1];
  return (
    <>
      <div className="page-heading">
        <div>
          <span className="eyebrow">
            SERVICE DESK / {work ? "团队协作" : "个人服务"}
          </span>
          <h1>{work ? "处理工作台" : "我的工单"}</h1>
          <p>
            {work
              ? scope === "visible"
                ? "统筹团队报修，分配任务并跟进处理进度。"
                : "跟进指派给你的工单，让问题及时得到解决。"
              : "记录每一次报修，跟进每一步进展。"}
          </p>
        </div>
        <div className="heading-actions">
          <button
            className="secondary"
            onClick={data.reload}
            disabled={data.loading}
          >
            <Icon name="refresh" />
            刷新
          </button>
          <button className="primary" onClick={onCreate}>
            <Icon name="plus" />
            新建工单
          </button>
        </div>
      </div>
      <div className="stats">
        {(["pending", "in_progress", "resolved", "closed"] as Status[]).map(
          (key, index) => (
            <button
              key={key}
              className={"stat-card " + (status === key ? "selected" : "")}
              onClick={() => {
                setStatus(status === key ? "" : key);
                setOffset(0);
              }}
            >
              <span className={"stat-icon tone-" + index}>
                <Icon name={["clock", "work", "check", "tickets"][index]} />
              </span>
              <span>
                <span className="stat-label">{statuses[key]}</span>
                <strong>{counts?.[key] ?? "—"}</strong>
              </span>
              <span className="stat-arrow">
                <Icon name="chevron" size={15} />
              </span>
            </button>
          ),
        )}
      </div>
      <section className="panel tickets-panel">
        <div className="panel-heading">
          <h2>
            {work ? "工作队列" : "工单记录"}
            <span className="count">{counts?.total ?? "—"}</span>
          </h2>
          <span className="muted">
            {work ? "按权限展示当前组织工单" : "当前组织 · 本人提交"}
          </span>
        </div>
        <div className="filters">
          <div className="tabs">
            <button
              className={!status ? "active" : ""}
              onClick={() => {
                setStatus("");
                setOffset(0);
              }}
            >
              全部工单
            </button>
            {(["pending", "in_progress", "resolved", "closed"] as Status[]).map(
              (key) => (
                <button
                  key={key}
                  className={status === key ? "active" : ""}
                  onClick={() => {
                    setStatus(key);
                    setOffset(0);
                  }}
                >
                  {statuses[key]}
                </button>
              ),
            )}
          </div>
          <div className="filter-inputs">
            <form
              className="search"
              onSubmit={(event) => {
                event.preventDefault();
                setQ(query.trim());
                setOffset(0);
              }}
            >
              <Icon name="search" size={17} />
              <input
                aria-label="搜索编号或标题"
                placeholder="搜索编号或标题…"
                value={query}
                maxLength={80}
                onChange={(e) => setQuery(e.target.value)}
              />
              <button aria-label="执行搜索" type="submit">
                <Icon name="chevron" size={16} />
              </button>
            </form>
            <select
              aria-label="按类别筛选"
              value={category}
              onChange={(e) => {
                setCategory(e.target.value);
                setOffset(0);
              }}
            >
              <option value="">全部类别</option>
              {Object.entries(categories).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </div>
        </div>
        <ErrorBox error={data.error} retry={data.reload} />
        {data.loading ? (
          <Loading />
        ) : (
          !data.error &&
          (!rows.length ? (
            <Empty
              title={
                status || category || q ? "没有符合条件的工单" : "暂无工单"
              }
            >
              <p className="muted">
                {status || category || q
                  ? "试试调整筛选条件，或清除搜索。"
                  : "遇到工作问题？提交报修，让团队帮你解决。"}
              </p>
              <button
                className="secondary"
                onClick={
                  status || category || q
                    ? () => {
                        setStatus("");
                        setCategory("");
                        setQ("");
                        setQuery("");
                        setOffset(0);
                      }
                    : onCreate
                }
              >
                {status || category || q ? "清除筛选" : "创建第一张工单"}
              </button>
            </Empty>
          ) : (
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>工单 / 问题</th>
                    <th>类别</th>
                    <th>状态</th>
                    <th>优先级</th>
                    <th>创建时间</th>
                    <th>
                      <span className="sr-only">查看</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((ticket) => (
                    <tr key={ticket.id}>
                      <td>
                        <a
                          className="ticket-link"
                          href={"#/tickets/" + ticket.id}
                        >
                          <span className="ticket-number">{ticket.number}</span>
                          <strong>{ticket.title}</strong>
                        </a>
                      </td>
                      <td>
                        <span className="category-tag">
                          {categories[ticket.category]}
                        </span>
                      </td>
                      <td>
                        <Badge status={ticket.status} />
                      </td>
                      <td>
                        <span className={"priority " + ticket.priority}>
                          <i />
                          {priorities[ticket.priority]}
                        </span>
                      </td>
                      <td className="muted nowrap">
                        {date(ticket.created_at)}
                      </td>
                      <td>
                        <a
                          href={"#/tickets/" + ticket.id}
                          className="row-arrow"
                          aria-label={"查看 " + ticket.number}
                        >
                          <Icon name="chevron" size={17} />
                        </a>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ))
        )}
        <div className="pagination">
          <span>
            每页 20 条{rows.length ? ` · 本页 ${rows.length} 条` : ""}
          </span>
          <div>
            <button
              className="secondary small"
              disabled={offset === 0 || data.loading}
              onClick={() => setOffset(Math.max(0, offset - 20))}
            >
              上一页
            </button>
            <span>第 {Math.floor(offset / 20) + 1} 页</span>
            <button
              className="secondary small"
              disabled={data.loading || !data.data || data.data[0].length <= 20}
              onClick={() => setOffset(offset + 20)}
            >
              下一页
            </button>
          </div>
        </div>
      </section>
      <div className="page-tip">
        <Icon name="shield" size={15} />
        <span>
          工单详情、回复与处理记录，仅向提交人、指定处理人员和本组织管理员开放。
        </span>
      </div>
    </>
  );
}

type BusyProps = { busy: boolean; setBusy: (busy: boolean) => void };
export function CreateTicket({
  user,
  context,
  onClose,
  onCreated,
  busy,
  setBusy,
}: {
  user: User;
  context: Context;
  onClose: () => void;
  onCreated: (ticket: Ticket) => void;
} & BusyProps) {
  const storageKey = `knowops.pending.${user.id}.${context.organization_id}`;
  const [attachmentsValid, setAttachmentsValid] = useState(true);
  const [pending, setPending] = useState<FormBody | null>(() => {
    try {
      return JSON.parse(sessionStorage.getItem(storageKey) || "null");
    } catch {
      return null;
    }
  });
  const [form, setForm] = useState<FormBody>(
    pending || {
      submission_key: crypto.randomUUID(),
      title: "",
      description: "",
      category: "vpn",
      impact: "individual",
      priority: "medium",
    },
  );
  const [error, setError] = useState<unknown>(null),
    [fields, setFields] = useState<Record<string, string>>({});
  const alive = useRef(true);
  useEffect(
    () => () => {
      alive.current = false;
    },
    [],
  );
  const update = (key: keyof FormBody, value: string) =>
    setForm((valueOf) => ({ ...valueOf, [key]: value }));
  function complete(ticket: Ticket) {
    sessionStorage.removeItem(storageKey);
    if (alive.current) onCreated(ticket);
  }
  async function submit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setFields({});
    if (!attachmentsValid) {
      setError(new Error("请先处理失败的附件上传。"));
      return;
    }
    const body = pending || {
      ...form,
      title: form.title.trim(),
      description: form.description.trim(),
    };
    if (
      !validLength(body.title, 5, 80) ||
      !validLength(body.description, 20, 2000)
    ) {
      setFields({
        title: !validLength(body.title, 5, 80) ? "标题需为 5～80 字" : "",
        description: !validLength(body.description, 20, 2000)
          ? "描述需为 20～2000 字"
          : "",
      });
      return;
    }
    setBusy(true);
    sessionStorage.setItem(storageKey, JSON.stringify(body));
    setPending(body);
    try {
      complete(await api<Ticket>("/tickets", "POST", body));
    } catch (error) {
      if (alive.current) {
        setError(error);
        setFields(errorOf(error).fields);
        if (
          [404, 422].includes(errorOf(error).status) ||
          (errorOf(error).status === 409 &&
            !errorOf(error).message.includes("提交标识"))
        ) {
          sessionStorage.removeItem(storageKey);
          setPending(null);
        }
      }
    } finally {
      setBusy(false);
    }
  }
  async function recover() {
    if (!pending) return;
    setBusy(true);
    setError(null);
    try {
      complete(
        await api<Ticket>("/tickets/submissions/" + pending.submission_key),
      );
    } catch (error) {
      setError(
        errorOf(error).status === 404
          ? new Error("暂未查询到提交结果。可使用下方按钮按原内容安全重试。")
          : error,
      );
    } finally {
      setBusy(false);
    }
  }
  return (
    <Modal title="新建工单" onClose={onClose} busy={busy}>
      <form onSubmit={submit}>
        <div className="modal-body">
          <p className="muted">清楚描述你遇到的问题，帮助团队更快定位。</p>
          <ErrorBox error={error} />
          {pending && (
            <div className="info">
              已保留本次提交内容与标识。为防止重复报修，请查询结果或按原内容重试。
              <button
                type="button"
                className="text-button"
                disabled={busy}
                onClick={() => void recover()}
              >
                查询提交结果
              </button>
            </div>
          )}
          <fieldset disabled={busy || !!pending}>
            <label>
              问题标题 <span className="required">*</span>
              <input
                value={form.title}
                maxLength={160}
                required
                placeholder="例如：VPN 无法连接企业内网"
                onChange={(e) => update("title", e.target.value)}
              />
              <span className="field-hint">
                {fields.title || `${length(form.title)} / 80 字，至少 5 字`}
              </span>
            </label>
            <label>
              问题描述 <span className="required">*</span>
              <textarea
                rows={5}
                required
                value={form.description}
                placeholder="什么时候开始？具体表现是什么？已经尝试过哪些方法？"
                onChange={(e) => update("description", e.target.value)}
              />
              <span className="field-hint">
                {fields.description ||
                  `${length(form.description)} / 2000 字，至少 20 字`}
              </span>
            </label>
            <div className="form-grid">
              <label>
                问题类别
                <SelectOptions
                  value={form.category}
                  values={categories}
                  onChange={(value) => update("category", value)}
                />
              </label>
              <label>
                影响范围
                <SelectOptions
                  value={form.impact}
                  values={impacts}
                  onChange={(value) => update("impact", value)}
                />
              </label>
            </div>
            <label>
              优先级
              <SelectOptions
                value={form.priority}
                values={priorities}
                onChange={(value) => update("priority", value)}
              />
            </label>
            <UploadAttachments
              ids={form.attachment_ids || []}
              onChange={(ids) =>
                setForm((value) => ({ ...value, attachment_ids: ids }))
              }
              disabled={!!pending}
              busy={busy}
              setBusy={setBusy}
              onValidityChange={setAttachmentsValid}
            />
          </fieldset>
          <div className="form-note">
            <Icon name="shield" size={16} />
            提交即确认上述内容，将发送给当前组织的服务团队。
          </div>
        </div>
        <div className="modal-actions">
          <button
            className="secondary"
            type="button"
            disabled={busy}
            onClick={onClose}
          >
            暂不提交
          </button>
          <button className="primary" disabled={busy || !attachmentsValid}>
            {busy ? "正在提交…" : pending ? "按原内容重试" : "确认并提交"}
            <Icon name="send" size={16} />
          </button>
        </div>
      </form>
    </Modal>
  );
}
function SelectOptions({
  value,
  values,
  onChange,
}: {
  value: string;
  values: Record<string, string>;
  onChange: (value: string) => void;
}) {
  return (
    <select value={value} onChange={(e) => onChange(e.target.value)}>
      {Object.entries(values).map(([value, label]) => (
        <option value={value} key={value}>
          {label}
        </option>
      ))}
    </select>
  );
}

export function TicketDetail({
  id,
  context,
  busy,
  setBusy,
}: { id: string; context: Context } & BusyProps) {
  const data = useLoad(async () => {
    const [ticket, people] = await Promise.all([
      api<Ticket>("/tickets/" + id),
      api<Person[]>("/tickets/" + id + "/participants"),
    ]);
    return { ticket, people };
  }, [id]);
  const [revision, setRevision] = useState(0),
    [tab, setTab] = useState<"comments" | "events">("comments");
  const [offset, setOffset] = useState(0);
  const history = useLoad<Reply[] | Event[]>(
    () =>
      tab === "comments"
        ? api<Reply[]>(`/tickets/${id}/comments?offset=${offset}&limit=50`)
        : api<Event[]>(`/tickets/${id}/events?offset=${offset}&limit=50`),
    [id, revision, tab, offset],
  );
  const [reply, setReply] = useState(""),
    [error, setError] = useState<unknown>(null),
    [success, setSuccess] = useState(""),
    [command, setCommand] = useState<string | null>(null),
    [stale, setStale] = useState(false);
  const [handlers, setHandlers] = useState<Person[]>([]);
  const alive = useRef(true);
  useEffect(
    () => () => {
      alive.current = false;
    },
    [],
  );
  const ticket = data.data?.ticket;
  const permissions = ticket ? actions(ticket, context) : null;
  function person(mid: string | null) {
    return (
      data.data?.people.find((p) => p.membership_id === mid)?.display_name ||
      (mid === null ? "未分配" : "组织成员")
    );
  }
  async function execute(
    action: string,
    body: Record<string, unknown> = {},
    closeModal = true,
  ) {
    if (!ticket || busy) return;
    setBusy(true);
    setError(null);
    setSuccess("");
    try {
      await api(
        `/tickets/${id}/` + action,
        action === "classification" ? "PATCH" : "POST",
        { expected_version: ticket.version, ...body },
      );
      if (!alive.current) return;
      if (action === "comments") setReply("");
      if (closeModal) setCommand(null);
      setStale(false);
      setSuccess("已保存，处理记录已更新。");
      data.reload();
      setRevision((x) => x + 1);
    } catch (error) {
      if (alive.current) {
        setError(error);
        if ([409, 403].includes(errorOf(error).status)) {
          setStale(true);
          data.reload();
          setRevision((x) => x + 1);
        }
      }
    } finally {
      setBusy(false);
    }
  }
  async function open(action: string) {
    setError(null);
    setSuccess("");
    if (action === "assign") {
      setBusy(true);
      try {
        setHandlers(await api<Person[]>("/ticket-handlers"));
        setCommand(action);
      } catch (error) {
        setError(error);
      } finally {
        setBusy(false);
      }
    } else setCommand(action);
  }
  if (!ticket)
    return (
      <>
        <a className="back-link" href="#/tickets">
          <Icon name="arrow" size={16} />
          返回工单列表
        </a>
        <section className="panel page-error">
          {data.loading ? (
            <Loading />
          ) : (
            <>
              <ErrorBox error={data.error} retry={data.reload} />
              <p className="muted">请确认当前组织和访问权限。</p>
            </>
          )}
        </section>
      </>
    );
  return (
    <>
      <a className="back-link" href="#/tickets">
        <Icon name="arrow" size={16} />
        返回我的工单
      </a>
      <div className="detail-heading">
        <div>
          <div className="detail-kicker">
            <span className="ticket-number">{ticket.number}</span>
            <Badge status={ticket.status} />
          </div>
          <h1>{ticket.title}</h1>
          <p className="muted">
            {person(ticket.submitted_by_membership_id)} 提交于{" "}
            {date(ticket.created_at)}
          </p>
        </div>
        <button
          className="secondary"
          disabled={busy || data.loading}
          onClick={() => {
            data.reload();
            setRevision((x) => x + 1);
          }}
        >
          <Icon name="refresh" />
          刷新
        </button>
      </div>
      <ErrorBox error={error} />
      {stale && (
        <div className="info">
          最新状态已重新加载，输入内容已保留。请检查后再决定是否提交。
        </div>
      )}
      {success && (
        <div className="success" role="status">
          <Icon name="check" size={16} />
          {success}
        </div>
      )}
      <div className="detail-grid">
        <div className="detail-content">
          <section className="panel">
            <div className="panel-heading">
              <h2>问题描述</h2>
              <span className="muted">
                {ticket.source === "form" ? "表单报修" : "确认草稿"}
              </span>
            </div>
            <div className="description prose">{ticket.description}</div>
            <TicketAttachments ticketId={ticket.id} />
            {ticket.resolution && (
              <div className="resolution">
                <strong>
                  <Icon name="check" size={16} />
                  {ticket.status === "in_progress"
                    ? "上次处理结果"
                    : "处理结果"}
                </strong>
                <p>{ticket.resolution}</p>
              </div>
            )}
          </section>
          <section className="panel">
            <div className="tabs history-tabs">
              <button
                className={tab === "comments" ? "active" : ""}
                onClick={() => {
                  setTab("comments");
                  setOffset(0);
                }}
              >
                沟通回复
              </button>
              <button
                className={tab === "events" ? "active" : ""}
                onClick={() => {
                  setTab("events");
                  setOffset(0);
                }}
              >
                处理时间线
              </button>
            </div>
            <ErrorBox error={history.error} retry={history.reload} />
            {history.loading ? (
              <Loading />
            ) : (
              <div className="history-content">
                {!history.data?.length ? (
                  <p className="muted">
                    {tab === "comments"
                      ? "还没有回复，协作从这里开始。"
                      : "暂无处理记录。"}
                  </p>
                ) : tab === "comments" ? (
                  (history.data as Reply[]).map((row) => (
                    <article className="reply" key={row.id}>
                      <span className="avatar">
                        {person(row.author_membership_id).slice(0, 1)}
                      </span>
                      <div>
                        <div className="reply-meta">
                          <strong>{person(row.author_membership_id)}</strong>
                          <time>{date(row.created_at)}</time>
                        </div>
                        <p>{row.content}</p>
                      </div>
                    </article>
                  ))
                ) : (
                  (history.data as Event[]).map((row) => (
                    <article className="timeline" key={row.id}>
                      <i />
                      <div>
                        <strong>
                          {eventNames[row.event_type] || "工单记录"}
                        </strong>
                        <span className="muted">
                          {person(row.actor_membership_id)} ·{" "}
                          {date(row.created_at)}
                        </span>
                        {typeof row.details.reason === "string" && (
                          <p>{row.details.reason}</p>
                        )}
                        {typeof row.details.resolution === "string" && (
                          <p>{row.details.resolution}</p>
                        )}
                        {row.event_type === "reassigned" && (
                          <p>
                            转交给{" "}
                            {person(
                              String(row.details.assigned_to_membership_id),
                            )}
                          </p>
                        )}
                      </div>
                    </article>
                  ))
                )}
              </div>
            )}
            {(offset > 0 || (history.data?.length || 0) >= 50) && (
              <div className="pagination">
                <button
                  className="secondary small"
                  disabled={!offset || history.loading}
                  onClick={() => setOffset(Math.max(0, offset - 50))}
                >
                  上一页
                </button>
                <span>第 {offset / 50 + 1} 页</span>
                <button
                  className="secondary small"
                  disabled={history.loading || (history.data?.length || 0) < 50}
                  onClick={() => setOffset(offset + 50)}
                >
                  下一页
                </button>
              </div>
            )}
            {permissions?.reply ? (
              <form
                className="reply-form"
                onSubmit={(event) => {
                  event.preventDefault();
                  if (validLength(reply, 1, 2000))
                    void execute("comments", { content: reply.trim() }, false);
                }}
              >
                <label htmlFor="reply">补充回复</label>
                <textarea
                  id="reply"
                  rows={3}
                  value={reply}
                  placeholder="补充问题细节或处理进展…"
                  onChange={(e) => setReply(e.target.value)}
                  disabled={busy}
                />
                <div>
                  <span className="field-hint">{length(reply)} / 2000 字</span>
                  <button
                    className="primary small"
                    disabled={
                      busy || !validLength(reply, 1, 2000) || data.loading
                    }
                  >
                    <Icon name="send" size={15} />
                    发送回复
                  </button>
                </div>
              </form>
            ) : (
              <div className="closed-note">
                <Icon name="shield" size={16} />
                该工单已关闭，所有记录保留为只读。
              </div>
            )}
          </section>
        </div>
        <aside className="detail-aside">
          <section className="panel">
            <div className="panel-heading">
              <h2>工单信息</h2>
            </div>
            <dl className="info-list">
              <div>
                <dt>当前状态</dt>
                <dd>
                  <Badge status={ticket.status} />
                </dd>
              </div>
              <div>
                <dt>问题类别</dt>
                <dd>{categories[ticket.category]}</dd>
              </div>
              <div>
                <dt>优先级</dt>
                <dd>
                  <span className={"priority " + ticket.priority}>
                    <i />
                    {priorities[ticket.priority]}
                  </span>
                </dd>
              </div>
              <div>
                <dt>影响范围</dt>
                <dd>{impacts[ticket.impact]}</dd>
              </div>
              <div>
                <dt>处理人员</dt>
                <dd>{person(ticket.assigned_to_membership_id)}</dd>
              </div>
              {ticket.resolved_at && (
                <div>
                  <dt>解决时间</dt>
                  <dd>{date(ticket.resolved_at)}</dd>
                </div>
              )}
              {ticket.closed_at && (
                <div>
                  <dt>关闭时间</dt>
                  <dd>{date(ticket.closed_at)}</dd>
                </div>
              )}
            </dl>
          </section>
          <section className="panel action-panel">
            <h2>下一步操作</h2>
            {permissions?.start && (
              <button
                className="primary full"
                disabled={busy || data.loading}
                onClick={() => void open("start")}
              >
                <Icon name="work" />
                开始处理
              </button>
            )}
            {permissions?.resolve && (
              <button
                className="primary full"
                disabled={busy || data.loading}
                onClick={() => void open("resolve")}
              >
                <Icon name="check" />
                标记已解决
              </button>
            )}
            {permissions?.close && (
              <button
                className="primary full"
                disabled={busy || data.loading}
                onClick={() => void open("close")}
              >
                <Icon name="check" />
                确认关闭
              </button>
            )}
            {permissions?.reopen && (
              <button
                className="secondary full"
                disabled={busy || data.loading}
                onClick={() => void open("reopen")}
              >
                仍未解决
              </button>
            )}
            {permissions?.assign && (
              <button
                className="secondary full"
                disabled={busy || data.loading}
                onClick={() => void open("assign")}
              >
                {ticket.assigned_to_membership_id
                  ? "重新分配处理人"
                  : "分配处理人"}
              </button>
            )}
            {permissions?.classify && (
              <button
                className="text-button full"
                disabled={busy || data.loading}
                onClick={() => void open("classification")}
              >
                调整类别与优先级
              </button>
            )}
            <p className="muted">
              {ticket.status === "closed"
                ? "问题已确认解决，感谢你的协作。"
                : ticket.status === "pending" &&
                    !ticket.assigned_to_membership_id
                  ? "等待管理员分配处理人员。"
                  : ticket.status === "resolved"
                    ? "等待提交人验证结果并确认关闭。"
                    : "每一次操作，都会保存在处理记录中。"}
            </p>
          </section>
        </aside>
      </div>
      {command && (
        <ActionModal
          action={command}
          ticket={ticket}
          handlers={handlers}
          busy={busy}
          error={error}
          onClose={() => {
            setCommand(null);
            setError(null);
          }}
          onSubmit={(body) => void execute(command, body)}
        />
      )}
    </>
  );
}
const eventNames: Record<string, string> = {
  created: "创建工单",
  assigned: "分配处理人",
  reassigned: "转交处理人",
  start: "开始处理",
  commented: "补充回复",
  resolve: "标记已解决",
  close: "提交人确认关闭",
  reopen: "提交人反馈未解决",
  classified: "调整类别与优先级",
};
function ActionModal({
  action,
  ticket,
  handlers,
  busy,
  error,
  onClose,
  onSubmit,
}: {
  action: string;
  ticket: Ticket;
  handlers: Person[];
  error: unknown;
  onClose: () => void;
  onSubmit: (body: Record<string, unknown>) => void;
} & Pick<BusyProps, "busy">) {
  const [text, setText] = useState(""),
    [assignee, setAssignee] = useState(""),
    [category, setCategory] = useState(ticket.category),
    [priority, setPriority] = useState(ticket.priority);
  const title = (
    {
      assign: ticket.assigned_to_membership_id
        ? "重新分配处理人"
        : "分配处理人",
      start: "开始处理工单",
      resolve: "标记已解决",
      close: "确认问题已解决",
      reopen: "反馈仍未解决",
      classification: "调整类别与优先级",
    } as Record<string, string>
  )[action];
  const reasonNeeded =
    action === "reopen" ||
    (action === "assign" && !!ticket.assigned_to_membership_id);
  const valid =
    action === "resolve"
      ? validLength(text, 10, 2000)
      : reasonNeeded
        ? validLength(text, 5, 500)
        : true;
  function submit(event: FormEvent) {
    event.preventDefault();
    if (!valid) return;
    onSubmit(
      action === "assign"
        ? {
            assigned_to_membership_id: assignee,
            ...(reasonNeeded ? { reason: text.trim() } : {}),
          }
        : action === "resolve"
          ? { resolution: text.trim() }
          : action === "reopen"
            ? { reason: text.trim() }
            : action === "classification"
              ? { category, priority }
              : {},
    );
  }
  return (
    <Modal title={title} busy={busy} onClose={onClose}>
      <form onSubmit={submit}>
        <div className="modal-body">
          <ErrorBox error={error} />
          {action === "assign" && (
            <label>
              处理人员
              <select
                required
                value={assignee}
                disabled={busy}
                onChange={(e) => setAssignee(e.target.value)}
              >
                <option value="">选择本组织的处理人员</option>
                {handlers
                  .filter(
                    (p) => p.membership_id !== ticket.assigned_to_membership_id,
                  )
                  .map((p) => (
                    <option key={p.membership_id} value={p.membership_id}>
                      {p.display_name}
                    </option>
                  ))}
              </select>
              {!handlers.length && (
                <span className="field-hint">
                  暂无可分配的有效处理人员，请联系组织管理员。
                </span>
              )}
            </label>
          )}
          {(reasonNeeded || action === "resolve") && (
            <label>
              {action === "resolve"
                ? "处理结果"
                : action === "reopen"
                  ? "未解决原因"
                  : "重新分配原因"}
              <textarea
                autoFocus
                required
                rows={5}
                value={text}
                disabled={busy}
                onChange={(e) => setText(e.target.value)}
                placeholder={
                  action === "resolve"
                    ? "说明采取了哪些措施，以及如何验证问题已解决。"
                    : "请说明具体原因。"
                }
              />
              <span className="field-hint">
                {length(text)} /{" "}
                {action === "resolve"
                  ? "2000 字，至少 10 字"
                  : "500 字，至少 5 字"}
              </span>
            </label>
          )}
          {action === "classification" && (
            <>
              <label>
                问题类别
                <SelectOptions
                  value={category}
                  values={categories}
                  onChange={setCategory}
                />
              </label>
              <label>
                优先级
                <SelectOptions
                  value={priority}
                  values={priorities}
                  onChange={setPriority}
                />
              </label>
            </>
          )}
          {action === "start" && (
            <p>
              开始后，工单将进入“处理中”。请及时跟进并通过回复记录处理进展。
            </p>
          )}
          {action === "close" && (
            <div className="info">
              请确认问题已经解决。关闭后工单将保留为只读，不能再回复或重新打开。
            </div>
          )}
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
          <button
            className="primary"
            disabled={busy || !valid || (action === "assign" && !assignee)}
          >
            {busy ? "正在保存…" : "确认" + (action === "close" ? "关闭" : "")}
          </button>
        </div>
      </form>
    </Modal>
  );
}
