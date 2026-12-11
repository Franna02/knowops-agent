import { useState } from "react";
import { api } from "./api";
import { useLoad, ErrorBox, errorOf } from "./ui";
import { UploadAttachments } from "./Attachments";
import { validLength } from "./policy";

type Busy = { busy: boolean; setBusy: (v: boolean) => void };
type Revision = {
  id: string;
  number: number;
  title: string | null;
  description: string | null;
  category: string | null;
  impact: string | null;
  priority: string;
  attachment_ids: string[];
  expires_at: string;
};
type Draft = {
  id: string;
  status: string;
  revision: Revision | null;
  ticket_id: string | null;
  ticket_number: string | null;
};
type Run = {
  id: string;
  status: string;
  error_code: string | null;
  attempt: number;
  conversation_version: number;
};
const failureLabels: Record<string, string> = {
  model_timeout: "模型响应超时",
  model_not_configured: "请检查模型密钥配置",
  model_unavailable: "模型服务暂不可用",
  invalid_model_response: "模型返回格式不符合要求",
  draft_changed: "草稿已由其他操作修改，请恢复后重新整理",
  retrieval_unavailable: "资料不可用或已变化",
};
type Detail = {
  id: string;
  title: string;
  version: number;
  messages: { id: string; role: string; content: string }[];
  runs: Run[];
  drafts: Draft[];
};

