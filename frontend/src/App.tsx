import { useEffect, useState } from "react";
import { api, session } from "./api";
import type { Context, Org, User } from "./types";
import { roleNames } from "./types";
import { ErrorBox, Icon, Loading, Modal, errorOf } from "./ui";
import { TicketList, TicketDetail, CreateTicket } from "./Tickets";
import { Members, JoinOrganization } from "./Members";
import { KnowledgeList, KnowledgeDetail } from "./Knowledge";
import { Assistant, RunSummaries } from "./Assistant";

export function App() {
  const [user, setUser] = useState<User | null>(null),
    [orgs, setOrgs] = useState<Org[]>([]),
    [context, setContext] = useState<Context | null>(null);
  const [boot, setBoot] = useState(!!session.get()),
    [error, setError] = useState<unknown>(null),
    [busy, setBusy] = useState(false),
    [epoch, setEpoch] = useState(0);
  const [hash, setHash] = useState(location.hash),
    [create, setCreate] = useState(false),
    [help, setHelp] = useState(false),
    [notice, setNotice] = useState("");
  function clear() {
    session.clear();
    setUser(null);
    setContext(null);
    setOrgs([]);
    setCreate(false);
    setBusy(false);
    setEpoch((value) => value + 1);
    location.hash = "";
  }
  async function bootstrap() {
    setBoot(true);
    setError(null);
    try {
      const [me, organizations] = await Promise.all([
        api<User>("/auth/me"),
        api<Org[]>("/organizations"),
      ]);
      setUser(me);
      setOrgs(organizations);
      if (me.selected_organization_id)
        setContext(await api<Context>("/auth/context"));
    } catch (error) {
      if (errorOf(error).status !== 401) setError(error);
    } finally {
      setBoot(false);
    }
  }
  useEffect(() => {
    if (session.get()) void bootstrap();
    const expired = () => {
      clear();
      setNotice("登录已失效，请重新登录。");
    };
    const route = () => setHash(location.hash);
    window.addEventListener("knowops:expired", expired);
    window.addEventListener("hashchange", route);
    return () => {
      window.removeEventListener("knowops:expired", expired);
      window.removeEventListener("hashchange", route);
    };
  }, []);
  useEffect(() => {
    const refresh = () => {
      if (context && !busy)
        api<Context>("/auth/context")
          .then((latest) => {
            if (JSON.stringify(latest) !== JSON.stringify(context)) {
              setContext(latest);
              setCreate(false);
              setEpoch((x) => x + 1);
            }
          })
          .catch((error) => {
            if (errorOf(error).status !== 401) {
              setContext(null);
              setError(error);
            }
          });
    };
    window.addEventListener("focus", refresh);
    return () => window.removeEventListener("focus", refresh);
  }, [context, busy]);
  async function choose(id: string) {
    if (!id || busy) return;
    setBusy(true);
    setError(null);
    try {
      const next = await api<Context>("/auth/select-organization", "POST", {
        organization_id: id,
      });
      setCreate(false);
      setContext(next);
      setEpoch((x) => x + 1);
      location.hash = "#/tickets";
    } catch (error) {
      setError(error);
    } finally {
      setBusy(false);
    }
  }
  async function logout() {
    setBusy(true);
    setError(null);
    try {
      await api("/auth/logout", "POST");
      clear();
      setNotice("已安全退出。");
    } catch (error) {
      setError(error);
    } finally {
      setBusy(false);
    }
  }
  const org = orgs.find((org) => org.id === context?.organization_id);
  const work = hash.startsWith("#/workbench");
  const memberPage = hash.startsWith("#/members");
  const knowledgePage = hash.startsWith("#/knowledge");
  const assistantPage = hash.startsWith("#/assistant");
  const runsPage = hash === "#/runs";
  const conversationId = hash.match(/^#\/assistant\/([0-9a-f-]{36})$/i)?.[1];
  const baseId = hash.match(/^#\/knowledge\/([0-9a-f-]{36})$/i)?.[1];
  const joinToken = hash.match(/^#\/join\/([A-Za-z0-9_-]{20,200})$/)?.[1];
  const ticketId = hash.match(/^#\/tickets\/([0-9a-f-]{36})$/i)?.[1];
  if (boot)
    return (
      <div className="boot">
        <Brand />
        <Loading />
      </div>
    );
  if (joinToken)
    return (
      <JoinOrganization
        token={joinToken}
        user={user}
        onAccepted={async () => {
          setContext(null);
          setEpoch((x) => x + 1);
          await bootstrap();
        }}
        onLogout={async () => {
          await logout();
          location.hash = "#/join/" + joinToken;
        }}
      />
    );
  if (!user)
    return <Login onSuccess={bootstrap} notice={notice} error={error} />;
  if (!context)
    return (
      <div className="org-screen">
        <Brand />
        <div className="org-card">
          <span className="eyebrow">选择工作空间</span>
          <h1>你好，{user.display_name}</h1>
          <p>选择组织，开始今天的协作。</p>
          <ErrorBox error={error} />
          {orgs.length ? (
            orgs.map((org) => (
              <button
                className="org-option"
                key={org.id}
                disabled={busy}
                onClick={() => void choose(org.id)}
              >
                <span className="org-avatar">{org.name.slice(0, 1)}</span>
                <strong>{org.name}</strong>
                <Icon name="chevron" />
              </button>
            ))
          ) : (
            <p>你还未加入有效组织，请联系组织管理员。</p>
          )}
          <button
            className="text-button"
            disabled={busy}
            onClick={() => void logout()}
          >
            退出账号
          </button>
        </div>
      </div>
    );
  const canWork = context.roles.some(
    (role) => role === "admin" || role === "handler",
  );
  return (
    <div className="app-shell">
      <aside className="sidebar">
        <Brand />
        <span className="nav-caption">工作空间</span>
        <nav>
          <a
            className={
              !work &&
              !memberPage &&
              !knowledgePage &&
              !assistantPage &&
              !runsPage
                ? "nav-item active"
                : "nav-item"
            }
            href="#/tickets"
          >
            <Icon name="tickets" />
            我的工单
          </a>
          <a
            className={assistantPage ? "nav-item active" : "nav-item"}
            href="#/assistant"
          >
            <Icon name="tickets" />
            服务助手
          </a>
          {context.roles.includes("admin") && (
            <a
              className={runsPage ? "nav-item active" : "nav-item"}
              href="#/runs"
            >
              <Icon name="work" />
              运行摘要
            </a>
          )}
          <a
            className={knowledgePage ? "nav-item active" : "nav-item"}
            href="#/knowledge"
          >
            <Icon name="tickets" />
            知识库
          </a>
          {canWork && (
            <a
              className={work ? "nav-item active" : "nav-item"}
              href="#/workbench"
            >
              <Icon name="work" />
              处理工作台
            </a>
          )}
          {context.roles.includes("admin") && (
            <a
              className={memberPage ? "nav-item active" : "nav-item"}
              href="#/members"
            >
              <Icon name="user" />
              成员管理
            </a>
          )}
        </nav>
        <div className="sidebar-bottom">
          <div className="workspace-note">
            <span className="small-dot" />
            让协作有迹可循<p>从报修到解决，每一步都有记录。</p>
          </div>
          <button className="nav-item" onClick={() => setHelp(true)}>
            <Icon name="help" />
            使用指南
          </button>
          <div className="sidebar-foot">
            KnowOps Agent <span>v0.1</span>
          </div>
        </div>
      </aside>
      <div className="main-shell">
        <header className="topbar">
          <div className="org-picker">
            <Icon name="work" />
            <label className="sr-only" htmlFor="organization">
              当前组织
            </label>
            <select
              id="organization"
              value={context.organization_id}
              disabled={busy}
              onChange={(event) => void choose(event.target.value)}
            >
              {orgs.map((org) => (
                <option key={org.id} value={org.id}>
                  {org.name}
                </option>
              ))}
            </select>
          </div>
          <div className="identity">
            <span className="role-chip">
              {context.roles.map((role) => roleNames[role]).join(" / ")}
            </span>
            <span className="avatar">{user.display_name.slice(0, 1)}</span>
            <span>{user.display_name}</span>
            <button
              className="icon-button"
              disabled={busy}
              aria-label="退出登录"
              title="退出登录"
              onClick={() => void logout()}
            >
              <Icon name="logout" />
            </button>
          </div>
        </header>
        <main
          key={`${context.organization_id}:${context.membership_id}:${epoch}`}
        >
          <ErrorBox error={error} />
          {runsPage ? (
            context.roles.includes("admin") ? (
              <RunSummaries />
            ) : (
              <section className="panel agent-chat">
                此页面需要管理员角色。
              </section>
            )
          ) : assistantPage ? (
            <Assistant
              key={conversationId || "new"}
              id={conversationId}
              busy={busy}
              setBusy={setBusy}
            />
          ) : knowledgePage ? (
            baseId ? (
              <KnowledgeDetail
                key={baseId}
                id={baseId}
                context={context}
                busy={busy}
                setBusy={setBusy}
              />
            ) : (
              <KnowledgeList context={context} busy={busy} setBusy={setBusy} />
            )
          ) : memberPage ? (
            context.roles.includes("admin") ? (
              <Members
                context={context}
                busy={busy}
                setBusy={setBusy}
                onSelfChanged={async () => {
                  setContext(await api<Context>("/auth/context"));
                  setEpoch((x) => x + 1);
                  location.hash = "#/tickets";
                }}
              />
            ) : (
              <div className="panel page-error">
                <h2>此页面需要组织管理员角色</h2>
                <a href="#/tickets">返回我的工单</a>
              </div>
            )
          ) : ticketId ? (
            <TicketDetail
              key={ticketId}
              id={ticketId}
              context={context}
              busy={busy}
              setBusy={setBusy}
            />
          ) : work && !canWork ? (
            <div className="panel page-error">
              <h2>当前角色无法进入处理工作台</h2>
              <a href="#/tickets">返回我的工单</a>
            </div>
          ) : (
            <TicketList
              key={work ? "work" : "mine"}
              context={context}
              work={work}
              onCreate={() => setCreate(true)}
            />
          )}
        </main>
        <footer className="main-footer">
          <span>{org?.name} · 企业服务协作</span>
          <span>
            <Icon name="shield" size={13} />
            数据按组织与角色授权访问
          </span>
        </footer>
      </div>
      {create && (
        <CreateTicket
          key={context.organization_id}
          user={user}
          context={context}
          busy={busy}
          setBusy={setBusy}
          onClose={() => setCreate(false)}
          onCreated={(ticket) => {
            setCreate(false);
            location.hash = "#/tickets/" + ticket.id;
          }}
        />
      )}
      {help && (
        <Modal title="如何使用 KnowOps" onClose={() => setHelp(false)}>
          <div className="modal-body prose">
            <ol>
              <li>
                <strong>提交报修</strong>
                <p>在“我的工单”新建工单，说明遇到的问题和影响范围。</p>
              </li>
              <li>
                <strong>分配与处理</strong>
                <p>管理员在工作台分配人员，处理人开始处理并补充回复。</p>
              </li>
              <li>
                <strong>确认结果</strong>
                <p>标记解决后，由提交人确认关闭，或反馈仍未解决。</p>
              </li>
            </ol>
            <p className="muted">
              切换组织后，页面会重新载入对应组织的数据。登录过期时需要重新登录。
            </p>
          </div>
        </Modal>
      )}
    </div>
  );
}
function Brand() {
  return (
    <div className="brand">
      <span className="brand-mark">
        K<span>↗</span>
      </span>
      <span>
        KnowOps<small>服务，让工作顺畅</small>
      </span>
    </div>
  );
}
function Login({
  onSuccess,
  notice,
  error: initialError,
}: {
  onSuccess: () => Promise<void>;
  notice: string;
  error: unknown;
}) {
  const [email, setEmail] = useState(""),
    [password, setPassword] = useState(""),
    [busy, setBusy] = useState(false),
    [error, setError] = useState<unknown>(initialError);
  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const result = await api<{ access_token: string }>(
        "/auth/login",
        "POST",
        { email: email.trim(), password },
      );
      session.set(result.access_token);
      setPassword("");
      await onSuccess();
    } catch (error) {
      setError(error);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="login-screen">
      <section className="login-story">
        <Brand />
        <div className="story-content">
          <span className="eyebrow">YOUR WORK, UNBLOCKED.</span>
          <h1>
            让每个问题，
            <br />
            都有回响。
          </h1>
          <p>
            把零散的问题连接成清晰的协作。
            <br />
            提交、跟进、解决，与你的团队一起向前。
          </p>
          <div className="story-flow">
            <span>
              <i>01</i>提交问题
            </span>
            <b>—</b>
            <span>
              <i>02</i>协作处理
            </span>
            <b>—</b>
            <span>
              <i>03</i>确认解决
            </span>
          </div>
        </div>
        <span className="story-footer">KNOWOPS AGENT / 企业服务工作空间</span>
      </section>
      <section className="login-form-side">
        <form onSubmit={submit} className="login-form">
          <span className="eyebrow">欢迎回来</span>
          <h2>登录工作空间</h2>
          <p className="muted">使用企业账号，继续你的工作。</p>
          {notice && (
            <div className="info" role="status">
              {notice}
            </div>
          )}
          <ErrorBox error={error} />
          <label>
            邮箱
            <input
              type="email"
              autoComplete="username"
              placeholder="name@company.com"
              value={email}
              required
              maxLength={254}
              onChange={(e) => setEmail(e.target.value)}
            />
          </label>
          <label>
            密码
            <input
              type="password"
              autoComplete="current-password"
              placeholder="输入登录密码"
              value={password}
              required
              maxLength={1024}
              onChange={(e) => setPassword(e.target.value)}
            />
          </label>
          <button className="primary full" disabled={busy}>
            {busy ? "正在登录…" : "登录"}
            <Icon name="chevron" />
          </button>
          <p className="login-help">
            账号由组织管理员提供。遇到登录问题，请联系管理员。
          </p>
          <div className="login-security">
            <Icon name="shield" size={15} />
            你的工作数据，仅向有权限的成员开放
          </div>
        </form>
      </section>
    </div>
  );
}