function DraftCard({
  draft,
  reload,
  busy,
  setBusy,
}: { draft: Draft; reload: () => void } & Busy) {
  const r = draft.revision!;
  const [fields, setFields] = useState({
    title: r.title || "",
    description: r.description || "",
    category: r.category || "",
    impact: r.impact || "",
    priority: r.priority,
  });
  const [ids, setIds] = useState(r.attachment_ids),
    [valid, setValid] = useState(true),
    [checked, setChecked] = useState(false),
    [error, setError] = useState<unknown>(null);
  const terminal = ["submitted", "cancelled", "expired"].includes(draft.status);
  const dirty =
    Object.entries(fields).some(
      ([k, v]) => v !== (r[k as keyof Revision] || ""),
    ) || JSON.stringify(ids) !== JSON.stringify(r.attachment_ids);
  async function action(kind: string) {
    setBusy(true);
    setError(null);
    try {
      const result = await api<{ ticket_id?: string }>(
        `/agent/drafts/${draft.id}${kind === "save" ? "" : "/" + kind}`,
        kind === "save" ? "PATCH" : "POST",
        kind === "save"
          ? {
              ...Object.fromEntries(
                Object.entries(fields).map(([k, v]) => [k, v.trim() || null]),
              ),
              expected_revision_id: r.id,
              attachment_ids: ids,
            }
          : { revision_id: r.id },
      );
      if (result.ticket_id) location.hash = "#/tickets/" + result.ticket_id;
      reload();
    } catch (e) {
      const failure = errorOf(e);
      if (
        kind === "confirm" &&
        (failure.status === 0 || failure.status >= 500)
      ) {
        setError(new Error("正在核实建单结果，请勿重新创建草稿…"));
        try {
          const found = await api<{ ticket_id: string | null }>(
            `/agent/drafts/${draft.id}/submission`,
          );
          if (found.ticket_id) {
            location.hash = "#/tickets/" + found.ticket_id;
            reload();
          } else
            setError(
              new Error(
                "尚未查询到工单，请按当前版本重试确认；系统会防止重复建单。",
              ),
            );
        } catch {
          setError(
            new Error(
              "暂时无法核实结果，请恢复连接后刷新草稿；不要更换提交标识。",
            ),
          );
        }
      } else setError(e);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="panel agent-draft">
      <h2>报修草稿 · v{r.number}</h2>
      <p>
        状态：
        {
          {
            collecting: "待补充",
            pending_confirmation: "待确认",
            submitted: "已提交",
            cancelled: "已取消",
            expired: "已过期",
          }[draft.status]
        }{" "}
        · 有效期至 {new Date(r.expires_at).toLocaleString()}
      </p>
      <ErrorBox error={error} />
      <div className="agent-fields">
        <label>
          标题
          <input
            aria-invalid={!validLength(fields.title, 5, 80)}
            disabled={busy || terminal}
            maxLength={80}
            value={fields.title}
            onChange={(e) => setFields({ ...fields, title: e.target.value })}
          />
          {!validLength(fields.title, 5, 80) && (
            <small className="field-hint">标题需要 5–80 个字符。</small>
          )}
        </label>
        <label>
          完整问题描述
          <textarea
            aria-invalid={!validLength(fields.description, 20, 2000)}
            disabled={busy || terminal}
            maxLength={2000}
            value={fields.description}
            onChange={(e) =>
              setFields({ ...fields, description: e.target.value })
            }
          />
          {!validLength(fields.description, 20, 2000) && (
            <small className="field-hint">问题描述需要 20–2000 个字符。</small>
          )}
        </label>
        {(
          [
            [
              "category",
              "类别",
              {
                vpn: "VPN",
                network: "网络",
                account: "账号",
                software: "软件",
                hardware: "硬件",
                other: "其他",
              },
            ],
            [
              "impact",
              "影响范围",
              { individual: "个人", team: "团队", organization: "全组织" },
            ],
            ["priority", "优先级", { low: "低", medium: "中", high: "高" }],
          ] as const
        ).map(([key, label, options]) => (
          <label key={key}>
            {label}
            <select
              aria-invalid={!fields[key]}
              disabled={busy || terminal}
              value={fields[key]}
              onChange={(e) => setFields({ ...fields, [key]: e.target.value })}
            >
              <option value="">请选择</option>
              {Object.entries(options).map(([v, t]) => (
                <option key={v} value={v}>
                  {t}
                </option>
              ))}
            </select>
            {!fields[key] && (
              <small className="field-hint">请选择{label}。</small>
            )}
          </label>
        ))}
      </div>
      {!terminal && (
        <>
          <UploadAttachments
            ids={ids}
            onChange={setIds}
            disabled={busy}
            busy={busy}
            setBusy={setBusy}
            onValidityChange={setValid}
          />
          <p className="muted">
            先保存修改，再核对本版本的全部字段和附件。修改会生成新版本，原确认失效。
          </p>
          <label className="check-line">
            <input
              type="checkbox"
              disabled={
                busy || dirty || draft.status !== "pending_confirmation"
              }
              checked={checked}
              onChange={(e) => setChecked(e.target.checked)}
            />
            我确认当前草稿字段与附件，可创建正式工单
          </label>
          <div className="heading-actions">
            <button
              className="secondary"
              disabled={busy || !dirty || !valid}
              onClick={() => action("save")}
            >
              保存新版本
            </button>
            <button
              className="primary"
              disabled={
                busy ||
                dirty ||
                !valid ||
                !checked ||
                draft.status !== "pending_confirmation"
              }
              onClick={() => action("confirm")}
            >
              确认创建工单
            </button>
            <button
              className="secondary"
              disabled={busy}
              onClick={() => action("cancel")}
            >
              取消草稿
            </button>
          </div>
        </>
      )}
      {draft.ticket_id && (
        <a href={"#/tickets/" + draft.ticket_id}>
          查看工单 {draft.ticket_number}
        </a>
      )}
      {terminal && draft.status !== "submitted" && (
        <button
          className="secondary"
          disabled={busy}
          onClick={async () => {
            setBusy(true);
            try {
              const result = await api<{ conversation_id: string }>(
                "/agent/drafts/" + draft.id + "/copy",
                "POST",
                { id: crypto.randomUUID() },
              );
              location.hash = "#/assistant/" + result.conversation_id;
            } catch (e) {
              setError(e);
            } finally {
              setBusy(false);
            }
          }}
        >
          复制为新草稿（需重新上传附件）
        </button>
      )}
    </section>
  );
}

export function RunSummaries() {
  const [offset, setOffset] = useState(0);
  const data = useLoad(
    () =>
      api<
        {
          id: string;
          status: string;
          attempt: number;
          error_code: string | null;
          mode: string;
          created_at: string;
        }[]
      >(`/agent/runs?limit=20&offset=${offset}`),
    [offset],
  );
  return (
    <>
      <div className="page-heading">
        <div>
          <h1>运行摘要</h1>
          <p>仅显示本组织执行状态和错误类别，保护成员私人会话内容。</p>
        </div>
        <button className="secondary" onClick={data.reload}>
          刷新
        </button>
      </div>
      <ErrorBox error={data.error} />
      <section className="panel agent-chat">
        {data.data?.map((r) => (
          <article className="retrieval-hit" key={r.id}>
            <strong>
              {r.mode === "ticket" ? "报修信息整理" : "知识问答"} ·{" "}
              {
                (
                  {
                    queued: "待处理",
                    running: "处理中",
                    waiting_input: "等待补充",
                    waiting_confirmation: "等待确认",
                    succeeded: "完成",
                    failed: "失败",
                    cancelled: "已取消",
                  } as Record<string, string>
                )[r.status]
              }
            </strong>
            <p>
              请求 {r.id} · 尝试 {r.attempt} 次 ·{" "}
              {new Date(r.created_at).toLocaleString()}
            </p>
            {r.error_code && (
              <p>{failureLabels[r.error_code] || "处理未完成"}</p>
            )}
          </article>
        ))}
        {!data.data?.length && <p>暂无执行记录</p>}
        <button
          className="secondary"
          disabled={!offset}
          onClick={() => setOffset(offset - 20)}
        >
          上一页
        </button>{" "}
        <button
          className="secondary"
          disabled={(data.data?.length || 0) < 20}
          onClick={() => setOffset(offset + 20)}
        >
          下一页
        </button>
      </section>
    </>
  );
}

export function Assistant({ id, busy, setBusy }: { id?: string } & Busy) {
  const list = useLoad(
    () => api<{ id: string; title: string }[]>("/agent/conversations"),
    [],
  );
  const detail = useLoad(
    () =>
      id ? api<Detail>("/agent/conversations/" + id) : Promise.resolve(null),
    [id],
  );
  const [text, setText] = useState(""),
    [mode, setMode] = useState("answer"),
    [error, setError] = useState<unknown>(null),
    [citations, setCitations] = useState<
      | {
          title: string;
          content: string;
          version: number;
          source_number: number;
          page: number | null;
          section: string | null;
        }[]
      | null
    >(null);
  const pendingKey = "knowops.chat.pending." + id;
  const [pending, setPending] = useState<null | {
    request_id: string;
    expected_version: number;
    content: string;
    mode: string;
  }>(() => {
    try {
      return JSON.parse(sessionStorage.getItem(pendingKey) || "null");
    } catch {
      return null;
    }
  });
  async function newChat() {
    setBusy(true);
    setError(null);
    try {
      const result = await api<{ id: string }>("/agent/conversations", "POST", {
        id: crypto.randomUUID(),
        title: "咨询与报修",
      });
      location.hash = "#/assistant/" + result.id;
      list.reload();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  async function send() {
    if (!id || !detail.data) return;
    const payload = pending || {
      request_id: crypto.randomUUID(),
      expected_version: detail.data.version,
      content: text.trim(),
      mode,
    };
    setPending(payload);
    sessionStorage.setItem(pendingKey, JSON.stringify(payload));
    setBusy(true);
    setError(null);
    try {
      await api(
        "/agent/conversations/" + id + "/messages",
        "POST",
        payload,
        "json",
        110000,
      );
      setPending(null);
      sessionStorage.removeItem(pendingKey);
      setText("");
      detail.reload();
    } catch (e) {
      setError(e);
      const failure = errorOf(e);
      if (
        failure.status === 422 ||
        (failure.status === 409 &&
          ["会话已更新，请刷新后发送", "请先恢复或等待当前处理完成"].includes(
            failure.message,
          ))
      ) {
        setPending(null);
        sessionStorage.removeItem(pendingKey);
        setText(payload.content);
      }
      detail.reload();
    } finally {
      setBusy(false);
    }
  }
  async function recover(run: Run) {
    setBusy(true);
    setError(null);
    try {
      await api(
        "/agent/runs/" + run.id + "/resume",
        "POST",
        {},
        "json",
        110000,
      );
      detail.reload();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  async function refresh() {
    detail.reload();
    if (pending && detail.data?.runs.some((r) => r.id === pending.request_id)) {
      sessionStorage.removeItem(pendingKey);
      setPending(null);
    }
  }
  return (
    <>
      <div className="page-heading">
        <div>
          <span className="eyebrow">ASSISTANT / 咨询与报修</span>
          <h1>服务助手</h1>
          <p>
            会话仅本人可见。生成内容时，问题与相关资料会发送至已配置的模型服务。
          </p>
        </div>
        <button className="primary" disabled={busy} onClick={newChat}>
          新建会话
        </button>
      </div>
      <ErrorBox error={error || detail.error || list.error} />
      <div className="agent-layout">
        <aside className="panel agent-history">
          <h2>我的会话</h2>
          {list.data?.map((c) => (
            <a key={c.id} href={"#/assistant/" + c.id}>
              {c.title} · {c.id.slice(0, 6)}
            </a>
          ))}
        </aside>
        <div>
          {detail.data ? (
            <>
              <section className="panel agent-chat">
                <div className="panel-heading">
                  <h2>{detail.data.title}</h2>
                  <button
                    className="secondary"
                    disabled={busy}
                    onClick={refresh}
                  >
                    刷新与找回状态
                  </button>
                </div>
                {detail.data.messages.map((m) => (
                  <article key={m.id} className={"agent-message " + m.role}>
                    <strong>{m.role === "user" ? "我" : "服务助手"}</strong>
                    <p>{m.content}</p>
                    {m.role === "assistant" && mode === "answer" && (
                      <button
                        className="text-button"
                        disabled={busy || !!pending}
                        onClick={() => {
                          setMode("ticket");
                          setText(
                            "请根据本会话中的问题整理报修草稿，缺失信息请继续询问。",
                          );
                        }}
                      >
                        问题未解决，转为报修
                      </button>
                    )}
                    {m.role === "assistant" && (
                      <button
                        className="text-button"
                        disabled={busy}
                        onClick={async () => {
                          try {
                            setCitations(
                              await api(
                                "/agent/messages/" + m.id + "/citations",
                              ),
                            );
                          } catch (e) {
                            setError(e);
                          }
                        }}
                      >
                        查看当前可访问的引用
                      </button>
                    )}
                  </article>
                ))}
                {detail.data.runs
                  .filter((r) =>
                    ["queued", "running", "failed"].includes(r.status),
                  )
                  .map((r) => (
                    <div className="info" key={r.id}>
                      执行状态：
                      {r.status === "failed"
                        ? "处理失败，可重试"
                        : r.status === "queued"
                          ? "待处理"
                          : "处理中或等待中断恢复"}{" "}
                      · 尝试 {r.attempt} 次{" "}
                      {r.error_code && (
                        <span>
                          （
                          {failureLabels[r.error_code] || "处理未完成，请重试"}
                          ）
                        </span>
                      )}
                      <button
                        className="text-button"
                        disabled={
                          busy ||
                          r.conversation_version !== detail.data?.version
                        }
                        onClick={() => recover(r)}
                      >
                        重试 / 恢复
                      </button>
                    </div>
                  ))}
                <label>
                  处理方式
                  <select
                    disabled={busy || !!pending}
                    value={mode}
                    onChange={(e) => setMode(e.target.value)}
                  >
                    <option value="answer">知识问答</option>
                    <option value="ticket">报修信息整理</option>
                  </select>
                </label>
                <textarea
                  aria-label="发送给服务助手"
                  maxLength={mode === "answer" ? 300 : 2000}
                  disabled={busy || !!pending}
                  value={pending?.content || text}
                  onChange={(e) => setText(e.target.value)}
                  placeholder="描述你的问题，或选择报修信息整理后补充故障详情…"
                />
                <button
                  className="primary"
                  disabled={busy || (!pending && !text.trim())}
                  onClick={send}
                >
                  {busy
                    ? "正在处理…"
                    : pending
                      ? "按原请求找回 / 重试"
                      : "发送"}
                </button>
                {pending && (
                  <p>发送结果尚未确认，保留原请求标识；可按原请求找回结果。</p>
                )}
              </section>
              {citations && (
                <section className="panel agent-chat">
                  <h2>当前可访问的来源</h2>
                  {citations.length ? (
                    citations.map((c, i) => (
                      <article key={i}>
                        <strong>
                          [{c.source_number}] {c.title} · v{c.version}
                        </strong>
                        {(c.page || c.section) && (
                          <p className="muted">
                            {c.page ? `第 ${c.page} 页` : ""}
                            {c.page && c.section ? " · " : ""}
                            {c.section || ""}
                          </p>
                        )}
                        <p>{c.content}</p>
                      </article>
                    ))
                  ) : (
                    <p>暂无可访问的引用，资料可能已更新、移除或授权改变。</p>
                  )}
                </section>
              )}
              {detail.data.drafts.map(
                (d) =>
                  d.revision && (
                    <DraftCard
                      key={d.revision.id + ":" + d.status}
                      draft={d}
                      reload={detail.reload}
                      busy={busy}
                      setBusy={setBusy}
                    />
                  ),
              )}
            </>
          ) : (
            <section className="panel agent-chat">
              选择历史会话，或新建会话开始咨询与报修。
            </section>
          )}
        </div>
      </div>
    </>
  );
}
